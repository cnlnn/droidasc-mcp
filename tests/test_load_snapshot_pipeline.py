"""Snapshot copy and cloning preserve source validation."""

import errno
import hashlib
import io
import os
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path
from struct import unpack
from types import SimpleNamespace

import pytest

from droidasc_mcp import analysis_session
from droidasc_mcp.archive_errors import ArchiveError


def _fake_reflink(monkeypatch, *, failure=None, wrong_bytes=False, before_clone=None):
    attempts = []

    def ioctl(output_fd, command, clone_range):
        source_fd, source_offset, size, target_offset = unpack("=qQQQ", clone_range)
        assert command == 1
        assert source_offset == target_offset == 0
        assert size > 0
        if before_clone is not None:
            before_clone()
        with os.fdopen(os.dup(source_fd), "rb") as source:
            payload = source.read(size)
            source.seek(0)
        attempts.append(size)
        if failure is not None:
            os.write(output_fd, b"partial")
            raise OSError(failure, "reflink failed")
        if wrong_bytes:
            payload = b"X" + payload[1:]
        assert os.write(output_fd, payload) == size

    monkeypatch.setattr(analysis_session, "_LINUX_REFLINK", True)
    monkeypatch.setattr(analysis_session, "_reflink_ioctl", lambda: (ioctl, 1))
    return attempts


def _snapshot_input(tmp_path):
    tmp_path = tmp_path.resolve()
    source = tmp_path / "source.apk"
    private = tmp_path / "private"
    private.mkdir()
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest package="test.snapshot"/>')
    request = {
        "allowed_roots": [str(tmp_path)],
        "max_input_bytes": 1024**2,
        "reserved_input_bytes": source.stat().st_size,
        "path": str(source),
        "root": str(private),
    }
    return source, private / "input" / source.name, request


def _configure_pipeline(monkeypatch, pipeline):
    copy_then_verify = pipeline == "parallel_copy"
    monkeypatch.setattr(analysis_session, "_LINUX_PARALLEL_COPY_VERIFY", copy_then_verify)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: {0, 1}, raising=False)
    if pipeline == "clone":
        return _fake_reflink(monkeypatch)
    monkeypatch.setattr(analysis_session, "_LINUX_REFLINK", False)
    return None


def _digest_name(pipeline):
    return "_bounded_snapshot_digest" if pipeline == "parallel_copy" else "_digest"


def test_snapshot_copy_writes_while_first_digest_update_is_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    target = tmp_path / "copy.apk"
    payload = b"A" * 1024**2 + b"B" * 1024**2 + b"tail"
    digest_started = threading.Event()
    first_write_done = threading.Event()
    original_open = Path.open

    class WatchedHash:
        def __init__(self):
            self.digest = hashlib.sha256()

        def update(self, block):
            if not digest_started.is_set():
                digest_started.set()
                assert first_write_done.wait(5), "copy did not write while SHA-256 was pending"
            self.digest.update(block)

        def hexdigest(self):
            return self.digest.hexdigest()

    class WatchedOutput:
        def __init__(self, output):
            self.output = output

        def write(self, block):
            assert digest_started.wait(5), "copy wrote before starting SHA-256"
            count = self.output.write(block)
            first_write_done.set()
            return count

    @contextmanager
    def watched_output(path, *args, **kwargs):
        with original_open(path, *args, **kwargs) as output:
            yield WatchedOutput(output)

    def path_open(path, mode="r", *args, **kwargs):
        if path == target and mode == "xb":
            return watched_output(path, mode, *args, **kwargs)
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(analysis_session, "hashlib", SimpleNamespace(sha256=WatchedHash))
    monkeypatch.setattr(Path, "open", path_open)
    assert analysis_session._copy_snapshot(io.BytesIO(payload), target, len(payload)) == (
        hashlib.sha256(payload).hexdigest()
    )
    assert target.read_bytes() == payload


