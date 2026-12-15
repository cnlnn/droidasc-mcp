"""ASC source-token links, paged in source lines with code-point span provenance."""

import hashlib
import json
import zipfile
from contextlib import redirect_stdout, suppress
from itertools import accumulate

from .response_limits import DEFAULT_RESPONSE_BYTES
from .worker_errors import DroidAscError, response_limit

_LINK_FIELDS = ("start", "end", "kind", "declaring_class", "name", "descriptor", "declaration")
LINK_TEXT_FIELDS = ("declaring_class", "name", "descriptor")


def query_source_metadata(settings, bundle, entry, query, *, header, snapshot_root=None):
    from droidasc.asc_client.asc_handler import AscHandler

    from .dex_worker import BoundedText

    with zipfile.ZipFile(bundle) as archive:
        data = archive.read(entry)
    with BoundedText(65536) as logs, redirect_stdout(logs):
        source, references = AscHandler().getclass_with_metadata(data, query["class_name"])
    encoded = source.encode()
    if len(encoded) > settings.max_output_bytes:
        raise DroidAscError("Decompiled metadata source exceeds configured stream limit")
    if snapshot_root is not None:
        export_snapshot(snapshot_root, encoded, references, settings.max_output_bytes)
    base = {
        **header,
        "status": "ok",
        "backend": "droidasc-source-metadata",
        "class_name": query["class_name"],
        "dex_entry": entry,
        "source_sha256": hashlib.sha256(encoded).hexdigest(),
        "span_unit": "unicode_code_points",
        "reference_semantics": "decompiler_token_links_not_instruction_xrefs",
    }
    offset, limit = query["offset"], query["limit"]
    if query.get("page_unit") == "characters":
        return character_source_view(base, source, references, query, settings.max_output_bytes)
    return {
        **base,
        **source_page(
            source.splitlines(keepends=True),
            references,
            offset=offset,
            limit=min(limit, settings.max_page_size),
        ),
    }


def query_method_pseudocode(settings, bundle, entry, query, *, header):
    """Use the exact rebuilt method ID, not DAD's display-form prototype."""
    from droidasc.asc_client import asc_handler

    from .dex_worker import BoundedText, engine_version
    from .native_dex import Dex

    owner, descriptor = query["class_name"], query["method_descriptor"]
    base = {
        **header,
        "class_name": owner,
        "method_descriptor": descriptor,
        "dex_entry": entry,
        "backend": "droidasc-dad",
        "backend_version": engine_version(),
    }
    with zipfile.ZipFile(bundle) as archive:
        data = archive.read(entry)
    try:
        with BoundedText(settings.max_output_bytes) as logs, redirect_stdout(logs):
            # Use ASC's import shim and minimal-DEX reconstruction, as for class source.
            asc_handler._lazy_import()
            from droidasc.asc_core.core.dex.dex_manager import DexManager
            from droidasc.asc_core.utils import decompiler

            rebuilt = bytes(DexManager(memoryview(data), debug=False).extract_and_rebuild(owner))
            dex = decompiler.DEX(rebuilt)
            cls = decompiler.decompile.DvClass(dex.get_class(owner), decompiler.Analysis(dex))
            identities = Dex(rebuilt)
            matches = [
                i
                for i, method in enumerate(cls.methods)
                if identities.method(method.get_method_idx()) == descriptor
            ]
            if len(matches) != 1:
                return {
                    **base,
                    "status": "error",
                    "code": "ambiguous_method" if matches else "method_not_found",
                }
            cls.process_method(matches[0])
            source = cls.methods[matches[0]].get_source()
    except (ImportError, AttributeError, ValueError, TypeError, IndexError, KeyError) as exc:
        raise DroidAscError("ASC could not render the selected method") from exc
    if not source or not source.strip():
        return {**base, "status": "error", "code": "pseudocode_unavailable"}
    if len(source.encode()) > settings.max_output_bytes:
        return {**base, **response_limit()}
    page = source_page(
        source.splitlines(keepends=True),
        None,
        offset=query["offset"],
        limit=min(query["limit"], settings.max_page_size),
    )
    return bounded_source_page(
        {
            **base,
            **page,
            "status": "ok",
            "format": "pseudocode",
            "source_sha256": _source_digest(source),
            "span_unit": "unicode_code_points",
            "fell_back": False,
            "fallback_reason": "",
        },
        settings.max_output_bytes,
    )


def query_class_smali(settings, bundle, entry, query, workspace, *, header, snapshot_path=None):
    from .method_backend import render_class_smali

    name = query["class_name"]
    result, source = render_class_smali(
        settings,
        bundle,
        entry,
        name,
        query.get("debug_info", False),
        workspace,
        **({"output_path": snapshot_path} if snapshot_path is not None else {}),
    )
    base = {**header, **result, "class_name": name, "dex_entry": entry}
    if source is None:
        return base
    base.update(
        source_scope="single_dex_class",
        source_sha256=_source_digest(source),
        span_unit="unicode_code_points",
    )
    offset, limit = query["offset"], query["limit"]
    if query.get("page_unit") == "characters":
        return character_source_page(
            base, source, None, offset=offset, limit=limit, maximum=settings.max_output_bytes
        )
    page = source_page(
        source.splitlines(keepends=True),
        None,
        offset=offset,
        limit=min(limit, settings.max_page_size),
    )
    return bounded_source_page({**base, **page}, settings.max_output_bytes)


