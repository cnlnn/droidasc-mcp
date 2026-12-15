"""Typed documents retain handle checks and never masquerade a page as a file."""

import hashlib
import json
import os
import sys
import zipfile
from dataclasses import replace
from urllib.parse import quote
from xml.etree import ElementTree

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError
from test_native_dex041 import shared_container
from test_native_directory import class_dex

from droidasc_mcp import dex_worker
from droidasc_mcp import server as server_module
from droidasc_mcp.dex_provenance import DEX_SOURCES_RESOURCE
from droidasc_mcp.runner import DroidAscError, DroidAscRunner
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService


def fixture_artifact(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "AndroidManifest.xml", '<manifest package="fixture"><application/></manifest>'
        )
        archive.writestr("classes.dex", class_dex(["Lfixture/C;"]))


async def open_artifact(client, path, **parameters):
    result = await client.call_tool(
        "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2, **parameters}
    )
    assert not result.is_error, result
    assert result.structured_content["status"] == "ok", result
    return result.structured_content["analysis_id"]


async def document(client, uri):
    response = await client.read_resource(uri)
    assert len(response.contents) == 1
    return response.contents[0]


@pytest.mark.anyio
@pytest.mark.parametrize("profile", ["legacy", "artifact_preview", "artifact"])
async def test_dex_source_inventory_resource_accepts_artifact_handles(settings, tmp_path, profile):
    path = tmp_path / "package.apk"
    fixture_artifact(path)
    async with Client(build_server(replace(settings, tool_profile=profile))) as client:
        templates = {
            item.uri_template: item.mime_type
            for item in (await client.list_resource_templates()).resource_templates
        }
        assert templates[DEX_SOURCES_RESOURCE] == "application/json"
        key = await open_artifact(client, path)
        content = await document(client, f"droidasc://session/{key}/sources")
        body = json.loads(content.text)
        assert content.mime_type == "application/json" and body["status"] == "ok"
        assert body["total"] == 1 and body["next_offset"] is None
        (entry,) = body["items"]
        assert entry["path"] == str(path) and entry["container_entry"] == "classes.dex"


@pytest.mark.anyio
async def test_typed_documents_over_stdio_and_legacy_json_parity(tmp_path):
    path = tmp_path / "mixed.apk"
    fixture_artifact(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    endpoint = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env={
            **os.environ,
            "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
            "DROIDASC_MCP_TOOL_PROFILE": "artifact",
            "DROIDASC_MCP_JAVA": "java-must-not-run",
        },
    )
    async with Client(endpoint) as client:
        templates = {
            item.uri_template: item.mime_type
            for item in (await client.list_resource_templates()).resource_templates
        }
        assert (
            templates["droidasc://analysis/{analysis_id}/manifest.xml{?module,response_byte_limit}"]
            == "application/xml"
        )
        assert (
            templates[
                "droidasc://analysis/{analysis_id}/class.java{?class_name,response_byte_limit}"
            ]
            == "text/plain"
        )
        key = await open_artifact(client, path)
        base = f"droidasc://analysis/{key}"
        path.unlink()
        xml = await document(client, base + "/manifest.xml")
        assert xml.mime_type == "application/xml"
        assert ElementTree.fromstring(xml.text).attrib["package"] == "fixture"
        json_xml = await document(client, base + "/manifest")
        xml_data = json.loads(json_xml.text)
        assert json_xml.mime_type == "application/json"
        assert xml_data["xml"] == xml.text and xml_data["artifact_sha256"] == sha

        query = "?class_name=" + quote("Lfixture/C;", safe="")
        source = await document(client, base + "/class.java" + query)
        assert source.mime_type == "text/plain" and "class C" in source.text
        wide = await document(client, base + "/class.java" + query + "&response_byte_limit=1048576")
        assert wide.text == source.text
        for limit in ("262143", "true"):
            with pytest.raises(MCPError, match="response_byte_limit"):
                await document(
                    client, base + "/class.java" + query + f"&response_byte_limit={limit}"
                )
        json_source = await document(client, base + "/class" + query)
        source_data = json.loads(json_source.text)
        assert json_source.mime_type == "application/json"
        assert source_data["source"] == source.text and source_data["artifact_sha256"] == sha
        with pytest.raises(MCPError, match="class_not_found") as missing:
            await document(client, base + "/class.java?class_name=fixture.Missing")
        assert missing.value.code == -32602
        with pytest.raises(MCPError, match="invalid_query: class_name is required"):
            await document(client, base + "/class.java")

        await client.call_tool("close_artifact", {"analysis_id": key})
        for path in ("/manifest.xml", "/class.java" + query):
            with pytest.raises(MCPError, match="session_not_found") as closed:
                await document(client, base + path)
            assert closed.value.code == -32602
        assert (
            json.loads((await document(client, base + "/manifest")).text)["code"]
            == "session_not_found"
        )


