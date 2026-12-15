"""Focused exact-wheel checks for the narrow complete-compact sidecar."""

import errno
import hashlib
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from droidasc_mcp import archive_worker as worker
from droidasc_mcp.config import Settings
from droidasc_mcp.manifest import COMPLETE_COMPACT_PREFIX
from droidasc_mcp.service import DroidAscService

SIMPLE_MANIFEST = """\
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="sample">
  <application><activity android:name=".First"/><receiver android:name=".Second"/></application>
</manifest>
"""


@pytest.fixture
def apk(tmp_path):
    apk = tmp_path / "sample.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", SIMPLE_MANIFEST)
    return apk


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def request_for(apk, **args):
    return {
        "apk_path": str(apk),
        "allowed_roots": [str(apk.parent)],
        "max_input_bytes": 4 * 1024**2,
        "max_page_size": 100,
        "expected_sha256": sha256(apk.read_bytes()),
        "query": {"operation": "manifest_summary", "view": "compact", "limit": 100, **args},
    }


def attach(request, path, blob, **kv):
    path.write_bytes(blob)
    request["manifest_snapshot"] = {
        "path": str(path),
        "sha256": sha256(blob),
        "budget": len(blob),
        "complete_compact": True,
        **kv,
    }


def test_warm_hit_does_not_decode_and_keeps_two_hashes(apk, monkeypatch):
    request = request_for(apk)
    oracle = worker.analyze(request)
    attach(request, apk.with_suffix(".json"), COMPLETE_COMPACT_PREFIX + json.dumps(oracle).encode())
    original = worker._digest
    reads = []

    def observe(stream):
        value = original(stream)
        reads.append(value)
        return value

    monkeypatch.setattr(worker, "_digest", observe)
    monkeypatch.setattr(worker, "xml_document", lambda _: pytest.fail("cache hit redecoded XML"))
    assert worker.analyze(request) == oracle
    assert reads == [request["expected_sha256"]] * 2
    with apk.open("ab") as stream:
        stream.write(b"changed")
    assert worker.analyze(request)["code"] == "input_changed"


def test_xml_bypasses_complete_compact_sidecar_without_changing_it(apk, monkeypatch):
    request = request_for(apk)
    oracle = worker.analyze(request)
    snapshot = apk.with_suffix(".json")
    cached = COMPLETE_COMPACT_PREFIX + json.dumps(oracle).encode()
    attach(request, snapshot, cached)
    request["query"]["compact_xml"] = True
    original = worker._digest
    reads = []

    def observe(stream):
        value = original(stream)
        reads.append(value)
        return value

    monkeypatch.setattr(worker, "_digest", observe)
    pending = []
    result = worker.analyze(request, on_validated_manifest=pending.append)
    assert result.pop("xml_complete") is True
    assert result.pop("xml_next_offset") is None
    assert ".First" in result.pop("xml")
    assert result == oracle
    assert reads == [request["expected_sha256"]] * 2
    assert pending == [] and snapshot.read_bytes() == cached


@pytest.mark.parametrize(
    "change", ["digest", "magic", "source", "view", "entry", "limit", "budget"]
)
def test_corrupt_or_wrong_sidecar_redecodes_without_trusting_fields(apk, monkeypatch, change):
    request = request_for(apk)
    oracle = worker.analyze(request)
    changes = {
        "source": {"apk_sha256": "0" * 64},
        "view": {"view": "detailed"},
        "entry": {"entry": {"path": "res/Other.xml"}},
        "limit": {"limit": 99},
    }
    prefix = COMPLETE_COMPACT_PREFIX if change != "magic" else b"unrecognized-v1\n"
    blob = prefix + json.dumps({**oracle, **changes.get(change, {})}).encode()
    sidecar = apk.with_suffix(".json")
    attach(request, sidecar, blob)
    if change == "digest":
        request["manifest_snapshot"]["sha256"] = "0" * 64
    if change == "budget":
        request["manifest_snapshot"]["budget"] -= 1
    parser, hits = worker.xml_document, []

    def observe(data):
        hits.append(True)
        return parser(data)

    monkeypatch.setattr(worker, "xml_document", observe)
    assert worker.analyze(request) == oracle
    assert hits == [True] and sidecar.read_bytes() == blob


@pytest.mark.parametrize("cached_policy", [False, True])
def test_detailed_sidecar_requires_matching_activity_policy(apk, monkeypatch, cached_policy):
    request = request_for(apk, view="detailed", limit=1, allow_ambiguous_activities=cached_policy)
    snapshot = apk.with_suffix(".json")
    request["manifest_snapshot"] = {"path": str(snapshot), "budget": 65_536}
    cached_result = worker.analyze(request)
    original_bytes = snapshot.read_bytes()
    attach(request, snapshot, original_bytes, complete_compact=False)
    parser, calls = worker.xml_document, []

    def observe(data):
        calls.append(True)
        return parser(data)

    monkeypatch.setattr(worker, "xml_document", observe)
    assert worker.analyze(request) == cached_result and not calls
    request["query"]["allow_ambiguous_activities"] = not cached_policy
    other = worker.analyze(request)
    assert other["status"] == "ok" and calls == [True]
    assert ("activity_declaration_policy" in other) is not cached_policy
    assert other["items"] == cached_result["items"] and snapshot.read_bytes() == original_bytes


