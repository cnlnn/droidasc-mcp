"""Lazy reservation uses verified selected DEX only under disk pressure."""

import io
import zipfile
from contextlib import closing
from dataclasses import replace

import pytest
from test_dex import empty_dex
from test_native_dex041 import shared_container

from droidasc_mcp.service import DroidAscService

KIB = 1024
MIB = 1024**2


@pytest.fixture
def tight_settings(settings):
    return replace(
        settings,
        max_output_bytes=128 * KIB,
        max_xref_index_bytes=64 * KIB,
        max_dex_session_bytes=3 * MIB,
    )


def write_zip(path, **members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def open_artifact(service, path, *, budget=MIB, **options):
    result = service.load_artifact(str(path), max_uncompressed_bytes=budget, **options)
    assert result["status"] == "ok", result
    return result["analysis_id"], service.sessions.entries[result["analysis_id"]]


def query(service, key):
    return service.query_dex_session(key, operation="info", offset=0, limit=1)


def observe_plan(service, monkeypatch):
    planned = []
    plan = service.runner.plan_analysis

    def observe(*args):
        result = plan(*args)
        planned.append(result)
        return result

    monkeypatch.setattr(service.runner, "plan_analysis", observe)
    return planned


def test_make_plan_only_under_pressure_and_keep_idle_handle(tight_settings, tmp_path, monkeypatch):
    dex = empty_dex()
    path = tmp_path / "small.apk"
    write_zip(path, **{"classes.dex": dex})
    idle = tmp_path / "padding.apk"
    write_zip(idle, **{"asset.bin": bytes(1280 * KIB)})
    with closing(DroidAscService(tight_settings)) as service:
        planned = observe_plan(service, monkeypatch)
        fast, _ = open_artifact(service, path, budget=64 * KIB)
        assert query(service, fast)["status"] == "ok"
        assert not planned
        assert service.close_artifact(fast)["closed"]
        idle_key, _ = open_artifact(service, idle)
        tight, entry = open_artifact(service, path, budget=192 * KIB)
        result = query(service, tight)
        assert result["status"] == "ok", result
        assert planned == [{"status": "ok", "selected_dex_bytes": len(dex)}]
        assert idle_key in service.sessions.entries
        assert entry.root.is_dir() and service.sessions.reserved == 0


@pytest.mark.parametrize("kind", ["aab", "aar", "dex041", "raw"])
def test_plan_preserves_selected_container_policy(tight_settings, tmp_path, monkeypatch, kind):
    data = empty_dex()
    options = {}
    path = tmp_path / f"selected.{kind}"
    if kind == "aab":
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("base/dex/classes.dex", bytes(2 * MIB))
            archive.writestr("feature/dex/classes.dex", data)
        options = {"module": "feature"}
        origin = "feature/dex/classes.dex"
    elif kind == "aar":
        inner = io.BytesIO()
        write_zip(inner, **{"classes.dex": data})
        write_zip(path, **{"classes.jar": inner.getvalue()})
        origin = "classes.jar!/classes.dex"
    elif kind == "dex041":
        path = path.with_suffix(".apk")
        data = shared_container(("A", "B"), "forward")
        write_zip(path, **{"classes.dex": data})
        origin = "classes.dex"
    else:
        path = path.with_suffix(".dex")
        path.write_bytes(data)
    with closing(DroidAscService(tight_settings)) as service:
        planned = observe_plan(service, monkeypatch)
        key, entry = open_artifact(service, path, **options)
        result = query(service, key)
        assert result["status"] == "ok", result
        assert service.sessions.reserved == 0
        if kind == "raw":
            assert not planned
        else:
            assert planned == [{"status": "ok", "selected_dex_bytes": len(data)}]
            assert result["sources"][0]["container_entry"] == origin
        if kind == "dex041":
            assert [s["stored_size_bytes"] for s in result["sources"]] == [len(data), 0]
            assert not list(entry.root.glob("import-*.dex"))
        if kind == "aar":
            actual_budget = len(data) + len(inner.getvalue())
            error = service.runner.plan_analysis(
                entry.snapshot, actual_budget - 1, entry.module, entry.analysis
            )
            assert error["code"] == "container_limit", error


def test_plan_rejects_changed_snapshot_without_reserving(tight_settings, tmp_path):
    path = tmp_path / "before.apk"
    write_zip(path, **{"classes.dex": empty_dex()})
    with closing(DroidAscService(tight_settings)) as service:
        key, entry = open_artifact(service, path)
        with zipfile.ZipFile(entry.snapshot, "a") as archive:
            archive.writestr("different.txt", b"same DEX census")
        result = query(service, key)
        assert result["code"] == "input_changed", result
        assert not entry.root.exists() and service.sessions.reserved == 0


@pytest.mark.parametrize("suffix", [".apk", ".dex"])
def test_prepare_worker_checks_planned_byte_ceiling_before_writing_dex(
    tight_settings, tmp_path, suffix
):
    path = tmp_path / f"source{suffix}"
    data = empty_dex()
    if suffix == ".dex":
        path.write_bytes(data)
    else:
        write_zip(path, **{"classes.dex": data})
    with closing(DroidAscService(tight_settings)) as service:
        _, entry = open_artifact(service, path)
        entry.root.mkdir()
        result = service.runner.prepare_analysis(
            entry.snapshot,
            entry.root,
            entry.preparation_budget,
            entry.module,
            entry.analysis,
            expected_selected_bytes=len(data) - 1,
        )
        assert result["code"] == "input_changed", result
        assert not (entry.root / "analysis.apk").exists()
        assert not (entry.root / "owners.sqlite").exists()


def test_planned_bytes_must_still_fit_session_budget(tight_settings, tmp_path, monkeypatch):
    path = tmp_path / "small.apk"
    write_zip(path, **{"classes.dex": empty_dex()})
    settings = replace(tight_settings, max_dex_session_bytes=1300 * KIB)
    with closing(DroidAscService(settings)) as service:
        planned = observe_plan(service, monkeypatch)
        key, entry = open_artifact(service, path)
        result = query(service, key)
        assert result["code"] == "session_capacity", result
        assert len(planned) == 1 and planned[0]["status"] == "ok"
        assert not entry.root.exists() and service.sessions.reserved == 0
