"""Canonical static definitions of DEX call-site and method-handle operands."""

import hashlib
import struct
from typing import NamedTuple

from .native_dex import InvalidDex

CALL_SITE_IDS, METHOD_HANDLES = 0x0007, 0x0008
METHOD_TYPE, METHOD_HANDLE, STRING = 0x15, 0x16, 0x17
TYPE, FIELD, METHOD, ENUM = 0x18, 0x19, 0x1A, 0x1B
ARRAY, ANNOTATION, NULL, BOOLEAN = 0x1C, 0x1D, 0x1E, 0x1F
SCALARS = {0x00: 1, 0x02: 2, 0x03: 2, 0x04: 4, 0x06: 8, 0x10: 4, 0x11: 8}
SIGNED_SCALARS = {0x00, 0x02, 0x04, 0x06}
HANDLE_TYPES = (
    "static-put",
    "static-get",
    "instance-put",
    "instance-get",
    "invoke-static",
    "invoke-instance",
    "invoke-constructor",
    "invoke-direct",
    "invoke-interface",
)
CALL_SITE_OPS = (0xFC, 0xFD)


class SiteHeader(NamedTuple):
    handle_index: int
    name_index: int
    prototype_index: int
    argument_count: int
    arguments_offset: int


class EncodedNode(NamedTuple):
    index: int
    parent_index: int | None
    ordinal: int
    name: int | None
    kind: int
    value: int | tuple[int, int]
    dex_offset: int


def add_text(digest, text):
    encoded = text.encode("utf-16-le", "surrogatepass")
    digest.update(struct.pack("<Q", len(encoded)))
    digest.update(encoded)