def test_snapshot_copy_falls_back_if_digest_thread_cannot_start(tmp_path, monkeypatch):
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    target = tmp_path / "copy.apk"
    payload = b"A" * 1024**2 + b"tail"
    attempts = []
    original_start = threading.Thread.start

    def start(thread):
        if thread.name.startswith("droidasc-snapshot-hash"):
            attempts.append(thread.name)
            raise RuntimeError("can't start new thread")
        return original_start(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    assert analysis_session._copy_snapshot(io.BytesIO(payload), target, len(payload)) == (
        hashlib.sha256(payload).hexdigest()
    )
    assert len(attempts) == 1
    assert target.read_bytes() == payload


def test_snapshot_copy_handles_empty_input(tmp_path):
    target = tmp_path / "empty.apk"
    assert analysis_session._copy_snapshot(io.BytesIO(), target, 0) == hashlib.sha256().hexdigest()
    assert target.read_bytes() == b""


@pytest.mark.parametrize("extra, message", [(1, "grew"), (-1, "changed")])
def test_snapshot_copy_rejects_source_size_change(tmp_path, monkeypatch, extra, message):
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    target = tmp_path / "copy.apk"
    expected = 1024**2 + 16
    with pytest.raises(ArchiveError, match=f"Artifact {message} during snapshot") as exc:
        analysis_session._copy_snapshot(io.BytesIO(b"x" * (expected + extra)), target, expected)
    assert exc.value.code == "input_changed"
    assert target.stat().st_size <= expected


@pytest.mark.parametrize("pipeline", ["copy", "clone", "parallel_copy"])
@pytest.mark.parametrize("change", ["content", "reopened_path"])
def test_snapshot_rejects_changed_source_before_inspection(tmp_path, monkeypatch, change, pipeline):
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    attempts = _configure_pipeline(monkeypatch, pipeline)
    source, target, request = _snapshot_input(tmp_path)
    replacement = source.with_name("replacement.apk")
    original_bytes = source.read_bytes()
    replacement.write_bytes(original_bytes)
    digest_name = _digest_name(pipeline)
    original_open, original_digest = Path.open, getattr(analysis_session, digest_name)
    rehashes = []

    def digest(stream, *args):
        assert target.read_bytes() == original_bytes
        if stream.name == str(target):
            return original_digest(stream, *args)
        if change == "content":
            with original_open(source, "r+b") as output:
                output.write(b"X")
        value = original_digest(stream, *args)
        rehashes.append(value)
        return value

    def path_open(path, *args, **kwargs):
        # Simulate the path reopening a different inode without renaming an open file on Windows.
        if path == source and change == "reopened_path" and rehashes:
            path = replacement
        return original_open(path, *args, **kwargs)

    def unexpected_inspection(*args, **kwargs):
        pytest.fail("unverified source reached private snapshot inspection")

    monkeypatch.setattr(analysis_session, digest_name, digest)
    monkeypatch.setattr(analysis_session, "inspect_snapshot", unexpected_inspection)
    monkeypatch.setattr(Path, "open", path_open)
    expected = "changed during snapshot" if change == "content" else "replaced during snapshot"
    with pytest.raises(ArchiveError, match=expected) as exc:
        analysis_session.snapshot(request)
    assert exc.value.code == "input_changed"
    assert len(rehashes) == 1
    if pipeline == "clone":
        assert attempts == [len(original_bytes)]


@pytest.mark.parametrize("parallel", [False, True])
def test_snapshot_copy_fallback_discards_failed_clone(tmp_path, monkeypatch, parallel):
    source, target, request = _snapshot_input(tmp_path)
    attempts = _fake_reflink(monkeypatch, failure=errno.EINVAL)
    monkeypatch.setattr(analysis_session, "_LINUX_PARALLEL_COPY_VERIFY", parallel)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: {0, 1}, raising=False)
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    payload = source.read_bytes()
    actual = analysis_session.snapshot(request)
    assert attempts == [len(payload)]
    assert actual["session"]["sha256"] == hashlib.sha256(payload).hexdigest()
    assert target.read_bytes() == payload


def test_snapshot_does_not_fallback_on_clone_io_error(tmp_path, monkeypatch):
    _, _, request = _snapshot_input(tmp_path)
    attempts = _fake_reflink(monkeypatch, failure=errno.EIO)

    def unexpected_copy(*args, **kwargs):
        pytest.fail("I/O error reached byte-copy fallback")

    monkeypatch.setattr(analysis_session, "_copy_snapshot", unexpected_copy)
    with pytest.raises(OSError) as exc:
        analysis_session.snapshot(request)
    assert exc.value.errno == errno.EIO
    assert attempts == [request["reserved_input_bytes"]]


def test_snapshot_rejects_divergent_clone_sha256(tmp_path, monkeypatch):
    _, _, request = _snapshot_input(tmp_path)
    attempts = _fake_reflink(monkeypatch, wrong_bytes=True)
    with pytest.raises(ArchiveError, match="changed during snapshot") as exc:
        analysis_session.snapshot(request)
    assert exc.value.code == "input_changed"
    assert attempts == [request["reserved_input_bytes"]]


