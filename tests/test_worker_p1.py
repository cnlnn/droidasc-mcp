"""Regression gates for the snapshot worker's cold path and pipe completion."""

import hashlib
import io
import json
import subprocess
import sys
import threading
from dataclasses import fields
from types import SimpleNamespace

import pytest

from droidasc_mcp import runner as module
from droidasc_mcp import windows_job
from droidasc_mcp.analysis_session import AnalysisSession
from droidasc_mcp.runner import DroidAscError, DroidAscRunner


@pytest.fixture
def pipe_runner(settings, monkeypatch):
    # Exercise the same synthetic streams on POSIX and Windows.
    monkeypatch.setattr(windows_job, "read_pipe", lambda stream, stopped: stream.read(8192))
    monkeypatch.setattr(module, "_process_tree_rss", lambda pid: 0)
    monkeypatch.setattr(module, "_linux_worker_tree_rss", lambda pid: 0)
    return DroidAscRunner(settings)


def test_pipe_drain_wakes_pending_supervisor_wait(pipe_runner, monkeypatch):
    waiting = threading.Event()
    notified = []

    class ObservedEvent(threading.Event):
        def wait(self, timeout=None):
            assert timeout is not None and 0 < timeout <= 0.01
            waiting.set()
            result = super().wait(1)
            assert result, "draining a pipe never notified the supervisor"
            notified.append(result)
            return result

    class GatedStream(io.BytesIO):
        def read(self, size):
            assert waiting.wait(1), "supervisor never waited for the pipe notification"
            return super().read(size)

    process = SimpleNamespace(
        pid=12345,
        stdout=GatedStream(b"snapshot\n"),
        stderr=GatedStream(),
        poll=lambda: 0,
        returncode=0,
        wait=lambda **kwargs: 0,
    )
    monkeypatch.setattr(
        module,
        "threading",
        SimpleNamespace(Event=ObservedEvent, Thread=threading.Thread, Lock=threading.Lock),
    )
    monkeypatch.setattr(module, "_start_process", lambda *args: (process, None))
    monkeypatch.setattr(module, "_terminate_process_tree", lambda *args: None)
    assert pipe_runner._execute(["unused"]) == b"snapshot\n"
    assert notified and process.stdout.closed and process.stderr.closed


@pytest.mark.parametrize(
    "module_name", [None, "droidasc_mcp.analysis_session", "droidasc_mcp.archive_worker"]
)
def test_closed_pipes_do_not_complete_a_live_worker(pipe_runner, monkeypatch, module_name):
    events = []
    samples = []

    class InlineReader:
        def __init__(self, target, args, **kwargs):
            self.read = lambda: target(*args)

        def start(self):
            self.read()

        def is_alive(self):
            return False

        def join(self, **kwargs):
            pass

    class Clock:
        calls = 0

        def monotonic(self):
            self.calls += 1
            return 0.0 if self.calls <= 3 else pipe_runner.settings.timeout_seconds + 1.0

    class IdleEvent(threading.Event):
        def wait(self, timeout=None):
            assert not self.is_set()
            assert timeout is not None and 0 < timeout <= 0.01
            events.append(timeout)
            return False

    def poll():
        assert process.stdout.closed and process.stderr.closed
        events.append("leader still running")
        return None

    process = SimpleNamespace(
        pid=12345,
        stdout=io.BytesIO(b"snapshot\n"),
        stderr=io.BytesIO(),
        poll=poll,
        returncode=None,
        wait=lambda **kwargs: 0,
    )
    monkeypatch.setattr(
        module,
        "threading",
        SimpleNamespace(Event=IdleEvent, Thread=InlineReader, Lock=threading.Lock),
    )
    monkeypatch.setattr(module, "time", Clock())
    monkeypatch.setattr(module, "_start_process", lambda *args: (process, None))
    monkeypatch.setattr(module, "_terminate_process_tree", lambda *args: events.append("reap"))
    monkeypatch.setattr(module, "_process_tree_rss", lambda pid: samples.append("legacy") or 0)
    monkeypatch.setattr(module, "_linux_worker_tree_rss", lambda pid: samples.append("linux") or 0)
    with pytest.raises(DroidAscError, match="timed out"):
        pipe_runner._execute(["unused"], module_name=module_name)
    linux_worker = sys.platform == "linux" and module_name is not None
    assert samples == (["linux"] if linux_worker else ["legacy"]) * 2
    first_wait = 0.001 if linux_worker and module_name == "droidasc_mcp.analysis_session" else 0.01
    assert events == [
        "leader still running",
        first_wait,
        "leader still running",
        0.01,
        "leader still running",
        "reap",
    ]


