"""Focused artifact tools must cover the complete native session surface."""

import hashlib
from dataclasses import replace

import pytest
from mcp import Client
from pydantic import ValidationError

from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService
from droidasc_mcp.tool_registry import ToolRegistry

CASES = [
    ("apk_get_dex_info", {}, "info"),
    ("apk_list_classes", {}, "list_classes"),
    ("apk_list_classes", {"query": "fixture"}, "search_classes"),
    ("apk_get_class_source", {"class_name": "fixture.C"}, "get_class_source"),
    (
        "apk_get_class_source",
        {"class_name": "fixture.C", "source_format": "baksmali"},
        "get_class_smali",
    ),
    ("apk_find_references", {"value": "pattern"}, "find_refs"),
    ("apk_get_dex_manifest", {}, "get_manifest"),
    ("apk_list_methods", {"class_name": "fixture.C"}, "list_methods"),
    ("apk_get_method_source", {"method_descriptor": "Lfixture/C;->m()V"}, "get_method_source"),
    (
        "apk_find_method_references",
        {"method_descriptor": "Lfixture/C;->m()V"},
        "find_method_refs",
    ),
    ("apk_get_method_calls", {"method_descriptor": "Lfixture/C;->m()V"}, "get_method_calls"),
    ("apk_get_call_graph", {"method_descriptor": "Lfixture/C;->m()V"}, "get_call_graph"),
    (
        "apk_find_dynamic_references",
        {"kind": "method", "descriptor": "Lfixture/C;->m()V"},
        "find_dynamic_refs",
    ),
    ("apk_find_field_references", {"field_descriptor": "Lfixture/C;->f:I"}, "find_field_refs"),
    ("apk_find_string_references", {"value": "a[b].*"}, "find_string_refs"),
    ("apk_search_references", {"kind": "method", "value": "m"}, "search_refs"),
    ("apk_find_type_references", {"type_descriptor": "Lfixture/C;"}, "find_type_refs"),
    ("apk_find_type_instructions", {"type_name": "fixture.C"}, "find_type_refs"),
    ("apk_build_xref_index", {}, "build_xref_index"),
    ("apk_search_members", {"kind": "method", "query": "m"}, "search_members"),
    ("apk_search_strings", {"query": "needle"}, "search_strings"),
    ("apk_read_dex_string", {"dex_entry": "classes.dex", "string_index": 0}, "read_dex_string"),
    ("apk_get_class_outline", {"class_name": "fixture.C"}, "get_class_outline"),
    ("apk_get_class_hierarchy", {"class_name": "fixture.C"}, "get_class_hierarchy"),
    (
        "apk_get_method_relationships",
        {"method_descriptor": "Lfixture/C;->m()V"},
        "get_method_relationships",
    ),
    ("apk_get_declaration_metadata", {"class_name": "fixture.C"}, "get_declaration_metadata"),
    (
        "apk_find_annotation_declarations",
        {"annotation_type": "Lfixture/Marker;"},
        "find_annotation_declarations",
    ),
    ("apk_get_string_constants", {"class_name": "fixture.C"}, "get_string_constants"),
    ("apk_search_method_bodies", {"query": "const-string"}, "search_method_bodies"),
    ("apk_disassemble_method", {"method_descriptor": "Lfixture/C;->m()V"}, "disassemble_method"),
    ("apk_get_class_source_metadata", {"class_name": "fixture.C"}, "get_class_source_metadata"),
]
FOCUSED_NAMES = {name for name, _, _ in CASES}


def test_focused_output_contract_is_narrow_but_preserves_diagnostics(settings):
    registry = ToolRegistry()
    build_server(settings, registry=registry)
    tools = {tool.name: tool for tool in registry.tools}
    tool = tools["apk_disassemble_method"]
    properties = tool.output_schema["properties"]
    assert "items" in properties and "groups" not in properties and "nodes" not in properties
    result = {
        "status": "ok",
        "items": [{"instruction_offset": 1, "opcode": "return-void", "future_operand": {"x": 1}}],
        "future_diagnostic": ["kept"],
    }
    assert tool.fn_metadata.convert_result(result).structured_content == result
    with pytest.raises(ValidationError):
        tool.fn_metadata.convert_result({"status": "ok", "items": [{"instruction_offset": "1"}]})
    legacy = tools["asc_query_dex_session"].output_schema["properties"]
    assert "groups" in legacy and "nodes" in legacy


