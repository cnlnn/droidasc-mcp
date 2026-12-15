"""Upstream artifact identity and inventory, backed by a supervised private snapshot."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import stat
import sys
from contextlib import nullcontext
from pathlib import Path

from .archive_checks import MAX_ENTRIES
from .archive_checks import file_digest as _digest
from .archive_checks import file_identity as _identity
from .archive_errors import ArchiveError

_LINUX_SNAPSHOT_WORKER = sys.platform == "linux" and __name__ == "__main__"
_UNLOADED_CLASSIC_CENSUS = False
if _LINUX_SNAPSHOT_WORKER:
    try:
        from .snapshot_zip_census import can_try_unloaded_classic_apk_census

        _UNLOADED_CLASSIC_CENSUS = can_try_unloaded_classic_apk_census()
    except (ImportError, MemoryError):
        pass
if not _UNLOADED_CLASSIC_CENSUS:
    import zipfile  # noqa: F401 - preserve startup for unproven environments

PARALLEL_COPY_MIN_BYTES = 32 * 1024**2
DEX_MEMBER_ARTIFACT_TYPES = frozenset({"apk", "jar", "aar", "aab", "zip"})
_LINUX_REFLINK = sys.platform == "linux"
_LINUX_PARALLEL_COPY_VERIFY = sys.platform == "linux"
_REFLINK_FALLBACK_ERRORS = {
    errno.EACCES,
    errno.EINVAL,
    errno.ENOSYS,
    errno.ENOTTY,
    errno.EPERM,
    errno.EXDEV,
    getattr(errno, "EOPNOTSUPP", errno.EINVAL),
}


if not _LINUX_SNAPSHOT_WORKER:
    from dataclasses import asdict, dataclass

    @dataclass(frozen=True)
    class AnalysisSession:
        analysis_id: str
        path: Path | str
        size_bytes: int
        modified_ns: int
        sha256: str
        entry_count: int
        dex_count: int
        artifact_type: str
        capabilities: tuple[str, ...]
        split_origin: dict | None = None
        dex_origin: dict | None = None

        @classmethod
        def from_snapshot_record(cls, record):
            if not isinstance(record, dict):
                raise ValueError("Invalid snapshot session")
            metadata = record.copy()
            if "dex_files" in metadata:
                # Older optional native workers return names instead of a count.
                names = metadata.pop("dex_files")
                if not isinstance(names, (list, tuple)) or not all(
                    isinstance(name, str) for name in names
                ):
                    raise ValueError("Invalid legacy DEX inventory")
                if metadata.setdefault("dex_count", len(names)) != len(names):
                    raise ValueError("Inconsistent DEX inventory")
            count = metadata.get("dex_count")
            if type(count) is not int or count < 0:
                raise ValueError("Invalid DEX count")
            origin = metadata.get("dex_origin")
            if origin is None:
                metadata["path"] = Path(metadata["path"])
            elif (
                metadata["artifact_type"] != "dex"
                or not isinstance(metadata["path"], str)
                or not isinstance(origin, dict)
                or not all(
                    isinstance(origin.get(field), str)
                    for field in ("container_sha256", "entry_path", "entry_sha256")
                )
                or origin["entry_sha256"] != metadata["sha256"]
            ):
                raise ValueError("Invalid DEX member origin")
            metadata["capabilities"] = tuple(metadata["capabilities"])
            return cls(**metadata)

        @property
        def snapshot_name(self):
            if self.dex_origin is not None:
                return "member.dex"
            return "split.apk" if self.split_origin is not None else self.path.name

        def handle(self):
            name = (
                self.dex_origin["entry_path"].rsplit("/", 1)[-1]
                if self.dex_origin is not None
                else self.path.name
            )
            return {
                "status": "ok",
                "analysis_id": self.analysis_id,
                "name": name,
                "artifact_type": self.artifact_type,
                "capabilities": list(self.capabilities),
                "size_bytes": self.size_bytes,
                "sha256": self.sha256,
                "entry_count": self.entry_count,
                "dex_count": self.dex_count,
                **({"split_origin": dict(self.split_origin)} if self.split_origin else {}),
                **({"dex_origin": dict(self.dex_origin)} if self.dex_origin else {}),
            }


def _snapshot_zip_limits(entry_count, uncompressed_size, largest_dex_size, maximum):
    if entry_count > MAX_ENTRIES:
        raise ArchiveError("entry_limit", "Artifact exceeds the configured entry limit")
    if uncompressed_size > 4 * 1024**3:
        raise ArchiveError("container_limit", "Artifact exceeds the uncompressed-size limit")
    if largest_dex_size > maximum:
        raise ArchiveError("input_limit", "Artifact contains a DEX above the size limit")


def _classic_apk_census(path):
    if _UNLOADED_CLASSIC_CENSUS:
        from .snapshot_zip_census import try_unloaded_classic_apk_census

        if (census := try_unloaded_classic_apk_census(path)) is not None:
            return census

    from .preparation_zip import try_classic_apk_census

    return try_classic_apk_census(path)


def _inspect_snapshot_zip(path, artifact_type, maximum):
    if artifact_type == "apk" and (census := _classic_apk_census(path)) is not None:
        count, dex_count, has_jvm, has_manifest, expanded, largest = census
        _snapshot_zip_limits(count, expanded, largest, maximum)
        return count, dex_count, has_jvm, has_manifest

    from .preparation_zip import PreparationZipFile

    with PreparationZipFile(path) as archive:
        entries = archive.inventory
        _snapshot_zip_limits(
            len(entries), archive.uncompressed_size, archive.largest_dex_size, maximum
        )
        dex_count = sum(
            info.filename.lower().endswith(".dex") and not info.is_dir()
            for info in archive.infolist()
        )
        if artifact_type == "aar" and "classes.jar" in entries:
            from .containers import capabilities as container_capabilities

            _, _, nested, _, selected, _ = container_capabilities(
                archive, entries, artifact_type, None, maximum, preparation=True
            )
            try:
                dex_count = len(selected)
            finally:
                nested.close()
        has_jvm = any(name.lower().endswith((".class", ".jar")) for name in entries)
        has_manifest = "AndroidManifest.xml" in entries or (
            artifact_type == "aab"
            and any(name.endswith("/manifest/AndroidManifest.xml") for name in entries)
        )
        return len(entries), dex_count, has_jvm, has_manifest


def inspect_snapshot(path, source, before, digest, max_dex_bytes):
    # Adapted from upstream SessionRegistry.open; snapshot ownership lives in DexSessions.
    artifact_type = path.suffix.lower()[1:]
    capabilities = []
    if artifact_type == "dex":
        if before.st_size > max_dex_bytes:
            raise ArchiveError("input_limit", "DEX exceeds the configured size limit")
        with path.open("rb") as stream:
            if stream.read(4) != b"dex\n":
                raise ArchiveError("invalid_magic", "File is not a valid DEX")
        dex_count = 1
        capabilities.append("dex")
        entry_count = 1
    else:
        entry_count, dex_count, has_jvm, has_manifest = _inspect_snapshot_zip(
            path, artifact_type, max_dex_bytes
        )
        if dex_count:
            capabilities.append("dex")
        if has_jvm:
            capabilities.append("jvm-class-inventory")
        if has_manifest:
            capabilities.append("manifest")
        if artifact_type == "apk":
            capabilities.append("signing")
        capabilities.append("archive")
    session_record = dict if _LINUX_SNAPSHOT_WORKER else AnalysisSession
    return session_record(
        analysis_id=secrets.token_urlsafe(18),
        path=source,
        size_bytes=before.st_size,
        modified_ns=before.st_mtime_ns,
        sha256=digest,
        entry_count=entry_count,
        dex_count=dex_count,
        artifact_type=artifact_type,
        capabilities=tuple(capabilities),
    )


def _snapshot_blocks(stream, size, block_size):
    seen = 0
    while block := stream.read(min(block_size, size - seen + 1)):
        seen += len(block)
        if seen > size:
            raise ArchiveError("input_changed", "Artifact grew during snapshot")
        yield block
    if seen != size:
        raise ArchiveError("input_changed", "Artifact changed during snapshot")


class _SnapshotTask:
    """One in-flight task, shared by the existing copy or verifier thread."""

    def __init__(self, name):
        from threading import Event, Thread

        self._ready, self._done = Event(), Event()
        self._work = self._error = self._answer = None
        self._stopping = False
        self._thread = Thread(target=self._run, name=name)

    def __enter__(self):
        try:
            self._thread.start()
        except RuntimeError:
            return None  # No task was submitted; retrying in-line cannot repeat a write.
        return self

    def __exit__(self, *_):
        if self._thread.ident is not None:
            if not self._done.is_set() and self._work is not None:
                self._done.wait()
            self._stopping = True
            self._ready.set()
            self._thread.join()

    def _run(self):
        while True:
            self._ready.wait()
            self._ready.clear()
            if self._stopping:
                return
            task, args = self._work
            try:
                self._answer = task(*args)
            except BaseException as exc:
                self._error = exc
            finally:
                del task, args
                self._work = None
                self._done.set()

    def submit(self, task, *args):
        assert self._work is None
        self._answer = self._error = None
        self._work = task, args
        self._done.clear()
        self._ready.set()
        return self

    def result(self):
        self._done.wait()
        if self._error is not None:
            raise self._error
        return self._answer


def _copy_snapshot(stream, target, size, *, inline_hash=False):
    worker = nullcontext()
    if size >= PARALLEL_COPY_MIN_BYTES and not inline_hash:
        worker = _SnapshotTask("droidasc-snapshot-hash")
    digest = hashlib.sha256()
    pending = None
    with worker as executor, target.open("xb") as output:
        for block in _snapshot_blocks(stream, size, 1024**2):
            # At most one immutable chunk is in the hasher, in source order.
            if pending is not None:
                pending.result()
            if executor is not None:
                pending = executor.submit(digest.update, block)
            else:
                digest.update(block)
            output.write(block)
        if pending is not None:
            pending.result()
    return digest.hexdigest()


def _reflink_ioctl():
    import fcntl

    command = getattr(fcntl, "FICLONERANGE", None)
    if command is None and os.uname().machine == "x86_64":
        command = 0x4020940D  # Linux x86-64 _IOW(0x94, 13, struct file_clone_range).
    return None if command is None else (fcntl.ioctl, command)


def _bounded_snapshot_digest(handle, size):
    handle.seek(0)
    digest = hashlib.sha256()
    for block in _snapshot_blocks(handle, size, 256 * 1024):
        digest.update(block)
    return digest.hexdigest()


def _snapshot_digests(source, output, check_output, digest, thread_name):
    if check_output.st_size >= PARALLEL_COPY_MIN_BYTES:
        # The output already exists; each hash reads its own file descriptor.
        with _SnapshotTask(thread_name) as executor:
            if executor is not None:
                pending = executor.submit(_verified_snapshot_digest, output, check_output, digest)
                try:
                    source_digest = digest(source)
                except Exception:
                    pending.result()  # Preserve the serial path's output-first error.
                    raise
                return pending.result(), source_digest
    return _verified_snapshot_digest(output, check_output, digest), digest(source)


def _verified_snapshot_digest(output, check_output, digest):
    result = digest(output)
    if _identity(check_output) != _identity(os.fstat(output.fileno())):
        raise ArchiveError("input_changed", "Artifact changed during snapshot")
    return result


def _verify_snapshot(source, output, before, *, copy_target=None):
    output_stat = os.fstat(output.fileno())
    if (
        not stat.S_ISREG(output_stat.st_mode)
        or output_stat.st_size != before.st_size
        or output_stat.st_nlink != 1
        or (output_stat.st_dev, output_stat.st_ino) == (before.st_dev, before.st_ino)
    ):
        raise ArchiveError("input_changed", "Artifact changed during snapshot")

    if copy_target is not None:

        def digest(handle):
            return _bounded_snapshot_digest(handle, before.st_size)

        thread_name = "droidasc-copy-hash"
    else:
        digest = _digest
        thread_name = "droidasc-clone-hash"
    snapshot_digest, source_digest = _snapshot_digests(
        source, output, output_stat, digest, thread_name
    )
    if snapshot_digest != source_digest:
        raise ArchiveError("input_changed", "Artifact changed during snapshot")
    if copy_target is not None:
        # Recheck after both reads and bind the pathname that inventory will reopen.
        try:
            named_output = copy_target.lstat()
        except FileNotFoundError as exc:
            raise ArchiveError("input_changed", "Artifact changed during snapshot") from exc
        if (
            _identity(output_stat) != _identity(os.fstat(output.fileno()))
            or not stat.S_ISREG(named_output.st_mode)
            or (named_output.st_dev, named_output.st_ino)
            != (output_stat.st_dev, output_stat.st_ino)
        ):
            raise ArchiveError("input_changed", "Artifact changed during snapshot")
    return snapshot_digest


def _write_snapshot_chunk(output, block):
    if output.write(block) != len(block):
        raise OSError("Could not copy the complete snapshot chunk")


def _copy_snapshot_chunks(stream, output, size, executor):
    blocks = _snapshot_blocks(stream, size, 1024**2)
    pending = None
    if executor is not None:
        while True:
            try:
                block = next(blocks)
            except StopIteration:
                if pending is not None:
                    pending.result()
                return
            except Exception:
                if pending is not None:
                    pending.result()  # Preserve the earlier write failure over the next read.
                raise
            if pending is not None:
                pending.result()
            pending = executor.submit(_write_snapshot_chunk, output, block)
    for block in blocks:
        _write_snapshot_chunk(output, block)


def _copy_then_verify(stream, target, before):
    with target.open("x+b") as output:
        # Read ahead by one block while writing the previous one. Neither hash
        # may start until all writes are checked and the copy has been flushed.
        with _SnapshotTask("droidasc-copy-write") as executor:
            _copy_snapshot_chunks(stream, output, before.st_size, executor)
        output.flush()
        return _verify_snapshot(stream, output, before, copy_target=target)


def _copy_cpu_count():
    if not _LINUX_PARALLEL_COPY_VERIFY:
        return None
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return None


def _reflink_snapshot(stream, target, before):
    if not _LINUX_REFLINK or not before.st_size or target.parent.stat().st_dev != before.st_dev:
        return None
    operation = _reflink_ioctl()
    if operation is None:
        return None
    from struct import pack

    ioctl, command = operation
    # A nonzero range caps the clone to the reserved size even if the source grows.
    clone_range = pack("=qQQQ", stream.fileno(), 0, before.st_size, 0)
    with target.open("x+b") as output:
        try:
            ioctl(output.fileno(), command, clone_range)
        except OSError as exc:
            if exc.errno not in _REFLINK_FALLBACK_ERRORS:
                raise
        else:
            return _verify_snapshot(stream, output, before)
    target.unlink()
    return None


def _snapshot_split(request, settings):
    from .containers import nested_apk_entry, split_name, stable_archive

    parent = settings.validate_entry_input(request["path"])
    if parent.suffix.lower() not in {".apks", ".xapk"}:
        raise ArchiveError("split_not_applicable", "Select an APK from an APKS or XAPK handle")
    name = split_name(request["split_path"])

    maximum = settings.max_apk_bytes
    expected = request["expected_sha256"]
    with stable_archive(parent, maximum, expected_sha256=expected) as (archive, entries, _):
        info = nested_apk_entry(entries, name, maximum)
        if request.get("plan"):
            return {"status": "ok", "size_bytes": info.file_size}
        if info.file_size != request["reserved_input_bytes"]:
            raise ArchiveError("input_changed", "Selected split changed after reservation")

        target = Path(request["root"]) / "input" / "split.apk"
        target.parent.mkdir()
        digest = hashlib.sha256()
        with archive.open(info) as stream, target.open("xb") as output:
            for block in _snapshot_blocks(stream, info.file_size, 256 * 1024):
                output.write(block)
                digest.update(block)
    before = target.stat()
    if before.st_size != info.file_size:
        raise ArchiveError("invalid_artifact", "Nested APK does not match its listed ZIP size")
    original = Path(f"{request['original_path']}!/{name}")
    session = inspect_snapshot(target, original, before, digest.hexdigest(), min(maximum, 1024**3))
    record = session if _LINUX_SNAPSHOT_WORKER else asdict(session)
    return {
        "status": "ok",
        "session": {
            **record,
            "path": str(original),
            "split_origin": {"container_sha256": expected, "entry_path": name},
        },
    }


def _snapshot_selected_dex(request, settings):
    from .containers import dex_member_name, exact_dex_member, stable_archive, validate_budget

    parent = settings.validate_entry_input(request["path"])
    kind = parent.suffix.lower()[1:]
    if kind not in DEX_MEMBER_ARTIFACT_TYPES:
        raise ArchiveError(
            "dex_entry_not_applicable", "Select a DEX entry from an APK, JAR, AAR, AAB, or ZIP"
        )
    name = dex_member_name(request["dex_member_path"])
    expected = request["expected_sha256"]
    if not isinstance(expected, str) or len(expected) != 64:
        raise ArchiveError("invalid_artifact", "A valid parent artifact digest is required")
    maximum = settings.max_apk_bytes
    dex_maximum = min(maximum, 1024**3)
    budget = validate_budget(request["max_uncompressed_bytes"], settings)
    with (
        stable_archive(parent, maximum, preparation=True, expected_sha256=expected) as (
            archive,
            entries,
            _,
        ),
        exact_dex_member(
            archive, entries, kind, name, request.get("module"), dex_maximum, budget
        ) as (reader, info),
    ):
        if request.get("plan"):
            return {"status": "ok", "size_bytes": info.file_size}
        if info.file_size != request["reserved_input_bytes"]:
            raise ArchiveError("input_changed", "Selected DEX changed after reservation")

        target = Path(request["root"]) / "input" / "member.dex"
        target.parent.mkdir()
        digest = hashlib.sha256()
        with reader.open(info) as stream, target.open("xb") as output:
            for block in _snapshot_blocks(stream, info.file_size, 256 * 1024):
                output.write(block)
                digest.update(block)
    before = target.stat()
    if before.st_size != info.file_size:
        raise ArchiveError("invalid_artifact", "DEX entry does not match its listed ZIP size")
    child_hash = digest.hexdigest()
    original = f"{request['original_path']}!/{name}"
    session = inspect_snapshot(target, original, before, child_hash, dex_maximum)
    record = session if _LINUX_SNAPSHOT_WORKER else asdict(session)
    return {
        "status": "ok",
        "session": {
            **record,
            "dex_origin": {
                "container_sha256": expected,
                "entry_path": name,
                "entry_sha256": child_hash,
            },
        },
    }


def snapshot(request):
    if _LINUX_SNAPSHOT_WORKER:
        from .path_policy import PathPolicy

        # PathPolicy uses only the two values supplied by the request.
        settings = PathPolicy()
        settings.allowed_roots = tuple(Path(root) for root in request["allowed_roots"])
        settings.max_apk_bytes = request["max_input_bytes"]
    else:
        from .config import Settings

        settings = Settings(
            allowed_roots=tuple(Path(root) for root in request["allowed_roots"]),
            max_apk_bytes=request["max_input_bytes"],
        )
    if "split_path" in request:
        return _snapshot_split(request, settings)
    if "dex_member_path" in request:
        return _snapshot_selected_dex(request, settings)
    source = settings.validate_entry_input(request["path"])
    target = Path(request["root"]) / "input" / source.name
    target.parent.mkdir()
    with source.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > request["reserved_input_bytes"]:
            raise ArchiveError("input_changed", "Artifact changed before snapshot")
        digest = _reflink_snapshot(stream, target, before)
        if digest is None:
            cpus = _copy_cpu_count() if before.st_size >= PARALLEL_COPY_MIN_BYTES else None
            if cpus is not None and cpus > 1:
                digest = _copy_then_verify(stream, target, before)
            else:
                digest = _copy_snapshot(stream, target, before.st_size, inline_hash=cpus == 1)
                if digest != _digest(stream):
                    raise ArchiveError("input_changed", "Artifact changed during snapshot")
        with source.open("rb") as current:
            if any(
                _identity(before) != _identity(os.fstat(handle.fileno()))
                for handle in (stream, current)
            ):
                raise ArchiveError("input_changed", "Artifact replaced during snapshot")
    session = inspect_snapshot(target, source, before, digest, min(settings.max_apk_bytes, 1024**3))
    record = session if _LINUX_SNAPSHOT_WORKER else asdict(session)
    return {"status": "ok", "session": {**record, "path": str(source)}}


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        result = snapshot(request)
    except ArchiveError as exc:
        result = {"status": "error", "code": exc.code, "message": str(exc)}
    except Exception as exc:
        # Every legacy ZIP path imports zipfile before producing a BadZipFile.
        zip_error = getattr(sys.modules.get("zipfile"), "BadZipFile", ())
        if not isinstance(exc, (OSError, ValueError, RuntimeError)) and not isinstance(
            exc, zip_error
        ):
            raise
        result = {"status": "error", "code": "invalid_artifact", "message": str(exc)}
    encoded = json.dumps(result)
    if len(encoded.encode()) > min(request["max_output_bytes"], 256 * 1024):
        encoded = json.dumps(
            {
                "status": "error",
                "code": "response_limit",
                "message": "Artifact inventory exceeds the metadata budget",
            }
        )
    print(encoded)


if __name__ == "__main__":
    main()
