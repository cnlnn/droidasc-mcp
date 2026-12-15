"""Ordinary AAR entry navigation agrees with the dedicated native view."""

import base64
import hashlib
import io
import zipfile

import pytest
from mcp import Client

from droidasc_mcp.server import build_server


def write_zip(path, entries):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


async def call(client, name, **arguments):
    reply = await client.call_tool(name, arguments)
    assert not reply.is_error, reply
    assert reply.structured_content is not None, reply
    return reply.structured_content


@pytest.mark.anyio
async def test_aar_native_metadata_agrees_across_list_and_exact_read(settings, tmp_path):
    path = tmp_path / "android-library.aar"
    classes = io.BytesIO()
    write_zip(classes, {"META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n\n"})
    libraries = {
        "jni/x86/libfixture.so": b"\x7fELF\0x86 fixture",
        "jni/arm64-v8a/libfixture.so": b"\x7fELF\0arm64 fixture",
        "lib/x86/liblegacy.so": b"\x7fELF\0legacy fixture",
    }
    write_zip(
        path,
        {
            "AndroidManifest.xml": b'<manifest package="fixture.native"/>',
            "classes.jar": classes.getvalue(),
            "R.txt": b"",
            **libraries,
            "jni/x86/nested/libignore.so": b"not a direct ABI member",
            "jni/x86/readme.txt": b"not a library",
            "assets/jni/x86/libignore.so": b"asset, not archive native inventory",
        },
    )
    with zipfile.ZipFile(path) as archive:
        entry_count = len(archive.infolist())
        oracle = {
            name: (info.file_size, info.compress_size, f"{info.CRC:08x}")
            for name in libraries
            for info in (archive.getinfo(name),)
        }
    source_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()

    async with Client(build_server(settings)) as client:
        handle = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": handle["analysis_id"]}
        unfiltered = await call(client, "apk_list_entries", **key)
        assert unfiltered["status"] == "ok" and unfiltered["artifact_sha256"] == source_sha256
        all_rows = {row["path"]: row for row in unfiltered["items"]}
        assert all_rows["jni/x86/nested/libignore.so"]["kind"] == "other"
        assert all_rows["jni/x86/readme.txt"]["abi"] is None
        assert all_rows["assets/jni/x86/libignore.so"]["kind"] == "asset"

        rows, offset = [], 0
        while offset is not None:
            page = await call(
                client, "apk_list_entries", **key, kind="native", offset=offset, limit=1
            )
            assert page["status"] == "ok" and page["total"] == len(libraries)
            assert page["artifact_sha256"] == source_sha256 and len(page["items"]) == 1
            rows.extend(page["items"])
            offset = page["next_offset"]
            assert offset is None or offset == len(rows) < len(libraries)
        assert [row["path"] for row in rows] == sorted(libraries)
        assert rows == [all_rows[name] for name in sorted(libraries)]

        dedicated = await call(client, "apk_list_native_libraries", **key)
        fields = ("path", "abi", "size_bytes", "compressed_size_bytes")
        assert dedicated["abis"] == ["arm64-v8a", "x86"]
        assert {tuple(row[k] for k in fields) for row in rows} == {
            tuple(row[k] for k in fields) for row in dedicated["items"]
        }
        summarized = await call(client, "apk_get_summary", **key, limit=1)
        assert summarized["artifact_sha256"] == source_sha256
        summary = summarized["summary"]
        assert summary["entry_count"] == entry_count
        assert summary["native_library_count"] == dedicated["total"] == len(libraries)
        assert summary["native_abis"] == dedicated["abis"]
        assert summary["native_abi_count"] == dedicated["abi_count"]
        assert not summary["native_abis_truncated"]
        for row in rows:
            name = row["path"]
            assert row["kind"] == "native" and row["abi"] == name.split("/")[1]
            assert (row["size_bytes"], row["compressed_size_bytes"], row["crc32"]) == oracle[name]
            read = await call(
                client, "apk_get_resource_content", **key, path=name, decode_xml=False
            )
            assert read["status"] == "ok" and read["artifact_sha256"] == source_sha256
            assert read["kind"] == "native" and read["abi"] == row["abi"] and read["crc_verified"]
            assert base64.b64decode(read["content"], validate=True) == libraries[name]
        closed = await call(client, "close_artifact", **key)
        assert closed["closed"] and not closed["cleanup_pending"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == source_sha256


@pytest.mark.anyio
@pytest.mark.parametrize(("suffix", "prefix"), [("apk", ""), ("aab", "base/")])
async def test_non_aar_jni_remains_other(settings, tmp_path, suffix, prefix):
    path = tmp_path / f"ordinary.{suffix}"
    lib, ignored = f"{prefix}lib/x86/libfixture.so", f"{prefix}jni/x86/libother.so"
    write_zip(path, {lib: b"fixture library", ignored: b"unrelated member"})

    async with Client(build_server(settings)) as client:
        handle = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": handle["analysis_id"]}
        inventory = await call(client, "apk_list_entries", **key)
        rows = {row["path"]: row for row in inventory["items"]}
        assert (rows[lib]["kind"], rows[lib]["abi"]) == ("native", "x86")
        assert (rows[ignored]["kind"], rows[ignored]["abi"]) == ("other", None)
        narrowed = await call(client, "apk_list_entries", **key, kind="native")
        assert narrowed["items"] == [rows[lib]]
        dedicated = await call(client, "apk_list_native_libraries", **key)
        assert [row["path"] for row in dedicated["items"]] == [lib]
        summary = (await call(client, "apk_get_summary", **key))["summary"]
        assert summary["entry_count"] == 2 and summary["native_library_count"] == 1
        assert summary["native_abis"] == dedicated["abis"] == ["x86"]
        assert (await call(client, "close_artifact", **key))["closed"]
