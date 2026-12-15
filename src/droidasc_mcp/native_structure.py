"""Structural views and ASC's DAD instruction rendering, without a JVM."""

import struct

from .dex_dynamic_operands import CALL_SITE_OPS
from .instruction_payload import Payload
from .native_dex import DYNAMIC_NAMES, InvalidDex, dex_entries, page_result, utf16_key
from .native_index import split_types
from .native_page import SortedPage
from .native_string_values import string_instruction_fields, string_value_fields
from .worker_errors import DroidAscError

REGISTER_LIST_OPS = frozenset((0x24, *range(0x6E, 0x73), 0xFC))
REGISTER_RANGE_OPS = frozenset((0x25, *range(0x74, 0x79), 0xFD))
POLYMORPHIC_OPS = frozenset((0xFA, 0xFB))


def resolve_method(bundle, entry, owner, name, prototype=None):
    """Resolve declared members in just the owning DEX, before any instruction/index work."""
    import zipfile

    from .native_dex import InvalidDex
    from .native_snapshot import query_dex

    result = {"class_name": owner, "method_name": name, "candidate_count": 0}
    if entry is None:
        return {**result, "status": "error", "code": "class_not_found"}
    result["dex_entry"] = entry
    selected, count = None, 0
    try:
        with (
            zipfile.ZipFile(bundle) as archive,
            query_dex(bundle, archive, archive.getinfo(entry)) as dex,
        ):
            for class_name, cls in dex.classes():
                if class_name != owner:
                    continue
                _, methods = dex.members(cls)
                for descriptor, _, _ in methods:
                    declaring_class, local = descriptor.split("->", 1)
                    if declaring_class != owner:
                        raise InvalidDex("Method declaration belongs to a different class")
                    method_name, proto = local.split("(", 1)
                    if method_name == name and (prototype is None or "(" + proto == prototype):
                        selected, count = descriptor, count + 1
                break
            else:
                raise InvalidDex("Class directory disagrees with snapshot definitions")
    except (InvalidDex, struct.error, UnicodeError) as exc:
        raise DroidAscError("Invalid DEX method selection: " + str(exc)) from exc
    result["candidate_count"] = count
    if count != 1:
        return {
            **result,
            "status": "error",
            "code": "ambiguous_method" if count else "method_not_found",
            "message": (
                "Method name is overloaded; select a full identity with list_methods or supply "
                "an exact target_descriptor prototype"
                if count
                else "Method definition was not found in the selected class"
            ),
        }
    return {**result, "status": "ok", "method_descriptor": selected}


def method_row(descriptor, flags, code):
    local = descriptor.split("->", 1)[1]
    name, proto = local.split("(", 1)
    args, result = proto.split(")", 1)
    return {
        "descriptor": descriptor,
        "name": name,
        "parameter_types": list(split_types(args)),
        "return_type": result,
        "access_flags": flags,
        "has_code": bool(code),
    }


class Packers(dict):
    def __missing__(self, key):
        value = self[key] = struct.Struct("<" + key)
        return value


class MethodReference:
    def __init__(self, descriptor):
        self.owner, local = descriptor.split("->", 1)
        self.name, proto = local.split("(", 1)
        self.proto = "(" + proto

    def get_class_name(self):
        return self.owner

    def get_name(self):
        return self.name

    def get_real_descriptor(self):
        return self.proto


class References:
    """Small reference-provider protocol for the public DAD instruction decoder."""

    def __init__(self, dex):
        self.dex = dex
        self.packer = Packers()

    def get_string(self, index):
        return self.dex.string(index)

    def get_type(self, index):
        return self.dex.type(index)

    def get_method_ref(self, index):
        return MethodReference(self.dex.method(index))

    def get_field(self, index):
        owner, local = self.dex.field(index).split("->", 1)
        name, typ = local.split(":", 1)
        return owner, typ, name

    def get_proto(self, index):
        args, result = self.dex.proto(index).split(")", 1)
        return args + ")", result


def _flat_target(op, refs, reference):
    if op in {0xFC, 0xFD}:
        return f"call_site@0x{reference[1]:x}"
    if op in {0x24, 0x25}:
        return reference[2]
    method = refs.get_method_ref(reference[1])
    params, result = method.proto[1:].split(")", 1)
    return f"{method.owner}->{method.name}({' '.join(split_types(params))}){result}"


