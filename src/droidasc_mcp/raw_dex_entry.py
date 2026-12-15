"""Original standalone DEX bytes through the bounded entry workflow."""

import os

from .archive_errors import ArchiveError
from .archive_worker import (
    KINDS,
    MAX_ARCHIVE_RESOURCE_BYTES,
    MAX_READ_BYTES,
    _bounded_content_page,
    _content_options,
    _content_page,
    _native_libraries,
    _page_bounds,
    page,
    resource_media,
    safe_name,
)


def query_entry(handle, name, query, max_page_size, *, large_page=None):
    operation = query["operation"]
    if operation in {"manifest_summary", "manifest_xml", "signing_inventory"}:
        return {"status": "not_applicable", "code": "unsupported_capability"}
    if operation == "native_libraries":
        return _native_libraries({}, "dex", None, *_page_bounds(query, max_page_size))
    if operation not in {"artifact_inventory", "list_entries", "read_entry"}:
        raise ArchiveError("invalid_query", "Unknown entry operation")
    size = os.fstat(handle.fileno()).st_size
    entry = {
        "path": name,
        "kind": "dex",
        "size_bytes": size,
        "compressed_size_bytes": size,
        "encrypted": False,
        "abi": None,
    }
    common = {"format_validation": "not_performed"}
    if operation == "artifact_inventory":
        if (
            query.get("compare_to") is not None
            or query.get("class_query") is not None
            or query.get("class_prefix") is not None
        ):
            return {"status": "not_applicable", "code": "unsupported_capability"}
        include_summary = query.get("include_summary", False)
        if type(include_summary) is not bool:
            raise ArchiveError("invalid_query", "include_summary must be a boolean")
        return {
            "status": "ok",
            **common,
            "artifact_kind": "dex",
            "selected_module": None,
            "modules": [],
            "dex_entries": [name],
            "jvm_class_count": 0,
            "nested_apk_count": 0,
            "dex_analysis": True,
            "jvm_decompilation": False,
            "split_reconstruction": False,
            "coverage": "standalone_dex_original_inventory",
            **page([entry], *_page_bounds(query, max_page_size)),
            **(
                {
                    "summary": {
                        "entry_count": 1,
                        "native_scope": "not_archive",
                        "native_library_count": 0,
                        "native_abis": [],
                        "native_abi_count": 0,
                        "native_abis_truncated": False,
                    }
                }
                if include_summary
                else {}
            ),
        }
    if operation == "list_entries":
        offset, limit = _page_bounds(query, max_page_size)
        kind, prefix = query.get("kind"), query.get("prefix")
        if kind is not None and kind not in KINDS:
            raise ArchiveError("invalid_query", "Unknown entry kind")
        if prefix is not None and not isinstance(prefix, str):
            raise ArchiveError("invalid_query", "prefix must be a literal string")
        selected = kind in {None, "dex"} and (prefix is None or name.startswith(prefix))
        return {"status": "ok", **common, **page([entry] if selected else [], offset, limit)}
    requested = query.get("entry_path")
    if not isinstance(requested, str):
        raise ArchiveError("invalid_query", "entry_path is required")
    safe_name(requested)
    if requested != name:
        return {"status": "not_applicable", "code": "entry_not_found", "entry_path": requested}
    max_bytes, offset, _ = _content_options(
        query,
        max_page_bytes=MAX_ARCHIVE_RESOURCE_BYTES if large_page is not None else MAX_READ_BYTES,
    )
    handle.seek(min(offset, size))
    data = handle.read(max_bytes + 1)
    if len(data) != min(max_bytes + 1, max(0, size - offset)):
        raise ArchiveError("input_changed", "DEX changed during entry read; retry")
    result = {
        **common,
        **entry,
        **resource_media(),
        "decoded": False,
        "decoding_status": "not_applicable",
    }
    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]
    if large_page is None:
        return {**result, **_content_page(data, offset, truncated)}
    maximum, provenance = large_page
    return {
        **result,
        **_bounded_content_page(data, offset, truncated, {**provenance, **result}, maximum),
    }
