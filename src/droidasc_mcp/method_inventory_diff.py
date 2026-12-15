"""Compare whole-DEX method fingerprints with bounded temporary disk storage."""

import sqlite3
import struct
from heapq import merge
from itertools import groupby
from operator import itemgetter

from .class_directory import decode_key, key
from .dex_dynamic_operands import DynamicOperands
from .instruction_diff import VERSION, changed_components, fingerprint
from .native_dex import dex_entries
from .revision_workspace import revision_workspace, workspace_error

_HEADER = struct.Struct("<IIH")


def _pack(body):
    if not body["has_code"]:
        return b""
    return (
        _HEADER.pack(body["code_units"], body["unresolved_operands"], body["try_regions"])
        + bytes.fromhex(body["sha256"])
        + bytes.fromhex(body["exception_table_sha256"] or "")
    )


def _unpack(payload):
    units, unresolved, regions = _HEADER.unpack_from(payload) if payload else (0, 0, 0)
    start, end = _HEADER.size, _HEADER.size + 32
    return {
        "has_code": bool(payload),
        "sha256": payload[start:end].hex() if payload else None,
        "code_units": units,
        "unresolved_operands": unresolved,
        "exception_table_sha256": payload[end:].hex() or None,
        "try_regions": regions,
    }


def _records(bundle, entries):
    for entry_id, (entry, dex) in enumerate(dex_entries(bundle)):
        entries.append(entry)
        dynamic = DynamicOperands(dex)
        for _, cls in dex.classes(ordered=False):
            _, methods = dex.raw_members(cls)
            for index, _, code in methods:
                yield key(dex.method(index)), entry_id, _pack(fingerprint(dex, code, dynamic))


def _load(db, table, bundle):
    entries = []
    db.execute(
        f"CREATE TABLE {table}(name BLOB PRIMARY KEY, entry INTEGER NOT NULL, "
        "body BLOB NOT NULL) WITHOUT ROWID"
    )
    db.executemany(f"INSERT INTO {table} VALUES(?,?,?)", _records(bundle, entries))
    return entries


def compare(settings, workspace, old, new, query):
    try:
        with revision_workspace(settings, workspace, "droidasc-methods-") as db:
            baseline = _load(db, "baseline", old)
            # The same immutable prepared bundle only needs one complete scan.
            candidate_table = "baseline" if old == new else "candidate"
            candidate = baseline if old == new else _load(db, "candidate", new)
            db.commit()
            left = db.execute("SELECT name,0,entry,body FROM baseline ORDER BY name")
            right = db.execute(f"SELECT name,1,entry,body FROM {candidate_table} ORDER BY name")
            return _page(left, right, baseline, candidate, query)
    except sqlite3.IntegrityError:
        return workspace_error("duplicate_declaration")
    except (OSError, sqlite3.Error):
        return workspace_error("method_workspace_error")


def _page(left, right, baseline, candidate, query):
    merged = groupby(merge(left, right, key=itemgetter(0)), key=itemgetter(0))
    counts = {"added": 0, "removed": 0, "unchanged": 0, "modified": 0, "indeterminate": 0}
    items, total = [], 0
    offset, limit = query["offset"], query["limit"]
    for name, records in merged:
        sides = [None, None]
        for _, side, entry, payload in records:
            sides[side] = (entry, payload)
        before, after = sides
        differences = []
        if before is None:
            state = "added"
        elif after is None:
            state = "removed"
        else:
            old_body, new_body = before[1], after[1]
            state = "unchanged"
            if old_body != new_body:
                differences = changed_components(_unpack(old_body), _unpack(new_body))
            if differences:
                state = "modified"
            elif (old_body and _HEADER.unpack_from(old_body)[1]) or (
                new_body and _HEADER.unpack_from(new_body)[1]
            ):
                state = "indeterminate"
        counts[state] += 1
        if state == "unchanged" or query["change"] not in {"all", state}:
            continue
        if offset <= total < offset + limit:
            item = {
                "kind": "method",
                "descriptor": decode_key(name),
                "change": state,
                "old_dex_entry": baseline[before[0]] if before else None,
                "new_dex_entry": candidate[after[0]] if after else None,
                "old_instructions": _unpack(before[1]) if before else None,
                "new_instructions": _unpack(after[1]) if after else None,
            }
            if differences:
                item["changed_components"] = differences
            items.append(item)
        total += 1
    return {
        "status": "ok",
        "items": items,
        "total": total,
        "counts": counts,
        "ordering": "full_descriptor_lexicographic",
        "scope": "method_instructions_and_exception_tables",
        "behavior_comparison": "not_performed",
        "declaration_attributes_comparison": "not_performed",
        "comparison": "method_instructions",
        "instruction_fingerprint_version": VERSION,
    }
