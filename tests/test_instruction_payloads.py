import struct
from types import SimpleNamespace

import pytest

from droidasc_mcp.instruction_payload import Payload


def payload(data):
    dex = SimpleNamespace(
        data=data,
        u16=lambda at: struct.unpack_from("<H", data, at)[0],
        u32=lambda at: struct.unpack_from("<I", data, at)[0],
    )
    return Payload(dex, 0)


@pytest.mark.parametrize("width", [1, 2, 4, 8])
def test_array_values_preserve_signed_and_raw_bits(width):
    values = [-(1 << (8 * width - 1)), -1, 0, (1 << (8 * width - 1)) - 1]
    raw = struct.pack("<HHI", 0x300, width, len(values)) + b"".join(
        value.to_bytes(width, "little", signed=True) for value in values
    )
    decoded = payload(raw)
    assert decoded.metadata() == {
        "element_width_bytes": width,
        "element_count": len(values),
        "inline_complete": True,
    }
    assert [decoded.entry(i)["signed_value"] for i in range(len(values))] == list(map(str, values))
    assert decoded.entry(1)["bits_hex"] == "0x" + "ff" * width
    assert decoded.preview() == f"array-payload {width} {{" + ", ".join(map(hex, values)) + "}"


def test_array_search_matches_tail_boundaries_and_complete_text_not_preview():
    values = [1] * 601
    values[255:257] = [-123, -456]
    values[-1] = 20261201
    word = struct.pack("<HHI", 0x300, 4, len(values)) + struct.pack(f"<{len(values)}i", *values)
    decoded = payload(word)
    text = "array-payload 4 {" + ", ".join(map(hex, values)) + "}"
    assert not decoded.metadata()["inline_complete"] and decoded.preview().endswith(", ...}")
    for query in ("array-payload", "-0x7b, -0x1c8", hex(values[-1]) + "}", text, "...", "missing"):
        assert decoded.find_in_text(query) == text.find(query)


@pytest.mark.parametrize("format_id", [0x100, 0x200])
def test_switch_targets_are_signed_displacements(format_id):
    keys, branches = (-9, -8, -7), (-100, 0, 200)
    raw = struct.pack("<HH", format_id, len(keys))
    raw += struct.pack("<i", keys[0]) if format_id == 0x100 else struct.pack("<3i", *keys)
    raw += struct.pack("<3i", *branches)
    decoded = payload(raw)
    assert [decoded.entry(i) for i in range(len(keys))] == [
        {"index": i, "key": key, "target_relative_code_units": relative}
        for i, (key, relative) in enumerate(zip(keys, branches, strict=True))
    ]