@pytest.mark.anyio
async def test_typed_documents_are_not_limited_by_paged_line_count(settings, tmp_path):
    path = tmp_path / "bounded.apk"
    fixture_artifact(path)
    async with Client(build_server(replace(settings, max_page_size=1))) as client:
        key = await open_artifact(client, path)
        base = f"droidasc://analysis/{key}"
        xml = await document(client, base + "/manifest.xml")
        assert xml.mime_type == "application/xml"
        assert ElementTree.fromstring(xml.text).tag == "manifest"
        lines = []
        offset = 0
        while offset is not None:
            page = json.loads((await document(client, base + f"/manifest?offset={offset}")).text)
            assert page["status"] == "ok" and page["offset"] == offset
            assert page["limit"] == 1 and page["total"] > 1
            lines.append(page["xml"])
            offset = page["next_offset"]
            assert page["has_more"] is (offset is not None)
        assert "\n".join(lines) == xml.text

        typed = await document(client, base + "/class.java?class_name=fixture.C")
        assert typed.mime_type == "text/plain"
        assert "class C" in typed.text
        parts, offset = [], 0
        while offset is not None:
            uri = base + f"/class?class_name=fixture.C&offset={offset}"
            page = json.loads((await document(client, uri)).text)
            assert page["status"] == "ok" and page["offset"] == offset
            assert page["limit"] == 1
            parts.append(page["source"])
            offset = page["next_offset"]
            assert page["has_more"] is (offset is not None)
        assert "\n".join(parts) == typed.text


def test_complete_class_capture_keeps_unicode_and_one_render(settings, tmp_path, monkeypatch):
    runner = DroidAscRunner(settings)
    path = tmp_path / "class.apk"
    path.write_bytes(b"fixture")
    renders = []
    expected = 'class Caf\u00e9 { String s = "a\u2028b\u0085c"; }\n'

    def render(args):
        renders.append(args)
        return (expected + "\n").encode("utf-8")

    monkeypatch.setattr(runner, "_execute", render)
    assert runner.get_complete_class_source(path, class_name="Lfixture/C;", threads=1) == expected
    assert len(renders) == 1 and renders[0][0] == "getclass"

    def mutate(args):
        path.write_bytes(b"fixture changed")
        return render(args)

    monkeypatch.setattr(runner, "_execute", mutate)
    with pytest.raises(DroidAscError, match="APK changed during analysis"):
        runner.get_complete_class_source(path, class_name="Lfixture/C;", threads=1)


def test_complete_class_worker_uses_existing_encoded_response_bound(tmp_path, monkeypatch, capsys):
    from droidasc_mcp.worker_errors import response_limit

    request = tmp_path / "request.json"
    request.write_text(
        json.dumps({"query": {"class_source_complete": True}, "max_output_bytes": 4096}),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["dex_worker", str(request)])
    monkeypatch.setattr(
        dex_worker, "analyze", lambda *_: {"status": "ok", "source": "\u00e9" * 1_000}
    )
    dex_worker.main()
    assert json.loads(capsys.readouterr().out) == response_limit()


