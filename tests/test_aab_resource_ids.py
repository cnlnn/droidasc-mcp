"""The selected module owns resource symbol names, not resolved values."""

import hashlib
import zipfile
import zlib

import pytest
from mcp import Client
from test_aab_proto_manifest import call, embedded

from droidasc_mcp.aab_resource_ids import find_resource_ids_by_names, lookup_resource_ids
from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.resource_symbols import (
    AMBIGUOUS,
    UNASSIGNED,
    ResourceConfigurations,
    ResourceFilePaths,
)
from droidasc_mcp.server import build_server


def varint(value):
    tail = bytearray()
    while value >= 128:
        tail.append((value & 127) | 128)
        value >>= 7
    return bytes(tail) + bytes([value])


def scalar(value, field=1):
    return varint(field << 3) + varint(value)


def record(number, name, *children):
    # Put repeated child records before the ID and name to exercise protobuf field ordering.
    fields = b"".join(embedded(3, child) for child in children)
    if number is not None:
        fields += embedded(1, scalar(number) if number else b"")
    return fields + embedded(2, name)


def test_exact_names_scan_selected_aab_declarations_and_keep_ambiguity():
    fixture = record(
        127,
        "com.fixture",
        record(
            1,
            "xml",
            record(0, "name"),
            record(1, "differentIds"),
            record(2, "differentIds"),
            record(3, "identicalIds"),
            record(3, "identicalIds"),
            record(None, "noEntryId"),
            record(4, b"unrequested" * 4096),
        ),
        record(None, "attr", record(0, "noTypeId")),
    )
    other = record(None, "com.other", record(1, "xml", record(0, "noPackageId")))
    shared = record(0, "com.shared", record(1, "xml", record(0, "name")))
    table = b"".join(embedded(2, package) for package in (fixture, other, shared))
    expected = {
        ("com.fixture", "xml", "name"): 0x7F010000,
        ("com.fixture", "xml", "differentIds"): AMBIGUOUS,
        ("com.fixture", "xml", "identicalIds"): AMBIGUOUS,
        ("com.fixture", "xml", "noEntryId"): UNASSIGNED,
        ("com.fixture", "attr", "noTypeId"): UNASSIGNED,
        ("com.other", "xml", "noPackageId"): UNASSIGNED,
        ("com.shared", "xml", "name"): 0x00010000,
    }
    missed = {
        ("com.fixture", "xml", "Name"),
        ("com.fixture", "attr", "name"),
        ("com.fixture", "xml", "unrequested"),
        ("com.Fixture", "xml", "name"),
    }
    assert find_resource_ids_by_names(table, set(expected) | missed) == expected


@pytest.mark.parametrize(
    "data",
    [
        b"\x10\x7f",  # ResourceTable.package encoded as a scalar.
        embedded(2, record(0x100, "package")),
        embedded(2, record(127, "package", record(0, "id"))),
        embedded(2, record(127, "package", record(1, "id", record(0x10000, "outOfRange")))),
        embedded(2, record(127, "package", record(1, "id", record(0, b"\xff")))),
        embedded(2, record(127, "package", record(1, "id", record(0, "bad/name")))),
        embedded(2, embedded(1, scalar(127)) + record(127, "duplicate")),
    ],
)
def test_resource_table_wire_and_id_errors_do_not_return_partial_evidence(data):
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(data, [0x7F010000], max_output_bytes=4096)
    assert exc.value.code == "invalid_resource_table"


def test_resource_symbols_bound_repeated_and_single_large_names_before_reply():
    table = embedded(
        2, record(127, "package", record(1, "id", record(0, "a" * 900), record(1, "b" * 16_000)))
    )
    assert lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096)[0]["status"] == "ok"
    for ids in ([0x7F010000] * 5, [0x7F010001]):
        with pytest.raises(ArchiveError) as exc:
            lookup_resource_ids(table, ids, max_output_bytes=4096)
        assert exc.value.code == "response_limit"


def config_value(item, *, field=6, configuration=None):
    return configured(field, configuration, embedded(4, item))


def file_item(path):
    return embedded(5, embedded(1, path))


