"""AAB lookups preserve physical paths and classify metadata by its origin."""

import base64
import hashlib
import zipfile

import pytest
from mcp import Client

from droidasc_mcp.server import build_server


async def call(client, name, **arguments):
    reply = await client.call_tool(name, arguments)
    assert not reply.is_error and reply.structured_content is not None, reply
    return reply.structured_content


@pytest.mark.anyio
async def test_aab_entry_filters_and_raw_reads_keep_metadata_and_root_ownership(settings, tmp_path):
    fields = {
        "BundleConfig.pb": ("metadata", None),
        "BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map": ("metadata", None),
        "BUNDLE-METADATA/assets/origin.txt": ("metadata", None),
        "base/root/META-INF/services/p.Shape": ("resource", "base"),
        "feature/root/shape.properties": ("resource", "feature"),
        "feature/native.pb": ("metadata", "feature"),
        "feature/resources.pb": ("resource", "feature"),
        "feature/assets/logo.png": ("asset", "feature"),
        "feature/extra/unknown.txt": ("other", None),
    }
    path = tmp_path / "fixture.aab"
    data = {name: b"\x01" + name.encode("utf-8") for name in fields}
    manifests = {
        f"{name}/manifest/AndroidManifest.xml": f'<manifest package="{name}"/>'.encode()
        for name in ("base", "feature")
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in {**data, **manifests}.items():
            archive.writestr(name, payload)
    original = hashlib.sha256(path.read_bytes()).hexdigest()

    async with Client(build_server(settings)) as client:
        loaded = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=1024**2
        )
        handle = {"analysis_id": loaded["analysis_id"]}
        summary = await call(client, "apk_get_summary", **handle)
        assert summary["modules"] == summary["selected_modules"] == ["base", "feature"]
        assert summary["summary"]["entry_count"] == len(data) + len(manifests)
        catalog = await call(client, "apk_list_entries", **handle)
        assert catalog["artifact_sha256"] == original and catalog["total"] == len(data) + len(
            manifests
        )
        rows_by_path = {row["path"]: row for row in catalog["items"]}
        for kind in ("metadata", "resource"):
            out, offset = [], 0
            while offset is not None:
                page = await call(
                    client, "apk_list_entries", **handle, kind=kind, offset=offset, limit=1
                )
                assert page["total"] == sum(category == kind for category, _ in fields.values())
                out.extend(page["items"])
                offset = page["next_offset"]
            assert [row["path"] for row in out] == sorted(
                name for name, (category, _) in fields.items() if category == kind
            )
            assert out == [rows_by_path[row["path"]] for row in out]
        for name, (kind, module) in fields.items():
            row = rows_by_path[name]
            assert (row["kind"], row.get("module")) == (kind, module)
            resource = await call(client, "apk_get_resource_content", **handle, path=name)
            assert resource["path"] == name and resource["artifact_sha256"] == original
            assert (resource["kind"], resource.get("module")) == (kind, module)
            assert resource["crc_verified"] and resource["crc32"] == row["crc32"]
            assert base64.b64decode(resource["content"], validate=True) == data[name]
        assert (await call(client, "close_artifact", **handle))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_aab_special_names_do_not_change_plain_apk_inventory(settings, tmp_path):
    fields = [
        "BundleConfig.pb",
        "BUNDLE-METADATA/config.xml",
        "feature/native.pb",
        "feature/root/info.txt",
    ]
    path = tmp_path / "names.apk"
    with zipfile.ZipFile(path, "w") as archive:
        for name in fields:
            archive.writestr(name, b"content")
    async with Client(build_server(settings)) as client:
        loaded = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        handle = {"analysis_id": loaded["analysis_id"]}
        catalog = await call(client, "apk_list_entries", **handle)
        assert {row["path"] for row in catalog["items"]} == set(fields)
        assert all(row["kind"] == "other" and "module" not in row for row in catalog["items"])
        assert (await call(client, "close_artifact", **handle))["closed"]
