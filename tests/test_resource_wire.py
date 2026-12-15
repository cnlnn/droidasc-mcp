"""The handle-backed resource tool preserves the wire contract across page sizes."""

import base64
import hashlib
import json
import zipfile
from dataclasses import replace
from zlib import crc32

import pytest
from mcp import Client

from droidasc_mcp.server import build_server


@pytest.mark.anyio
async def test_resource_windows_selector_has_the_same_archive_bytes_and_pages(settings, tmp_path):
    path = tmp_path / "resource-path.apk"
    entry = "assets/subdir/fixture.bin"
    alias = r"assets\subdir\fixture.bin"
    data = bytes(range(256)) * 6
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(entry, data)
    original = hashlib.sha256(path.read_bytes()).hexdigest()

    async with Client(build_server(settings)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error, opened
        handle = {"analysis_id": opened.structured_content["analysis_id"]}

        async def read(name, **options):
            response = await client.call_tool(
                "apk_get_resource_content", {**handle, "path": name, "decode_xml": False, **options}
            )
            assert not response.is_error, response
            return response.structured_content

        full = await read(alias)
        assert full == await read(entry)
        assert full["path"] == entry and full["artifact_sha256"] == original
        assert full["content_complete"] and full["crc_verified"]
        assert full["crc32"] == f"{crc32(data):08x}"
        assert base64.b64decode(full["content"], validate=True) == data
        actual = bytearray()
        offset = 0
        while offset is not None:
            options = {"max_bytes": 317, "byte_offset": offset, "structured_only": True}
            page = await read(alias, **options)
            assert page == await read(entry, **options)
            actual.extend(base64.b64decode(page["content"], validate=True))
            offset = page["next_byte_offset"]
            assert offset is None or offset == len(actual)
        assert actual == data

        for unsafe in (
            r"\assets\subdir\fixture.bin",
            r"\\host\assets\subdir\fixture.bin",
            r"C:\assets\subdir\fixture.bin",
            r"C:assets\subdir\fixture.bin",
            r"assets\.\subdir\fixture.bin",
            r"assets\subdir\..\subdir\fixture.bin",
            r"assets\\subdir\fixture.bin",
            r"assets/\subdir\fixture.bin",
            "assets\\subdir\\fixture.bin\x01",
        ):
            rejected = await read(unsafe)
            assert rejected["status"] == "error" and rejected["code"] == "unsafe_entry", unsafe
            assert "content" not in rejected

        stateless = await client.call_tool(
            "asc_read_apk_entry", {"apk_path": str(path), "entry_path": alias}
        )
        assert not stateless.is_error, stateless
        assert stateless.structured_content["code"] == "unsafe_entry"
        assert (await client.call_tool("close_artifact", handle)).structured_content["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_resource_windows_selector_does_not_normalize_zip_member_names(settings, tmp_path):
    path = tmp_path / "unsafe-member.apk"
    entry = b"assets/subdir/fixture.bin"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(entry.decode("ascii"), b"must not be read")
    # Put literal backslashes in both on-wire names even on Windows.
    encoded = path.read_bytes()
    assert encoded.count(entry) == 2
    path.write_bytes(encoded.replace(entry, entry.replace(b"/", b"\\")))
    async with Client(build_server(settings)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error, opened
        result = opened.structured_content
        assert result["status"] == "error" and result["code"] == "unsafe_entry"
        assert "analysis_id" not in result


@pytest.mark.anyio
async def test_larger_archive_resource_is_explicit_and_can_omit_duplicate_text(settings, tmp_path):
    path = tmp_path / "assets.apk"
    entry = "assets/fixture.bin"
    data = bytes(range(256)) * 1000
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(entry, data)
    config = replace(settings, tool_profile="artifact")
    async with Client(build_server(config)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error, opened
        handle = {"analysis_id": opened.structured_content["analysis_id"]}
        args = {**handle, "path": entry, "decode_xml": False}

        async def read(**options):
            reply = await client.call_tool("apk_get_resource_content", {**args, **options})
            assert not reply.is_error, reply
            return reply, reply.structured_content

        default, first = await read()
        assert first["next_byte_offset"] == first["returned_bytes"] == 128 * 1024
        assert first["status"] == "partial" and not first["content_complete"]
        assert json.loads(default.content[0].text) == first
        partial, first_unique = await read(structured_only=True)
        assert partial.content == [] and first_unique == first
        _, tail = await read(byte_offset=first["next_byte_offset"])
        assert tail["status"] == "ok" and tail["next_byte_offset"] is None
        assert base64.b64decode(first["content"]) + base64.b64decode(tail["content"]) == data

        full, large = await read(max_bytes=1024**2)
        assert large["content_complete"] and large["crc_verified"]
        assert large["next_byte_offset"] is None and large["returned_bytes"] == len(data)
        assert base64.b64decode(large["content"]) == data
        assert large["artifact_sha256"] == opened.structured_content["sha256"]
        assert json.loads(full.content[0].text) == large
        unique, compact = await read(max_bytes=1024**2, structured_only=True)
        assert unique.content == [] and compact == large
        closed = await client.call_tool("close_artifact", handle)
        assert closed.structured_content["closed"]


@pytest.mark.anyio
async def test_larger_standalone_dex_resource_uses_original_bytes(settings, tmp_path):
    path = tmp_path / "fixture + 041.DEX"
    data = b"dex\n041\0" + bytes(range(256)) * 1024
    path.write_bytes(data)
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error and opened.structured_content["artifact_type"] == "dex"
        handle = {"analysis_id": opened.structured_content["analysis_id"]}
        reply = await client.call_tool("apk_list_entries", handle)
        assert not reply.is_error and len(reply.structured_content["items"]) == 1
        entry = reply.structured_content["items"][0]
        assert entry["path"] == path.name and entry["kind"] == "dex"
        args = {**handle, "path": entry["path"], "structured_only": True}

        first = await client.call_tool("apk_get_resource_content", args)
        assert not first.is_error and first.structured_content["next_byte_offset"] == 128 * 1024
        whole = await client.call_tool("apk_get_resource_content", {**args, "max_bytes": 1024**2})
        assert not whole.is_error and whole.content == []
        result = whole.structured_content
        assert result["status"] == "ok" and result["content_complete"]
        assert result["next_byte_offset"] is None and result["returned_bytes"] == len(data)
        assert result["artifact_sha256"] == opened.structured_content["sha256"]
        assert result["format_validation"] == "not_performed"
        assert result["mime_type"] == "application/octet-stream"
        assert "crc_verified" not in result and "crc32" not in result
        assert base64.b64decode(result["content"], validate=True) == data == path.read_bytes()
        closed = await client.call_tool("close_artifact", handle)
        assert closed.structured_content["closed"]


@pytest.mark.anyio
async def test_resource_media_type_is_a_hint_not_content_validation(settings, tmp_path):
    archive = tmp_path / "resource-types.apk"
    data = {
        "assets/style + icon.PNG": b"\x89PNG\r\n\x1a\nfixture\xff",
        "assets/masquerade.png": b"not a PNG",
        "assets/blob.no-such-extension-173": b"sample\x00bytes",
        "assets/bundle.tar.gz": b"\x1f\x8b\x08\x00sample",
        "res/xml/config.xml": b"<sample><item/></sample>",
    }
    with zipfile.ZipFile(archive, "w") as out:
        for name, value in data.items():
            out.writestr(name, value)
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = tools["apk_get_resource_content"].output_schema
        assert schema["properties"]["mime_type"]["type"] == "string"
        assert set(schema["properties"]["mime_type_source"]["enum"]) == {
            "filename",
            "decoded_xml",
            "fallback",
        }
        loaded = await client.call_tool(
            "load_artifact", {"path": str(archive), "max_uncompressed_bytes": 1024**2}
        )
        handle = {"analysis_id": loaded.structured_content["analysis_id"]}

        async def read(path, **options):
            reply = await client.call_tool(
                "apk_get_resource_content", {**handle, "path": path, **options}
            )
            assert not reply.is_error
            return reply.structured_content

        expected = {
            "assets/style + icon.PNG": ("image/png", "filename"),
            "assets/masquerade.png": ("image/png", "filename"),
            "assets/blob.no-such-extension-173": ("application/octet-stream", "fallback"),
            "assets/bundle.tar.gz": ("application/octet-stream", "fallback"),
        }
        for name, (mime, source) in expected.items():
            page = await read(name)
            assert (page["mime_type"], page["mime_type_source"]) == (mime, source)
            payload = page["content"]
            if page["encoding"] == "base64":
                payload = base64.b64decode(payload, validate=True)
            else:
                payload = payload.encode("utf-8")
            assert payload == data[name] and not page["decoded"] and page["crc_verified"]
        name = "res/xml/config.xml"
        decoded = await read(name, max_bytes=9, structured_only=True)
        assert decoded["mime_type"] == "application/xml"
        assert decoded["mime_type_source"] == "decoded_xml" and decoded["decoded"]
        next_page = await read(name, byte_offset=decoded["next_byte_offset"])
        assert (
            next_page["mime_type_source"] == "decoded_xml"
            and next_page["mime_type"] == "application/xml"
        )
        original = await read(name, decode_xml=False)
        assert original["content"].encode() == data[name] and not original["decoded"]
        assert original["mime_type_source"] == "filename"
        absent = await read("missing.png")
        assert absent["status"] == "not_applicable" and "mime_type" not in absent
        assert (await client.call_tool("close_artifact", handle)).structured_content["closed"]