def configured(field, configuration, value):
    prefix = embedded(1, configuration) if configuration is not None else b""
    return embedded(field, prefix + embedded(2, value))


def style_value(style, *, field=6, configuration=None):
    return configured(field, configuration, embedded(5, embedded(2, style)))


@pytest.mark.anyio
async def test_aab_configurations_link_declared_files_scalar_and_style_edges(settings, tmp_path):
    rtl = scalar(2, 4) + scalar(17, 24)
    rtl_unknown = rtl + scalar(99, 16) + scalar(1, 27) + scalar(2, 27)
    night = scalar(1, 17)
    file = file_item("res/SV.xml")
    reference = embedded(1, scalar(0x7F020001, 2))
    parent = embedded(1, scalar(0x7F030001, 2))
    key = embedded(3, scalar(0x01010054, 2))
    style_item = embedded(3, key + embedded(4, reference))
    alias = (
        record(0, "alias") + config_value(reference) + config_value(reference, configuration=b"")
    )
    alias += config_value(reference, configuration=rtl) * 2
    alias += config_value(embedded(7, scalar(1, 6)), configuration=rtl_unknown)
    alias += config_value(reference, field=8, configuration=b"invalid configuration")
    icon = record(1, "target") + config_value(file) + config_value(file, configuration=rtl)
    style = record(0, "Theme") + style_value(parent)
    style += style_value(parent + style_item, configuration=night)
    table = embedded(
        2,
        record(
            127,
            "com.fixture",
            record(2, "drawable", alias, icon),
            record(3, "style", style, record(1, "Parent")),
        ),
    )
    path = tmp_path / "configs.aab"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("base/manifest/AndroidManifest.xml", "<manifest/>")
        archive.writestr("base/resources.pb", table)
        archive.writestr("base/res/SV.xml", "<vector/>")

    def expected_config(raw, qualifiers=None, unrecognized=()):
        return {
            "qualifiers": qualifiers or {},
            "raw_sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None,
            "unrecognized": list(unrecognized),
        }

    rtl_axes = {"layout_direction": "ldrtl", "sdk_version": 17}
    default = expected_config(None)
    ldrtl = expected_config(rtl, rtl_axes)
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        tool = "apk_lookup_resource_ids"
        args = {
            "analysis_id": opened["analysis_id"],
            "resource_ids": [
                "@com.fixture:drawable/alias",
                "0x7f020001",
                "@com.fixture:style/Theme",
                "0x7f030001",
                "0x7f0300ff",
            ],
        }
        options = dict(
            include_file_paths=True, include_references=True, include_style_references=True
        )
        selected = await call(client, tool, **args, **options, include_configurations=True)
        assert selected["crc_verified"] and not selected["resource_values_resolved"]
        assert selected["table_sha256"] == hashlib.sha256(table).hexdigest()
        alias_row, icon_row, style_row, parent_row, absent = selected["items"]
        assert alias_row["configurations"] == [
            default,
            expected_config(b""),
            ldrtl,
            expected_config(rtl_unknown, rtl_axes, ("field_27", "ui_mode_type")),
        ]
        assert alias_row["references"][0]["configuration_indices"] == [0, 1, 2]
        assert icon_row["configurations"] == [default, ldrtl]
        assert icon_row["files"] == [
            {
                "path": "base/res/SV.xml",
                "status": "member_present",
                "configuration_indices": [0, 1],
            }
        ]
        assert style_row["configurations"] == [
            default,
            expected_config(night, {"ui_mode_night": "night"}),
        ]
        parent_edge, item_edge = style_row["style_references"]
        assert (parent_edge["role"], parent_edge["configuration_indices"]) == ("parent", [0, 1])
        assert (item_edge["role"], item_edge["configuration_indices"]) == ("item", [1])
        assert parent_row["configurations"] == [] and "configurations" not in absent
        provenance_only = await call(client, tool, **args, include_configurations=True)
        legacy = await call(client, tool, **args, **options)
        for flat, indexed, only in zip(
            legacy["items"], selected["items"], provenance_only["items"], strict=True
        ):
            assert "configurations" not in flat
            assert only.get("configurations") == indexed.get("configurations")
            for field in ("files", "references", "style_references"):
                assert field not in only
                if field in flat:
                    assert flat[field] == [
                        {k: v for k, v in edge.items() if k != "configuration_indices"}
                        for edge in indexed[field]
                    ]