def test_duplicate_activity_retry_hint_is_only_for_handle_queries(apk):
    manifest = SIMPLE_MANIFEST.replace(
        "</application>", '<activity android:name="sample.First"/></application>'
    )
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", manifest)
    request = request_for(apk, view="detailed")
    strict = worker.analyze(request)
    assert strict["code"] == "invalid_manifest" and strict["retry_allow_ambiguous_activities"]
    request.pop("expected_sha256")
    stateless = worker.analyze(request)
    assert (
        stateless["code"] == "invalid_manifest"
        and "retry_allow_ambiguous_activities" not in stateless
    )
    request["query"]["allow_ambiguous_activities"] = True
    assert worker.analyze(request)["code"] == "invalid_query"


def test_postread_change_cannot_publish_cached_response(apk, monkeypatch):
    request = request_for(apk)
    oracle = worker.analyze(request)
    attach(request, apk.with_suffix(".json"), COMPLETE_COMPACT_PREFIX + json.dumps(oracle).encode())
    original, reads = worker._digest, []

    def alter_after_hash(stream):
        value = original(stream)
        reads.append(value)
        if len(reads) == 2:
            with apk.open("ab") as out:
                out.write(b"changed after second hash")
        return value

    monkeypatch.setattr(worker, "_digest", alter_after_hash)
    monkeypatch.setattr(worker, "xml_document", lambda _: pytest.fail("cache hit redecoded XML"))
    result = worker.analyze(request)
    assert result["code"] == "input_changed" and "items" not in result
    assert reads == [request["expected_sha256"]] * 2


def test_retained_snapshot_writer_cannot_recreate_a_removed_file(apk):
    request = request_for(apk)
    oracle = worker.analyze(request)
    encoded = json.dumps(oracle).encode()
    path = apk.with_suffix(".json")
    attach(request, path, COMPLETE_COMPACT_PREFIX + encoded)
    reader = worker._ManifestSnapshot.from_request(request, request["expected_sha256"])
    assert reader is not None
    path.unlink()
    reader.export_complete_compact(encoded)
    assert not path.exists()
    assert worker.analyze(request) == oracle
    assert not path.exists()


@pytest.mark.parametrize("budget", [None, 0, 16])
def test_service_scope_paging_and_disk_cleanup(tmp_path, apk, budget):
    service = DroidAscService(Settings(allowed_roots=(tmp_path,)))
    try:
        key = service.load_artifact(str(apk), max_uncompressed_bytes=1024**2)["analysis_id"]
        entry = service.sessions.entries[key]
        original_size = entry.size
        if budget is not None:
            service.sessions.settings = replace(
                service.settings, max_dex_session_bytes=original_size + budget
            )
        root = Path(entry.storage.name)

        def query(view, limit, offset=0):
            return service.query_artifact(
                key, operation="manifest_summary", view=view, limit=limit, offset=offset
            )

        complete = query("compact", 100)
        assert complete["status"] == "ok" and len(complete["items"]) == 2
        assert complete == query("compact", 100)
        if budget is None:
            assert entry.compact_manifest[0] == 100 and entry.manifests == {}
            framed = Path(entry.compact_manifest[1]["path"]).read_bytes()
            assert framed.startswith(COMPLETE_COMPACT_PREFIX)
            assert len(framed) == entry.size - original_size == entry.manifest_bytes
        else:
            assert entry.compact_manifest is None and entry.size == original_size
            assert not list(root.glob("manifest-*.json"))
        assert service.sessions.reserved == 0
        first = query("compact", 1)
        second = query("compact", 1, first["next_offset"])
        assert [*first["items"], *second["items"]] == complete["items"]
        detail = query("detailed", 1)
        assert "declarations" in detail["items"][0] and detail["has_more"]
        assert complete == query("compact", 100)
        assert service.sessions.reserved == 0
        assert service.close_artifact(key)["closed"] and not root.exists()
    finally:
        service.close()


