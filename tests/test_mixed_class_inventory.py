"""Mixed class pages preserve immutable artifact evidence and occurrence identity."""

import hashlib
import io
import os
import struct
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest
from dex041_fixture import dex041_container
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_dex import empty_dex

from droidasc_mcp.service import DroidAscService


def make_aar(path, *, entry="classes.dex", unique="B"):
    nested = io.BytesIO()
    with zipfile.ZipFile(nested, "w", compression=zipfile.ZIP_DEFLATED) as jar:
        jar.writestr("oracle/A.class", b"jvm")
        jar.writestr("inner.dex", dex041_container(("A",)))
    data = dex041_container(("A", unique))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr(entry, data)
        package.writestr("oracle/A.class", b"outer")
        package.writestr("classes.jar", nested.getvalue())
    return struct.unpack_from("<I", data, 32)[0]


def list_classes(service, key, *, offset=0, limit=200, query=None, **options):
    return service.query_dex_session(
        key,
        operation="list_classes" if query is None else "search_classes",
        class_scope="all",
        offset=offset,
        limit=limit,
        **({"value": query} if query is not None else {}),
        **options,
    )


@pytest.mark.anyio
async def test_mixed_pages_and_diff_over_stdio_after_original_files_are_removed(tmp_path):
    left, right = tmp_path / "left.aar", tmp_path / "right.aar"
    next_logical = make_aar(left)
    make_aar(right, entry="classes2.dex", unique="C")
    expected_digests = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (left, right)]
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

        async def call(tool, **query):
            result = await client.call_tool(tool, query)
            assert not result.is_error, result
            return result.structured_content

        handles = [
            await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
            for path in (left, right)
        ]
        assert [handle["sha256"] for handle in handles] == expected_digests
        left_id, right_id = (handle["analysis_id"] for handle in handles)
        for path in (left, right):
            path.unlink()
        first = await call("apk_list_classes", analysis_id=left_id, class_scope="all", limit=2)
        assert "selected_modules" not in first
        assert first["class_scope"] == "all" and first["artifact_sha256"] == expected_digests[0]
        assert first["artifact_path"] == str(left) and first["analysis_id"] == left_id
        assert first["total"] == 5 and first["next_offset"] == 2 and first["has_more"]
        assert first["jvm_decompilation"] is False
        second = await call(
            "apk_list_classes", analysis_id=left_id, class_scope="all", offset=2, limit=3
        )
        assert not second["has_more"] and second["next_offset"] is None
        assert first["items"] + second["items"] == [
            {
                "class_name": "Loracle/A;",
                "kind": "dex_class",
                "path": "classes.dex",
                "logical_header_offset": 0,
            },
            {
                "class_name": "Loracle/A;",
                "kind": "dex_class",
                "path": "classes.jar!/inner.dex",
                "logical_header_offset": 0,
            },
            {
                "class_name": "Loracle/A;",
                "kind": "jvm_class",
                "path": "classes.jar!/oracle/A.class",
                "size_bytes": 3,
            },
            {
                "class_name": "Loracle/A;",
                "kind": "jvm_class",
                "path": "oracle/A.class",
                "size_bytes": 5,
            },
            {
                "class_name": "Loracle/B;",
                "kind": "dex_class",
                "path": "classes.dex",
                "logical_header_offset": next_logical,
            },
        ]
        filtered = await call(
            "apk_list_classes",
            analysis_id=left_id,
            class_scope="all",
            query="ORACLE.A",
            prefix="oracle.",
        )
        assert filtered["total"] == 4 and filtered["items"] == first["items"] + second["items"][:2]
        diff = await call("apk_diff", left_analysis_id=left_id, right_analysis_id=right_id, limit=1)
        assert diff["left_sha256"] == expected_digests[0]
        assert diff["right_sha256"] == expected_digests[1]
        assert diff["left_artifact_path"] == str(left) and diff["right_artifact_path"] == str(right)
        assert diff["counts"] == {"added": 2, "removed": 2, "common": 3}
        assert "left_selected_modules" not in diff and "right_selected_modules" not in diff
        assert diff["comparison"] == "class_origin_identities_only"
        assert diff["behavior_comparison"] == "not_performed" and diff["next_offset"] == 1
        ids = {"left_analysis_id": left_id, "right_analysis_id": right_id}
        assert diff == await call("apk_diff", **ids, view="origins", limit=1)
        assert "origin_changed_count" not in diff
        rest = await call(
            "apk_diff", left_analysis_id=left_id, right_analysis_id=right_id, offset=1
        )
        assert not rest["has_more"] and rest["next_offset"] is None
        assert [
            (row["class_name"], row["path"], row["change"]) for row in diff["items"] + rest["items"]
        ] == [
            ("Loracle/A;", "classes.dex", "removed"),
            ("Loracle/A;", "classes2.dex", "added"),
            ("Loracle/B;", "classes.dex", "removed"),
            ("Loracle/C;", "classes2.dex", "added"),
        ]
        first = await call("apk_diff", **ids, view="identities", limit=1)
        assert first["left_sha256"] == expected_digests[0]
        assert first["right_sha256"] == expected_digests[1]
        assert first["left_artifact_path"] == str(left)
        assert first["right_artifact_path"] == str(right)
        assert first["comparison"] == "class_descriptor_identities_by_kind"
        assert first["behavior_comparison"] == "not_performed"
        assert first["counts"] == {"added": 1, "removed": 1, "common": 2}
        assert first["origin_changed_count"] == 1
        assert first["total"] == 3 and first["has_more"] and first["next_offset"] == 1
        assert first["items"] == [
            {
                "kind": "dex_class",
                "class_name": "Loracle/A;",
                "change": "origins_changed",
                "left_origin_count": 2,
                "right_origin_count": 2,
                "added_origin_count": 1,
                "removed_origin_count": 1,
            },
        ]
        rest = await call("apk_diff", **ids, view="identities", offset=first["next_offset"])
        assert rest["counts"] == first["counts"]
        assert rest["origin_changed_count"] == first["origin_changed_count"]
        assert not rest["has_more"] and rest["next_offset"] is None
        assert [(row["class_name"], row["change"]) for row in rest["items"]] == [
            ("Loracle/B;", "removed"),
            ("Loracle/C;", "added"),
        ]
        assert rest["items"][0]["left_origin"] == {
            "path": "classes.dex",
            "logical_header_offset": next_logical,
        }
        assert rest["items"][1]["right_origin"] == {
            "path": "classes2.dex",
            "logical_header_offset": next_logical,
        }
        await call("close_artifact", analysis_id=right_id)
        assert (await call("apk_diff", left_analysis_id=left_id, right_analysis_id=right_id))[
            "code"
        ] == "session_not_found"


