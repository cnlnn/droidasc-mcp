"""AAB protobuf XML uses the existing archive and typed resource routes."""

import base64
import hashlib
import json
import zipfile
import zlib
from xml.etree import ElementTree

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from droidasc_mcp.server import build_server

ANDROID = "http://schemas.android.com/apk/res/android"
FORMAT = "aapt2_protobuf_xml"


def embedded(field, value):
    data = value.encode() if isinstance(value, str) else value
    size = len(data)
    length = bytearray()
    while size >= 128:
        length.append((size & 127) | 128)
        size >>= 7
    length.append(size)
    return bytes([field << 3 | 2]) + length + data


def element(tag, attributes=(), children=(), *, namespace=False):
    body = embedded(3, tag)
    if namespace:
        body = embedded(1, embedded(1, "android") + embedded(2, ANDROID)) + body
    for uri, name, value in attributes:
        body += embedded(4, embedded(1, uri) + embedded(2, name) + embedded(3, value))
    for child in children:
        body += embedded(5, child)
    return embedded(1, body)


async def call(client, name, **arguments):
    reply = await client.call_tool(name, arguments)
    assert not reply.is_error and reply.structured_content is not None, reply
    return reply.structured_content


@pytest.mark.anyio
async def test_protobuf_manifest_views_round_trip_from_the_same_handle(settings, tmp_path):
    activity = element("activity", [(ANDROID, "name", ".Main"), (ANDROID, "exported", "false")])
    receiver = element("receiver", [(ANDROID, "name", ".Event"), (ANDROID, "enabled", "@bool/on")])
    sdk = element("uses-sdk", [(ANDROID, "minSdkVersion", "23")])
    app = element("application", children=(activity, receiver))
    proto = element("manifest", [("", "package", "fixture.aab")], (sdk, app), namespace=True)
    path = tmp_path / "example.aab"
    base_entry = "base/manifest/AndroidManifest.xml"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(base_entry, proto)
        archive.writestr("feature/manifest/AndroidManifest.xml", '<manifest package="feature"/>')
        archive.writestr("base/assets/other.xml", proto)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(settings)) as client:
        preview = await call(
            client,
            "asc_inspect_artifact",
            artifact_path=str(path),
            include_summary=True,
            max_uncompressed_bytes=1024**2,
        )
        header = preview["summary"]["manifest"]
        assert (header["status"], header["xml_format"], header["min_sdk"]) == ("ok", FORMAT, "23")
        assert header["resource_values_resolved"] is False and header["entry"] == base_entry

        loaded = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=1024**2
        )
        key = {"analysis_id": loaded["analysis_id"]}
        assert loaded["sha256"] == digest
        summary = await call(client, "apk_get_summary", **key)
        headers = summary["summary"]["manifests"]
        assert headers[0] == header and headers[1]["package_name"] == "feature"
        detailed = await call(client, "apk_get_manifest", **key, module="base", limit=1)
        assert detailed["status"] == "ok" and detailed["next_offset"] == 1
        assert detailed["entry"]["path"] == base_entry and detailed["module"] == "base"
        assert detailed["xml_format"] == FORMAT and detailed["artifact_sha256"] == digest
        follow = await call(client, "apk_get_manifest", **key, module="base", limit=1, offset=1)
        assert follow["xml_format"] == FORMAT and follow["items"][0]["name"] == "fixture.aab.Event"

        compact = await call(
            client, "apk_get_manifest", **key, module="base", view="compact", include_xml=True
        )
        assert compact["xml_complete"] and compact["xml_format"] == FORMAT
        items = {item["name"]: item for item in compact["items"]}
        assert items["fixture.aab.Main"]["exported"] is False
        assert items["fixture.aab.Event"]["enabled"] is None
        root = ElementTree.fromstring(compact["xml"])
        assert root.attrib["package"] == "fixture.aab"
        assert root.find("application/receiver").get(f"{{{ANDROID}}}enabled") == "@bool/on"

        uri = f"droidasc://analysis/{key['analysis_id']}/manifest.xml"
        with pytest.raises(MCPError, match="ambiguous_module"):
            await client.read_resource(uri)
        response = await client.read_resource(uri + "?module=base")
        assert response.contents[0].mime_type == "application/xml"
        assert response.contents[0].text == compact["xml"]
        page_uri = f"droidasc://analysis/{key['analysis_id']}/module/base/manifest"
        pages, offset = [], 0
        while offset is not None:
            raw_page = await client.read_resource(
                page_uri + f"?page_unit=characters&offset={offset}&limit=97"
            )
            page = json.loads(raw_page.contents[0].text)
            assert page["status"] == "ok" and page["offset"] == offset
            assert page["entry"]["path"] == base_entry and page["module"] == "base"
            assert page["xml_sha256"] == hashlib.sha256(compact["xml"].encode()).hexdigest()
            pages.append(page["xml"])
            offset = page["next_offset"]
        assert "".join(pages) == compact["xml"]
        other = await call(client, "apk_get_manifest", **key, module="feature")
        assert other["xml_format"] == "text_xml" and other["package_name"] == "feature"

        decoded = await call(client, "apk_get_resource_content", **key, path=base_entry)
        assert decoded["decoded"] and decoded["crc_verified"] and decoded["xml_format"] == FORMAT
        assert ElementTree.fromstring(decoded["content"]).attrib["package"] == "fixture.aab"
        raw = await call(
            client, "apk_get_resource_content", **key, path=base_entry, decode_xml=False
        )
        assert not raw["decoded"] and raw["crc_verified"] and "xml_format" not in raw
        assert base64.b64decode(raw["content"]) == proto
        unrelated = await call(
            client, "apk_get_resource_content", **key, path="base/assets/other.xml"
        )
        assert not unrelated["decoded"] and unrelated["decoding_status"] == "invalid_xml"
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


