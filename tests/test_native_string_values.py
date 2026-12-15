"""Exact DEX string continuation, byte budgets and grouped identity."""

import base64
import hashlib
import json
from types import SimpleNamespace

import pytest

from droidasc_mcp import native_string_values
from droidasc_mcp.reference_groups import group_reference_rows
from droidasc_mcp.service import _normalize_dex_query


def reader(monkeypatch, value, budget=4096):
    dex = SimpleNamespace(tables=[(1, 0, 4)], string=lambda _: value)

    def entries(bundle, *, entry=None):
        assert bundle == "bundle"
        if entry == "classes2.dex":
            yield entry, dex

    monkeypatch.setattr(native_string_values, "dex_entries", entries)

    def call(entry="classes2.dex", index=0, offset=0, limit=100_000):
        return native_string_values.read_dex_string(
            SimpleNamespace(max_output_bytes=budget),
            "bundle",
            {"input_id": "f" * 64},
            {
                "dex_entry": entry,
                "string_index": index,
                "character_offset": offset,
                "max_characters": limit,
            },
        )

    return call


@pytest.mark.parametrize("isolated", ["", "\udfff"])
def test_reassemble_unicode_with_tight_budget(monkeypatch, isolated):
    value = ("\\\n\0\u4e2d\U0001f680" + isolated) * 500
    read = reader(monkeypatch, value)
    offset, chunks = 0, []
    while True:
        result = read(offset=offset)
        assert result["status"] == "ok"
        assert len(json.dumps({**result, "session_id": "a" * 32})) <= 4095
        assert result["offset"] == offset
        assert result["value_characters"] == len(value)
        assert (
            result["value_sha256_utf16le"]
            == hashlib.sha256(value.encode("utf-16-le", "surrogatepass")).hexdigest()
        )
        chunk = result["chunk"]
        if isolated:
            assert result["chunk_encoding"] == "utf16le_base64"
            chunk = base64.b64decode(chunk, validate=True).decode("utf-16-le", "surrogatepass")
        else:
            assert result["chunk_encoding"] == "text"
        assert len(chunk) == result["returned_characters"] > 0
        chunks.append(chunk)
        offset += len(chunk)
        if not result["has_more"]:
            assert result["next_offset"] is None
            break
        assert result["next_offset"] == offset
    assert len(chunks) > 1 and "".join(chunks) == value
    assert read(offset=1, limit=1)["returned_characters"] == 1


def test_empty_end_unknown_and_no_room_are_distinct(monkeypatch):
    read = reader(monkeypatch, "x")
    assert read(entry="classes.dex")["code"] == "dex_entry_not_found"
    assert read(entry="../classes2.dex")["code"] == "dex_entry_not_found"
    assert read(index=1)["code"] == "string_index_out_of_range"
    for offset in (1, 5):
        result = read(offset=offset)
        assert result["chunk"] == "" and result["returned_characters"] == 0
        assert not result["has_more"] and result["next_offset"] is None
    assert reader(monkeypatch, "")()["chunk"] == ""
    assert reader(monkeypatch, "x", budget=128)()["code"] == "response_limit"


def test_group_previews_never_merge_distinct_targets():
    settings = SimpleNamespace(max_output_bytes=16 * 1024)
    prefix = "same" * 6000
    base = {"dex_entry": "classes.dex", "caller": "LC;->m()V"}
    rows = [
        {**base, **native_string_values.string_value_fields(settings, 0, prefix + "a")},
        {**base, **native_string_values.string_value_fields(settings, 1, prefix + "b")},
        {**base, **native_string_values.string_value_fields(settings, 0, prefix + "a")},
        {**base, **native_string_values.string_value_fields(settings, 2, "short")},
    ]
    assert rows[0]["value_preview"] == rows[1]["value_preview"]
    assert rows[0]["value_sha256_utf16le"] != rows[1]["value_sha256_utf16le"]
    long, short = group_reference_rows(rows)
    assert long["target_field"] == "string_index" and long["matches"] == [0, 1]
    assert [r["target_index"] for r in long["evidence"]] == [0, 1, 0]
    assert short["target_field"] == "value" and short["matches"] == ["short"]


@pytest.mark.parametrize(
    "operation, invalid",
    [
        ("find_string_refs", {}),
        ("find_string_refs", {"dex_entry": "classes.dex"}),
        ("find_string_refs", {"string_index": 0}),
        ("find_string_refs", {"string_index": True, "dex_entry": "classes.dex"}),
        ("find_string_refs", {"string_index": 0, "dex_entry": "classes.dex", "value": "x"}),
        ("read_dex_string", {"string_index": -1, "dex_entry": "classes.dex"}),
        ("read_dex_string", {"string_index": 0, "dex_entry": "classes.dex", "max_characters": 0}),
    ],
)
def test_invalid_dex_string_selectors(operation, invalid):
    with pytest.raises(ValueError):
        _normalize_dex_query({"operation": operation, **invalid})
