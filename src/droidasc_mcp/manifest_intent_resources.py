"""Join declared intent-data references to one physical Android resource table."""

import hashlib
import json
import re
import zipfile

from .archive_errors import ArchiveError
from .manifest import ANDROID, COMPONENTS, attributes

_PATTERNS = ("", "Pattern", "Prefix", "Suffix", "AdvancedPattern")
_PATH_FIELDS = {"path" + suffix for suffix in _PATTERNS}
_DIRECT = _PATH_FIELDS | {"scheme", "host", "port", "mimeType"}
_RELATIVE = _PATH_FIELDS | {
    field + suffix for field in ("query", "fragment") for suffix in _PATTERNS
}
_UNQUALIFIED = re.compile(r"@\*?([^:/@?\s]+)/([^:/@?\s]+)")


def capture_axml(records, element, attribute, parser, index):
    if not attribute.startswith(ANDROID):
        return
    kind = parser.getAttributeValueType(index)
    if kind not in (1, 2, 7, 8):
        # In case a decoder-reported duplicate was overwritten by a literal.
        if element in records:
            records[element].pop(attribute, None)
        return
    bits = parser.getAttributeValueData(index)
    code = (
        "dynamic_resource_reference" if kind in (7, 8) else "theme_attribute" if kind == 2 else None
    )
    records.setdefault(element, {})[attribute] = (f"@0x{bits:08x}", code)


def _reference(ref, package_name, budget):
    from .resource_symbols import parse_resource_references

    if ref.startswith("?"):
        return None, "theme_attribute"
    if ref in {"@null", "@empty", "@0x00000000", "@00000000"}:
        return None, "non_string_resource"
    if match := _UNQUALIFIED.fullmatch(ref):
        if not package_name:
            return None, "manifest_package_missing"
        ref = f"@{package_name}:{match[1]}/{match[2]}"
    try:
        parsed = parse_resource_references([ref], 1, max_output_bytes=budget)[0]
    except ArchiveError as exc:
        return None, "invalid_resource_reference" if exc.code == "invalid_query" else exc.code
    if isinstance(parsed, int):
        if parsed >> 24 == 1:
            return None, "framework_resource"
        return (f"0x{parsed:08x}", parsed), None
    if parsed[0] == "android":
        return None, "framework_resource"
    return (f"{parsed[0]}:{parsed[1]}/{parsed[2]}", parsed), None


def _lookups_row(row):
    if row["status"] != "ok":
        return {"status": "unresolved", "code": row["code"]}
    candidates = []
    for value in row.get("values", ()):
        index = value["configuration_index"]
        config = row["configurations"][index]
        candidate = {"configuration": config, "kind": value["kind"]}
        if value["kind"] in {"string", "styled_string"}:
            candidate["value"] = value["value"]
        elif value["kind"] == "reference":
            candidate["target"] = value["target"]
        candidates.append(candidate)
    has_strings = any("value" in candidate for candidate in candidates)
    if not has_strings:
        code = (
            "resource_alias_not_followed"
            if any(candidate["kind"] == "reference" for candidate in candidates)
            else "non_string_resource"
            if candidates
            else "resource_value_not_declared"
        )
        status = {"status": "unresolved", "code": code}
    elif len(candidates) == 1 and not (
        candidates[0]["configuration"]["qualifiers"]
        or candidates[0]["configuration"]["unrecognized"]
    ):
        status = {"status": "resolved_default"}
    else:
        status = {"status": "configuration_dependent"}
    return {**status, "symbol_name": row["symbol_name"], "candidates": candidates}


def _look_up_component_prefix(references, by_component, lookup):
    def first(count):
        names = dict.fromkeys(
            occurrence["selector"]
            for occurrences in by_component[:count]
            for occurrence in occurrences
        )
        return (
            lookup({name: references[name] for name in names})
            if names
            else ({"status": "not_needed"}, {})
        )

    count = len(by_component)
    table, lookups = first(count)
    if table["status"] != "limited" or count <= 1:
        return count, table, lookups
    lower, upper, best = 1, count - 1, None
    while lower <= upper:
        size = (lower + upper) // 2
        table, lookups = first(size)
        if table["status"] == "limited":
            upper = size - 1
        else:
            lower, best = size + 1, (size, table, lookups)
    # Even one row can exceed the value budget. Keep that raw row and its
    # recovery selector, but leave the other components for continuation.
    return best if best is not None else (1, *first(1))


