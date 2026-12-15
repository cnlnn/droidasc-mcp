import hashlib
import json
import sys
import zipfile
import zlib

import pytest
from mcp import Client
from test_aab_proto_manifest import call

from droidasc_mcp import archive_diff
from droidasc_mcp.server import build_server

TOOL = "apk_diff_archive_entries"
BEFORE = bytes.fromhex("4de859339b1c6f2b")
AFTER = bytes.fromhex("84c406966f14e28a")


def write_archive(path, files, *, compress=(), directory=True):
    with zipfile.ZipFile(path, "w") as archive:
        if directory:
            archive.writestr("assets/", b"")
        for name, raw in files.items():
            method = zipfile.ZIP_DEFLATED if name in compress else zipfile.ZIP_STORED
            archive.writestr(name, raw, compress_type=method)


def request(left, right, *, prefix="", budget=16384, cap=256 * 1024, **query):
    return {
        "artifacts": [
            {
                "snapshot_path": str(path),
                "original_path": f"example/{path.name}",
                "expected_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "expected_size": path.stat().st_size,
                "analysis_id": path.stem,
                "preparation_budget": budget,
            }
            for path in (left, right)
        ],
        "query": {"prefix": prefix, "offset": 0, "limit": 100, **query},
        "max_input_bytes": 32 * 1024**2,
        "max_output_bytes": cap,
        "max_page_size": 100,
    }


@pytest.mark.anyio
async def test_archive_diff_detects_crc_collision_and_preserves_original_handle(tmp_path, settings):
    left, right = tmp_path / "left.apk", tmp_path / "right.apk"
    shared = {"assets/shared": b"data", "assets/empty": b"", "assets/repacked": b"pack!" * 320}
    write_archive(left, {**shared, "assets/collision": BEFORE, "assets/old": b"old"})
    write_archive(
        right,
        {**shared, "assets/collision": AFTER, "assets/new": b"new"},
        compress=("assets/repacked",),
        directory=False,
    )
    assert BEFORE != AFTER and zlib.crc32(BEFORE) == zlib.crc32(AFTER)
    left_hash, right_hash = (hashlib.sha256(p.read_bytes()).hexdigest() for p in (left, right))
    async with Client(build_server(settings)) as client:
        old = await call(client, "load_artifact", path=str(left), max_uncompressed_bytes=16384)
        new = await call(client, "load_artifact", path=str(right), max_uncompressed_bytes=16384)
        key = {"left_analysis_id": old["analysis_id"], "right_analysis_id": new["analysis_id"]}
        right.unlink()  # Comparison still reads the private opened snapshot.
        reply = await client.call_tool(TOOL, {**key, "limit": 2, "structured_only": True})
        assert not reply.is_error and not reply.content
        first = reply.structured_content
        second = await call(client, TOOL, **key, offset=first["next_offset"], limit=2)
        assert first["crc_verified"] and first["scope"] == "physical_archive_files"
        assert first["left_sha256"] == left_hash and first["right_sha256"] == right_hash
        assert first["total"] == second["total"] == 4 and second["next_offset"] is None
        assert (
            first["counts"]
            == second["counts"]
            == {
                "added": 1,
                "removed": 1,
                "modified": 1,
                "repacked": 1,
                "unchanged": 2,
            }
        )
        collision, added, removed, repacked = first["items"] + second["items"]
        assert [r["change"] for r in (collision, added, removed, repacked)] == [
            "modified",
            "added",
            "removed",
            "repacked",
        ]
        assert collision["left"]["sha256"] == hashlib.sha256(BEFORE).hexdigest()
        assert collision["right"]["sha256"] == hashlib.sha256(AFTER).hexdigest()
        assert added["left"] is None and removed["right"] is None
        assert repacked["left"]["sha256"] == repacked["right"]["sha256"]
        assert repacked["left"]["compression_method"] == 0
        assert repacked["right"]["compression_method"] == 8
        modified = await call(client, TOOL, **key, change="modified")
        assert modified["total"] == 1 and modified["items"] == [collision]
        assert modified["counts"] == first["counts"]
        classes = await call(client, "apk_diff", **key, view="identities")
        assert classes["total"] == 0 and classes["behavior_comparison"] == "not_performed"
        for handle in (old, new):
            await call(client, "close_artifact", analysis_id=handle["analysis_id"])
        assert (await call(client, TOOL, **key))["code"] == "session_not_found"


