"""Supervised class inventory and comparison from private artifact snapshots."""

import hashlib
import json
import os
import sqlite3
import stat
import sys
import zipfile
import zlib
from contextlib import ExitStack, contextmanager
from heapq import merge
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from .archive_checks import MAX_ENTRIES, file_identity
from .archive_errors import ArchiveError
from .containers import capabilities, jvm_member_name, jvm_release_rows, matches_class_name
from .dex_container import logical_offsets
from .dex_views import resolve_view
from .dex_worker import (
    DexInputError,
    validate_standard_dex_header,
    verify_standard_dex_integrity,
)
from .jvm_release import JAR_MANIFEST
from .native_dex import Dex, InvalidDex
from .preparation_zip import PreparationZipFile
from .reference_page import reference_page
from .revision_workspace import revision_workspace
from .snapshot_evidence import checked_snapshot
from .worker_errors import page_bounds, response_limit
from .worker_runtime import WorkerSettings


def _split_snapshot_changed():
    return ArchiveError("input_changed", "Prepared split DEX no longer matches its handle")


@contextmanager
def _inventory_input(item, request):
    if "prepared_path" not in item:
        with checked_snapshot(item, request) as source:
            yield source
        return
    path = Path(item["prepared_path"])
    path = path.parent.resolve() / path.name
    try:
        if not path.is_file() or path.resolve() != path:
            raise _split_snapshot_changed()
        stream = path.open("rb")
    except OSError as exc:
        raise _split_snapshot_changed() from exc
    with stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise _split_snapshot_changed()
        try:
            yield stream, before.st_size
        finally:
            original = file_identity(before)
            try:
                unchanged = (
                    file_identity(os.fstat(stream.fileno())) == original
                    and path.resolve() == path
                    and file_identity(path.stat()) == original
                )
            except OSError:
                unchanged = False
            if not unchanged:
                raise _split_snapshot_changed()


def _iter_prepared_splits(item, stream):
    expected = {row["dex_entry"]: row for row in item["prepared_sources"]}
    try:
        with zipfile.ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members) != len(expected) or {m.filename for m in members} != expected.keys():
                raise _split_snapshot_changed()
            by_backing = {}
            for member in members:
                source = expected[member.filename]
                backing, offset = resolve_view(archive, member)
                if (
                    backing.filename != source.get("snapshot_entry", member.filename)
                    or backing.file_size != source["size_bytes"]
                    or offset != source.get("logical_header_offset", 0)
                ):
                    raise _split_snapshot_changed()
                by_backing.setdefault(backing, []).append((source, offset))
            # A DEX 041 backing can supply several logical class inventories.
            for backing, views in by_backing.items():
                data = archive.read(backing)
                digest = hashlib.sha256(data).hexdigest()
                for source, offset in views:
                    if digest != source["sha256"]:
                        raise _split_snapshot_changed()
                    dex = Dex(data, header_offset=offset)
                    try:
                        classes = dex.classes(ordered=False)
                        if len(classes) != source["class_count"]:
                            raise _split_snapshot_changed()
                        for name, _ in classes:
                            yield (
                                (
                                    name,
                                    "dex_class",
                                    source["container_entry"],
                                    source.get("logical_header_offset", -1),
                                ),
                                None,
                            )
                    finally:
                        dex.close()
    except (zipfile.BadZipFile, InvalidDex, NotImplementedError, RuntimeError) as exc:
        raise _split_snapshot_changed() from exc


