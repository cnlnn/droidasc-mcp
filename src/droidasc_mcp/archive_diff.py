"""Compare the uncompressed bytes at matching physical ZIP entry paths."""

import hashlib
import json
import sys
import zipfile
import zlib
from contextlib import ExitStack
from pathlib import Path

from .archive_checks import DEFAULT_ARCHIVE_RESPONSE_BYTES, archive_entries
from .archive_errors import ArchiveError
from .reference_page import reference_page
from .snapshot_evidence import checked_snapshot
from .worker_errors import page_bounds, response_limit

_CHANGES = ("added", "removed", "modified", "repacked")


def _scope(archive, prefix, budget):
    entries = {
        path: info
        for path, info in archive_entries(archive).items()
        if path.startswith(prefix) and not info.is_dir()
    }
    size = sum(info.file_size for info in entries.values())
    if size > budget:
        raise ArchiveError(
            "archive_diff_limit",
            "Matched entries exceed a handle's expansion budget; use a narrower prefix",
        )
    return entries, size


def _evidence(archive, info):
    if info is None:
        return None
    if info.flag_bits & 1:
        raise ArchiveError("encrypted_entry", "Selected archive entries must not be encrypted")
    digest, size = hashlib.sha256(), 0
    with archive.open(info) as stream:
        for block in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(block)
            size += len(block)
    if size != info.file_size:
        raise ArchiveError("invalid_archive", "Archive member does not match its declared size")
    return {
        "sha256": digest.hexdigest(),
        "size_bytes": size,
        "compressed_size_bytes": info.compress_size,
        "compression_method": info.compress_type,
    }


def _change(left, right):
    if left is None:
        return "added"
    if right is None:
        return "removed"
    if left["sha256"] != right["sha256"]:
        return "modified"
    if left != right:
        return "repacked"
    return "unchanged"


def _compare(left, right, archives, scopes, *, prefix, change, offset, limit):
    old, new = (scope[0] for scope in scopes)
    counts = dict.fromkeys((*_CHANGES, "unchanged"), 0)
    total, items = 0, []
    for path in sorted(old.keys() | new.keys()):
        before = _evidence(archives[0], old.get(path))
        after = before if archives[0] is archives[1] else _evidence(archives[1], new.get(path))
        kind = _change(before, after)
        counts[kind] += 1
        if kind == "unchanged" or change not in ("all", kind):
            continue
        if offset <= total < offset + limit:
            items.append({"path": path, "change": kind, "left": before, "right": after})
        total += 1
    end = offset + len(items)
    return {
        "status": "ok",
        "comparison": "archive_entry_content",
        "scope": "physical_archive_files",
        "prefix": prefix,
        "change": change,
        "order": "path",
        "crc_verified": True,
        "left_analysis_id": left["analysis_id"],
        "right_analysis_id": right["analysis_id"],
        "left_sha256": left["expected_sha256"],
        "right_sha256": right["expected_sha256"],
        "left_artifact_path": left["original_path"],
        "right_artifact_path": right["original_path"],
        "left_uncompressed_bytes": scopes[0][1],
        "right_uncompressed_bytes": scopes[1][1],
        "counts": counts,
        "offset": offset,
        "limit": limit,
        "total": total,
        "items": items,
        "has_more": end < total,
        "next_offset": end if end < total else None,
    }


def analyze(request):
    query = request["query"]
    left, right = request["artifacts"]
    try:
        offset, limit = page_bounds(query["offset"], query["limit"], request["max_page_size"])
        prefix, change = query.get("prefix", ""), query.get("change", "all")
        if not isinstance(prefix, str) or change not in ("all", *_CHANGES):
            raise ValueError("Invalid archive diff prefix or change filter")
        with ExitStack() as stack:
            archives, scopes = [], []
            for item in (left,) if left == right else (left, right):
                stream, _ = stack.enter_context(checked_snapshot(item, request))
                archive = stack.enter_context(zipfile.ZipFile(stream))
                archives.append(archive)
                scopes.append(_scope(archive, prefix, item["preparation_budget"]))
            result = _compare(
                left,
                right,
                (archives[0], archives[-1]),
                (scopes[0], scopes[-1]),
                prefix=prefix,
                change=change,
                offset=offset,
                limit=limit,
            )
        return reference_page(result, request["max_output_bytes"])
    except ArchiveError as exc:
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error):
        return {
            "status": "error",
            "code": "invalid_archive",
            "message": "An archive or selected member could not be fully decoded and CRC checked",
        }
    except ValueError as exc:
        return {"status": "error", "code": "invalid_query", "message": str(exc)}


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    encoded = json.dumps(analyze(request)).encode("ascii")
    if len(encoded) + 1 > min(DEFAULT_ARCHIVE_RESPONSE_BYTES, request["max_output_bytes"]):
        encoded = json.dumps(response_limit()).encode("ascii")
    sys.stdout.buffer.write(encoded + b"\n")


if __name__ == "__main__":
    main()
