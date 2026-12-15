"""Compare class and member identities or attributes in immutable DEX revisions."""

import hashlib
import json
import sqlite3
import struct
from heapq import merge
from itertools import groupby
from operator import itemgetter

from .class_directory import decode_key, key
from .dex_dynamic_operands import DynamicOperands
from .native_dex import InvalidDex, dex_entries
from .revision_workspace import revision_workspace, workspace_error

VERSION = 1
INITIAL_VALUE_DOMAIN = b"droidasc:dex-static-initial-value:v1\0"
DEFAULT_SCALARS = {
    "Z": (0x1F, 1),
    "B": (0x00, 1),
    "S": (0x02, 2),
    "C": (0x03, 2),
    "I": (0x04, 4),
    "J": (0x06, 8),
    "F": (0x10, 4),
    "D": (0x11, 8),
}
DEFAULT_VALUES = {
    typ: hashlib.sha256(INITIAL_VALUE_DOMAIN + bytes((tag,)) + bytes(width)).hexdigest()
    for typ, (tag, width) in DEFAULT_SCALARS.items()
}
DEFAULT_NULL = hashlib.sha256(INITIAL_VALUE_DOMAIN + b"\x1e").hexdigest()
ATTRIBUTE_FIELDS = {
    "class": ("access_flags", "superclass", "interfaces", "annotations_sha256"),
    "field": ("access_flags", "annotations_sha256", "static_initial_value_sha256"),
    "method": ("access_flags", "annotations_sha256", "parameter_annotations_sha256"),
}


class DeclarationAttributes:
    def __init__(self, dex):
        self.dex = dex
        self.values = DynamicOperands(dex)

    def _annotations(self, offset):
        if not offset:
            return None
        dex = self.dex
        count = dex.u32(offset)
        if not count:
            return None
        dex.check(offset + 4, count * 4)
        digest = hashlib.sha256(b"droidasc:dex-annotation-set:v1\0")
        digest.update(struct.pack("<I", count))
        last_type = -1
        for index in range(count):
            item = dex.u32(offset + 4 + index * 4)
            if not item:
                raise InvalidDex("Missing DEX annotation item")
            dex.check(item, 1)
            visibility = dex.data[item]
            typ, _ = dex.leb(item + 1)
            if visibility > 2 or typ <= last_type:
                raise InvalidDex("Invalid DEX annotation visibility or order")
            last_type = typ
            digest.update(bytes((visibility,)))
            self.values.add_annotation(digest, item + 1)
        return digest.digest()

    def _parameter_annotations(self, offset, method_index):
        if not offset:
            return None
        dex = self.dex
        count = dex.u32(offset)
        dex.check(offset + 4, count * 4)
        proto = dex.u16(dex.item(4, method_index) + 2)
        parameters = dex.u32(dex.item(2, proto) + 8)
        if count > (dex.u32(parameters) if parameters else 0):
            raise InvalidDex("DEX parameter annotation index exceeds prototype")
        digest = hashlib.sha256(b"droidasc:dex-parameter-annotations:v1\0")
        found = False
        for index in range(count):
            annotations = self._annotations(dex.u32(offset + 4 + 4 * index))
            if annotations is not None:
                found = True
                digest.update(struct.pack("<I", index))
                digest.update(annotations)
        return digest.hexdigest() if found else None

    def _directory(self, offset, scope):
        if not offset:
            return 0, {}, {}, {}
        dex = self.dex
        dex.check(offset, 16)
        class_set = dex.u32(offset)
        groups = (
            ("field", 3, dex.u32(offset + 4)),
            ("method", 4, dex.u32(offset + 8)),
            ("method", 4, dex.u32(offset + 12)),
        )
        tables, position = [], offset + 16
        for kind, table, count in groups:
            end = position + 8 * count
            dex.check(position, end - position)
            values, last = {}, -1
            if scope in {"all", kind}:
                for row in range(position, end, 8):
                    index, target = dex.u32(row), dex.u32(row + 4)
                    dex.item(table, index)
                    if index <= last or not target:
                        raise InvalidDex("Invalid DEX annotation directory entry")
                    values[index], last = target, index
            tables.append(values)
            position = end
        return class_set, *tables

    def _initializers(self, cls, fields):
        dex = self.dex
        array = dex.u32(cls + 28)
        if not array:
            return {}
        count, position = dex.leb(array)
        class_data = dex.u32(cls + 24)
        static_count = dex.leb(class_data)[0] if class_data else 0
        if count > static_count or static_count > len(fields):
            raise InvalidDex("DEX static initializer exceeds static field list")
        nondefault = {}
        for index, _ in fields[:count]:
            typ = dex.type(dex.u16(dex.item(3, index) + 2))
            digest = hashlib.sha256(INITIAL_VALUE_DOMAIN)
            position = self.values.add_value(digest, position)
            hashed = digest.hexdigest()
            if hashed != DEFAULT_VALUES.get(typ, DEFAULT_NULL):
                nondefault[index] = hashed
        return nondefault

    def _annotation_hex(self, offset):
        digest = self._annotations(offset)
        return digest.hex() if digest is not None else None

    def rows(self, owner, cls, scope):
        dex = self.dex
        class_set, field_sets, method_sets, parameters = self._directory(dex.u32(cls + 20), scope)
        if scope in {"all", "class"}:
            parent = dex.u32(cls + 8)
            yield (
                "class",
                owner,
                {
                    "access_flags": dex.u32(cls + 4),
                    "superclass": dex.type(parent) if parent != 0xFFFFFFFF else None,
                    "interfaces": list(dex.types(dex.u32(cls + 12))),
                    "annotations_sha256": self._annotation_hex(class_set),
                },
            )
        if scope == "class":
            return
        fields, methods = dex.raw_members(cls)
        if scope in {"all", "field"}:
            initializers = self._initializers(cls, fields)
            for index, flags in fields:
                yield (
                    "field",
                    dex.field(index),
                    {
                        "access_flags": flags,
                        "annotations_sha256": self._annotation_hex(field_sets.pop(index, None)),
                        "static_initial_value_sha256": initializers.get(index),
                    },
                )
        if scope in {"all", "method"}:
            for index, flags, _ in methods:
                yield (
                    "method",
                    dex.method(index),
                    {
                        "access_flags": flags,
                        "annotations_sha256": self._annotation_hex(method_sets.pop(index, None)),
                        "parameter_annotations_sha256": self._parameter_annotations(
                            parameters.pop(index, None), index
                        ),
                    },
                )
        if field_sets or method_sets or parameters:
            raise InvalidDex("DEX annotation directory refers to undeclared members")