@pytest.mark.parametrize("pressure", ["disk", "count", "unlink_error"])
def test_reclaim_only_disposable_compact_before_handle_eviction(
    tmp_path, apk, pressure, monkeypatch
):
    service = DroidAscService(Settings(allowed_roots=(tmp_path,)))
    try:
        other = tmp_path / "other.apk"
        other.write_bytes(apk.read_bytes())
        key = service.load_artifact(str(apk), max_uncompressed_bytes=1024**2)["analysis_id"]
        store = service.sessions
        entry = store.entries[key]
        root = Path(entry.storage.name)
        original_size = entry.size

        def query(view, limit):
            return service.query_artifact(key, operation="manifest_summary", view=view, limit=limit)

        oracle = query("compact", 100)
        compact = entry.compact_manifest[1]
        snapshot = Path(compact["path"])
        if pressure == "count":
            store.settings = replace(service.settings, max_dex_sessions=1)
        else:
            reservation = other.stat().st_size + 2 * service.settings.max_output_bytes + 1024**2
            store.settings = replace(
                service.settings, max_dex_session_bytes=original_size + reservation
            )
        nested = []
        archive = service.runner.query_archive
        unlink = Path.unlink

        def unlink_with_optional_failure(path, *args, **kwargs):
            if pressure == "unlink_error" and path == snapshot:
                raise PermissionError("simulated optional cache unlink failure")
            return unlink(path, *args, **kwargs)

        def load_while_cached_request_is_in_flight(*args, **kwargs):
            assert kwargs["manifest_snapshot"] is compact
            assert entry.users == 1
            nested.append(service.load_artifact(str(other), max_uncompressed_bytes=1024**2))
            return archive(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", unlink_with_optional_failure)
            patch.setattr(service.runner, "query_archive", load_while_cached_request_is_in_flight)
            assert query("compact", 100) == oracle
        assert store.entries[key] is entry and entry.users == store.opening == store.reserved == 0
        if pressure == "disk":
            assert nested[0]["status"] == "ok"
            assert service.close_artifact(nested[0]["analysis_id"])["closed"]
            assert entry.compact_manifest is None and not list(root.glob("manifest-*"))
            assert not snapshot.exists()
            assert entry.manifest_bytes == 0 and entry.size == original_size
        else:
            assert nested[0]["code"] == "session_capacity"
            assert entry.compact_manifest[1] is compact and snapshot.is_file()
            assert entry.manifest_bytes == snapshot.stat().st_size == entry.size - original_size
        assert service.close_artifact(key)["closed"] and not root.exists()
    finally:
        service.close()


def test_existing_detailed_sidecar_has_precedence_and_survives_reclamation(
    tmp_path, apk, monkeypatch
):
    service = DroidAscService(Settings(allowed_roots=(tmp_path,)))
    try:
        key = service.load_artifact(str(apk), max_uncompressed_bytes=1024**2)["analysis_id"]
        entry = service.sessions.entries[key]
        original_size = entry.size

        def query(view, limit):
            return service.query_artifact(key, operation="manifest_summary", view=view, limit=limit)

        oracle = query("compact", 100)
        compact_path = Path(entry.compact_manifest[1]["path"])
        assert query("detailed", 1)["has_more"]
        detailed = entry.manifests[None]
        detailed_path = Path(detailed["path"])
        archive = service.runner.query_archive

        def observe_detail(*args, **kwargs):
            assert kwargs["manifest_snapshot"] is detailed
            return archive(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(service.runner, "query_archive", observe_detail)
            assert query("compact", 100) == oracle
            with service.sessions.lock:
                service.sessions._discard_compact_manifests(1)
            assert query("compact", 100) == oracle
        assert entry.compact_manifest is None and not compact_path.exists()
        assert entry.manifests[None] is detailed
        assert entry.manifest_bytes == detailed_path.stat().st_size == entry.size - original_size
        assert service.close_artifact(key)["closed"] and not detailed_path.exists()
    finally:
        service.close()


def test_sidecar_publish_enospc_does_not_change_reply_or_keep_bytes(tmp_path, apk, monkeypatch):
    service = DroidAscService(Settings(allowed_roots=(tmp_path,)))
    try:
        key = service.load_artifact(str(apk), max_uncompressed_bytes=1024**2)["analysis_id"]
        store = service.sessions
        entry = store.entries[key]
        root = Path(entry.storage.name)
        original_size = entry.size

        def query():
            return service.query_artifact(key, operation="manifest_summary", view="compact")

        replace_path = Path.replace
        seen = []

        def no_space_for_manifest(path, target):
            if path.name == "snapshot.json" and target.parent == root:
                seen.append(path)
                raise OSError(errno.ENOSPC, "simulated full filesystem")
            return replace_path(path, target)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "replace", no_space_for_manifest)
            first = query()
        assert first["status"] == "ok" and len(seen) == 1
        assert entry.size == original_size and entry.manifest_bytes == store.reserved == 0
        assert entry.compact_manifest is None and not list(root.glob("manifest-*"))
        assert query() == first and entry.compact_manifest is not None
        assert service.close_artifact(key)["closed"] and not root.exists()
    finally:
        service.close()
