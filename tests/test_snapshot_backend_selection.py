"""Opt-in package worker selection keeps supervised launch and fallback boundaries."""

import errno
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from droidasc_mcp import native_snapshot_site, runner

MODULE = "droidasc_mcp.analysis_session"
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux snapshot launcher")


@pytest.fixture
def launch(monkeypatch):
    monkeypatch.setattr(runner.sys, "platform", "linux")
    monkeypatch.setattr(runner.os, "name", "posix")
    monkeypatch.setattr(
        runner.os, "uname", lambda: SimpleNamespace(machine="x86_64"), raising=False
    )
    monkeypatch.delitem(sys.modules, "sitecustomize", raising=False)
    monkeypatch.delitem(sys.modules, "usercustomize", raising=False)

    def start(*, env=None, failure=None, module=MODULE, executable=sys.executable):
        invocations = []
        process = object()

        def popen(command, **options):
            invocations.append((command, options))
            if failure is not None and len(invocations) == 1:
                raise failure
            return process

        monkeypatch.setattr(runner.subprocess, "Popen", popen)
        try:
            result = runner._start_process([executable, "-m", module, "request.json"], env or {}, 7)
        except OSError as error:
            result = error
        assert result is failure or result == (process, None)
        return invocations, result

    return start


def test_packaged_opt_in_conserves_supervisor_options(launch):
    env = {"DROIDASC_MCP_SNAPSHOT_BACKEND": "native"}
    [(command, options)], _ = launch(env=env)
    root = Path(runner.__file__).parent
    assert command == [
        str(root / "_bin/droidasc-snapshot"),
        str(runner.os.getpid()),
        sys.executable,
        str(root / "worker_bootstrap.py"),
        MODULE,
        "request.json",
    ]
    assert options == {
        "stdin": runner.subprocess.DEVNULL,
        "stdout": runner.subprocess.PIPE,
        "stderr": runner.subprocess.PIPE,
        "env": {**env, "DROIDASC_MCP_WORKER_MEMORY_BYTES": "7"},
        "start_new_session": True,
    }


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        (None, "droidasc-snapshot"),
        ("native", "droidasc-snapshot"),
        ("python", Path(sys.executable).name),
    ],
)
def test_local_snapshot_preference_respects_explicit_python(
    launch, monkeypatch, configured, expected
):
    real = Path.is_file

    def has_preference(path):
        if path.name == "droidasc-snapshot.preferred":
            return True
        return real(path)

    monkeypatch.setattr(Path, "is_file", has_preference)
    monkeypatch.setattr(native_snapshot_site, "can_skip_python_site", lambda env: True)
    env = {} if configured is None else {"DROIDASC_MCP_SNAPSHOT_BACKEND": configured}
    [(command, _)], _ = launch(env=env)
    assert Path(command[0]).name == expected


def test_executable_site_startup_blocks_only_implicit_preference(launch, monkeypatch):
    monkeypatch.setattr(Path, "is_file", lambda path: True)
    seen = []

    def needs_python(env):
        seen.append(env)
        return False

    monkeypatch.setattr(native_snapshot_site, "can_skip_python_site", needs_python)
    [(command, options)], _ = launch()
    assert command[0] == sys.executable
    assert seen == [options["env"]]
    [(command, _)], _ = launch(env={"DROIDASC_MCP_SNAPSHOT_BACKEND": "native"})
    assert Path(command[0]).name == "droidasc-snapshot"
    [(command, _)], _ = launch(env={"DROIDASC_MCP_SNAPSHOT_BACKEND": "python"})
    assert command[0] == sys.executable
    assert seen == [options["env"]]
    monkeypatch.setattr(Path, "is_file", lambda path: False)
    [(command, _)], _ = launch()
    assert command[0] == sys.executable
    assert seen == [options["env"]]


@pytest.mark.parametrize(
    "error", [errno.ENOENT, errno.ENOTDIR, errno.ENOEXEC, errno.EACCES, errno.ENOMEM]
)
def test_packaged_fallback_only_on_supported_exec_failure(launch, error):
    failure = OSError(error, "exec failed")
    calls, result = launch(env={"DROIDASC_MCP_SNAPSHOT_BACKEND": "native"}, failure=failure)
    assert calls[0][0][0].endswith("/_bin/droidasc-snapshot")
    if error == errno.ENOMEM:
        assert len(calls) == 1 and result is failure
    else:
        native, python = calls
        assert native[0][2:] == python[0] and native[1] == python[1]


@pytest.mark.parametrize(
    "skip",
    ["not_requested", "sitecustomize", "gate", "machine", "module", "interpreter", "platform"],
)
def test_same_python_path_when_native_is_not_applicable(launch, monkeypatch, skip):
    env = {"DROIDASC_MCP_SNAPSHOT_BACKEND": "native"}
    overrides = {}
    if skip == "not_requested":
        env.clear()
    elif skip == "sitecustomize":
        monkeypatch.setitem(sys.modules, "sitecustomize", object())
    elif skip == "gate":
        env["DROIDASC_MCP_START_GATE"] = "1"
    elif skip == "machine":
        monkeypatch.setattr(runner.os, "uname", lambda: SimpleNamespace(machine="aarch64"))
    elif skip == "module":
        overrides["module"] = "droidasc_mcp.archive_worker"
    elif skip == "interpreter":
        overrides["executable"] = "/opt/custom/python"
    else:
        monkeypatch.setattr(runner.sys, "platform", "darwin")
    [(command, _)], _ = launch(env=env, **overrides)
    assert command[0] == overrides.get("executable", sys.executable)
    assert command[1].endswith("worker_bootstrap.py")
