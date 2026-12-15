"""Bounded AAPT2 protobuf XML reader for Android App Bundle inspection."""

from __future__ import annotations

import math
import struct
from collections import Counter

from .archive_errors import ArchiveError

# AAPT2 Resources.proto (AOSP blob fe9b4a8843ca03d5cff5261f2f9bf5b4a6f10c02):
# XmlNode, XmlElement, XmlNamespace, XmlAttribute, Item, Primitive and Reference.
_DEPTH_LIMIT = 128
_XML_URI = "http://www.w3.org/XML/1998/namespace"
_XMLNS_URI = "http://www.w3.org/2000/xmlns/"
_ELEMENT = dict.fromkeys(range(1, 6), 2)
_ITEM = {**dict.fromkeys(range(1, 8), 2), 8: 0, 9: 0, 10: 2}
_ITEM_TYPES = frozenset(range(1, 8))
_PRIMITIVES = {1: 2, 2: 2, 3: 5, 4: 5, 5: 5, **dict.fromkeys(range(6, 15), 0)}


def _invalid(reason):
    return ArchiveError("invalid_xml", f"Invalid AAPT2 protobuf XML: {reason}")


def _limit(reason):
    return ArchiveError("xml_limit", f"AAPT2 protobuf XML exceeds the {reason} budget")


def _varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise _invalid("truncated varint")
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise _invalid("varint overflow")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise _invalid("invalid varint")


def _string(value):
    return bytes(value).decode("utf-8")


def _uint32(value):
    if value > 0xFFFFFFFF:
        raise _invalid("uint32 overflow")
    return value


def _signed32(value):
    return value - 0x100000000 if value >= 0x80000000 else value


def _complex(value, *, fraction):
    units = ("%", "%p") if fraction else ("px", "dp", "sp", "pt", "in", "mm")
    unit = value & 0xF
    if unit >= len(units):
        raise _invalid("invalid compiled complex unit")
    radix = (value >> 4) & 3
    number = math.ldexp(_signed32(value & 0xFFFFFF00), -(8, 15, 23, 31)[radix])
    if fraction:
        number *= 100
    # Rational fixed point values are exactly representable here; keep the full value.
    return f"{number:.17g}{units[unit]}"


