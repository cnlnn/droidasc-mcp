"""Exact DEX method comparison with aligned instruction ranges and code metadata."""

from bisect import bisect_left

from .class_directory import ClassDirectory
from .dex_code_metadata import try_regions
from .dex_dynamic_operands import DynamicOperands
from .instruction_diff import VERSION, fingerprint
from .native_dex import InvalidDex, dex_entries


def _read(bundle, descriptor):
    owner = descriptor.split("->", 1)[0]
    with ClassDirectory(bundle.parent / "owners.sqlite") as owners:
        try:
            entry = owners[owner]
        except KeyError:
            return None
    for _, dex in dex_entries(bundle, entry=entry):
        for class_name, cls in dex.classes(ordered=False):
            if class_name != owner:
                continue
            _, methods = dex.raw_members(cls)
            found = None
            for index, _, code in methods:
                if dex.method(index) != descriptor:
                    continue
                if found is not None:
                    raise InvalidDex("Duplicate selected DEX method declaration")
                tokens = []
                evidence = fingerprint(dex, code, DynamicOperands(dex), tokens=tokens)
                frame = (
                    dict(
                        zip(
                            ("registers", "input_words", "output_words"),
                            (dex.u16(code + i) for i in (0, 2, 4)),
                            strict=True,
                        )
                    )
                    if code
                    else None
                )
                found = {
                    "entry": entry,
                    "evidence": evidence,
                    "frame": frame,
                    "tokens": tokens,
                    "regions": {r[0]: r for r in try_regions(dex, code)} if code else {},
                }
            return found
    raise InvalidDex("Class directory disagrees with snapshot definitions")


def _unique(records, start, end):
    positions = {}
    for index in range(start, end):
        token = records[index][1]
        positions[token] = None if token in positions else index
    return positions


def _anchors(old, new, a, b, c, d):
    left, right = _unique(old, a, b), _unique(new, c, d)
    pairs = [
        (i, right[token])
        for token, i in left.items()
        if i is not None and right.get(token) is not None
    ]
    tails, tail_indices, previous = [], [], []
    for index, (_, j) in enumerate(pairs):
        level = bisect_left(tails, j)
        previous.append(tail_indices[level - 1] if level else None)
        if level == len(tails):
            tails.append(j)
            tail_indices.append(index)
        else:
            tails[level], tail_indices[level] = j, index
    result, index = [], tail_indices[-1] if tail_indices else None
    while index is not None:
        result.append(pairs[index])
        index = previous[index]
    return reversed(result)


def _trim(old, new, a, b, c, d):
    while a < b and c < d and old[a][1] == new[c][1]:
        a, c = a + 1, c + 1
    while a < b and c < d and old[b - 1][1] == new[d - 1][1]:
        b, d = b - 1, d - 1
    return a, b, c, d


def instruction_spans(old, new):
    a, b, c, d = _trim(old, new, 0, len(old), 0, len(new))
    # Unique anchors keep alignment deterministic when repeated instructions are ambiguous.
    for i, j in _anchors(old, new, a, b, c, d) if a < b and c < d else ():
        x, y, z, w = _trim(old, new, a, i, c, j)
        if x < y or z < w:
            yield x, y, z, w
        a, c = i + 1, j + 1
    x, y, z, w = _trim(old, new, a, b, c, d)
    if x < y or z < w:
        yield x, y, z, w


def _span(source, start, end):
    if not source or not source["evidence"]["has_code"]:
        return None
    tokens, units = source["tokens"], source["evidence"]["code_units"]
    return {
        "start_offset": tokens[start][0] if start < len(tokens) else units,
        "end_offset": tokens[end][0] if end < len(tokens) else units,
        "instruction_count": end - start,
    }


def _region(row):
    if row is None:
        return None
    start, length, typed, catch_all = row
    return {
        "start_offset": start,
        "end_offset": start + length,
        "handlers": [
            {"type_descriptor": descriptor, "target_offset": target} for descriptor, target in typed
        ],
        "catch_all_offset": catch_all,
    }


def _changes(old, new):
    left_frame, right_frame = (side["frame"] if side else None for side in (old, new))
    if (left_frame is None) != (right_frame is None):
        yield {"component": "code_presence", "change": "added" if left_frame is None else "removed"}
    elif left_frame != right_frame:
        yield {
            "component": "frame",
            "change": "modified",
            "old_frame": left_frame,
            "new_frame": right_frame,
        }
    left, right = (side["tokens"] if side else [] for side in (old, new))
    for a, b, c, d in instruction_spans(left, right):
        yield {
            "component": "instructions",
            "change": "added" if a == b else "removed" if c == d else "modified",
            "old_span": _span(old, a, b),
            "new_span": _span(new, c, d),
        }
    left, right = (side["regions"] if side else {} for side in (old, new))
    for start in sorted(left.keys() | right.keys()):
        before, after = left.get(start), right.get(start)
        if before != after:
            yield {
                "component": "exception_table",
                "change": "added" if before is None else "removed" if after is None else "modified",
                "old_region": _region(before),
                "new_region": _region(after),
            }


def compare(old_bundle, new_bundle, query):
    descriptor = query["method_descriptor"]
    old, new = (_read(bundle, descriptor) for bundle in (old_bundle, new_bundle))
    if old is None and new is None:
        return {"status": "error", "code": "method_not_found", "method_descriptor": descriptor}
    offset, limit, requested = query["offset"], query["limit"], query["change"]
    counts = {"added": 0, "removed": 0, "modified": 0}
    items, total = [], 0
    for row in _changes(old, new):
        change = row["change"]
        counts[change] += 1
        if requested not in ("all", change):
            continue
        if offset <= total < offset + limit:
            items.append(row)
        total += 1
    method_change = (
        "added"
        if old is None
        else "removed"
        if new is None
        else "modified"
        if any(counts.values())
        else "unchanged"
    )
    return {
        "status": "ok",
        "items": items,
        "total": total,
        "counts": counts,
        "scope": "selected_method_instruction_and_exception_locations",
        "ordering": "frame_then_instruction_spans_then_exception_regions",
        "behavior_comparison": "not_performed",
        "declaration_attributes_comparison": "not_performed",
        "comparison": "method_locations",
        "instruction_fingerprint_version": VERSION,
        "offset_unit": "16_bit_code_units",
        "method_descriptor": descriptor,
        "method_change": method_change,
        "old_dex_entry": old["entry"] if old else None,
        "new_dex_entry": new["entry"] if new else None,
        "old_instructions": old["evidence"] if old else None,
        "new_instructions": new["evidence"] if new else None,
    }
