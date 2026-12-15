"""Exact reverse lookup of explicitly encoded DEX dynamic operand references."""

from contextlib import closing

from .dex_dynamic_operands import (
    ANNOTATION,
    CALL_SITE_OPS,
    ENUM,
    FIELD,
    HANDLE_TYPES,
    METHOD,
    METHOD_HANDLE,
    METHOD_TYPE,
    STRING,
    TYPE,
    DynamicOperands,
)
from .native_dex import InvalidDex, dex_entries, page_result

_NAMES = {
    0xFA: "invoke-polymorphic",
    0xFB: "invoke-polymorphic/range",
    0xFC: "invoke-custom",
    0xFD: "invoke-custom/range",
    0xFE: "const-method-handle",
    0xFF: "const-method-type",
}


class _Lookup:
    def __init__(self, dex, kind, target):
        self.dex, self.kind, self.target = dex, kind, target
        self.operands = DynamicOperands(dex)
        self.resolve = {
            "method": dex.method,
            "field": dex.field,
            "type": dex.type,
            "prototype": dex.proto,
        }

    def reference(self, kind, index, relation, **location):
        descriptor = self.resolve[kind](index)
        if kind == self.kind and descriptor == self.target:
            yield {"reference_index": index, "relation": relation, **location}

    def handle(self, index, relation, **location):
        handle, target = self.operands.handle_reference(index)
        yield from self.reference(
            "field" if handle < 4 else "method",
            target,
            relation,
            handle_index=index,
            handle_kind=HANDLE_TYPES[handle],
            **location,
        )

    def prototype(self, index, relation, **location):
        yield from self.reference("prototype", index, relation, **location)
        if self.kind != "type":
            return
        dex = self.dex
        pos = dex.item(2, index)
        yield from self.reference(
            "type",
            dex.u32(pos + 4),
            relation,
            prototype_index=index,
            prototype_component="return",
            **location,
        )
        params = dex.u32(pos + 8)
        if params:
            count = dex.u32(params)
            dex.check(params + 4, 2 * count)
            for i in range(count):
                yield from self.reference(
                    "type",
                    dex.u16(params + 4 + 2 * i),
                    relation,
                    prototype_index=index,
                    prototype_component="parameter",
                    parameter_index=i,
                    **location,
                )

    def site(self, index):
        header = self.operands.site_header(index)
        self.operands.bootstrap_method(header.handle_index)
        self.dex.string(header.name_index)
        where = {"call_site_index": index}
        yield from self.handle(header.handle_index, "bootstrap_handle", **where)
        yield from self.prototype(header.prototype_index, "invoked_prototype", **where)
        for arg, _, _, name, tag, val in self.operands.argument_nodes(header):
            if name is not None:
                self.dex.string(name)
            argument = {**where, "argument_index": arg}
            if tag == METHOD_TYPE:
                yield from self.prototype(val, "argument_prototype", **argument)
            elif tag == METHOD_HANDLE:
                yield from self.handle(val, "argument_handle", **argument)
            elif tag == METHOD:
                yield from self.reference("method", val, "argument_method", **argument)
            elif tag == FIELD:
                yield from self.reference("field", val, "argument_field", **argument)
            elif tag == ENUM:
                yield from self.reference("field", val, "argument_enum", **argument)
            elif tag == TYPE:
                yield from self.reference("type", val, "argument_type", **argument)
            elif tag == ANNOTATION:
                yield from self.reference("type", val[0], "argument_annotation_type", **argument)
            elif tag == STRING:
                self.dex.string(val)

    def instruction(self, pos, op):
        if op in CALL_SITE_OPS:
            yield from self.site(self.dex.u16(pos + 2))
        elif op == 0xFE:
            yield from self.handle(self.dex.u16(pos + 2), "constant_handle")
        elif op == 0xFF:
            yield from self.prototype(self.dex.u16(pos + 2), "constant_prototype")
        else:
            yield from self.prototype(self.dex.u16(pos + 6), "polymorphic_prototype")


def query_dynamic_references(settings, bundle, query):
    offset, limit = query["offset"], min(query["limit"], settings.max_page_size)
    kind, target = query["dynamic_reference_kind"], query["value"]
    items, total, errors, scanned = [], 0, 0, 0
    with closing(dex_entries(bundle)) as entries:
        for entry, dex in entries:
            if dex.version < 38:
                continue
            lookup = _Lookup(dex, kind, target)
            for _, cls in dex.classes():
                for method, _, code in dex.ordered_methods(dex.raw_members(cls)[1]):
                    caller = None
                    for pos, address, op in dex.instructions(code):
                        if op not in _NAMES:
                            continue
                        scanned += 1
                        visible, count = [], 0
                        try:
                            for row in lookup.instruction(pos, op):
                                if offset <= total + count < offset + limit:
                                    visible.append(row)
                                count += 1
                        except InvalidDex:
                            errors += 1
                            continue
                        total += count
                        if not visible:
                            continue
                        if caller is None:
                            caller = dex.method(method)
                        items.extend(
                            {
                                **row,
                                "caller": caller,
                                "dex_entry": entry,
                                "instruction_offset": address,
                                "opcode": _NAMES[op],
                            }
                            for row in visible
                        )
    return page_result(
        {
            "status": "ok",
            "backend": "native-dex-dynamic-references",
            "items": items,
            "total": total,
            "offset_unit": "code_units_from_method_start",
            "index_scope": "analyzed_dex",
            "argument_index_unit": "preorder_nodes",
            "reference_kind": kind,
            "reference_semantics": "exact_static_dynamic_operand",
            "scan_errors": errors,
            "scanned_dynamic_instructions": scanned,
            "instruction_scan_complete": not errors,
            "runtime_target_resolution": "not_performed",
        },
        query,
        settings,
    )