def attach_intent_resources(root, summary, compiled, *, xml_format, lookup, budget):
    """Enrich only the returned component page, leaving its declarations untouched."""
    package_name = root.get("package")
    app = root.find("application")
    components = [element for element in (() if app is None else app) if element.tag in COMPONENTS]
    references, by_component = {}, []
    selector_cache = {}

    def intent_data(elements, evidence, occurrences, allowed, position):
        for data_index, element in enumerate(elements):
            typed = compiled.get(element, {})
            for attribute, raw in element.attrib.items():
                if not attribute.startswith(ANDROID) or attribute[len(ANDROID) :] not in allowed:
                    continue
                declared = typed.get(attribute)
                if declared is None and xml_format == "text_xml" and raw.startswith(("@", "?")):
                    declared = raw, None
                if declared is None:
                    continue
                ref, code = declared
                row = {"attribute": attribute[len(ANDROID) :], "data_index": data_index, "raw": raw}
                row.update(position)
                if code is None:
                    if ref not in selector_cache:
                        selector_cache[ref] = _reference(ref, package_name, budget)
                    selector, code = selector_cache[ref]
                    if selector is not None:
                        name, value = selector
                        references.setdefault(name, value)
                        row["selector"] = name
                        occurrences.append(row)
                if code is not None:
                    row.update(status="unresolved", code=code)
                evidence.append(row)

    for component in summary["items"]:
        occurrences = []
        element = components[component["source"]["component_index"]]
        for intent, record in zip(
            element.findall("intent-filter"), component["intent_filters"], strict=True
        ):
            evidence = []
            intent_data(intent.findall("data"), evidence, occurrences, _DIRECT, {})
            groups = []
            for index, group in enumerate(intent.findall("uri-relative-filter-group")):
                elements = group.findall("data")
                groups.append(
                    {
                        "declarations": attributes(group),
                        "data": [attributes(data) for data in elements],
                    }
                )
                intent_data(
                    elements, evidence, occurrences, _RELATIVE, {"relative_group_index": index}
                )
            if groups:
                record["uri_relative_filter_groups"] = groups
            if evidence:
                record["resource_evidence"] = evidence
        by_component.append(occurrences)

    count, table, lookups = _look_up_component_prefix(references, by_component, lookup)
    for occurrences in by_component[:count]:
        for row in occurrences:
            match = lookups.get(row["selector"])
            if match is None:
                row.update(status="unresolved", code=table["code"])
            else:
                row.update({field: match[field] for field in ("status", "code") if field in match})
    if count < len(by_component):
        summary.update(
            items=summary["items"][:count],
            has_more=True,
            truncated=True,
            next_offset=summary["offset"] + count,
            page_limited_by="response_bytes",
            response_byte_limit=budget - 1,
        )
    return {
        **summary,
        "intent_resource_scope": "declared_in_artifact_table",
        "intent_resource_table": table,
        "intent_resource_lookups": lookups,
    }


def intent_resource_lookup(archive, entries, *, module, table_budget, reply_budget):
    from .archive_worker import _read, entry_row
    from .resource_symbols import ResourceConfigurations, lookup_resource_references
    from .resource_values import ResourceValues

    if module is not None:
        from . import aab_resource_ids as reader

        kind, path = "aab", f"{module}/resources.pb"
    else:
        from . import arsc_resource_ids as reader

        kind, path = "apk", "resources.arsc"
    scope = {"module": module} if module is not None else {}
    source = None

    def read_table():
        if (info := entries.get(path)) is None:
            return None, {"code": "resource_table_not_found", **scope}
        origin = {"entry": entry_row(info, kind), **scope}
        if info.file_size > table_budget:
            return None, {"code": "resource_table_limit", **origin}
        try:
            data, complete = _read(archive, info, info.file_size)
        except (ArchiveError, zipfile.BadZipFile) as exc:
            code = exc.code if isinstance(exc, ArchiveError) else "invalid_resource_table"
            return None, {"code": code, **origin}
        if not complete:
            return None, {"code": "invalid_resource_table", **origin}
        return data, {
            **origin,
            "table_sha256": hashlib.sha256(data).hexdigest(),
            "crc_verified": True,
        }

    def lookup(refs):
        nonlocal source
        if source is None:
            source = read_table()
        data, origin = source
        if data is None:
            return {"status": "unavailable", **origin}, {}
        values = ResourceValues(
            entries, prefix=f"{module}/" if module else "", max_output_bytes=reply_budget
        )
        configurations = ResourceConfigurations(max_output_bytes=reply_budget)
        try:
            rows = lookup_resource_references(
                data,
                list(refs.values()),
                max_output_bytes=reply_budget,
                file_paths=None,
                resource_references=None,
                style_references=None,
                values=values,
                configurations=configurations,
                lookup_ids=reader.lookup_resource_ids,
                find_named_ids=reader.find_resource_ids_by_names,
            )
        except ArchiveError as exc:
            status = "limited" if exc.code == "response_limit" else "unavailable"
            return {"status": status, "code": exc.code, **origin}, {}
        return {"status": "ok", **origin}, {
            name: _lookups_row(row) for name, row in zip(refs, rows, strict=True)
        }

    return lookup


def bound_intent_resource_page(result, maximum, *, separators):
    """Keep lookup details only for the component prefix that actually fits."""
    from .worker_errors import response_limit

    if len(json.dumps(result, separators=separators)) + 1 <= maximum:
        return result
    lookups = result["intent_resource_lookups"]
    offset, rows = result["offset"], result["items"]

    def project(count):
        items = rows[:count]
        selectors = dict.fromkeys(
            entry["selector"]
            for component in items
            for intent in component["intent_filters"]
            for entry in intent.get("resource_evidence", ())
            if "selector" in entry and entry["selector"] in lookups
        )
        return {
            **result,
            "items": items,
            "intent_resource_lookups": {name: lookups[name] for name in selectors},
            "has_more": True,
            "truncated": True,
            "next_offset": offset + count,
            "page_limited_by": "response_bytes",
            "response_byte_limit": maximum - 1,
        }

    lower, upper, best = 1, len(rows) - 1, None
    while lower <= upper:
        count = (lower + upper) // 2
        candidate = project(count)
        if len(json.dumps(candidate, separators=separators)) + 1 <= maximum:
            lower, best = count + 1, candidate
        else:
            upper = count - 1
    return best if best is not None else response_limit()