@pytest.mark.parametrize(
    ("proc_path", "fast", "expected", "calls"),
    [
        ("/proc", 0, 0, ["fast"]),
        ("/proc", None, 4096, ["fast", "legacy"]),
        ("/alt-proc", 0, 4096, ["legacy"]),
    ],
)
def test_linux_worker_sampler_falls_back_only_when_needed(
    monkeypatch, proc_path, fast, expected, calls
):
    from droidasc_mcp import linux_group_rss

    observed = []
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(PROCFS_PATH=proc_path))
    monkeypatch.setattr(linux_group_rss, "group_rss", lambda pid: observed.append("fast") or fast)
    monkeypatch.setattr(module, "_process_tree_rss", lambda pid: observed.append("legacy") or 4096)

    assert module._linux_worker_tree_rss(12345) == expected
    assert observed == calls


@pytest.mark.parametrize("kind", ["apk", "dex"])
def test_fresh_snapshot_does_not_import_archive_worker(settings, tmp_path, apk_file, kind):
    path = apk_file if kind == "apk" else tmp_path / "fixture.dex"
    if kind == "dex":
        path.write_bytes(b"dex\n035\0")
    root = tmp_path / "snapshot"
    root.mkdir()
    request = root / "request.json"
    request.write_text(
        json.dumps(
            {
                "path": str(path),
                "root": str(root),
                "allowed_roots": [str(p) for p in settings.allowed_roots],
                "max_input_bytes": settings.max_apk_bytes,
                "reserved_input_bytes": path.stat().st_size,
                "max_output_bytes": settings.max_output_bytes,
            }
        ),
        encoding="utf-8",
    )
    script = (
        "import runpy, sys\n"
        "runpy.run_module('droidasc_mcp.analysis_session', run_name='__main__', alter_sys=True)\n"
        "assert 'droidasc_mcp.archive_worker' not in sys.modules\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script, str(request)], capture_output=True, timeout=10
    )
    assert proc.returncode == 0, proc.stderr.decode()
    result = json.loads(proc.stdout)
    assert result["status"] == "ok", result
    session = result["session"]
    origins = {"dex_origin", "split_origin"}
    assert set(session) - origins == {field.name for field in fields(AnalysisSession)} - origins
    assert all(session.get(name) is None for name in origins)
    assert session["artifact_type"] == kind
    assert session["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (root / "input" / path.name).read_bytes() == path.read_bytes()


def test_threaded_snapshot_does_not_import_general_executor(tmp_path):
    script = """
import hashlib
import os
import sys
import threading
from pathlib import Path

from droidasc_mcp import analysis_session as snapshot

root = Path(sys.argv[1])
source, private = root / 'source.apk', root / 'private.apk'
payload = b'first' * 1024**2 + b'last'
source.write_bytes(payload)
snapshot.PARALLEL_COPY_MIN_BYTES = 1
workers = []
start = threading.Thread.start

def remember(thread):
    workers.append(thread)
    return start(thread)

threading.Thread.start = remember
with source.open('rb') as stream:
    assert snapshot._copy_then_verify(stream, private, os.fstat(stream.fileno())) == (
        hashlib.sha256(payload).hexdigest()
    )
assert private.read_bytes() == payload and not private.samefile(source)
assert len(workers) == 2 and all(not thread.is_alive() for thread in workers)
assert 'concurrent.futures' not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, timeout=10
    )
    assert result.returncode == 0, result.stderr.decode()


@pytest.mark.parametrize(
    ("restriction", "message"),
    [
        ("root", "outside allowed roots"),
        ("bytes", "exceeds configured size limit"),
    ],
)
def test_snapshot_worker_still_applies_path_policy(
    settings, tmp_path, apk_file, restriction, message
):
    root = tmp_path / "snapshot"
    root.mkdir()
    request = root / "request.json"
    size = apk_file.stat().st_size
    request.write_text(
        json.dumps(
            {
                "path": str(apk_file),
                "root": str(root),
                "allowed_roots": [str(root if restriction == "root" else apk_file.parent)],
                "max_input_bytes": size - 1 if restriction == "bytes" else size,
                "reserved_input_bytes": size,
                "max_output_bytes": settings.max_output_bytes,
            }
        ),
        encoding="utf-8",
    )
    data = DroidAscRunner(settings)._execute(
        [str(request)], module_name="droidasc_mcp.analysis_session"
    )
    result = json.loads(data)
    assert result["status"] == "error" and result["code"] == "invalid_artifact"
    assert message in result["message"]
    assert not (root / "input").exists()