@pytest.mark.parametrize(
    "body",
    [
        embedded(1, scalar(1, 4) * 2),
        embedded(1, embedded(4, "wrong wire type")),
        embedded(1, embedded(3, b"\xff")),
        embedded(1, scalar(0x100000000, 18)),
        scalar(7),
        embedded(1, b"") * 2,
    ],
)
def test_aab_malformed_configuration_is_rejected_only_when_requested(body):
    source = record(0, "File") + embedded(
        6, body + embedded(2, embedded(4, file_item("res/X.xml")))
    )
    table = embedded(2, record(127, "fixture", record(1, "xml", source)))
    assert lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(
            table,
            [0x7F010000],
            max_output_bytes=4096,
            configurations=ResourceConfigurations(max_output_bytes=4096),
        )
    assert exc.value.code == "invalid_resource_table"


def test_aab_configurations_decode_all_known_axes():
    axes = {
        1: (310, "mcc", 310),
        2: (0xFFFF, "mnc", 0),
        3: ("sr-Latn-RS", "locale", "sr-Latn-RS"),
        4: (1, "layout_direction", "ldltr"),
        5: (1280, "screen_width", 1280),
        6: (720, "screen_height", 720),
        7: (1280, "screen_width_dp", 1280),
        8: (720, "screen_height_dp", 720),
        9: (600, "smallest_screen_width_dp", 600),
        10: (4, "screen_layout_size", "xlarge"),
        11: (2, "screen_layout_long", "notlong"),
        12: (1, "screen_round", "round"),
        13: (1, "wide_color_gamut", "widecg"),
        14: (2, "hdr", "lowdr"),
        15: (2, "orientation", "land"),
        16: (4, "ui_mode_type", "television"),
        17: (2, "ui_mode_night", "notnight"),
        18: (0xFFFF, "density", "nodpi"),
        19: (3, "touchscreen", "finger"),
        20: (3, "keys_hidden", "keyssoft"),
        21: (3, "keyboard", "12key"),
        22: (2, "nav_hidden", "navhidden"),
        23: (3, "navigation", "trackball"),
        24: (34, "sdk_version", 34),
        25: ("custom product", "product", "custom product"),
        26: (2, "grammatical_gender", "feminine"),
    }

    def encode(field, value):
        if isinstance(value, str):
            raw = value.encode()
            return varint((field << 3) | 2) + varint(len(raw)) + raw
        return scalar(value, field)

    raw = b"".join(encode(field, value) for field, (value, _, _) in axes.items())
    source = record(0, "File") + config_value(file_item("res/X.xml"), configuration=raw)
    table = embedded(2, record(127, "fixture", record(1, "xml", source)))
    rows = lookup_resource_ids(
        table,
        [0x7F010000],
        max_output_bytes=4096,
        configurations=ResourceConfigurations(max_output_bytes=4096),
    )
    assert rows[0]["configurations"] == [
        {
            "qualifiers": {name: qualifier for _, name, qualifier in axes.values()},
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "unrecognized": [],
        }
    ]


