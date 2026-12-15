"""Handle-based Manifest and native inventory views retain original provenance."""

import hashlib
import json
import zipfile
from dataclasses import replace
from urllib.parse import urlencode
from xml.etree.ElementTree import fromstring

import pytest
from mcp import Client

from droidasc_mcp.server import build_server


def write_archive(tmp_path, name, entries):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for entry, data in entries.items():
            archive.writestr(entry, data)
    return path


async def call(client, name, **kwargs):
    result = await client.call_tool(name, kwargs)
    assert not result.is_error, result
    return result.structured_content


@pytest.mark.anyio
async def test_combined_manifest_matches_detail_and_xml_from_private_snapshot(settings, tmp_path):
    path = write_archive(
        tmp_path,
        "combined.apk",
        {
            "AndroidManifest.xml": (
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                'package="fixture.views"><application><activity android:name=".Home"/>'
                "</application></manifest>"
            ),
        },
    )
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        summary = await call(client, "apk_get_manifest", **key)
        xml = await call(client, "apk_get_manifest", **key, include_xml=True)

        path.unlink()
        combined = await call(client, "apk_get_manifest", **key, view="combined")

        assert combined["view"] == "combined"
        assert combined["artifact_sha256"] == sha256 and combined["artifact_path"] == str(path)
        assert combined["package_name"] == summary["package_name"] == "fixture.views"
        assert combined["entry"] == summary["entry"] == xml["entry"]
        assert combined["items"] == summary["items"]
        assert combined["xml"] == xml["xml"]
        assert combined["xml_complete"] is True and combined["xml_next_offset"] is None
        assert combined["has_more"] is False
        conflict = await call(client, "apk_get_manifest", **key, view="combined", include_xml=True)
        assert conflict["code"] == "invalid_query"


@pytest.mark.anyio
@pytest.mark.parametrize("view", ["combined", "compact"])
async def test_manifest_with_xml_falls_back_to_existing_xml_pages(settings, tmp_path, view):
    padding = "\n".join(f'<ignored id="{i}">{"x" * 150}</ignored>' for i in range(20))
    path = write_archive(
        tmp_path,
        "fallback.apk",
        {
            "AndroidManifest.xml": (
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                'package="fixture.large"><application><activity android:name=".Home"/>'
                + padding
                + "</application></manifest>"
            ),
        },
    )
    async with Client(build_server(replace(settings, max_output_bytes=2200))) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        combined = await call(
            client, "apk_get_manifest", **key, view=view, include_xml=view == "compact"
        )
        assert combined["status"] == "ok" and combined["items"][0]["name"] == "fixture.large.Home"
        assert combined["view"] == view
        assert "xml" not in combined and combined["xml_complete"] is False
        assert combined["xml_next_offset"] == 0 and combined["next_offset"] is None
        parts, offset = [], combined["xml_next_offset"]
        while offset is not None:
            result = await call(
                client, "apk_get_manifest", **key, include_xml=True, offset=offset, limit=4
            )
            assert result["status"] == "ok"
            assert result["artifact_sha256"] == opened["sha256"]
            parts.append(result["xml"])
            offset = result["next_offset"]
        root = fromstring("\n".join(parts))
        assert root.attrib["package"] == "fixture.large"
        assert [el.attrib["id"] for el in root.findall("application/ignored")] == [
            str(i) for i in range(20)
        ]


