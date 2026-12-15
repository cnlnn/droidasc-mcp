"""Versioned static DEX instruction fingerprints, independent of ordinary pool order."""

import hashlib
import struct
from itertools import chain, pairwise

from .dex_code_metadata import try_regions
from .dex_dynamic_operands import add_text
from .native_dex import METHOD_NAMES, TYPE_OPS

VERSION = 2


def _exception_table(dex, code, count):
    if not count:
        return None
    digest = hashlib.sha256(b"droidasc:method-exception-table:v1\0")
    digest.update(struct.pack("<I", count))
    for start, length, typed, catch_all in try_regions(dex, code):
        digest.update(struct.pack("<III", start, length, len(typed)))
        for descriptor, address in typed:
            add_text(digest, descriptor)
            digest.update(struct.pack("<I", address))
        digest.update(struct.pack("<q", -1 if catch_all is None else catch_all))
    return digest.hexdigest()


def _operands(dex, dynamic, op):
    if op == 0x1B:
        return ((2, 4, dex.string),)
    if op == 0x1A:
        return ((2, 2, dex.string),)
    if op in TYPE_OPS:
        return ((2, 2, dex.type),)
    if 0x52 <= op <= 0x6D:
        return ((2, 2, dex.field),)
    if op in (0xFA, 0xFB):
        return ((2, 2, dex.method), (6, 2, dex.proto))
    if op in METHOD_NAMES:
        return ((2, 2, dex.method),)
    if op == 0xFF:
        return ((2, 2, dex.proto),)
    if op in (0xFC, 0xFD):
        return ((2, 2, dynamic.call_site),)
    if op == 0xFE:
        return ((2, 2, dynamic.handle),)
    return ()


def _add_instruction(digest, dex, data, position, stop, operands):
    digest.update(struct.pack("<Q", stop - position))
    previous = position
    for offset, width, resolve in operands:
        start = position + offset
        digest.update(data[previous:start])
        index = dex.u16(start) if width == 2 else dex.u32(start)
        value = resolve(index)
        if isinstance(value, bytes):
            digest.update(value)
        else:
            add_text(digest, value)
        previous = start + width
    digest.update(data[previous:stop])


def fingerprint(dex, code, dynamic, *, tokens=None):
    result = {
        "has_code": bool(code),
        "sha256": None,
        "code_units": 0,
        "unresolved_operands": 0,
        "exception_table_sha256": None,
        "try_regions": 0,
    }
    if not code:
        return result

    dex.check(code, 16)
    units = dex.u32(code + 12)
    end = code + 16 + 2 * units
    digest = hashlib.sha256(f"droidasc:method-instructions:v{VERSION}\0".encode("ascii"))
    with memoryview(dex.data) as data:
        digest.update(data[code : code + 6])  # Register, input and output word counts.
        positions = chain(dex.instructions(code), ((end, 0, 0),))
        for (position, offset, op), (stop, _, _) in pairwise(positions):
            operands = _operands(dex, dynamic, op)
            _add_instruction(digest, dex, data, position, stop, operands)
            if tokens is not None:
                token = hashlib.sha256()
                _add_instruction(token, dex, data, position, stop, operands)
                tokens.append((offset, token.digest()))
    regions = dex.u16(code + 6)
    return {
        **result,
        "sha256": digest.hexdigest(),
        "code_units": units,
        "exception_table_sha256": _exception_table(dex, code, regions),
        "try_regions": regions,
    }


def changed_components(before, after):
    if before["has_code"] != after["has_code"]:
        return ["code_presence"]
    return [
        component
        for key, component in (
            ("sha256", "instructions"),
            ("exception_table_sha256", "exception_table"),
        )
        if before[key] != after[key]
    ]