def _flat_polymorphic(op, instruction):
    method, prototype = instruction.BBBB, instruction.HHHH
    if op == 0xFB:
        return f"v{instruction.CCCC} .. v{instruction.NNNN} {method} {prototype}"
    registers = (instruction.C, instruction.D, instruction.E, instruction.F, instruction.G)
    names = [f"v{register}" for register in registers[: instruction.A]]
    return ", ".join([*names, str(method), str(prototype)])


def render(
    dex, refs, position, address, op, *, numeric_literal_format="hex", operand_text_format="braced"
):
    from dadguard.core.dex import Kind, Operand, get_instruction

    instruction = get_instruction(refs, op, bytes(dex.data[position : position + 10]))
    name = instruction.get_name()
    if operand_text_format == "flat" and op in POLYMORPHIC_OPS:
        return name, name + " " + _flat_polymorphic(op, instruction)
    if (
        operand_text_format == "flat"
        and (op in REGISTER_LIST_OPS or op in REGISTER_RANGE_OPS)
        and (decoded := instruction.get_operands(address * 2))
    ):
        *registers, reference = decoded
        names = [f"v{value}" for _, value in registers]
        if op in REGISTER_RANGE_OPS and len(names) > 1:
            names = [f"{names[0]} ... {names[-1]}"]
        return name, name + " " + ", ".join([*names, _flat_target(op, refs, reference)])
    if op in {0xFC, 0xFD, 0xFF}:
        # DAD's generic kind renderer does not resolve these reference kinds.
        operand = (
            dex.proto(dex.u16(position + 2))
            if op == 0xFF
            else f"call_site@0x{dex.u16(position + 2):x}"
        )
        return name, name + " " + instruction.get_output(address * 2).replace("None", operand)
    # DAD's two-reference formats expose get_output but no operand decoder.
    operands = None if op in POLYMORPHIC_OPS else instruction.get_operands(address * 2)
    if operand_text_format == "flat" and operands and operands[-1][0] == Operand.KIND + Kind.FIELD:
        *registers, reference = operands
        owner, field_type, field_name = refs.get_field(reference[1])
        names = [f"v{value}" for _, value in registers]
        return name, name + " " + ", ".join([*names, f"{owner}->{field_name} {field_type}"])
    if operands and all(row[0] in {Operand.REGISTER, Operand.LITERAL} for row in operands):
        format_literal = str if numeric_literal_format == "decimal" else hex
        values = [
            f"v{value}" if kind == Operand.REGISTER else format_literal(value)
            for kind, value in operands
        ]
        return name, name + " " + ", ".join(values)
    return name, (name + " " + instruction.get_output(address * 2)).rstrip()


def query_structure(settings, bundle, query, workspace=None, *, platform=None):
    if query["operation"] in {"get_declaration_metadata", "find_annotation_declarations"}:
        from .native_declaration_metadata import (
            query_annotation_declarations,
            query_declaration_metadata,
        )

        try:
            read = (
                query_annotation_declarations
                if query["operation"] == "find_annotation_declarations"
                else query_declaration_metadata
            )
            return read(settings, bundle, query)
        except InvalidDex as exc:
            return {"status": "error", "code": "invalid_declaration_metadata", "message": str(exc)}
    if query["operation"] == "get_method_relationships":
        from .native_method_relationships import query_method_relationships

        return query_method_relationships(settings, bundle, query)
    if query.get("payload_at") is not None:
        return payload_page(settings, bundle, query)
    offset = query.get("offset", 0)
    limit = min(query.get("limit", 100), settings.max_page_size)
    with SortedPage(settings, offset, limit, workspace) as page:
        return _query_structure(settings, bundle, query, page, platform=platform)


def _handle_instruction(view, position):
    dex = view.dex
    operand = view.handle_operand(dex.u16(position + 2))
    descriptor = operand.get("reference_descriptor")
    target = (
        f"{operand['handle_kind']}@{descriptor}"
        if descriptor is not None
        else f"method_handle@0x{operand['handle_index']:x}"
    )
    return {
        "opcode": "const-method-handle",
        "instruction": f"const-method-handle v{dex.data[position + 1]}, {target}",
        "method_handle": operand,
    }


