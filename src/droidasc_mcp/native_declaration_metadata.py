"""Read explicitly encoded DEX declaration metadata, without decompilation."""

from .dex_call_site_view import EncodedValueView
from .dex_dynamic_operands import (
    ANNOTATION,
    ENUM,
    FIELD,
    METHOD,
    METHOD_HANDLE,
    METHOD_TYPE,
    STRING,
    TYPE,
    EncodedNode,
)
from .native_dex import InvalidDex, dex_entries, page_result

_VISIBILITY = ("build", "runtime", "system")
_POOLS = {STRING: 0, TYPE: 1, METHOD_TYPE: 2, FIELD: 3, ENUM: 3, METHOD: 4}


def _context(kind, descriptor, source="annotation", **fields):
    return {
        "declaration_kind": kind,
        "declaration_descriptor": descriptor,
        "metadata_source": source,
        **fields,
    }


class DeclarationMetadata:
    def __init__(self, settings, dex):
        self.dex = dex
        self.view = EncodedValueView(settings, dex)
        if dex.version == 41:
            # Logical 041 offsets address the original physical file, forward only.
            self.start = dex.header_offset + 120
            self.end = len(dex.data)
        else:
            self.start = dex.u32(108)
            self.end = self.start + dex.u32(104)

    def _bounds(self, position, width, *, aligned=False):
        if (
            position < max(112, self.start)
            or position + width > self.end
            or (aligned and position % 4)
        ):
            raise InvalidDex("DEX declaration metadata offset is outside its data section")
        self.dex.check(position, width)

    def _directory(self, offset, cls, fields, methods):
        if not offset:
            return 0, {}, {}, {}
        dex = self.dex
        self._bounds(offset, 16, aligned=True)
        class_set = dex.u32(offset)
        if class_set:
            self._bounds(class_set, 4, aligned=True)
        owner = dex.u32(cls)
        groups = (
            (3, {index for index, _ in fields}, dex.u32(offset + 4)),
            (4, {index for index, _, _ in methods}, dex.u32(offset + 8)),
        )
        table, allowed, _ = groups[1]
        groups += ((table, allowed, dex.u32(offset + 12)),)
        tables, position = [], offset + 16
        for table, allowed, count in groups:
            end = position + 8 * count
            self._bounds(position, end - position)
            values, previous = {}, -1
            for row in range(position, end, 8):
                index, target = dex.u32(row), dex.u32(row + 4)
                if (
                    index <= previous
                    or index not in allowed
                    or dex.u16(dex.item(table, index)) != owner
                ):
                    raise InvalidDex("Invalid DEX annotation directory owner, index, or order")
                self._bounds(target, 4, aligned=True)
                values[index], previous = target, index
            tables.append(values)
            position = end
        return class_set, *tables

    def _set_refs(self, class_set, field_sets, method_sets, parameters, field, method, kind="all"):
        dex = self.dex
        if kind in {"all", "class"} and field is None and method is None and class_set:
            yield class_set, "class", None, None
        if kind in {"all", "field"} and method is None:
            for index, offset in field_sets.items():
                if field is None or index == field:
                    yield offset, "field", index, None
        if kind in {"all", "method", "parameter"} and field is None:
            for index in sorted(method_sets.keys() | parameters.keys()):
                if method is not None and index != method:
                    continue
                if kind != "parameter" and index in method_sets:
                    yield method_sets[index], "method", index, None
                offset = parameters.get(index)
                if kind == "method" or offset is None:
                    continue
                count = dex.u32(offset)
                prototype = dex.u16(dex.item(4, index) + 2)
                type_list = dex.u32(dex.item(2, prototype) + 8)
                parameter_count = 0
                if type_list:
                    self._bounds(type_list, 4, aligned=True)
                    parameter_count = dex.u32(type_list)
                    self._bounds(type_list + 4, parameter_count * 2)
                if count > parameter_count:
                    raise InvalidDex("DEX parameter annotation index exceeds prototype")
                self._bounds(offset + 4, count * 4)
                for parameter in range(count):
                    parameter_set = dex.u32(offset + 4 + parameter * 4)
                    if parameter_set:
                        yield parameter_set, "parameter", index, parameter

    def _set_context(self, owner, kind, index, parameter):
        if kind == "class":
            return _context(kind, owner)
        if kind == "field":
            return _context(kind, self.dex.field(index))
        if kind == "parameter":
            return _context(kind, self.dex.method(index), parameter_index=parameter)
        return _context(kind, self.dex.method(index))

    def _annotations(self, offset):
        dex = self.dex
        self._bounds(offset, 4, aligned=True)
        count = dex.u32(offset)
        self._bounds(offset + 4, count * 4)
        previous = -1
        for ordinal in range(count):
            item = dex.u32(offset + 4 + ordinal * 4)
            self._bounds(item, 3)
            visibility = dex.data[item]
            typ, position = dex.leb(item + 1)
            if visibility >= len(_VISIBILITY) or typ <= previous:
                raise InvalidDex("Invalid DEX annotation visibility or type order")
            dex.item(1, typ)
            previous = typ
            elements, position = dex.leb(position)
            self._bounds(position, elements * 2)
            yield ordinal, item, _VISIBILITY[visibility], typ, elements, position

    def _validate_node(self, node):
        self._bounds(node.dex_offset, 1)
        kind, value = node.kind, node.value
        if kind in _POOLS:
            self.dex.item(_POOLS[kind], value)
        elif kind == ANNOTATION:
            descriptor = self.dex.type(value[0])
            if (
                len(descriptor) < 3
                or not descriptor.startswith("L")
                or not descriptor.endswith(";")
            ):
                raise InvalidDex("DEX declaration annotation does not identify a class")
        elif kind == METHOD_HANDLE:
            handle_kind, target = self.view.operands.handle_reference(value)
            self.dex.item(3 if handle_kind < 4 else 4, target)

    def _initializers(self, cls, fields, field, index):
        dex = self.dex
        offset = dex.u32(cls + 28)
        if not offset:
            return
        self._bounds(offset, 1)
        count, position = dex.leb(offset)
        class_data = dex.u32(cls + 24)
        static_count = 0
        if class_data:
            self._bounds(class_data, 1)
            static_count, class_data_end = dex.leb(class_data)
            self._bounds(class_data_end, 0)
        if count > static_count or static_count > len(fields):
            raise InvalidDex("DEX static initializer exceeds static field list")
        self._bounds(position, count)
        context, shift = None, 0
        owner = dex.u32(cls)
        for node in self.view.operands.value_nodes(position, count, index=index, end=self.end):
            self._validate_node(node)
            if node.parent_index is None:
                field_index, flags = fields[node.ordinal]
                if not flags & 0x8 or dex.u16(dex.item(3, field_index)) != owner:
                    raise InvalidDex(
                        "DEX static initializer does not identify a declared static field"
                    )
                context = None
                if field is None or field == field_index:
                    context = _context("field", dex.field(field_index), "static_initializer")
                    shift = node.index - index
            if context is None:
                continue
            if shift:
                parent = node.parent_index
                node = node._replace(
                    index=index, parent_index=parent - shift if parent is not None else None
                )
            yield context, node
            index += 1

    def rows(self, owner, cls, fields, methods, field, method):
        directory = self._directory(self.dex.u32(cls + 20), cls, fields, methods)
        index = 0
        for offset, kind, member, parameter in self._set_refs(*directory, field, method):
            context = self._set_context(owner, kind, member, parameter)
            for ordinal, item, visibility, typ, elements, position in self._annotations(offset):
                root = EncodedNode(index, None, ordinal, None, ANNOTATION, (typ, elements), item)
                self._validate_node(root)
                yield {**context, "visibility": visibility}, root
                index += 1
                for node in self.view.operands.value_nodes(
                    position, elements, named=True, index=index, parent=root.index, end=self.end
                ):
                    self._validate_node(node)
                    yield context, node
                    index += 1
        if method is None:
            yield from self._initializers(cls, fields, field, index)

    def matching_roots(self, cls, type_ids, kind, visibility):
        """Read attached annotation headers only; declaration details validate value bodies."""
        directory_offset = self.dex.u32(cls + 20)
        if not directory_offset:
            return
        fields, methods = self.dex.raw_members(cls)
        directory = self._directory(directory_offset, cls, fields, methods)
        for offset, declaration, member, parameter in self._set_refs(*directory, None, None, kind):
            for _, item, current_visibility, typ, _, _ in self._annotations(offset):
                if typ in type_ids and visibility in {"all", current_visibility}:
                    yield declaration, member, parameter, current_visibility, item