@pytest.mark.parametrize(
    ("prepared", "complete", "configured_maximum", "succeed"),
    (
        (True, True, 512 * 1024, True),
        (True, True, 300 * 1024, False),
        (False, True, 512 * 1024, False),
        (True, False, 512 * 1024, False),
    ),
)
def test_complete_class_only_widens_bound_for_prepared_document(
    tmp_path, monkeypatch, capsys, prepared, complete, configured_maximum, succeed
):
    source = {"status": "ok", "source": "\u00e9" * 55_000}
    request = {
        "query": {
            "operation": "get_class_source",
            "class_source_complete": complete,
            "response_byte_limit": 512 * 1024,
        },
        "max_output_bytes": configured_maximum,
    }
    if prepared:
        request["prepared_root"] = str(tmp_path)
    wire = tmp_path / "request.json"
    wire.write_text(json.dumps(request), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["dex_worker", str(wire)])
    monkeypatch.setattr(dex_worker, "analyze", lambda *_: source)
    dex_worker.main()
    got = json.loads(capsys.readouterr().out)
    if succeed:
        assert got == source
    else:
        assert got["code"] == "response_limit"


@pytest.mark.anyio
@pytest.mark.parametrize("configured_maximum", [310 * 1024, 512 * 1024])
async def test_complete_manifest_uses_explicit_cap_only_for_typed_handle(
    settings, tmp_path, configured_maximum
):
    maximum = 512 * 1024
    path = tmp_path / "wide.apk"
    values = ["v" * 640 + str(i) for i in range(500)]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "AndroidManifest.xml",
            '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
            'package="fixture"><application>'
            + "".join(
                f'<meta-data android:name="fixture.{index}" android:value="{value}"/>'
                for index, value in enumerate(values)
            )
            + "</application></manifest>",
        )
    async with Client(build_server(replace(settings, max_output_bytes=configured_maximum))) as cli:
        key = await open_artifact(cli, path)
        base = f"droidasc://analysis/{key}"
        with pytest.raises(MCPError, match="response_limit"):
            await document(cli, base + "/manifest.xml")
        expanded_uri = base + f"/manifest.xml?response_byte_limit={maximum}"
        if configured_maximum < maximum:
            with pytest.raises(MCPError, match="response_limit"):
                await document(cli, expanded_uri)
        else:
            xml = await document(cli, expanded_uri)
            assert xml.mime_type == "application/xml"
            root = ElementTree.fromstring(xml.text)
            assert [
                x.attrib["{http://schemas.android.com/apk/res/android}value"]
                for x in root.findall("application/meta-data")
            ] == values
        ordinary = await document(cli, base + "/manifest?limit=2")
        result = json.loads(ordinary.text)
        assert result["status"] == "ok" and result["has_more"]


@pytest.mark.anyio
async def test_typed_class_uses_selected_secondary_dex041_view(settings, tmp_path):
    source = tmp_path / "multilogical.dex"
    original = shared_container(("A", "B"), "forward")
    source.write_bytes(original)
    async with Client(build_server(replace(settings, max_page_size=1))) as client:
        key = await open_artifact(client, source)
        typed = await document(client, f"droidasc://analysis/{key}/class.java?class_name=oracle.B")
        assert typed.mime_type == "text/plain"
        assert "class B" in typed.text and "value-B" in typed.text
        assert "value-A" not in typed.text
        assert (await client.call_tool("close_artifact", {"analysis_id": key})).structured_content[
            "closed"
        ]
    assert source.read_bytes() == original


