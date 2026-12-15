"""Decoder invariants using independent hand-encoded AAPT2 wire fixtures."""

import struct

import pytest
from lxml import etree

from droidasc_mcp.aab_xml import decode_aab_xml
from droidasc_mcp.archive_errors import ArchiveError

ANDROID = "http://schemas.android.com/apk/res/android"
ANDROID_NAME = "{" + ANDROID + "}"


def vint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def vs(field, value):
    return vint(field << 3) + vint(value)


def ms(field, value):
    if isinstance(value, str):
        value = value.encode()
    return vint((field << 3) | 2) + vint(len(value)) + value


def ns(prefix, uri):
    return ms(1, ms(1, prefix) + ms(2, uri))


def attr(name, value=b"", *, uri="", compiled=None):
    data = ms(1, uri) + ms(2, name) + ms(3, value)
    return ms(4, data + (ms(6, compiled) if compiled is not None else b""))


def elem(name, *records, uri=""):
    return ms(1, ms(2, uri) + ms(3, name) + b"".join(records))


def decode(data, **limits):
    return decode_aab_xml(data, **{"max_bytes": 4 * 1024**2, "max_nodes": 20_000, **limits})


def test_namespace_attribute_and_child_order():
    data = elem(
        "manifest",
        ns("android", ANDROID),
        ns("custom", "urn:fixture"),
        attr("package", "fixture.\u6d4b\u8bd5"),
        attr("label", "<&\U0001f600\r", uri=ANDROID),
        ms(5, ms(2, "first")),
        ms(5, ms(2, "+second")),
        ms(5, elem("widget", attr("mode", "exact", uri=ANDROID), uri="urn:fixture")),
        ms(5, ms(2, "after")),
        ms(5, elem("last")),
        # Unknown fields with valid protobuf framing do not affect known XML.
        vs(29, 1),
    )
    root, warnings = decode(data)
    assert root.tag == "manifest" and not warnings
    assert list(root.nsmap.items()) == [("android", ANDROID), ("custom", "urn:fixture")]
    assert list(root.attrib.items()) == [
        ("package", "fixture.\u6d4b\u8bd5"),
        (ANDROID_NAME + "label", "<&\U0001f600\r"),
    ]
    assert root.text == "first+second"
    assert [child.tag for child in root] == ["{urn:fixture}widget", "last"]
    assert root[0].get(ANDROID_NAME + "mode") == "exact" and root[0].tail == "after"
    serialized = etree.tostring(root)
    assert etree.fromstring(serialized).attrib == root.attrib
    assert serialized.index(b"xmlns:android") < serialized.index(b"xmlns:custom")


def test_typed_compiled_only_literals_keep_references_unresolved():
    data = elem(
        "manifest",
        ns("android", ANDROID),
        attr("rawWins", "@string/raw", compiled=ms(7, vs(8, 0))),
        attr("enabled", uri=ANDROID, compiled=ms(7, vs(8, 0))),
        attr("exported", uri=ANDROID, compiled=ms(7, vs(8, 1))),
        attr("decimal", compiled=ms(7, vs(6, (1 << 64) - 2))),
        attr("hex", compiled=ms(7, vs(7, 0x123))),
        attr("float", compiled=ms(7, vint((3 << 3) | 5) + struct.pack("<f", 1.0))),
        attr("dimension", compiled=ms(7, vs(13, 0xFFFFFE01))),
        attr("fraction", compiled=ms(7, vs(14, 0x40000031))),
        attr("color", compiled=ms(7, vs(10, 0xFF12AB34))),
        attr("null", compiled=ms(7, ms(1, b""))),
        attr("empty", compiled=ms(7, ms(2, b""))),
        attr("string", compiled=ms(2, ms(1, "&<>"))),
        attr("rawString", compiled=ms(3, ms(1, " raw "))),
        attr("permission", uri=ANDROID, compiled=ms(1, vs(2, 0x7F123456))),
        attr("theme", uri=ANDROID, compiled=ms(1, vs(1, 1) + ms(3, "android:attr/theme"))),
        attr("emptyRaw"),
    )
    root, warnings = decode(data)
    assert root.attrib == {
        "rawWins": "@string/raw",
        ANDROID_NAME + "enabled": "false",
        ANDROID_NAME + "exported": "true",
        "decimal": "-2",
        "hex": "0x00000123",
        "float": "1.0",
        "dimension": "-2dp",
        "fraction": "50%p",
        "color": "#ff12ab34",
        "null": "@null",
        "empty": "@empty",
        "string": "&<>",
        "rawString": " raw ",
        ANDROID_NAME + "permission": "@0x7f123456",
        ANDROID_NAME + "theme": "?android:attr/theme",
        "emptyRaw": "",
    }
    assert len(warnings) == 1 and "without resolving" in warnings[0]