@pytest.mark.anyio
async def test_aab_style_edges_keep_keys_followups_and_module_scope(settings, tmp_path):
    parent = embedded(1, embedded(3, "com.fixture:style/Parent") + scalar(0, 4))
    key = embedded(3, scalar(0x7F010001, 2) + embedded(3, "com.fixture:attr/featureIcon"))
    icon = embedded(1, scalar(0x7F030001, 2) + embedded(3, "com.fixture:drawable/icon"))
    fallback = embedded(1, scalar(1) + scalar(0x01010054, 2) + embedded(5, scalar(1)))
    plain = embedded(7, scalar(0, 6))
    null = embedded(1, b"")

    def pair(item):
        return embedded(3, embedded(4, item) + key)

    source = record(0, "Theme")
    source += style_value(parent + pair(icon) + pair(plain) + pair(null))
    source += style_value(pair(fallback) + pair(icon) + parent)
    source += style_value(embedded(1, scalar(0x7F0200FF, 2)), field=8)
    parent_entry = record(1, "Parent")
    icon_entry = record(1, "icon") + config_value(file_item("res/hidden.xml"))
    # A compound payload under a non-style declaration is not a style.
    non_style = record(2, "notStyle") + style_value(parent)
    base = embedded(
        2,
        record(
            127,
            "com.fixture",
            record(1, "attr", record(1, "featureIcon")),
            record(2, "style", source, parent_entry),
            record(3, "drawable", icon_entry, non_style),
        ),
    )
    feature = embedded(2, record(127, "com.fixture", record(2, "style", record(0, "Theme"))))
    path = tmp_path / "styles.aab"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for module, table in (("base", base), ("feature", feature)):
            archive.writestr(f"{module}/manifest/AndroidManifest.xml", "<manifest/>")
            archive.writestr(f"{module}/resources.pb", table)
        archive.writestr("base/res/hidden.xml", "<vector/>")

    async with Client(build_server(settings)) as client:
        opened = await call(
            client,
            "load_artifact",
            path=str(path),
            module=["base", "feature"],
            max_uncompressed_bytes=1024**2,
        )
        args = {"analysis_id": opened["analysis_id"], "module": "base"}
        tool = "apk_lookup_resource_ids"
        query = {"resource_ids": ["@com.fixture:style/Theme", "0x7f030002", "0x7f0200ff"]}
        default = await call(client, tool, **args, **query, include_references=True)
        assert default["items"][0]["references"] == []
        assert "style_references" not in default["items"][0]
        selected = await call(
            client, tool, **args, **query, include_style_references=True, include_references=True
        )
        assert selected["crc_verified"] and not selected["resource_values_resolved"]
        assert selected["table_sha256"] == hashlib.sha256(base).hexdigest()
        theme, not_style, missing = selected["items"]
        key_reference = {
            "kind": "attribute",
            "resource_id": "0x7f010001",
            "resource_name": "com.fixture:attr/featureIcon",
            "dynamic": False,
        }
        parent_reference = {
            "kind": "resource",
            "resource_name": "com.fixture:style/Parent",
            "dynamic": False,
            "private": False,
        }
        assert theme == {
            **default["items"][0],
            "style_references": [
                {"role": "parent", "target": parent_reference},
                {
                    "role": "item",
                    "attribute": key_reference,
                    "target": {"kind": "attribute", "resource_id": "0x01010054", "dynamic": True},
                },
                {
                    "role": "item",
                    "attribute": key_reference,
                    "target": {
                        "kind": "resource",
                        "resource_id": "0x7f030001",
                        "resource_name": "com.fixture:drawable/icon",
                        "dynamic": False,
                    },
                },
            ],
        }
        assert not_style["style_references"] == []
        assert "style_references" not in missing
        other = await call(
            client,
            tool,
            **{**args, "module": "feature"},
            resource_ids=query["resource_ids"][:1],
            include_style_references=True,
        )
        assert other["items"][0]["style_references"] == []
        follow = await call(
            client,
            tool,
            **args,
            resource_ids=[
                theme["style_references"][0]["target"]["resource_name"],
                theme["style_references"][2]["target"]["resource_id"],
            ],
            include_file_paths=True,
        )
        assert [row["resource_id"] for row in follow["items"]] == ["0x7f020001", "0x7f030001"]
        physical = follow["items"][1]["files"][0]
        assert physical == {"path": "base/res/hidden.xml", "status": "member_present"}
        entry = await call(
            client,
            "apk_get_resource_content",
            analysis_id=args["analysis_id"],
            path=physical["path"],
        )
        assert entry["content"] == "<vector/>\n"