def test_prefix_budget_and_self_comparison_keep_physical_aab_scope(tmp_path):
    left, right = tmp_path / "left.aab", tmp_path / "right.aab"
    write_archive(left, {"base/resource": b"A" * 100, "feature/resource": b"a"}, directory=False)
    write_archive(right, {"base/resource": b"B" * 100, "feature/resource": b"b"}, directory=False)
    assert archive_diff.analyze(request(left, right, budget=1))["code"] == "archive_diff_limit"
    filtered = archive_diff.analyze(request(left, right, prefix="feature/", budget=1))
    assert filtered["left_uncompressed_bytes"] == filtered["right_uncompressed_bytes"] == 1
    assert [(row["path"], row["change"]) for row in filtered["items"]] == [
        ("feature/resource", "modified"),
    ]
    same = archive_diff.analyze(request(left, left))
    assert same["crc_verified"] and same["total"] == 0 and same["counts"]["unchanged"] == 2


def test_archive_diff_respects_wire_cap_in_sorted_pages(tmp_path, monkeypatch, capsysbinary):
    left, right = tmp_path / "left.aar", tmp_path / "right.jar"
    names = [f"assets/{n:02}-" + "\u2603" * 100 for n in range(27)]
    write_archive(left, {})
    write_archive(right, dict.fromkeys(reversed(names), b"abc"))
    req = request(left, right, cap=2500)
    query = req["query"]
    path = tmp_path / "request.json"
    monkeypatch.setattr(sys, "argv", ["archive_diff", str(path)])
    observed, pages = [], 0
    while True:
        path.write_text(json.dumps(req), encoding="utf-8")
        archive_diff.main()
        output = capsysbinary.readouterr().out
        assert len(output) <= req["max_output_bytes"] and output.endswith(b"\n")
        reply = json.loads(output)
        assert reply["total"] == len(names) and reply["counts"]["added"] == len(names)
        observed += [r["path"] for r in reply["items"]]
        pages += 1
        if reply["next_offset"] is None:
            break
        assert reply["page_limited_by"] == "response_bytes"
        assert reply["next_offset"] == len(observed) > query["offset"]
        query["offset"] = reply["next_offset"]
    assert pages > 1 and observed == names


def test_archive_diff_refuses_unverified_bytes_either_side(tmp_path, monkeypatch):
    left, right = tmp_path / "left.apk", tmp_path / "right.apk"
    write_archive(left, {"assets/test.bin": b"original-marker"})
    write_archive(right, {"assets/test.bin": b"updated-marker"})
    correct = request(left, right)
    damaged = right.read_bytes().replace(b"updated-marker", b"invalid-marker")
    right.write_bytes(damaged)
    assert archive_diff.analyze(correct)["code"] == "input_changed"
    result = archive_diff.analyze(request(left, right))
    assert result["code"] == "invalid_archive" and "counts" not in result
    write_archive(right, {"assets/test.bin": b"updated-marker"})
    correct = request(left, right)
    evidence = archive_diff._evidence

    def mutate(archive, info):
        result = evidence(archive, info)
        if info is not None and not left.read_bytes().endswith(b"!"):
            left.write_bytes(left.read_bytes() + b"!")
        return result

    monkeypatch.setattr(archive_diff, "_evidence", mutate)
    result = archive_diff.analyze(correct)
    assert result["code"] == "input_changed" and "items" not in result