def test_raw_dex_diff_tracks_members_not_external_filename(settings, tmp_path):
    left, right = tmp_path / "left.dex", tmp_path / "right.dex"
    left.write_bytes(dex041_container(("A", "B")))
    right.write_bytes(dex041_container(("A", "C")))
    with closing(DroidAscService(settings)) as service:
        left_id, right_id = (
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (left, right)
        )
        result = service.diff_artifact_classes(left_id, right_id)
        assert result["counts"] == {"added": 1, "removed": 1, "common": 1}, result
        assert [(row["path"], row["change"]) for row in result["items"]] == [
            ("left.dex", "removed"),
            ("right.dex", "added"),
        ]
        identity = service.diff_artifact_classes(left_id, right_id, view="identities")
        assert identity["counts"] == result["counts"]
        assert identity["origin_changed_count"] == 0
        assert [row["change"] for row in identity["items"]] == ["removed", "added"]
        assert not service.sessions.entries[left_id].root.exists()
        assert not service.sessions.entries[right_id].root.exists()
        same = service.diff_artifact_classes(left_id, left_id)
        assert same["counts"] == {"added": 0, "removed": 0, "common": 2}
        same_identity = service.diff_artifact_classes(left_id, left_id, view="identities")
        assert same_identity["counts"] == same["counts"] and same_identity["items"] == []
        snapshot = service.sessions.entries[right_id].snapshot
        original = snapshot.stat()
        broken = bytearray(snapshot.read_bytes())
        broken[-1] ^= 0xFF
        snapshot.write_bytes(broken)
        os.utime(snapshot, ns=(original.st_atime_ns, original.st_mtime_ns))
        assert service.diff_artifact_classes(left_id, right_id)["code"] == "input_changed"
        assert list_classes(service, right_id)["code"] == "input_changed"
        assert service.sessions.status()["active_queries"] == 0


