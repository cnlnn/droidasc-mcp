"""Typed DEX values and byte-bounded static invoke-custom argument pages."""

import json
from collections import defaultdict
from contextlib import closing

from .dex_dynamic_operands import (
    ANNOTATION,
    ARRAY,
    BOOLEAN,
    CALL_SITE_OPS,
    ENUM,
    FIELD,
    HANDLE_TYPES,
    METHOD,
    METHOD_HANDLE,
    METHOD_TYPE,
    NULL,
    SCALARS,
    STRING,
    TYPE,
    DynamicOperands,
)
from .native_dex import DYNAMIC_NAMES, InvalidDex, dex_entries, page_result
from .native_string_values import inline_string_omission, string_value_fields
from .reference_page import DEX_PAGE_BYTES

VALUE_KINDS = {
    0x00: "byte",
    0x02: "short",
    0x03: "char",
    0x04: "int",
    0x06: "long",
    0x10: "float",
    0x11: "double",
    METHOD_TYPE: "method_type",
    METHOD_HANDLE: "method_handle",
    STRING: "string",
    TYPE: "type",
    FIELD: "field",
    METHOD: "method",
    ENUM: "enum",
    ARRAY: "array",
    ANNOTATION: "annotation",
    NULL: "null",
    BOOLEAN: "boolean",
}


class EncodedValueView:
    def __init__(self, settings, dex):
        self.settings, self.dex = settings, dex
        self.operands = DynamicOperands(dex)

    def _string(self, index):
        # A page combines the header, a row and provenance under one byte budget.
        return string_value_fields(self.settings, index, self.dex.string(index), byte_fraction=8)

    def _reference(self, index, text):
        fields = {"reference_index": index}
        omission = inline_string_omission(self.settings, text, byte_fraction=8)
        if omission is None:
            fields["reference_descriptor"] = text
        else:
            fields["reference_descriptor_omitted"] = omission
        return fields

    def _handle(self, index):
        kind, target = self.operands.handle_reference(index)
        field = kind < 4
        return {
            "handle_index": index,
            "handle_kind": HANDLE_TYPES[kind],
            "reference_kind": "field" if field else "method",
            **self._reference(target, self.dex.field(target) if field else self.dex.method(target)),
        }

    def value_row(self, node):
        index, parent, ordinal, name, kind, value = node[:6]
        row = {
            "index": index,
            "parent_index": parent,
            "ordinal": ordinal,
            "kind": VALUE_KINDS[kind],
        }
        if name is not None:
            row["annotation_element"] = self._string(name)
        if kind == ARRAY:
            row["child_count"] = value
        elif kind == ANNOTATION:
            target, row["child_count"] = value
            row.update(self._reference(target, self.dex.type(target)))
        elif kind == STRING:
            row.update(self._string(value))
        elif kind == BOOLEAN:
            row["boolean_value"] = bool(value)
        elif kind in SCALARS:
            width = SCALARS[kind] * 2
            row["bits_hex"] = f"0x{value & ((1 << (4 * width)) - 1):0{width}x}"
            if kind not in (0x10, 0x11):
                row["value"] = str(value)
        elif kind == METHOD_HANDLE:
            row["method_handle"] = self._handle(value)
        elif kind != NULL:
            resolver = {
                TYPE: self.dex.type,
                FIELD: self.dex.field,
                METHOD: self.dex.method,
                ENUM: self.dex.field,
                METHOD_TYPE: self.dex.proto,
            }[kind]
            row.update(self._reference(value, resolver(value)))
        return row


