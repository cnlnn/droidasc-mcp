"""Bounded DEX revision comparison and redacted string-pool candidates, without Java."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .declaration_diff import compare_attributes, compare_identities
from .dex_provenance import public_dex_metadata
from .method_inventory_diff import compare as compare_method_inventory
from .method_locations import compare as compare_method_locations
from .native_dex import InvalidDex, dex_entries, page_result
from .native_string_values import inline_string_omission
from .reference_page import DEX_PAGE_BYTES

PATTERNS = {
    "all",
    "aws_access_key_id",
    "github_classic_token",
    "google_api_key",
    "private_key_marker",
    "credential_assignment",
    "jwt_like",
}


def query_review(settings, bundle, common, query, workspace):
    if query["operation"] == "revision_diff":
        other = Path(query["other_prepared_root"])
        with (other / "prepared.json").open("rb") as sidecar:
            encoded = sidecar.read(settings.max_output_bytes + 1)
        if len(encoded) > settings.max_output_bytes:
            return {"status": "error", "code": "metadata_limit"}
        metadata = json.loads(encoded)["common"]
        if metadata["engine_version"] != common["engine_version"]:
            return {"status": "error", "code": "engine_changed"}
        metadata = public_dex_metadata(
            metadata, settings.max_output_bytes, encoded_size=len(encoded), share=4
        )
        try:
            candidate = other / "analysis.apk"
            if query.get("comparison") == "declaration_attributes":
                result = compare_attributes(settings, workspace, bundle, candidate, query)
            elif query.get("comparison") == "method_instructions":
                result = compare_method_inventory(settings, workspace, bundle, candidate, query)
            elif query.get("comparison") == "method_locations":
                result = compare_method_locations(bundle, candidate, query)
            else:
                result = compare_identities(settings, workspace, bundle, candidate, query)
        except InvalidDex as exc:
            diagnostic = {
                "method_instructions": "invalid_code_metadata",
                "method_locations": "invalid_code_metadata",
                "declaration_attributes": "invalid_declaration_metadata",
            }.get(query.get("comparison"))
            if not diagnostic:
                raise
            result = {
                "status": "error",
                "code": "inventory_or_scan_error",
                "diagnostic": diagnostic,
                "message": str(exc),
            }
        for side, evidence in (("old_", common), ("new_", metadata)):
            for key in (
                "input_id",
                "artifact_sha256",
                "artifact_path",
                "dex_origin",
                "sources",
                "source_inventory",
            ):
                if key in evidence:
                    result[side + key] = evidence[key]
    else:
        result = _secrets(bundle, query, settings)
    page = page_result(result, query, settings)
    if query["operation"] == "secret_candidates" and page["has_more"]:
        page["next_offset"] = page["offset"] + len(page["items"])
    return page


EXPRESSIONS = {
    "aws_access_key_id": r"(?<![A-Z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])",
    "github_classic_token": r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{36}(?![A-Za-z0-9])",
    "google_api_key": r"(?<![A-Za-z0-9_])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9_-])",
    "private_key_marker": r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
    "credential_assignment": (
        r"(?i)(?:api[_-]?key|client[_-]?secret|access[_-]?token|"
        r"""secret|password|token)(?u:\s*)[:=](?u:\s*)["']?((?u:[^\s'"]{8,}))"""
    ),
    "jwt_like": (
        r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\."
        r"[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
    ),
}
COMPILED = {name: re.compile(pattern, re.ASCII) for name, pattern in EXPRESSIONS.items()}


def _utf16_length(text):
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "surrogatepass")) // 2


def _secrets(bundle, query, settings):
    total = scanned = size = page_bytes = 0
    page_full = False
    items = []
    offset, limit = query["offset"], query["limit"]
    maximum = min(DEX_PAGE_BYTES, settings.max_output_bytes)
    include_values = query.get("include_values", False)
    for entry, dex in dex_entries(bundle):
        for index in range(dex.tables[0][0]):
            value = dex.string(index)
            scanned += 1
            size += len(value.encode("utf-8", "replace"))
            if scanned > 2_000_000 or size > query["max_scan_bytes"]:
                return {
                    "status": "error",
                    "code": "inventory_or_scan_error",
                    "diagnostic": "secret_scan_limit",
                }
            for name, pattern in COMPILED.items():
                if query["pattern"] not in {"all", name}:
                    continue
                group = 1 if name == "credential_assignment" else 0
                previous_start = start_utf16 = 0
                for match in pattern.finditer(value):
                    if not page_full and offset <= total < offset + limit:
                        start = match.start(group)
                        start_utf16 += _utf16_length(value[previous_start:start])
                        previous_start = start
                        token = match.group(group)
                        row = {
                            "pattern": name,
                            "dex_entry": entry,
                            "string_index": index,
                            "utf16_offset": start_utf16,
                            "length_utf16": _utf16_length(token),
                            "candidate_character_offset": start,
                            "candidate_characters": len(token),
                            "candidate_sha256": hashlib.sha256(
                                token.encode("utf-8", "replace")
                            ).hexdigest(),
                            "redacted": "[REDACTED]",
                            "confidence": "candidate",
                        }
                        if include_values:
                            omission = inline_string_omission(settings, token)
                            if omission is None:
                                row["value"] = token
                            else:
                                row["value_omitted"] = omission
                        page_bytes += len(json.dumps(row)) + 2
                        if items and page_bytes > maximum:
                            page_full = True
                        else:
                            items.append(row)
                    total += 1
    return {
        "status": "ok",
        "items": items,
        "total": total,
        "scanned_strings": scanned,
        "scanned_utf8_bytes": size,
        "skipped_oversize_strings": 0,
        "capped_pattern_string_pairs": 0,
        "coverage_complete": True,
        "scope": "dex_string_pool_fixed_patterns_only",
        "values_included": include_values,
        "credential_validity": "not_checked",
        "instruction_use_sites": "not_resolved",
        "pattern_version": 3,
    }