def test_snapshot_clone_range_stays_bounded_if_source_grows(tmp_path, monkeypatch):
    source, target, request = _snapshot_input(tmp_path)
    reserved = request["reserved_input_bytes"]

    def grow():
        with source.open("ab") as output:
            output.write(b"more data")

    attempts = _fake_reflink(monkeypatch, before_clone=grow)
    with pytest.raises(ArchiveError, match="changed during snapshot") as exc:
        analysis_session.snapshot(request)
    assert exc.value.code == "input_changed"
    assert attempts == [reserved]
    assert target.stat().st_size == reserved < source.stat().st_size


@pytest.mark.parametrize("parallel", [False, True])
def test_snapshot_rejects_clone_mutated_during_hash(tmp_path, monkeypatch, parallel):
    _, target, request = _snapshot_input(tmp_path)
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1 if parallel else 1024**2)
    attempts = _fake_reflink(monkeypatch)
    original_digest = analysis_session._digest

    def digest(stream):
        value = original_digest(stream)
        if stream.name == str(target):
            stream.write(b"X")
            stream.flush()
        return value

    monkeypatch.setattr(analysis_session, "_digest", digest)
    with pytest.raises(ArchiveError, match="changed during snapshot") as exc:
        analysis_session.snapshot(request)
    assert exc.value.code == "input_changed"
    assert attempts == [request["reserved_input_bytes"]]


@pytest.mark.parametrize("pipeline", ["clone", "parallel_copy"])
def test_snapshot_overlaps_independent_digests_after_materialization(
    tmp_path, monkeypatch, pipeline
):
    source, target, request = _snapshot_input(tmp_path)
    attempts = _configure_pipeline(monkeypatch, pipeline)
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    original = source.read_bytes()
    digest_name = _digest_name(pipeline)
    original_digest = getattr(analysis_session, digest_name)
    started = {str(source): threading.Event(), str(target): threading.Event()}

    def digest(stream, *args):
        if pipeline == "clone":
            assert attempts == [len(original)]
        assert target.read_bytes() == original
        assert os.fstat(stream.fileno()).st_ino == Path(stream.name).stat().st_ino
        started[stream.name].set()
        other = str(source) if stream.name == str(target) else str(target)
        assert started[other].wait(2), "source and snapshot must hash on separate threads"
        return original_digest(stream, *args)

    monkeypatch.setattr(analysis_session, digest_name, digest)
    data = analysis_session.snapshot(request)
    assert data["session"]["sha256"] == hashlib.sha256(original).hexdigest()
    assert not source.samefile(target)


@pytest.mark.parametrize("pipeline", ["clone", "parallel_copy"])
def test_snapshot_still_verifies_both_streams_when_thread_unavailable(
    tmp_path, monkeypatch, pipeline
):
    source, target, request = _snapshot_input(tmp_path)
    _configure_pipeline(monkeypatch, pipeline)
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    starts, digests = [], []
    digest_name = _digest_name(pipeline)
    original_start, original_digest = threading.Thread.start, getattr(analysis_session, digest_name)

    def start(thread):
        if thread.name.startswith(("droidasc-clone-hash", "droidasc-copy-hash")):
            starts.append(thread.name)
            raise RuntimeError("can't start new thread")
        return original_start(thread)

    def digest(stream, *args):
        digests.append(stream.name)
        return original_digest(stream, *args)

    monkeypatch.setattr(threading.Thread, "start", start)
    monkeypatch.setattr(analysis_session, digest_name, digest)
    assert analysis_session.snapshot(request)["session"]["sha256"] == (
        hashlib.sha256(source.read_bytes()).hexdigest()
    )
    assert len(starts) == 1
    assert digests == [str(target), str(source)]


@pytest.mark.parametrize("pipeline", ["clone", "parallel_copy"])
@pytest.mark.parametrize("output_fails", [False, True])
def test_parallel_snapshot_digest_errors_keep_output_priority(
    tmp_path, monkeypatch, pipeline, output_fails
):
    source, target, request = _snapshot_input(tmp_path)
    _configure_pipeline(monkeypatch, pipeline)
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    digest_name = _digest_name(pipeline)
    original_digest = getattr(analysis_session, digest_name)

    def digest(stream, *args):
        if stream.name == str(source):
            raise OSError(errno.EIO, "failed to read source")
        assert stream.name == str(target)
        if output_fails:
            raise ArchiveError("input_changed", "output changed")
        return original_digest(stream, *args)

    monkeypatch.setattr(analysis_session, digest_name, digest)
    if output_fails:
        with pytest.raises(ArchiveError, match="output changed") as exc:
            analysis_session.snapshot(request)
        assert exc.value.code == "input_changed"
    else:
        with pytest.raises(OSError, match="failed to read source") as exc:
            analysis_session.snapshot(request)
        assert exc.value.errno == errno.EIO