class CallSiteView(EncodedValueView):
    def handle_operand(self, index):
        base = {"handle_index": index, "index_scope": "analyzed_dex"}
        try:
            return {**base, "status": "ok", **self._handle(index)}
        except InvalidDex as exc:
            return {**base, "status": "invalid", "message": str(exc)}

    def definition(self, index):
        header = self.operands.site_header(index)
        self.operands.bootstrap_method(header.handle_index)
        bootstrap = self._handle(header.handle_index)
        prototype = self._reference(header.prototype_index, self.dex.proto(header.prototype_index))
        return header, {
            "status": "ok",
            "call_site_index": index,
            "index_scope": "analyzed_dex",
            "bootstrap": bootstrap,
            "invoked_name": self._string(header.name_index),
            "invoked_prototype": prototype,
            "argument_count": header.argument_count,
        }

    def summary(self, index):
        try:
            return self.definition(index)[1]
        except InvalidDex as exc:
            return {
                "status": "invalid",
                "call_site_index": index,
                "index_scope": "analyzed_dex",
                "message": str(exc),
            }

    def _argument_terms(self, node):
        _, _, _, name, kind, value = node
        dex = self.dex
        if name is not None:
            yield "annotation_element", dex.string(name)
        if kind == METHOD_HANDLE:
            handle, target = self.operands.handle_reference(value)
            yield (
                "argument_value",
                HANDLE_TYPES[handle]
                + "@"
                + (dex.field(target) if handle < 4 else dex.method(target)),
            )
        elif kind in SCALARS:
            width = SCALARS[kind] * 2
            yield "argument_value", f"0x{value & ((1 << (4 * width)) - 1):0{width}x}"
            if kind not in (0x10, 0x11):
                yield "argument_value", str(value)
        elif kind == ANNOTATION:
            yield "argument_value", dex.type(value[0])
        elif kind == BOOLEAN:
            yield "argument_value", "true" if value else "false"
        elif kind == NULL:
            yield "argument_value", "null"
        elif kind != ARRAY:
            resolve = {
                STRING: dex.string,
                TYPE: dex.type,
                METHOD_TYPE: dex.proto,
                METHOD: dex.method,
                FIELD: dex.field,
                ENUM: dex.field,
            }[kind]
            yield "argument_value", resolve(value)

    def match(self, index, needle, sensitive):
        """Match decoded values, even when the corresponding response text must be indirect."""
        header = self.operands.site_header(index)
        bootstrap = self.operands.bootstrap_method(header.handle_index)

        def contains(text):
            return needle in (text if sensitive else text.lower())

        for field, text in (
            ("bootstrap", self.dex.method(bootstrap)),
            ("invoked_name", self.dex.string(header.name_index)),
            ("invoked_prototype", self.dex.proto(header.prototype_index)),
        ):
            if contains(text):
                return {"field": field}
        for node in self.operands.argument_nodes(header):
            for field, text in self._argument_terms(node):
                if contains(text):
                    return {"field": field, "argument_index": node[0]}
        return None

    def argument_page(self, result, query, index):
        try:
            header, summary = self.definition(index)
            offset = query["offset"]
            limit = min(query["limit"], self.settings.max_page_size)
            maximum = min(self.settings.max_output_bytes, DEX_PAGE_BYTES)
            rows, total, used = [], 0, 0
            for node in self.operands.argument_nodes(header):
                total += 1
                if node[0] < offset or len(rows) == limit or used >= maximum:
                    continue
                row = self.value_row(node)
                used += len(json.dumps(row)) + 2
                if used < maximum:
                    rows.append(row)
        except InvalidDex as exc:
            return {**result, "status": "error", "code": "invalid_call_site", "message": str(exc)}
        page = page_result(
            {
                **result,
                "items": rows,
                "total": total,
                "call_site": summary,
                "argument_index_unit": "preorder_nodes",
            },
            query,
            self.settings,
        )
        if page["has_more"]:
            page["next_offset"] = offset + len(rows)
        return page


def call_site_diagnostics(settings, bundle, rows):
    """Join selected diagnostics to original code; persistent indexes stay engine-neutral."""
    entries = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for row in rows:
        if row.get("opcode") not in ("invoke-custom", "invoke-custom/range"):
            continue
        caller = row["caller"]
        entries[row["dex_entry"]][caller.split("->", 1)[0]][caller][row["instruction_offset"]] = row
    for entry, owners in entries.items():
        with closing(dex_entries(bundle, entry=entry)) as source:
            for _, dex in source:
                view = CallSiteView(settings, dex)
                for owner, cls in dex.classes(ordered=False):
                    callers = owners.get(owner)
                    if callers is None:
                        continue
                    for method, _, code in dex.raw_members(cls)[1]:
                        sites = callers.get(dex.method(method))
                        if not sites:
                            continue
                        last = max(sites)
                        for position, address, op in dex.instructions(code):
                            if address > last:
                                break
                            row = sites.get(address)
                            if row and op in CALL_SITE_OPS and row["opcode"] == DYNAMIC_NAMES[op]:
                                yield row, view.summary(dex.u16(position + 2))
