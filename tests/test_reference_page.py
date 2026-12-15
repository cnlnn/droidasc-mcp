"""Byte-limited pages retain complete rows and gap-free, advancing continuations."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from droidasc_mcp import dex_worker, memory_cache
from droidasc_mcp.reference_page import reference_page, selected_query


def page(rows, offset=0, remaining=100):
    return {
        "status": "ok",
        "items": rows,
        "offset": offset,
        "limit": len(rows),
        "total": offset + len(rows) + remaining,
        "has_more": bool(remaining),
        "truncated": bool(remaining),
        "next_offset": offset + len(rows) if remaining else None,
    }


def size(value):
    return len(json.dumps(value).encode())


def test_small_and_nonpage_results_are_unchanged():
    for result in (page([{"callee": "Lx;->m()V"}]), {"status": "error"}, {"status": "ok"}):
        assert reference_page(result, 4096) is result


@pytest.mark.parametrize("offset", [0, 8, 98, 998, 2**80])
@pytest.mark.parametrize("value", ["x" * 37, '"\\\n', "\u00e9\U0001f680\ud800"])
def test_largest_prefix_fits_exact_json_bytes_without_mutation(offset, value):
    rows = [{"value": value, "ordinal": i} for i in range(60)]
    original = page(rows, offset)
    untouched = deepcopy(original)
    bounded = reference_page(original, 750)
    count = len(bounded["items"])
    assert 0 < count < len(rows)
    assert bounded["items"] == rows[:count] and original == untouched
    assert bounded["limit"] == 60 and bounded["total"] == original["total"]
    assert bounded["next_offset"] == offset + count
    assert bounded["page_limited_by"] == "response_bytes"
    assert bounded["response_byte_limit"] == 749
    assert bounded["has_more"] and bounded["truncated"]
    assert size(bounded) + 1 <= 750
    extra = {**bounded, "items": rows[: count + 1], "next_offset": offset + count + 1}
    assert size(extra) + 1 > 750


def test_last_page_can_split_and_continue_to_the_exact_end():
    original = page([{"value": "x" * 100} for _ in range(10)], offset=20, remaining=0)
    result = reference_page(original, 500)
    assert result["total"] == 30 and result["has_more"] and result["truncated"]
    assert result["next_offset"] == 20 + len(result["items"]) < 30


def test_optional_diagnostics_are_dropped_before_splitting_a_valid_page():
    original = page([{"value": "proof"}])
    result = {**original, "query_cache": {"hit": True, "scope": "exact_query_page"}}
    assert reference_page(result, size(original) + 1) == original
    assert "query_cache" in result


@pytest.mark.parametrize("mode", ["cache_only", "prefix"])
def test_cache_fit_check_preserves_original_page_and_prefix(mode):
    original = {
        **page([{"ordinal": i, "value": "x" * 70} for i in range(8)], offset=98, remaining=7),
        "query_cache": {
            "hit": True,
            "scope": "selected_reference_set",
            "budget_bytes": 1024**2,
            "stored_bytes": 65536,
        },
    }
    untouched = deepcopy(original)
    without_cache = {key: value for key, value in original.items() if key != "query_cache"}
    maximum = size(without_cache) + 1 if mode == "cache_only" else 650
    bounded = reference_page(original, maximum)
    assert original == untouched
    if mode == "cache_only":
        assert bounded == without_cache
    else:
        assert bounded["items"] == original["items"][:3]
        assert bounded["query_cache"] == original["query_cache"]
        assert bounded["next_offset"] == 101
        assert size({**bounded, "items": original["items"][:4], "next_offset": 102}) + 1 > maximum


@pytest.mark.parametrize("offset,total", [(0, 0), (3, 1)])
def test_empty_or_beyond_end_pages_do_not_invent_more_results(offset, total):
    original = {**page([], offset, 0), "total": total}
    assert reference_page(original, 512) == original


@pytest.mark.parametrize("fault", ["row", "metadata", "nonterminal_empty"])
def test_unpageable_result_returns_bounded_error_instead_of_nonadvancing_page(fault):
    result = page([{"value": "x" * (1000 if fault == "row" else 1)}])
    if fault == "metadata":
        result["metadata"] = "x" * 1000
    if fault == "nonterminal_empty":
        result.update(items=[], limit=5)
    assert reference_page(result, 512)["code"] == "response_limit"


def test_already_short_byte_bounded_prefix_has_explicit_reason():
    result = {**page([{"value": "proof"}]), "limit": 10}
    bounded = reference_page(result, 512)
    assert bounded["page_limited_by"] == "response_bytes"
    assert bounded["next_offset"] == 1


def test_cancellation_during_prefix_selection_is_propagated():
    class Cancelled(BaseException):
        pass

    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise Cancelled

    with pytest.raises(Cancelled):
        reference_page(page([{"value": "proof"} for _ in range(100)]), 512, check=check)


def test_fixed_response_ceiling_and_worker_newline_are_reserved():
    result = reference_page(page([{"value": "x" * 900} for _ in range(1000)]), 1024**2)
    assert result["response_byte_limit"] == 256 * 1024 - 1
    assert size(result) + 1 <= 256 * 1024


@pytest.mark.parametrize(
    "operation",
    (
        "get_class_outline",
        "get_class_hierarchy",
        "get_declaration_metadata",
        "find_annotation_declarations",
        "get_method_relationships",
        "list_classes",
        "list_methods",
        "search_classes",
        "search_members",
        "search_strings",
        "get_string_constants",
        "disassemble_method",
        "revision_diff",
        "search_method_bodies",
    ),
)
def test_flat_item_worker_pages_do_not_become_grouped_references(operation, monkeypatch):
    settings = SimpleNamespace(max_output_bytes=1400)
    rows = [{"descriptor": f"Lfixture/Type;->method{i}_{'x' * 100}()V"} for i in range(40)]
    query = {"operation": operation, "offset": 0, "limit": len(rows)}
    monkeypatch.setattr(dex_worker, "_select_query_prepared", lambda *_: page(rows, remaining=0))
    result = dex_worker.query_prepared(SimpleNamespace(settings=settings), None, {}, query, None)
    count = len(result["items"])
    assert not selected_query(query)
    assert 0 < count < len(rows) and result["items"] == rows[:count]
    assert result["next_offset"] == count and result["total"] == len(rows)
    assert size(result) + 1 <= settings.max_output_bytes


def test_default_revision_page_preserves_existing_worker_ceiling(monkeypatch):
    query = {"operation": "revision_diff", "offset": 0, "limit": 300}
    original = page([{"descriptor": "Lfixture/Type;->" + "m" * 1000 + "()V"}] * 300, remaining=0)
    settings = SimpleNamespace(max_output_bytes=512 * 1024)
    monkeypatch.setattr(dex_worker, "_select_query_prepared", lambda *_: original)
    assert size(original) > 256 * 1024
    assert dex_worker.query_prepared(SimpleNamespace(settings=settings), None, {}, query, None) == (
        original
    )


def test_repeated_declaration_page_keeps_its_byte_boundary(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_cache, "signature", lambda *_: ("fixed-session",))
    cache = memory_cache.PageCache()
    query = {"operation": "get_class_outline", "offset": 0, "limit": 10}
    unconstrained = page([{"descriptor": "Lfixture/Type;->declared()V"}] * 10)
    original = reference_page(unconstrained, 550)
    settings = SimpleNamespace(max_output_bytes=size(original) + 1)
    stored = cache.execute(settings, tmp_path, query, lambda: original)
    assert stored == original and cache.pages

    def uncached():
        raise AssertionError("Expected the cached declaration page")

    cached = cache.execute(settings, tmp_path, query, uncached)
    assert size(cached) + 1 <= settings.max_output_bytes
    assert cached["items"] == original["items"] and cached["next_offset"] == original["next_offset"]