def test_every_operation_has_a_focused_route(settings, monkeypatch):
    calls = []

    def query(self, key, **kwargs):
        calls.append((key, kwargs))
        return {"status": "ok"}

    monkeypatch.setattr(DroidAscService, "query_dex_session", query)
    registry = ToolRegistry()
    build_server(replace(settings, tool_profile="artifact"), registry=registry)
    tools = {tool.name: tool for tool in registry.tools}
    for name, args, operation in CASES:
        assert tools[name].fn(analysis_id="handle", **args) == {"status": "ok"}
        key, sent = calls[-1]
        assert key == "handle" and sent["operation"] == operation, name
        assert sent["offset"] == 0 and sent["limit"] == 200 and sent["threads"] == 8
        if "query" in args:
            assert sent["value"] == args["query"] and not sent["case_sensitive"]
    assert len({operation for _, _, operation in CASES}) == 30
    strings = next(query for _, query in calls if query["operation"] == "find_string_refs")
    assert strings["value"] == "a[b].*"
    operands = next(query for _, query in calls if query.get("type_relation") == "operand")
    assert operands["type_relation"] == "operand" and operands["type_match"] == "substring"


def test_focused_field_reference_selectors(settings, monkeypatch):
    calls = []

    def query(self, key, **kwargs):
        calls.append(kwargs)
        return {"status": "ok"}

    monkeypatch.setattr(DroidAscService, "query_dex_session", query)
    registry = ToolRegistry()
    build_server(settings, registry=registry)
    tool = next(t for t in registry.tools if t.name == "apk_find_field_references")
    identity = "Lexternal/Missing;->value:I"
    parts = {"class_name": "external.Missing", "field_name": "value", "field_type": "I"}
    assert tool.fn("handle", identity, field_access="write") == {"status": "ok"}
    assert tool.fn("handle", **parts, field_access="write") == {"status": "ok"}
    assert calls[0] == calls[1] and calls[1]["field_descriptor"] == identity
    with pytest.raises(ValueError, match="cannot be combined"):
        tool.fn("handle", identity, **parts)
    with pytest.raises(ValueError, match="all of class_name, field_name, field_type"):
        tool.fn("handle", class_name="external.Missing", field_name="value")
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("result", "hint_expected"),
    (
        ({"status": "ok", "total": 0, "items": []}, True),
        ({"status": "ok", "total": 43, "items": []}, False),
        ({"status": "ok", "total": 0, "instruction_scan_complete": False}, False),
        ({"status": "partial", "total": 0, "scan_errors": 1}, False),
        ({"status": "error", "code": "session_not_found"}, False),
    ),
)
def test_empty_reference_hint_requires_a_complete_zero_result(
    settings, monkeypatch, result, hint_expected
):
    monkeypatch.setattr(DroidAscService, "query_dex_session", lambda self, key, **query: result)
    registry = ToolRegistry()
    build_server(settings, registry=registry)
    tool = next(t for t in registry.tools if t.name == "apk_find_string_references")
    output = tool.fn(analysis_id="handle", value="needle")
    assert ("hint" in output) is hint_expected
    assert "hint" not in result
    if hint_expected:
        assert "apk_search_strings" in output["hint"]


def test_reference_hint_does_not_overflow_the_result_budget(settings, monkeypatch):
    result = {"status": "ok", "total": 0, "items": []}
    monkeypatch.setattr(DroidAscService, "query_dex_session", lambda self, key, **query: result)
    registry = ToolRegistry()
    build_server(replace(settings, max_output_bytes=80), registry=registry)
    tool = next(t for t in registry.tools if t.name == "apk_find_string_references")
    assert tool.fn(analysis_id="handle", value="needle") == result