@pytest.mark.parametrize(
    "variant",
    [
        style_value(embedded(1, b"") * 2),
        style_value(embedded(1, scalar(1) + scalar(0x7F020001, 2))),
        style_value(embedded(3, embedded(4, embedded(1, scalar(0x7F030001, 2))))),
        style_value(
            embedded(3, embedded(3, b"") + embedded(4, embedded(1, scalar(0x7F030001, 2))))
        ),
        style_value(embedded(3, embedded(3, b"") + embedded(4, embedded(1, b"") + file_item("x")))),
        embedded(6, embedded(2, embedded(5, embedded(2, b"") + embedded(4, b"")))),
    ],
)
def test_aab_style_invalid_wire_is_not_accepted_as_an_edge(variant):
    class UnexpectedStyle:
        def reference(self, kind, *, target_id, name, **kwargs):
            return {"kind": kind} if target_id or name else None

        def add(self, *args, **kwargs):
            pytest.fail("malformed style must not emit an edge")

    table = embedded(2, record(127, "fixture", record(2, "style", record(0, "bad") + variant)))
    assert lookup_resource_ids(table, [0x7F020000], max_output_bytes=4096)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(
            table, [0x7F020000], max_output_bytes=4096, style_references=UnexpectedStyle()
        )
    assert exc.value.code == "invalid_resource_table"


@pytest.mark.anyio
async def test_aab_reference_edges_preserve_variants_without_following_them(settings, tmp_path):
    file_target = embedded(1, scalar(0x7F010001, 2) + embedded(3, "com.fixture:xml/target"))
    theme_target = embedded(
        1,
        scalar(1) + embedded(3, "com.fixture:attr/theme") + scalar(0, 4) + embedded(5, scalar(1)),
    )
    framework = embedded(1, scalar(0x01020006, 2))
    disabled = embedded(1, scalar(0x7F010002, 2))
    source = record(0, "alias") + b"".join(
        config_value(value)
        for value in (file_target, file_target, theme_target, framework, embedded(1, b""))
    )
    source += config_value(disabled, field=8)
    next_target = record(1, "target") + config_value(file_item("res/renamed.xml"))
    table = embedded(2, record(127, "com.fixture", record(1, "xml", source, next_target)))
    path = tmp_path / "refs.aab"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("base/manifest/AndroidManifest.xml", "<manifest/>")
        archive.writestr("base/resources.pb", table)
        archive.writestr("base/res/renamed.xml", "<target/>")

    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        args = dict(analysis_id=opened["analysis_id"])
        ordinary = await call(
            client, "apk_lookup_resource_ids", **args, resource_ids=["0x7f010000"]
        )
        assert "references" not in ordinary["items"][0]
        edges = await call(
            client,
            "apk_lookup_resource_ids",
            **args,
            resource_ids=["@com.fixture:xml/alias"],
            include_file_paths=True,
            include_references=True,
        )
        assert edges["table_sha256"] == hashlib.sha256(table).hexdigest()
        assert edges["crc_verified"] is True and edges["resource_values_resolved"] is False
        row = edges["items"][0]
        assert row["files"] == []
        assert sorted(row["references"], key=lambda target: target.get("resource_id", "")) == [
            {
                "kind": "attribute",
                "resource_name": "com.fixture:attr/theme",
                "dynamic": True,
                "private": False,
            },
            {"kind": "resource", "resource_id": "0x01020006", "dynamic": False},
            {
                "kind": "resource",
                "resource_id": "0x7f010001",
                "resource_name": "com.fixture:xml/target",
                "dynamic": False,
            },
        ]
        target = await call(
            client,
            "apk_lookup_resource_ids",
            **args,
            resource_ids=["0x7f010001", "@com.fixture:xml/target"],
            include_file_paths=True,
            include_references=True,
        )
        assert [selected["references"] for selected in target["items"]] == [[], []]
        files = [{"path": "base/res/renamed.xml", "status": "member_present"}]
        assert [selected["files"] for selected in target["items"]] == [files, files]
        xml = await call(client, "apk_get_resource_content", **args, path=files[0]["path"])
        assert xml["content"] == "<target/>\n"
        assert (await call(client, "close_artifact", **args))["closed"]