def _iter_dex(reader, path, size, remaining):
    data = reader.read(size + 1)
    if len(data) != size:
        raise DexInputError("size_mismatch", "DEX size differs from its declaration")
    if data[:8] == b"dex\n041\0":
        offsets = logical_offsets(data, integrity=True)
    else:
        header = data[:112]
        validate_standard_dex_header(header, size, path)
        with memoryview(data) as view:
            verify_standard_dex_integrity(
                header, hashlib.sha1(view[32:]).digest(), zlib.adler32(view[12:])
            )
        offsets = [None]
    if len(offsets) > remaining:
        raise DexInputError("dex_count_limit", "Too many selected logical DEX files")
    for offset in offsets:
        dex = Dex(data, header_offset=offset or 0)
        try:
            classes = dex.classes(ordered=False)
            if len(classes) != dex.tables[5][0]:
                raise DexInputError("class_count_mismatch", "Class count differs from DEX header")
            for name, _ in classes:
                yield (name, "dex_class", path, -1 if offset is None else offset), None
        finally:
            dex.close()
    return len(offsets)


def _iter_classes(item, stream, size, selection):
    if "prepared_path" in item:
        selection["selected_splits"] = item["selected_splits"]
        yield from _iter_prepared_splits(item, stream)
        return
    path = Path(item["original_path"])
    artifact_kind = path.suffix.lower()[1:]
    if artifact_kind == "dex":
        entry = path.name
        if (origin := item.get("dex_origin")) is not None:
            selection["dex_origin"] = origin
            entry = origin["entry_path"]
        yield from _iter_dex(stream, entry, size, MAX_ENTRIES)
        return
    with PreparationZipFile(
        stream, retain_entries=(JAR_MANIFEST,) if artifact_kind == "jar" else ()
    ) as archive:
        budget = item["preparation_budget"]
        metadata, rows, nested, active, selected, used = capabilities(
            archive,
            archive.inventory,
            artifact_kind,
            item["module"],
            budget,
            preparation=True,
            retain_nested=(JAR_MANIFEST,),
            include_embedded_dex=item.get("include_embedded_dex", False),
        )
        with nested:
            if "selected_modules" in metadata:
                selection["selected_modules"] = metadata["selected_modules"]
                if item.get("include_embedded_dex") is True:
                    selection["include_embedded_dex"] = True
            if used + sum(active[name][1].file_size for name in selected) > budget:
                raise ArchiveError(
                    "container_limit", "Nested and DEX bytes exceed expansion budget"
                )
            archive.inventory.clear()
            for row in jvm_release_rows(rows, active, archive, artifact_kind):
                if row["kind"] == "jvm_class":
                    yield (
                        (
                            row["class_name"],
                            "jvm_class",
                            row["path"],
                            row.get("jvm_release", -1),
                        ),
                        row["size_bytes"],
                    )
            remaining = MAX_ENTRIES
            for name in selected:
                source, info = active[name]
                if info.flag_bits & 1:
                    raise ArchiveError(
                        "invalid_entry", "DEX entry must be an unencrypted regular file"
                    )
                with source.open(info) as reader:
                    remaining -= yield from _iter_dex(reader, name, info.file_size, remaining)


def _origin(key):
    _, kind, path, variant = key
    row = {"path": path.decode("utf-8", "surrogatepass")}
    if variant >= 0:
        row["jvm_release" if kind == "jvm_class" else "logical_header_offset"] = variant
    return row


def _row(key, size):
    name, kind, _, _ = key
    row = {"kind": kind, "class_name": name.decode("utf-8", "surrogatepass"), **_origin(key)}
    if size is not None:
        row["size_bytes"] = size
    return row


def _records(source, query, selection):
    sensitive = query.get("case_sensitive", False)
    needle = query.get("value") or ""
    if not sensitive:
        needle = needle.lower()
    prefix = query.get("prefix") or ""
    prefix_case_sensitive = query.get("prefix_case_sensitive", True)
    if not prefix_case_sensitive:
        prefix = prefix.lower()

    def matches(name):
        return matches_class_name(
            name, needle, prefix, sensitive, prefix_case_sensitive=prefix_case_sensitive
        )

    for (name, kind, path, variant), size_bytes in _iter_classes(*source, selection):
        if not matches(name):
            if kind != "jvm_class" or variant < 0:
                continue
            if not matches(jvm_member_name(path)):
                continue
        # Byte order preserves the existing Python code-point order, including lone surrogates.
        yield (
            name.encode("utf-8", "surrogatepass"),
            kind,
            path.encode("utf-8", "surrogatepass"),
            variant,
            size_bytes,
        )


