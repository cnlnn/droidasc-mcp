"""Compiled schema registration must preserve SDK contracts and strict validation."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pydantic
import pytest
from mcp.server.mcpserver.tools.base import Tool
from mcp.types import CallToolResult
from pydantic import TypeAdapter, ValidationError

from droidasc_mcp import contracts


def output() -> contracts.DexResult:
    return {"status": "ok", "items": [{"instruction_offset": 12}]}


@pytest.mark.parametrize("contract", [contracts.DexResult, contracts.DexReferencePage])
def test_reference_row_schema_is_inlined_only_at_the_flat_items_seam(contract):
    import inspect

    from droidasc_mcp.tool_registry import _OutputSchemaGenerator, contract_schema

    options = (
        {"union_format": "primitive_type_array"}
        if "union_format" in inspect.signature(TypeAdapter.json_schema).parameters
        else {}
    )
    original = TypeAdapter(contract).json_schema(schema_generator=_OutputSchemaGenerator, **options)
    expected = deepcopy(original)
    expected["properties"]["items"]["items"] = deepcopy(original["$defs"]["DexRow"])
    actual = contract_schema(contract)
    assert actual == expected
    leaf = actual["properties"]["items"]["items"]
    assert leaf is not actual["$defs"]["DexRow"]
    leaf["properties"]["caller"]["title"] = "changed by caller"
    assert actual["$defs"] == original["$defs"]


def test_compiled_descriptions_are_stable_across_python_docstring_dedenting():
    from droidasc_mcp.input_schemas import schema_document

    tool = SimpleNamespace(
        name="example",
        description="Summary.\n\n    Details.\n    ",
        parameters={"type": "object"},
        context_kwarg=None,
        is_async=True,
        resolved_params={},
        resolver_plans={},
    )
    indented = schema_document([tool])
    tool.description = "Summary.\n\nDetails.\n"
    assert schema_document([tool]) == indented
    assert indented["tools"]["example"]["description"] == "Summary.\n\nDetails."


def test_output_schema_omits_generated_titles_but_keeps_explicit_metadata():
    from typing import Annotated

    from jsonschema import Draft202012Validator
    from pydantic import Field
    from typing_extensions import TypedDict

    from droidasc_mcp.tool_registry import contract_schema

    class Row(TypedDict):
        byte_count: Annotated[int, Field(title="Byte Count", description="Raw bytes", ge=1)]
        status_code: int

    class Result(TypedDict):
        entries: list[Row]

    original = TypeAdapter(Result).json_schema()
    projected = contract_schema(Result)
    expected = deepcopy(original)
    assert expected["properties"]["entries"].pop("title") == "Entries"
    assert expected["$defs"]["Row"]["properties"]["status_code"].pop("title") == "Status Code"
    assert projected == expected
    assert projected["$defs"]["Row"]["properties"]["byte_count"]["title"] == "Byte Count"
    Draft202012Validator.check_schema(projected)
    for entries, valid in (
        ([{"byte_count": 4, "status_code": 200}], True),
        ([{"byte_count": 0, "status_code": 200}], False),
        ([{"byte_count": 4}], False),
        ([{"byte_count": 4, "status_code": "200"}], False),
    ):
        value = {"entries": entries}
        assert Draft202012Validator(original).is_valid(value) == valid
        assert Draft202012Validator(projected).is_valid(value) == valid


def test_registry_reuses_schema_without_eager_output_adapter(monkeypatch):
    import mcp.server.mcpserver.utilities.func_metadata as metadata

    from droidasc_mcp.tool_registry import ToolRegistry, contract_schema

    expected = Tool.from_function(output)
    original = metadata.TypeAdapter
    calls = []

    def adapter(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(metadata, "TypeAdapter", adapter)
    registry = ToolRegistry()
    assert registry.tool(annotations=None)(output) is output
    tool = registry.tools[0]
    assert calls == []
    assert tool.output_schema == contract_schema(contracts.DexResult)
    assert tool.parameters == expected.parameters
    value = output() | {"future_diagnostic": {"x": 1}}
    assert tool.fn_metadata.convert_result(value).structured_content == value
    assert len(calls) == 1
    assert tool.fn_metadata.convert_result(value).structured_content == value
    assert len(calls) == 1
    with pytest.raises(ValidationError):
        tool.fn_metadata.convert_result({"status": "ok", "items": [{"instruction_offset": "12"}]})
    with pytest.raises(ValidationError):
        tool.fn_metadata.convert_result({"status": "success"})


def test_explicit_contract_still_validates_structured_only_results():
    from droidasc_mcp.tool_registry import ToolRegistry, contract_schema

    def with_direct_result() -> contracts.DexResult | CallToolResult:
        return CallToolResult(content=[], structured_content=output())

    registry = ToolRegistry()
    registry.tool(annotations=None, output_contract=contracts.DexResult)(with_direct_result)
    tool = registry.tools[0]
    assert tool.output_schema == contract_schema(contracts.DexResult)
    direct = with_direct_result()
    assert tool.fn_metadata.convert_result(direct) == direct
    invalid = CallToolResult(
        content=[], structured_content={"status": "ok", "items": [{"instruction_offset": "12"}]}
    )
    with pytest.raises(ValidationError):
        tool.fn_metadata.convert_result(invalid)


def test_compiled_builtin_outputs_clone_mutable_json_nodes(tmp_path, monkeypatch):
    from droidasc_mcp import input_schemas, tool_registry

    path = tmp_path / "packaged.json"
    path.write_text(json.dumps(tool_registry.schema_document()), encoding="utf-8")
    monkeypatch.setattr(tool_registry, "SCHEMA_PATH", path)
    monkeypatch.setattr(output, "__module__", "droidasc_mcp.server")
    monkeypatch.setattr(output, "__qualname__", "build_server.<locals>.output")
    parameters = {"type": "object", "properties": {}}
    record = {"parameters": parameters, "context_kwarg": None, "is_async": False}
    first, second = (
        tool_registry.ToolRegistry(schema_path=path, input_schema_path=None) for _ in range(2)
    )
    for registry in (first, second):
        registry.inputs = {"output": record}
    expected = tool_registry.contract_schema(contracts.DexResult)

    def copy_input_only(value):
        assert value is parameters
        return deepcopy(value)

    def no_deepcopy(value):
        pytest.fail(f"A compiled built-in output was deep-copied: {type(value)}")

    monkeypatch.setattr(input_schemas, "deepcopy", copy_input_only)
    monkeypatch.setattr(tool_registry, "deepcopy", no_deepcopy)
    for registry in (first, first, second):
        registry.tool(annotations=None)(output)

    left, middle, right = [tool for registry in (first, second) for tool in registry.tools]
    for tool in (left, middle, right):
        assert isinstance(tool.fn_metadata, input_schemas.DeferredInputMetadata)
        assert tool.output_schema == expected
        assert list(tool.output_schema) == list(expected)
        assert tool.parameters == parameters
    source = first.schemas["DexResult"]
    source_properties = source["properties"]
    assert left.output_schema["properties"] is not source_properties
    assert left.output_schema["properties"]["status"]["type"] is source_properties["status"]["type"]
    assert left.output_schema["required"] is not source["required"]
    left.output_schema["required"].append("other")
    left.output_schema["properties"]["items"]["items"]["properties"]["caller"]["title"] = "mutated"
    left.parameters["properties"]["other"] = {"type": "string"}
    assert middle.output_schema == right.output_schema == source == expected
    assert middle.parameters == right.parameters == parameters
    assert left.fn_metadata.convert_result(output()).structured_content == output()
    with pytest.raises(ValidationError):
        left.fn_metadata.convert_result({"status": "ok", "items": [{"instruction_offset": "12"}]})


@pytest.mark.parametrize("mode", ["custom_tool", "custom_path", "generated"])
def test_custom_or_generated_output_schema_uses_deepcopy(tmp_path, monkeypatch, mode):
    from droidasc_mcp import input_schemas, tool_registry

    path = tmp_path / "output_schemas.json"
    if mode != "generated":
        path.write_text(json.dumps(tool_registry.schema_document()), encoding="utf-8")
    if mode != "custom_path":
        monkeypatch.setattr(tool_registry, "SCHEMA_PATH", path)
    registry = tool_registry.ToolRegistry(schema_path=path, input_schema_path=None)
    if mode != "custom_tool":
        monkeypatch.setattr(output, "__module__", "droidasc_mcp.server")
        monkeypatch.setattr(output, "__qualname__", "build_server.<locals>.output")
        registry.inputs = {
            "output": {
                "parameters": {"type": "object"},
                "context_kwarg": None,
                "is_async": False,
            }
        }

    copied = []

    def copy_schema(value):
        if value is registry.schemas.get("DexResult"):
            copied.append(value)
        return deepcopy(value)

    monkeypatch.setattr(tool_registry, "deepcopy", copy_schema)
    monkeypatch.setattr(input_schemas, "deepcopy", copy_schema)
    registry.tool(annotations=None)(output)
    assert len(copied) == 1
    assert copied[0] is registry.schemas["DexResult"]
    assert registry.tools[0].output_schema == copied[0]
    assert registry.tools[0].output_schema["properties"] is not copied[0]["properties"]


def test_packaged_input_cache_avoids_eager_sdk_model_construction(monkeypatch):
    from droidasc_mcp.input_schemas import compiled_inputs
    from droidasc_mcp.server import build_server
    from droidasc_mcp.tool_registry import ToolRegistry

    original = Tool.from_function
    calls = []
    compatible = bool(compiled_inputs())

    def construct(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(Tool, "from_function", construct)
    registry = ToolRegistry()
    build_server(registry=registry)
    # An unverified dependency combination rebuilds with the current SDK.
    assert calls == ([] if compatible else [(tool.fn,) for tool in registry.tools])


def test_packaged_input_schemas_match_original_sdk_tools_and_lazy_validation():
    from droidasc_mcp.input_schemas import DeferredInputMetadata, compiled_inputs
    from droidasc_mcp.server import build_server
    from droidasc_mcp.tool_registry import ToolRegistry

    registry = ToolRegistry()
    compatible = bool(compiled_inputs())
    build_server(registry=registry)
    for tool in registry.tools:
        expected = Tool.from_function(
            tool.fn, annotations=tool.annotations, structured_output=False
        )
        assert tool.parameters == expected.parameters
        assert tool.context_kwarg == expected.context_kwarg
        assert tool.is_async == expected.is_async
        assert tool.description == expected.description
        assert isinstance(tool.fn_metadata, DeferredInputMetadata) == compatible
        if compatible:
            assert tool.fn_metadata._input_metadata is None
    tool = next(tool for tool in registry.tools if tool.name == "asc_analyze_dex")
    expected = Tool.from_function(tool.fn, structured_output=False)
    arguments = {"dex_paths": '["/unopened/a.dex"]', "operation": "list_classes"}
    assert tool.fn_metadata.validate_arguments(
        arguments
    ) == expected.fn_metadata.validate_arguments(arguments)
    first = tool.fn_metadata._input_metadata if compatible else None
    if compatible:
        assert first is not None
    assert tool.fn_metadata.validate_arguments(arguments)["dex_paths"] == ["/unopened/a.dex"]
    if compatible:
        assert tool.fn_metadata._input_metadata is first
    with pytest.raises(ValidationError):
        tool.fn_metadata.validate_arguments({"dex_paths": [], "operation": "list_classes"})


@pytest.mark.parametrize(
    "fault", ["missing", "json", "source", "version", "sdk", "digest", "shape", "oversize"]
)
def test_invalid_input_cache_safely_uses_current_sdk_models(tmp_path, fault):
    from droidasc_mcp.input_schemas import INPUT_SCHEMA_PATH, DeferredInputMetadata, records_digest
    from droidasc_mcp.server import build_server
    from droidasc_mcp.tool_registry import ToolRegistry

    document = json.loads(INPUT_SCHEMA_PATH.read_text(encoding="utf-8"))
    document.pop("verified_versions", None)
    if fault == "source":
        document["source_sha256"] = "0" * 64
    if fault == "version":
        document["pydantic_version"] = "0.invalid"
    if fault == "sdk":
        document["mcp_version"] = "0.invalid"
    if fault == "digest":
        document["records_sha256"] = "0" * 64
    if fault == "shape":
        document["tools"]["asc_ping"]["parameters"] = None
        document["records_sha256"] = records_digest(document["tools"])
    path = tmp_path / "inputs.json"
    if fault != "missing":
        path.write_text(
            "{"
            if fault == "json"
            else " " * (512 * 1024 + 1)
            if fault == "oversize"
            else json.dumps(document),
            encoding="utf-8",
        )
    registry = ToolRegistry(input_schema_path=path)
    build_server(registry=registry)
    assert {tool.name for tool in registry.tools} == set(document["tools"])
    for tool in registry.tools:
        assert not isinstance(tool.fn_metadata, DeferredInputMetadata)
        assert tool.parameters == Tool.from_function(tool.fn, structured_output=False).parameters


def test_input_cache_matches_verified_pairs_without_mixing_versions(tmp_path, monkeypatch):
    from droidasc_mcp import input_schemas

    document = json.loads(input_schemas.INPUT_SCHEMA_PATH.read_text(encoding="utf-8"))
    document["source_sha256"] = input_schemas.source_digest()
    primary = {key: document[key] for key in ("mcp_version", "pydantic_version")}
    alternate = {"mcp_version": "alt-mcp", "pydantic_version": "alt-pydantic"}
    document["verified_versions"] = [alternate]
    path = tmp_path / "input_schemas.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(input_schemas, "version", lambda name: alternate[f"{name}_version"])
    monkeypatch.setattr(pydantic, "__version__", alternate["pydantic_version"])
    assert input_schemas.compiled_inputs(path) == document["tools"]

    monkeypatch.setattr(pydantic, "__version__", primary["pydantic_version"])
    assert input_schemas.compiled_inputs(path) == {}
    monkeypatch.setattr(pydantic, "__version__", alternate["pydantic_version"])

    for key, invalid in (
        ("source_sha256", "0" * 64),
        ("records_sha256", "0" * 64),
        ("verified_versions", [alternate, {"mcp_version": "incomplete"}]),
        ("verified_versions", [alternate, alternate]),
    ):
        path.write_text(json.dumps(document | {key: invalid}), encoding="utf-8")
        assert input_schemas.compiled_inputs(path) == {}


def test_input_cache_source_binding_is_newline_independent(tmp_path, monkeypatch):
    from pathlib import Path

    from droidasc_mcp import input_schemas

    expected = input_schemas.source_digest()
    expected_records = input_schemas.compiled_inputs()
    root = Path(input_schemas.__file__).parent
    for name in ("server.py", "focused_tools.py", "tool_registry.py", "input_schemas.py"):
        source = (root / name).read_text(encoding="utf-8")
        (tmp_path / name).write_bytes(source.replace("\n", "\r\n").encode())
    monkeypatch.setattr(input_schemas, "__file__", str(tmp_path / "input_schemas.py"))
    assert input_schemas.source_digest() == expected
    assert input_schemas.compiled_inputs() == expected_records


def test_packaged_schemas_match_all_current_contracts():
    from droidasc_mcp.tool_registry import (
        OUTPUT_TYPES,
        SCHEMA_PATH,
        compiled_schemas,
        contract_schema,
    )

    schemas = compiled_schemas()
    document = json.loads(SCHEMA_PATH.read_text())
    supported = [
        document["pydantic_version"],
        *(row["pydantic_version"] for row in document.get("verified_versions", [])),
    ]
    if pydantic.__version__ not in supported:
        assert schemas is None, "A cache from an unverified Pydantic version must be rejected"
        return
    assert schemas is not None
    for name, contract in OUTPUT_TYPES.items():
        assert schemas[name] == contract_schema(contract)


def test_output_cache_matches_only_primary_or_verified_versions(tmp_path, monkeypatch):
    from droidasc_mcp import tool_registry

    document = tool_registry.schema_document() | {
        "verified_versions": [{"pydantic_version": "alternate"}]
    }
    path = tmp_path / "output_schemas.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(pydantic, "__version__", "alternate")
    assert tool_registry.compiled_schemas(path) == document["schemas"]
    monkeypatch.setattr(pydantic, "__version__", "unverified")
    assert tool_registry.compiled_schemas(path) is None
    monkeypatch.setattr(pydantic, "__version__", "alternate")
    path.write_text(json.dumps(document | {"contracts_sha256": "0" * 64}), encoding="utf-8")
    assert tool_registry.compiled_schemas(path) is None


def test_nullable_output_types_use_equivalent_primitive_arrays():
    import inspect

    from droidasc_mcp.tool_registry import schema_document

    row = schema_document()["schemas"]["DexResult"]["$defs"]["DexRow"]
    offset = row["properties"]["instruction_offset"]
    if "union_format" in inspect.signature(TypeAdapter.json_schema).parameters:
        assert offset["type"] == ["integer", "null"]
        assert "anyOf" not in offset
    else:
        assert offset["anyOf"] == [{"type": "integer"}, {"type": "null"}]


def test_manifest_output_schema_uses_the_view_for_every_row():
    from jsonschema import Draft202012Validator

    from droidasc_mcp.tool_registry import contract_schema

    schema = contract_schema(contracts.ArtifactManifestResult)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    compact_row = {
        "kind": "receiver",
        "name": None,
        "exported": None,
        "enabled": False,
        "permission": None,
        "effective_permission": None,
        "read_permission": None,
        "write_permission": None,
        "effective_read_permission": None,
        "effective_write_permission": None,
        "intent_actions": ["test.ACTION"],
    }
    detail_row = {
        "kind": "service",
        "name": "test.Service",
        "effective_permission": {
            "value": "test.PERMISSION",
            "source": "component",
            "resolved": True,
        },
    }
    prefix = {"status": "ok", "view": "compact"}
    assert validator.is_valid({**prefix, "items": [compact_row]})
    assert not validator.is_valid({**prefix, "items": [{**compact_row, "intent_actions": 42}]})
    assert not validator.is_valid({**prefix, "items": [compact_row, detail_row]})
    assert not validator.is_valid({**prefix, "items": [{"kind": "receiver", "name": None}]})
    assert validator.is_valid({"status": "ok", "items": [detail_row]})
    assert validator.is_valid({"status": "ok", "xml": "<manifest/>"})
    assert validator.is_valid({"status": "error", "code": "invalid_query"})


def test_compact_schema_preserves_every_nullable_leaf_and_constrained_union():
    from jsonschema import Draft202012Validator

    from droidasc_mcp.tool_registry import OUTPUT_TYPES, contract_schema

    values = [None, True, False, 0, 1, -1, 1.5, "", "12", [], ["x"], {}, {"a": 1}]
    checked, removed_titles = 0, 0

    def compare(original, compact, *, field=None):
        nonlocal checked, removed_titles
        if isinstance(original, list):
            assert len(original) == len(compact)
            for before, after in zip(original, compact, strict=True):
                compare(before, after)
        elif isinstance(original, dict):
            if field is not None and "title" in original and "title" not in compact:
                assert original["title"] == field.replace("_", " ").title()
                original = {key: value for key, value in original.items() if key != "title"}
                removed_titles += 1
            alternatives = original.get("anyOf")
            primitive = alternatives and all(set(row) == {"type"} for row in alternatives)
            if primitive:
                before, after = Draft202012Validator(original), Draft202012Validator(compact)
                assert [before.is_valid(v) for v in values] == [after.is_valid(v) for v in values]
                if "anyOf" not in compact:
                    assert {k: v for k, v in original.items() if k != "anyOf"} == {
                        k: v for k, v in compact.items() if k != "type"
                    }
                checked += 1
            else:
                assert set(original) == set(compact)
                for key, value in original.items():
                    if key == "properties":
                        assert set(value) == set(compact[key])
                        for name, subschema in value.items():
                            compare(subschema, compact[key][name], field=name)
                    else:
                        compare(value, compact[key])
        else:
            assert original == compact

    expanded = []
    for name, contract in OUTPUT_TYPES.items():
        compact = contract_schema(contract)
        Draft202012Validator.check_schema(compact)
        original = TypeAdapter(contract).json_schema()
        if name in {"DexResult", "DexReferencePage"}:
            assert original["properties"]["items"]["items"] == {"$ref": "#/$defs/DexRow"}
            original["properties"]["items"]["items"] = deepcopy(original["$defs"]["DexRow"])
            expanded.append(name)
        compare(original, compact)
    assert sorted(expanded) == ["DexReferencePage", "DexResult"]
    assert checked >= 30
    assert removed_titles >= 1000


@pytest.mark.parametrize("contract", [contracts.DexResult, contracts.DexReferencePage])
def test_schema_generation_falls_back_for_older_pydantic(monkeypatch, contract):
    from droidasc_mcp.tool_registry import _OutputSchemaGenerator, contract_schema

    original = TypeAdapter.json_schema

    def older(self, *, schema_generator):
        return original(self, schema_generator=schema_generator)

    expected = original(TypeAdapter(contract), schema_generator=_OutputSchemaGenerator)
    expected["properties"]["items"]["items"] = deepcopy(expected["$defs"]["DexRow"])
    monkeypatch.setattr(TypeAdapter, "json_schema", older)
    assert contract_schema(contract) == expected


@pytest.mark.parametrize("contract", [contracts.DexResult, contracts.DexReferencePage])
@pytest.mark.parametrize("location", ["root", "array", "leaf", "child", "other_definition"])
@pytest.mark.parametrize(
    "keyword",
    [
        "$id",
        "id",
        "$schema",
        "$vocabulary",
        "$anchor",
        "$dynamicAnchor",
        "$dynamicRef",
        "$recursiveAnchor",
        "$recursiveRef",
    ],
)
def test_reference_row_scope_keywords_preserve_the_original_schema(
    monkeypatch, contract, location, keyword
):
    from droidasc_mcp.tool_registry import contract_schema

    schema = TypeAdapter(contract).json_schema()
    nodes = {
        "root": schema,
        "array": schema["properties"]["items"],
        "leaf": schema["$defs"]["DexRow"],
        "child": schema["$defs"]["DexRow"]["properties"]["caller"],
        "other_definition": schema["$defs"].setdefault("FutureScope", {}),
    }
    nodes[location][keyword] = "https://example.invalid/scope"
    monkeypatch.setattr(TypeAdapter, "json_schema", lambda self, **kwargs: deepcopy(schema))
    assert contract_schema(contract) == schema


@pytest.mark.parametrize("contract", [contracts.DexResult, contracts.DexReferencePage])
@pytest.mark.parametrize(
    "fault",
    [
        "root",
        "root_type",
        "defs",
        "properties",
        "missing_leaf",
        "leaf",
        "leaf_type",
        "leaf_properties",
        "array",
        "array_type",
        "missing_ref",
        "ref_sibling",
        "other_ref",
        "recursive_ref",
        "nested_ref",
        "nested_defs",
        "legacy_definitions",
    ],
)
def test_reference_row_unexpected_or_nonleaf_shapes_are_not_transformed(
    monkeypatch, contract, fault
):
    from droidasc_mcp.tool_registry import contract_schema

    schema = TypeAdapter(contract).json_schema()
    leaf = schema["$defs"]["DexRow"]
    items = schema["properties"]["items"]
    if fault == "root":
        schema = []
    elif fault == "root_type":
        schema["type"] = "array"
    elif fault == "defs":
        schema["$defs"] = []
    elif fault == "properties":
        schema["properties"] = None
    elif fault == "missing_leaf":
        del schema["$defs"]["DexRow"]
    elif fault == "leaf":
        schema["$defs"]["DexRow"] = True
    elif fault == "leaf_type":
        leaf["type"] = "array"
    elif fault == "leaf_properties":
        leaf["properties"] = None
    elif fault == "array":
        schema["properties"]["items"] = []
    elif fault == "array_type":
        items["type"] = "object"
    elif fault == "missing_ref":
        items["items"] = {}
    elif fault == "ref_sibling":
        items["items"]["description"] = "Keep this sibling"
    elif fault == "other_ref":
        items["items"]["$ref"] = "#/$defs/OtherRow"
    elif fault == "recursive_ref":
        leaf["properties"]["child"] = {"$ref": "#/$defs/DexRow"}
    elif fault == "nested_ref":
        leaf["properties"]["child"] = {"anyOf": [{"$ref": "#/$defs/OtherRow"}]}
    elif fault == "nested_defs":
        leaf["$defs"] = {"FutureRow": {"type": "object"}}
    elif fault == "legacy_definitions":
        leaf["definitions"] = {"FutureRow": {"type": "object"}}
    monkeypatch.setattr(TypeAdapter, "json_schema", lambda self, **kwargs: deepcopy(schema))
    assert contract_schema(contract) == schema


@pytest.mark.parametrize("contract", [contracts.DexResult, contracts.DexReferencePage])
@pytest.mark.parametrize("cached", [False, True])
def test_inlined_row_preserves_jsonschema_and_strict_sdk_validation(tmp_path, contract, cached):
    from jsonschema import Draft202012Validator

    from droidasc_mcp.tool_registry import ToolRegistry, schema_document

    def result():
        return {}

    result.__annotations__["return"] = contract
    path = tmp_path / "schemas.json"
    if cached:
        path.write_text(json.dumps(schema_document()))
    registry = ToolRegistry(schema_path=path)
    registry.tool(annotations=None)(result)
    tool = registry.tools[0]
    original = Draft202012Validator(TypeAdapter(contract).json_schema())
    transformed = Draft202012Validator(tool.output_schema)
    cases = [
        ({"status": "ok", "items": [{"future": {"arbitrary": [1, None]}}]}, True),
        ({"status": "ok", "items": [{"instruction_offset": None, "target_dex_entry": None}]}, True),
        ({"status": "ok", "items": [{"instruction_offset": 12, "access": "read"}]}, True),
        ({"status": "ok", "items": [{"instruction_offset": "12"}]}, False),
        ({"status": "ok", "items": [{"instruction_offset": True}]}, False),
        ({"status": "ok", "items": [{"access": "execute"}]}, False),
        ({"status": "ok", "items": [{"opcode": None}]}, False),
        ({"status": "ok", "items": [{"parameter_types": [1]}]}, False),
        ({"status": "ok", "items": None}, False),
        ({"status": "ok", "items": [None]}, False),
        ({"status": "success", "items": []}, False),
    ]
    for value, valid in cases:
        assert original.is_valid(value) == transformed.is_valid(value) == valid
        if valid:
            assert tool.fn_metadata.convert_result(value).structured_content == value
        else:
            with pytest.raises(ValidationError):
                tool.fn_metadata.convert_result(value)


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "json",
        "source",
        "version",
        "schema",
        "digest",
        "oversize",
        "old_format",
        "titled_format",
    ],
)
def test_invalid_or_stale_schema_cache_falls_back_to_current_contract(tmp_path, fault):
    from droidasc_mcp.tool_registry import (
        ToolRegistry,
        compiled_schemas,
        contract_schema,
        schema_document,
        schemas_digest,
    )

    path = tmp_path / "output_schemas.json"
    if fault != "missing":
        document = schema_document()
        if fault == "source":
            document["contracts_sha256"] = "0" * 64
        if fault == "version":
            document["pydantic_version"] = "0.invalid"
        if fault == "schema":
            document["schemas"].pop("DexResult")
        if fault == "digest":
            document["schemas_sha256"] = "0" * 64
        if fault == "titled_format":
            document["schema"] = 2
        if fault == "old_format":
            document["schema"] = 1
            for name in ("DexResult", "DexReferencePage"):
                document["schemas"][name]["properties"]["items"]["items"] = {
                    "$ref": "#/$defs/DexRow"
                }
            document["schemas_sha256"] = schemas_digest(document["schemas"])
        encoded = (
            "{"
            if fault == "json"
            else " " * (512 * 1024 + 1)
            if fault == "oversize"
            else json.dumps(document)
        )
        path.write_text(encoded, encoding="utf-8")
    assert compiled_schemas(path) is None
    registry = ToolRegistry(schema_path=path)
    registry.tool(annotations=None)(output)
    assert registry.tools[0].output_schema == contract_schema(contracts.DexResult)
    assert registry.tools[0].fn_metadata.convert_result(output()).structured_content == output()


def test_registration_preserves_context_and_input_validation():
    from typing import Annotated

    from mcp.server.mcpserver import Context
    from pydantic import Field

    from droidasc_mcp.tool_registry import ToolRegistry

    def contextual(value: Annotated[int, Field(gt=0)], ctx: Context) -> contracts.DexResult:
        return {"status": "ok"}

    registry = ToolRegistry()
    registry.tool(annotations=None)(contextual)
    tool, expected = registry.tools[0], Tool.from_function(contextual)
    assert tool.parameters == expected.parameters
    assert tool.context_kwarg == expected.context_kwarg == "ctx"
    assert tool.fn_metadata.validate_arguments({"value": 1}) == {"value": 1}
    with pytest.raises(ValidationError):
        tool.fn_metadata.validate_arguments({"value": 0})


def test_contract_source_hash_is_newline_independent(tmp_path, monkeypatch):
    from pathlib import Path

    from droidasc_mcp.tool_registry import compiled_schemas, contracts_digest

    original = Path(contracts.__file__)
    expected = contracts_digest()
    expected_schemas = compiled_schemas()
    windows = tmp_path / "contracts.py"
    windows.write_bytes(original.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    monkeypatch.setattr(contracts, "__file__", str(windows))
    assert contracts_digest() == expected
    assert compiled_schemas() == expected_schemas


def test_registry_rejects_undeclared_contracts_instead_of_dropping_validation():
    from droidasc_mcp.tool_registry import ToolRegistry

    def untyped() -> dict:
        return {}

    registry = ToolRegistry()
    with pytest.raises(TypeError, match="declared object output contracts"):
        registry.tool(annotations=None)(untyped)
    assert registry.tools == []