@pytest.mark.parametrize(
    "ref",
    [
        scalar(2),
        scalar(0x100000000, 2),
        scalar(0x7F010001, 2) + scalar(0x7F010002, 2),
        embedded(2, b"invalid wire type"),
        scalar(2, 4),
        embedded(5, scalar(1) + scalar(0)),
        embedded(5, scalar(2)),
    ],
)
def test_resource_reference_decoder_rejects_invalid_wire_without_affecting_name_lookup(ref):
    class UnexpectedEdge:
        def add(self, *args, **kwargs):
            pytest.fail("malformed reference must not emit an edge")

    entry = record(0, "alias") + config_value(embedded(1, ref))
    table = embedded(2, record(127, "fixture", record(1, "xml", entry)))
    assert lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(
            table, [0x7F010000], max_output_bytes=4096, resource_references=UnexpectedEdge()
        )
    assert exc.value.code == "invalid_resource_table"


@pytest.mark.anyio
async def test_resource_file_paths_stay_in_the_selected_aab_module(settings, tmp_path):
    source = (
        record(0, "config")
        + config_value(file_item("res/renamed.xml"))
        + config_value(file_item("res/renamed.xml"))
        + config_value(file_item("res/missing.xml"))
        + config_value(file_item("res/disabled.xml"), field=8)
        + config_value(embedded(2, embedded(1, "res/not_a_file.xml")))
        + config_value(embedded(1, embedded(3, "com.fixture:xml/alias")))
        + embedded(6, embedded(2, embedded(5, embedded(4, file_item("res/compound.xml")))))
    )
    fileless = record(1, "alias") + config_value(embedded(1, embedded(3, "com.fixture:xml/config")))
    base = embedded(
        2,
        record(
            127,
            "com.fixture",
            record(
                1,
                "xml",
                source,
                fileless,
                record(4, "ambiguous"),
                record(5, "ambiguous"),
                record(None, "unassigned"),
            ),
        ),
    )
    feature = embedded(
        2,
        record(
            127,
            "com.fixture",
            record(1, "xml", record(0, "config") + config_value(file_item("res/disabled.xml"))),
        ),
    )
    path = tmp_path / "files.aab"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for module, table in (("base", base), ("feature", feature)):
            archive.writestr(f"{module}/manifest/AndroidManifest.xml", "<manifest/>")
            archive.writestr(f"{module}/resources.pb", table)
        archive.writestr("base/res/renamed.xml", "<config/>")
        archive.writestr("base/res/disabled.xml", "<disabled/>")
        archive.writestr("base/res/not_a_file.xml", "<string/>")
        archive.writestr("base/res/compound.xml", "<compound/>")
        archive.writestr("feature/res/missing.xml", "<wrong-module/>")
        archive.writestr("feature/res/disabled.xml", "<feature-config/>")

    async with Client(build_server(settings)) as client:
        opened = await call(
            client,
            "load_artifact",
            path=str(path),
            module=["base", "feature"],
            max_uncompressed_bytes=1024**2,
        )
        handle = {"analysis_id": opened["analysis_id"]}
        args = {
            **handle,
            "module": "base",
            "resource_ids": ["0x7f010000", "0x7f010001", "0x7f010002"],
        }
        tool = "apk_lookup_resource_ids"
        names_only = await call(client, tool, **args)
        files = await call(client, tool, **args, include_file_paths=True)
        assert files["table_sha256"] == hashlib.sha256(base).hexdigest()
        assert files["crc_verified"] is True and files["resource_values_resolved"] is False
        assert files["items"][0]["symbol_name"] == "com.fixture:xml/config"
        assert sorted(files["items"][0]["files"], key=lambda row: row["path"]) == [
            {"path": "base/res/missing.xml", "status": "member_missing"},
            {"path": "base/res/renamed.xml", "status": "member_present"},
        ]
        assert files["items"][1]["files"] == []
        assert "files" not in files["items"][2]
        assert names_only["items"] == [
            {key: value for key, value in row.items() if key != "files"} for row in files["items"]
        ]
        selected = await call(
            client, tool, **{**args, "module": "feature"}, include_file_paths=True
        )
        assert selected["items"][0]["files"] == [
            {"path": "feature/res/disabled.xml", "status": "member_present"}
        ]
        refs = ["@com.fixture:xml/config", "com.fixture:xml/alias", "@com.fixture:xml/ambiguous"]
        named = await call(
            client,
            tool,
            **{**args, "resource_ids": [*refs, "0x7f010000", "@com.fixture:xml/unassigned"]},
            include_file_paths=True,
        )
        assert named["items"] == [
            {**files["items"][0], "resource_name": "com.fixture:xml/config"},
            {**files["items"][1], "resource_name": "com.fixture:xml/alias"},
            {
                "resource_name": "com.fixture:xml/ambiguous",
                "status": "not_applicable",
                "code": "ambiguous_resource_name",
            },
            files["items"][0],
            {
                "resource_name": "com.fixture:xml/unassigned",
                "status": "not_applicable",
                "code": "resource_id_unassigned",
            },
        ]
        wrong_module = await call(
            client,
            tool,
            **{**args, "module": "feature", "resource_ids": refs[:2]},
            include_file_paths=True,
        )
        assert wrong_module["items"] == [
            {**selected["items"][0], "resource_name": "com.fixture:xml/config"},
            {
                "resource_name": "com.fixture:xml/alias",
                "status": "not_applicable",
                "code": "resource_name_not_declared",
            },
        ]
        entry_path = next(
            row["path"] for row in named["items"][0]["files"] if row["status"] == "member_present"
        )
        xml = await call(client, "apk_get_resource_content", **handle, path=entry_path)
        assert xml["content"] == "<config/>\n"


