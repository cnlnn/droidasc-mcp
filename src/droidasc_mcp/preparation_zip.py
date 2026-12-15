"""Streaming code-entry inventory for preparation and artifact handles.

Member decompression, local-header matching and CRC checking stay in stdlib zipfile.
Only code/container ZipInfos are retained; every other name still participates in
the same safety, duplicate, inventory and next-local-header checks.
"""

from __future__ import annotations

import bisect
import stat
import struct
import zipfile
from itertools import pairwise
from zlib import crc32

from .archive_checks import MAX_ENTRIES, safe_name, validate_entry
from .archive_errors import ArchiveError

_HEADER = struct.Struct(zipfile.structCentralDir)
_EXTRA_HEADER = struct.Struct("<HH")
_KEEP = (".dex", ".class", ".jar", ".apk")
# Security fixes were backported at different patch versions. Detect capabilities,
# not Python minor versions; no zipfile module/class is monkeypatched.
_EXTRA_CRC = zipfile.ZipInfo._decodeExtra.__code__.co_argcount > 1
_ZIP64_LOCATION = "_ECD_LOCATION" in zipfile._EndRecData64.__code__.co_names
_MEMBER_BOUNDS = "_end_offset" in zipfile.ZipInfo.__slots__


def try_classic_apk_census(path):
    """Return counts for a dense classic APK directory, or defer without deciding validity."""
    try:
        with path.open("rb") as source:
            end = zipfile._EndRecData(source)
            if not end or end[zipfile._ECD_SIGNATURE] != zipfile.stringEndArchive:
                return None
            size, start = end[zipfile._ECD_SIZE], end[zipfile._ECD_OFFSET]
            count = end[zipfile._ECD_ENTRIES_TOTAL]
            # These bounds select an optimization, never the set of readable archives.
            if (
                not 128 * 1024 <= size <= 8 * 1024**2
                or not 1024 <= count <= MAX_ENTRIES
                or count >= 0xFFFF
                or count != end[zipfile._ECD_ENTRIES_THIS_DISK]
                or end[zipfile._ECD_DISK_NUMBER]
                or end[zipfile._ECD_DISK_START]
                or end[zipfile._ECD_COMMENT_SIZE]
                or start + size != end[zipfile._ECD_LOCATION]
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
            return census(data, start, count, MAX_ENTRIES, zipfile.MAX_EXTRACT_VERSION)
    except (ImportError, MemoryError, OSError, zipfile.BadZipFile):
        return None


def plain_extra(extra):
    """Check ignored timestamp fields; defer other extensions to ZipInfo."""
    position = 0
    while len(extra) - position >= _EXTRA_HEADER.size:
        kind, size = _EXTRA_HEADER.unpack_from(extra, position)
        if size + _EXTRA_HEADER.size > len(extra) - position:
            raise zipfile.BadZipFile(f"Corrupt extra field {kind:04x} (size={size})")
        if kind not in {0x000A, 0x5455}:
            return False
        position += size + _EXTRA_HEADER.size
    return True


class PreparationZipFile(zipfile.ZipFile):
    """Read-only preparation adapter; ``inventory`` includes omitted resource names.

    The isolated _RealGetContents override is the only custom directory path. Public
    ZipFile.open(ZipInfo) and ZipExtFile retain the standard member-reader behavior,
    with an overlap guard for Python patch releases predating that stdlib check.
    infolist/getinfo intentionally expose only the code/container members retained here.
    Resource operations must continue using a normal ZipFile.
    """

    def __init__(self, handle, *, retain_entries=()):
        self.inventory = {}
        self._member_bounds = {}
        self._retain_entries = retain_entries
        self.uncompressed_size = 0
        self.largest_dex_size = 0
        super().__init__(handle, "r")

    def open(self, name, mode="r", pwd=None, *, force_zip64=False):
        if not _MEMBER_BOUNDS and mode == "r" and self.fp is not None:
            info = name if isinstance(name, zipfile.ZipInfo) else self.getinfo(name)
            # Old stdlib readers lack both the ZipInfo slot and the overlap guard.
            # Check the wire payload extent without changing their CRC/decoder path.
            with self._lock:
                position = self.fp.tell()
                try:
                    self.fp.seek(info.header_offset)
                    raw = self.fp.read(zipfile.sizeFileHeader)
                finally:
                    self.fp.seek(position)
            if len(raw) != zipfile.sizeFileHeader:
                raise zipfile.BadZipFile("Truncated file header")
            header = struct.unpack(zipfile.structFileHeader, raw)
            payload = (
                info.header_offset
                + zipfile.sizeFileHeader
                + header[zipfile._FH_FILENAME_LENGTH]
                + header[zipfile._FH_EXTRA_FIELD_LENGTH]
            )
            if payload + info.compress_size > self._member_bounds[info.filename]:
                raise zipfile.BadZipFile("Overlapped entries (possible zip bomb)")
        return super().open(name, mode, pwd, force_zip64=force_zip64)

    def _RealGetContents(self):
        source = self.fp
        try:
            end = zipfile._EndRecData(source)
        except OSError as exc:
            raise zipfile.BadZipFile("File is not a zip file") from exc
        if not end:
            raise zipfile.BadZipFile("File is not a zip file")
        size = end[zipfile._ECD_SIZE]
        offset = end[zipfile._ECD_OFFSET]
        concat = end[zipfile._ECD_LOCATION] - size - offset
        if end[zipfile._ECD_SIGNATURE] == zipfile.stringEndArchive64 and not _ZIP64_LOCATION:
            concat -= zipfile.sizeEndCentDir64 + zipfile.sizeEndCentDir64Locator
        self._comment = end[zipfile._ECD_COMMENT]
        self.start_dir = offset + concat
        if self.start_dir < 0:
            raise zipfile.BadZipFile("Bad offset for central directory")
        source.seek(self.start_dir)
        consumed, local_offsets = 0, []
        while consumed < size:
            if len(self.inventory) >= MAX_ENTRIES:
                raise ArchiveError("entry_limit", "Archive has too many entries")
            if size - consumed < _HEADER.size:
                raise zipfile.BadZipFile("Truncated central directory")
            raw = source.read(_HEADER.size)
            if len(raw) != _HEADER.size:
                raise zipfile.BadZipFile("Truncated central directory")
            row = _HEADER.unpack(raw)
            if row[0] != zipfile.stringCentralDir:
                raise zipfile.BadZipFile("Bad magic number for central directory")
            name_size, extra_size, comment_size = row[12:15]
            variable_size = name_size + extra_size + comment_size
            consumed += _HEADER.size + variable_size
            if consumed > size:
                raise zipfile.BadZipFile("Central directory member exceeds directory bounds")
            raw = source.read(variable_size)
            if len(raw) != variable_size:
                raise zipfile.BadZipFile("Truncated central directory member")
            name = raw[:name_size]
            # Unflagged ASCII bytes have the same code points in CP437 and UTF-8.
            encoding = "utf-8" if row[5] & 0x800 or name.isascii() else "cp437"
            decoded_name = name.decode(encoding)
            if "\0" in decoded_name:
                raise ArchiveError("unsafe_entry", "Archive entry name contains a NUL byte")
            # ZipInfo normalizes backslashes on Windows; validate original wire names.
            safe_name(decoded_name)
            if row[3] > zipfile.MAX_EXTRACT_VERSION:
                raise NotImplementedError(f"zip file version {row[3] / 10:.1f}")
            extra = raw[name_size : name_size + extra_size]
            keep = decoded_name.lower().endswith(_KEEP) or decoded_name in self._retain_entries
            if not keep and plain_extra(extra):
                mode = stat.S_IFMT(row[17] >> 16)
                if mode not in {0, stat.S_IFREG, stat.S_IFDIR}:
                    raise ArchiveError("special_entry", "Archive contains a non-regular entry")
                filename, header_offset, info = decoded_name, row[18] + concat, None
            else:
                info = zipfile.ZipInfo(decoded_name)
                info.extra = extra
                info.comment = raw[name_size + extra_size :]
                info.header_offset = row[18]
                (
                    info.create_version,
                    info.create_system,
                    info.extract_version,
                    info.reserved,
                    info.flag_bits,
                    info.compress_type,
                    time,
                    date,
                    info.CRC,
                    info.compress_size,
                    info.file_size,
                ) = row[1:12]
                info.volume, info.internal_attr, info.external_attr = row[15:18]
                info._raw_time = time
                info.date_time = (
                    (date >> 9) + 1980,
                    (date >> 5) & 15,
                    date & 31,
                    time >> 11,
                    (time >> 5) & 63,
                    (time & 31) * 2,
                )
                if _EXTRA_CRC:
                    info._decodeExtra(crc32(name))
                else:
                    info._decodeExtra()
                validate_entry(info)
                info.header_offset += concat
                filename, header_offset = info.filename, info.header_offset
            if filename in self.inventory:
                raise ArchiveError("duplicate_entry", "Archive contains duplicate entry names")
            if not 0 <= header_offset < self.start_dir:
                raise zipfile.BadZipFile("Local header is outside member bounds")
            local_offsets.append(header_offset)
            self.inventory[filename] = info if keep else None
            self.uncompressed_size += info.file_size if info is not None else row[11]
            if filename.lower().endswith(".dex"):
                self.largest_dex_size = max(self.largest_dex_size, info.file_size)
            if keep:
                self.filelist.append(info)
                self.NameToInfo[filename] = info
        local_offsets.sort()
        if any(left == right for left, right in pairwise(local_offsets)):
            raise zipfile.BadZipFile("Overlapped local headers")
        for info in self.filelist:
            position = bisect.bisect_right(local_offsets, info.header_offset)
            bound = local_offsets[position] if position < len(local_offsets) else self.start_dir
            self._member_bounds[info.filename] = bound
            if _MEMBER_BOUNDS:
                info._end_offset = bound
