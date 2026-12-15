"""Structured application service exposed by MCP tools."""

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, version

from . import __version__
from .config import Settings
from .reference_cache import MAX_ENTRY_BYTES, MAX_SESSION_BYTES
from .reference_cursor import MAX_CURSOR_LENGTH
from .reference_page import selected_query
from .runner import DroidAscRunner, ReferenceKind
from .rust_backend import LIMITATION, TESTED_COMMIT, RustAscRunner
from .sessions import DexSessions

# The complement of the DEX 040+ SimpleName ranges avoids expanding most of the
# BMP for each descriptor pattern at import time in CPython's regex compiler.
_DEX_SIMPLE_NAME = (
    r"[^\x00-\x1f\x21-\x23\x25-\x2c\x2e-\x2f\x3a-\x40\x5b-\x5e\x60\x7b-\x9f"
    r"\u200b-\u200f\u2028-\u202e\ud800-\udfff\ufff0-\uffff]+"
)
_DEX_MEMBER_NAME = rf"(?:{_DEX_SIMPLE_NAME}|<{_DEX_SIMPLE_NAME}>)"
_DEX_CLASS_NAME = rf"L{_DEX_SIMPLE_NAME}(?:/{_DEX_SIMPLE_NAME})*;"
_DEX_VALUE_TYPE = rf"\[{{0,255}}(?:[ZBCSIJFD]|{_DEX_CLASS_NAME})"
_DEX_PROTOTYPE = rf"\((?:{_DEX_VALUE_TYPE})*\)(?:V|{_DEX_VALUE_TYPE})"
_EXACT_MEMBER_NAME = re.compile(_DEX_MEMBER_NAME)
_EXACT_FIELD_TYPE = re.compile(_DEX_VALUE_TYPE)
_EXACT_CLASS_TYPE = re.compile(_DEX_CLASS_NAME)
_EXACT_DYNAMIC_TYPE = re.compile(rf"(?:V|{_DEX_VALUE_TYPE})")
_EXACT_METHOD_PROTO = re.compile(_DEX_PROTOTYPE)
_EXACT_FIELD = re.compile(rf"({_DEX_CLASS_NAME})->{_DEX_MEMBER_NAME}:{_DEX_VALUE_TYPE}")
_EXACT_METHOD = re.compile(rf"({_DEX_CLASS_NAME})->{_DEX_MEMBER_NAME}{_DEX_PROTOTYPE}")


