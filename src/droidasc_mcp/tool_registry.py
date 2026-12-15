"""Register SDK tools with precompiled schemas and unchanged lazy output validation."""

import hashlib
import inspect
import json
from copy import deepcopy
from pathlib import Path

import pydantic
from mcp.server.mcpserver.tools.base import Tool
from pydantic import TypeAdapter
from pydantic.json_schema import GenerateJsonSchema
from typing_extensions import is_typeddict

from . import contracts
from .input_schemas import INPUT_SCHEMA_PATH, cached_tool, compiled_inputs, matches_schema_versions

OUTPUT_TYPES = {
    name: getattr(contracts, name)
    for name in (
        "ApkInfoResult",
        "ArchiveEntryDiffResult",
        "ArchiveResult",
        "ArtifactClassDiffResult",
        "ArtifactClassPage",
        "ArtifactHandleResult",
        "ArtifactResult",
        "ArtifactSummaryResult",
        "CloseArtifactResult",
        "DeviceSplitSelection",
        "DexAnnotationDeclarationPage",
        "DexClassPage",
        "DexDynamicReferencePage",
        "DexEntryHandleResult",
        "DexGraphResult",
        "DexIndexResult",
        "DexInfoResult",
        "DexInstructionPage",
        "DexMemberPage",
        "DexMethodBodyPage",
        "DexMethodRelationshipPage",
        "DexDeclarationMetadataPage",
        "DexReferencePage",
        "DexResult",
        "DexSourceResult",
        "DexStringResult",
        "DiffResult",
        "JvmClassOutlineResult",
        "JvmClassSourceResult",
        "LegacyResult",
        "ManifestResult",
        "ArtifactManifestResult",
        "NativeLibraryResult",
        "PingResult",
        "ResourceInventoryResult",
        "ResourceSymbolResult",
        "ResourceValuePageResult",
        "SecretResult",
        "SigningResult",
        "SplitHandleResult",
        "SplitSetResult",
    )
}
SCHEMA_PATH = Path(__file__).with_name("output_schemas.json")
_OUTPUT_SCHEMA_VERSION = 3


class _OutputSchemaGenerator(GenerateJsonSchema):
    def field_title_should_be_set(self, schema):
        # The property name already identifies the field. Explicit metadata is untouched.
        return False


def contracts_digest():
    # Universal newline decoding makes canonical Linux sdist schemas usable in a
    # Windows checkout too; every other source change invalidates the cache.
    source = Path(contracts.__file__).read_text(encoding="utf-8")
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def schemas_digest(schemas):
    return hashlib.sha256(
        json.dumps(schemas, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _has_schema_keys(value, keys):
    if isinstance(value, dict):
        return bool(keys.intersection(value)) or any(
            _has_schema_keys(child, keys) for child in value.values()
        )
    return isinstance(value, list) and any(_has_schema_keys(child, keys) for child in value)


def _inline_reference_row(schema):
    scope_keys = {
        "$id",
        "id",
        "$schema",
        "$vocabulary",
        "$anchor",
        "$dynamicAnchor",
        "$dynamicRef",
        "$recursiveAnchor",
        "$recursiveRef",
    }
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return schema
    definitions, properties = schema.get("$defs"), schema.get("properties")
    if not isinstance(definitions, dict) or not isinstance(properties, dict):
        return schema
    leaf, items = definitions.get("DexRow"), properties.get("items")
    if (
        not isinstance(leaf, dict)
        or leaf.get("type") != "object"
        or not isinstance(leaf.get("properties"), dict)
        or not isinstance(items, dict)
        or items.get("type") != "array"
        or items.get("items") != {"$ref": "#/$defs/DexRow"}
        or _has_schema_keys(schema, scope_keys)
        or _has_schema_keys(leaf, {"$ref", "$defs", "definitions"})
    ):
        return schema
    # Only this nonrecursive leaf is copied; definitions and all other paths stay intact.
    items["items"] = deepcopy(leaf)
    return schema


def contract_schema(contract):
    options = {"schema_generator": _OutputSchemaGenerator}
    if "union_format" in inspect.signature(TypeAdapter.json_schema).parameters:
        options["union_format"] = "primitive_type_array"
    schema = TypeAdapter(contract).json_schema(**options)
    if contract is contracts.DexResult or contract is contracts.DexReferencePage:
        return _inline_reference_row(schema)
    return schema


def schema_document():
    schemas = {name: contract_schema(contract) for name, contract in OUTPUT_TYPES.items()}
    return {
        "schema": _OUTPUT_SCHEMA_VERSION,
        "contracts_sha256": contracts_digest(),
        "pydantic_version": pydantic.__version__,
        "schemas_sha256": schemas_digest(schemas),
        "schemas": schemas,
    }


def compiled_schemas(path=SCHEMA_PATH):
    try:
        with path.open("rb") as stream:
            encoded = stream.read(512 * 1024 + 1)
        if len(encoded) > 512 * 1024:
            return None
        document = json.loads(encoded)
        if not isinstance(document, dict):
            return None
        schemas = document.get("schemas")
        if (
            document.get("schema") != _OUTPUT_SCHEMA_VERSION
            or document.get("contracts_sha256") != contracts_digest()
            or not matches_schema_versions(document, pydantic_version=pydantic.__version__)
            or not isinstance(schemas, dict)
            or set(schemas) != set(OUTPUT_TYPES)
            or document.get("schemas_sha256") != schemas_digest(schemas)
            or any(
                not isinstance(value, dict) or value.get("type") != "object"
                for value in schemas.values()
            )
        ):
            return None
        return schemas
    except (OSError, ValueError, TypeError):
        return None


def _copy_json_tree(value):
    # A decoded schema tree has only dict/list containers and immutable scalar leaves.
    kind = type(value)
    if kind is dict:
        return {key: _copy_json_tree(child) for key, child in value.items()}
    if kind is list:
        return [_copy_json_tree(child) for child in value]
    return value


class ToolRegistry:
    def __init__(self, *, schema_path=SCHEMA_PATH, input_schema_path=INPUT_SCHEMA_PATH):
        self.tools = []
        self.schemas = compiled_schemas(schema_path) or {}
        self._compiled_outputs = frozenset(self.schemas if schema_path == SCHEMA_PATH else ())
        self.inputs = compiled_inputs(input_schema_path) if input_schema_path is not None else {}

    def _copy_builtin_output(self, name):
        schema = self.schemas[name]
        return _copy_json_tree(schema) if name in self._compiled_outputs else deepcopy(schema)

    def tool(self, *, annotations, output_contract=None):
        def register(fn):
            contract = (
                inspect.get_annotations(fn, eval_str=True)["return"]
                if output_contract is None
                else output_contract
            )
            if not is_typeddict(contract) or OUTPUT_TYPES.get(contract.__name__) is not contract:
                raise TypeError(
                    "Only declared object output contracts can use compiled registration"
                )
            name = contract.__name__
            if name not in self.schemas:
                self.schemas[name] = contract_schema(contract)
            # The SDK still owns input parsing, Context injection, cancellation,
            # serialization and strict output validation. Only schema generation
            # moves to build time; the SDK creates/reuses its adapter on first call.
            tool = cached_tool(
                fn, annotations, contract, lambda: self._copy_builtin_output(name), self.inputs
            )
            if tool is None:
                tool = Tool.from_function(fn, annotations=annotations, structured_output=False)
                tool.fn_metadata.output_model = contract
                tool.fn_metadata.output_schema = deepcopy(self.schemas[name])
            self.tools.append(tool)
            return fn

        return register
