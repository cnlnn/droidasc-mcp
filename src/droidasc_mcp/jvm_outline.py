"""Read physical ClassFile declarations, without loading or verifying JVM code."""

import json
import struct

from .archive_errors import ArchiveError

_CP_WIDTHS = {
    3: 4,
    4: 4,
    5: 8,
    6: 8,
    7: 2,
    8: 2,
    9: 4,
    10: 4,
    11: 4,
    12: 4,
    15: 3,
    16: 2,
    17: 4,
    18: 4,
    19: 2,
    20: 2,
}
_CLASS_TABLES = {"NestMembers": "nest_members", "PermittedSubclasses": "permitted_subclasses"}
SECTIONS = frozenset(
    {"all", "interfaces", "fields", "methods", "record_components", *_CLASS_TABLES.values()}
)


def _invalid(message):
    return ArchiveError("invalid_jvm_class", message)


class _Reader:
    def __init__(self, data, offset=0):
        self.data = memoryview(data)
        self.offset = offset

    def take(self, size):
        start = self.offset
        self.offset += size
        if self.offset > len(self.data):
            raise _invalid("Truncated JVM class declaration")
        return self.data[start : self.offset]

    def unpack(self, shape, size):
        return struct.unpack(shape, self.take(size))

    def u2(self):
        return self.unpack(">H", 2)[0]

    def constant_pool(self):
        count = self.u2()
        if not count:
            raise _invalid("JVM constant pool is missing slot zero")
        self.pool = [None] * count
        self.decoded = {}
        index = 1
        while index < count:
            tag = self.take(1)[0]
            if tag == 1:
                raw = self.take(self.u2())
                self.pool[index] = tag, raw
            elif tag in _CP_WIDTHS:
                raw = self.take(_CP_WIDTHS[tag])
                if tag == 7:
                    self.pool[index] = tag, struct.unpack(">H", raw)[0]
            else:
                raise _invalid(f"Unsupported JVM constant-pool tag: {tag}")
            index += 2 if tag in {5, 6} else 1
        if index != count:
            raise _invalid("Two-slot JVM constant exceeds the constant pool")

    def constant(self, index, tag):
        entry = self.pool[index] if 0 < index < len(self.pool) else None
        if entry is None or entry[0] != tag:
            raise _invalid("Invalid constant-pool reference in JVM declaration")
        return entry[1]

    def utf(self, index):
        if index not in self.decoded:
            raw = bytes(self.constant(index, 1))
            # ClassFile modified UTF-8 encodes NUL as C0 80 and astral names
            # as pairs of three-byte UTF-16 code units, never four-byte UTF-8.
            if b"\x00" in raw or any(byte >= 0xF0 for byte in raw):
                raise _invalid("Invalid modified UTF-8 in JVM declaration")
            try:
                value = raw.replace(b"\xc0\x80", b"\x00").decode("utf-8", "surrogatepass")
                value = value.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            except UnicodeError as exc:
                raise _invalid("Invalid modified UTF-8 in JVM declaration") from exc
            self.decoded[index] = value
        return self.decoded[index]

    def class_name(self, index):
        return self.utf(self.constant(index, 7))

    def attributes(self, table=None):
        table = self if table is None else table
        for _ in range(table.u2()):
            name, size = table.unpack(">HI", 6)
            yield self.utf(name), table.take(size)

    def check_end(self):
        if self.offset != len(self.data):
            raise _invalid("Unexpected bytes after JVM declaration table")


def _type_header(reader):
    reader.constant_pool()
    flags, this_class, super_class = reader.unpack(">HHH", 6)
    internal_name = reader.class_name(this_class)
    superclass = reader.class_name(super_class) if super_class else None
    interfaces = tuple(reader.class_name(reader.u2()) for _ in range(reader.u2()))
    return flags, internal_name, superclass, interfaces


def hierarchy_header(data):
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        raise _invalid("Invalid JVM class magic or header")
    reader = _Reader(data, 8)
    result = _type_header(reader)

    def skip_attributes():
        for _ in range(reader.u2()):
            _, size = reader.unpack(">HI", 6)
            reader.take(size)

    # Validate the remaining ClassFile envelope without interpreting code or attributes.
    for _ in range(2):
        for _ in range(reader.u2()):
            reader.take(6)
            skip_attributes()
    skip_attributes()
    reader.check_end()
    return result


def class_outline(data, *, section, offset, limit, maximum):
    reader = _Reader(data, 8)
    flags, internal_name, superclass, interfaces = _type_header(reader)
    counts = dict.fromkeys(SECTIONS - {"all"}, 0)
    items = []
    total, wire_bytes = 0, 0
    capped = False

    def add(group, row):
        nonlocal total, wire_bytes, capped
        index = counts[group]
        counts[group] += 1
        if section not in ("all", group):
            return
        total += 1
        if total <= offset or len(items) >= limit or capped:
            return
        row = {"kind": group, "declaration_index": index, **row}
        wire_bytes += len(json.dumps(row)) + 2
        if wire_bytes > maximum:
            capped = True
        else:
            items.append(row)

    def signature(raw):
        payload = _Reader(raw)
        value = reader.utf(payload.u2())
        payload.check_end()
        return value

    for interface in interfaces:
        add("interfaces", {"internal_name": interface})
    for group in ("fields", "methods"):
        for _ in range(reader.u2()):
            member_flags, name, descriptor = reader.unpack(">HHH", 6)
            row = {
                "name": reader.utf(name),
                "descriptor": reader.utf(descriptor),
                "access_flags": member_flags,
            }
            if group == "methods":
                row["has_code"] = False
            for attr, raw in reader.attributes():
                if attr == "Signature":
                    row["generic_signature"] = signature(raw)
                elif group == "methods" and attr == "Code":
                    row["has_code"] = True
            add(group, row)

    extra = {}
    for attr, raw in reader.attributes():
        if attr == "Signature":
            extra["generic_signature"] = signature(raw)
        elif attr == "NestHost" or attr in _CLASS_TABLES:
            payload = _Reader(raw)
            if attr == "NestHost":
                extra["nest_host"] = reader.class_name(payload.u2())
            else:
                for _ in range(payload.u2()):
                    add(_CLASS_TABLES[attr], {"internal_name": reader.class_name(payload.u2())})
            payload.check_end()
        elif attr == "Record":
            payload = _Reader(raw)
            for _ in range(payload.u2()):
                name, descriptor = payload.unpack(">HH", 4)
                row = {"name": reader.utf(name), "descriptor": reader.utf(descriptor)}
                for component_attr, component_raw in reader.attributes(payload):
                    if component_attr == "Signature":
                        row["generic_signature"] = signature(component_raw)
                add("record_components", row)
            payload.check_end()
    reader.check_end()

    end = offset + len(items)
    return {
        "status": "ok",
        "section": section,
        "internal_name": internal_name,
        "binary_name": internal_name.replace("/", "."),
        "superclass": superclass,
        "access_flags": flags,
        "section_counts": dict(sorted(counts.items())),
        **extra,
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": end < total,
        "next_offset": end if end < total else None,
    }
