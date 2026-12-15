"""Exercise the ordinary copy pipeline before its two independent hashes."""

import errno
import hashlib
import io
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from droidasc_mcp import analysis_session
from droidasc_mcp.archive_errors import ArchiveError

CHUNK_BYTES = 1024**2


def test_next_read_progresses_during_previous_write():
    payload = b"a" * CHUNK_BYTES + b"b" * CHUNK_BYTES + b"tail"
    first_write_started = threading.Event()
    second_read_done = threading.Event()

    class Source(io.BytesIO):
        def read(self, size=-1):
            if self.tell() == CHUNK_BYTES:
                assert first_write_started.wait(3), "the next read did not overlap a write"
                block = super().read(size)
                second_read_done.set()
                return block
            return super().read(size)

    class Output(io.BytesIO):
        def write(self, block):
            if self.tell() == 0:
                first_write_started.set()
                assert second_read_done.wait(3), "the first write blocked source read-ahead"
            return super().write(block)

    with Source(payload) as source, Output() as output, ThreadPoolExecutor(1) as executor:
        analysis_session._copy_snapshot_chunks(source, output, len(payload), executor)
        assert output.getvalue() == payload


@pytest.mark.parametrize("write_failure", ["short", "io", None], ids=["short", "io", "read-only"])
def test_previous_write_error_precedes_next_read_error(write_failure):
    write_started = threading.Event()
    read_failed = threading.Event()
    read_error = OSError(errno.EACCES, "next read failed")
    write_error = OSError(errno.EIO, "first write failed")
    writes = []
    first_block = b"a" * CHUNK_BYTES

    class Source(io.BytesIO):
        def read(self, size=-1):
            if self.tell() > 0:
                assert write_started.wait(3), "the previous write was not active"
                read_failed.set()
                raise read_error
            return super().read(size)

    class Output(io.BytesIO):
        def write(self, block):
            writes.append(len(block))
            write_started.set()
            assert read_failed.wait(3), "the failed read did not overlap the previous write"
            if write_failure == "short":
                return super().write(block[:-1])
            if write_failure == "io":
                raise write_error
            return super().write(block)

    with Source(first_block) as source, Output() as output, ThreadPoolExecutor(1) as executor:
        with pytest.raises(OSError) as caught:
            analysis_session._copy_snapshot_chunks(source, output, CHUNK_BYTES + 1, executor)
        assert writes == [CHUNK_BYTES]
        if write_failure == "short":
            assert str(caught.value) == "Could not copy the complete snapshot chunk"
            assert output.getvalue() == first_block[:-1]
        elif write_failure == "io":
            assert caught.value is write_error
            assert output.getvalue() == b""
        else:
            assert caught.value is read_error
            assert output.getvalue() == first_block


@pytest.mark.parametrize("short", [False, True], ids=["growth", "truncation"])
def test_copy_size_error_writes_no_unreserved_bytes(short):
    prefix = b"a" * CHUNK_BYTES
    tail = b"x" if short else b"xyz"
    with io.BytesIO(prefix + tail) as source, io.BytesIO() as output, ThreadPoolExecutor(1) as pool:
        with pytest.raises(ArchiveError) as caught:
            analysis_session._copy_snapshot_chunks(source, output, CHUNK_BYTES + 2, pool)
        assert caught.value.code == "input_changed"
        assert output.getvalue() == (prefix + tail if short else prefix)


def test_write_thread_start_failure_falls_back_before_both_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(analysis_session, "PARALLEL_COPY_MIN_BYTES", 1)
    source_path = tmp_path / "source.apk"
    target = tmp_path / "target.apk"
    payload = b"a" * CHUNK_BYTES + b"tail"
    source_path.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    original_start = threading.Thread.start
    original_write = analysis_session._write_snapshot_chunk
    original_digest = analysis_session._bounded_snapshot_digest
    failed_starts = []
    writes = []
    hashes = []

    def start_thread(thread):
        if thread.name.startswith("droidasc-copy-write"):
            failed_starts.append(thread.name)
            raise RuntimeError("can't start new thread")
        return original_start(thread)

    def observe_write(output, block):
        writes.append(len(block))
        return original_write(output, block)

    def observe_digest(stream, size):
        assert target.read_bytes() == payload, "hash read before completing and flushing the copy"
        value = original_digest(stream, size)
        hashes.append((stream.name, value))
        return value

    monkeypatch.setattr(threading.Thread, "start", start_thread)
    monkeypatch.setattr(analysis_session, "_write_snapshot_chunk", observe_write)
    monkeypatch.setattr(analysis_session, "_bounded_snapshot_digest", observe_digest)
    with source_path.open("rb") as source:
        assert analysis_session._copy_then_verify(source, target, os.fstat(source.fileno())) == (
            expected
        )

    assert len(failed_starts) == 1
    assert writes == [CHUNK_BYTES, len(b"tail")]
    assert sorted(hashes) == [(str(source_path), expected), (str(target), expected)]
    assert target.read_bytes() == payload