@pytest.mark.anyio
async def test_typed_manifest_fits_more_than_one_thousand_short_lines(settings, tmp_path):
    path = tmp_path / "many-metadata.apk"
    metadata = "".join(
        f'<meta-data android:name="fixture.M{i}" android:value="{i}"/>' for i in range(1_100)
    )
    xml = (
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="fixture">'
        f"<application>{metadata}</application></manifest>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("AndroidManifest.xml", xml)
    async with Client(build_server(replace(settings, max_page_size=1000))) as client:
        key = await open_artifact(client, path)
        base = f"droidasc://analysis/{key}/manifest"
        page = json.loads((await document(client, base + "?limit=1000")).text)
        assert page["status"] == "ok" and page["total"] > 1000
        assert page["has_more"] and page["next_offset"] == 1000
        typed = await document(client, base + ".xml")
        assert typed.mime_type == "application/xml"
        assert len(ElementTree.fromstring(typed.text).findall("application/meta-data")) == 1100


@pytest.mark.anyio
async def test_typed_manifest_preserves_unicode_separators_inside_xml_values(settings, tmp_path):
    path = tmp_path / "separators.apk"
    value = "first\u2028second\u0085third"
    xml = (
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="fixture">'
        '<application><meta-data android:name="fixture.M1" '
        f'android:value="{value}"/></application></manifest>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("AndroidManifest.xml", xml)
    async with Client(build_server(settings)) as client:
        key = await open_artifact(client, path)
        typed = await document(client, f"droidasc://analysis/{key}/manifest.xml")
        metadata = ElementTree.fromstring(typed.text).find("application/meta-data")
        assert metadata is not None
        assert metadata.get("{http://schemas.android.com/apk/res/android}value") == value
        assert not typed.text.endswith("\n")


@pytest.mark.anyio
async def test_typed_manifest_refuses_worker_byte_limit(settings, tmp_path):
    path = tmp_path / "wide.apk"
    content = "".join(f'<entry name="{index}" value="{"x" * 120}"/>' for index in range(60))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("AndroidManifest.xml", f'<manifest package="wide">{content}</manifest>')
    async with Client(build_server(replace(settings, max_output_bytes=4096))) as client:
        key = await open_artifact(client, path)
        uri = f"droidasc://analysis/{key}/manifest"
        # All 62 lines fit the row cap; the encoded whole-document payload does not.
        with pytest.raises(MCPError, match="response_limit:.*paged JSON resource"):
            await document(client, uri + ".xml")
        page = json.loads((await document(client, uri + "?limit=1")).text)
        assert page["total"] == 62 and page["has_more"] and page["next_offset"] == 1


@pytest.mark.anyio
async def test_typed_resources_preserve_private_snapshot_integrity(settings, tmp_path, monkeypatch):
    path = tmp_path / "evidence.apk"
    fixture_artifact(path)
    service = DroidAscService(settings)
    monkeypatch.setattr(server_module, "DroidAscService", lambda *_: service)
    async with Client(build_server(settings)) as client:
        key = await open_artifact(client, path)
        snapshot = service.sessions.entries[key].snapshot
        with zipfile.ZipFile(snapshot, "a") as archive:
            archive.comment = b"changed after load"
        for path in ("/manifest.xml", "/class.java?class_name=fixture.C"):
            with pytest.raises(MCPError, match="input_changed"):
                await document(client, f"droidasc://analysis/{key}{path}")


@pytest.mark.anyio
async def test_typed_manifest_respects_selected_bundle_modules(settings, tmp_path):
    path = tmp_path / "scoped.aab"
    with zipfile.ZipFile(path, "w") as archive:
        for module in ("base", "feature", "unselected"):
            archive.writestr(
                f"{module}/manifest/AndroidManifest.xml",
                f'<manifest package="{module}"><application/></manifest>',
            )
    async with Client(build_server(replace(settings, max_page_size=1))) as client:
        key = await open_artifact(client, path, module=["base", "feature"])
        uri = f"droidasc://analysis/{key}/manifest.xml"
        with pytest.raises(MCPError, match="ambiguous_module"):
            await document(client, uri)
        feature = await document(client, uri + "?module=feature")
        assert feature.mime_type == "application/xml"
        assert ElementTree.fromstring(feature.text).attrib["package"] == "feature"
        assert (
            await document(client, uri + "?module=feature&response_byte_limit=1048576")
        ).text == feature.text
        with pytest.raises(MCPError, match="module_not_selected"):
            await document(client, uri + "?module=unselected")
