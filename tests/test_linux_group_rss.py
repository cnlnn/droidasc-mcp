"""RSS fast path must measure the same Linux worker group as the supervisor."""

import ctypes
import errno
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path

import psutil
import pytest

from droidasc_mcp import linux_group_rss, runner
from droidasc_mcp.worker_errors import DroidAscError

MIB = 1024**2
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")


@pytest.fixture
def proc_path(tmp_path):
    (tmp_path / "self").mkdir()
    (tmp_path / "self/status").write_text(f"Name:\tfixture\nNStgid:\t{os.getpid()}\n")
    return tmp_path


def _statm(proc_path, pid, resident):
    process = proc_path / str(pid)
    process.mkdir()
    (process / "statm").write_bytes(f"100 {resident} 5 10 0 25 0\n".encode())


def _group(proc_path, pgid=321):
    return linux_group_rss.group_rss(pgid, proc_path=str(proc_path))


def test_only_group_members_are_read_and_rss_pages_are_summed(proc_path, monkeypatch):
    _statm(proc_path, 322, 9)
    _statm(proc_path, 323, 13)
    _statm(proc_path, 324, 0)
    (proc_path / "400").mkdir()  # No readable statm; belongs to an unrelated group.
    groups = {322: 321, 323: 321, 324: 321, 400: 400}
    monkeypatch.setattr(os, "getpgid", groups.__getitem__)
    assert _group(proc_path) == 22 * PAGE_SIZE
    assert _group(proc_path, pgid=999) == 0


@pytest.mark.parametrize(
    "record",
    [
        b"",
        b"100\n",
        b"100 broken 5 10 0 25 0\n",
        b"100 -1 0 0 0 0 0\n",
        b"100 +1 0 0 0 0 0\n",
        b"100 11 0 broken 0 25 0\n",
        b"100 11 0 4 0 25 0",
        b"100 11 0 4 0 25 0 9\n",
    ],
)
def test_bad_resident_record_requires_fallback(proc_path, monkeypatch, record):
    _statm(proc_path, 322, 13)
    _statm(proc_path, 323, 15)
    (proc_path / "323/statm").write_bytes(record)
    monkeypatch.setattr(os, "getpgid", lambda _pid: 321)
    assert _group(proc_path) is None


@pytest.mark.parametrize("removed", [False, True], ids=["readable", "statm-missing"])
@pytest.mark.parametrize("outcome", ["gone", "moved", "still-member"])
def test_reconciling_member_races(proc_path, monkeypatch, removed, outcome):
    _statm(proc_path, 322, 13)
    _statm(proc_path, 323, 15)
    if removed:
        (proc_path / "323/statm").unlink()
    calls = []

    def getpgid(pid):
        if pid == 322:
            return 321
        calls.append(pid)
        if len(calls) == 1 or outcome == "still-member":
            return 321
        if outcome == "gone":
            raise ProcessLookupError(errno.ESRCH, "Process disappeared")
        return 777

    monkeypatch.setattr(os, "getpgid", getpgid)
    expected = 13 * PAGE_SIZE
    if outcome == "still-member":
        expected = None if removed else 28 * PAGE_SIZE
    assert _group(proc_path) == expected
    assert len(calls) >= 2


def test_pid_disappearing_before_membership_check_is_ignored(proc_path, monkeypatch):
    _statm(proc_path, 322, 13)
    (proc_path / "323").mkdir()

    def getpgid(pid):
        if pid == 323:
            raise ProcessLookupError(errno.ESRCH, "Process disappeared")
        return 321

    monkeypatch.setattr(os, "getpgid", getpgid)
    assert _group(proc_path) == 13 * PAGE_SIZE


@pytest.mark.parametrize("code", [errno.EACCES, errno.EIO])
def test_uncertain_group_membership_requires_fallback(proc_path, monkeypatch, code):
    _statm(proc_path, 322, 13)

    def getpgid(_pid):
        raise OSError(code, "Cannot read group")

    monkeypatch.setattr(os, "getpgid", getpgid)
    assert _group(proc_path) is None


def test_unreadable_still_member_requires_fallback(proc_path, monkeypatch):
    _statm(proc_path, 322, 13)
    monkeypatch.setattr(os, "getpgid", lambda _pid: 321)
    original_open = os.open

    def open_file(path, *args, **kwargs):
        if os.path.basename(path) == "statm":
            raise PermissionError(errno.EACCES, "Cannot inspect resident pages")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_file)
    assert _group(proc_path) is None


@pytest.mark.parametrize("status", ["Name:\tfixture\n", "NStgid:\tbroken\n", "nested"])
def test_proc_namespace_mismatch_requires_fallback(proc_path, monkeypatch, status):
    if status == "nested":
        status = f"NStgid:\t{os.getpid() + 1}\t{os.getpid()}\n"
    (proc_path / "self/status").write_text(status)
    _statm(proc_path, 322, 13)

    def getpgid(_pid):
        pytest.fail("A mismatched /proc PID namespace must not be used")

    monkeypatch.setattr(os, "getpgid", getpgid)
    assert _group(proc_path) is None