def _collect(db, table, source, query):
    selection = {}
    db.execute(
        f"CREATE TABLE {table}(name BLOB, kind TEXT, path BLOB, variant INTEGER, size INTEGER, "
        "PRIMARY KEY(name,kind,path,variant)) WITHOUT ROWID"
    )
    db.executemany(
        f"INSERT INTO {table} VALUES(?,?,?,?,?) "
        "ON CONFLICT(name,kind,path,variant) DO UPDATE SET size=excluded.size",
        _records(source, query, selection),
    )
    return selection


def _ordered(db, table, window=None):
    sql = f"SELECT name,kind,path,variant,size FROM {table} ORDER BY name,kind,path,variant"
    return db.execute(sql) if window is None else db.execute(sql + " LIMIT ? OFFSET ?", window)


def _paired(left, right, raw_pair):
    def keyed(side, rows):
        for name, kind, path, variant, size in rows:
            origin = (name, kind, path, variant)
            key = (name, kind, b"", variant) if raw_pair else origin
            yield key, side, origin, size

    for key, rows in groupby(
        merge(keyed(0, left), keyed(1, right), key=itemgetter(0)), itemgetter(0)
    ):
        pair = [None, None]
        for _, side, origin, size in rows:
            pair[side] = (origin, size)
        yield key[:2], pair[0], pair[1]


def _page_fields(total, items, offset, limit):
    more = offset + len(items) < total
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": more,
        "next_offset": offset + len(items) if more else None,
    }


def _identity_diff(pairs, offset, limit):
    counts = {"added": 0, "removed": 0, "common": 0}
    items, total, origin_changes = [], 0, 0
    for (name, kind), origins in groupby(pairs, key=itemgetter(0)):
        before = after = removed = added = 0
        removed_origin = added_origin = None
        for _, left, right in origins:
            before += left is not None
            after += right is not None
            if right is None:
                removed += 1
                removed_origin = left[0]
            elif left is None:
                added += 1
                added_origin = right[0]
        if not before:
            change = "added"
        elif not after:
            change = "removed"
        else:
            counts["common"] += 1
            if not (removed or added):
                continue
            origin_changes += 1
            change = "moved" if before == after == 1 else "origins_changed"
        if change in ("added", "removed"):
            counts[change] += 1
        if offset <= total < offset + limit:
            item = {
                "kind": kind,
                "class_name": name.decode("utf-8", "surrogatepass"),
                "change": change,
                "left_origin_count": before,
                "right_origin_count": after,
                "added_origin_count": added,
                "removed_origin_count": removed,
            }
            if before == 1 and removed:
                item["left_origin"] = _origin(removed_origin)
            if after == 1 and added:
                item["right_origin"] = _origin(added_origin)
            items.append(item)
        total += 1
    return {
        "comparison": "class_descriptor_identities_by_kind",
        "behavior_comparison": "not_performed",
        "counts": counts,
        "origin_changed_count": origin_changes,
        **_page_fields(total, items, offset, limit),
    }


def _origin_diff(pairs, offset, limit):
    counts = {"added": 0, "removed": 0, "common": 0}
    items, total = [], 0
    for _, left, right in pairs:
        if left is not None and right is not None:
            counts["common"] += 1
            continue
        change = "added" if left is None else "removed"
        counts[change] += 1
        if offset <= total < offset + limit:
            items.append({**_row(*(left or right)), "change": change})
        total += 1
    return {
        "comparison": "class_origin_identities_only",
        "behavior_comparison": "not_performed",
        "counts": counts,
        **_page_fields(total, items, offset, limit),
    }


