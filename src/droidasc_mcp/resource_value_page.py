"""Exact, byte-bounded continuations for configured Android resource values."""

import hashlib
import json

from .archive_errors import ArchiveError
from .resource_values import ResourceValues, _identity

_OVERSIZED = (
    "A resource value or member does not fit the response budget; for a string or macro, "
    "read value_part=text (and value_part=spans for a styled string) at the same offsets"
)
_PART_OVERSIZED = "No complete unit of the selected resource value part fits the response budget"


class _PageConfigurations:
    def __init__(self, offset):
        self.offset = offset
        self.count = 0
        self.indices = {}
        self.selected = None

    def add(self, _resource_id, configuration):
        self.count += 1
        if self.count <= self.offset + 1:
            digest = configuration["raw_sha256"]
            index = self.indices.setdefault(digest, len(self.indices))
            if self.count == self.offset + 1:
                self.selected = configuration
                self.indices.clear()
            return index
        return None

    def for_id(self, _resource_id):
        return None


class ResourceValuePage(ResourceValues):
    def __init__(
        self,
        entries,
        *,
        prefix,
        max_output_bytes,
        value_offset,
        member_offset,
        limit,
        value_part=None,
        part_offset=0,
    ):
        super().__init__(entries, prefix=prefix, max_output_bytes=max_output_bytes)
        self.configurations = _PageConfigurations(value_offset)
        self.value_offset = value_offset
        self.member_offset = member_offset
        self.limit = 1 if value_part else limit
        self.value_part = value_part
        self.part_offset = part_offset
        self.part_page = None
        self.value = None
        self.member_total = 0

    def wants_value(self):
        return self.configurations.count == self.value_offset + 1

    def _read_part(self, kind, raw, encoding, *, invalid, spans=()):
        if self.value_part == "spans" and kind != "styled_string":
            raise ArchiveError("invalid_query", "value_part=spans requires a styled string")
        text = self.decode_text(raw, encoding, invalid=invalid)
        length_utf16 = len(text.encode("utf-16-le")) // 2
        field = self.value_part
        if field == "text":
            unit, total = "code_points", len(text)
            data = text[self.part_offset : self.part_offset + self.remaining]
        else:
            unit, total = "spans", 0
            data, used, full = [], 0, False
            for index, raw_span in enumerate(spans):
                total = index + 1
                if index < self.part_offset or full:
                    continue
                span = self.text_span(raw_span, length_utf16, invalid=invalid)
                used += len(json.dumps(span)) + 2
                if used > self.remaining:
                    full = True
                else:
                    data.append(span)
        if self.part_offset > total:
            raise ArchiveError("invalid_query", "part_offset exceeds the selected value part")
        end = self.part_offset + len(data)
        if end == self.part_offset and end < total:
            raise ArchiveError("response_limit", _PART_OVERSIZED)
        self.part_page = {
            "part": field,
            "unit": unit,
            "offset": self.part_offset,
            "total": total,
            "count": len(data),
            "next_offset": end if end < total else None,
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "text_utf16_units": length_utf16,
            field: data,
        }

    def string(self, kind, raw, encoding, *, invalid, spans=()):
        if self.value_part:
            self._read_part(kind, raw, encoding, invalid=invalid, spans=spans)
            return {"kind": kind}
        try:
            return super().string(kind, raw, encoding, invalid=invalid, spans=spans)
        except ArchiveError as exc:
            if exc.code != "response_limit":
                raise
            raise ArchiveError("response_limit", _OVERSIZED) from exc

    def macro(self, raw, *, invalid):
        if self.value_part:
            self._read_part("macro", raw, "utf-8", invalid=invalid)
            return self.compound("macro")
        try:
            return super().macro(raw, invalid=invalid)
        except ArchiveError as exc:
            if exc.code != "response_limit":
                raise
            raise ArchiveError("response_limit", _OVERSIZED) from exc

    def compound(self, compound_type, members=(), *, render_member=_identity, **metadata):
        items = []
        row = {"kind": "compound", "compound_type": compound_type, "members": items, **metadata}
        used, full = len(json.dumps(row)), False
        for ordinal, raw in enumerate(members):
            self.member_total = ordinal + 1
            if ordinal < self.member_offset or len(items) == self.limit or full:
                continue
            try:
                member = render_member(raw)
            except ArchiveError as exc:
                if exc.code != "response_limit" or self.value_part:
                    raise
                full = True
                continue
            used += len(json.dumps(member)) + 2
            if used > self.remaining:
                full = True
            else:
                items.append(member)
        if full and not items:
            raise ArchiveError("response_limit", _OVERSIZED)
        return row

    def add(self, _resource_id, index, row):
        self.value = {"configuration_index": index, **row}

    def for_id(self, _resource_id):
        return None

    def result(self):
        total = self.configurations.count
        page = {"value_offset": self.value_offset, "total_values": total, "next_value_offset": None}
        more_part = False
        if self.value_part:
            if self.part_page is None:
                raise ArchiveError(
                    "invalid_query", "Select a declared string, member string or macro"
                )
            page["part_page"] = self.part_page
            more_part = self.part_page["next_offset"] is not None
            if more_part:
                page.update(
                    page_limited_by="response_bytes", response_byte_limit=self.remaining - 1
                )
        if self.value is None:
            if self.member_offset:
                raise ArchiveError("invalid_query", "member_offset requires a compound value")
            return page
        page.update(configuration=self.configurations.selected, value=self.value)
        if self.value["kind"] == "compound":
            end = self.member_offset + len(self.value["members"])
            more = end < self.member_total
            page.update(
                member_offset=self.member_offset,
                member_limit=self.limit,
                total_members=self.member_total,
                next_member_offset=end if more and not more_part else None,
            )
            if more:
                if len(self.value["members"]) < self.limit:
                    page.update(
                        page_limited_by="response_bytes", response_byte_limit=self.remaining - 1
                    )
                return page
        elif self.member_offset:
            raise ArchiveError("invalid_query", "member_offset requires a compound value")
        if not more_part and self.value_offset + 1 < total:
            page["next_value_offset"] = self.value_offset + 1
        return page


def bound_value_page(result, maximum):
    page = result.get("value_page", {})
    value = page.get("value", {})
    members = value.get("members", ())
    part = page.get("part_page")
    limit = maximum - 1
    if len(json.dumps(result)) <= limit:
        return result

    def prefix(size):
        if part is not None:
            field = part["part"]
            return {
                **result,
                "value_page": {
                    **page,
                    "next_value_offset": None,
                    **({"next_member_offset": None} if "next_member_offset" in page else {}),
                    "part_page": {
                        **part,
                        field: part[field][:size],
                        "count": size,
                        "next_offset": part["offset"] + size,
                    },
                    "page_limited_by": "response_bytes",
                    "response_byte_limit": limit,
                },
            }
        return {
            **result,
            "value_page": {
                **page,
                "value": {**value, "members": members[:size]},
                "next_member_offset": page["member_offset"] + size,
                "next_value_offset": None,
                "page_limited_by": "response_bytes",
                "response_byte_limit": limit,
            },
        }

    lo, hi, best = 1, (part["count"] if part is not None else len(members)) - 1, None
    while lo <= hi:
        size = (lo + hi) // 2
        candidate = prefix(size)
        if len(json.dumps(candidate)) <= limit:
            best, lo = candidate, size + 1
        else:
            hi = size - 1
    return best or {
        "status": "error",
        "code": "response_limit",
        "message": _PART_OVERSIZED if part is not None else _OVERSIZED,
    }
