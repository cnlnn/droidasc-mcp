"""Checks shared by snapshot and archive workers, without decoder dependencies."""

import hashlib
import re
import stat

from .archive_errors import ArchiveError
from .response_limits import DEFAULT_RESPONSE_BYTES

MAX_ENTRIES = 100_000
DEFAULT_ARCHIVE_RESPONSE_BYTES = DEFAULT_RESPONSE_BYTES
MAX_COMPACT_XML_RESPONSE_BYTES = 1024**2
MAX_ARCHIVE_LIST_RESPONSE_BYTES = 1024**2
DEFAULT_ARCHIVE_RESOURCE_BYTES = 128 * 1024
MAX_ARCHIVE_RESOURCE_BYTES = 1024**2
MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES = 2 * 1024**2
_UNSAFE_PATH_CHARACTER = re.compile(r"[\x00-\x1f\\]")
_ASCII_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def large_resource_page(query, *, source_bound):
    requested = query.get("max_bytes")
    return (
        source_bound
        and query.get("operation") == "read_entry"
        and type(requested) is int
        and DEFAULT_ARCHIVE_RESOURCE_BYTES < requested <= MAX_ARCHIVE_RESOURCE_BYTES
    )


def archive_response_cap(query, *, source_bound):
    if large_resource_page(query, source_bound=source_bound):
        return MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES
    requested = query.get("response_byte_limit")
    if not source_bound or type(requested) is not int or requested < DEFAULT_ARCHIVE_RESPONSE_BYTES:
        return DEFAULT_ARCHIVE_RESPONSE_BYTES
    operation = query.get("operation")
    if operation == "manifest_xml" and query.get("manifest_complete") is True:
        return requested
    if (
        operation == "manifest_summary"
        and query.get("view") == "combined"
        and query.get("compact_xml") is not True
    ):
        return requested
    if operation == "list_entries" and requested <= MAX_ARCHIVE_LIST_RESPONSE_BYTES:
        return requested
    offset = query.get("offset", 0)
    if (
        operation == "manifest_summary"
        and query.get("view") == "compact"
        and query.get("compact_xml") is True
        and type(offset) is int
        and offset == 0
        and requested <= MAX_COMPACT_XML_RESPONSE_BYTES
    ):
        return requested
    return DEFAULT_ARCHIVE_RESPONSE_BYTES


def safe_name(name):
    parts = name.removesuffix("/").split("/")
    if (
        not name
        or _UNSAFE_PATH_CHARACTER.search(name)
        or "" in parts
        or "." in parts
        or ".." in parts
        or (name[1:2] == ":" and name[0] in _ASCII_LETTERS)
    ):
        raise ArchiveError("unsafe_entry", "Archive entry is not a safe relative ZIP path")
    return name


def validate_entry(info):
    safe_name(info.filename)
    if info.orig_filename != info.filename:
        raise ArchiveError("unsafe_entry", "Archive entry name contains a NUL byte")
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode not in {0, stat.S_IFREG, stat.S_IFDIR}:
        raise ArchiveError("special_entry", "Archive contains a non-regular entry")


def archive_entries(archive, *, max_entries=MAX_ENTRIES):
    infos = archive.infolist()
    if len(infos) > max_entries:
        raise ArchiveError("entry_limit", "Archive has too many entries")
    entries = {}
    for info in infos:
        validate_entry(info)
        if info.filename in entries:
            raise ArchiveError("duplicate_entry", "Archive contains duplicate entry names")
        entries[info.filename] = info
    return entries


def file_digest(handle):
    handle.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(256 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
