"""Declared Android values in the on-disk configuration that owns them."""

import json
import math
import struct

from .archive_checks import safe_name
from .archive_errors import ArchiveError
from .resource_symbols import ResourceReferences, _response_limit

_DIMENSION_UNITS = ("px", "dp", "sp", "pt", "in", "mm")
_FRACTION_UNITS = ("%", "%p")
_COLOR_FORMATS = {0x1C: "argb8", 0x1D: "rgb8", 0x1E: "argb4", 0x1F: "rgb4"}


def signed_int32(bits):
    return bits if bits < 1 << 31 else bits - (1 << 32)


def float32(bits):
    number = struct.unpack("<f", struct.pack("<I", bits))[0]
    if math.isfinite(number):
        return number
    if math.isnan(number):
        return "nan"
    return "infinity" if number > 0 else "-infinity"


def primitive_value(kind, bits):
    value = {"raw_bits": f"0x{bits:08x}"}
    if kind == 0x00 and bits in (0, 1):
        value["kind"] = "empty" if bits else "null"
    elif kind == 0x04:
        value.update(kind="float", value=float32(bits))
    elif kind in (0x05, 0x06):
        dimension = kind == 0x05
        units = _DIMENSION_UNITS if dimension else _FRACTION_UNITS
        unit_index = bits & 0xF
        radix = (bits >> 4) & 3
        mantissa = signed_int32(bits & 0xFFFFFF00) >> 8
        if unit_index >= len(units):
            return {**value, "kind": "unknown", "type_code": kind}
        number = mantissa / (1 << (0, 7, 15, 23)[radix])
        value.update(
            kind="dimension" if dimension else "fraction",
            unit=units[unit_index],
            value=number if dimension else number * 100,
        )
    elif kind == 0x10:
        value.update(kind="integer", value=signed_int32(bits))
    elif kind == 0x11:
        value.update(kind="hex_integer", value=bits)
    elif kind == 0x12:
        value.update(kind="boolean", value=bool(bits))
    elif kind in _COLOR_FORMATS:
        value.update(kind="color", color_format=_COLOR_FORMATS[kind], value=f"#{bits:08x}")
    else:
        value.update(kind="unknown", type_code=kind)
    return value


def _identity(value):
    return value


class ResourceValues:
    def __init__(self, entries, *, prefix, max_output_bytes):
        self.entries = entries
        self.prefix = prefix
        self.remaining = max_output_bytes
        self.references = ResourceReferences(max_output_bytes=max_output_bytes)
        self.by_id = {}

    def _charge(self, amount):
        self.remaining -= amount
        if self.remaining < 0:
            raise _response_limit()

    def text(self, raw, encoding, *, invalid):
        if len(raw) // (2 if encoding == "utf-16-le" else 1) > self.remaining:
            raise _response_limit()
        return self.decode_text(raw, encoding, invalid=invalid)

    @staticmethod
    def decode_text(raw, encoding, *, invalid):
        try:
            if encoding == "android-utf-8":
                # Android pool strings may encode astral code points as surrogate pairs.
                decoded = bytes(raw).replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
                return decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            return bytes(raw).decode(encoding)
        except UnicodeDecodeError as exc:
            raise invalid("invalid string encoding in declared value") from exc

    def text_span(self, span, length_utf16, *, invalid):
        tag, encoding, start, last = span
        if not 0 <= start <= last < length_utf16:
            raise invalid("styled string span exceeds the text")
        return {
            "tag": self.text(tag, encoding, invalid=invalid),
            "start_utf16": start,
            "end_utf16": last + 1,
        }

    def string(self, kind, raw, encoding, *, invalid, spans=()):
        value = self.text(raw, encoding, invalid=invalid)
        row = {"kind": kind, "value": value}
        if kind != "styled_string":
            return row
        length = len(value.encode("utf-16-le")) // 2
        checked = []
        used = len(json.dumps(row))
        for raw_span in spans:
            span = self.text_span(raw_span, length, invalid=invalid)
            used += len(json.dumps(span)) + 2
            if used > self.remaining:
                raise _response_limit()
            checked.append(span)
        return {**row, "spans": checked}

    def macro(self, raw, *, invalid):
        return self.compound("macro", raw_text=self.text(raw, "utf-8", invalid=invalid))

    def file(self, part, *, invalid):
        path = self.text(*part, invalid=invalid)
        try:
            safe_name(path)
        except ArchiveError as exc:
            raise invalid("invalid file value path") from exc
        if path.endswith("/"):
            raise invalid("file value points to a directory")
        path = self.prefix + path
        entry = self.entries.get(path)
        return {
            "kind": "file",
            "path": path,
            "file_status": "member_present" if entry and not entry.is_dir() else "member_missing",
        }

    def reference(self, **arguments):
        target = self.target(**arguments)
        return {"kind": "reference", "target": target} if target is not None else {"kind": "null"}

    def target(self, **arguments):
        return self.references.reference(**arguments)

    def wants_value(self):
        return True

    def compound(self, compound_type, members=(), *, render_member=_identity, **metadata):
        items = []
        row = {"kind": "compound", "compound_type": compound_type, "members": items, **metadata}
        used = len(json.dumps(row))
        for raw in members:
            member = render_member(raw)
            used += len(json.dumps(member)) + 2
            if used > self.remaining:
                raise _response_limit()
            items.append(member)
        return row

    def add(self, resource_id, index, row):
        record = {"configuration_index": index, **row}
        self._charge(len(json.dumps(record)) + 2)
        self.by_id.setdefault(resource_id, []).append(record)

    def for_id(self, resource_id):
        return self.by_id.get(resource_id, [])
