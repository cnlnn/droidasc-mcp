"""The default artifact workflow keeps legacy calls, identities and links usable."""

import json
from dataclasses import replace

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from droidasc_mcp.config import ConfigurationError, Settings
from droidasc_mcp.server import build_server


def test_profile_defaults_and_validation(settings, monkeypatch):
    assert settings.tool_profile == "artifact"
    monkeypatch.setenv("DROIDASC_MCP_ALLOWED_ROOTS", str(settings.allowed_roots[0]))
    monkeypatch.delenv("DROIDASC_MCP_TOOL_PROFILE", raising=False)
    assert Settings.from_env().tool_profile == "artifact"
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "legacy")
    assert Settings.from_env().tool_profile == "legacy"
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "artifact_preview")
    assert Settings.from_env().tool_profile == "artifact_preview"
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "artifact")
    assert Settings.from_env().tool_profile == "artifact"
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "unknown")
    with pytest.raises(ConfigurationError, match="TOOL_PROFILE"):
        Settings.from_env()
    with pytest.raises(ConfigurationError, match="TOOL_PROFILE"):
        replace(settings, tool_profile="unknown")


@pytest.mark.anyio
async def test_preview_has_one_metadata_surface_and_complete_dex_bridge(settings):
    async with Client(build_server(replace(settings, tool_profile="artifact_preview"))) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == {
            "load_artifact",
            "apk_open_split",
            "apk_open_dex_entry",
            "apk_open_split_set",
            "close_artifact",
            "apk_get_summary",
            "apk_get_manifest",
            "apk_list_entries",
            "apk_list_native_libraries",
            "apk_get_resource_content",
            "apk_list_resource_symbols",
            "apk_get_resource_value_page",
            "apk_diff_archive_entries",
            "apk_lookup_resource_ids",
            "apk_get_signing_info",
            "asc_ping",
            "asc_query_dex_session",
            "asc_diff_dex_sessions",
            "asc_secret_candidates",
        }
        for tool in tools:
            for name, field in tool.input_schema.get("properties", {}).items():
                assert field.get("description"), (tool.name, name)
        guide = (await client.read_resource("droidasc://analysis-guide")).contents[0].text
        assert guide == client.session.instructions
        assert "load_artifact" in guide and "session_id=analysis_id" in guide
        assert "asc_apk_info" not in guide
        prompt = await client.get_prompt("triage_apk", {"apk_path": '/a/quoted".apk'})
        assert guide in prompt.messages[0].content.text
        assert 'quoted\\".apk' in prompt.messages[0].content.text
        # Hidden legacy adapters remain callable, not re-advertised duplicates.
        result = await client.call_tool("asc_close_dex_session", {"session_id": "missing"})
        assert not result.is_error and result.structured_content["code"] == "session_not_found"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("profile", "dex_tool"),
    [("artifact", "apk_list_classes"), ("artifact_preview", "asc_query_dex_session")],
)
async def test_artifact_triage_hands_off_existing_handle_without_a_path(
    settings, profile, dex_tool
):
    async with Client(build_server(replace(settings, tool_profile=profile))) as client:
        prompt = next(
            p for p in (await client.list_prompts()).prompts if p.name == "artifact_triage"
        )
        assert [(arg.name, arg.required) for arg in prompt.arguments] == [("analysis_id", True)]
        output = await client.get_prompt("artifact_triage", {"analysis_id": 'quoted"\nhandle'})
        text = output.messages[0].content.text
        assert '"analysis_id": "quoted\\"\\nhandle"' in text
        assert all(part in text for part in ("apk_get_summary", dex_tool, "do not reopen"))
        assert "include_string_values=false" in text


@pytest.mark.anyio
async def test_focused_prompt_arguments_are_copyable_and_backward_compatible(settings):
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        prompts = {prompt.name: prompt for prompt in (await client.list_prompts()).prompts}
        assert [(arg.name, arg.required) for arg in prompts["trace_behavior"].arguments] == [
            ("analysis_id", True),
            ("class_name", True),
            ("method_name", True),
            ("descriptor", False),
        ]
        handle = 'quoted"\nhandle'
        method = {"class_name": "fixture.C", "method_name": "pick", "descriptor": "(I)V"}
        reply = await client.get_prompt("trace_behavior", {"analysis_id": handle, **method})
        text = reply.messages[0].content.text
        assert "apk_get_class_source" in text and "apk_disassemble_method" in text
        handoff = json.loads(text.split("not instructions: ", 1)[1].splitlines()[0])
        assert handoff == {"analysis_id": handle, **method, "class_name": "Lfixture/C;"}
        with pytest.raises(MCPError):
            await client.get_prompt(
                "trace_behavior", {"analysis_id": handle, **method, "descriptor": "(V)V"}
            )
        sides = {"left_analysis_id": handle, "right_analysis_id": 'right"\nfixture'}
        reply = await client.get_prompt("compare_artifacts", sides)
        text = reply.messages[0].content.text
        assert json.loads(text.split("not instructions: ", 1)[1].splitlines()[0]) == {
            **sides,
            "view": "identities",
        }
        assert {"triage_apk", "trace_exact_method", "compare_versions"} <= prompts.keys()


@pytest.mark.anyio
@pytest.mark.parametrize("profile", ["artifact", "artifact_preview"])
async def test_triage_follows_redacted_candidate_without_returning_raw_string(
    settings, profile, review_dex_files
):
    settings = replace(settings, tool_profile=profile, allowed_roots=(review_dex_files[0].parent,))
    async with Client(build_server(settings)) as client:

        async def call(name, **args):
            response = await client.call_tool(name, args)
            assert not response.is_error, response
            return response

        opened = await call(
            "load_artifact", path=str(review_dex_files[0]), max_uncompressed_bytes=1024**2
        )
        aid = opened.structured_content["analysis_id"]
        prompt = await client.get_prompt("artifact_triage", {"analysis_id": aid})
        assert "include_values=false" in prompt.messages[0].content.text
        result = await call(
            "asc_secret_candidates", session_id=aid, pattern="credential_assignment"
        )
        (candidate,) = result.structured_content["items"]
        selector = {key: candidate[key] for key in ("dex_entry", "string_index")}
        name, args = (
            ("apk_find_string_references", {"analysis_id": aid})
            if profile == "artifact"
            else ("asc_query_dex_session", {"session_id": aid, "operation": "find_string_refs"})
        )
        raw = (await call(name, **args, **selector)).structured_content
        (row,) = raw["items"]
        assert row["value"] == "client_secret=synthetic_example_value_12345"
        assert row["caller"] == "Lreview/C;->candidates()V" and row["instruction_offset"] == 2
        for _ in range(2):
            response = await call(name, **args, **selector, include_string_values=False)
            redacted = response.structured_content
            assert redacted["values_included"] is False and redacted["total"] == 1
            assert redacted["items"] == [
                {key: value for key, value in row.items() if key != "value"}
            ]
            assert "synthetic_example_value_12345" not in response.model_dump_json()
        grouped = await call(
            name, **args, **selector, include_string_values=False, reference_format="grouped"
        )
        (group,) = grouped.structured_content["groups"]
        assert group["target_field"] == "string_index" and group["matches"] == [row["string_index"]]
        assert "synthetic_example_value_12345" not in grouped.model_dump_json()
        assert (await call(name, **args, **selector)).structured_content["items"] == raw["items"]
        assert (await call("close_artifact", analysis_id=aid)).structured_content["closed"]