@pytest.mark.parametrize(
    "encoded",
    [
        config_value(file_item("res/one.xml") + embedded(2, embedded(1, "literal"))),
        config_value(file_item("res/one.xml") + file_item("res/one.xml")),
        config_value(embedded(5, embedded(1, "res/one.xml") + embedded(1, "res/two.xml"))),
        config_value(embedded(5, b"")),
        embedded(6, embedded(2, embedded(4, file_item("res/one.xml")) + embedded(5, b""))),
        embedded(6, embedded(2, embedded(4, file_item("res/one.xml"))) * 2),
    ],
)
def test_aab_file_lookup_rejects_conflicting_shapes_without_affecting_name_lookup(encoded):
    class UnexpectedPath:
        def add(self, *args, **kwargs):
            pytest.fail("one malformed config must not emit a file path")

    table = embedded(2, record(127, "fixture", record(1, "xml", record(0, "bad") + encoded)))
    assert lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096)[0]["status"] == "ok"
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096, file_paths=UnexpectedPath())
    assert exc.value.code == "invalid_resource_table"


@pytest.mark.parametrize("bad_path", [b"res/\xff.xml", "../other/res/file.xml"])
def test_aab_file_lookup_rejects_invalid_paths_without_guessing_other_modules(bad_path):
    entry = record(0, "badPath") + config_value(file_item(bad_path))
    valid = record(1, "safePath") + config_value(file_item("res/declared.xml"))
    table = embedded(2, record(127, "fixture", record(1, "xml", entry, valid)))
    paths = ResourceFilePaths({}, prefix="base/", max_output_bytes=4096)
    assert lookup_resource_ids(table, [0x7F010001], max_output_bytes=4096, file_paths=paths)[0][
        "files"
    ] == [{"path": "base/res/declared.xml", "status": "member_missing"}]
    with pytest.raises(ArchiveError) as exc:
        lookup_resource_ids(table, [0x7F010000], max_output_bytes=4096, file_paths=paths)
    assert exc.value.code == "invalid_resource_table"