def test_identity_diff_follows_single_origin_moves(settings, tmp_path):
    left, right = tmp_path / "left.aar", tmp_path / "right.aar"
    data = dex041_container(("A", "B"))
    second_header = struct.unpack_from("<I", data, 32)[0]
    for path, entry in ((left, "classes2.dex"), (right, "classes10.dex")):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(entry, data)
    with closing(DroidAscService(settings)) as service:
        left_id, right_id = (
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (left, right)
        )
        result = service.diff_artifact_classes(left_id, right_id, view="identities")
        assert result["counts"] == {"added": 0, "removed": 0, "common": 2}
        assert result["origin_changed_count"] == 2
        assert result["items"] == [
            {
                "kind": "dex_class",
                "class_name": f"Loracle/{name};",
                "change": "moved",
                "left_origin_count": 1,
                "right_origin_count": 1,
                "added_origin_count": 1,
                "removed_origin_count": 1,
                "left_origin": {"path": "classes2.dex", "logical_header_offset": offset},
                "right_origin": {"path": "classes10.dex", "logical_header_offset": offset},
            }
            for name, offset in (("A", 0), ("B", second_header))
        ]


def test_bad_standard_dex_is_not_hidden_by_jvm_inventory(settings, tmp_path):
    path = tmp_path / "invalid.jar"
    corrupt = empty_dex()
    corrupt[12] ^= 0xFF
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("example/Only.class", b"class")
        archive.writestr("classes.dex", corrupt)
    with closing(DroidAscService(settings)) as service:
        key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        assert list_classes(service, key)["code"] == "integrity_mismatch"
        assert service.diff_artifact_classes(key, key)["code"] == "integrity_mismatch"


def test_class_inventory_disk_limit_reports_no_partial_pages(settings, tmp_path):
    jar = tmp_path / "limited.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("oracle/A.class", b"class")
    with closing(DroidAscService(replace(settings, max_xref_index_bytes=4096))) as service:
        key = service.load_artifact(str(jar), max_uncompressed_bytes=1024**2)["analysis_id"]
        for result in (
            list_classes(service, key),
            service.diff_artifact_classes(key, key),
            service.diff_artifact_classes(key, key, view="identities"),
        ):
            assert result["status"] == "error" and result["code"] == "inventory_limit"
            assert "items" not in result and "counts" not in result
        assert service.sessions.status()["active_queries"] == 0


def test_class_inventory_retains_codepoint_order_and_out_of_range_pages(settings, tmp_path):
    names = ["Loracle/\U00010000;", "Loracle/\ue000;", "Loracle/Z;"]
    left, right = tmp_path / "left.jar", tmp_path / "right.jar"
    with zipfile.ZipFile(left, "w") as archive:
        archive.writestr("oracle/Existing.class", b"class")
    with zipfile.ZipFile(right, "w") as archive:
        archive.writestr("oracle/Existing.class", b"class")
        for name in names:
            archive.writestr(name[1:-1] + ".class", b"class")
    with closing(DroidAscService(settings)) as service:
        old, new = (
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (left, right)
        )
        result = list_classes(service, new)
        assert [item["class_name"] for item in result["items"]] == sorted(
            ["Loracle/Existing;", *names]
        )
        beyond = list_classes(service, new, offset=2**80)
        assert beyond["total"] == 4 and beyond["items"] == [] and beyond["next_offset"] is None
        for view in ("origins", "identities"):
            result = service.diff_artifact_classes(old, new, view=view)
            assert result["counts"] == {"common": 1, "added": 3, "removed": 0}
            assert [item["class_name"] for item in result["items"]] == sorted(names)