def _diff(left, right, inventories, selections, offset, limit, view):
    left_selection, right_selection = selections
    left_path, right_path = Path(left["original_path"]), Path(right["original_path"])
    # Two standalone files are each the only origin. Their external filenames
    # are display provenance, not archive-member moves.
    raw_pair = (
        left_path.suffix.lower() == right_path.suffix.lower() == ".dex"
        and "dex_origin" not in left
        and "dex_origin" not in right
    )
    pairs = _paired(*inventories, raw_pair)
    provenance = {
        "status": "ok",
        "left_analysis_id": left["analysis_id"],
        "right_analysis_id": right["analysis_id"],
        "left_sha256": left["expected_sha256"],
        "right_sha256": right["expected_sha256"],
        "left_artifact_path": left["original_path"] if "dex_origin" in left else str(left_path),
        "right_artifact_path": right["original_path"] if "dex_origin" in right else str(right_path),
        **{"left_" + key: value for key, value in left_selection.items()},
        **{"right_" + key: value for key, value in right_selection.items()},
    }
    if view == "identities":
        return {**provenance, **_identity_diff(pairs, offset, limit)}
    if view != "origins":
        raise ValueError("Unknown class comparison view")
    return {**provenance, **_origin_diff(pairs, offset, limit)}


def analyze(request, workspace=None):
    query, artifacts = request["query"], request["artifacts"]
    try:
        offset, limit = page_bounds(query["offset"], query["limit"], request["max_page_size"])
        with ExitStack() as stack:
            same = len(artifacts) == 2 and artifacts[0] == artifacts[1]
            inputs = artifacts[:1] if same else artifacts
            sources = [
                (item, *stack.enter_context(_inventory_input(item, request))) for item in inputs
            ]
            settings = WorkerSettings({**request, "allowed_roots": []})
            db = stack.enter_context(revision_workspace(settings, workspace, "inventory-"))
            tables = ("baseline", "candidate")[: len(sources)]
            selections = [
                _collect(db, table, source, query)
                for table, source in zip(tables, sources, strict=True)
            ]
            db.commit()
            if len(artifacts) == 2:
                result = _diff(
                    *artifacts,
                    (_ordered(db, tables[0]), _ordered(db, tables[-1])),
                    (selections[0], selections[-1]),
                    offset,
                    limit,
                    query.get("view", "origins"),
                )
            else:
                (total,) = db.execute("SELECT COUNT(*) FROM baseline").fetchone()
                rows = (
                    [_row(row[:4], row[4]) for row in _ordered(db, "baseline", (limit, offset))]
                    if offset < total
                    else []
                )
                result = {
                    "status": "ok",
                    "analysis_id": inputs[0]["analysis_id"],
                    "artifact_path": inputs[0]["original_path"],
                    "artifact_sha256": inputs[0]["expected_sha256"],
                    "class_scope": "all",
                    "jvm_decompilation": False,
                    **selections[0],
                    **_page_fields(total, rows, offset, limit),
                }
        return reference_page(result, request["max_output_bytes"])
    except sqlite3.Error as exc:
        if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            return {
                "status": "error",
                "code": "inventory_limit",
                "message": "Class inventory exceeds disk budget",
            }
        return {
            "status": "error",
            "code": "inventory_error",
            "message": "Class inventory workspace unavailable",
        }
    except (ArchiveError, DexInputError) as exc:
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except InvalidDex as exc:
        return {"status": "error", "code": "invalid_dex", "message": str(exc)}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, zlib.error) as exc:
        return {"status": "error", "code": "invalid_archive", "message": str(exc)}
    except ValueError as exc:
        return {"status": "error", "code": "invalid_query", "message": str(exc)}


def main():
    request_path = Path(sys.argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    encoded = json.dumps(analyze(request, request_path.parent))
    if len(encoded.encode()) + 1 > min(256 * 1024, request["max_output_bytes"]):
        encoded = json.dumps(response_limit())
    print(encoded)


if __name__ == "__main__":
    main()
