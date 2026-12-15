import struct
import zipfile

import pytest
from mcp import Client
from test_aab_proto_manifest import call, embedded
from test_aab_resource_ids import record, scalar, varint
from test_apk_resource_ids import package, pool, res_type, table

from droidasc_mcp.aab_resource_ids import lookup_resource_ids
from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.resource_symbols import ResourceConfigurations
from droidasc_mcp.resource_values import ResourceValues, primitive_value
from droidasc_mcp.server import build_server

VALUE = "\U0001f680Z"
PACKAGE = "example.values"
SYMBOL = "@example.values:string/title"
TITLE = 0x7F010000
ALIAS = 0x7F010001


def base_apk():
    default = res_type(1, {0: (0, ("full", 0x03, 0)), 1: (1, ("compact", 0x01, TITLE))})
    localized = res_type(
        1, {0: (0, ("full", 0x03, 2))}, configuration=struct.pack("<I4x2s2x", 12, b"fr")
    )
    return table(
        package(PACKAGE, 127, ["string"], ["title", "alias"], [default, localized]),
        values=pool([VALUE, "b", "Bonjour"], styled=True),
    )


def configured(item, *, raw_config=b""):
    return embedded(6, embedded(1, raw_config) + embedded(2, embedded(4, item)))


def base_aab(value=None):
    title = record(0, "title")
    if value is None:
        span = embedded(2, embedded(1, "b") + scalar(1, field=3))
        title += configured(embedded(4, embedded(1, VALUE) + span))
        title += configured(embedded(2, embedded(1, "Bonjour")), raw_config=embedded(3, "fr"))
    else:
        title += configured(value)
    alias = record(1, "alias") + configured(embedded(1, scalar(TITLE, field=2)))
    return embedded(2, record(127, PACKAGE, record(1, "string", title, alias)))


def proto_options(maximum=4096):
    return {
        "max_output_bytes": maximum,
        "configurations": ResourceConfigurations(max_output_bytes=maximum),
        "values": ResourceValues({}, prefix="", max_output_bytes=maximum),
    }


@pytest.mark.anyio
async def test_declared_values_preserve_configuration_spans_and_links(tmp_path, settings):
    apk, aab = tmp_path / "sample.apk", tmp_path / "sample.aab"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("resources.arsc", base_apk())
    with zipfile.ZipFile(aab, "w") as archive:
        archive.writestr("base/resources.pb", base_aab())
    async with Client(build_server(settings)) as client:
        for path in (apk, aab):
            opened = await call(
                client, "load_artifact", path=str(path), max_uncompressed_bytes=4096
            )
            args = {
                "analysis_id": opened["analysis_id"],
                "resource_ids": [SYMBOL, f"0x{ALIAS:08x}"],
            }
            old = await call(client, "apk_lookup_resource_ids", **args)
            coded = await call(
                client,
                "apk_lookup_resource_ids",
                **args,
                include_values=True,
                include_references=True,
            )
            assert old["status"] == coded["status"] == "ok", (old, coded)
            assert all("values" not in item for item in old["items"])
            assert (
                coded["resource_value_scope"] == "declared"
                and not coded["resource_values_resolved"]
            )
            title, alias = coded["items"]
            styles, text = title["values"]
            assert styles == {
                "kind": "styled_string",
                "configuration_index": 0,
                "value": VALUE,
                "spans": [{"tag": "b", "start_utf16": 0, "end_utf16": 2}],
            }
            assert text == {"kind": "string", "configuration_index": 1, "value": "Bonjour"}
            assert title["configurations"][0]["qualifiers"] == {}
            assert title["configurations"][1]["qualifiers"] == {"locale": "fr"}
            target = {"kind": "resource", "dynamic": False, "resource_id": "0x7f010000"}
            assert alias["references"] == [{**target, "configuration_indices": [0]}]
            assert alias["values"] == [
                {"configuration_index": 0, "kind": "reference", "target": target}
            ]
            await call(client, "close_artifact", analysis_id=opened["analysis_id"])


def test_primitives_preserve_types_raw_words_and_nonfinite_values():
    assert primitive_value(0x12, 0xFFFFFFFF)["value"] is True
    assert primitive_value(0x10, 0xFFFFFFF9)["value"] == -7
    assert primitive_value(0x11, 0xFFFFFFF9)["value"] == 0xFFFFFFF9
    assert primitive_value(0x04, 0x7FC00123)["value"] == "nan"
    assert primitive_value(0x04, 0xFF800000)["value"] == "-infinity"
    assert primitive_value(0x05, 0xFFFF4011) == {
        "kind": "dimension",
        "unit": "dp",
        "value": -1.5,
        "raw_bits": "0xffff4011",
    }
    assert primitive_value(0x06, 0x20000031) == {
        "kind": "fraction",
        "unit": "%p",
        "value": 25,
        "raw_bits": "0x20000031",
    }
    assert primitive_value(0x00, 1)["kind"] == "empty"
    assert primitive_value(0x05, 0x17)["kind"] == "unknown"
    neg = base_aab(embedded(7, scalar(2**64 - 7, field=6)))
    result = lookup_resource_ids(neg, [TITLE], **proto_options())[0]["values"][0]
    assert result == {"configuration_index": 0, **primitive_value(0x10, 0xFFFFFFF9)}
    float_data = varint(3 * 8 + 5) + struct.pack("<f", -1.5)
    result = lookup_resource_ids(base_aab(embedded(7, float_data)), [TITLE], **proto_options())
    assert result[0]["values"][0]["value"] == -1.5


@pytest.mark.parametrize(
    ("item", "code"),
    [
        (embedded(2, embedded(1, "x" * 5000)), "response_limit"),
        (
            embedded(4, embedded(1, "x") + embedded(2, embedded(1, "b") + scalar(3, field=3))),
            "invalid_resource_table",
        ),
        (embedded(7, scalar(2, field=8)), "invalid_resource_table"),
        (embedded(7, scalar(42, field=6) + scalar(1, field=8)), "invalid_resource_table"),
    ],
)
def test_selected_values_reject_bad_wire_types_and_over_budget_rows(item, code):
    with pytest.raises(ArchiveError) as failure:
        lookup_resource_ids(base_aab(item), [TITLE], **proto_options())
    assert failure.value.code == code
