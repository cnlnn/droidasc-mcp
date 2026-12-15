"""AAB handle selection can narrow original archive discovery without changing raw reads."""

import hashlib
import zipfile
from dataclasses import replace

import pytest
from mcp import Client

from droidasc_mcp import archive_worker
from droidasc_mcp.server import build_server


async def call(client, name, **arguments):
    reply = await client.call_tool(name, arguments)
    assert not reply.is_error and reply.structured_content is not None, reply
    return reply.structured_content


def write_bundle(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)


@pytest.mark.anyio
async def test_selected_aab_entries_share_one_exact_byte_bounded_page_sequence(settings, tmp_path):
    path = tmp_path / "assets.aab"
    folder = "/".join(["variants" * 15] * 4)
    selected = {
        f"{module}/assets/{folder}/{i:03d}.txt": f"{module}-{i}".encode()
        for module in ("base", "feature")
        for i in range(40)
    }
    outside = f"feature-extra/assets/{folder}/000.txt"
    control = {
        "base": b"top-level file, not a module member",
        "base/custom.txt": b"uncategorized physical module member",
        "BundleConfig.pb": b"metadata",
        outside: b"unselected module, still raw-readable",
        "feature/root/shape.properties": b"shape=circle",
        "feature/manifest/AndroidManifest.xml": b'<manifest package="feature"/>',
        "base/manifest/AndroidManifest.xml": b'<manifest package="base"/>',
    }
    write_bundle(path, {**selected, **control})
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(replace(settings, max_output_bytes=24 * 1024))) as client:
        loaded = await call(
            client,
            "load_artifact",
            path=str(path),
            module=["feature", "base"],
            max_uncompressed_bytes=1024**2,
        )
        key = {"analysis_id": loaded["analysis_id"]}
        common = {
            **key,
            "kind": "asset",
            "scope": "selected_modules",
            "limit": 100,
            "response_byte_limit": 1024**2,
        }
        tools = (await client.list_tools()).tools
        definition = next(tool for tool in tools if tool.name == "apk_list_entries")
        assert definition.input_schema["properties"]["scope"]["default"] == "archive"
        offset, rows, calls = 0, [], 0
        while offset is not None:
            reply = await client.call_tool(
                "apk_list_entries", {**common, "offset": offset, "structured_only": True}
            )
            assert not reply.is_error and not reply.content
            page = reply.structured_content
            assert page["status"] == "ok" and page["artifact_sha256"] == digest
            assert page["entry_scope"] == "selected_modules"
            assert page["selected_modules"] == ["base", "feature"]
            assert page["total"] == len(selected) and page["offset"] == offset
            assert page["items"]
            assert all(row["module"] == row["path"].split("/")[0] for row in page["items"])
            rows.extend(page["items"])
            offset = page["next_offset"]
            calls += 1
            if offset is not None:
                assert page["page_limited_by"] == "response_bytes" and offset == len(rows)
        assert calls > 1 and [row["path"] for row in rows] == sorted(selected)

        # Literal prefix intersects the resolved selection, not a prefix of module names.
        prefix = await call(client, "apk_list_entries", **common, prefix="feature-extra/")
        assert prefix["total"] == 0 and prefix["selected_modules"] == ["base", "feature"]
        other = await call(
            client, "apk_list_entries", **key, scope="selected_modules", kind="other"
        )
        assert [(row["path"], row["module"]) for row in other["items"]] == [
            ("base/custom.txt", "base")
        ]
        archive = await call(client, "apk_list_entries", **key, prefix="feature-extra/")
        assert "entry_scope" not in archive and [row["path"] for row in archive["items"]] == [
            outside
        ]
        untouched = await call(client, "apk_get_resource_content", **key, path=outside)
        assert untouched["content"].encode() == control[outside] and untouched["crc_verified"]
        for row in rows[::20]:
            read = await call(client, "apk_get_resource_content", **key, path=row["path"])
            assert (
                read["content"].encode() == selected[row["path"]] and read["crc32"] == row["crc32"]
            )
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


@pytest.mark.anyio
async def test_selected_aab_entry_scope_resolves_default_star_and_missing_handles(
    settings, tmp_path
):
    path = tmp_path / "small.aab"
    write_bundle(path, {"base/assets/base.txt": b"base", "feature/assets/extra.txt": b"feature"})
    empty = tmp_path / "empty.aab"
    write_bundle(empty, {"BundleConfig.pb": b"no modules"})
    apk = tmp_path / "plain.apk"
    write_bundle(apk, {"assets/base.txt": b"apk"})
    dex = tmp_path / "raw.dex"
    dex.write_bytes(b"dex\n035\0fixture")
    compatible = ((path, None, ["base"]), (path, "*", ["base", "feature"]))
    failed = (
        (path, "missing", "module_not_found"),
        (path, ["base", "missing"], "module_not_found"),
        (empty, "*", "module_not_found"),
        (apk, None, "invalid_query"),
        (dex, None, "invalid_query"),
    )
    async with Client(build_server(settings)) as client:
        for fixture, module, expected in (*compatible, *failed):
            loaded = await call(
                client,
                "load_artifact",
                path=str(fixture),
                module=module,
                max_uncompressed_bytes=1024**2,
            )
            key = {"analysis_id": loaded["analysis_id"]}
            result = await call(client, "apk_list_entries", **key, scope="selected_modules")
            if isinstance(expected, list):
                assert result["status"] == "ok" and result["selected_modules"] == expected
                assert [row["module"] for row in result["items"]] == expected
            else:
                assert result["status"] == "error" and result["code"] == expected
            assert (await call(client, "close_artifact", **key))["closed"]


def test_selected_aab_scope_rejects_stateless_archive_requests(tmp_path):
    bundle = tmp_path / "direct.aab"
    write_bundle(bundle, {"base/assets/file.txt": b"content"})
    result = archive_worker.analyze(
        {
            "apk_path": str(bundle),
            "allowed_roots": [str(tmp_path)],
            "max_input_bytes": 1024**2,
            "max_page_size": 100,
            "query": {"operation": "list_entries", "scope": "selected_modules"},
        }
    )
    assert result["status"] == "error" and result["code"] == "invalid_query"