@pytest.mark.anyio
async def test_module_protobuf_resource_preserves_raw_bytes_and_pagination(settings, tmp_path):
    proto = element("resources", children=(element("string", [("", "name", "example")]),))
    path = tmp_path / "resources.aab"
    entry = "base/res/values/example.xml"
    invalid = b"\x0a\x7fbroken"
    raw_only = ("base/assets/other.xml", "base/root/other.xml", "BUNDLE-METADATA/other.xml")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("base/manifest/AndroidManifest.xml", "<manifest/>")
        archive.writestr(entry, proto)
        archive.writestr("base/res/broken.xml", invalid)
        archive.writestr("base/res/raw/plain.xml", "<settings/>")
        for other in raw_only:
            archive.writestr(other, proto)

    async with Client(build_server(settings)) as client:
        loaded = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        args = {"analysis_id": loaded["analysis_id"], "path": entry}
        read = "apk_get_resource_content"
        full = await call(client, read, **args)
        assert full["decoded"] and full["decoding_status"] == "ok"
        assert full["module"] == "base" and full["kind"] == "resource"
        assert full["xml_format"] == FORMAT and full["mime_type"] == "application/xml"
        assert ElementTree.fromstring(full["content"]).find("string").get("name") == "example"

        def payload(result):
            value = result["content"]
            return base64.b64decode(value) if result["encoding"] == "base64" else value.encode()

        async def collect(decode_xml):
            offset = 0
            output = bytearray()
            while True:
                result = await call(
                    client, read, **args, decode_xml=decode_xml, byte_offset=offset, max_bytes=13
                )
                assert result["decoded"] is decode_xml and result["byte_offset"] == offset
                output.extend(payload(result))
                if not result["truncated"]:
                    assert result["next_byte_offset"] is None
                    return output
                offset = result["next_byte_offset"]
                assert offset == len(output)

        assert await collect(True) == full["content"].encode()
        assert await collect(False) == proto
        original = await call(client, read, **args, decode_xml=False)
        assert not original["decoded"] and original["decoding_status"] == "not_requested"
        assert original["crc_verified"] and full["crc_verified"]
        assert original["crc32"] == full["crc32"] == f"{zlib.crc32(proto):08x}"
        assert payload(original) == proto

        async def read_at(other):
            return await call(client, read, **{**args, "path": other})

        for other in raw_only:
            result = await read_at(other)
            assert not result["decoded"] and result["decoding_status"] == "invalid_xml"
            assert payload(result) == proto
        broken = await read_at("base/res/broken.xml")
        assert not broken["decoded"] and broken["crc_verified"]
        assert payload(broken) == invalid
        plain = await read_at("base/res/raw/plain.xml")
        assert plain["decoded"] and plain["xml_format"] == "text_xml"