class DroidAscService:
    def __init__(self, settings: Settings, runner: DroidAscRunner | None = None) -> None:
        self.settings = settings
        self.runner = runner or DroidAscRunner(settings)
        self.rust_runner = RustAscRunner(settings)
        self.rust_runner._slots = self.runner._slots
        self.sessions = DexSessions(settings, self.runner)

    def close(self):
        self.sessions.shutdown()

    def _backend(self, backend):
        if backend == "droidasc":
            return self.runner
        if backend == "rust_asc":
            if not self.settings.rust_asc_executable:
                raise ValueError("rust_ASC is not configured; set DROIDASC_MCP_RUST_ASC")
            return self.rust_runner
        raise ValueError("backend must be droidasc or rust_asc")

    def open_dex_session(self, dex_paths):
        return self.sessions.open(self.settings.validate_dex_paths(dex_paths))

    def list_dex_sources(self, session_id, *, offset=0, limit=100):
        return self.sessions.list_dex_sources(session_id, offset=offset, limit=limit)

    def load_artifact(
        self, path, *, max_uncompressed_bytes=128 * 1024**2, module=None, include_embedded_dex=False
    ):
        from .archive_errors import ArchiveError
        from .container_policy import module_selection, validate_budget, validate_embedded_dex_scope

        path = self.settings.validate_entry_input(path)
        budget = validate_budget(max_uncompressed_bytes, self.settings)
        kind = path.suffix.lower()[1:]
        selection = module_selection(kind, module)
        try:
            validate_embedded_dex_scope(kind, include_embedded_dex)
        except ArchiveError as exc:
            return {"status": "error", "code": exc.code, "message": str(exc)}
        return self.sessions.load_artifact(
            path, budget=budget, module=selection, include_embedded_dex=include_embedded_dex
        )

    def close_artifact(self, analysis_id):
        result = self.sessions.close(analysis_id)
        return {
            "analysis_id": analysis_id,
            "closed": result["status"] == "ok",
            "cleanup_pending": result.get("cleanup_pending", False),
        }

    def open_split(self, analysis_id, split_path):
        return self.sessions.open_split(analysis_id, split_path)

    def open_dex_entry(self, analysis_id, path):
        return self.sessions.open_dex_entry(analysis_id, path)

    def open_split_set(self, analysis_id, split_paths):
        return self.sessions.open_split_set(analysis_id, split_paths)

    def query_artifact(self, analysis_id, **query):
        return self.sessions.query_artifact(analysis_id, query)

    def inspect_artifact(self, artifact_path, **query):
        from .containers import validate_budget

        path = self.settings.validate_artifact(artifact_path)
        validate_budget(query.get("max_uncompressed_bytes", 128 * 1024**2), self.settings)
        if type(query.get("include_summary", False)) is not bool:
            raise ValueError("include_summary must be a boolean")
        if query.get("compare_to"):
            query["compare_to"] = str(self.settings.validate_artifact(query["compare_to"]))
            if query.get("class_query") is not None or query.get("class_prefix") is not None:
                raise ValueError("Class filters select inventory, not revision comparison")
        for key in ("class_query", "class_prefix"):
            if query.get(key) is not None and not isinstance(query[key], str):
                raise ValueError(f"{key} must be a literal string")
        if query.get("class_prefix"):
            query["class_prefix"] = _normalize_class_prefix(query["class_prefix"])
        return self.runner.query_archive(path, {"operation": "artifact_inventory", **query})

    def open_artifact_session(
        self, artifact_path, *, max_uncompressed_bytes=128 * 1024**2, module=None
    ):
        from .containers import validate_budget

        path = self.settings.validate_artifact(artifact_path)
        budget = validate_budget(max_uncompressed_bytes, self.settings)
        return self.sessions.open([], artifact=path, budget=budget, module=module)

    def query_dex_session(self, session_id, *, platform_analysis_id=None, **query):
        reference_format = query.pop("reference_format", "flat")
        cursor = query.pop("cursor", None)
        class_scope = query.pop("class_scope", None)
        if class_scope is not None and (
            class_scope not in {"auto", "dex", "jvm", "all"}
            or query.get("operation") not in {"list_classes", "search_classes"}
        ):
            raise ValueError("class_scope requires class listing or search")
        if reference_format not in {"flat", "grouped"}:
            raise ValueError("reference_format must be flat or grouped")
        if cursor is not None and (
            reference_format != "grouped"
            or not isinstance(cursor, str)
            or not 1 <= len(cursor) <= MAX_CURSOR_LENGTH
        ):
            raise ValueError("cursor requires grouped references and a bounded nonempty string")
        query = _normalize_dex_query(query)
        if platform_analysis_id is not None:
            if (
                not isinstance(platform_analysis_id, str)
                or not platform_analysis_id
                or query.get("operation") != "get_class_hierarchy"
                or query.get("hierarchy_view") != "navigation"
                or class_scope is not None
                or reference_format != "flat"
            ):
                return {
                    "status": "error",
                    "code": "invalid_query",
                    "message": "platform_analysis_id requires hierarchy_view=navigation",
                }
            return self.sessions.query_platform_hierarchy(session_id, platform_analysis_id, query)
        if reference_format == "grouped":
            if not selected_query(query):
                raise ValueError("grouped format requires an instruction reference operation")
            if type(query.get("offset", 0)) is not int or query.get("offset", 0) != 0:
                raise ValueError("grouped references use cursor rather than offset")
            limit = query.get("limit", 200)
            if type(limit) is not int or limit <= 0:
                raise ValueError("limit must be a positive integer")
            query.update(reference_format="grouped", cursor=cursor, offset=0, limit=limit)
        if class_scope is not None:
            return self.sessions.query(session_id, query, class_scope=class_scope)
        return self.sessions.query(session_id, query)

    def diff_dex_sessions(
        self,
        old_session_id,
        new_session_id,
        *,
        kind="all",
        change="all",
        offset=0,
        limit=100,
        comparison="declarations",
        method_descriptor=None,
    ):
        if method_descriptor is not None and comparison != "method_locations":
            raise ValueError("method_descriptor requires comparison=method_locations")
        if comparison == "method_locations":
            if not isinstance(method_descriptor, str) or not _EXACT_METHOD.fullmatch(
                method_descriptor
            ):
                raise ValueError("method_locations requires a full method_descriptor")
            if kind not in {"all", "method"} or change not in {
                "all",
                "added",
                "removed",
                "modified",
            }:
                raise ValueError("Select kind=method or all and a location change filter")
        elif comparison == "method_instructions":
            if kind not in {"all", "method"} or change not in {
                "all",
                "added",
                "removed",
                "modified",
                "indeterminate",
            }:
                raise ValueError("Select kind=method or all and a method instruction change filter")
        elif comparison == "declaration_attributes":
            if kind not in {"all", "class", "method", "field"} or change not in {
                "all",
                "added",
                "removed",
                "modified",
            }:
                raise ValueError("Select a declaration kind and attributes change filter")
        elif comparison != "declarations":
            raise ValueError("Unknown revision comparison mode")
        elif kind not in {"all", "class", "method", "field"} or change not in {
            "all",
            "added",
            "removed",
        }:
            raise ValueError("Select a declaration kind and added/removed change filter")
        offset, limit = self.runner._page_bounds(offset, limit)
        query = {"kind": kind, "change": change, "offset": offset, "limit": limit}
        if comparison != "declarations":
            query["comparison"] = comparison
        if method_descriptor is not None:
            query["method_descriptor"] = method_descriptor
        return self.sessions.compare(old_session_id, new_session_id, query)

    def diff_artifact_classes(
        self, left_analysis_id, right_analysis_id, *, offset=0, limit=200, view="origins"
    ):
        return self.sessions.compare_artifact_classes(
            left_analysis_id, right_analysis_id, {"offset": offset, "limit": limit, "view": view}
        )

    def diff_artifact_entries(
        self, left_analysis_id, right_analysis_id, *, prefix, change, offset, limit
    ):
        return self.sessions.compare_artifact_entries(
            left_analysis_id,
            right_analysis_id,
            {"prefix": prefix, "change": change, "offset": offset, "limit": limit},
        )

    def secret_candidates(
        self,
        session_id,
        *,
        pattern="all",
        max_scan_bytes=64 * 1024**2,
        offset=0,
        limit=100,
        include_values=False,
    ):
        from .review import PATTERNS

        if pattern not in PATTERNS:
            raise ValueError("Unknown candidate pattern")
        if type(include_values) is not bool:
            raise ValueError("include_values must be a boolean")
        if type(max_scan_bytes) is not int or not 1 <= max_scan_bytes <= 256 * 1024**2:
            raise ValueError("max_scan_bytes must be within 1 byte and 256 MiB")
        offset, limit = self.runner._page_bounds(offset, limit)
        return self.sessions.query(
            session_id,
            {
                "operation": "secret_candidates",
                "pattern": pattern,
                "include_values": include_values,
                "max_scan_bytes": max_scan_bytes,
                "offset": offset,
                "limit": limit,
            },
        )

    def ping(self) -> dict[str, object]:
        try:
            engine_version = version("droidasc")
        except PackageNotFoundError:
            engine_version = "not-installed"
        return {
            "status": "ok",
            "server": "droidasc-mcp",
            "server_version": __version__,
            "droidasc_version": engine_version,
            "allowed_roots": [str(path) for path in self.settings.allowed_roots],
            "timeout_seconds": self.settings.timeout_seconds,
            "max_parallel": self.settings.max_parallel,
            "max_worker_memory_bytes": self.settings.max_worker_memory_bytes,
            "max_page_size": self.settings.max_page_size,
            "artifact_inputs": {
                "dex_sessions": [
                    "apk",
                    "jar",
                    "zip",
                    "aar_classes_jar",
                    "aab_selected_module",
                    "aab_explicit_module_union",
                    "apks",
                    "xapk",
                ],
                "direct_dex_paths": "arbitrary_case_insensitive_dex_suffix",
                "inventory_only": ["jvm_classes", "nested_apk_splits"],
                "signing": "v1_v2_v3_v31_certificate_inventory_without_signature_verification",
                "v31": "certificate_inventory_without_signature_verification",
                "revision_diff": "class_method_field_identities_only",
                "secret_candidates": "fixed_patterns_in_dex_string_pools_redacted_unless_opted_in",
            },
            "rust_backend": {
                "configured": self.settings.rust_asc_executable is not None,
                "tested_commit": TESTED_COMMIT,
                "operations": ["get_manifest", "list_classes", "get_class_source", "find_refs"],
                "reference_kinds": ["string", "type", "method", "field"],
                "default": False,
                "limitation": LIMITATION,
            },
            "method_backend": {
                "configured": True,
                "backend": "native-dex",
                "requires_java": False,
                "optional_baksmali": {
                    "configured": self.settings.smali_home is not None,
                    "required_java": "JDK 17+",
                    "selection": "source_format=baksmali; auto uses ASC Smali",
                },
                "dex_source_formats": ["auto", "smali", "pseudocode", "baksmali"],
                "vineflower_configured": self.settings.vineflower_jar is not None,
                "operations": [
                    "list_methods",
                    "get_method_source",
                    "find_method_refs",
                    "get_method_calls",
                    "get_call_graph",
                    "find_field_refs",
                    "find_string_refs",
                    "search_refs",
                    "find_type_refs",
                    "build_xref_index",
                    "search_members",
                    "search_strings",
                    "search_classes",
                    "get_class_outline",
                    "get_class_hierarchy",
                    "get_method_relationships",
                    "get_declaration_metadata",
                    "find_annotation_declarations",
                    "get_string_constants",
                    "search_method_bodies",
                    "disassemble_method",
                ],
                "identity": "full_dex_method_descriptor",
                "field_identity": "full_dex_field_descriptor",
                "explicit_smali_backend": "droidasc",
            },
            "dex_sessions": {
                **self.sessions.status(),
                "max_count": self.settings.max_dex_sessions,
                "idle_ttl_seconds": self.settings.dex_session_ttl_seconds,
                "max_disk_bytes": self.settings.max_dex_session_bytes,
                "reuse": "validated_dex_bundle",
                "optional_index": "explicit_build_or_broad_type_or_graph_search",
                "index_persistence": "session_lifetime",
                "max_index_bytes_per_session": self.settings.max_xref_index_bytes,
                "memory_page_cache_bytes_per_session": 4 * 1024**2,
                "memory_page_cache_max_entries": 32,
                "selected_reference_cache": {
                    "enabled": True,
                    "max_bytes": MAX_SESSION_BYTES,
                    "max_entry_bytes": MAX_ENTRY_BYTES,
                    "scope": "session_selected_reference_sets_within_session_disk_budget",
                },
                "durable_index_cache": {
                    "enabled": self.settings.xref_cache_dir is not None,
                    "max_bytes": self.settings.max_xref_cache_bytes,
                    "idle_ttl_seconds": self.settings.xref_cache_ttl_seconds,
                    "scope": "content_and_backend_identity_across_sessions_and_restarts",
                },
            },
        }

    def apk_info(self, apk_path: str, *, include_sha256: bool = True) -> dict[str, object]:
        apk = self.settings.validate_apk(apk_path)
        return self.runner.apk_info(apk, include_sha256)

    def query_archive(self, apk_path: str, **query) -> dict[str, object]:
        apk = self.settings.validate_entry_input(apk_path)
        return self.runner.query_archive(apk, query)

    def analyze_dex(self, dex_paths: list[str], **query) -> dict[str, object]:
        paths = self.settings.validate_dex_paths(dex_paths)
        normalized = _normalize_dex_query(query)
        if normalized["operation"] in {
            "get_class_source",
            "get_class_source_metadata",
            "get_method_source",
            "find_refs",
        }:
            physical = False
            for path in paths:
                with path.open("rb") as stream:
                    physical |= stream.read(8) == b"dex\n041\0"
            if physical:
                opened = self.sessions.open(paths)
                if opened.get("status") != "ok":
                    return opened
                key = opened["session_id"]
                try:
                    result = self.sessions.query(key, normalized)
                    result.pop("session_id", None)
                    return result
                finally:
                    self.sessions.close(key)
        return self.runner.analyze_dex(paths, normalized)

    def get_manifest(
        self, apk_path: str, *, offset: int, limit: int, backend: str = "droidasc"
    ) -> dict[str, object]:
        apk = self.settings.validate_apk(apk_path)
        page = self._backend(backend).get_manifest(apk, offset=offset, limit=limit)
        result = page.as_dict()
        result.update({"apk_path": str(apk), "xml": "\n".join(page.items)})
        result.pop("items")
        result["backend"] = backend
        return result

    def list_classes(
        self,
        apk_path: str,
        *,
        prefix: str | None,
        threads: int,
        offset: int,
        limit: int,
        backend: str = "droidasc",
    ) -> dict[str, object]:
        apk = self.settings.validate_apk(apk_path)
        page = self._backend(backend).list_classes(
            apk,
            prefix=prefix,
            threads=threads,
            offset=offset,
            limit=limit,
        )
        result = page.as_dict()
        result["apk_path"] = str(apk)
        result["backend"] = backend
        return result

    def get_class_source(
        self,
        apk_path: str,
        *,
        class_name: str,
        threads: int,
        offset: int,
        limit: int,
        backend: str = "droidasc",
    ) -> dict[str, object]:
        apk = self.settings.validate_apk(apk_path)
        descriptor = _normalize_class_name(class_name)
        page = self._backend(backend).get_class_source(
            apk,
            class_name=descriptor,
            threads=threads,
            offset=offset,
            limit=limit,
        )
        result = page.as_dict()
        result.update(
            {
                "apk_path": str(apk),
                "class_name": descriptor,
                "source": "\n".join(page.items),
            }
        )
        result.pop("items")
        result["backend"] = backend
        return result

    def find_refs(
        self,
        apk_path: str,
        *,
        kind: ReferenceKind,
        value: str | None,
        class_name: str | None,
        fuzzy_class: bool,
        threads: int,
        offset: int,
        limit: int,
        backend: str = "droidasc",
    ) -> dict[str, object]:
        apk = self.settings.validate_apk(apk_path)
        if kind in {"method", "field"} and class_name is not None and not fuzzy_class:
            class_name = _normalize_class_name(class_name)
        value = _normalize_reference_value(kind, value)
        result = self._backend(backend).find_refs(
            apk,
            kind=kind,
            value=value,
            class_name=class_name,
            fuzzy_class=fuzzy_class,
            threads=threads,
            offset=offset,
            limit=limit,
        )
        result["apk_path"] = str(apk)
        result["kind"] = kind
        result["backend"] = backend
        return result


