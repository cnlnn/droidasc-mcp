"""Binary APK resource names, including multiple entry layouts and configurations."""

import hashlib
import struct
import zipfile
import zlib

import pytest
from mcp import Client
from test_aab_proto_manifest import call

from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.arsc_resource_ids import lookup_resource_ids
from droidasc_mcp.resource_symbols import (
    ResourceFilePaths,
    ResourceReferences,
    ResourceStyleReferences,
)
from droidasc_mcp.server import build_server


def chunk(kind, fields, payload):
    header_size = 8 + len(fields)
    padding = b"\0" * (-(header_size + len(payload)) % 4)
    return struct.pack("<HHI", kind, header_size, header_size + len(payload) + len(padding)) + (
        fields + payload + padding
    )


def pool(strings, *, utf8=True, styled=False):
    indices, pieces = [], bytearray()

    def len8(count):
        return bytes([count]) if count < 128 else bytes([0x80 | (count >> 8), count & 0xFF])

    for value in strings:
        indices.append(len(pieces))
        utf16 = value.encode("utf-16-le")
        if utf8:
            data = value.encode()
            pieces.extend(len8(len(utf16) // 2) + len8(len(data)) + data + b"\0")
        else:
            pieces.extend(struct.pack("<H", len(utf16) // 2) + utf16 + b"\0\0")
    count = len(indices)
    start = 28 + 4 * (count + int(styled))
    if styled:
        pieces.extend(b"\0" * (-len(pieces) % 4))
    styles_at = start + len(pieces) if styled else 0
    return chunk(
        1,
        struct.pack("<5I", count, int(styled), 0x100 if utf8 else 0, start, styles_at),
        struct.pack(f"<{count}I", *indices)
        + (b"\0" * 4 if styled else b"")
        + pieces
        + (struct.pack("<6I", 1, 0, 1, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF) if styled else b""),
    )


def res_type(raw_id, entries, *, layout=0, configuration=b"\x04\x00\x00\x00"):
    offsets, rows = {}, bytearray()
    for entry_id, (key, shape) in entries.items():
        offsets[entry_id] = len(rows)
        if isinstance(shape, tuple):
            form, kind, value = shape
            if form == "compact":
                rows += struct.pack("<HHI", key, kind << 8 | 8, value)
            elif form == "map":
                rows += struct.pack("<HHIII", 16, 1, key, kind, len(value))
                rows += b"".join(
                    struct.pack("<IHBBI", attr, 8, 0, tag, v) for attr, tag, v in value
                )
            else:
                rows += struct.pack("<HHIHBBI", 8, 0, key, 8, 0, kind, value)
        elif shape == "compact":
            rows += struct.pack("<HHI", key, 0x1008, 42)
        elif shape == "complex":
            rows += struct.pack("<HHIII", 16, 1, key, 0, 0)
        else:
            rows += struct.pack("<HHIHBBI", 8, 0, key, 8, 0, 0x10, 42)
    if layout == 1:
        count = len(offsets)
        indices = b"".join(struct.pack("<HH", key, value // 4) for key, value in offsets.items())
    else:
        count = max(offsets, default=-1) + 1
        if layout == 2:
            indices = struct.pack(
                f"<{count}H",
                *(offsets[i] // 4 if i in offsets else 0xFFFF for i in range(count)),
            )
        else:
            indices = struct.pack(f"<{count}I", *(offsets.get(i, 0xFFFFFFFF) for i in range(count)))
    indices += b"\0" * (-len(indices) % 4)
    return chunk(
        0x0201,
        struct.pack("<BBHII", raw_id, layout, 0, count, 20 + len(configuration) + len(indices))
        + configuration,
        indices + rows,
    )


def package(name, pkg_id, types, keys, configs, *, type_id_offset=0):
    name_bytes = name.encode("utf-16-le").ljust(256, b"\0")
    type_pool = pool(types)
    key_pool = pool(keys, utf8=False)
    old_header = type_id_offset is None
    first = 284 if old_header else 288
    header = struct.pack("<I256s4I", pkg_id, name_bytes, first, 0, first + len(type_pool), 0)
    if not old_header:
        header += struct.pack("<I", type_id_offset)
    return chunk(0x0200, header, type_pool + key_pool + b"".join(configs))


def table(*packages, values=None):
    return chunk(2, struct.pack("<I", len(packages)), (values or pool([])) + b"".join(packages))


def test_package_without_local_symbol_pools_does_not_invent_names():
    declaration = bytearray(
        package("sample.apk", 127, ["id"], ["title"], [res_type(1, {0: (0, "full")})])
    )
    struct.pack_into("<I", declaration, 268, 0)
    assert lookup_resource_ids(table(declaration), [0x7F010000], max_output_bytes=4096) == [
        {
            "resource_id": "0x7f010000",
            "status": "not_applicable",
            "code": "resource_symbol_pool_unavailable",
        }
    ]


@pytest.mark.parametrize(
    "config",
    [
        res_type(1, {4: (0, "full"), 1: (0, "full")}, layout=1),
        res_type(1, {0: (1, "compact")}, layout=2),
        res_type(1, {0: (0, "full")}, layout=4),
    ],
)
def test_invalid_declaration_does_not_publish_partial_results(config):
    raw = table(package("sample.apk", 127, ["id"], ["title"], [config]))
    with pytest.raises(ArchiveError) as caught:
        lookup_resource_ids(raw, [0x7F010000, 0x7F010001], max_output_bytes=4096)
    assert caught.value.code == "invalid_resource_table"


@pytest.mark.anyio
async def test_apk_resource_id_handoff_matches_names_not_configuration_values(settings, tmp_path):
    raw = table(
        package(
            "sample.apk",
            0x7F,
            ["id", "style"],
            ["topPanel", "Theme.App", "conflicting", "sparseEntry", "long" + "a" * 131],
            [
                res_type(1, {0: (0, "full"), 3: (1, "compact")}, layout=0),
                res_type(1, {0: (0, "full"), 500: (3, "full")}, layout=1),
                res_type(1, {3: (2, "full")}, layout=2),
                res_type(2, {0: (1, "complex"), 2: (4, "compact")}, layout=2),
            ],
            type_id_offset=2,
        ),
        package(
            "feature",
            0x80,
            ["string"],
            ["label"],
            [res_type(1, {0: (0, "full")})],
            type_id_offset=None,
        ),
    )
    path = tmp_path / "names.apk"
    xml = '<View label="@7F030000" theme="?7F040000" style="@android:01020006"/>'
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AndroidManifest.xml", "<manifest/>")
        archive.writestr("res/layout/view.xml", xml)
        archive.writestr("resources.arsc", raw)
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        lookup = "apk_lookup_resource_ids"
        result = await call(
            client,
            lookup,
            **key,
            resource_ids=[
                "@7F030000",
                "?7F040000",
                "@android:01020006",
                "0x7f030003",
                "0x7f0301f4",
                "0x80010000",
                "0x7f030001",
                "0x7f040002",
                "0x7f030000",
            ],
        )
        assert result["status"] == "ok" and "module" not in result
        assert result["entry"]["path"] == "resources.arsc" and result["entry"]["kind"] == "resource"
        assert result["artifact_sha256"] == opened["sha256"]
        assert result["table_sha256"] == hashlib.sha256(raw).hexdigest()
        assert result["entry"]["crc32"] == f"{zlib.crc32(raw):08x}" and result["crc_verified"]
        assert result["resource_values_resolved"] is False
        assert [row.get("symbol_name", row.get("code")) for row in result["items"]] == [
            "sample.apk:id/topPanel",
            "sample.apk:style/Theme.App",
            "resource_id_not_declared",
            "ambiguous_resource_id",
            "sample.apk:id/sparseEntry",
            "feature:string/label",
            "resource_id_not_declared",
            "sample.apk:style/long" + "a" * 131,
            "sample.apk:id/topPanel",
        ]
        assert (await call(client, lookup, **key, resource_ids=["0x7f030000"], module="base"))[
            "code"
        ] == "invalid_query"
        assert (await call(client, lookup, **key, resource_ids=["@android:7f030000"]))[
            "code"
        ] == "invalid_query"


@pytest.mark.anyio
async def test_apk_resource_id_hands_off_exact_file_paths_without_following_aliases(
    settings, tmp_path
):
    raw = table(
        package(
            "sample.apk",
            0x7F,
            ["xml", "string"],
            ["network_security_config", "alias", "label", "styled", "conflicting"],
            [
                res_type(
                    1,
                    {
                        0: (0, ("full", 3, 1)),
                        1: (1, ("compact", 1, 0x7F010000)),
                        2: (3, ("full", 3, 0)),
                        3: (0, ("full", 3, 1)),
                    },
                ),
                res_type(
                    1,
                    {
                        0: (0, ("compact", 3, 2)),
                        1: (1, ("full", 8, 0x02010002)),
                        3: (4, ("full", 3, 1)),
                    },
                    layout=1,
                ),
                res_type(1, {0: (0, ("full", 3, 1)), 1: (1, ("full", 1, 0x7F010000))}, layout=2),
                res_type(1, {1: (1, ("full", 7, 0)), 3: (0, ("full", 2, 0x01010100))}),
                res_type(2, {0: (2, ("compact", 3, 1))}, layout=2),
            ],
        ),
        values=pool(["res/styled.xml", "res/8G.xml", "res/absent.xml"], styled=True),
    )
    apk = tmp_path / "files.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest target="@7F010000"/>')
        archive.writestr("resources.arsc", raw)
        archive.writestr("res/8G.xml", "<network-security-config/>")
        archive.writestr("res/styled.xml", "<unrelated/>")
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        args = {
            **key,
            "resource_ids": ["@7F010000", "@7F010001", "@7F010002", "@7F020000", "@7F010003"],
        }
        names = await call(client, "apk_lookup_resource_ids", **args)
        assert all("files" not in row for row in names["items"])
        assert all("references" not in row for row in names["items"])
        paths = await call(client, "apk_lookup_resource_ids", **args, include_file_paths=True)
        assert paths["status"] == "ok" and paths["resource_values_resolved"] is False
        assert [row.pop("files", None) for row in paths["items"]] == [
            [
                {"path": "res/8G.xml", "status": "member_present"},
                {"path": "res/absent.xml", "status": "member_missing"},
            ],
            [],
            [],
            [],
            None,
        ]
        assert paths == names
        aliases = await call(
            client,
            "apk_lookup_resource_ids",
            **args,
            include_references=True,
            include_file_paths=True,
        )
        assert aliases["status"] == "ok" and aliases["resource_values_resolved"] is False
        assert aliases["items"][1]["files"] == []
        assert [row.get("references") for row in aliases["items"]] == [
            [],
            [
                {"kind": "attribute", "resource_id": "0x02010002", "dynamic": True},
                {"kind": "resource", "resource_id": "0x7f010000", "dynamic": False},
            ],
            [],
            [],
            None,
        ]
        destination = await call(
            client,
            "apk_lookup_resource_ids",
            **key,
            resource_ids=[aliases["items"][1]["references"][1]["resource_id"]],
            include_file_paths=True,
        )
        assert destination["items"][0]["files"][0]["path"] == "res/8G.xml"
        target = await call(client, "apk_get_resource_content", **key, path="res/8G.xml")
        assert target["content"] == "<network-security-config/>\n"


@pytest.mark.parametrize(
    ("path", "budget", "code"),
    [
        ("res/../no.xml", 4096, "invalid_resource_table"),
        ("res/" + "a" * 900, 128, "response_limit"),
    ],
)
def test_apk_file_lookup_rejects_unsafe_or_overbudget_paths(path, budget, code):
    raw = table(
        package("sample.apk", 127, ["xml"], ["entry"], [res_type(1, {0: (0, ("full", 3, 0))})]),
        values=pool([path], utf8=False),
    )
    ids = [0x7F010000]
    assert lookup_resource_ids(raw, ids, max_output_bytes=budget)[0]["symbol_name"] == (
        "sample.apk:xml/entry"
    )
    targets = ResourceFilePaths({}, prefix="", max_output_bytes=budget)
    with pytest.raises(ArchiveError) as caught:
        lookup_resource_ids(raw, ids, max_output_bytes=budget, file_paths=targets)
    assert caught.value.code == code


def test_apk_references_respect_response_budget_without_expanding_plain_lookup():
    configs = [res_type(1, {0: (0, ("compact", 7, 0x00010000 + i))}) for i in range(48)]
    raw = table(package("sample.apk", 127, ["xml"], ["alias"], configs))
    budget, ids = 256, [0x7F010000]
    assert "references" not in lookup_resource_ids(raw, ids, max_output_bytes=budget)[0]
    with pytest.raises(ArchiveError) as caught:
        lookup_resource_ids(
            raw,
            ids,
            max_output_bytes=budget,
            resource_references=ResourceReferences(max_output_bytes=budget),
        )
    assert caught.value.code == "response_limit"


@pytest.mark.anyio
async def test_apk_style_parent_and_direct_item_handoffs(settings, tmp_path):
    parent, drawable, attr = 0x7F010001, 0x7F020000, 0x7F030000
    items = [
        (attr, 1, drawable),
        (0x010100D4, 2, 0x01010054),
        (0x010100D5, 7, 0),
        (0x010100D6, 16, 5),
    ]
    raw = table(
        package(
            "sample.apk",
            127,
            ["style", "drawable", "attr", "array"],
            ["Theme", "Base", "warning", "banner", "not_a_style"],
            [
                res_type(1, {0: (0, ("map", parent, items)), 1: (1, "complex")}),
                res_type(1, {0: (0, ("map", parent, [items[0]]))}, layout=1),
                res_type(2, {0: (2, ("full", 3, 0))}, layout=2),
                res_type(3, {0: (3, "full")}),
                res_type(4, {0: (4, ("map", parent, items))}),
            ],
        ),
        values=pool(["res/flattened.xml"]),
    )
    apk = tmp_path / "styles.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest theme="@7f010000"/>')
        archive.writestr("resources.arsc", raw)
        archive.writestr("res/flattened.xml", "<vector/>\n")
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        selectors = {**key, "resource_ids": ["sample.apk:style/Theme", "0x7f040000", "0x7f01ffff"]}
        plain = await call(client, "apk_lookup_resource_ids", **selectors)
        assert all("style_references" not in row for row in plain["items"])
        response = await call(
            client, "apk_lookup_resource_ids", **selectors, include_style_references=True
        )
        assert response["resource_values_resolved"] is False
        first, array, absent = response["items"]
        edges = first.pop("style_references")
        assert array.pop("style_references") == []
        assert "style_references" not in absent and response == plain
        assert edges == [
            {
                "role": "parent",
                "target": {"kind": "resource", "resource_id": "0x7f010001", "dynamic": True},
            },
            {
                "role": "item",
                "attribute": {"kind": "attribute", "resource_id": "0x010100d4", "dynamic": False},
                "target": {"kind": "attribute", "resource_id": "0x01010054", "dynamic": False},
            },
            {
                "role": "item",
                "attribute": {"kind": "attribute", "resource_id": "0x7f030000", "dynamic": False},
                "target": {"kind": "resource", "resource_id": "0x7f020000", "dynamic": False},
            },
        ]
        dst = await call(
            client,
            "apk_lookup_resource_ids",
            **key,
            resource_ids=[edges[2]["target"]["resource_id"]],
            include_file_paths=True,
        )
        assert dst["items"][0]["files"] == [
            {"path": "res/flattened.xml", "status": "member_present"}
        ]


def test_apk_style_maps_do_not_read_into_adjacent_entry():
    first = res_type(1, {0: (0, ("map", 0, [])), 1: (1, ("map", 0, [(0x7F020001, 1, 0x7F020000)]))})
    bad = bytearray(first)
    entries_start = struct.unpack_from("<I", bad, 16)[0]
    struct.pack_into("<I", bad, entries_start + 12, 1)
    raw = table(package("sample.apk", 127, ["style"], ["one", "two"], [bad]))
    assert lookup_resource_ids(raw, [0x7F010000], max_output_bytes=4096)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as caught:
        lookup_resource_ids(
            raw,
            [0x7F010000],
            max_output_bytes=4096,
            style_references=ResourceStyleReferences(max_output_bytes=4096),
        )
    assert caught.value.code == "invalid_resource_table"


def test_apk_style_references_share_the_existing_response_bound():
    items = [(0x7F020000 + i, 1, 0x7F030000) for i in range(32)]
    raw = table(
        package("sample.apk", 127, ["style"], ["one"], [res_type(1, {0: (0, ("map", 0, items))})])
    )
    ids, budget = [0x7F010000], 512
    assert lookup_resource_ids(raw, ids, max_output_bytes=budget)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as caught:
        lookup_resource_ids(
            raw,
            ids,
            max_output_bytes=budget,
            style_references=ResourceStyleReferences(max_output_bytes=budget),
        )
    assert caught.value.code == "response_limit"


@pytest.mark.anyio
async def test_apk_configuration_provenance_keeps_distinct_edges_and_dedups_shared_items(
    settings, tmp_path
):
    default = struct.pack("<I", 4)
    rtl = bytearray(64)
    struct.pack_into("<I", rtl, 0, len(rtl))
    rtl[28] = 0x80
    night = bytearray(64)
    struct.pack_into("<I", night, 0, len(night))
    night[29] = 0x20
    icon = "res/redacted_map.xml"
    parent, style_prop = 0x7F020001, 0x010100D4
    compound = ("map", parent, [(style_prop, 1, 0x7F010001)])
    raw = table(
        package(
            "sample.apk",
            127,
            ["drawable", "style"],
            ["alias", "icon", "base", "theme"],
            [
                res_type(1, {0: (0, ("compact", 1, 0x7F010001)), 1: (1, ("compact", 3, 0))}),
                res_type(1, {0: (0, ("full", 1, 0x7F010002))}, layout=1, configuration=rtl),
                res_type(1, {1: (1, ("compact", 3, 0))}, layout=2, configuration=night),
                res_type(2, {0: (3, ("map", parent, [])), 1: (2, "complex")}),
                res_type(2, {0: (3, compound)}, layout=1, configuration=night),
                res_type(2, {0: (3, compound)}, layout=2, configuration=night),
            ],
        ),
        values=pool([icon]),
    )
    apk = tmp_path / "configured.apk"
    with zipfile.ZipFile(apk, "w") as z:
        z.writestr("AndroidManifest.xml", "<manifest/>")
        z.writestr("resources.arsc", raw)
        z.writestr(icon, "<vector/>")
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        args = dict(
            analysis_id=opened["analysis_id"],
            resource_ids=[
                "sample.apk:drawable/alias",
                "0x7f010001",
                "0x7f020000",
                "0x7f02ffff",
            ],
        )
        all_edges = dict(
            include_file_paths=True, include_references=True, include_style_references=True
        )
        plain = await call(client, "apk_lookup_resource_ids", **args, **all_edges)
        configured = await call(
            client, "apk_lookup_resource_ids", **args, **all_edges, include_configurations=True
        )
        assert configured["resource_values_resolved"] is False
        alias, file, style, absent = configured["items"]
        assert "configurations" not in absent
        assert [edge["configuration_indices"] for edge in alias["references"]] == [[0], [1]]
        assert [edge["configuration_indices"] for edge in style["style_references"]] == [
            [0, 1],
            [1],
        ]
        assert file["files"][0]["configuration_indices"] == [0, 1]
        for row, alternate, qualifiers in [
            (alias, rtl, {"layout_direction": "ldrtl"}),
            (file, night, {"ui_mode_night": "night"}),
            (style, night, {"ui_mode_night": "night"}),
        ]:
            assert row["configurations"] == [
                {
                    "qualifiers": {},
                    "raw_sha256": hashlib.sha256(default).hexdigest(),
                    "unrecognized": [],
                },
                {
                    "qualifiers": qualifiers,
                    "raw_sha256": hashlib.sha256(alternate).hexdigest(),
                    "unrecognized": [],
                },
            ]
            row.pop("configurations")
            for field in ("files", "references", "style_references"):
                for edge in row[field]:
                    edge.pop("configuration_indices")
        assert configured == plain
        metadata = await call(
            client, "apk_lookup_resource_ids", **args, include_configurations=True
        )
        assert "configurations" in metadata["items"][0] and "references" not in metadata["items"][0]


@pytest.mark.anyio
async def test_binary_resource_table_absent_and_malformed_are_distinct(settings, tmp_path):
    async with Client(build_server(settings)) as client:
        for label, data, code in (
            ("absent", None, "resource_table_not_found"),
            ("invalid", b"\x02\0\x0c\0\xff\xff\xff\xff", "invalid_resource_table"),
        ):
            apk = tmp_path / f"{label}.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", "<manifest/>")
                if data is not None:
                    archive.writestr("resources.arsc", data)
            opened = await call(
                client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2
            )
            result = await call(
                client,
                "apk_lookup_resource_ids",
                analysis_id=opened["analysis_id"],
                resource_ids=["0x7f010000"],
            )
            assert result["code"] == code and "items" not in result


@pytest.mark.anyio
async def test_resource_name_handoff_is_exact_with_order_and_paths(settings, tmp_path):
    raw = table(
        package(
            "sample.apk",
            0x7F,
            ["xml", "style", "attr"],
            ["Config", "duplicate", "clashes", "other", "Theme.App", "label"],
            [
                res_type(
                    1,
                    {
                        0: (0, ("full", 3, 0)),
                        1: (1, "full"),
                        2: (1, "full"),
                        3: (2, "full"),
                    },
                ),
                res_type(1, {0: (0, ("compact", 3, 0)), 3: (3, "full")}, layout=1),
                res_type(2, {5: (4, "complex")}, layout=2),
                res_type(3, {0: (5, "full")}, layout=2),
            ],
            type_id_offset=1,
        ),
        values=pool(["res/config.xml"]),
    )
    apk = tmp_path / "resources.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest config="@sample.apk:xml/Config"/>')
        archive.writestr("resources.arsc", raw)
        archive.writestr("res/config.xml", "<config/>")
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        result = await call(
            client,
            "apk_lookup_resource_ids",
            **key,
            include_file_paths=True,
            resource_ids=[
                "@sample.apk:xml/Config",
                "@7F020000",
                "?*sample.apk:attr/label",
                "sample.apk:style/Theme.App",
                "sample.apk:xml/config",
                "sample.apk:xml/duplicate",
                "sample.apk:xml/clashes",
                "@android:xml/Config",
                "sample.apk:xml/Config",
            ],
        )
        assert result["status"] == "ok"
        rows = result["items"]
        assert dict(rows[1], resource_name="sample.apk:xml/Config") == rows[0] == rows[-1]
        assert rows[0]["files"] == [{"path": "res/config.xml", "status": "member_present"}]
        assert rows[2]["resource_id"] == "0x7f040000"
        assert rows[3]["resource_id"] == "0x7f030005"
        assert [(row.get("resource_id"), row["code"]) for row in rows[4:8]] == [
            (None, "resource_name_not_declared"),
            (None, "ambiguous_resource_name"),
            ("0x7f020003", "ambiguous_resource_id"),
            (None, "resource_name_not_declared"),
        ]