def source_page(lines, references, *, offset, limit):
    start = sum(map(len, lines[:offset]))
    shown = "".join(lines[offset : offset + limit])
    end = start + len(shown)
    more = offset + limit < len(lines)
    page = {
        "source": shown,
        "source_start": start,
        "source_end": end,
        "total": len(lines),
        "offset": offset,
        "limit": limit,
        "has_more": more,
        "truncated": more,
        "next_offset": offset + limit if more else None,
    }
    if references is not None:
        page["member_references"] = [
            dict(zip(_LINK_FIELDS, row, strict=True)) for row in references if start <= row[0] < end
        ]
    return page


def source_line_limit():
    return {
        **response_limit(),
        "message": "A source line does not fit; restart with page_unit=characters and offset=0",
        "retry_page_unit": "characters",
    }


def character_source_view(base, source, references, query, maximum):
    offset, limit = query["offset"], query["limit"]
    index = query.get("link_index")
    if index is None:
        return character_source_page(
            base, source, references, offset=offset, limit=limit, maximum=maximum
        )
    if index >= len(references):
        return {**base, "status": "error", "code": "source_link_not_found"}
    field = query.get("link_field", "name")
    value = references[index][_LINK_FIELDS.index(field)]
    return character_source_page(
        {
            **base,
            "link_index": index,
            "link_field": field,
            "link_value_sha256": _source_digest(value),
        },
        value,
        None,
        offset=offset,
        limit=limit,
        maximum=maximum,
        content="link_value",
    )


def _source_digest(value):
    digest = hashlib.sha256()
    block = 64 * 1024
    for start in range(0, len(value), block):
        digest.update(value[start : start + block].encode())
    return digest.hexdigest()


def _character_links(references, start, end, field_budget):
    for index, row in enumerate(references):
        if not start <= row[0] < end:
            continue
        link = dict(zip(_LINK_FIELDS, row, strict=True))
        paged_fields = []
        for field in LINK_TEXT_FIELDS:
            value = link[field]
            if len(value) * 12 + 2 > field_budget and len(json.dumps(value)) > field_budget:
                del link[field]
                paged_fields.append(
                    {"field": field, "characters": len(value), "sha256": _source_digest(value)}
                )
        if paged_fields:
            link.update(link_index=index, paged_fields=paged_fields)
        yield link


def character_source_page(base, source, references, *, offset, limit, maximum, content="source"):
    total = len(source)
    start = min(offset, total)
    maximum = min(DEFAULT_RESPONSE_BYTES, maximum) - 1
    # The session owner appends its handle after the worker returns.
    budget = maximum - 128
    count = min(limit, total - start, max(0, budget))
    links = (
        None
        if references is None
        else list(_character_links(references, start, start + count, budget // 4))
    )

    def page(length, *, byte_limited=False):
        end = start + length
        result = {
            **base,
            content: source[start:end],
            "span_unit": "unicode_code_points",
            "page_unit": "characters",
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": end < total,
            "truncated": end < total,
            "next_offset": end if end < total else None,
        }
        if content == "source":
            result.update(source_start=start, source_end=end)
        if links is not None:
            # Return the whole link once, even when the referenced token crosses a page.
            result["member_references"] = [link for link in links if link["start"] < end]
        if byte_limited:
            result.update(page_limited_by="response_bytes", response_byte_limit=maximum)
        return result

    result = page(count, byte_limited=count < min(limit, total - start))
    if len(json.dumps(result)) <= budget and (count or start == total):
        return result
    lo, hi, best = 1, count - 1, None
    while lo <= hi:
        middle = (lo + hi) // 2
        candidate = page(middle, byte_limited=True)
        if len(json.dumps(candidate)) <= budget:
            best, lo = candidate, middle + 1
        else:
            hi = middle - 1
    return best if best is not None else response_limit()


def bounded_source_page(result, maximum):
    if (
        result.get("status") != "ok"
        or "source_start" not in result
        or result.get("page_unit") == "characters"
    ):
        return result
    # The supervised worker writes one final newline, outside the JSON envelope.
    maximum = min(DEFAULT_RESPONSE_BYTES, maximum) - 1
    if len(json.dumps(result).encode()) <= maximum:
        return result

    source = result["source"]
    ends = tuple(accumulate(map(len, source.splitlines(keepends=True))))
    if not ends:
        return response_limit()
    base = {
        **result,
        "has_more": True,
        "truncated": True,
        "page_limited_by": "response_bytes",
        "response_byte_limit": maximum,
    }
    start, offset = result["source_start"], result["offset"]
    # A prefix contains complete source lines and every token anchored before its end.
    lo, hi, best = 1, len(ends) - 1, None
    while lo <= hi:
        count = (lo + hi) // 2
        end = start + ends[count - 1]
        prefix = {
            **base,
            "source": source[: ends[count - 1]],
            "source_end": end,
            "next_offset": offset + count,
        }
        if "member_references" in result:
            prefix["member_references"] = [
                row for row in result["member_references"] if row["start"] < end
            ]
        if len(json.dumps(prefix).encode()) <= maximum:
            best, lo = prefix, count + 1
        else:
            hi = count - 1
    return source_line_limit() if best is None else best


def export_snapshot(root, source, references, budget):
    from .dex_worker import DexInputError, write_json_bounded

    if len(source) > budget:
        return
    partial = root / "source.partial"
    refs = root / "source-refs.partial"
    try:
        if references is not None:
            write_json_bounded(refs, references, budget - len(source))
        with partial.open("xb") as stream:
            stream.write(source)
        if references is not None:
            refs.replace(root / "source-refs.json")
        partial.replace(root / "source.txt")
    except (DexInputError, OSError):
        for path in (partial, refs, root / "source.txt", root / "source-refs.json"):
            with suppress(OSError):
                path.unlink()
