from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.server import MCPServer
from mcp.types import Icon, ToolAnnotations
from pydantic import TypeAdapter, ValidationError

from droidasc_mcp import server as server_module
from droidasc_mcp.contracts import ArtifactHandleResult
from droidasc_mcp.server import ToolProfileServer, build_server
from droidasc_mcp.tool_registry import ToolRegistry


@pytest.mark.anyio
@pytest.mark.parametrize(
    "profile,count", [("legacy", 18), ("artifact_preview", 19), ("artifact", 51)]
)
async def test_profile_list_matches_native_descriptors(settings, profile, count, monkeypatch):
    registry = ToolRegistry()
    server = build_server(replace(settings, tool_profile=profile), registry=registry)
    native = MCPServer("native", tools=registry.tools)
    expected = [tool for tool in await native.list_tools() if tool.name in server.advertised_tools]
    assert len(expected) == count
    projected = []
    descriptor = server_module.MCPTool

    def record_projection(**kwargs):
        projected.append(kwargs["name"])
        return descriptor(**kwargs)

    monkeypatch.setattr(server_module, "MCPTool", record_projection)

    async with Client(server) as client:
        actual = (await client.list_tools()).tools
        assert [tool.model_dump(by_alias=True) for tool in actual] == [
            tool.model_dump(by_alias=True) for tool in expected
        ]
    assert projected == [tool.name for tool in expected]


@pytest.mark.anyio
async def test_profile_listing_tracks_visible_registration_and_hidden_calls():
    server = ToolProfileServer("profile", advertised_tools={"first", "second"})

    def value(count: int) -> dict[str, int]:
        return {"count": count}

    server.add_tool(
        value,
        name="first",
        title="First title",
        description="First description",
        annotations=ToolAnnotations(readOnlyHint=True),
        icons=[Icon(src="https://example.test/tool.png", mimeType="image/png")],
        meta={"example.test/kind": "fixture"},
        structured_output=True,
    )
    server.add_tool(value, name="compatibility", structured_output=True)
    server.add_tool(value, name="second", structured_output=True)

    first_list = await server.list_tools()
    assert [tool.name for tool in first_list] == ["first", "second"]
    first = first_list[0]
    assert first.title == "First title"
    assert first.description == "First description"
    assert first.annotations.read_only_hint is True
    assert first.icons[0].src == "https://example.test/tool.png"
    assert first.meta == {"example.test/kind": "fixture"}
    first.description = "client-only change"
    first_list.clear()
    assert (await server.list_tools())[0].description == "First description"

    server.remove_tool("first")
    assert [tool.name for tool in await server.list_tools()] == ["second"]
    server.add_tool(value, name="first", title="Replacement", structured_output=True)
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert [tool.name for tool in tools] == ["second", "first"]
        assert tools[1].title == "Replacement"
        result = await client.call_tool("compatibility", {"count": 3})
        assert not result.is_error
        assert result.structured_content == {"count": 3}


@pytest.mark.anyio
async def test_load_schema_advertises_handle_and_diagnostics_only(settings, apk_file, tmp_path):
    invalid = tmp_path / "invalid.apk"
    invalid.write_bytes(b"not an archive")

    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        tool = next(
            tool for tool in (await client.list_tools()).tools if tool.name == "load_artifact"
        )
        options = {"max_uncompressed_bytes": 1024**2}
        success = await client.call_tool("load_artifact", {"path": str(apk_file), **options})
        failure = await client.call_tool("load_artifact", {"path": str(invalid), **options})
        assert not success.is_error and not failure.is_error
        handle = success.structured_content
        closed = await client.call_tool("close_artifact", {"analysis_id": handle["analysis_id"]})
        assert closed.structured_content["closed"]

    assert handle == {
        "status": "ok",
        "analysis_id": handle["analysis_id"],
        "name": apk_file.name,
        "artifact_type": "apk",
        "capabilities": ["dex", "manifest", "signing", "archive"],
        "size_bytes": apk_file.stat().st_size,
        "sha256": hashlib.sha256(apk_file.read_bytes()).hexdigest(),
        "entry_count": 4,
        "dex_count": 3,
        "stored_bytes": handle["stored_bytes"],
        "idle_ttl_seconds": settings.dex_session_ttl_seconds,
    }
    assert handle["analysis_id"] and handle["stored_bytes"] >= handle["size_bytes"]
    assert failure.structured_content == {
        "status": "error",
        "code": "invalid_artifact",
        "message": "File is not a zip file",
    }

    schema = tool.output_schema
    assert set(schema["properties"]) == set(handle) | {"code", "message", "include_embedded_dex"}
    assert schema["properties"]["include_embedded_dex"]["const"] is True
    assert "include_embedded_dex" not in schema["required"]
    assert "Source" not in schema.get("$defs", {})
    assert schema["additionalProperties"] is True
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    validator.validate(handle)
    validator.validate(failure.structured_content)
    with_extra = {**failure.structured_content, "future_diagnostic": {"hint": "retry"}}
    assert validator.is_valid(with_extra)
    adapter = TypeAdapter(ArtifactHandleResult)
    assert adapter.validate_python(with_extra) == with_extra
    with pytest.raises(ValidationError):
        adapter.validate_python({**handle, "stored_bytes": "not a number"})