def payload_page(settings, bundle, query):
    owner, method = query["class_name"], query["method_descriptor"]
    at, offset = query["payload_at"], query["offset"]
    limit = min(query["limit"], settings.max_page_size)
    result = {
        "class_name": owner,
        "method_descriptor": method,
        "payload_at": at,
        "offset_unit": "16_bit_code_units",
    }
    for entry, dex in dex_entries(bundle):
        for name, definition in dex.classes():
            if name != owner:
                continue
            _, methods = dex.members(definition)
            for descriptor, _, code in methods:
                if descriptor != method:
                    continue
                for position, address, op in dex.instructions(code):
                    if address < at:
                        continue
                    if address != at:
                        break
                    if op == 0xFE:
                        from .dex_call_site_view import CallSiteView

                        row = _handle_instruction(CallSiteView(settings, dex), position)
                        row.update(
                            class_name=owner,
                            method_descriptor=method,
                            dex_entry=entry,
                            instruction_offset=at,
                            offset_unit="16_bit_code_units",
                        )
                        return page_result(
                            {
                                **result,
                                "status": "ok",
                                "backend": "native-dex-structure",
                                "backend_version": "1",
                                "scope": "single_dex_method_handle_operand",
                                "dex_entry": entry,
                                "opcode": row["opcode"],
                                "items": [row] if offset == 0 else [],
                                "total": 1,
                                "runtime_target_resolution": "not_performed",
                            },
                            query,
                            settings,
                        )
                    if op in CALL_SITE_OPS:
                        from .dex_call_site_view import CallSiteView

                        return CallSiteView(settings, dex).argument_page(
                            {
                                **result,
                                "status": "ok",
                                "backend": "native-dex-structure",
                                "backend_version": "1",
                                "scope": "single_dex_call_site_definition",
                                "dex_entry": entry,
                                "opcode": DYNAMIC_NAMES[op],
                                "runtime_target_resolution": "not_performed",
                            },
                            query,
                            dex.u16(position + 2),
                        )
                    if op != 0 or not dex.data[position + 1]:
                        break
                    payload = Payload(dex, position)
                    result.update(
                        status="ok",
                        backend="native-dex-structure",
                        backend_version="1",
                        scope="single_dex_instruction_payload",
                        dex_entry=entry,
                        opcode=payload.opcode,
                        payload=payload.metadata(),
                        total=payload.count,
                        items=[
                            payload.entry(index)
                            for index in range(offset, min(offset + limit, payload.count))
                        ],
                    )
                    return page_result(result, query, settings)
                return {**result, "status": "error", "code": "payload_not_found"}
            return {**result, "status": "error", "code": "method_not_found"}
    return {**result, "status": "error", "code": "class_not_found"}


