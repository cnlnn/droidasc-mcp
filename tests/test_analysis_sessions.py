"""Artifact handles share immutable input, lazy DEX and the existing lifetime owner."""

import hashlib
import io
import json
import os
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_dex import empty_dex

from droidasc_mcp.runner import DroidAscRunner
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService


@pytest.fixture
def service(settings):
    service = DroidAscService(settings)
    yield service
    service.close()


def artifact(tmp_path, suffix=".apk", *, dex=True):
    path = tmp_path / ("sample" + suffix)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("assets/value.txt", "original")
        if dex:
            archive.writestr("classes.dex", empty_dex())
        archive.writestr("AndroidManifest.xml", '<manifest package="test.sample"/>')
    return path


@pytest.mark.parametrize("suffix", [".apks", ".xapk"])
def test_split_handle_survives_parent_release(service, tmp_path, suffix):
    inner = artifact(tmp_path).read_bytes()
    outer = tmp_path / ("set" + suffix)
    member = "splits/base + demo.apk"
    with zipfile.ZipFile(outer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, inner)
        archive.writestr("toc.pb", b"fixture control")
    loaded = service.load_artifact(str(outer), max_uncompressed_bytes=1024**2)
    key = loaded["analysis_id"]
    assert "dex" not in loaded["capabilities"]
    summary = service.query_artifact(key, operation="artifact_inventory")
    assert {row["path"] for row in summary["items"] if row["kind"] == "nested_apk"} == {member}
    assert service.open_split(key, "../base.apk")["code"] == "unsafe_entry"
    assert service.open_split(key, "toc.pb")["code"] == "invalid_split"
    assert service.open_split(key, "splits/missing.apk")["code"] == "split_not_found"
    outer.write_bytes(b"replaced")
    child = service.open_split(key, member)
    assert child["status"] == "ok", child
    assert child["name"] == "base + demo.apk" and child["artifact_type"] == "apk"
    assert child["sha256"] == hashlib.sha256(inner).hexdigest()
    assert child["split_origin"] == {"container_sha256": loaded["sha256"], "entry_path": member}
    kid = child["analysis_id"]
    assert kid != key
    entry = service.sessions.entries[kid]
    assert not entry.prepared and entry.snapshot.read_bytes() == inner
    assert service.close_artifact(key)["closed"]
    assert service.open_split(key, member)["code"] == "session_not_found"
    assert service.open_split(kid, member)["code"] == "split_not_applicable"
    content = service.query_artifact(kid, operation="read_entry", entry_path="assets/value.txt")
    assert content["status"] == "ok" and content["content"] == "original", content
    assert content["artifact_sha256"] == child["sha256"]
    assert content["artifact_path"] == str(Path(f"{outer}!/{member}"))
    info = service.query_dex_session(kid, operation="info", offset=0, limit=1)
    assert info["status"] == "ok" and info["sources"][0]["container_entry"] == "classes.dex", info
    assert info["artifact_sha256"] == child["sha256"]
    root = Path(entry.storage.name)
    assert service.close_artifact(kid)["closed"]
    assert not root.exists()


def test_nested_bad_crc_never_publishes_child(service, tmp_path):
    inner = artifact(tmp_path).read_bytes()
    outer = tmp_path / "corrupt.apks"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr("base.apk", inner)
    with outer.open("r+b") as handle:
        offset = 30 + len("base.apk")
        handle.seek(offset)
        byte = handle.read(1)
        handle.seek(offset)
        handle.write(bytes([byte[0] ^ 1]))
    parent = service.load_artifact(str(outer), max_uncompressed_bytes=1024**2)["analysis_id"]
    failed = service.open_split(parent, "base.apk")
    assert failed["code"] == "invalid_artifact" and "CRC" in failed["message"]
    assert set(service.sessions.entries) == {parent}
    assert service.sessions.reserved == service.sessions.opening == 0