def query_declaration_metadata(settings, bundle, query):
    owner = query["class_name"]
    field_selector, method_selector = query.get("field_descriptor"), query.get("method_descriptor")
    offset, limit = query.get("offset", 0), min(query.get("limit", 100), settings.max_page_size)
    for entry, dex in dex_entries(bundle, entry=query.get("owner_entry")):
        for name, cls in dex.classes(ordered=False):
            if name != owner:
                continue
            fields, methods = dex.raw_members(cls)
            selected_field, selected_method = None, None
            if field_selector is not None:
                selected_field = next(
                    (i for i, _ in fields if dex.field(i) == field_selector), None
                )
                if selected_field is None:
                    return {"status": "error", "code": "field_not_found"}
            if method_selector is not None:
                selected_method = next(
                    (i for i, _, _ in methods if dex.method(i) == method_selector), None
                )
                if selected_method is None:
                    return {"status": "error", "code": "method_not_found"}
            reader = DeclarationMetadata(settings, dex)
            total, items = 0, []
            for context, node in reader.rows(
                owner, cls, fields, methods, selected_field, selected_method
            ):
                if offset <= total < offset + limit:
                    items.append(
                        {**context, **reader.view.value_row(node), "dex_offset": node.dex_offset}
                    )
                total += 1
            result = {
                "status": "ok",
                "backend": "native-dex-structure",
                "backend_version": "1",
                "scope": "single_dex_class_declaration_metadata",
                "runtime_target_resolution": "not_performed",
                "offset_unit": "byte",
                "class_name": owner,
                "dex_entry": entry,
                "items": items,
                "total": total,
            }
            if field_selector is not None:
                result["field_descriptor"] = field_selector
            if method_selector is not None:
                result["method_descriptor"] = method_selector
            return page_result(result, query, settings)
    return {"status": "error", "code": "class_not_found"}