def _query_structure(settings, bundle, query, page, *, platform=None):
    operation, owner = query["operation"], query.get("class_name")
    requested = query.get("method_descriptor")
    numeric_literal_format = query.get("numeric_literal_format", "hex")
    operand_text_format = query.get("operand_text_format", "braced")
    sensitive = query.get("case_sensitive", False)
    needle = query["value"] if operation == "search_method_bodies" else None
    call_site_search = needle is not None and query.get("body_search_scope") == "call_site"
    if needle is not None and not sensitive:
        needle = needle.lower()
    offset, limit = query.get("offset", 0), min(query.get("limit", 100), settings.max_page_size)
    result = {
        "status": "ok",
        "backend": "native-dex-structure",
        "backend_version": "1",
        "runtime_target_resolution": "not_performed",
        "scope": "supplied_dex_definitions_only",
    }
    items, total, scanned, without = [], 0, 0, 0
    call_site_errors = 0
    found_class = found_method = False

    def add(row):
        nonlocal total
        if offset <= total < offset + limit:
            items.append(row)
        total += 1

    if operation == "get_class_hierarchy":
        relationships = None
        if query.get("hierarchy_view") == "navigation":
            from .native_class_relationships import (
                ClassRelationships,
                EnclosureReader,
                resolved_hierarchy_row,
            )

            relationships = ClassRelationships(owner)
        classes = {}
        for entry, dex in dex_entries(bundle):
            enclosure = EnclosureReader(dex) if relationships is not None else None
            for name, cls in dex.classes():
                if relationships is not None:
                    if name in classes:
                        raise InvalidDex("Duplicate class definition across DEX files")
                    relationships.add(enclosure, name, cls)
                parent = dex.u32(cls + 8)
                classes[name] = (
                    entry,
                    None if parent == 0xFFFFFFFF else dex.type(parent),
                    dex.types(dex.u32(cls + 12)),
                )
        if platform is not None:
            result.update(
                platform=platform.identity,
                scope="supplied_dex_and_platform_jar_declarations",
                class_definition_origin="dex" if owner in classes else "platform_jar",
            )
        if owner in classes:
            entry, current, interfaces = classes[owner]
            result.update(class_name=owner, dex_entry=entry)
        elif platform is not None and (definition := platform.origin(owner)) is not None:
            result.update(class_name=owner, platform_definition=definition)
            current, interfaces = None, ()
        else:
            return {
                "status": "error",
                "code": "class_not_found",
                **({"platform": platform.identity} if platform is not None else {}),
            }
        seen, depth = {owner}, 0
        while current is not None and current not in seen:
            seen.add(current)
            depth += 1
            add(
                resolved_hierarchy_row(classes, platform, "superclass", current, depth=depth)
                if platform is not None
                else {
                    "relation": "superclass",
                    "type_descriptor": current,
                    "depth": depth,
                    "definition_resolution": "supplied" if current in classes else "external",
                }
            )
            current = classes[current][1] if current in classes else None
        result["hierarchy_cycle_detected"] = current is not None
        for interface in sorted(interfaces, key=utf16_key):
            add(
                resolved_hierarchy_row(classes, platform, "interface", interface)
                if platform is not None
                else {"relation": "interface", "type_descriptor": interface}
            )
        for name in sorted(classes, key=lambda text: text.encode("utf-16-be", "surrogatepass")):
            if classes[name][1] == owner:
                add({"relation": "direct_subclass", "type_descriptor": name})
            if owner in classes[name][2]:
                add({"relation": "direct_implementor", "type_descriptor": name})
        if relationships is not None:
            result["hierarchy_view"] = "navigation"
            cycle = relationships.append_rows(bundle, classes, add, platform=platform)
            result["hierarchy_cycle_detected"] |= cycle
    else:
        for entry, dex in dex_entries(bundle):
            call_sites = None
            matches = {}
            refs = (
                References(dex)
                if operation in {"disassemble_method", "search_method_bodies"}
                else None
            )
            for name, cls in dex.classes():
                if owner and name != owner:
                    continue
                found_class = True
                fields, methods = dex.members(cls)
                if operation in {"get_class_outline", "list_methods"}:
                    result.update(class_name=name, dex_entry=entry)
                    if operation == "get_class_outline":
                        parent = dex.u32(cls + 8)
                        result.update(
                            access_flags=dex.u32(cls + 4),
                            superclass=None if parent == 0xFFFFFFFF else dex.type(parent),
                            field_count=len(fields),
                            method_count=len(methods),
                        )
                        for typ in sorted(dex.types(dex.u32(cls + 12)), key=utf16_key):
                            add({"kind": "interface", "type_descriptor": typ})
                        for descriptor, flags, _ in fields:
                            local, typ = descriptor.split("->", 1)[1].split(":", 1)
                            add(
                                {
                                    "kind": "field",
                                    "descriptor": descriptor,
                                    "name": local,
                                    "type_descriptor": typ,
                                    "access_flags": flags,
                                    "storage": "static" if flags & 8 else "instance",
                                }
                            )
                    for descriptor, flags, code in methods:
                        row = method_row(descriptor, flags, code)
                        if operation == "get_class_outline":
                            row.update(
                                kind="method",
                                dispatch_kind="direct"
                                if flags & 10 or row["name"] == "<init>"
                                else "virtual",
                            )
                        add(row)
                    continue
                for descriptor, _flags, code in methods:
                    if requested and descriptor != requested:
                        continue
                    found_method = True
                    if not code:
                        without += 1
                        continue
                    for position, address, op in dex.instructions(code):
                        scanned += 1
                        if call_site_search and op not in CALL_SITE_OPS:
                            continue
                        if operation == "get_string_constants":
                            if op not in {0x1A, 0x1B}:
                                continue
                            index = dex.u16(position + 2) if op == 0x1A else dex.u32(position + 2)
                            row = string_value_fields(settings, index, dex.string(index))
                            opcode = "const-string" if op == 0x1A else "const-string/jumbo"
                        elif op == 0 and dex.data[position + 1]:
                            payload = Payload(dex, position)
                            opcode = payload.opcode
                            row = {"instruction": payload.preview(), "payload": payload.metadata()}
                            if needle is not None:
                                match = payload.find_in_text(needle)
                                if match < 0:
                                    continue
                                row["payload_match_offset"] = match
                        elif op == 0xFE:
                            if call_sites is None:
                                from .dex_call_site_view import CallSiteView

                                call_sites = CallSiteView(settings, dex)
                            row = _handle_instruction(call_sites, position)
                            opcode, text = row["opcode"], row["instruction"]
                            if needle is not None and needle not in (
                                text if sensitive else text.lower()
                            ):
                                continue
                        else:
                            opcode, text = render(
                                dex,
                                refs,
                                position,
                                address,
                                op,
                                numeric_literal_format=numeric_literal_format,
                                operand_text_format=operand_text_format,
                            )
                            if (
                                needle is not None
                                and not call_site_search
                                and needle not in (text if sensitive else text.lower())
                            ):
                                continue
                            row = {"instruction": text}
                            if operand_text_format == "flat" and op in POLYMORPHIC_OPS:
                                method_id, proto_id = dex.u16(position + 2), dex.u16(position + 6)
                                row["polymorphic_operands"] = {
                                    "method_index": method_id,
                                    "prototype_index": proto_id,
                                    "declared_method_descriptor": dex.method(method_id),
                                    "call_site_prototype": dex.proto(proto_id),
                                    "index_scope": "analyzed_dex",
                                }
                            if op in {0x1A, 0x1B}:
                                index = (
                                    dex.u16(position + 2) if op == 0x1A else dex.u32(position + 2)
                                )
                                row = string_instruction_fields(
                                    settings, index, dex.string(index), text
                                )
                            if op in CALL_SITE_OPS:
                                if call_sites is None:
                                    from .dex_call_site_view import CallSiteView

                                    call_sites = CallSiteView(settings, dex)
                                index = dex.u16(position + 2)
                                if call_site_search:
                                    if index not in matches:
                                        try:
                                            matches[index] = call_sites.match(
                                                index, needle, sensitive
                                            )
                                        except InvalidDex:
                                            matches[index] = False
                                    match = matches[index]
                                    if not match:
                                        call_site_errors += match is False
                                        continue
                                    row["call_site_match"] = match
                                row["call_site"] = call_sites.summary(index)
                        row.update(
                            class_name=name,
                            method_descriptor=descriptor,
                            dex_entry=entry,
                            opcode=opcode,
                            instruction_offset=address,
                            offset_unit="16_bit_code_units",
                        )
                        page.add((utf16_key(name), utf16_key(descriptor), address), row)
        if owner and not found_class:
            return {"status": "error", "code": "class_not_found"}
        if requested and not found_method:
            return {"status": "error", "code": "method_not_found"}
        if operation not in {"get_class_outline", "list_methods"}:
            items, total = page.items(), page.total
            result.update(
                scanned_instructions=scanned,
                methods_without_code=without,
                instruction_scan_complete=True,
                scan_errors=call_site_errors,
                match_semantics="exact_method_identity"
                if operation == "disassemble_method"
                else "const_string_operands_only"
                if operation == "get_string_constants"
                else "literal_static_call_site_values"
                if call_site_search
                else (
                    "case_sensitive" if query.get("case_sensitive", False) else "case_insensitive"
                )
                + "_literal_dad_instruction_text"
                + ("_decimal_immediates" if numeric_literal_format == "decimal" else "")
                + ("_flat_call_operands" if operand_text_format == "flat" else ""),
            )
            if call_site_search:
                result["call_site_search_complete"] = not call_site_errors
    return page_result({**result, "items": items, "total": total}, query, settings)
