"""Exact class Baksmali uses the prepared owner and lossless source pages."""

import hashlib
import os
import sys
import zipfile
from contextlib import closing
from dataclasses import replace

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_declaration_metadata import declaration_apk
from test_declaration_metadata import declaration_dex as declaration_dex
from test_integration import http_endpoint as http_endpoint
from test_native_dex041 import shared_container

from droidasc_mcp.config import Settings
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService
from droidasc_mcp.source_metadata import query_class_smali


def test_class_smali_line_and_character_byte_budgets(settings, tmp_path, monkeypatch):
    from droidasc_mcp import method_backend

    source = (
        '.class public Lfixture/C;\n    value = "' + ("\u00e9" * 64000) + '"\n.end annotation\n'
    )
    monkeypatch.setattr(
        method_backend,
        "render_class_smali",
        lambda *args: ({"status": "ok", "format": "smali"}, source),
    )

    def page(offset, unit):
        return query_class_smali(
            settings,
            tmp_path / "unused.apk",
            "classes.dex",
            {"class_name": "Lfixture/C;", "offset": offset, "limit": 100000, "page_unit": unit},
            tmp_path,
            header={},
        )

    first = page(0, "lines")
    assert first["source"] == source.splitlines(keepends=True)[0]
    assert first["next_offset"] == 1 and first["page_limited_by"] == "response_bytes"
    assert page(1, "lines")["retry_page_unit"] == "characters"
    offset, parts = 0, []
    while True:
        result = page(offset, "characters")
        assert result["source_start"] == offset and "member_references" not in result
        assert result["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
        parts.append(result["source"])
        if result["next_offset"] is None:
            break
        assert offset < result["next_offset"] == result["source_end"]
        offset = result["next_offset"]
    assert len(parts) > 1 and "".join(parts) == source


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_class_baksmali_establishes_exact_dex_owner_and_lossless_pages(
    tmp_path, declaration_dex, transport, request, monkeypatch
):
    settings = Settings.from_env()
    if not settings.smali_home:
        pytest.skip("Configure standalone Smali and a JDK for whole-class Baksmali acceptance")
    path = declaration_apk(tmp_path / "declarations.apk", declaration_dex)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "artifact")
    endpoint = (
        request.getfixturevalue("http_endpoint")
        if transport == "http"
        else StdioServerParameters(
            command=sys.executable,
            args=["-m", "droidasc_mcp"],
            env={**os.environ, "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path)},
        )
    )
    async with Client(endpoint) as client:
        opened = (await client.call_tool("load_artifact", {"path": str(path)})).structured_content
        key, owner = opened["analysis_id"], "declarations.Catalog"
        assert opened["sha256"] == original

        async def query(**options):
            reply = await client.call_tool(
                "apk_get_class_source", {"analysis_id": key, "class_name": owner, **options}
            )
            assert not reply.is_error, reply
            return reply.structured_content

        props = next(
            tool.input_schema["properties"]
            for tool in (await client.list_tools()).tools
            if tool.name == "apk_get_class_source"
        )
        assert props["source_format"]["enum"] == ["auto", "baksmali"]
        before = await query(page_unit="characters", limit=100)
        first = await query(source_format="baksmali", limit=2, debug_info=True)
        assert first["status"] == "ok" and first["source_end"] == len(first["source"]), first
        assert first["dex_entry"] == "classes2.dex" and first["next_offset"] == 2
        assert first["backend"] == "dexlib2-baksmali" and first["format"] == "smali"
        assert first["source_scope"] == "single_dex_class" and first["debug_info"] is True
        rest = await query(source_format="baksmali", offset=2, limit=200, debug_info=True)
        assert rest["source_start"] == first["source_end"] and not rest["has_more"], rest
        source = first["source"] + rest["source"]
        assert rest["source_sha256"] == first["source_sha256"]
        assert first["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
        for fragment in (
            ".class public Ldeclarations/Catalog;",
            '.field public static title:Ljava/lang/String; = "encoded-static"',
            ".subannotation Ldeclarations/Nested;",
            ".annotation build Ldeclarations/FieldMark;",
            ".method public render(I)V",
            ".method public render(IJLjava/lang/String;)V",
            '.param p4, "note"',
        ):
            assert fragment in source
        character = await query(
            source_format="baksmali", page_unit="characters", offset=9, limit=77, debug_info=True
        )
        assert character["source"] == source[9:86]
        assert character["source_sha256"] == first["source_sha256"]
        assert await query(page_unit="characters", limit=100) == before
        assert "member_references" not in first
        await client.call_tool("close_artifact", {"analysis_id": key})
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
@pytest.mark.parametrize("configured", [False, True])
async def test_class_baksmali_selects_logical_dex_041_or_reports_missing_backend(
    tmp_path, configured
):
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,))
    if configured and not settings.smali_home:
        pytest.skip("Configure standalone Smali and a JDK for DEX 041 Baksmali acceptance")
    if not configured:
        settings = replace(settings, smali_home=None, java_executable="java-must-not-run")
    path = tmp_path / "source.dex"
    data = shared_container(("A", "B"), "forward")
    path.write_bytes(data)
    async with Client(build_server(settings)) as client:
        response = await client.call_tool("load_artifact", {"path": str(path)})
        handle = response.structured_content
        assert not response.is_error and handle["status"] == "ok", response
        arguments = {
            "analysis_id": handle["analysis_id"],
            "class_name": "oracle.B",
            "source_format": "baksmali",
        }
        invalid = await client.call_tool(
            "apk_get_class_source", {**arguments, "include_member_references": True}
        )
        assert invalid.structured_content["code"] == "invalid_query", invalid
        invalid = await client.call_tool(
            "apk_get_class_source", {**arguments, "source_format": "auto", "debug_info": True}
        )
        assert invalid.structured_content["code"] == "invalid_query", invalid
        result = (await client.call_tool("apk_get_class_source", arguments)).structured_content
        if not configured:
            assert (result["status"], result["code"]) == ("error", "backend_unavailable"), result
            result = (
                await client.call_tool(
                    "apk_get_class_source", {**arguments, "source_format": "auto"}
                )
            ).structured_content
            assert result["status"] == "ok" and "value-B" in result["source"], result
            return
        assert result["status"] == "ok" and result["dex_entry"] == "classes2.dex", result
        assert ".class public Loracle/B;" in result["source"] and "value-B" in result["source"]
        assert "value-A" not in result["source"]
        assert result["source_view"]["kind"] == "dexlib2_reencoded_standalone_040"
        assert result["source_view"]["logical_header_offset"] > 0
        assert result["sources"][1]["sha256"] == hashlib.sha256(data).hexdigest()


