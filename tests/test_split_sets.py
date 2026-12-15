"""One code-only handle traces calls across separately packaged APKs."""

import hashlib
import io
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from dex041_fixture import dex041_container

from droidasc_mcp.service import DroidAscService

BASE, FEATURE, LANG = "splits/base + master.apk", "splits/feature.apk", "splits/locale.apk"
ROOT, CALLEE = "Lgraph/A;->root()V", "Lgraph/B;->step(I)V"


def apk(dex=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AndroidManifest.xml", '<manifest package="fixture.splits"/>')
        if dex:
            archive.writestr("classes.dex", dex)
    return buffer.getvalue()


def fixture(path, graph_dex_files, *, duplicate=False):
    first, second = [item.read_bytes() for item in graph_dex_files]
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(FEATURE, apk(first if duplicate else second))
        archive.writestr(BASE, apk(first))
        archive.writestr(LANG, apk())
    return first, second


def query(service, key, operation, **args):
    return service.query_dex_session(key, operation=operation, offset=0, limit=100, **args)


@pytest.mark.parametrize("suffix", (".apks", ".xapk"))
def test_split_set_defined_target_and_independent_lifetime(
    settings, tmp_path, graph_dex_files, suffix
):
    path = tmp_path / ("analysis" + suffix)
    first, second = fixture(path, graph_dex_files)
    with zipfile.ZipFile(path) as archive:
        apk_hashes = [
            hashlib.sha256(archive.read(member)).hexdigest() for member in (BASE, FEATURE)
        ]
    service = DroidAscService(settings)
    try:
        loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        assert loaded["status"] == "ok", loaded
        parent = loaded["analysis_id"]
        base = service.open_split(parent, BASE)
        assert base["status"] == "ok", base
        old = query(service, base["analysis_id"], "get_method_calls", method_descriptor=ROOT)
        assert {item["target_resolution"] for item in old["items"] if item["callee"] == CALLEE} == {
            "not_defined_in_input"
        }
        assert service.close_artifact(base["analysis_id"])["closed"]
        path.write_bytes(b"replaced after load")
        combined = service.open_split_set(parent, [LANG, FEATURE, BASE])
        assert combined["status"] == "ok", combined
        assert combined["selected_splits"] == [BASE, FEATURE, LANG]
        assert combined["capabilities"] == ["dex"] and not combined["split_reconstruction"]
        assert combined["artifact_sha256"] == loaded["sha256"]
        rows = combined["sources"]
        assert [(r["split_entry"], r["split_dex_entry"], r["container_entry"]) for r in rows] == [
            (member, "classes.dex", f"{member}!/classes.dex") for member in (BASE, FEATURE)
        ]
        assert [r["sha256"] for r in rows] == [
            hashlib.sha256(x).hexdigest() for x in (first, second)
        ]
        assert [r["split_apk_sha256"] for r in rows] == apk_hashes
        assert service.close_artifact(parent)["closed"]
        key = combined["analysis_id"]
        result = query(service, key, "get_method_calls", method_descriptor=ROOT)
        hits = [item for item in result["items"] if item["callee"] == CALLEE]
        assert {item["instruction_offset"] for item in hits} == {1, 4}
        assert {item["target_resolution"] for item in hits} == {"defined_in_input"}
        assert {item["target_dex_entry"] for item in hits} == {rows[1]["dex_entry"]}
        supported = service.query_artifact(key, operation="artifact_inventory")
        assert supported["code"] == "archive_not_applicable"
        root = Path(service.sessions.entries[key].storage.name)
        assert service.close_artifact(key)["closed"] and not root.exists()
    finally:
        service.close()


def test_split_set_rejects_ambiguous_missing_unsafe_and_empty_code(
    settings, tmp_path, graph_dex_files
):
    path = tmp_path / "analysis.apks"
    fixture(path, graph_dex_files, duplicate=True)
    service = DroidAscService(settings)
    try:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        for names, code in (
            ([], "invalid_split"),
            ([BASE, BASE], "invalid_split"),
            ([BASE, "../a.apk"], "unsafe_entry"),
            (["missing.apk"], "split_not_found"),
            ([LANG], "no_analyzable_dex"),
            ([FEATURE, BASE], "duplicate_class"),
        ):
            result = service.open_split_set(parent, names)
            assert result["code"] == code, result
            assert set(service.sessions.entries) == {parent}
            assert service.sessions.reserved == service.sessions.opening == 0
    finally:
        service.close()


def test_corrupt_outer_crc_prevents_split_set_publication(settings, tmp_path, graph_dex_files):
    path = tmp_path / "corrupt.apks"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(BASE, apk(graph_dex_files[0].read_bytes()))
    with path.open("r+b") as stream:
        offset = 30 + len(BASE.encode("ascii")) + 48
        stream.seek(offset)
        byte = stream.read(1)[0]
        stream.seek(offset)
        stream.write(bytes([byte ^ 1]))
    service = DroidAscService(settings)
    try:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        result = service.open_split_set(parent, [BASE])
        assert result["code"] == "invalid_container", result
        assert set(service.sessions.entries) == {parent}
    finally:
        service.close()


def test_split_set_class_inventory_and_diff_outlive_parent(settings, tmp_path, graph_dex_files):
    path = tmp_path / "selected.apks"
    fixture(path, graph_dex_files)
    with closing(DroidAscService(settings)) as service:
        loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        parent = loaded["analysis_id"]
        left, right = (
            service.open_split_set(parent, selected)["analysis_id"]
            for selected in ([LANG, BASE], [LANG, FEATURE, BASE])
        )
        assert service.close_artifact(parent)["closed"]
        path.unlink()

        listed = query(service, right, "list_classes", class_scope="all")
        assert listed["status"] == "ok" and listed["selected_splits"] == [BASE, FEATURE, LANG]
        assert (
            listed["artifact_path"] == str(path) and listed["artifact_sha256"] == loaded["sha256"]
        )
        assert [(row["class_name"], row["path"]) for row in listed["items"]] == [
            ("Lgraph/A;", f"{BASE}!/classes.dex"),
            ("Lgraph/B;", f"{FEATURE}!/classes.dex"),
        ]
        found = query(service, right, "search_classes", class_scope="all", value="graph.B")
        assert found["items"] == listed["items"][1:]

        origins = service.diff_artifact_classes(left, right)
        assert origins["status"] == "ok" and origins["left_sha256"] == origins["right_sha256"]
        assert origins["left_selected_splits"] == [BASE, LANG]
        assert origins["right_selected_splits"] == [BASE, FEATURE, LANG]
        assert origins["counts"] == {"added": 1, "removed": 0, "common": 1}
        assert origins["items"] == [{**listed["items"][1], "change": "added"}]
        identities = service.diff_artifact_classes(right, left, view="identities")
        assert identities["counts"] == {"added": 0, "removed": 1, "common": 1}
        assert identities["items"][0]["left_origin"] == {"path": f"{FEATURE}!/classes.dex"}
        assert identities["items"][0]["change"] == "removed"

        jar = tmp_path / "single.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("graph/A.class", b"jvm")
        other = service.load_artifact(str(jar), max_uncompressed_bytes=1024**2)["analysis_id"]
        mixed = service.diff_artifact_classes(left, other, view="identities")
        assert mixed["counts"] == {"common": 0, "added": 1, "removed": 1}
        assert {row["kind"] for row in mixed["items"]} == {"dex_class", "jvm_class"}


def test_split_class_inventory_verifies_041_views_and_prepared_digest(settings, tmp_path):
    path = tmp_path / "views.xapk"
    data = dex041_container(("A", "B"))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(BASE, apk(data))
    with closing(DroidAscService(settings)) as service:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        opened = service.open_split_set(parent, [BASE])
        assert opened["status"] == "ok", opened
        key = opened["analysis_id"]
        result = query(service, key, "list_classes", class_scope="all")
        assert result["status"] == "ok", result
        assert [(row["path"], row["logical_header_offset"]) for row in result["items"]] == [
            (f"{BASE}!/classes.dex", offset)
            for offset in (0, int.from_bytes(data[32:36], "little"))
        ]
        assert service.diff_artifact_classes(key, key)["counts"] == {
            "common": 2,
            "added": 0,
            "removed": 0,
        }

        bundle = service.sessions.entries[key].root / "analysis.apk"
        replacement = io.BytesIO()
        with zipfile.ZipFile(bundle) as old, zipfile.ZipFile(replacement, "w") as new:
            for member in old.infolist():
                payload = old.read(member)
                if payload:
                    payload = payload[:-1] + bytes([payload[-1] ^ 1])
                new.writestr(member, payload)
        bundle.write_bytes(replacement.getvalue())
        with zipfile.ZipFile(bundle) as updated:
            assert updated.testzip() is None
        result = query(service, key, "list_classes", class_scope="all")
        diff = service.diff_artifact_classes(key, key, view="identities")
        for response in (result, diff):
            assert response["status"] == "error" and response["code"] == "input_changed"
            assert "items" not in response and "counts" not in response