def changed_attributes(before, after):
    return [
        attribute.removesuffix("_sha256")
        for attribute, value in before.items()
        if value != after[attribute]
    ]


def _attribute_records(bundle, scope):
    for entry, dex in dex_entries(bundle):
        declarations = DeclarationAttributes(dex)
        for owner, cls in dex.classes(ordered=False):
            for kind, name, attributes in declarations.rows(owner, cls, scope):
                packed = tuple(attributes[field] for field in ATTRIBUTE_FIELDS[kind])
                yield key(name), kind, entry, json.dumps(packed, separators=(",", ":"))


def _identity_records(bundle, scope):
    for entry, dex in dex_entries(bundle):
        for owner, cls in dex.classes(ordered=False):
            if scope in ("all", "class"):
                yield key(owner), "class", entry, None
            if scope == "class":
                continue
            fields, methods = dex.raw_members(cls)
            if scope in ("all", "field"):
                for index, _ in fields:
                    yield key(dex.field(index)), "field", entry, None
            if scope in ("all", "method"):
                for index, _, _ in methods:
                    yield key(dex.method(index)), "method", entry, None


def compare_attributes(settings, workspace, old, new, query):
    return _compare(settings, workspace, old, new, query, attributes=True)


def compare_identities(settings, workspace, old, new, query):
    return _compare(settings, workspace, old, new, query, attributes=False)


def _compare(settings, workspace, old, new, query, *, attributes):
    records = _attribute_records if attributes else _identity_records
    try:
        with revision_workspace(settings, workspace, "droidasc-declarations-") as db:
            inventories = [("baseline", old)]
            if old != new:
                inventories.append(("candidate", new))
            for table, bundle in inventories:
                db.execute(
                    f"CREATE TABLE {table}(name BLOB PRIMARY KEY, kind TEXT, entry TEXT, "
                    "attributes TEXT) WITHOUT ROWID"
                )
                db.executemany(
                    f"INSERT INTO {table} VALUES(?,?,?,?)", records(bundle, query["kind"])
                )
            db.commit()
            left = db.execute("SELECT name,0,kind,entry,attributes FROM baseline ORDER BY name")
            right = db.execute(
                f"SELECT name,1,kind,entry,attributes FROM {inventories[-1][0]} ORDER BY name"
            )
            return _page(left, right, query, attributes=attributes)
    except sqlite3.IntegrityError:
        return workspace_error("duplicate_declaration")
    except (OSError, sqlite3.Error) as exc:
        if not attributes and getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
            return workspace_error("inventory_limit")
        return workspace_error("declaration_workspace_error")


def _page(old, new, query, *, attributes):
    merged = groupby(merge(old, new, key=itemgetter(0)), key=itemgetter(0))
    counts = {"added": 0, "removed": 0, "unchanged": 0}
    if attributes:
        counts["modified"] = 0
    items, total = [], 0
    offset, limit = query["offset"], query["limit"]
    for name, records in merged:
        sources = [None, None]
        for _, side, kind, entry, payload in records:
            sources[side] = (entry, payload, kind)
        before, after = sources
        if before is None:
            state = "added"
        elif after is None:
            state = "removed"
        else:
            state = "unchanged" if before[1] == after[1] else "modified"
        counts[state] += 1
        if state == "unchanged" or query["change"] not in {"all", state}:
            continue
        if offset <= total < offset + limit:
            kind = (before or after)[2]
            row = {
                "kind": kind,
                "descriptor": decode_key(name),
                "change": state,
                "old_dex_entry": before[0] if before else None,
                "new_dex_entry": after[0] if after else None,
            }
            if attributes:
                fields = ATTRIBUTE_FIELDS[kind]
                left, right = (
                    dict(zip(fields, json.loads(record[1]), strict=True)) if record else None
                    for record in sources
                )
                row.update(old_attributes=left, new_attributes=right)
                if state == "modified":
                    row["changed_components"] = changed_attributes(left, right)
            items.append(row)
        total += 1
    result = {
        "status": "ok",
        "items": items,
        "total": total,
        "counts": counts,
        "ordering": "full_descriptor_lexicographic",
        "scope": "class_and_member_identity_inventory_only",
        "behavior_comparison": "not_performed",
        "declaration_attributes_comparison": "not_performed",
    }
    if attributes:
        result.update(
            scope="class_and_member_declaration_attributes",
            declaration_attributes_comparison="performed",
            comparison="declaration_attributes",
            attribute_fingerprint_version=VERSION,
        )
    return result
