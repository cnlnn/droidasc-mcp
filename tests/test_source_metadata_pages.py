import hashlib
import json

from droidasc_mcp.source_metadata import (
    bounded_source_page,
    character_source_page,
    character_source_view,
    source_page,
)


def wire_size(result):
    return len(json.dumps(result).encode()) + 1


def test_byte_limited_source_reconstructs_all_spans_at_original_code_points():
    lines = [f'    int x{i} = "caf\u00e9\U0001f9ea {i}";\n' for i in range(12)]
    source = "".join(lines)
    digest = hashlib.sha256(source.encode()).hexdigest()
    refs = []
    start = 0
    for i, line in enumerate(lines):
        # Preserve non-sorted local emission order as well as global positions.
        for at in (line.index("= ") + 2, line.index("x")):
            refs.append((start + at, start + at + 2, "field", "Lfixture/C;", f"x{i}", "I", True))
        start += len(line)

    def render(offset, limit=None):
        return {
            "status": "ok",
            "source_sha256": digest,
            **source_page(lines, refs, offset=offset, limit=len(lines) if limit is None else limit),
        }

    maximum = wire_size(render(0, 3)) + 100
    original = render(0)
    assert bounded_source_page(original, wire_size(original)) is original
    offset, text, all_links = 0, "", []
    while True:
        page = bounded_source_page(render(offset), maximum)
        assert page["status"] == "ok" and page["source_start"] == len(text)
        assert wire_size(page) <= maximum and page["source_sha256"] == digest
        all_links.extend(page["member_references"])
        text += page["source"]
        assert page["source_end"] == len(text) and page["offset"] == offset
        if not page["has_more"]:
            assert "page_limited_by" not in page
            break
        assert page["page_limited_by"] == "response_bytes"
        assert page["response_byte_limit"] == maximum - 1
        assert page["next_offset"] > offset
        offset = page["next_offset"]
    assert text == source and all_links == original["member_references"]


def test_byte_limited_source_requires_one_whole_line_even_if_later_lines_fit():
    result = {
        "status": "ok",
        **source_page(["x" * 10_000 + "\n", "short\n"], [], offset=0, limit=2),
    }
    error = bounded_source_page(result, 500)
    assert (
        error["status"] == "error" and error["code"] == "response_limit" and "source" not in error
    )
    assert error["retry_page_unit"] == "characters"


def test_character_pages_roundtrip_an_oversized_line_and_unclipped_links():
    line = '\U0001f9ea\x00\u4e2d"\\e\u0301' * 1000
    source = "one\r\n" + line + "\u2028end\n"
    refs = [
        (5, len(source) - 1, "method", "Lfixture/C;", "crosses", "()V", False),
        (600, 601, "field", "Lfixture/C;", "inside", "I", True),
        (len(source) - 3, len(source), "type", "Lfixture/C;", "C", "Lfixture/C;", False),
    ]
    digest = hashlib.sha256(source.encode()).hexdigest()
    base = {"status": "ok", "source_sha256": digest}

    def page(offset, limit=1_000_000):
        return character_source_page(base, source, refs, offset=offset, limit=limit, maximum=4096)

    offset, pieces, links = 0, [], []
    while True:
        result = page(offset)
        assert wire_size({**result, "session_id": "x" * 32}) <= 4096
        assert result["page_unit"] == "characters"
        assert result["span_unit"] == "unicode_code_points"
        assert result["source_sha256"] == digest
        assert result["total"] == len(source)
        assert result["source_start"] == offset < result["source_end"]
        pieces.append(result["source"])
        links.extend(result["member_references"])
        if result["next_offset"] is None:
            assert not result["has_more"] and "page_limited_by" not in result
            break
        offset = result["next_offset"]
        assert offset == result["source_end"] and result["page_limited_by"] == "response_bytes"
    assert "".join(pieces) == source
    assert (
        links
        == source_page(source.splitlines(keepends=True), refs, offset=0, limit=100)[
            "member_references"
        ]
    )
    assert links[0]["end"] > len(pieces[0])
    assert page(5, limit=1)["source"] == "\U0001f9ea"
    after = page(len(source) + 5)
    assert after["source"] == "" and after["member_references"] == []
    assert after["source_start"] == after["source_end"] == len(source)
    assert after["next_offset"] is None


def test_oversized_link_value_is_separately_pageable_without_losing_identity():
    value = '\n"long\\\U0001f9ea' * 1000
    source = 'start "\\nlook up the actual value through the link" end'
    refs = [(6, 44, "string", "", value, "", False)]
    base = {"status": "ok", "source_sha256": hashlib.sha256(source.encode()).hexdigest()}
    view = character_source_view(base, source, refs, {"offset": 0, "limit": 1_000}, 4096)
    link = view["member_references"][0]
    assert view["source"] == source and not view["has_more"]
    assert "name" not in link and link["link_index"] == 0
    assert (link["start"], link["end"], link["kind"]) == (6, 44, "string")
    assert link["paged_fields"] == [
        {
            "field": "name",
            "characters": len(value),
            "sha256": hashlib.sha256(value.encode()).hexdigest(),
        }
    ]

    query = {"offset": 0, "limit": 1_000_000, "link_index": 0, "link_field": "name"}
    parts = []
    while True:
        page = character_source_view(base, source, refs, query, 4096)
        assert page["link_value_sha256"] == link["paged_fields"][0]["sha256"]
        assert page["source_sha256"] == view["source_sha256"]
        assert "member_references" not in page and "source" not in page
        assert wire_size(page) <= 4096
        parts.append(page["link_value"])
        if not page["has_more"]:
            break
        assert page["next_offset"] > query["offset"]
        query["offset"] = page["next_offset"]
    assert len(parts) > 1 and "".join(parts) == value
    query["link_index"] = 1
    assert character_source_view(base, source, refs, query, 4096)["code"] == "source_link_not_found"
