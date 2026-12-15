"""Byte-bounded DEX item prefixes with exact continuation offsets."""

import json

from .worker_errors import response_limit

DEX_PAGE_BYTES = 256 * 1024

OPERATIONS = {
    "find_method_refs",
    "find_field_refs",
    "get_method_calls",
    "search_refs",
    "find_string_refs",
}

OTHER_PAGED_OPERATIONS = {
    "disassemble_method",
    "find_annotation_declarations",
    "find_dynamic_refs",
    "get_class_hierarchy",
    "get_class_outline",
    "get_declaration_metadata",
    "get_method_relationships",
    "get_string_constants",
    "list_classes",
    "list_methods",
    "search_classes",
    "search_members",
    "search_method_bodies",
    "search_strings",
    "secret_candidates",
}


def operand_query(query):
    return query.get("operation") == "find_type_refs" and query.get("type_relation") == "operand"


def selected_query(query):
    return query.get("operation") in OPERATIONS or operand_query(query)


def byte_paged_query(query):
    operation = query.get("operation")
    return (
        operation in OTHER_PAGED_OPERATIONS or operation == "revision_diff" or selected_query(query)
    )


def _size(value, separators=None):
    return len(json.dumps(value, separators=separators).encode())


def reference_page(
    result, maximum, *, check=lambda: None, compact_json=False, page_ceiling=DEX_PAGE_BYTES
):
    if result.get("status") != "ok" or not {"offset", "limit", "items", "total"} <= result.keys():
        return result
    # The supervised worker writes one trailing newline to stdout.
    maximum = min(page_ceiling, maximum) - 1
    separators = (",", ":") if compact_json else None
    row_separator_size = 1 if compact_json else 2
    check()
    offset, items, total = result["offset"], result["items"], result["total"]
    if not items and offset < total:
        return response_limit()
    limited = offset + len(items) < total and len(items) < result["limit"]
    if limited:
        result = {
            **result,
            "page_limited_by": "response_bytes",
            "response_byte_limit": maximum,
        }
    if _size(result, separators) <= maximum:
        return result
    if "query_cache" in result:
        without_cache = {k: v for k, v in result.items() if k != "query_cache"}
        if _size(without_cache, separators) <= maximum:
            return without_cache
    base = {
        **result,
        "items": [],
        "has_more": True,
        "truncated": True,
        "next_offset": offset + 1,
        "page_limited_by": "response_bytes",
        "response_byte_limit": maximum,
    }
    header = _size(base, separators) - len(str(offset + 1))
    used, count = 0, 0
    for index, row in enumerate(items, 1):
        check()
        used += _size(row, separators) + (row_separator_size if index > 1 else 0)
        if header + used + len(str(offset + index)) > maximum:
            break
        count = index
    check()
    if not count:
        return response_limit()
    return {**base, "items": items[:count], "next_offset": offset + count}
