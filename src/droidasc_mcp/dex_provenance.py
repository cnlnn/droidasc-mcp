"""Expose full DEX provenance without repeating large source inventories per page."""

import json

from .reference_page import reference_page
from .response_limits import DEFAULT_RESPONSE_BYTES
from .worker_errors import page_bounds

DEX_SOURCES_RESOURCE = "droidasc://session/{session_id}/sources{?offset,limit}"


def _exceeds_inline_size(value, budget):
    for chunk in json.JSONEncoder().iterencode(value):
        budget -= len(chunk)
        if budget < 0:
            return True
    return False


def public_dex_metadata(metadata, maximum, *, encoded_size=None, share=2):
    sources = metadata.get("sources")
    if not sources or "input_id" not in metadata:
        return metadata
    # Leave space for result rows and, in a revision response, the other input.
    inline = min(maximum, DEFAULT_RESPONSE_BYTES) // share
    large = (
        encoded_size > inline
        if encoded_size is not None
        else _exceeds_inline_size(metadata, inline)
    )
    if not large:
        return metadata
    # Every original dex_entries path is preserved by the Source.container_entry
    # of one or more logical DEX records, including paths in split or AAB inputs.
    return {
        key: value for key, value in metadata.items() if key not in {"sources", "dex_entries"}
    } | {
        "source_inventory": {
            "total": len(sources),
            "input_id": metadata["input_id"],
            "resource_template": DEX_SOURCES_RESOURCE,
        }
    }


def dex_sources_page(info, settings, *, offset, limit, dex_origin=None):
    if type(offset) is not int or type(limit) is not int:
        raise ValueError("offset and limit must be integers")
    offset, limit = page_bounds(offset, limit, settings.max_page_size)
    entries = info["sources"]
    total = len(entries)
    end = min(offset + limit, total)
    more = end < total
    return reference_page(
        {
            "status": "ok",
            "input_id": info["input_id"],
            "total": total,
            "offset": offset,
            "limit": limit,
            "items": entries[offset:end],
            "has_more": more,
            "truncated": more,
            "next_offset": end if more else None,
            **({"dex_origin": dex_origin} if dex_origin is not None else {}),
        },
        settings.max_output_bytes,
    )