def test_open_split_pins_parent_through_snapshot(service, tmp_path, monkeypatch):
    outer = tmp_path / "set.apks"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(artifact(tmp_path), "base.apk")
    parent = service.load_artifact(str(outer), max_uncompressed_bytes=1024**2)["analysis_id"]
    source = service.sessions.entries[parent].snapshot
    entered, advance = threading.Event(), threading.Event()
    original = service.runner.snapshot_split

    def pause(*args, **kwargs):
        if kwargs.get("root") is not None:
            entered.set()
            assert advance.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(service.runner, "snapshot_split", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(service.open_split, parent, "base.apk")
        try:
            assert entered.wait(10)
            assert service.close_artifact(parent)["cleanup_pending"] and source.exists()
        finally:
            advance.set()
        child = job.result(timeout=10)
    assert child["status"] == "ok", child
    assert not source.exists()
    assert service.close_artifact(child["analysis_id"])["closed"]
    assert service.sessions.reserved == service.sessions.opening == 0


@pytest.mark.parametrize("raw_dex", [False, True])
def test_private_snapshot_roots_use_resolved_paths(settings, tmp_path, raw_dex):
    path = tmp_path / "original.dex" if raw_dex else artifact(tmp_path)
    if raw_dex:
        path.write_bytes(empty_dex())
    (tmp_path / "alias").mkdir()
    aliased = tmp_path / "alias" / ".." / path.name
    assert str(aliased.parent) != str(aliased.parent.resolve())
    analysis = SimpleNamespace(
        path=path,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        artifact_type="dex" if raw_dex else "apk",
    )
    runner = DroidAscRunner(settings)
    if not raw_dex:
        result = runner.query_archive(aliased, {"operation": "list_entries"}, analysis=analysis)
        assert result["status"] == "ok" and result["apk_sha256"] == analysis.sha256
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    result = runner.prepare_analysis(aliased, prepared, 1024**2, None, analysis)
    assert result["status"] == "ok", result
    assert result["artifact_sha256"] == analysis.sha256


def test_load_reuses_one_owner_and_dex_is_lazy(service, tmp_path):
    path = artifact(tmp_path)
    loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
    assert loaded["status"] == "ok"
    key = loaded["analysis_id"]
    assert loaded["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert loaded["artifact_type"] == "apk"
    assert loaded["dex_count"] == 1
    assert set(loaded["capabilities"]) == {"archive", "dex", "manifest", "signing"}
    entry = service.sessions.entries[key]
    root = Path(entry.storage.name)
    assert not (root / "dex").exists()
    metadata = service.query_artifact(key, operation="read_entry", entry_path="assets/value.txt")
    assert metadata["content"] == "original"
    assert metadata["artifact_path"] == str(path)
    assert metadata["artifact_sha256"] == loaded["sha256"]
    assert not (root / "dex").exists()
    result = service.query_dex_session(key, operation="info", offset=0, limit=1)
    assert result["status"] == "ok", result
    assert result["artifact_sha256"] == loaded["sha256"]
    assert result["sources"][0]["path"] == str(path)
    assert (root / "dex" / "prepared.json").is_file()
    assert len(service.sessions.entries) == 1
    assert service.close_artifact(key)["closed"]
    assert not root.exists()
    assert not service.close_artifact(key)["closed"]


def test_original_replacement_does_not_change_handle(service, tmp_path):
    path = artifact(tmp_path)
    loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
    path.unlink()
    path.write_bytes(b"replacement")
    key = loaded["analysis_id"]
    result = service.query_artifact(key, operation="read_entry", entry_path="assets/value.txt")
    assert result["content"] == "original"
    assert result["artifact_sha256"] == loaded["sha256"]
    result = service.query_dex_session(key, operation="info", offset=0, limit=1)
    assert result["status"] == "ok", result
    assert result["artifact_sha256"] == loaded["sha256"]


def test_archive_without_dex_remains_readable_after_dex_failure(service, tmp_path):
    loaded = service.load_artifact(
        str(artifact(tmp_path, ".jar", dex=False)), max_uncompressed_bytes=1024**2
    )
    key = loaded["analysis_id"]
    assert "dex" not in loaded["capabilities"]
    assert (
        service.query_dex_session(key, operation="info", offset=0, limit=1)["code"]
        == "no_analyzable_dex"
    )
    assert service.query_artifact(key, operation="list_entries")["total"] == 2
    assert service.sessions.reserved == service.sessions.opening == 0
    assert not (Path(service.sessions.entries[key].storage.name) / "dex").exists()


def test_raw_dex_handle_can_prepare_and_read(service, tmp_path):
    path = tmp_path / "input.dex"
    path.write_bytes(empty_dex())
    loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
    assert loaded["capabilities"] == ["dex"]
    key = loaded["analysis_id"]
    summary = service.query_artifact(key, operation="artifact_inventory", include_summary=True)
    assert summary["status"] == "ok" and summary["artifact_type"] == "dex"
    assert summary["items"][0]["path"] == path.name
    assert summary["dex_entries"] == [path.name] and summary["summary"]["native_abis"] == []
    assert summary["artifact_sha256"] == loaded["sha256"]
    assert not service.sessions.entries[key].root.exists()
    result = service.query_dex_session(key, operation="info", offset=0, limit=1)
    assert result["status"] == "ok", result
    assert result["sources"][0]["path"] == str(path)
    assert result["artifact_sha256"] == loaded["sha256"]


def test_aar_nested_dex_is_discoverable_and_prepares_on_same_handle(service, tmp_path):
    jar = io.BytesIO()
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("classes.dex", empty_dex())
    path = tmp_path / "nested.aar"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes.jar", jar.getvalue())
    loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
    assert loaded["status"] == "ok" and loaded["dex_count"] == 1
    assert "dex" in loaded["capabilities"]
    result = service.query_dex_session(loaded["analysis_id"], operation="info", offset=0, limit=1)
    assert result["status"] == "ok", result
    assert result["sources"][0]["container_entry"] == "classes.jar!/classes.dex"
    assert result["sources"][0]["path"] == str(path)


@pytest.mark.anyio
@pytest.mark.parametrize("suffix", [".jar", ".aar"])
async def test_jvm_class_pages_use_the_original_handle_over_stdio(tmp_path, suffix):
    path = tmp_path / ("inventory" + suffix)
    nested = io.BytesIO()
    with zipfile.ZipFile(nested, "w") as archive:
        archive.writestr("Labs/example/Alpha.class", b"alpha")
        archive.writestr("Labs/example/Beta.class", b"beta")
        archive.writestr("elsewhere/Other.class", b"other")
        archive.writestr("Labs/example/a.txt", b"not a class")
    if suffix == ".jar":
        path.write_bytes(nested.getvalue())
    else:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("classes.jar", nested.getvalue())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    endpoint = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env={
            **os.environ,
            "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
            "DROIDASC_MCP_TOOL_PROFILE": "artifact",
        },
    )
    async with Client(endpoint) as client:
        opened = await client.call_tool("load_artifact", {"path": str(path)})
        assert not opened.is_error and opened.structured_content["sha256"] == digest
        key = opened.structured_content["analysis_id"]
        path.unlink()

        async def list_classes(**params):
            result = await client.call_tool("apk_list_classes", {"analysis_id": key, **params})
            assert not result.is_error, result
            return result.structured_content

        first = await list_classes(prefix="Labs.example.", limit=1)
        second = await list_classes(prefix="LLabs/example/", offset=first["next_offset"], limit=1)
        prefix = "classes.jar!/" if suffix == ".aar" else ""
        for page, name in zip((first, second), ("Alpha", "Beta"), strict=True):
            assert page["status"] == "ok" and page["class_scope"] == "jvm"
            assert page["analysis_id"] == key and page["artifact_sha256"] == digest
            assert page["artifact_path"] == str(path) and page["jvm_decompilation"] is False
            assert page["total"] == 2
            assert page["items"] == [
                {
                    "kind": "jvm_class",
                    "class_name": f"LLabs/example/{name};",
                    "path": f"{prefix}Labs/example/{name}.class",
                    "size_bytes": len(name),
                }
            ]
        assert first["offset"] == 0 and first["has_more"]
        assert second["offset"] == 1 and second["next_offset"] is None
        assert (await list_classes(query="ALPHA"))["items"] == first["items"]
        assert (await list_classes(query="ALPHA", case_sensitive=True))["items"] == []
        assert (await list_classes(class_scope="dex"))["code"] == "no_analyzable_dex"
        closed = await client.call_tool("close_artifact", {"analysis_id": key})
        assert not closed.is_error and closed.structured_content["closed"]
        assert (await list_classes())["code"] == "session_not_found"


def test_mixed_inventory_keeps_dex_default_and_jvm_does_not_prepare(service, tmp_path):
    path = artifact(tmp_path, ".jar")
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("sample/Probe.class", b"class")
    key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
    entry = service.sessions.entries[key]
    params = {"operation": "list_classes", "offset": 0, "limit": 1, "threads": 1}
    jvm = service.query_dex_session(key, class_scope="jvm", **params)
    assert jvm["status"] == "ok" and jvm["items"][0]["class_name"] == "Lsample/Probe;"
    assert not entry.root.exists()
    auto = service.query_dex_session(key, class_scope="auto", **params)
    explicit = service.query_dex_session(key, class_scope="dex", **params)
    assert auto == explicit and auto["status"] == "ok" and auto["items"] == []
    assert entry.root.exists()


def test_jvm_class_inventory_adapts_byte_limited_pages(settings, tmp_path):
    path = tmp_path / "many.jar"
    names = [f"pkg/Packaged{i:02d}{'X' * 100}" for i in range(24)]
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name + ".class", b"class")
    service = DroidAscService(replace(settings, max_output_bytes=3600))
    try:
        key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        offset, collected = 0, []
        while offset is not None:
            result = service.query_dex_session(
                key, operation="list_classes", class_scope="auto", offset=offset, limit=100
            )
            assert result["status"] == "ok" and result["total"] == len(names), result
            collected.extend(row["class_name"] for row in result["items"])
            assert result["offset"] == offset
            if result["has_more"]:
                assert result["page_limited_by"] == "response_bytes"
                assert result["response_byte_limit"] == 3599
                assert result["next_offset"] == offset + len(result["items"]) > offset
            offset = result["next_offset"]
        assert collected == [f"L{name};" for name in names]
        assert not service.sessions.entries[key].root.exists()
    finally:
        service.close()