@pytest.mark.anyio
async def test_manifest_xml_character_mode_reconstructs_a_line_that_cannot_fit(settings, tmp_path):
    attribute = "a\u2028\U0001f680&amp;&quot;" * 2800
    path = write_archive(
        tmp_path,
        "wide-line.apk",
        {
            "AndroidManifest.xml": (
                '<manifest package="fixture.wide"><application>'
                f'<ignored text="{attribute}"/></application></manifest>'
            )
        },
    )
    maximum = 4096
    async with Client(build_server(replace(settings, max_output_bytes=maximum))) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        args = {**key, "include_xml": True}
        prefix = await call(client, "apk_get_manifest", **args, limit=100)
        assert prefix["status"] == "ok" and prefix["next_offset"] == 2
        assert prefix["page_limited_by"] == "response_bytes"
        line = await call(client, "apk_get_manifest", **args, offset=2, limit=1)
        assert (line["code"], line["retry_page_unit"]) == ("response_limit", "characters")
        wrong_scope = await call(client, "apk_get_manifest", **key, page_unit="characters")
        assert wrong_scope["code"] == "invalid_query"

        for stateless in (False, True):
            offset, chunks, hashes = 0, [], set()
            while offset is not None:
                options = {"offset": offset, "limit": 1_000_000, "page_unit": "characters"}
                if stateless:
                    uri = "droidasc://artifact/manifest?" + urlencode(
                        {"apk_path": str(path), **options}
                    )
                    page = json.loads((await client.read_resource(uri)).contents[0].text)
                else:
                    page = await call(client, "apk_get_manifest", **args, **options)
                assert page["status"] == "ok" and page["offset"] == offset
                assert page["offset_unit"] == "unicode_code_points"
                assert len(json.dumps(page)) < maximum
                hashes.add(page["xml_sha256"])
                chunks.append(page["xml"])
                if page["has_more"]:
                    assert page["next_offset"] == offset + len(page["xml"])
                    assert page["page_limited_by"] == "response_bytes"
                offset = page["next_offset"]
            xml = "".join(chunks)
            value = fromstring(xml).find("application/ignored").attrib["text"]
            assert value == 'a\u2028\U0001f680&"' * 2800
            assert hashes == {hashlib.sha256(xml.encode()).hexdigest()}
            assert page["total"] == len(xml) and len(chunks) > 1
        eof = await call(
            client, "apk_get_manifest", **args, page_unit="characters", offset=len(xml) + 10
        )
        assert eof["status"] == "ok" and eof["xml"] == "" and eof["next_offset"] is None


@pytest.mark.anyio
async def test_combined_explicit_worker_budget_preserves_large_detailed_headers(settings, tmp_path):
    payload = "x" * 600_000
    path = write_archive(
        tmp_path,
        "combined-wide.apk",
        {
            "AndroidManifest.xml": (
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                'package="fixture.big"><application><activity android:name=".First"/>'
                '<activity android:name=".Second"/>'
                f'<meta-data android:name="wide" android:value="{payload}"/>'
                "</application></manifest>"
            )
        },
    )
    async with Client(build_server(replace(settings, max_output_bytes=2 * 1024**2))) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        args = {"analysis_id": opened["analysis_id"], "view": "combined", "limit": 1}
        default = await call(client, "apk_get_manifest", **args)
        assert default["code"] == "response_limit"
        first = await call(client, "apk_get_manifest", **args, response_byte_limit=2 * 1024**2)
        assert first["xml_complete"] and payload in first["xml"]
        assert first["next_offset"] == 1 and len(first["application_metadata"]) == 1
        second = await call(
            client, "apk_get_manifest", **args, response_byte_limit=2 * 1024**2, offset=1
        )
        assert second["status"] == "ok" and not second["has_more"]
        assert second["items"][0]["name"] == "fixture.big.Second"
        assert second["application_metadata"] == first["application_metadata"]
        assert second["xml_complete"] is False and second["xml_next_offset"] == 0
        assert "xml" not in second