def _normalize_dex_query(query):
    operation = query.get("operation")
    annotation_type = query.pop("annotation_type", None)
    declaration_kind = query.pop("declaration_kind", "all")
    visibility = query.pop("visibility", "all")
    if operation == "find_annotation_declarations":
        if not isinstance(annotation_type, str) or not annotation_type.strip():
            raise ValueError("annotation_type requires an exact DEX annotation class name")
        annotation_type = _normalize_class_name(annotation_type)
        if not re.fullmatch(_DEX_CLASS_NAME, annotation_type):
            raise ValueError("annotation_type requires an exact DEX annotation class name")
        if declaration_kind not in ("all", "class", "field", "method", "parameter"):
            raise ValueError("Invalid annotation declaration kind")
        if visibility not in ("all", "build", "runtime", "system"):
            raise ValueError("Invalid DEX annotation visibility")
        if query.get("fuzzy_class") or any(
            query.get(key) is not None
            for key in ("class_name", "prefix", "value", "method_descriptor", "field_descriptor")
        ):
            raise ValueError("Use only annotation_type, declaration_kind and visibility to filter")
        query.update(
            annotation_type=annotation_type,
            declaration_kind=declaration_kind,
            visibility=visibility,
        )
    elif annotation_type is not None or declaration_kind != "all" or visibility != "all":
        raise ValueError("Annotation filters require find_annotation_declarations")
    dynamic_kind = query.get("dynamic_reference_kind")
    if operation == "find_dynamic_refs" or dynamic_kind is not None:
        patterns = {
            "method": _EXACT_METHOD,
            "field": _EXACT_FIELD,
            "prototype": _EXACT_METHOD_PROTO,
            "type": _EXACT_DYNAMIC_TYPE,
        }
        pattern = patterns.get(dynamic_kind) if isinstance(dynamic_kind, str) else None
        value = query.get("value")
        if (
            operation != "find_dynamic_refs"
            or pattern is None
            or not isinstance(value, str)
            or pattern.fullmatch(value) is None
        ):
            raise ValueError("Dynamic references require an exact Dalvik descriptor for its kind")
    page_unit = query.pop("page_unit", None)
    if page_unit is not None:
        if (
            operation not in {"get_class_source", "get_class_source_metadata", "get_class_smali"}
            or page_unit not in ("lines", "characters")
            or query.get("class_source_complete") is True
        ):
            raise ValueError("page_unit=lines or characters requires paged class source")
        if page_unit == "characters":
            query["page_unit"] = page_unit
    link_index, link_field = query.pop("link_index", None), query.pop("link_field", None)
    if link_index is not None or link_field is not None:
        from .source_metadata import LINK_TEXT_FIELDS

        if (
            operation != "get_class_source_metadata"
            or type(link_index) is not int
            or link_index < 0
            or (link_field is not None and link_field not in LINK_TEXT_FIELDS)
        ):
            raise ValueError("link_index and link_field require an exact class source link")
        query.update(page_unit="characters", link_index=link_index, link_field=link_field or "name")
    include_strings = query.pop("include_string_values", None)
    if include_strings is not None:
        if operation != "find_string_refs" or type(include_strings) is not bool:
            raise ValueError("include_string_values requires a boolean and find_string_refs")
        if not include_strings:
            query["include_string_values"] = False
    entry, index = query.get("dex_entry"), query.get("string_index")
    if operation == "search_members" and entry is not None and index is None:
        if not isinstance(entry, str) or not entry or query.get("member_match") != "exact_name":
            raise ValueError("A DEX entry requires search_members with member_match=exact_name")
    elif entry is not None or index is not None or operation == "read_dex_string":
        if (
            operation not in {"read_dex_string", "find_string_refs"}
            or not isinstance(entry, str)
            or not entry
            or type(index) is not int
            or index < 0
        ):
            raise ValueError("An exact DEX string requires both dex_entry and string_index")
        if query.get("value") is not None or query.get("case_sensitive") is False:
            raise ValueError("An exact DEX string does not accept value or case-insensitive search")
    if operation == "read_dex_string":
        offset = query.setdefault("character_offset", 0)
        limit = query.setdefault("max_characters", 16_384)
        if type(offset) is not int or offset < 0 or type(limit) is not int or limit < 1:
            raise ValueError("DEX string pages require a nonnegative offset and a positive limit")
    payload_at = query.pop("payload_at", None)
    if payload_at is not None:
        if operation != "disassemble_method" or type(payload_at) is not int or payload_at < 0:
            raise ValueError("payload_at requires a nonnegative offset and disassemble_method")
        query["payload_at"] = payload_at
    exact_methods = {
        "get_method_source",
        "find_method_refs",
        "get_method_calls",
        "get_call_graph",
        "disassemble_method",
        "get_method_relationships",
    }
    named_method = query.get("method_name") is not None
    declaration_metadata = operation == "get_declaration_metadata"
    if declaration_metadata:
        if (
            not query.get("class_name")
            or named_method
            or query.get("fuzzy_class")
            or query.get("value") is not None
            or query.get("prefix") is not None
            or query.get("field_access", "all") != "all"
        ):
            raise ValueError("get_declaration_metadata requires an exact class_name")
        if query.get("method_descriptor") is not None and query.get("field_descriptor") is not None:
            raise ValueError("Select a method_descriptor or field_descriptor, not both")
    if operation == "get_method_relationships" and (
        named_method or query.get("fuzzy_class") or query.get("value") or query.get("prefix")
    ):
        raise ValueError("get_method_relationships requires one full method_descriptor")
    declaration_view = query.pop("declaration_view", "relationships")
    if declaration_view != "relationships":
        if (
            declaration_view not in ("superclass", "interfaces", "class_interfaces")
            or operation != "get_method_relationships"
        ):
            raise ValueError(
                "declaration_view requires get_method_relationships with "
                "superclass, interfaces, or class_interfaces"
            )
        query["declaration_view"] = declaration_view
    reference_view = query.pop("reference_view", "operand")
    if reference_view != "operand":
        if (
            reference_view != "declaration_candidates"
            or operation != "find_method_refs"
            or not query.get("method_descriptor")
            or named_method
        ):
            raise ValueError(
                "reference_view=declaration_candidates requires find_method_refs "
                "with one full method_descriptor"
            )
        query["reference_view"] = reference_view
    if named_method:
        if operation not in exact_methods:
            raise ValueError("method_name requires an exact method operation")
        name = query["method_name"]
        if not isinstance(name, str) or not _EXACT_MEMBER_NAME.fullmatch(name):
            raise ValueError("method_name must be a nonempty exact DEX member name")
        if not query.get("class_name") or query.get("fuzzy_class"):
            raise ValueError("method_name requires an exact class_name")
        if query.get("method_descriptor") is not None:
            raise ValueError("Use method_name or a full method_descriptor, not both")
    discoveries = {
        "search_members",
        "search_strings",
        "search_classes",
        "search_method_bodies",
        "search_refs",
        "find_string_refs",
    }
    if type(query.get("case_sensitive", True)) is not bool:
        raise ValueError("case_sensitive must be a boolean")
    modes = {"descriptor", "name"}
    if operation in {"search_members", "search_refs"}:
        modes.add("exact_name")
    if operation == "search_refs":
        modes.add("prototype")
    if query.get("member_match", "descriptor") not in modes:
        raise ValueError("Unsupported member_match for this operation")
    if query.get("member_match", "descriptor") != "descriptor" and operation not in {
        "search_members",
        "search_refs",
    }:
        raise ValueError("member_match requires search_members or search_refs")
    if operation == "search_refs":
        if query.get("kind") not in {"method", "field"} or not (
            query.get("value") or query.get("class_name")
        ):
            raise ValueError("search_refs requires kind=method or field and value or class_name")
        if query.get("method_descriptor") or query.get("field_descriptor"):
            raise ValueError("search_refs uses value, not an exact descriptor parameter")
        if query.get("kind") == "field" and query.get("member_match") == "prototype":
            raise ValueError("prototype matching requires kind=method")
        if query.get("class_name") and query.get("fuzzy_class"):
            query["class_name"] = query["class_name"].replace(".", "/")
    if (
        query.get("target_descriptor") is not None
        and operation != "search_refs"
        and not named_method
    ):
        raise ValueError("target_descriptor requires search_refs or method_name")
    if query.get("target_descriptor") is not None:
        pattern = (
            _EXACT_METHOD_PROTO if named_method or query["kind"] == "method" else _EXACT_FIELD_TYPE
        )
        if not pattern.fullmatch(query["target_descriptor"]):
            raise ValueError("target_descriptor requires an exact method prototype or field type")
    if not query.get("case_sensitive", True) and operation not in discoveries:
        raise ValueError("case_sensitive requires a discovery operation")
    if operation in {
        "get_class_outline",
        "get_class_hierarchy",
        "get_string_constants",
        "get_class_source_metadata",
        "get_class_smali",
    }:
        if not query.get("class_name") or query.get("fuzzy_class"):
            raise ValueError(f"{operation} requires an exact class_name")
        if query.get("method_descriptor") or query.get("value"):
            raise ValueError(f"{operation} does not accept method_descriptor or value")
    hierarchy_view = query.pop("hierarchy_view", "direct")
    if hierarchy_view != "direct":
        if hierarchy_view != "navigation" or operation != "get_class_hierarchy":
            raise ValueError("hierarchy_view=navigation requires get_class_hierarchy")
        query["hierarchy_view"] = hierarchy_view
    if operation in {"search_classes", "search_method_bodies"}:
        if not query.get("value"):
            raise ValueError(f"{operation} requires a nonempty literal value")
        if query.get("method_descriptor") or query.get("fuzzy_class"):
            raise ValueError(f"{operation} uses literal value and optional exact class_name")
    body_scope = query.pop("body_search_scope", "instruction")
    if body_scope != "instruction":
        if body_scope != "call_site" or operation != "search_method_bodies":
            raise ValueError("body_search_scope=call_site requires search_method_bodies")
        query["body_search_scope"] = body_scope
    prefix_case_sensitive = query.pop("prefix_case_sensitive", True)
    if type(prefix_case_sensitive) is not bool or (
        not prefix_case_sensitive and operation not in {"list_classes", "search_classes"}
    ):
        raise ValueError("prefix_case_sensitive requires a boolean and class listing or search")
    if operation in {"list_classes", "search_classes"} and query.get("prefix"):
        query["prefix"] = _normalize_class_prefix(query["prefix"])
        if not prefix_case_sensitive:
            query["prefix_case_sensitive"] = False
    graph_format = query.pop("graph_format", "bounded")
    if operation == "get_call_graph":
        if graph_format not in {"bounded", "paged", "dynamic"}:
            raise ValueError("graph_format must be bounded, paged or dynamic")
        query["graph_format"] = graph_format
        for key, default, maximum in (
            ("depth", 2, 5),
            ("max_nodes", 200, 500),
            ("max_edges", 500, 1000),
        ):
            value = query.setdefault(key, default)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{key} must be an integer between 1 and {maximum}")
        if query.setdefault("direction", "both") not in {"incoming", "outgoing", "both"}:
            raise ValueError("direction must be incoming, outgoing, or both")
        if graph_format != "bounded":
            offset, limit = query.setdefault("offset", 0), query.setdefault("limit", 200)
            if type(offset) is not int or offset < 0 or type(limit) is not int or limit < 1:
                raise ValueError("paged graphs require a nonnegative offset and positive limit")
        elif query.get("offset", 0) != 0:
            raise ValueError("get_call_graph uses graph budgets rather than offset pagination")
        if query.get("fuzzy_class"):
            raise ValueError("get_call_graph requires an exact method descriptor")
    elif graph_format != "bounded":
        raise ValueError("graph_format requires get_call_graph")
    if query.get("operation") == "search_strings":
        if not query.get("value"):
            raise ValueError("search_strings requires a nonempty literal value")
        if query.get("class_name") or query.get("method_descriptor") or query.get("fuzzy_class"):
            raise ValueError("search_strings searches the DEX string pool, not a class or method")
    if operation == "find_string_refs":
        if index is None and not query.get("value"):
            raise ValueError(
                "find_string_refs requires a nonempty literal value or an exact DEX string"
            )
        if any(
            query.get(key)
            for key in (
                "class_name",
                "method_descriptor",
                "field_descriptor",
                "type_descriptor",
                "fuzzy_class",
                "prefix",
            )
        ):
            raise ValueError("find_string_refs uses literal value across supplied DEX methods")
        if query.get("kind", "string") != "string":
            raise ValueError("find_string_refs requires kind=string")
    if query.get("operation") == "search_members":
        if query.get("kind") not in {"method", "field"}:
            raise ValueError("search_members requires kind=method or field")
        if query.get("method_descriptor") or query.get("fuzzy_class"):
            raise ValueError("search_members uses literal value and optional exact class_name")
        if query.get("member_match") == "exact_name" and not query.get("value"):
            raise ValueError("exact_name member search requires a nonempty value")
    type_match = query.get("type_match", "exact")
    if type_match not in {"exact", "substring", "regex"}:
        raise ValueError("type_match must be exact, substring, or regex")
    operand = operation == "find_type_refs" and query.get("type_relation") == "operand"
    array_scope = query.pop("type_array_scope", "exact")
    if array_scope != "exact":
        if array_scope != "include_components" or operation != "find_type_refs" or operand:
            raise ValueError("include_components requires indexed type references, not operands")
        descriptor = query.get("type_descriptor")
        if not isinstance(descriptor, str) or not _EXACT_CLASS_TYPE.fullmatch(descriptor):
            raise ValueError("include_components requires a non-array DEX class descriptor")
        query["type_array_scope"] = array_scope
    if type_match != "exact" and not operand:
        raise ValueError(
            f"type_match={type_match} requires find_type_refs with type_relation=operand"
        )
    if query.get("operation") == "find_type_refs":
        descriptor = query.get("type_descriptor")
        if operand:
            if not isinstance(descriptor, str) or not descriptor or descriptor.isspace():
                raise ValueError("type_descriptor requires a nonempty type selector")
            if type_match == "regex":
                from .type_patterns import compile_type_pattern

                compile_type_pattern(descriptor)
            else:
                descriptor = descriptor.replace(".", "/")
                if (
                    type_match == "exact"
                    and "." in query["type_descriptor"]
                    and not descriptor.startswith("[")
                    and not (descriptor.startswith("L") and descriptor.endswith(";"))
                ):
                    descriptor = "L" + descriptor + ";"
            query["type_descriptor"] = descriptor
            if type_match == "exact" and any(char in descriptor for char in "*?\\^|"):
                raise ValueError("type_descriptor requires an exact DEX type")
            if query.get("value") or query.get("prefix"):
                raise ValueError("operand queries use type_descriptor only")
        if type_match == "exact" and (
            not descriptor or not _EXACT_FIELD_TYPE.fullmatch(descriptor)
        ):
            raise ValueError("type_descriptor requires an exact DEX type, not a fuzzy name")
        if query.get("method_descriptor") or query.get("class_name") or query.get("fuzzy_class"):
            raise ValueError("find_type_refs uses type_descriptor only")
    elif query.get("type_descriptor") or query.get("type_relation", "all") != "all":
        raise ValueError("type_descriptor and type_relation require find_type_refs")
    if query.get("type_relation", "all") not in {
        "all",
        "instruction",
        "declaration",
        "annotation",
        "operand",
    }:
        raise ValueError(
            "type_relation must be all, instruction, declaration, annotation, or operand"
        )
    if (
        operation == "find_field_refs"
        or declaration_metadata
        and query.get("field_descriptor") is not None
    ):
        descriptor = query.get("field_descriptor")
        match = descriptor and _EXACT_FIELD.fullmatch(descriptor)
        if not match:
            raise ValueError("field_descriptor requires the full DEX class->name:type identity")
        owner = match[1]
        if query.get("class_name") and _normalize_class_name(query["class_name"]) != owner:
            raise ValueError("class_name and field_descriptor refer to different classes")
        if query.get("method_descriptor") or query.get("fuzzy_class"):
            raise ValueError("find_field_refs requires an exact field, not a method or fuzzy class")
        query["class_name"] = owner
    elif query.get("field_descriptor") or (
        query.get("field_access", "all") != "all"
        and not (operation == "search_refs" and query.get("kind") == "field")
    ):
        raise ValueError("field_descriptor and field_access require find_field_refs")
    if query.get("field_access", "all") not in {"all", "read", "write"}:
        raise ValueError("field_access must be all, read, or write")
    if (operation in exact_methods and not named_method) or (
        declaration_metadata and query.get("method_descriptor") is not None
    ):
        descriptor = query.get("method_descriptor")
        match = descriptor and _EXACT_METHOD.fullmatch(descriptor)
        if not match:
            raise ValueError(
                "method_descriptor requires the full DEX class->name(args)return identity"
            )
        owner = match[1]
        if query.get("class_name") and _normalize_class_name(query["class_name"]) != owner:
            raise ValueError("class_name and method_descriptor refer to different classes")
        query["class_name"] = owner
    source_format = query.get("source_format", "auto")
    if source_format not in {"auto", "java", "smali", "baksmali", "pseudocode"}:
        raise ValueError("source_format must be auto, java, smali, baksmali, or pseudocode")
    if source_format in {"pseudocode", "java"} and operation != "get_method_source":
        raise ValueError("java and pseudocode require get_method_source")
    if source_format == "baksmali" and operation != "get_method_source":
        raise ValueError("source_format=baksmali requires get_method_source")
    if (
        query.get("debug_info")
        and operation != "get_class_smali"
        and (operation != "get_method_source" or source_format not in {"smali", "baksmali"})
    ):
        raise ValueError(
            "debug_info requires get_method_source with source_format=smali or baksmali"
        )
    if query.get("operation") == "find_refs":
        query["value"] = _normalize_reference_value(query.get("kind"), query.get("value"))
    if query.get("class_name") and (
        query.get("operation") in {"get_class_source", "list_methods", "get_method_source"}
        or not query.get("fuzzy_class", False)
    ):
        query["class_name"] = _normalize_class_name(query["class_name"])
    return query


def _normalize_reference_value(kind: str | None, value: str | None) -> str | None:
    if kind in {"extends", "impl"} and value is not None and value != "--gui":
        return _normalize_class_name(value)
    return value


def _normalize_class_name(value: str) -> str:
    value = value.strip().replace(".", "/")
    if not value:
        raise ValueError("class_name cannot be empty")
    if value.startswith("L") and value.endswith(";"):
        return value
    return f"L{value};"


def _normalize_class_prefix(prefix: str) -> str:
    if "." in prefix:
        return "L" + prefix.replace(".", "/")
    return prefix if prefix.startswith("L") else "L" + prefix