@pytest.mark.anyio
async def test_module_resource_ids_preserve_order_and_table_evidence(settings, tmp_path):
    theme = record(0, "dialogPadding") + embedded(6, b"opaque config bytes")
    styles = record(2, "style", record(1, "Theme.App"), record(None, "notAssigned"))
    names = record(1, "attr", theme)
    ids = record(9, "id", record(4, "first"), record(4, "conflict"))
    table = embedded(2, record(127, "com.fixture", names, styles, ids))
    table += embedded(5, b"dynamic ref table is not a declaration")
    feature = embedded(2, record(127, "com.fixture", record(1, "attr", record(0, "featureOnly"))))
    path = tmp_path / "symbols.aab"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("base", "feature", "no_table"):
            archive.writestr(f"{name}/manifest/AndroidManifest.xml", "<manifest/>")
        archive.writestr("base/resources.pb", table)
        archive.writestr("feature/resources.pb", feature)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    tool = "apk_lookup_resource_ids"
    async with Client(build_server(settings)) as client:
        args = {"path": str(path), "max_uncompressed_bytes": 1024**2}
        opened = await call(client, "load_artifact", **args, module=["base", "feature", "no_table"])
        key = {"analysis_id": opened["analysis_id"]}
        requested = ["?0x7F010000", "@*0x7f020001", "@0x01020006", "0x7f090004", "0x7f010000"]
        missing = await call(client, tool, **key, resource_ids=requested)
        assert (missing["status"], missing["code"]) == ("error", "ambiguous_module")
        rows = await call(client, tool, **key, resource_ids=requested, module="base")
        assert rows["status"] == "ok" and rows["module"] == "base"
        assert rows["entry"]["path"] == "base/resources.pb" and rows["entry"]["module"] == "base"
        assert rows["artifact_sha256"] == original and rows["crc_verified"] is True
        assert rows["entry"]["crc32"] == f"{zlib.crc32(table):08x}"
        assert rows["table_sha256"] == hashlib.sha256(table).hexdigest()
        assert rows["resource_values_resolved"] is False
        assert [item["resource_id"] for item in rows["items"]] == [
            "0x7f010000",
            "0x7f020001",
            "0x01020006",
            "0x7f090004",
            "0x7f010000",
        ]
        assert [item.get("symbol_name") for item in rows["items"]] == [
            "com.fixture:attr/dialogPadding",
            "com.fixture:style/Theme.App",
            None,
            None,
            "com.fixture:attr/dialogPadding",
        ]
        assert [item.get("code") for item in rows["items"]] == [
            None,
            None,
            "resource_id_not_declared",
            "ambiguous_resource_id",
            None,
        ]
        out = await call(client, tool, **key, resource_ids=requested[:1], module="feature")
        assert out["items"][0]["symbol_name"] == "com.fixture:attr/featureOnly"
        absent = await call(client, tool, **key, resource_ids=requested[:1], module="no_table")
        assert (absent["status"], absent["code"]) == ("not_applicable", "resource_table_not_found")
        base = await call(client, "load_artifact", **args)
        only = {"analysis_id": base["analysis_id"], "resource_ids": requested[:1]}
        assert (await call(client, tool, **only))["items"] == rows["items"][:1]
        assert (await call(client, tool, **only, module="feature"))["code"] == "module_not_selected"
        invalid = await call(client, tool, **{**only, "resource_ids": ["@null"]})
        assert invalid["code"] == "invalid_query"
        zero_type = await call(client, tool, **{**only, "resource_ids": ["0x7f000001"]})
        assert zero_type["code"] == "invalid_query"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_resource_table_read_uses_handle_budget_and_fails_closed(settings, tmp_path):
    tool = "apk_lookup_resource_ids"
    payload = {
        "bad.aab": b"\x12\x06bad",
        "big.aab": embedded(2, record(127, "com.fixture")) + embedded(4, b"\0" * 1024),
        "other.zip": b"pick only an AAB module table",
    }
    async with Client(build_server(settings)) as client:
        for name, data in payload.items():
            path = tmp_path / name
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("base/manifest/AndroidManifest.xml", "<manifest/>")
                archive.writestr("base/resources.pb", data)
            opened = await call(
                client, "load_artifact", path=str(path), max_uncompressed_bytes=1024
            )
            result = await call(
                client, tool, analysis_id=opened["analysis_id"], resource_ids=["0x7f010000"]
            )
            assert (
                result["code"]
                == {
                    "bad.aab": "invalid_resource_table",
                    "big.aab": "resource_table_limit",
                    "other.zip": "resource_table_not_applicable",
                }[name]
            )
            assert "items" not in result and "table_sha256" not in result