def test_snapshot_tampering_is_rejected(service, tmp_path):
    path = artifact(tmp_path)
    loaded = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
    entry = service.sessions.entries[loaded["analysis_id"]]
    snapshot = Path(entry.storage.name) / "input" / path.name
    with zipfile.ZipFile(snapshot, "a") as archive:
        archive.writestr("changed", b"changed")
    for result in (
        service.query_artifact(loaded["analysis_id"], operation="list_entries"),
        service.query_dex_session(loaded["analysis_id"], operation="info", offset=0, limit=1),
    ):
        assert result["code"] == "input_changed", result
    assert service.sessions.reserved == service.sessions.opening == 0


def manifest_artifact(tmp_path, *, modules=()):
    path = tmp_path / ("manifest.aab" if modules else "manifest.apk")
    with zipfile.ZipFile(path, "w") as archive:
        for name in modules or (None,):
            entry = f"{name}/manifest/AndroidManifest.xml" if name else "AndroidManifest.xml"
            archive.writestr(
                entry,
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                f'package="test.{name or "sample"}"><application>'
                '<activity android:name=".First"/><receiver android:name=".Second"/>'
                "</application></manifest>",
            )
    return path


def test_manifest_snapshot_reuses_complete_projection_and_checks_input(
    service, tmp_path, monkeypatch
):
    opened = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)
    key = opened["analysis_id"]
    entry = service.sessions.entries[key]
    root, size = Path(entry.storage.name), entry.size
    original = service.runner.query_archive
    first = {"operation": "manifest_summary", "offset": 0, "limit": 1}
    second = {**first, "offset": 1}
    expected = [original(entry.snapshot, q, analysis=entry.analysis) for q in (first, second)]
    requests = []

    def record(*args, manifest_snapshot=None, **kwargs):
        requests.append(dict(manifest_snapshot or {}))
        return original(*args, manifest_snapshot=manifest_snapshot, **kwargs)

    monkeypatch.setattr(service.runner, "query_archive", record)

    def execute(query):
        result = service.query_artifact(key, **query)
        assert result.pop("analysis_id") == key
        assert result.pop("artifact_path") == opened_path
        assert result.pop("artifact_sha256") == opened["sha256"]
        return result

    opened_path = str(entry.analysis.path)
    assert execute(first) == expected[0]
    assert execute(second) == expected[1]
    assert len(requests) == 2 and "sha256" not in requests[0]
    cached = requests[1]
    assert cached["sha256"] and cached["path"] != requests[0]["path"]
    cache_file = Path(cached["path"])
    assert cache_file.parent == root and entry.size == size + cache_file.stat().st_size
    assert not Path(requests[0]["path"]).parent.exists()
    assert not entry.root.exists() and service.sessions.reserved == 0

    original_sidecar = cache_file.read_bytes()
    cache_file.write_bytes(b"{}")
    assert execute(second) == expected[1]
    cache_file.write_bytes(original_sidecar)
    with zipfile.ZipFile(entry.snapshot, "a") as archive:
        archive.writestr("changed", b"changed")
    assert execute(first)["code"] == "input_changed"
    assert service.close_artifact(key)["closed"] and not root.exists()


