"""Render exact ASC methods without flattening DEX identifiers for display."""

import json
import math
import struct
import zipfile
from types import SimpleNamespace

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
    STRING,
    TYPE,
    DynamicOperands,
)
from .native_dex import Dex, InvalidDex
from .native_snapshot import query_dex
from .runner import Snapshot
from .worker_errors import DroidAscError


def needs_quotes(value):
    return any(char.isspace() for char in value)


def _name(value):
    return f"`{value}`" if needs_quotes(value) else value


def _type(descriptor):
    rank = len(descriptor) - len(descriptor.lstrip("["))
    if not descriptor[rank:].startswith("L"):
        return descriptor
    return descriptor[: rank + 1] + "/".join(map(_name, descriptor[rank + 1 : -1].split("/"))) + ";"


LITERAL_SUFFIX = {0x00: "t", 0x02: "s", 0x04: "", 0x06: "L"}


def _float_literal(kind, bits):
    code, size = ("f", 4) if kind == 0x10 else ("d", 8)
    (value,) = struct.unpack("<" + code, bits.to_bytes(size, "little"))
    if math.isnan(value):
        if bits != (0x7FC00000 if size == 4 else 0x7FF8000000000000):
            raise DroidAscError("Smali cannot represent the exact NaN payload in a call site")
        text = "NaN"
    elif math.isinf(value):
        text = "-Infinity" if value < 0 else "Infinity"
    else:
        text = value.hex().replace("p+", "p")
    return text + ("f" if size == 4 else "")


class _Display:
    def __init__(self, dex):
        self.dex = dex
        self.dynamic = DynamicOperands(dex)
        self.sites = {}

    def type(self, index):
        return _type(self.dex.type(index))

    def proto(self, index):
        dex = self.dex
        position = dex.item(2, index)
        params = dex.types(dex.u32(position + 8))
        return "(" + "".join(map(_type, params)) + ")" + self.type(dex.u32(position + 4))

    def field(self, index):
        dex = self.dex
        position = dex.item(3, index)
        return [
            self.type(dex.u16(position)),
            self.type(dex.u16(position + 2)),
            _name(dex.string(dex.u32(position + 4))),
        ]

    def method(self, index):
        dex = self.dex
        position = dex.item(4, index)
        return (
            self.type(dex.u16(position)),
            _name(dex.string(dex.u32(position + 4))),
            self.proto(dex.u16(position + 2)),
        )

    def method_ref(self, index):
        owner, name, prototype = self.method(index)
        return SimpleNamespace(
            get_class_name=lambda: owner,
            get_name=lambda: name,
            get_descriptor=lambda: prototype,
            get_real_descriptor=lambda: prototype,
            get_list=lambda: [owner, name, prototype],
        )

    def field_text(self, index):
        owner, field_type, name = self.field(index)
        return f"{owner}->{name}:{field_type}"

    def method_text(self, index):
        owner, name, prototype = self.method(index)
        return f"{owner}->{name}{prototype}"

    def handle(self, index):
        kind, target = self.dynamic.handle_reference(index)
        reference = self.field_text(target) if kind < 4 else self.method_text(target)
        return f"{HANDLE_TYPES[kind]}@{reference}"

    def literal(self, kind, value):
        if kind in LITERAL_SUFFIX:
            return f"{value}{LITERAL_SUFFIX[kind]}"
        if kind == 0x03:
            return f"'\\u{value:04x}'"
        if kind in (0x10, 0x11):
            return _float_literal(kind, value)
        if kind == NULL:
            return "null"
        if kind == BOOLEAN:
            return "true" if value else "false"
        if kind == STRING:
            return json.dumps(self.dex.string(value))
        if kind == ENUM:
            return ".enum " + self.field_text(value)
        return {
            METHOD_TYPE: self.proto,
            METHOD_HANDLE: self.handle,
            TYPE: self.type,
            FIELD: self.field_text,
            METHOD: self.method_text,
        }[kind](value)

    def arguments(self, position, count):
        # Stack order follows the encoded array, including nested literals.
        parts = []
        stack = [(count, "", ", ", "", False)]
        while stack:
            remaining, prefix, separator, suffix, named = stack.pop()
            if not remaining:
                parts.append(suffix)
                continue
            self.dex.check(position, remaining * (2 if named else 1))
            parts.append(prefix)
            if named:
                name, position = self.dex.leb(position)
                parts.append(_name(self.dex.string(name)) + " = ")
            position, kind, value = self.dynamic.read_value(position)
            stack.append((remaining - 1, separator, separator, suffix, named))
            if kind == ARRAY:
                parts.append("{")
                stack.append((value, "", ", ", "}", False))
            elif kind == ANNOTATION:
                target, size = value
                parts.append(".subannotation " + self.type(target))
                stack.append((size, "\n        ", "\n        ", "\n    .end subannotation", True))
            else:
                parts.append(self.literal(kind, value))
        return "".join(parts)

    def call_site(self, index):
        if index not in self.sites:
            header = self.dynamic.site_header(index)
            kind, target = self.dynamic.handle_reference(header.handle_index)
            if kind != 4:
                raise InvalidDex("DEX call-site bootstrap is not invoke-static")
            args = self.arguments(header.arguments_offset, header.argument_count)
            extra = ", " + args if header.argument_count else ""
            name, proto = self.dex.string(header.name_index), self.proto(header.prototype_index)
            self.sites[index] = (
                f"call_site_{index}({json.dumps(name)}, {proto}{extra})@{self.method_text(target)}"
            )
        return self.sites[index]

    def instruction_output(self, instruction):
        opcode = instruction.get_op_value()
        if opcode in (0x1A, 0x1B):
            register = instruction.AA
            return f"v{register}, {json.dumps(self.dex.string(instruction.get_ref_kind()))}"
        if opcode == 0xFF:
            return f"v{instruction.AA}, {self.proto(instruction.BBBB)}"
        if opcode in (0xFA, 0xFB, *CALL_SITE_OPS):
            if opcode in (0xFA, 0xFC):
                registers = [
                    instruction.C,
                    instruction.D,
                    instruction.E,
                    instruction.F,
                    instruction.G,
                ]
                registers = ", ".join(f"v{i}" for i in registers[: instruction.A])
            else:
                registers = f"v{instruction.CCCC} .. v{instruction.NNNN}" if instruction.AA else ""
            if opcode in CALL_SITE_OPS:
                operand = self.call_site(instruction.BBBB)
            else:
                operand = self.method_text(instruction.BBBB) + ", " + self.proto(instruction.HHHH)
            return f"{{{registers}}}, {operand}"
        if opcode == 0xFE:
            return f"v{instruction.AA}, {self.handle(instruction.BBBB)}"
        return None

    def instructions(self, original):
        for offset, instruction in original():
            output = self.instruction_output(instruction)
            if output is not None:
                instruction.get_output = lambda _offset, value=output: value
            yield offset, instruction