def query_annotation_declarations(settings, bundle, query):
    annotation = query["annotation_type"]
    kind, visibility = query.get("declaration_kind", "all"), query.get("visibility", "all")
    offset, limit = (
        query.get("offset", 0),
        min(query.get("limit", settings.max_page_size), settings.max_page_size),
    )
    items, total = [], 0
    for entry, dex in dex_entries(bundle):
        # Match in the local DEX pool even when the annotation class is external.
        type_ids = dex.matching_types(annotation)
        if not type_ids:
            continue
        reader = DeclarationMetadata(settings, dex)
        for owner, cls in dex.classes():
            for declaration, member, parameter, current_visibility, item in reader.matching_roots(
                cls, type_ids, kind, visibility
            ):
                if offset <= total < offset + limit:
                    context = reader._set_context(owner, declaration, member, parameter)
                    del context["metadata_source"]
                    items.append(
                        {
                            **context,
                            "class_name": owner,
                            "annotation_type": annotation,
                            "visibility": current_visibility,
                            "dex_entry": entry,
                            "dex_offset": item,
                        }
                    )
                total += 1
    return page_result(
        {
            "status": "ok",
            "backend": "native-dex-structure",
            "backend_version": "1",
            "scope": "supplied_dex_annotation_declarations",
            "runtime_target_resolution": "not_performed",
            "offset_unit": "byte",
            "annotation_type": annotation,
            "declaration_kind": kind,
            "visibility": visibility,
            "items": items,
            "total": total,
        },
        query,
        settings,
    )