def test_manifest_snapshot_scope_is_per_selected_module(service, tmp_path):
    path = manifest_artifact(tmp_path, modules=("base", "feature"))
    key = service.load_artifact(str(path), module="*", max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    query = {"operation": "manifest_summary", "offset": 0, "limit": 1}
    entry = service.sessions.entries[key]
    for offset in (0, 1):
        for module in ("base", "feature"):
            page = service.query_artifact(key, **{**query, "offset": offset}, module=module)
            assert page["module"] == module and page["package_name"] == f"test.{module}"
            assert page["items"][0]["source"]["component_index"] == offset
    assert set(entry.manifests) == {"base", "feature"}
    assert entry.manifests["base"]["sha256"] != entry.manifests["feature"]["sha256"]
    assert service.query_artifact(key, **query)["code"] == "ambiguous_module"
    assert service.query_artifact(key, **query, module="absent")["code"] == "module_not_selected"


def test_manifest_snapshot_is_not_written_for_single_response(service, tmp_path):
    key = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    entry = service.sessions.entries[key]
    result = service.query_artifact(key, operation="manifest_summary", offset=0, limit=100)
    assert result["status"] == "ok" and result["total"] == 2 and result["next_offset"] is None
    assert not entry.manifests and service.sessions.reserved == 0
    assert not list(Path(entry.storage.name).glob("manifest-*"))


@pytest.mark.parametrize("free_bytes", [0, 8])
def test_manifest_snapshot_optional_under_disk_pressure(service, tmp_path, free_bytes):
    key = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    entry = service.sessions.entries[key]
    size = entry.size
    service.sessions.settings = replace(service.settings, max_dex_session_bytes=size + free_bytes)
    page = service.query_artifact(key, operation="manifest_summary", offset=1, limit=1)
    assert page["status"] == "ok" and page["items"][0]["name"] == "test.sample.Second"
    assert entry.size == size and not entry.manifests and service.sessions.reserved == 0
    assert not list(Path(entry.storage.name).glob("manifest-*"))


def test_simultaneous_manifest_pages_publish_one_complete_snapshot(service, tmp_path, monkeypatch):
    key = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    original = service.runner.query_archive
    entered, release = threading.Event(), threading.Event()
    calls = []

    def query(*args, manifest_snapshot=None, **kwargs):
        calls.append(manifest_snapshot)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return original(*args, manifest_snapshot=manifest_snapshot, **kwargs)

    monkeypatch.setattr(service.runner, "query_archive", query)

    def page(offset):
        return service.query_artifact(key, operation="manifest_summary", offset=offset, limit=1)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(page, 0)
        try:
            assert entered.wait(5)
            second = pool.submit(page, 1)
            deadline = time.monotonic() + 5
            while service.sessions.status()["active_queries"] != 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert service.sessions.status()["active_queries"] == 2
        finally:
            release.set()
        assert [first.result()["items"][0]["name"], second.result()["items"][0]["name"]] == [
            "test.sample.First",
            "test.sample.Second",
        ]
    assert len(calls) == 2 and "sha256" not in calls[0] and "sha256" in calls[1]
    assert service.sessions.reserved == 0


def test_interrupted_manifest_snapshot_releases_space_and_workspace(service, tmp_path, monkeypatch):
    key = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    entry = service.sessions.entries[key]
    size = entry.size
    original = service.runner.query_archive

    def interrupted(*args, **kwargs):
        assert original(*args, **kwargs)["status"] == "ok"
        raise KeyboardInterrupt

    monkeypatch.setattr(service.runner, "query_archive", interrupted)
    with pytest.raises(KeyboardInterrupt):
        service.query_artifact(key, operation="manifest_summary", offset=0, limit=1)
    assert entry.users == 0 and entry.size == size and not entry.manifests
    assert service.sessions.reserved == 0
    assert not list(Path(entry.storage.name).glob("manifest-*"))


def test_host_rejects_nonregular_manifest_snapshot_without_failing_the_page(
    service, tmp_path, monkeypatch
):
    key = service.load_artifact(str(manifest_artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    entry = service.sessions.entries[key]
    size = entry.size
    original = service.runner.query_archive

    def replace_export(*args, manifest_snapshot, **kwargs):
        result = original(*args, manifest_snapshot=manifest_snapshot, **kwargs)
        path = Path(manifest_snapshot["path"])
        path.unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(path)
        else:
            path.mkdir()
        return result

    monkeypatch.setattr(service.runner, "query_archive", replace_export)
    result = service.query_artifact(key, operation="manifest_summary", offset=0, limit=1)
    assert result["status"] == "ok" and result["next_offset"] == 1
    assert entry.size == size and not entry.manifests and service.sessions.reserved == 0
    assert not list(Path(entry.storage.name).glob("manifest-*"))


def test_snapshot_budget_shared_with_legacy_sessions(settings, tmp_path):
    service = DroidAscService(replace(settings, max_dex_sessions=1))
    try:
        loaded = service.load_artifact(str(artifact(tmp_path)), max_uncompressed_bytes=1024**2)
        root = Path(service.sessions.entries[loaded["analysis_id"]].storage.name)
        dex = tmp_path / "replacement.dex"
        dex.write_bytes(empty_dex())
        legacy = service.open_dex_session([str(dex)])
        assert legacy["status"] == "ok"
        assert not root.exists()
        assert (
            service.query_artifact(loaded["analysis_id"], operation="list_entries")["code"]
            == "session_not_found"
        )
    finally:
        service.close()


@pytest.mark.parametrize("failure", [RuntimeError("worker failure"), KeyboardInterrupt()])
def test_failed_snapshot_releases_reservation_and_files(service, tmp_path, monkeypatch, failure):
    original = service.runner.snapshot_artifact
    roots = []

    def fail(path, root, size):
        roots.append(root)
        assert original(path, root, size)["status"] == "ok"
        raise failure

    monkeypatch.setattr(service.runner, "snapshot_artifact", fail)
    with pytest.raises(type(failure)):
        service.load_artifact(str(artifact(tmp_path)), max_uncompressed_bytes=1024**2)
    assert not service.sessions.entries
    assert service.sessions.reserved == service.sessions.opening == 0
    assert roots and all(not root.exists() for root in roots)


@pytest.mark.parametrize("failure", [RuntimeError("worker failure"), KeyboardInterrupt()])
def test_failed_lazy_preparation_preserves_snapshot_for_retry(
    service, tmp_path, monkeypatch, failure
):
    loaded = service.load_artifact(str(artifact(tmp_path)), max_uncompressed_bytes=1024**2)
    key = loaded["analysis_id"]
    entry = service.sessions.entries[key]
    size = entry.size
    original = service.runner.prepare_analysis

    def fail(*args):
        assert original(*args)["status"] == "ok"
        raise failure

    monkeypatch.setattr(service.runner, "prepare_analysis", fail)
    with pytest.raises(type(failure)):
        service.query_dex_session(key, operation="info", offset=0, limit=1)
    assert entry.size == size and entry.users == 0 and not entry.prepared
    assert not entry.root.exists() and entry.snapshot.exists()
    assert service.sessions.reserved == service.sessions.opening == 0
    assert service.query_artifact(key, operation="list_entries")["total"] == 3
    monkeypatch.setattr(service.runner, "prepare_analysis", original)
    assert service.query_dex_session(key, operation="info", offset=0, limit=1)["status"] == "ok"


def test_lazy_capacity_failure_retains_readable_metadata(service, tmp_path):
    loaded = service.load_artifact(str(artifact(tmp_path)), max_uncompressed_bytes=1024**2)
    key = loaded["analysis_id"]
    service.sessions.settings = replace(service.settings, max_dex_session_bytes=4 * 1024**2)
    assert (
        service.query_dex_session(key, operation="info", offset=0, limit=1)["code"]
        == "session_capacity"
    )
    assert service.query_artifact(key, operation="list_entries")["total"] == 3
    assert service.sessions.reserved == service.sessions.opening == 0


def test_metadata_query_pins_snapshot_against_close_expiry_and_eviction(
    service, tmp_path, monkeypatch
):
    service.sessions.settings = replace(service.settings, max_dex_sessions=1)
    path = artifact(tmp_path)
    key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
    entry = service.sessions.entries[key]
    root = Path(entry.storage.name)
    entered, release = threading.Event(), threading.Event()
    original = service.runner.query_archive

    def wait(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(service.runner, "query_archive", wait)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(service.query_artifact, key, operation="list_entries")
        try:
            assert entered.wait(2)
            entry.touched -= 3600
            assert service.sessions.status()["open_count"] == 1
            assert (
                service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["code"]
                == "session_capacity"
            )
            assert service.close_artifact(key)["cleanup_pending"]
            assert root.exists()
            assert (
                service.query_artifact(key, operation="list_entries")["code"] == "session_not_found"
            )
        finally:
            release.set()
        assert future.result()["status"] == "ok"
    assert not root.exists() and not service.sessions.entries


def test_concurrent_lazy_queries_prepare_once_and_close_waits(service, tmp_path, monkeypatch):
    key = service.load_artifact(str(artifact(tmp_path)), max_uncompressed_bytes=1024**2)[
        "analysis_id"
    ]
    entry = service.sessions.entries[key]
    root = Path(entry.storage.name)
    entered, release = threading.Event(), threading.Event()
    original = service.runner.prepare_analysis
    calls = []

    def wait(*args):
        calls.append(args)
        entered.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(service.runner, "prepare_analysis", wait)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(service.query_dex_session, key, operation="info", offset=0, limit=1)
        try:
            assert entered.wait(2)
            second = pool.submit(
                service.query_dex_session, key, operation="info", offset=0, limit=1
            )
            deadline = time.monotonic() + 2
            while service.sessions.status()["active_queries"] != 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert service.sessions.status()["active_queries"] == 2
            assert service.close_artifact(key)["cleanup_pending"]
        finally:
            release.set()
        assert first.result()["status"] == second.result()["status"] == "ok"
    assert len(calls) == 1 and not root.exists()
    assert not service.sessions.entries and service.sessions.reserved == 0


def test_shutdown_during_snapshot_never_publishes_handle(service, tmp_path, monkeypatch):
    original = service.runner.snapshot_artifact
    entered, release = threading.Event(), threading.Event()
    roots = []

    def wait(path, root, size):
        roots.append(root)
        result = original(path, root, size)
        entered.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(service.runner, "snapshot_artifact", wait)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(
            service.load_artifact, str(artifact(tmp_path)), max_uncompressed_bytes=1024**2
        )
        try:
            assert entered.wait(2)
            service.close()
        finally:
            release.set()
        assert future.result()["code"] == "session_store_closed"
    assert all(not root.exists() for root in roots)
    assert service.sessions.reserved == service.sessions.opening == 0


@pytest.mark.parametrize("name", ["../outside", "a\\b", "C:/absolute", "a/./b", "nul\x00tail"])
def test_load_preserves_stricter_zip_path_validation(service, tmp_path, name):
    path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("raw-entry")
        # Retain the malformed on-wire name across Windows ZipInfo normalization.
        info.filename = info.orig_filename = name
        archive.writestr(info, b"invalid")
    assert path.read_bytes().count(name.encode()) == 2
    assert (
        service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["code"] == "unsafe_entry"
    )
    assert not service.sessions.entries and service.sessions.reserved == 0


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["memory", "stdio"])
@pytest.mark.parametrize("profile", ["legacy", "artifact_preview", "artifact"])
async def test_handle_calls_work_over_mcp_with_legacy_compatibility(
    settings, tmp_path, transport, profile
):
    path = artifact(tmp_path)
    endpoint = (
        build_server(replace(settings, tool_profile=profile))
        if transport == "memory"
        else StdioServerParameters(
            command=sys.executable,
            args=["-m", "droidasc_mcp"],
            env={
                **os.environ,
                "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
                "DROIDASC_MCP_TOOL_PROFILE": profile,
            },
        )
    )
    async with Client(endpoint) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert len(names) == {"legacy": 18, "artifact_preview": 19, "artifact": 51}[profile]
        assert ("load_artifact" in names) == (profile != "legacy")
        assert ("apk_lookup_resource_ids" in names) == (profile != "legacy")
        assert ("apk_get_method_relationships" in names) == (profile == "artifact")
        assert ("apk_get_declaration_metadata" in names) == (profile == "artifact")
        assert ("apk_find_annotation_declarations" in names) == (profile == "artifact")
        assert ("apk_list_resource_symbols" in names) == (profile != "legacy")
        assert ("apk_get_resource_value_page" in names) == (profile != "legacy")
        assert ("apk_diff_archive_entries" in names) == (profile != "legacy")
        assert ("apk_find_dynamic_references" in names) == (profile == "artifact")
        assert ("apk_get_jvm_class_source" in names) == (profile == "artifact")
        assert ("apk_get_jvm_class_outline" in names) == (profile == "artifact")
        assert ("apk_select_device_splits" in names) == (profile == "artifact")
        loaded = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not loaded.is_error
        key = loaded.structured_content["analysis_id"]
        summary = await client.call_tool("apk_get_summary", {"analysis_id": key})
        assert not summary.is_error
        assert summary.structured_content["summary"]["manifest"]["package_name"] == "test.sample"
        manifest = await client.read_resource(f"droidasc://analysis/{key}/manifest?limit=1")
        assert (
            json.loads(manifest.contents[0].text)["artifact_sha256"]
            == (loaded.structured_content["sha256"])
        )
        for tool, args in (
            ("apk_get_manifest", {"include_xml": True}),
            ("apk_list_entries", {"kind": "asset"}),
            ("apk_get_resource_content", {"path": "assets/value.txt"}),
            ("apk_get_signing_info", {}),
        ):
            result = await client.call_tool(tool, {"analysis_id": key, **args})
            assert not result.is_error, result
            assert (
                result.structured_content["artifact_sha256"] == loaded.structured_content["sha256"]
            )
        resource = {"analysis_id": key, "path": "assets/value.txt"}
        at_maximum = await client.call_tool(
            "apk_get_resource_content", {**resource, "max_bytes": 1024**2}
        )
        assert not at_maximum.is_error and at_maximum.structured_content["status"] == "ok"
        assert at_maximum.structured_content["content"] == "original"
        invalid = await client.call_tool(
            "apk_get_resource_content", {**resource, "max_bytes": 1024**2 + 1}
        )
        assert invalid.is_error
        code = await client.call_tool(
            "asc_query_dex_session", {"session_id": key, "operation": "info"}
        )
        assert not code.is_error and code.structured_content["status"] == "ok"
        old_manifest = await client.read_resource(
            "droidasc://artifact/manifest?" + urlencode({"apk_path": str(path)})
        )
        assert (
            json.loads(old_manifest.contents[0].text)["apk_sha256"]
            == (loaded.structured_content["sha256"])
        )
        closed = await client.call_tool("close_artifact", {"analysis_id": key})
        assert not closed.is_error and closed.structured_content["closed"]