@pytest.mark.anyio
async def test_native_libraries_are_sorted_with_paged_abi_origins(settings, tmp_path):
    path = write_archive(
        tmp_path,
        "libraries.apk",
        {
            "lib/x86/liba.so": b"x86",
            "lib/arm64-v8a/libz.so": b"123",
            "assets/libjunk.so": b"not a packaged library",
            "lib/arm64-v8a/liba.so": b"12",
            "lib/arm64-v8a/nested/libirrelevant.so": b"not a direct packaged library",
        },
    )
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        assert "apk_list_native_libraries" in tools
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        path.unlink()

        first = await call(client, "apk_list_native_libraries", **key, limit=2)
        assert first["artifact_sha256"] == sha256 and first["artifact_path"] == str(path)
        assert first["native_scope"] == "archive" and first["abi_count"] == 2
        assert first["abis"] == ["arm64-v8a", "x86"] and not first["abis_truncated"]
        assert first["total"] == 3 and first["has_more"] and first["next_offset"] == 2
        assert [(r["abi"], r["name"], r["path"], r["size_bytes"]) for r in first["items"]] == [
            ("arm64-v8a", "liba.so", "lib/arm64-v8a/liba.so", 2),
            ("arm64-v8a", "libz.so", "lib/arm64-v8a/libz.so", 3),
        ]
        assert all(row["compressed_size_bytes"] > 0 for row in first["items"])
        last = await call(client, "apk_list_native_libraries", **key, offset=first["next_offset"])
        assert last["items"][0]["path"] == "lib/x86/liba.so"
        assert last["abis"] == first["abis"] and last["total"] == first["total"]
        assert not last["has_more"] and last["next_offset"] is None


@pytest.mark.anyio
async def test_native_library_inventory_uses_selected_aab_module_and_aar_jni(settings, tmp_path):
    aab = write_archive(
        tmp_path,
        "libraries.aab",
        {
            "base/lib/arm64-v8a/libbase.so": b"base",
            "feature/lib/x86/libfeature.so": b"feature",
        },
    )
    aar = write_archive(tmp_path, "libraries.aar", {"jni/x86/libaar.so": b"aar"})
    async with Client(build_server(settings)) as client:
        opened = await call(
            client, "load_artifact", path=str(aab), module="feature", max_uncompressed_bytes=1024**2
        )
        scoped = await call(client, "apk_list_native_libraries", analysis_id=opened["analysis_id"])
        assert scoped["native_scope"] == "selected_aab_modules" and scoped["total"] == 1
        assert scoped["selected_modules"] == ["feature"] and scoped["abis"] == ["x86"]
        assert scoped["items"][0]["module"] == "feature"
        assert scoped["items"][0]["path"] == "feature/lib/x86/libfeature.so"
        opened = await call(client, "load_artifact", path=str(aar), max_uncompressed_bytes=1024**2)
        jni = await call(client, "apk_list_native_libraries", analysis_id=opened["analysis_id"])
        assert jni["native_scope"] == "archive" and jni["total"] == 1
        assert jni["items"][0]["path"] == "jni/x86/libaar.so"


@pytest.mark.anyio
async def test_native_library_byte_limit_keeps_continuation_and_raw_dex_is_empty(
    settings, tmp_path
):
    names = [f"lib{x:02d}{'a' * 120}.so" for x in range(12)]
    path = write_archive(
        tmp_path, "bounded.apk", {f"lib/x86/{name}": b"fixture" for name in reversed(names)}
    )
    raw = tmp_path / "standalone.dex"
    raw.write_bytes(b"dex\n039\0")
    async with Client(build_server(replace(settings, max_output_bytes=1600))) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        offset, observed = 0, []
        while offset is not None:
            result = await call(client, "apk_list_native_libraries", **key, offset=offset)
            assert result["status"] == "ok" and result["total"] == len(names)
            if offset == 0:
                assert result["page_limited_by"] == "response_bytes"
                assert result["has_more"] and result["next_offset"] > 0
            observed.extend(row["name"] for row in result["items"])
            offset = result["next_offset"]
        assert observed == names
        opened = await call(client, "load_artifact", path=str(raw), max_uncompressed_bytes=1024**2)
        empty = await call(client, "apk_list_native_libraries", analysis_id=opened["analysis_id"])
        assert empty["status"] == "ok" and empty["native_scope"] == "not_archive"
        assert empty["items"] == empty["abis"] == []
        assert empty["total"] == empty["abi_count"] == 0 and empty["next_offset"] is None