def test_class_baksmali_reserves_normalization_only_for_the_selected_owner(
    tmp_path, declaration_dex, monkeypatch
):
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,))
    if not settings.smali_home:
        pytest.skip("Configure standalone Smali and a JDK for mixed DEX Baksmali acceptance")
    path = tmp_path / "mixed.apk"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes.dex", declaration_dex)
        archive.writestr("classes2.dex", shared_container(("A", "B"), "forward"))

    with closing(DroidAscService(settings)) as service:
        loaded = service.load_artifact(str(path))
        key = loaded["analysis_id"]
        assert service.query_dex_session(key, operation="info", offset=0, limit=1)["status"] == "ok"
        size = service.sessions.entries[key].size
        monkeypatch.setattr(
            service.sessions, "settings", replace(settings, max_dex_session_bytes=size + 65536)
        )

        def get(name):
            return service.query_dex_session(
                key, operation="get_class_smali", class_name=name, offset=0, limit=100
            )

        standard = get("declarations.Catalog")
        assert standard["status"] == "ok" and standard["dex_entry"] == "classes.dex", standard
        assert "source_view" not in standard
        assert ".class public Ldeclarations/Catalog;" in standard["source"]
        assert get("oracle.Missing")["code"] == "class_not_found"
        assert get("oracle.B")["code"] == "session_capacity"
        assert service.sessions.reserved == 0


@pytest.mark.parametrize("container", [False, True])
def test_class_baksmali_reuses_lossless_text_across_units_and_releases_on_close(
    tmp_path, declaration_dex, monkeypatch, container
):
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,))
    if not settings.smali_home:
        pytest.skip("Configure standalone Smali and a JDK for whole-class source reuse acceptance")
    path = tmp_path / "source.dex"
    path.write_bytes(shared_container(("A", "B"), "forward") if container else declaration_dex)
    name = "oracle.B" if container else "declarations.Catalog"

    with closing(DroidAscService(settings)) as service:
        key = service.load_artifact(str(path))["analysis_id"]
        assert service.query_dex_session(key, operation="info", offset=0, limit=1)["status"] == "ok"
        requests = []
        original = service.runner._run_dex_request

        def execute(request, workspace):
            requests.append(request)
            return original(request, workspace)

        monkeypatch.setattr(service.runner, "_run_dex_request", execute)

        def get(**options):
            return service.query_dex_session(
                key,
                operation="get_class_smali",
                class_name=name,
                **{"offset": 0, "limit": 1, **options},
            )

        first = get()
        assert first["status"] == "ok" and first["next_offset"] == 1, first
        size = service.sessions.entries[key].size
        service.sessions.settings = replace(settings, max_dex_session_bytes=size + 65536)
        rest = get(offset=1, limit=200)
        assert rest["status"] == "ok" and not rest["has_more"], rest
        source = first["source"] + rest["source"]
        character = get(page_unit="characters", offset=4, limit=20)
        assert character["source"] == source[4:24]
        assert first["source_sha256"] == character["source_sha256"] == rest["source_sha256"]
        assert len(requests) == 1 and requests[0]["source_snapshot"] is True
        assert bool(first.get("source_view")) is container

        service.sessions.settings = settings
        debug = get(debug_info=True)
        assert debug["status"] == "ok" and debug["debug_info"] is True
        assert len(requests) == 2  # Debug-selected text has its own identity.
        assert service.sessions.reserved == 0
        assert service.sessions.close(key)["status"] == "ok"
        assert not service.runner._cache
