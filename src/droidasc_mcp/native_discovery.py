"""Declaration/string discovery from DEX pools, without a decompiler process."""

from .native_dex import dex_entries, page_result, utf16_key
from .native_page import SortedPage
from .native_string_values import string_value_fields


def query_discovery(settings, bundle, query, workspace=None):
    offset = query.get("offset", 0)
    limit = min(query.get("limit", 100), settings.max_page_size)
    with SortedPage(settings, offset, limit, workspace) as page:
        return _query_discovery(settings, bundle, query, page)


def _query_discovery(settings, bundle, query, page):
    operation = query["operation"]
    sensitive = query.get("case_sensitive", True)
    needle = query.get("value") or ""
    if not sensitive:
        needle = needle.lower()
    strings = operation == "search_strings"
    member_match = query.get("member_match", "descriptor")
    exact_name = member_match == "exact_name"
    names = exact_name or member_match == "name"
    requested_entry = query.get("dex_entry") if exact_name else None
    prefix = query.get("prefix")
    prefix_case_sensitive = query.get("prefix_case_sensitive", True)
    if prefix and not prefix_case_sensitive:
        prefix = prefix.lower()
    found_entry = False
    for entry, dex in dex_entries(bundle, entry=requested_entry):
        found_entry = True
        if strings:
            for index in range(dex.tables[0][0]):
                value = dex.string(index)
                if needle in (value if sensitive else value.lower()):
                    page.add(
                        (utf16_key(entry), b"", index),
                        {"dex_entry": entry, **string_value_fields(settings, index, value)},
                    )
            continue
        for owner, cls in dex.classes():
            if query.get("class_name") and query["class_name"] != owner:
                continue
            if operation == "search_classes":
                if prefix and not (owner if prefix_case_sensitive else owner.lower()).startswith(
                    prefix
                ):
                    continue
                dotted = owner[1:-1].replace("/", ".")
                candidates = (owner, dotted) if sensitive else (owner.lower(), dotted.lower())
                if any(needle in candidate for candidate in candidates):
                    page.add((utf16_key(owner), b"", 0), {"class_name": owner, "dex_entry": entry})
                continue
            fields, methods = dex.members(cls)
            for descriptor, flags, *_ in fields if query["kind"] == "field" else methods:
                name = descriptor.split("->", 1)[1].split(
                    ":" if query["kind"] == "field" else "(", 1
                )[0]
                matched = name if names else descriptor
                matched = matched if sensitive else matched.lower()
                matches = needle == matched if exact_name else needle in matched
                if not matches:
                    continue
                row = {"kind": query["kind"], "descriptor": descriptor, "dex_entry": entry}
                if names:
                    row.update(class_name=owner, name=name, access_flags=flags)
                page.add((utf16_key(owner), utf16_key(descriptor), 0), row)
    if requested_entry is not None and not found_entry:
        return {"status": "error", "code": "dex_entry_not_found", "dex_entry": requested_entry}
    result = {
        "status": "ok",
        "backend": "native-dex-discovery",
        "backend_version": "1",
        "instruction_scan_complete": False,
        "scan_errors": 0,
        "runtime_target_resolution": "not_performed",
        "match_semantics": ("case_sensitive" if sensitive else "case_insensitive")
        + ("_literal_equality_of_" if exact_name else "_literal_substring_of_")
        + (
            "string_value"
            if strings
            else "class_descriptor_or_dotted_name"
            if operation == "search_classes"
            else "member_name"
            if names
            else "full_descriptor"
        ),
        "scope": "string_pool_in_supplied_files" if strings else "declarations_in_supplied_files",
        "total": page.total,
        "items": page.items(),
    }
    return page_result(result, query, settings)