@pytest.mark.anyio
async def test_final_profile_advertises_focused_tools_and_matching_guide(settings):
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        tools = (await client.list_tools()).tools
        names = {tool.name for tool in tools}
        assert names == FOCUSED_NAMES | {
            "apk_get_jvm_class_outline",
            "apk_get_jvm_class_source",
            "apk_select_device_splits",
            "load_artifact",
            "apk_open_split",
            "apk_open_split_set",
            "apk_open_dex_entry",
            "close_artifact",
            "apk_get_summary",
            "apk_get_manifest",
            "apk_list_entries",
            "apk_list_native_libraries",
            "apk_get_resource_content",
            "apk_list_resource_symbols",
            "apk_get_resource_value_page",
            "apk_lookup_resource_ids",
            "apk_get_signing_info",
            "apk_diff",
            "apk_diff_archive_entries",
            "asc_ping",
            "asc_diff_dex_sessions",
            "asc_secret_candidates",
        }
        assert "asc_query_dex_session" not in names
        assert "asc_open_dex_session" not in names
        for tool in tools:
            for name, field in tool.input_schema.get("properties", {}).items():
                assert field.get("description"), (tool.name, name)
        guide = (await client.read_resource("droidasc://analysis-guide")).contents[0].text
        assert guide == client.session.instructions
        assert "apk_disassemble_method" in guide and "asc_query_dex_session" not in guide
        assert "apk_get_method_relationships" in guide
        assert "apk_get_declaration_metadata" in guide
        assert "apk_find_annotation_declarations" in guide
        prompt = await client.get_prompt(
            "trace_exact_method",
            {"session_id": "missing", "method_descriptor": "Lfixture/C;->m()V"},
        )
        text = prompt.messages[0].content.text
        assert "apk_list_methods" in text and "apk_get_method_calls" in text
        comparison = await client.get_prompt(
            "compare_versions", {"old_session_id": "old", "new_session_id": "new"}
        )
        text = comparison.messages[0].content.text
        assert "old_session_id as left_analysis_id" in text
        assert "raw DEX session IDs" in text and "use asc_diff_dex_sessions instead" in text
        # Compatibility calls remain registered even when not advertised.
        result = await client.call_tool("asc_query_dex_session", {"session_id": "missing"})
        assert not result.is_error and result.structured_content["code"] == "session_not_found"


@pytest.mark.anyio
async def test_class_source_bundles_existing_member_links_opt_in(settings, smali_dex_files):
    settings = replace(
        settings, allowed_roots=(smali_dex_files[0].parent,), tool_profile="artifact"
    )
    async with Client(build_server(settings)) as client:

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            assert not result.is_error, result
            return result.structured_content

        tool = next(
            tool
            for tool in (await client.list_tools()).tools
            if tool.name == "apk_get_class_source"
        )
        assert tool.input_schema["properties"]["include_member_references"]["default"] is False
        opened = await call(
            "load_artifact", path=str(smali_dex_files[0]), max_uncompressed_bytes=1024**2
        )
        args = {"analysis_id": opened["analysis_id"], "class_name": "fixture.Caller"}
        plain = await call("apk_get_class_source", **args)
        assert plain["status"] == "ok", plain
        assert plain == await call("apk_get_class_source", **args, include_member_references=False)
        assert "member_references" not in plain and "source_sha256" not in plain

        parts, links, offset = [], [], 0
        while offset is not None:
            page = await call(
                "apk_get_class_source",
                **args,
                include_member_references=True,
                offset=offset,
                limit=6,
            )
            assert page == await call(
                "apk_get_class_source_metadata", **args, offset=offset, limit=6
            )
            assert page["status"] == "ok", page
            assert page["span_unit"] == "unicode_code_points"
            assert page["reference_semantics"] == "decompiler_token_links_not_instruction_xrefs"
            assert page["sources"][0]["sha256"] == opened["sha256"]
            parts.append(page["source"])
            links.extend(page["member_references"])
            offset = page["next_offset"]
        assert len(parts) > 1
        source = "".join(parts)
        assert hashlib.sha256(source.encode()).hexdigest() == page["source_sha256"]
        identities = {
            (link["kind"], link["declaring_class"], link["name"], link["descriptor"])
            for link in links
        }
        assert ("method", "Lfixture/Target;", "pick", "(I)V") in identities
        assert ("field", "Lfixture/Target;", "value", "I") in identities
        assert all(source[link["start"] : link["end"]] for link in links)