class DynamicOperands:
    def __init__(self, dex):
        self.dex = dex
        self._data_start = dex.header_offset + (120 if dex.version == 41 else 112)
        self._tables = None
        self._sites = {}

    def _position(self, kind, index):
        dex = self.dex
        if self._tables is None:
            tables = {}
            base = dex.u32(dex.header_offset + 52)
            if base < self._data_start or base % 4:
                raise InvalidDex("Invalid DEX map offset for dynamic operands")
            entries = dex.u32(base)
            dex.check(base + 4, 12 * entries)
            for position in range(base + 4, base + 4 + 12 * entries, 12):
                tag = dex.u16(position)
                if tag not in (CALL_SITE_IDS, METHOD_HANDLES):
                    continue
                count, offset = dex.u32(position + 4), dex.u32(position + 8)
                width = 4 if tag == CALL_SITE_IDS else 8
                if tag in tables or offset < self._data_start or offset % 4:
                    raise InvalidDex("Invalid DEX dynamic operand table")
                dex.check(offset, count * width)
                tables[tag] = (count, offset, width)
            self._tables = tables
        count, offset, width = self._tables.get(kind, (0, 0, 0))
        if not 0 <= index < count:
            raise InvalidDex("DEX dynamic operand index out of bounds")
        return offset + width * index

    def handle_reference(self, index):
        dex = self.dex
        position = self._position(METHOD_HANDLES, index)
        kind, target = dex.u16(position), dex.u16(position + 4)
        if kind >= len(HANDLE_TYPES):
            raise InvalidDex("Invalid DEX method handle kind")
        return kind, target

    def _add_handle(self, digest, index):
        kind, target = self.handle_reference(index)
        digest.update(bytes((kind,)))
        add_text(digest, self.dex.field(target) if kind < 4 else self.dex.method(target))

    def handle(self, index):
        digest = hashlib.sha256(b"droidasc:dex-method-handle:v1\0")
        self._add_handle(digest, index)
        return digest.digest()

    def site_values(self, index):
        dex = self.dex
        offset = dex.u32(self._position(CALL_SITE_IDS, index))
        if offset < self._data_start:
            raise InvalidDex("Invalid DEX call-site definition offset")
        count, position = dex.leb(offset)
        if count < 3:
            raise InvalidDex("Missing DEX call-site bootstrap operands")
        dex.check(position, count)
        return count, position

    def site_header(self, index):
        count, pos = self.site_values(index)
        pos, _, handle = self.read_value(pos, expected=METHOD_HANDLE)
        pos, _, name = self.read_value(pos, expected=STRING)
        pos, _, proto = self.read_value(pos, expected=METHOD_TYPE)
        return SiteHeader(handle, name, proto, count - 3, pos)

    def bootstrap_method(self, index):
        kind, target = self.handle_reference(index)
        if HANDLE_TYPES[kind] != "invoke-static":
            raise InvalidDex("DEX call-site bootstrap is not invoke-static")
        return target

    def argument_nodes(self, header):
        """Walk encoded arguments in preorder without materializing the tree."""
        return self._value_nodes(
            header.arguments_offset, header.argument_count, False, 0, None, None, False
        )

    def value_nodes(self, position, count, *, named=False, index=0, parent=None, end=None):
        """Stream a typed encoded-value forest, retaining each value's physical DEX offset."""
        return self._value_nodes(position, count, named, index, parent, end, True)

    def _value_nodes(self, position, count, named, index, parent, end, with_offsets):
        stack = [(count, 0, parent, named, -1)]
        pos = position
        while stack:
            count, ordinal, parent, named, last_name = stack.pop()
            if ordinal == count:
                continue
            self.dex.check(pos, (count - ordinal) * (2 if named else 1))
            name = None
            if named:
                name, pos = self.dex.leb(pos)
                if with_offsets:
                    self.dex.item(0, name)
                    if name <= last_name:
                        raise InvalidDex("Invalid DEX encoded annotation element order")
                last_name = name
            dex_offset = pos
            pos, kind, value = self.read_value(pos)
            if with_offsets:
                if end is not None and pos > end:
                    raise InvalidDex("DEX encoded value exceeds its data section")
                yield EncodedNode(index, parent, ordinal, name, kind, value, dex_offset)
            else:
                yield index, parent, ordinal, name, kind, value
            stack.append((count, ordinal + 1, parent, named, last_name))
            if kind == ARRAY:
                stack.append((value, 0, index, False, -1))
            elif kind == ANNOTATION:
                stack.append((value[1], 0, index, True, -1))
            index += 1

    def call_site(self, index):
        if index in self._sites:
            return self._sites[index]
        count, position = self.site_values(index)
        digest = hashlib.sha256(b"droidasc:dex-call-site:v1\0")
        digest.update(struct.pack("<I", count))
        for expected in (METHOD_HANDLE, STRING, METHOD_TYPE):
            position, _ = self._value(digest, position, expected=expected)
        self._values(digest, position, count - 3)
        result = self._sites[index] = digest.digest()
        return result

    def _values(self, digest, position, count):
        return self._scan_values(digest, position, [(count, False)])

    def add_annotation(self, digest, position):
        typ, position = self.dex.leb(position)
        add_text(digest, self.dex.type(typ))
        count, position = self.dex.leb(position)
        digest.update(struct.pack("<I", count))
        return self._scan_values(digest, position, [(count, True)])

    def add_value(self, digest, position):
        position, children = self._value(digest, position)
        return self._scan_values(digest, position, [children]) if children is not None else position

    def _scan_values(self, digest, position, stack):
        dex = self.dex
        while stack:
            remaining, named = stack.pop()
            if not remaining:
                continue
            dex.check(position, remaining * (2 if named else 1))
            if named:
                name, position = dex.leb(position)
                add_text(digest, dex.string(name))
            position, children = self._value(digest, position)
            if remaining > 1:
                stack.append((remaining - 1, named))
            if children is not None:
                stack.append(children)
        return position

    def read_value(self, position, *, expected=None):
        dex = self.dex
        dex.check(position, 1)
        header = dex.data[position]
        kind, argument = header & 31, header >> 5
        position += 1
        if expected is not None and kind != expected:
            raise InvalidDex("Invalid DEX call-site bootstrap operand type")
        if kind in (ARRAY, ANNOTATION, NULL, BOOLEAN):
            if argument > (1 if kind == BOOLEAN else 0):
                raise InvalidDex("Invalid DEX encoded value argument")
            if kind == ANNOTATION:
                target, position = dex.leb(position)
                count, position = dex.leb(position)
                return position, kind, (target, count)
            if kind == ARRAY:
                count, position = dex.leb(position)
                return position, kind, count
            return position, kind, argument

        size = argument + 1
        is_reference = METHOD_TYPE <= kind <= ENUM
        width = 4 if is_reference else SCALARS.get(kind, 0)
        if size > width:
            raise InvalidDex("Invalid DEX encoded value width or type")
        dex.check(position, size)
        signed = kind in SIGNED_SCALARS
        value = int.from_bytes(dex.data[position : position + size], "little", signed=signed)
        if kind in (0x10, 0x11):
            value <<= 8 * (width - size)
        return position + size, kind, value

    def _value(self, digest, position, *, expected=None):
        position, kind, value = self.read_value(position, expected=expected)
        dex = self.dex
        digest.update(bytes((kind,)))
        if kind == NULL:
            return position, None
        if kind == BOOLEAN:
            digest.update(bytes((value,)))
            return position, None
        if kind in (ARRAY, ANNOTATION):
            if kind == ANNOTATION:
                target, value = value
                add_text(digest, dex.type(target))
            digest.update(struct.pack("<I", value))
            return position, (value, kind == ANNOTATION)
        if kind == METHOD_HANDLE:
            self._add_handle(digest, value)
        elif METHOD_TYPE <= kind <= ENUM:
            resolve = {
                METHOD_TYPE: dex.proto,
                STRING: dex.string,
                TYPE: dex.type,
                FIELD: dex.field,
                METHOD: dex.method,
                ENUM: dex.field,
            }[kind]
            add_text(digest, resolve(value))
        else:
            digest.update(value.to_bytes(SCALARS[kind], "little", signed=kind in SIGNED_SCALARS))
        return position, None
