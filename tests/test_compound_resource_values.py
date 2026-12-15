import struct

import pytest
from test_aab_proto_manifest import embedded
from test_aab_resource_ids import record, scalar
from test_apk_resource_ids import package, pool, res_type, table
from test_resource_values import proto_options

from droidasc_mcp import aab_resource_ids, arsc_resource_ids
from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.resource_symbols import ResourceStyleReferences

PACKAGE = "example.bags"
ITEM = 0x7F010000
ATTRIBUTE = 0x7F020003
PARENT = 0x7F030001
ARRAY = 0x7F040000
PLURALS = 0x7F050000
STYLEABLE = 0x7F060000


def ref(number):
    return scalar(number, field=2)


def primitive(value, field=6):
    return embedded(7, scalar(value, field=field))


def string(text):
    return embedded(2, embedded(1, text))


def compound(field, data):
    return embedded(6, embedded(2, embedded(5, embedded(field, data))))


def proto_type(number, name, field, value, *, entry=0):
    return record(number, name, record(entry, "probe") + compound(field, value))


def proto_table(*types):
    return embedded(2, record(127, PACKAGE, *types))


def array_item(item):
    return embedded(1, embedded(3, item))


def test_binary_map_formats_preserve_member_order_and_edges():
    style_entries = [(ATTRIBUTE, 0x01, ARRAY), (0x01010000, 0x10, 27)]
    apk = table(
        package(
            PACKAGE,
            127,
            ["style", "attr", "id", "array", "plurals"],
            ["probe"],
            [
                res_type(1, {0: (0, ("map", PARENT, style_entries))}, layout=1),
                res_type(
                    2,
                    {
                        3: (
                            0,
                            (
                                "map",
                                0,
                                [
                                    (0x01000000, 0x10, 0x10004),
                                    (0x01000001, 0x10, 0xFFFFFFFD),
                                    (0x01000002, 0x10, 0),
                                    (ITEM, 0x10, 0xFFFFFFFF),
                                ],
                            ),
                        )
                    },
                    layout=2,
                ),
                res_type(
                    4,
                    {
                        0: (
                            0,
                            (
                                "map",
                                0,
                                [
                                    (0x01000001, 0x03, 0),
                                    (0x01000002, 0x01, ITEM),
                                    (0x01000003, 0x03, 0),
                                ],
                            ),
                        )
                    },
                ),
                res_type(5, {0: (0, ("map", 0, [(0x01000005, 0x03, 0), (0x01000004, 0x03, 1)]))}),
            ],
        ),
        values=pool(["first", "other"]),
    )
    options = proto_options()
    options["style_references"] = ResourceStyleReferences(max_output_bytes=4096)
    style, attr, array, plurals = arsc_resource_ids.lookup_resource_ids(
        apk, [ITEM, ATTRIBUTE, ARRAY, PLURALS], **options
    )
    style_value = style["values"][0]
    assert style_value["compound_type"] == "style"
    parent, edge = style["style_references"]
    assert style_value["parent"] == parent["target"]
    member, scalar_value = style_value["members"]
    assert member["target"] == edge["attribute"] and member["value"]["target"] == edge["target"]
    assert scalar_value["value"]["value"] == 27
    assert scalar_value["key_id"] == "0x01010000"
    attr_value = attr["values"][0]
    assert (attr_value["format_flags"], attr_value["min_int"], attr_value["max_int"]) == (
        0x10004,
        -3,
        0,
    )
    assert attr_value["members"][0]["value"] == {
        "kind": "integer",
        "value": -1,
        "raw_bits": "0xffffffff",
    }
    members = array["values"][0]["members"]
    assert [(row["role"], row["index"], row["value"]["kind"]) for row in members] == [
        ("array_element", 0, "string"),
        ("array_element", 1, "reference"),
        ("array_element", 2, "string"),
    ]
    assert [row["quantity"] for row in plurals["values"][0]["members"]] == ["zero", "other"]