def test_mixed_pages_keep_all_rows_under_wire_budget(settings, tmp_path):
    path, before = tmp_path / "mixed.jar", tmp_path / "before.jar"
    dex = dex041_container(("A",))
    with zipfile.ZipFile(before, "w") as archive:
        archive.writestr("classes.dex", dex)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes.dex", dex)
        for index in range(15):
            archive.writestr(f"pkg/Class{index:02d}{'Q' * 90}.class", b"class")
    with closing(DroidAscService(replace(settings, max_output_bytes=1450))) as service:
        key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        offset, rows = 0, []
        while offset is not None:
            page = list_classes(service, key, offset=offset)
            assert page["status"] == "ok", page
            if page["has_more"]:
                assert page["page_limited_by"] == "response_bytes"
                assert page["next_offset"] == offset + len(page["items"]) > offset
            rows.extend(page["items"])
            offset = page["next_offset"]
        assert len(rows) == 16
        assert len({row["path"] for row in rows}) == 16
        assert rows[0]["class_name"] == "Loracle/A;"
        left = service.load_artifact(str(before), max_uncompressed_bytes=1024**2)["analysis_id"]
        offset, changed = 0, []
        while offset is not None:
            result = service.diff_artifact_classes(left, key, view="identities", offset=offset)
            assert result["status"] == "ok", result
            assert result["counts"] == {"added": 15, "removed": 0, "common": 1}
            assert result["total"] == 15 and result["origin_changed_count"] == 0
            if result["has_more"]:
                assert result["page_limited_by"] == "response_bytes"
                assert result["next_offset"] == offset + len(result["items"]) > offset
            changed.extend(result["items"])
            offset = result["next_offset"]
        assert [(row["right_origin"]["path"], row["change"]) for row in changed] == [
            (row["path"], "added") for row in rows[1:]
        ]


def test_mixed_inventory_honors_aab_module_selection(settings, tmp_path):
    path = tmp_path / "multiple.aab"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("base/dex/classes.dex", dex041_container(("A",)))
        archive.writestr("feature/dex/classes.dex", dex041_container(("B",)))
        archive.writestr("oracle/A.class", b"class")
    with closing(DroidAscService(settings)) as service:
        base = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        all_modules = service.load_artifact(str(path), module="*", max_uncompressed_bytes=1024**2)[
            "analysis_id"
        ]
        base_classes = list_classes(service, base)
        assert base_classes["selected_modules"] == ["base"]
        assert [row["path"] for row in base_classes["items"]] == [
            "base/dex/classes.dex",
            "oracle/A.class",
        ]
        result = service.diff_artifact_classes(base, all_modules)
        assert result["left_sha256"] == result["right_sha256"]
        assert result["left_selected_modules"] == ["base"]
        assert result["right_selected_modules"] == ["base", "feature"]
        assert result["counts"] == {"added": 1, "removed": 0, "common": 2}, result
        assert result["items"][0]["path"] == "feature/dex/classes.dex"


def test_class_diff_pins_both_artifacts_during_close(settings, tmp_path, monkeypatch):
    left, right = tmp_path / "old.jar", tmp_path / "new.jar"
    for path, name in ((left, "old"), (right, "new")):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"pkg/{name}.class", b"class")
    with closing(DroidAscService(settings)) as service:
        left_id, right_id = (
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (left, right)
        )
        started, resume = threading.Event(), threading.Event()
        query = service.runner.query_artifact_classes

        def paused(*args):
            started.set()
            assert resume.wait(5)
            return query(*args)

        monkeypatch.setattr(service.runner, "query_artifact_classes", paused)
        with ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(service.diff_artifact_classes, left_id, right_id)
            try:
                assert started.wait(5)
                for key in (left_id, right_id):
                    assert service.sessions.close(key)["cleanup_pending"]
                    assert service.sessions.entries[key].snapshot.is_file()
            finally:
                resume.set()
            assert task.result(timeout=5)["counts"] == {"added": 1, "removed": 1, "common": 0}
        assert not service.sessions.entries
