"""Read exact DEX pool values without requiring one large MCP message."""

import base64
import hashlib
import json
import re
from contextlib import closing

from .native_dex import dex_entries
from .reference_page import DEX_PAGE_BYTES
from .worker_errors import response_limit

_SURROGATE = re.compile(r"[\ud800-\udfff]")
_PREVIEW_CHARACTERS = 160


def _sha256(value):
    digest = hashlib.sha256()
    block = 64 * 1024
    for start in range(0, len(value), block):
        digest.update(value[start : start + block].encode("utf-16-le", "surrogatepass"))
    return digest.hexdigest()


def inline_string_omission(settings, value, *, byte_fraction=1):
    # Leave room for the site and provenance in the enclosing row page.
    maximum = min(settings.max_output_bytes, DEX_PAGE_BYTES) // byte_fraction
    budget = maximum - min(2048, maximum // 2)
    if len(value) + 2 > budget:
        return "response_bytes"
    if _SURROGATE.search(value):
        return "unpaired_surrogate"
    if len(value) * 12 + 2 > budget and len(json.dumps(value)) > budget:
        return "response_bytes"
    return None


def _preview(value):
    return value[:_PREVIEW_CHARACTERS].encode("utf-8", "backslashreplace").decode("utf-8")


def _indirect(index, value):
    return {
        "string_index": index,
        "value_truncated": True,
        "value_preview": _preview(value),
        "value_characters": len(value),
        "value_sha256_utf16le": _sha256(value),
    }


def string_value_fields(settings, index, value, *, byte_fraction=1):
    if inline_string_omission(settings, value, byte_fraction=byte_fraction) is None:
        return {"string_index": index, "value": value}
    return _indirect(index, value)


def string_instruction_fields(settings, index, value, text):
    if inline_string_omission(settings, text) is None and not _SURROGATE.search(value):
        return {"instruction": text}
    return {"instruction": _preview(text) + " ...", **_indirect(index, value)}


def read_dex_string(settings, bundle, common, query):
    entry, index = query["dex_entry"], query["string_index"]
    identity = {"dex_entry": entry, "string_index": index}
    with closing(dex_entries(bundle, entry=entry)) as entries:
        for _, dex in entries:
            if index >= dex.tables[0][0]:
                return {
                    **common,
                    **identity,
                    "status": "error",
                    "code": "string_index_out_of_range",
                }
            value = dex.string(index)
            break
        else:
            return {**common, **identity, "status": "error", "code": "dex_entry_not_found"}
    offset, limit = query["character_offset"], query["max_characters"]
    total = len(value)
    maximum = min(settings.max_output_bytes, DEX_PAGE_BYTES) - 1
    # Sessions append the opaque handle after the prepared worker returns.
    budget = maximum - 128
    # A DEX can contain isolated UTF-16 surrogates, which JSON transports
    # cannot reliably carry as text. Use one reversible encoding for that value.
    encoded = _SURROGATE.search(value) is not None
    metadata = {
        **common,
        **identity,
        "status": "ok",
        "backend": "native-dex-string-value",
        "backend_version": "1",
        "offset_unit": "unicode_code_points",
        "chunk_encoding": "utf16le_base64" if encoded else "text",
        "value_characters": total,
        "value_sha256_utf16le": _sha256(value),
        "offset": offset,
        "limit": limit,
        "response_byte_limit": maximum,
    }

    def page(count):
        chunk = value[offset : offset + count]
        if encoded:
            chunk = base64.b64encode(chunk.encode("utf-16-le", "surrogatepass")).decode("ascii")
        end = offset + count
        return {
            **metadata,
            "chunk": chunk,
            "returned_characters": count,
            "has_more": end < total,
            "next_offset": end if end < total else None,
        }

    count = min(limit, max(0, total - offset), max(0, budget))
    top = page(count)
    if len(json.dumps(top)) <= budget and (count or offset >= total):
        return top
    lo, hi = 1, count - 1
    best = None
    while lo <= hi:
        middle = (lo + hi) // 2
        result = page(middle)
        if len(json.dumps(result)) <= budget:
            best = result
            lo = middle + 1
        else:
            hi = middle - 1
    return best if best is not None else response_limit()