def test_aab_reports_named_compound_members_and_scalar_kinds():
    style = embedded(1, ref(PARENT)) + embedded(
        3, embedded(3, ref(ATTRIBUTE)) + embedded(4, primitive(27))
    )
    symbol = embedded(4, embedded(3, ref(ITEM)) + scalar(0xFFFFFFFF, field=4))
    attr = (
        scalar(0x10004, field=1) + scalar(2**64 - 3, field=2) + symbol
    )  # Omitted maximum is zero.
    array = (
        array_item(string("first"))
        + array_item(embedded(1, ref(ITEM)))
        + array_item(string("first"))
    )
    plurals = embedded(1, embedded(4, string("zero"))) + embedded(
        1, scalar(5, field=3) + embedded(4, string("other"))
    )
    styleable = embedded(1, embedded(3, embedded(3, "android:attr/enabled"))) + embedded(
        1, embedded(3, ref(ATTRIBUTE))
    )
    data = proto_table(
        proto_type(1, "style", 2, style),
        proto_type(2, "attr", 1, attr, entry=3),
        proto_type(4, "array", 4, array),
        proto_type(5, "plurals", 5, plurals),
        proto_type(6, "styleable", 3, styleable),
        proto_type(7, "macro", 6, embedded(1, "@string/title")),
    )
    rows = aab_resource_ids.lookup_resource_ids(
        data, [ITEM, ATTRIBUTE, ARRAY, PLURALS, STYLEABLE, 0x7F070000], **proto_options()
    )
    style_value, attr_value, array_value, plural_value, styleable_value, macro = [
        row["values"][0] for row in rows
    ]
    assert style_value["parent"] == {
        "kind": "resource",
        "resource_id": "0x7f030001",
        "dynamic": False,
    }
    member = style_value["members"][0]
    assert member["target"]["kind"] == "attribute" and member["value"]["value"] == 27
    assert (attr_value["format_flags"], attr_value["min_int"], attr_value["max_int"]) == (
        0x10004,
        -3,
        0,
    )
    assert attr_value["members"][0]["value"]["value"] == -1
    assert [row["index"] for row in array_value["members"]] == [0, 1, 2]
    assert [row["value"].get("value") for row in array_value["members"]] == ["first", None, "first"]
    assert [row["quantity"] for row in plural_value["members"]] == ["zero", "other"]
    assert styleable_value["members"][0] == {
        "role": "styleable_attribute",
        "index": 0,
        "target": {"kind": "attribute", "resource_name": "android:attr/enabled", "dynamic": False},
    }
    assert macro == {
        "configuration_index": 0,
        "kind": "compound",
        "compound_type": "macro",
        "members": [],
        "raw_text": "@string/title",
    }


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (array_item(primitive(1)) * 100, "response_limit"),
        (embedded(1, b""), "invalid_resource_table"),
        (
            embedded(1, embedded(3, primitive(1)) + embedded(3, primitive(2))),
            "invalid_resource_table",
        ),
    ],
)
def test_compound_children_reject_malformed_or_over_budget_response(data, code):
    archive = proto_table(proto_type(4, "array", 4, data))
    assert (
        aab_resource_ids.lookup_resource_ids(archive, [ARRAY], max_output_bytes=1024)[0]["status"]
        == "ok"
    )
    with pytest.raises(ArchiveError) as error:
        aab_resource_ids.lookup_resource_ids(archive, [ARRAY], **proto_options(maximum=1024))
    assert error.value.code == code


def test_binary_map_cannot_read_into_following_entry():
    chunk = res_type(1, {0: (0, ("map", 0, [(0x01000001, 0x10, 5)])), 1: (0, "simple")})
    entries_start = struct.unpack_from("<I", chunk, 16)[0]
    broken = bytearray(chunk)
    struct.pack_into("<I", broken, entries_start + 12, 2)
    archive = table(package(PACKAGE, 127, ["array"], ["probe"], [bytes(broken)]))
    assert (
        arsc_resource_ids.lookup_resource_ids(archive, [ITEM], max_output_bytes=1024)[0]["status"]
        == "ok"
    )
    with pytest.raises(ArchiveError, match="cross the entry bounds"):
        arsc_resource_ids.lookup_resource_ids(archive, [ITEM], **proto_options())