def test_default_namespace_can_be_reset_without_changing_unqualified_names():
    root, _ = decode(elem("outer", ns("", "urn:x"), ms(5, elem("inner", ns("", ""))), uri="urn:x"))
    assert root.tag == "{urn:x}outer" and root[0].tag == "inner"
    assert etree.fromstring(etree.tostring(root))[0].tag == "inner"


def test_resource_null_reference_is_distinct_from_missing_or_empty_value():
    compiled_null_ref = ms(4, ms(1, ANDROID) + ms(2, "src") + ms(6, b"\x0a\x00"))
    root, warnings = decode(
        elem("ImageView", ns("android", ANDROID), compiled_null_ref, attr("tag"))
    )
    assert root.get(ANDROID_NAME + "src") == "@null"
    assert root.get(ANDROID_NAME + "background") is None
    assert root.get("tag") == ""
    assert len(warnings) == 1 and "without resolving" in warnings[0]


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (b"", "exactly one"),
        (b"\x0a\x81", "truncated varint"),
        (b"\x0a\x80\x80\x80\x80\x80\x80\x80\x80\x80\x02", "varint overflow"),
        (b"\x0a\x02\x1a", "truncated field"),
        (b"\x00", "invalid field tag"),
        (vs(1, 0), "unexpected field wire type"),
        (b"\x0b\x0c", "invalid field tag or wire type"),
        (ms(2, "text root"), "root is not an XML element"),
        (elem("one") + elem("two"), "duplicate singular field"),
        (elem("mixed") + ms(2, "text"), "exactly one"),
        (elem("bad:name"), "invalid XML local name"),
        (elem("bad name"), "invalid XML name"),
        (elem("x", attr("name", b"\xff")), "invalid XML name"),
        (elem("x", attr("name", b"\x00")), "invalid XML name"),
        (elem("x", ns("xmlns", "urn:x")), "invalid XML namespace"),
        (elem("x", ns("xml", "urn:x")), "invalid XML reserved"),
        (elem("x", ns("a", "urn:x"), ns("a", "urn:y")), "duplicate XML namespace"),
        (elem("x", uri="urn:x"), "undeclared XML namespace"),
        (elem("x", attr("name", "one"), attr("name", "two")), "duplicate XML attribute"),
        (elem("x", attr("name", compiled=ms(4, ms(1, "styled")))), "unsupported compiled-only"),
        (elem("x", attr("name", compiled=b"")), "compiled Item has no supported unique value"),
        (elem("x", attr("name", compiled=ms(1, vs(1, 1)))), "invalid compiled resource reference"),
        (elem("x", attr("name", compiled=ms(1, vs(4, 1)))), "invalid compiled resource reference"),
        (elem("x", attr("name", compiled=ms(1, vs(8, 1)))), "invalid compiled resource reference"),
        (elem("x", attr("name", compiled=ms(7, vs(8, 2)))), "invalid compiled boolean"),
        (elem("x", attr("name", compiled=ms(7, vs(8, 0) + vs(6, 0)))), "unique value"),
    ],
)
def test_malformed_or_unsupported_data_fails_closed(data, match):
    with pytest.raises(ArchiveError, match=match) as exc:
        decode(data)
    assert exc.value.code == "invalid_xml"


def test_byte_node_depth_and_unknown_field_limits():
    nested = elem("leaf")
    for _ in range(128):
        nested = elem("node", ms(5, nested))
    for data, limits in (
        (nested, {}),
        (elem("root", ms(5, elem("child"))), {"max_nodes": 1}),
        (elem("root", *[vs(23, 0)] * 20), {"max_nodes": 1}),
        (nested, {"max_bytes": 1}),
    ):
        with pytest.raises(ArchiveError) as exc:
            decode(data, **limits)
        assert exc.value.code == "xml_limit"
