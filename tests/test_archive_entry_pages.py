"""Long archive names retain ordered inventory continuation under byte limits."""

import hashlib
import json
import sys
import zipfile
from dataclasses import replace

import pytest
from mcp import Client
from test_dex import empty_dex

from droidasc_mcp import archive_worker
from droidasc_mcp.archive_checks import DEFAULT_ARCHIVE_RESPONSE_BYTES, archive_response_cap
from droidasc_mcp.server import build_server


def member_name(index):
    return f"feature-b/assets/{'theme-' * 22}/{'variant-' * 17}/{index:04d}-description.txt"


@pytest.mark.parametrize(
    ("path", "artifact_kind", "expected"),
    [
        ("feature.DEX", "apk", "dex"),
        ("lib/feature.dex", "apk", "other"),
        ("assets/feature.dex", "apk", "asset"),
        ("res/raw/feature.dex", "apk", "resource"),
        ("META-INF/feature.dex", "apk", "metadata"),
        ("base/dex/feature.DEX", "aab", "dex"),
        ("base/assets/feature.dex", "aab", "asset"),
        ("feature.dex", "aab", "other"),
        ("classes.dex", "aab", "dex"),
    ],
)
def test_dex_entry_kind_preserves_archive_path_categories(path, artifact_kind, expected):
    assert archive_worker.entry_kind(path, artifact_kind) == expected


@pytest.mark.anyio
@pytest.mark.parametrize("suffix", [".apk", ".jar", ".zip", ".aar"])
async def test_handle_lists_and_reads_analyzable_top_level_dex_name(settings, tmp_path, suffix):
    path = tmp_path / ("code" + suffix)
    data = empty_dex()
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("feature.DEX", data)
        archive.writestr("assets/control.dex", data)
    async with Client(build_server(settings)) as client:

        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.is_error, result
            return result.structured_content

        loaded = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": loaded["analysis_id"]}
        assert loaded["dex_count"] == 2
        summary = await call("apk_get_summary", **key)
        assert summary["dex_entries"] == ["assets/control.dex", "feature.DEX"]
        all_entries = await call("apk_list_entries", **key)
        assert [(row["path"], row["kind"]) for row in all_entries["items"]] == [
            ("assets/control.dex", "asset"),
            ("feature.DEX", "dex"),
        ]
        selected = await call("apk_list_entries", **key, kind="dex")
        assert selected["total"] == 1 and selected["items"] == all_entries["items"][1:]
        read = await call("apk_get_resource_content", **key, path="feature.DEX")
        assert (
            read["kind"] == "dex" and read["crc_verified"] and read["returned_bytes"] == len(data)
        )
        assert (await call("close_artifact", **key))["closed"]


@pytest.mark.parametrize(
    ("source_bound", "operation", "requested", "expected"),
    [
        (True, "list_entries", 1024**2, 1024**2),
        (False, "list_entries", 1024**2, DEFAULT_ARCHIVE_RESPONSE_BYTES),
        (True, "read_entry", 1024**2, DEFAULT_ARCHIVE_RESPONSE_BYTES),
        (True, "list_entries", 1024**2 + 1, DEFAULT_ARCHIVE_RESPONSE_BYTES),
        (True, "list_entries", "1048576", DEFAULT_ARCHIVE_RESPONSE_BYTES),
    ],
)
def test_larger_archive_list_envelope_is_explicit_and_handle_bound(
    source_bound, operation, requested, expected
):
    query = {"operation": operation, "response_byte_limit": requested, "offset": 301}
    assert archive_response_cap(query, source_bound=source_bound) == expected


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("name_repeats", "output_cap", "expected_pages"),
    [(1, 1024**2, 1), (3, 650 * 1024, 2)],
    ids=["fits-larger-page", "respects-server-cap"],
)
async def test_explicit_large_entry_page_keeps_complete_rows(
    settings, tmp_path, name_repeats, output_cap, expected_pages
):
    bundle = tmp_path / "large.aab"
    paths = [
        "feature-b/assets/" + ("folder-" * (43 * name_repeats)) + f"/{i:04d}-resource"
        for i in range(904)
    ]
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("BundleConfig.pb", b"fixture metadata")
        for name in reversed(paths):
            archive.writestr(name, b"x")
    config = replace(settings, max_page_size=1000, max_output_bytes=output_cap)
    async with Client(build_server(config)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(bundle), "max_uncompressed_bytes": 1024**2}
        )
        key = {"analysis_id": opened.structured_content["analysis_id"]}
        args = {**key, "kind": "asset", "prefix": "feature-b/", "limit": 1000}
        default = await client.call_tool("apk_list_entries", args)
        assert not default.is_error and default.content
        assert default.structured_content["has_more"]
        rows, page_count, offset = [], 0, 0
        while offset is not None:
            reply = await client.call_tool(
                "apk_list_entries",
                {**args, "offset": offset, "response_byte_limit": 1024**2, "structured_only": True},
            )
            assert not reply.is_error and reply.content == [], reply
            result = reply.structured_content
            assert result["status"] == "ok" and result["total"] == len(paths)
            assert result["artifact_sha256"] == opened.structured_content["sha256"]
            page_count += 1
            rows.extend(result["items"])
            offset = result["next_offset"]
            if offset is not None:
                assert result["page_limited_by"] == "response_bytes"
                assert result["response_byte_limit"] == output_cap - 1
                assert offset == len(rows) > default.structured_content["next_offset"]
        assert page_count == expected_pages
        assert [(row["path"], row["module"]) for row in rows] == [
            (name, "feature-b") for name in paths
        ]
        assert (await client.call_tool("close_artifact", key)).structured_content["closed"]