def _render(data, decoded, identity, owner, debug):
    from dadguard.disassembler import DEX, _annotation_data, _format_method

    parsed = DEX(data, verify_checksum=False)
    selected = next((cls for cls in parsed.get_classes() if cls.get_name() == owner), None)
    if selected is None:
        return None
    methods = [m for m in selected.get_methods() if decoded.method(m.get_method_idx()) == identity]
    if len(methods) != 1:
        return None
    (method,) = methods
    method.load()
    _, name, proto = (display := _Display(decoded)).method(method.get_method_idx())
    # These renderer-only resolvers belong to this private parser instance.
    selected.CM.get_type = display.type
    selected.CM.get_field = display.field
    selected.CM.get_method_ref = display.method_ref
    original = method.get_instructions_idx
    method.get_instructions_idx = lambda: display.instructions(original)
    lines = _format_method(selected, method, _annotation_data(selected), debuginfo=debug)
    if not lines[1].startswith(".method "):
        raise DroidAscError("Exact ASC Smali did not return a method declaration")
    flags = method.get_access_flags_string().split()
    if method.get_name() in ("<init>", "<clinit>") and "constructor" not in flags:
        flags.append("constructor")
    body = (part for line in lines[2:] for part in line.split("\n"))
    return [" ".join((".method", *flags, name + proto)), *body]


def _parser_view(dex):
    if dex.version < 41:
        return bytes(dex.data)
    # Dadguard expects a 112-byte header at zero and reads the mapped header too.
    # Keep every original payload/index address, including call sites, unchanged.
    data = bytearray(dex.data)
    start = dex.header_offset
    data[:112] = data[start : start + 112]
    struct.pack_into("<I", data, 36, 112)
    struct.pack_into("<I", data, start + 36, 112)
    return data


def try_exact_smali_page(runner, bundle, source_bundle, entry, query):
    """Return (handled, page); a handled request without a page has no exact definition."""

    identity = query["method_descriptor"]
    owner = query["class_name"]
    prefix, prototype = identity.split("(", 1)
    prefix += "("
    debug = bool(query.get("debug_info"))
    try:
        with (
            zipfile.ZipFile(bundle) as archive,
            query_dex(bundle, archive, archive.getinfo(entry)) as dex,
        ):
            cls = next((cls for name, cls in dex.classes(ordered=False) if name == owner), None)
            if cls is None:
                return True, None
            code = None
            spaced = dex.version >= 40 and needs_quotes(identity)
            for index, _, offset in dex.raw_members(cls)[1]:
                candidate = dex.method(index)
                if candidate == identity:
                    code = offset
                elif not spaced and dex.version >= 40 and candidate.startswith(prefix):
                    other = candidate[len(prefix) :]
                    spaced = "".join(other.split()) == prototype
            if code is None:
                return True, None
            has_site = any(opcode in CALL_SITE_OPS for _, _, opcode in dex.instructions(code))
            if not (has_site or spaced):
                return False, None
            rebuild = dex.version == 41 and not has_site
            lines = None if rebuild else _render(_parser_view(dex), dex, identity, owner, debug)
        if rebuild:
            from droidasc.asc_core.core.dex.dex_manager import DexManager

            with zipfile.ZipFile(source_bundle) as archive:
                rebuilt = DexManager(archive.read(entry)).extract_and_rebuild(owner)
            decoded = Dex(rebuilt)
            try:
                lines = _render(rebuilt, decoded, identity, owner, debug)
            finally:
                decoded.close()
        if lines is None:
            raise DroidAscError("Exact ASC Smali could not bind the selected method identity")
    except InvalidDex as exc:
        raise DroidAscError("Invalid exact-method DEX: " + str(exc)) from exc
    snapshot = Snapshot.from_lines(lines, sort=False, budget=runner.settings.max_output_bytes)
    offset, limit = runner._page_bounds(query["offset"], query["limit"])
    return True, runner._snapshot_page(snapshot, offset=offset, limit=limit)