class _Reader:
    def __init__(self, max_nodes, etree, intent_references):
        self.etree = etree
        self.nodes = max_nodes
        self.fields = max_nodes * 16
        self.compiled = False
        self.intent_references = intent_references
        self.prefixes = {"xml": _XML_URI}
        self.uris = Counter({_XML_URI: 1})
        self.attribute_uris = self.uris.copy()

    def message(self, data, wires, repeated=()):
        fields = {}
        offset = 0
        while offset < len(data):
            self.fields -= 1
            if self.fields < 0:
                raise _limit("field count")
            tag, offset = _varint(data, offset)
            number, wire = tag >> 3, tag & 7
            if not 0 < number < 1 << 29 or wire not in (0, 1, 2, 5):
                raise _invalid("invalid field tag or wire type")
            expected = wires.get(number)
            if expected is not None and wire != expected:
                raise _invalid("unexpected field wire type")
            if wire == 0:
                value, offset = _varint(data, offset)
            else:
                if wire == 2:
                    size, offset = _varint(data, offset)
                else:
                    size = 8 if wire == 1 else 4
                if size > len(data) - offset:
                    raise _invalid("truncated field")
                value = data[offset : offset + size]
                offset += size
            if expected is not None:
                if number in repeated:
                    fields.setdefault(number, []).append(value)
                elif number in fields:
                    raise _invalid("duplicate singular field")
                else:
                    fields[number] = value
        return fields

    def source(self, fields, field):
        if field in fields:
            for value in self.message(fields[field], {1: 0, 2: 0}).values():
                _uint32(value)

    def node(self, data, parent=None, depth=1):
        self.nodes -= 1
        if self.nodes < 0 or depth > _DEPTH_LIMIT:
            raise _limit("node count or depth")
        fields = self.message(data, {1: 2, 2: 2, 3: 2})
        self.source(fields, 3)
        if (1 in fields) == (2 in fields):
            raise _invalid("XmlNode must contain exactly one element or text field")
        if 2 in fields:
            return _string(fields[2])
        return self.element(fields[1], parent, depth)

    def namespace(self, data):
        fields = self.message(data, {1: 2, 2: 2, 3: 2})
        self.source(fields, 3)
        prefix, uri = _string(fields.get(1, b"")), _string(fields.get(2, b""))
        if prefix == "xmlns" or uri == _XMLNS_URI or (prefix and not uri):
            raise _invalid("invalid XML namespace binding")
        if (prefix == "xml") != (uri == _XML_URI):
            raise _invalid("invalid XML reserved namespace binding")
        return prefix, uri

    def bind(self, prefix, uri):
        old = self.prefixes.get(prefix)
        if old:
            self.uris[old] -= 1
            if prefix:
                self.attribute_uris[old] -= 1
        if uri is None:
            self.prefixes.pop(prefix)
        else:
            self.prefixes[prefix] = uri
            if uri:
                self.uris[uri] += 1
                if prefix:
                    self.attribute_uris[uri] += 1

    def name(self, namespace, name, *, attribute=False):
        if not name or ":" in name or "{" in name or "}" in name:
            raise _invalid("invalid XML local name")
        if not namespace:
            if not attribute and self.prefixes.get(""):
                raise _invalid("unqualified element in an active default namespace")
            if attribute and name == "xmlns":
                raise _invalid("namespace declaration encoded as an attribute")
            return name
        if (self.attribute_uris if attribute else self.uris)[namespace] < 1:
            raise _invalid("undeclared XML namespace")
        return self.etree.QName(namespace, name)

    def element(self, data, parent, depth):
        fields = self.message(data, _ELEMENT, repeated=(1, 4, 5))
        mappings = {}
        for record in fields.get(1, ()):
            prefix, uri = self.namespace(record)
            if prefix in mappings:
                raise _invalid("duplicate XML namespace declaration")
            mappings[prefix] = uri
        previous = {prefix: self.prefixes.get(prefix) for prefix in mappings}
        for prefix, uri in mappings.items():
            self.bind(prefix, uri)
        name = self.name(_string(fields.get(2, b"")), _string(fields.get(3, b"")))
        nsmap = {prefix or None: uri for prefix, uri in mappings.items()}
        if parent is None:
            element = self.etree.Element(name, nsmap=nsmap)
        else:
            element = self.etree.SubElement(parent, name, nsmap=nsmap)
        for record in fields.get(4, ()):
            self.attribute(record, element)
        pieces, last = [], None
        for record in fields.get(5, ()):
            child = self.node(record, element, depth + 1)
            if isinstance(child, str):
                pieces.append(child)
                continue
            if pieces:
                self.text(element, last, pieces)
                pieces.clear()
            last = child
        if pieces:
            self.text(element, last, pieces)
        for prefix, uri in previous.items():
            self.bind(prefix, uri)
        return element

    @staticmethod
    def text(element, last, pieces):
        value = "".join(pieces)
        if last is None:
            element.text = value
        else:
            last.tail = value

    def attribute(self, data, element):
        fields = self.message(data, {1: 2, 2: 2, 3: 2, 4: 2, 5: 0, 6: 2})
        self.source(fields, 4)
        if 5 in fields:
            _uint32(fields[5])
        name = self.name(_string(fields.get(1, b"")), _string(fields.get(2, b"")), attribute=True)
        if element.get(name) is not None:
            raise _invalid("duplicate XML attribute")
        value = _string(fields.get(3, b""))
        if not value and 6 in fields:
            value = self.compiled_value(fields[6])
            self.compiled = True
        element.set(name, value)
        if self.intent_references is not None and 6 in fields and element.tag == "data":
            self.intent_reference(element, str(name), fields[6])

    def intent_reference(self, element, name, compiled):
        from .manifest import ANDROID

        if not name.startswith(ANDROID):
            return
        fields = self.message(compiled, _ITEM)
        if fields.keys() & _ITEM_TYPES != {1}:
            return
        reference = fields[1]
        selector = self.reference(reference)
        fields = self.message(reference, {5: 2})
        dynamic = self.message(fields[5], {1: 0}).get(1, 0) if 5 in fields else 0
        if dynamic not in (0, 1):
            raise _invalid("invalid compiled dynamic reference flag")
        code = "dynamic_resource_reference" if dynamic else None
        self.intent_references.setdefault(element, {})[name] = selector, code

    def compiled_value(self, data):
        fields = self.message(data, _ITEM)
        types = fields.keys() & _ITEM_TYPES
        if len(types) != 1:
            raise _invalid("compiled Item has no supported unique value")
        kind = types.pop()
        value = fields[kind]
        if kind == 1:
            return self.reference(value)
        if kind in (2, 3):
            return _string(self.message(value, {1: 2}).get(1, b""))
        if kind == 7:
            return self.primitive(value)
        raise _invalid("unsupported compiled-only attribute value")

    def reference(self, data):
        # AAPT2 stores @null as an explicit Item.ref with the default (empty) Reference.
        if not data:
            return "@null"
        fields = self.message(data, {1: 0, 2: 0, 3: 2, 4: 0, 5: 2, 6: 0, 7: 0})
        kind, resource_id = fields.get(1, 0), _uint32(fields.get(2, 0))
        name, private = _string(fields.get(3, b"")), fields.get(4, 0)
        if kind not in (0, 1) or private not in (0, 1) or not (resource_id or name):
            raise _invalid("invalid compiled resource reference")
        prefix = ("?" if kind == 1 else "@") + ("*" if private else "")
        return prefix + (f"0x{resource_id:08x}" if resource_id else name)

    def primitive(self, data):
        fields = self.message(data, _PRIMITIVES)
        if len(fields) != 1:
            raise _invalid("compiled Primitive has no supported unique value")
        kind, value = next(iter(fields.items()))
        if kind in (1, 2):
            self.message(value, {})
            return "@null" if kind == 1 else "@empty"
        if kind == 3:
            number = struct.unpack("<f", value)[0]
            if not math.isfinite(number):
                raise _invalid("nonfinite compiled float")
            rendered = format(number, ".9g")
            return rendered if "." in rendered or "e" in rendered else rendered + ".0"
        if kind == 6:
            if value > 0xFFFFFFFF and value < 0xFFFFFFFF80000000:
                raise _invalid("int32 overflow")
            return str(_signed32(value & 0xFFFFFFFF))
        if kind == 7:
            return f"0x{_uint32(value):08x}"
        if kind == 8:
            if value not in (0, 1):
                raise _invalid("invalid compiled boolean")
            return "true" if value else "false"
        if 9 <= kind <= 12:
            # Android stores all four color types as expanded ARGB in a uint32.
            return f"#{_uint32(value):08x}"
        if kind in (13, 14):
            return _complex(_uint32(value), fraction=kind == 14)
        raise _invalid("unsupported deprecated compiled-only attribute value")


def decode_aab_xml(data: bytes, *, max_bytes: int, max_nodes: int, intent_references=None):
    """Decode a single AAPT2 XmlNode to an XML element; never resolve resource references."""
    if len(data) > max_bytes:
        raise _limit("input byte")
    from lxml import etree

    reader = _Reader(max_nodes, etree, intent_references)
    try:
        root = reader.node(memoryview(data))
        if isinstance(root, str):
            raise _invalid("document root is not an XML element")
    except ArchiveError:
        raise
    except (ValueError, etree.LxmlError) as exc:
        raise _invalid("invalid XML name, character, or namespace") from exc
    warnings = (
        ["AAPT2 compiled attribute values were rendered without resolving resource references"]
        if reader.compiled
        else []
    )
    return root, warnings
