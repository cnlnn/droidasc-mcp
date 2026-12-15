"""Bind a worker's read to one immutable artifact snapshot."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path

from .archive_checks import file_digest, file_identity
from .archive_errors import ArchiveError
from .worker_runtime import WorkerSettings


@contextmanager
def checked_snapshot(item, request):
    path = Path(item["snapshot_path"])
    root = path.parent.resolve()
    settings = WorkerSettings({**request, "allowed_roots": [str(root)]})
    path = root / path.name
    try:
        if settings.validate_entry_input(str(path)) != path:
            raise ValueError("Artifact snapshot no longer names a private file")
        stream = path.open("rb")
    except (ValueError, OSError) as exc:
        raise ArchiveError("input_changed", "Artifact snapshot is unavailable") from exc
    with stream:
        before = os.fstat(stream.fileno())
        digest = item["expected_sha256"]
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_size != item["expected_size"]
            or before.st_size > settings.max_apk_bytes
            or file_digest(stream) != digest
        ):
            raise ArchiveError("input_changed", "Artifact snapshot no longer matches its handle")
        stream.seek(0)
        try:
            yield stream, before.st_size
        finally:
            original = file_identity(before)
            try:
                with path.open("rb") as current:
                    unchanged = (
                        original == file_identity(os.fstat(current.fileno()))
                        and original == file_identity(os.fstat(stream.fileno()))
                        and digest == file_digest(stream)
                    )
                    with path.open("rb") as final:
                        unchanged = unchanged and all(
                            original == file_identity(os.fstat(handle.fileno()))
                            for handle in (stream, current, final)
                        )
            except OSError:
                unchanged = False
            if not unchanged:
                raise ArchiveError("input_changed", "Artifact snapshot changed during analysis")