def test_archive_listing_projects_rows_only_after_filter_and_page(monkeypatch):
    names = ["z/nope", "assets/c", "assets/a", "assets/d/", "assets/b", "assets/e"]
    entries = {name: zipfile.ZipInfo(name) for name in names}
    for info in entries.values():
        info.CRC = 0
    row, classified, projected = archive_worker.entry_row, [], []
    kind = archive_worker.entry_kind

    def mark_classified(name, artifact_kind=None):
        classified.append(name)
        return kind(name, artifact_kind)

    def mark_projected(info, *args, **kwargs):
        projected.append(info.filename)
        return row(info, *args, **kwargs)

    monkeypatch.setattr(archive_worker, "entry_row", mark_projected)
    monkeypatch.setattr(archive_worker, "entry_kind", mark_classified)
    page = archive_worker._query(
        None,
        entries,
        {
            "operation": "list_entries",
            "prefix": "assets/",
            "kind": "asset",
            "offset": 1,
            "limit": 2,
        },
        100,
    )
    assert classified == ["assets/c", "assets/a", "assets/b", "assets/e"]
    assert projected == ["assets/b", "assets/c"]
    assert page["total"] == 4 and page["next_offset"] == 3


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("row_count", "output_bytes"), [(900, 1024**2), (18, 2400)], ids=["archive-cap", "lower-cap"]
)
async def test_aab_inventory_keeps_prefix_and_complete_order_under_byte_cap(
    settings, tmp_path, row_count, output_bytes
):
    bundle = tmp_path / "resource-heavy.aab"
    base_asset = "base/assets/readme.txt"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BundleConfig.pb", b"fixture metadata")
        archive.writestr("base/manifest/AndroidManifest.xml", b'<manifest package="base"/>')
        archive.writestr("feature-b/manifest/AndroidManifest.xml", b'<manifest package="fixture"/>')
        archive.writestr(base_asset, b"base fixture")
        archive.writestr("feature-b/res/raw/readme.txt", b"feature resource, not an asset")
        for index in reversed(range(row_count)):
            archive.writestr(member_name(index), f"fixture asset {index}\n")

    with zipfile.ZipFile(bundle) as archive:
        oracle = {
            item.filename: (item.file_size, item.compress_size, f"{item.CRC:08x}")
            for item in archive.infolist()
            if item.filename.startswith("feature-b/assets/")
        }
    artifact_sha = hashlib.sha256(bundle.read_bytes()).hexdigest()
    config = replace(settings, max_page_size=1000, max_output_bytes=output_bytes)
    async with Client(build_server(config)) as client:

        async def call(name, **parameters):
            reply = await client.call_tool(name, parameters)
            assert not reply.is_error and reply.structured_content is not None, reply
            return reply.structured_content

        handle = await call(
            "load_artifact",
            path=str(bundle),
            module="feature-b",
            max_uncompressed_bytes=2 * 1024**2,
        )
        key = {"analysis_id": handle["analysis_id"]}
        rows, offset = [], 0
        while offset is not None:
            result = await call(
                "apk_list_entries",
                **key,
                kind="asset",
                prefix="feature-b/",
                offset=offset,
                limit=1000,
            )
            assert result["status"] == "ok", result
            assert result["artifact_sha256"] == artifact_sha
            assert result["limit"] == 1000 and result["offset"] == offset
            assert result["total"] == row_count and result["items"]
            rows.extend(result["items"])
            offset = result["next_offset"]
            assert result["has_more"] is (offset is not None)
            if offset is not None:
                assert result["truncated"] and result["page_limited_by"] == "response_bytes"
                assert (
                    result["response_byte_limit"]
                    == min(output_bytes, DEFAULT_ARCHIVE_RESPONSE_BYTES) - 1
                )
                assert offset == len(rows) < row_count
            else:
                assert len(rows) == row_count and "page_limited_by" not in result

        assert [row["path"] for row in rows] == sorted(oracle)
        for row in rows:
            assert row["kind"] == "asset" and row["module"] == "feature-b"
            assert (row["size_bytes"], row["compressed_size_bytes"], row["crc32"]) == oracle[
                row["path"]
            ]
        recorded = await call("apk_list_entries", **key, kind="asset", prefix="base/")
        assert [row["path"] for row in recorded["items"]] == [base_asset]
        assert "page_limited_by" not in recorded
        assert (await call("close_artifact", **key))["closed"]
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == artifact_sha


def test_unpageable_entry_still_reports_explicit_error(tmp_path, monkeypatch, capsysbinary):
    bundle = tmp_path / "unpageable.apk"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("assets/" + ("long-part" * 10 + "/") * 12 + "one.txt", b"test")
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "apk_path": str(bundle),
                "allowed_roots": [str(bundle.parent)],
                "max_input_bytes": 1024**2,
                "max_output_bytes": 450,
                "max_page_size": 1000,
                "query": {"operation": "list_entries", "limit": 1000},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["archive_worker", str(request)])
    archive_worker.main()
    encoded = capsysbinary.readouterr().out
    assert encoded.endswith(b"\n") and len(encoded) <= 450
    assert json.loads(encoded) == {
        "status": "error",
        "code": "response_limit",
        "message": "Reduce limit or max_bytes",
    }