@pytest.mark.parametrize("mutation", ["content", "path"])
def test_snapshot_rechecks_ordinary_copy_after_both_hashes(tmp_path, monkeypatch, mutation):
    source, target, request = _snapshot_input(tmp_path)
    _configure_pipeline(monkeypatch, "parallel_copy")
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    target_hashed = threading.Event()
    verified_digest = analysis_session._verified_snapshot_digest
    bounded_digest = analysis_session._bounded_snapshot_digest
    original_lstat = Path.lstat

    def verify(*args):
        result = verified_digest(*args)
        target_hashed.set()
        return result

    def mutate_after_digest(stream, size):
        result = bounded_digest(stream, size)
        if stream.name == str(source):
            assert target_hashed.wait(2), "must hash the output first for this fixture"
            if mutation == "content":
                with target.open("ab") as writer:
                    writer.write(b"changed")
        return result

    def lstat(path):
        return original_lstat(source if path == target else path)

    monkeypatch.setattr(analysis_session, "_verified_snapshot_digest", verify)
    monkeypatch.setattr(analysis_session, "_bounded_snapshot_digest", mutate_after_digest)
    if mutation == "path":
        monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ArchiveError, match="changed during snapshot") as exc:
        analysis_session.snapshot(request)
    assert exc.value.code == "input_changed"


@pytest.mark.parametrize("delta, message", [(1, "grew"), (-1, "changed")])
def test_snapshot_bounded_hash_rejects_different_length(tmp_path, delta, message):
    path = tmp_path / "input.apk"
    expected_size = 256 * 1024 + 4
    path.write_bytes(b"A" * (expected_size + delta))
    with path.open("rb") as handle:
        with pytest.raises(ArchiveError, match=f"Artifact {message} during snapshot") as exc:
            analysis_session._bounded_snapshot_digest(handle, expected_size)
        assert handle.tell() <= expected_size + 1
    assert exc.value.code == "input_changed"


@pytest.mark.parametrize("can_read_affinity", [False, True])
def test_snapshot_uses_original_copy_on_one_cpu_or_unknown_affinity(
    tmp_path, monkeypatch, can_read_affinity
):
    source, target, request = _snapshot_input(tmp_path)
    _configure_pipeline(monkeypatch, "parallel_copy")
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)

    def get_affinity(_pid):
        if not can_read_affinity:
            raise OSError(errno.EPERM, "affinity unavailable")
        return {0}

    def unexpected(*_args):
        pytest.fail("concurrent post-copy hashing chosen without multiple visible CPUs")

    threads = []
    source_digests = []
    original_start = threading.Thread.start
    original_digest = analysis_session._digest

    def start(thread):
        if thread.name.startswith("droidasc-snapshot-hash"):
            threads.append(thread.name)
        return original_start(thread)

    def reread(handle):
        assert Path(handle.name) == source
        assert handle.tell() == len(archive)
        value = original_digest(handle)
        source_digests.append(value)
        return value

    monkeypatch.setattr(os, "sched_getaffinity", get_affinity)
    monkeypatch.setattr(analysis_session, "_copy_then_verify", unexpected)
    monkeypatch.setattr(analysis_session, "_digest", reread)
    monkeypatch.setattr(threading.Thread, "start", start)
    archive = source.read_bytes()
    result = analysis_session.snapshot(request)
    expected = hashlib.sha256(archive).hexdigest()
    assert result["session"]["sha256"] == expected
    assert source_digests == [expected]
    assert len(threads) == (0 if can_read_affinity else 1)
    assert target.read_bytes() == archive


def test_native_snapshot_keeps_original_bytes_after_source_write(tmp_path):
    source, target, request = _snapshot_input(tmp_path)
    original = source.read_bytes()
    assert analysis_session.snapshot(request)["session"]["sha256"] == (
        hashlib.sha256(original).hexdigest()
    )
    assert not target.samefile(source)
    with source.open("r+b") as output:
        output.write(b"X")
    assert target.read_bytes() == original
