import hashlib
import struct
import zipfile

import pytest
from mcp import Client
from test_aab_proto_manifest import call, embedded
from test_aab_resource_ids import record
from test_apk_resource_ids import package, res_type, table
from test_archive_resource_budget import make_archive, request_for, worker_page

from droidasc_mcp import aab_resource_ids, arsc_resource_ids
from droidasc_mcp.server import build_server


def options(**filters):
    return {
        "package_name": None,
        "resource_type": None,
        "name_prefix": None,
        "max_output_bytes": 4096,
        **filters,
    }


def test_arsc_inventory_combines_layouts_and_retains_conflicting_names():
    raw = table(
        package(
            "sample.apk",
            127,
            ["id", "style"],
            ["Label", "Label", "LabelMore", "other"],
            [
                res_type(2, {1: (3, "complex")}),
                res_type(1, {0: (0, "compact"), 5: (3, "full")}, layout=1),
                res_type(1, {0: (1, "full"), 5: (2, "full")}, layout=2),
            ],
            type_id_offset=3,
        )
    )
    found = list(arsc_resource_ids.iter_resource_symbols(raw, **options()))
    assert [(row["resource_id"], row["resource_name"]) for row in found] == [
        ("0x7f040000", "sample.apk:id/Label"),
        ("0x7f040005", "sample.apk:id/LabelMore"),
        ("0x7f040005", "sample.apk:id/other"),
        ("0x7f050001", "sample.apk:style/other"),
    ]
    assert (
        list(
            arsc_resource_ids.iter_resource_symbols(
                raw, **options(resource_type="id", name_prefix="Label")
            )
        )
        == found[:2]
    )
    assert not list(
        arsc_resource_ids.iter_resource_symbols(raw, **options(package_name="Sample.apk"))
    )


def test_arsc_inventory_marks_inherited_names_without_fabricating_them():
    declaration = bytearray(
        package("sample.apk", 127, ["id"], ["title"], [res_type(1, {0: (0, "full")})])
    )
    struct.pack_into("<I", declaration, 276, 0)
    raw = table(declaration)
    found = list(arsc_resource_ids.iter_resource_symbols(raw, **options(resource_type="id")))
    assert found == [
        {
            "package": "sample.apk",
            "name_status": "inherited",
            "resource_id": "0x7f010000",
            "resource_type": "id",
        }
    ]
    assert not list(arsc_resource_ids.iter_resource_symbols(raw, **options(name_prefix="title")))


def test_aab_inventory_preserves_unassigned_and_wire_order():
    raw = embedded(
        2,
        record(
            0,
            "shared",
            record(
                2,
                "id",
                record(4, "flagLate"),
                record(None, "flagUnassigned"),
                record(0, "flagEarly"),
            ),
        ),
    )
    result = list(aab_resource_ids.iter_resource_symbols(raw, **options(name_prefix="flag")))
    assert [(row["name"], row.get("resource_id")) for row in result] == [
        ("flagLate", "0x00020004"),
        ("flagUnassigned", None),
        ("flagEarly", "0x00020000"),
    ]
    assert all(row["resource_name"].startswith("shared:id/") for row in result)


@pytest.mark.anyio
async def test_inventory_filters_pagination_module_and_lookup_handoff(tmp_path, settings):
    raw = embedded(
        2,
        record(
            127,
            "base.pkg",
            record(1, "array", record(0, "labels"), record(1, "langs"), record(2, "other")),
        ),
    )
    feature = embedded(2, record(128, "feat.pkg", record(1, "id", record(0, "feature"))))
    path = tmp_path / "two.aab"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("base/resources.pb", raw)
        archive.writestr("feature/resources.pb", feature)
        archive.writestr("base/manifest/AndroidManifest.xml", "<manifest/>")
        archive.writestr("feature/manifest/AndroidManifest.xml", "<manifest/>")
    async with Client(build_server(settings)) as client:
        opened = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=4096
        )
        key = {"analysis_id": opened["analysis_id"]}
        absent_scope = await call(client, "apk_list_resource_symbols", **key)
        assert absent_scope["status"] == "error"
        args = {**key, "module": "base", "resource_type": "array", "name_prefix": "la", "limit": 1}
        listing = await client.call_tool(
            "apk_list_resource_symbols", {**args, "structured_only": True}
        )
        assert not listing.is_error and not listing.content
        first = listing.structured_content
        assert first["status"] == "ok" and first["crc_verified"] and first["next_offset"] == 1
        assert first["entry"]["path"] == "base/resources.pb" and first["module"] == "base"
        assert first["table_sha256"] == hashlib.sha256(raw).hexdigest()
        second = await call(
            client, "apk_list_resource_symbols", **args, offset=first["next_offset"]
        )
        assert first["total"] == second["total"] == 2 and second["next_offset"] is None
        picked = second["items"][0]
        lookup = await call(
            client,
            "apk_lookup_resource_ids",
            **key,
            module="base",
            resource_ids=[picked["resource_name"], picked["resource_id"]],
        )
        assert all(row["symbol_name"] == picked["resource_name"] for row in lookup["items"])
        assert lookup["table_sha256"] == first["table_sha256"]
        another = await call(client, "apk_list_resource_symbols", **key, module="feature")
        assert another["items"][0]["resource_name"] == "feat.pkg:id/feature"
        assert another["table_sha256"] != first["table_sha256"]
        invalid = await call(
            client,
            "apk_list_resource_symbols",
            **key,
            module="base",
            name_prefix="@base.pkg:array/la",
        )
        assert invalid["code"] == "invalid_query"
        await call(client, "close_artifact", **key)


def test_inventory_worker_reconstructs_all_rows_through_byte_limited_pages(
    tmp_path, monkeypatch, capsysbinary
):
    names = [f"resource_{index:02}_" + "\u2603" * 33 for index in range(20)]
    raw = table(
        package(
            "sample.apk",
            127,
            ["id"],
            names,
            [res_type(1, {i: (i, "full") for i in range(len(names))})],
        )
    )
    path = make_archive(tmp_path, raw, "resources.arsc")
    request = request_for(
        path, cap=2048, operation="resource_inventory", resource_table_budget=len(raw), limit=20
    )
    observed, pages = [], 0
    while True:
        result, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert result["status"] == "ok" and result["total"] == 20, result
        assert result["table_sha256"] == hashlib.sha256(raw).hexdigest()
        pages += 1
        observed.extend(item["name"] for item in result["items"])
        if result["next_offset"] is None:
            assert not result["has_more"]
            break
        assert result["page_limited_by"] == "response_bytes"
        assert result["next_offset"] == len(observed)
        request["query"]["offset"] = result["next_offset"]
    assert observed == names and pages > 1
