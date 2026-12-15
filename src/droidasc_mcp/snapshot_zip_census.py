"""Best-effort snapshot census before importing the legacy ZIP reader."""

import os
import struct
import sys
from importlib.machinery import BuiltinImporter, FrozenImporter, PathFinder, SourceFileLoader

_EOCD = struct.Struct("<4s4H2IH")
_ZIP64_LOCATOR_BYTES = 20
_MAX_DIRECTORY_BYTES = 8 * 1024**2
_MIN_ENTRIES = 512


def can_try_unloaded_classic_apk_census():
    if (
        sys.implementation.name != "cpython"
        or sys.meta_path != [BuiltinImporter, FrozenImporter, PathFinder]
        or any(name in sys.modules for name in ("zipfile", "sitecustomize", "usercustomize"))
    ):
        return False
    try:
        from .native_snapshot_site import can_skip_python_site

        # Site has already run. Reuse its environment check to leave startup
        # hooks and custom ZIP module behavior on the existing Python path.
        if not can_skip_python_site(os.environ):
            return False
        spec = PathFinder.find_spec("zipfile")
        stdlib = os.path.dirname(os.__file__)
        return (
            spec is not None
            and type(spec.loader) is SourceFileLoader
            and spec.origin
            in (os.path.join(stdlib, "zipfile.py"), os.path.join(stdlib, "zipfile", "__init__.py"))
        )
    except (ImportError, MemoryError, OSError, ValueError):
        return False


def try_unloaded_classic_apk_census(path):
    """Return checked inventory, or let the original reader decide validity."""
    from .archive_checks import MAX_ENTRIES

    try:
        with path.open("rb") as source:
            start_tail = source.seek(-(_EOCD.size + _ZIP64_LOCATOR_BYTES), os.SEEK_END)
            tail = source.read(_EOCD.size + _ZIP64_LOCATOR_BYTES)
            if len(tail) != _EOCD.size + _ZIP64_LOCATOR_BYTES or tail.startswith(b"PK\x06\x07"):
                return None
            sig, disk, directory_disk, here, count, size, start, comment = _EOCD.unpack_from(
                tail, _ZIP64_LOCATOR_BYTES
            )
            if (
                sig != b"PK\x05\x06"
                or disk
                or directory_disk
                or comment
                or not _MIN_ENTRIES <= count < min(0xFFFF, MAX_ENTRIES + 1)
                or here != count
                or not count * 46 <= size <= _MAX_DIRECTORY_BYTES
                or not 0 < start < 0xFFFFFFFF
                or start + size != start_tail + _ZIP64_LOCATOR_BYTES
            ):
                return None
            from . import _dexscan

            census = getattr(_dexscan, "classic_zip_census", None)
            if census is None:
                return None
            source.seek(start)
            data = source.read(size)
            if len(data) != size:
                return None
            # Only version 2.0 or lower (stored/deflated), below all supported
            # stdlib extract-version ceilings. The compiled parser checks rows.
            return census(data, start, count, MAX_ENTRIES, 20)
    except (ImportError, MemoryError, OSError):
        return None