def test_directory_failure_requires_fallback(proc_path, monkeypatch):
    def fail(*_args):
        raise OSError(errno.EIO, "Cannot enumerate procfs")

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", fail)
        result = _group(proc_path)
    assert result is None


def test_reused_pid_in_same_group_cannot_reuse_old_rss(proc_path, monkeypatch):
    _statm(proc_path, 322, 13)
    calls = []

    def getpgid(pid):
        calls.append(pid)
        if len(calls) == 2:
            (proc_path / "322").rename(proc_path / "exited")
            _statm(proc_path, 322, 1000)
        return 321

    monkeypatch.setattr(os, "getpgid", getpgid)
    assert _group(proc_path) is None
    assert len(calls) >= 2


@pytest.fixture
def subreaper():
    # Reap only our known fixture process group rather than leaving it to PID 1.
    libc = ctypes.CDLL(None, use_errno=True)
    previous = ctypes.c_int()
    if libc.prctl(37, ctypes.byref(previous), 0, 0, 0) or libc.prctl(36, 1, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "Could not set child subreaper")
    try:
        yield
    finally:
        assert libc.prctl(36, previous, 0, 0, 0) == 0


def _reap_group(group):
    with suppress(ProcessLookupError):
        os.killpg(group, signal.SIGKILL)
    deadline = time.monotonic() + 5
    while True:
        try:
            if not os.waitpid(-group, os.WNOHANG)[0]:
                assert time.monotonic() < deadline, "fixture descendants were not reaped"
                time.sleep(0.005)
        except ChildProcessError:
            return


@contextmanager
def _started_group(code):
    leader = subprocess.Popen(
        [sys.executable, "-c", code],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield leader
    finally:
        if leader.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(leader.pid, signal.SIGKILL)
            leader.wait(timeout=5)
        _reap_group(leader.pid)


def test_live_reparented_child_is_counted_after_leader_exit(tmp_path, subreaper):
    ready = tmp_path / "ready"
    # The child stays in the worker PGID but is adopted after its parent exits.
    code = f"""
import os, time
from pathlib import Path
if os.fork() == 0:
    data = bytearray(b'x') * (4 * 1024**2)
    ready = Path({str(ready)!r})
    temp = ready.with_suffix('.partial')
    temp.write_text(str(os.getpid()))
    temp.replace(ready)
    time.sleep(15)
"""
    with _started_group("import time; time.sleep(15)") as foreign, _started_group(code) as leader:
        assert leader.wait(timeout=5) == 0
        deadline = time.monotonic() + 5
        while not ready.is_file():
            assert time.monotonic() < deadline, "descendant did not write readiness marker"
            time.sleep(0.005)
        member = psutil.Process(int(ready.read_text()))
        member.suspend()
        while member.status() != psutil.STATUS_STOPPED:
            assert time.monotonic() < deadline, "descendant did not reach stable RSS"
            time.sleep(0.005)
        assert not Path(f"/proc/{leader.pid}").exists()
        assert member.ppid() == os.getpid()
        assert os.getpgid(member.pid) == leader.pid != os.getpgid(foreign.pid)
        rss = member.memory_info().rss
        assert rss > 4 * MIB
        assert linux_group_rss.group_rss(leader.pid) == rss
        assert runner._process_tree_rss(leader.pid) == rss
    assert not Path(f"/proc/{member.pid}").exists()


@pytest.mark.parametrize("worker", ["droidasc_mcp.analysis_session", "droidasc_mcp.archive_worker"])
def test_supervisor_kills_real_aggregate_over_limit_and_recovers(
    settings, monkeypatch, subreaper, worker
):
    limit = 96 * MIB
    supervisor = runner.DroidAscRunner(
        replace(settings, max_worker_memory_bytes=limit, timeout_seconds=5),
    )
    allocate = """
import os, time
for _ in range(2):
    if os.fork() == 0:
        data = bytearray(b'x') * (46 * 1024**2)
        time.sleep(15)
        os._exit(0)
time.sleep(15)
"""
    groups = []
    start = runner._start_process

    def unexpected_fallback(_pid):
        pytest.fail("aggregate enforcement must exercise the native Linux sampler")

    def capture_start(command, env, memory_limit):
        assert command[2] == worker and memory_limit == limit
        # Keep the actual bootstrap, limits, group, and supervision; only substitute the workload.
        process, job = start([*command[:2], "timeit", *command[3:]], env, memory_limit)
        groups.append(process.pid)
        return process, job

    monkeypatch.setattr(runner, "_start_process", capture_start)
    monkeypatch.setattr(runner, "_process_tree_rss", unexpected_fallback)
    try:
        with pytest.raises(DroidAscError, match="aggregate worker memory limit"):
            supervisor._execute(
                ["-n", "1", "-r", "1", "-s", allocate.strip(), "pass"],
                module_name=worker,
            )
        assert len(groups) == 1
        _reap_group(groups[0])
        assert linux_group_rss.group_rss(groups[0]) == 0
        result = supervisor._execute(["-n", "1", "-r", "1", "pass"], module_name=worker)
        assert b"1 loop" in result
    finally:
        for group in groups:
            _reap_group(group)
