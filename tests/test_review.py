"""Public declaration and synthetic secret oracles, independent of instruction indexes."""

import hashlib
import json
import random
import struct
import zlib
from dataclasses import replace
from zipfile import ZipFile

import pytest
from conftest import assemble_smali

from droidasc_mcp.class_directory import decode_key, key
from droidasc_mcp.config import Settings
from droidasc_mcp.dex_dynamic_operands import DynamicOperands
from droidasc_mcp.method_locations import instruction_spans
from droidasc_mcp.native_dex import Dex, InvalidDex, utf16_key
from droidasc_mcp.service import DroidAscService

ORACLE = {
    ("class", "Lreview/Added;", "added"),
    ("field", "Lreview/C;->added:[I", "added"),
    ("field", "Lreview/C;->removed:Ljava/lang/String;", "removed"),
    ("method", "Lreview/C;->added(I)I", "added"),
    ("method", "Lreview/C;->removed()V", "removed"),
}


@pytest.fixture
def review_service(review_dex_files):
    service = DroidAscService(
        replace(
            Settings.from_env(), allowed_roots=(review_dex_files[0].parent,), timeout_seconds=90
        )
    )
    try:
        keys = [service.open_dex_session([str(path)])["session_id"] for path in review_dex_files]
        yield service, keys
    finally:
        service.close()


def test_revision_hashes_inventory_filters_and_pages(review_service):
    service, (old, new) = review_service
    result = service.diff_dex_sessions(old, new, limit=2)
    assert result["status"] == "ok", result
    assert result["counts"] == {"added": 3, "removed": 2, "unchanged": 4}
    assert result["old_input_id"] != result["new_input_id"]
    assert result["old_sources"][0]["sha256"] != result["new_sources"][0]["sha256"]
    rows = result["items"]
    while result["has_more"]:
        result = service.diff_dex_sessions(old, new, offset=result["next_offset"], limit=2)
        rows += result["items"]
    assert {(r["kind"], r["descriptor"], r["change"]) for r in rows} == ORACLE
    assert [r["descriptor"] for r in rows] == sorted(r["descriptor"] for r in rows)
    assert all(r["old_dex_entry"] == "classes.dex" for r in rows if r["change"] == "removed")
    assert result["behavior_comparison"] == "not_performed"
    assert not any("keep()I" in row["descriptor"] for row in rows)
    fields = service.diff_dex_sessions(old, new, kind="field", change="removed")
    assert fields["total"] == 1 and fields["items"][0]["descriptor"].endswith(
        "removed:Ljava/lang/String;"
    )
    same = service.diff_dex_sessions(old, old)
    assert same["total"] == 0 and same["counts"]["unchanged"] == 6
    assert same["old_input_id"] == same["new_input_id"]


@pytest.fixture(scope="session")
def instruction_diff_files(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("instruction_diff_old", "instruction_diff_new"))


def test_instruction_diff_normalizes_relocated_ids_but_detects_referenced_changes(
    instruction_diff_files,
):
    raw = []
    for path in instruction_diff_files:
        dex = Dex(path.read_bytes())
        try:
            [(_, cls)] = dex.classes()
            _, methods = dex.members(cls)
            raw.append(
                {
                    name.split("->")[1].split("(")[0]: dex.u16(code + 18)
                    for name, _, code in methods
                    if "->stable(" in name or "->string(" in name
                }
            )
        finally:
            dex.close()
    assert raw[0]["stable"] != raw[1]["stable"]
    assert raw[0]["string"] == raw[1]["string"]

    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(instruction_diff_files[0].parent,))
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"] for path in instruction_diff_files
        ]
        legacy = service.diff_dex_sessions(*keys, kind="method")
        assert legacy["counts"] == {"added": 1, "removed": 1, "unchanged": 8}
        assert "comparison" not in legacy and "old_instructions" not in legacy["items"][0]

        kwargs = {"comparison": "method_instructions"}
        offset, rows = 0, []
        while offset is not None:
            result = service.diff_dex_sessions(*keys, **kwargs, offset=offset, limit=2)
            assert result["status"] == "ok", result
            assert result["comparison"] == "method_instructions"
            assert result["instruction_fingerprint_version"] == 2
            assert result["behavior_comparison"] == "not_performed"
            assert result["counts"] == {
                "added": 1,
                "removed": 1,
                "modified": 5,
                "unchanged": 3,
                "indeterminate": 0,
            }
            assert [result[f"{side}_sources"][0]["sha256"] for side in ("old", "new")] == [
                hashlib.sha256(path.read_bytes()).hexdigest() for path in instruction_diff_files
            ]
            assert result["total"] == 7
            rows.extend(result["items"])
            offset = result["next_offset"]
            if offset is not None:
                assert offset == len(rows)
        assert [r["descriptor"] for r in rows] == sorted({r["descriptor"] for r in rows})
        actual = {row["descriptor"].split("->")[1].split("(")[0]: row for row in rows}
        assert {name: row["change"] for name, row in actual.items()} == {
            "codePresence": "modified",
            "immediate": "modified",
            "newOnly": "added",
            "oldOnly": "removed",
            "partial": "modified",
            "polymorphic": "modified",
            "string": "modified",
        }
        assert actual["newOnly"]["old_instructions"] is None
        assert actual["oldOnly"]["new_instructions"] is None
        assert actual["codePresence"]["old_instructions"]["has_code"]
        assert actual["codePresence"]["new_instructions"] == {
            "has_code": False,
            "sha256": None,
            "code_units": 0,
            "unresolved_operands": 0,
            "exception_table_sha256": None,
            "try_regions": 0,
        }
        assert actual["codePresence"]["changed_components"] == ["code_presence"]
        assert actual["partial"]["old_instructions"]["unresolved_operands"] == 0
        for name in ("string", "immediate", "polymorphic", "partial"):
            assert (
                actual[name]["old_instructions"]["sha256"]
                != actual[name]["new_instructions"]["sha256"]
            )
        assert all(value not in json.dumps(rows) for value in ("b_old", "b_new", "z_stable"))
        for selection in ("modified", "indeterminate", "added", "removed"):
            selected = service.diff_dex_sessions(*keys, **kwargs, kind="method", change=selection)
            assert selected["items"] == [row for row in rows if row["change"] == selection]
        exact = service.diff_dex_sessions(
            *keys,
            comparison="method_locations",
            method_descriptor="Lreview/Revision;->codePresence()V",
        )
        assert exact["method_change"] == "modified"
        assert exact["items"] == [
            {"component": "code_presence", "change": "removed"},
            {
                "component": "instructions",
                "change": "removed",
                "new_span": None,
                "old_span": {"start_offset": 0, "end_offset": 1, "instruction_count": 1},
            },
        ]
    finally:
        service.close()


def test_instruction_diff_byte_limit_continues_without_skips(instruction_diff_files):
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(instruction_diff_files[0].parent,),
            max_output_bytes=4096,
        )
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"] for path in instruction_diff_files
        ]
        base = {"comparison": "method_instructions"}
        result = service.diff_dex_sessions(*keys, **base)
        assert result["status"] == "ok", result
        assert result["page_limited_by"] == "response_bytes"
        offset, rows = result["next_offset"], result["items"]
        while offset is not None:
            assert offset == len(rows)
            result = service.diff_dex_sessions(*keys, **base, offset=offset)
            assert result["status"] == "ok", result
            rows.extend(result["items"])
            offset = result["next_offset"]
        assert len({row["descriptor"] for row in rows}) == len(rows) == result["total"] == 7
    finally:
        service.close()


def test_instruction_diff_keeps_multidex_entry_provenance(
    tmp_path, instruction_diff_files, review_dex_files
):
    old, new = tmp_path / "old.apk", tmp_path / "new.apk"
    stable = review_dex_files[0]
    with ZipFile(old, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest package="review.diff"/>')
        archive.write(instruction_diff_files[0], "classes.dex")
        archive.write(stable, "classes2.dex")
    with ZipFile(new, "w") as archive:
        archive.writestr("AndroidManifest.xml", '<manifest package="review.diff"/>')
        archive.write(stable, "classes.dex")
        archive.write(instruction_diff_files[1], "classes2.dex")
    service = DroidAscService(replace(Settings.from_env(), allowed_roots=(tmp_path,)))
    try:
        keys = [service.open_artifact_session(str(path))["session_id"] for path in (old, new)]
        result = service.diff_dex_sessions(*keys, comparison="method_instructions")
        assert result["status"] == "ok", result
        assert result["counts"] == {
            "added": 1,
            "removed": 1,
            "modified": 5,
            "unchanged": 6,
            "indeterminate": 0,
        }
        assert {
            (row["change"], row["old_dex_entry"], row["new_dex_entry"]) for row in result["items"]
        } == {
            ("added", None, "classes2.dex"),
            ("removed", "classes.dex", None),
            ("modified", "classes.dex", "classes2.dex"),
        }
        same = service.diff_dex_sessions(keys[0], keys[0], comparison="method_instructions")
        assert same["status"] == "ok" and same["total"] == 0 and same["items"] == []
        assert same["counts"] == dict.fromkeys(result["counts"], 0) | {"unchanged": 12}
        identities = service.diff_dex_sessions(*keys, kind="method")
        assert identities["counts"] == {"added": 1, "removed": 1, "unchanged": 11}
        assert [(row["old_dex_entry"], row["new_dex_entry"]) for row in identities["items"]] == [
            (None, "classes2.dex"),
            ("classes.dex", None),
        ]
    finally:
        service.close()


def test_instruction_diff_reports_workspace_exhaustion_without_partial_rows(instruction_diff_files):
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(instruction_diff_files[0].parent,),
            max_xref_index_bytes=4096,
        )
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"] for path in instruction_diff_files
        ]
        diff = service.diff_dex_sessions(*keys, comparison="method_instructions")
        assert diff["status"] == "error" and diff["diagnostic"] == "method_workspace_error"
        assert "items" not in diff and "counts" not in diff
    finally:
        service.close()


@pytest.fixture(scope="session")
def method_metadata_files(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("code_metadata_old", "code_metadata_new"))


def method_code_oracle(path):
    with path.open("rb") as stream:
        raw = stream.read()
    dex = Dex(raw)
    try:
        [(_, cls)] = dex.classes()
        _, methods = dex.members(cls)
        encoded = {}
        for identity, _, code in methods:
            count, units = dex.u16(code + 6), dex.u32(code + 12)
            end = code + 16 + units * 2
            tries = end + 2 * (units % 2)
            handlers = tries + 8 * count
            # Fixture handlers have one entry; retain their raw encoded bytes as the oracle.
            encoded[identity.split("->")[1]] = (raw[code + 16 : end], raw[handlers : handlers + 4])
        return encoded
    finally:
        dex.close()


def test_revision_detects_metadata_and_normalizes_relocated_indices(method_metadata_files):
    before, after = map(method_code_oracle, method_metadata_files)
    for name in ("changedType()V", "changedHandler()V", "stableCatch()V"):
        assert before[name][0] == after[name][0]
        assert before[name][1][:3] != after[name][1][:3]
    assert before["changedHandle()V"][0] == after["changedHandle()V"][0]
    assert before["stableSite()V"][0] != after["stableSite()V"][0]

    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(method_metadata_files[0].parent,))
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"] for path in method_metadata_files
        ]
        diff = service.diff_dex_sessions(*keys, comparison="method_instructions")
        assert diff["status"] == "ok", diff
        assert diff["counts"] == {
            "added": 1,
            "removed": 0,
            "unchanged": 2,
            "modified": 4,
            "indeterminate": 0,
        }
        assert diff["scope"] == "method_instructions_and_exception_tables"
        assert diff["behavior_comparison"] == "not_performed"
        items = {entry["descriptor"].split("->")[1]: entry for entry in diff["items"]}
        for name in ("changedHandler()V", "changedType()V"):
            item = items[name]
            assert item["changed_components"] == ["exception_table"]
            left, right = item["old_instructions"], item["new_instructions"]
            assert left["sha256"] == right["sha256"]
            assert left["try_regions"] == right["try_regions"] == 1
            assert left["exception_table_sha256"] != right["exception_table_sha256"]
        for name in ("changedHandle()V", "changedSite()V"):
            item = items[name]
            assert item["changed_components"] == ["instructions"]
            left, right = item["old_instructions"], item["new_instructions"]
            assert left["exception_table_sha256"] is right["exception_table_sha256"] is None
        assert "z_keep" not in json.dumps(diff)
    finally:
        service.close()


def test_revision_reports_invalid_dynamic_operand_without_partial_results(method_metadata_files):
    old = method_metadata_files[0]
    damaged = old.with_name("invalid-call-site.dex")
    data = bytearray(old.read_bytes())
    dex = Dex(bytes(data))
    try:
        [(_, cls)] = dex.classes()
        _, methods = dex.members(cls)
        code = next(code for name, _, code in methods if name.endswith("->changedSite()V"))
        position = next(position for position, _, op in dex.instructions(code) if op == 0xFD)
    finally:
        dex.close()
    struct.pack_into("<H", data, position + 2, 0xFFFF)
    data[12:32] = hashlib.sha1(data[32:]).digest()
    struct.pack_into("<I", data, 8, zlib.adler32(data[12:]))
    damaged.write_bytes(data)
    service = DroidAscService(replace(Settings.from_env(), allowed_roots=(old.parent,)))
    try:
        keys = [service.open_dex_session([str(path)])["session_id"] for path in (old, damaged)]
        assert service.diff_dex_sessions(*keys)["status"] == "ok"
        diff = service.diff_dex_sessions(*keys, comparison="method_instructions")
        assert diff["status"] == "error" and diff["diagnostic"] == "invalid_code_metadata"
        assert "items" not in diff
        exact = service.diff_dex_sessions(
            *keys,
            comparison="method_locations",
            method_descriptor="Lreview/Metadata;->stableCatch()V",
        )
        assert exact["method_change"] == "unchanged"
        broken = service.diff_dex_sessions(
            *keys,
            comparison="method_locations",
            method_descriptor="Lreview/Metadata;->changedSite()V",
        )
        assert broken["status"] == "error" and broken["diagnostic"] == "invalid_code_metadata"
    finally:
        service.close()


def encoded_value_digest(encoded):
    header = bytearray(112)
    header[:8] = b"dex\n039\0"
    struct.pack_into("<III", header, 32, len(header) + len(encoded), len(header), 0x12345678)
    dex = Dex(bytes(header) + encoded)
    try:
        digest = hashlib.sha256()
        DynamicOperands(dex)._values(digest, len(header), 1)
        return digest.digest()
    finally:
        dex.close()


@pytest.mark.parametrize(
    "short,wide,canonical",
    [
        ("04 ff", "64 ff ff ff ff", "04 ff ff ff ff"),  # Signed int -1.
        ("30 80 3f", "70 00 00 80 3f", "10 00 00 80 3f"),  # Float 1.0.
        ("11 80", "f1 00 00 00 00 00 00 00 80", "11 00 00 00 00 00 00 00 80"),
        ("1c 02 04 01 3f", "1c 02 64 01 00 00 00 3f", "1c 02 00 00 00 04 01 00 00 00 1f 01"),
    ],
)
def test_dynamic_encoded_values_normalize_storage_width(short, wide, canonical):
    expected = hashlib.sha256(bytes.fromhex(canonical)).digest()
    assert encoded_value_digest(bytes.fromhex(short)) == expected
    assert encoded_value_digest(bytes.fromhex(wide)) == expected


def test_invalid_dynamic_encoded_scalar_size():
    with pytest.raises(InvalidDex, match="width or type"):
        encoded_value_digest(bytes.fromhex("20 00 00"))  # VALUE_BYTE is exactly one byte.


@pytest.fixture(scope="session")
def declaration_attribute_files(tmp_path_factory):
    return assemble_smali(
        tmp_path_factory, ("declaration_attributes_old", "declaration_attributes_new")
    )


def test_declaration_attributes_compare_hierarchy_annotations_and_initializers(
    declaration_attribute_files,
):
    indices = []
    for path in declaration_attribute_files:
        dex = Dex(path.read_bytes())
        try:
            indices.append(next(i for i in range(dex.tables[0][0]) if dex.string(i) == "z_stable"))
        finally:
            dex.close()
    assert indices[0] != indices[1]

    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(declaration_attribute_files[0].parent,))
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"]
            for path in declaration_attribute_files
        ]
        legacy = service.diff_dex_sessions(*keys)
        assert legacy["counts"] == {"added": 1, "removed": 1, "unchanged": 9}
        base = {"comparison": "declaration_attributes"}
        offset, rows = 0, []
        while offset is not None:
            reply = service.diff_dex_sessions(*keys, **base, offset=offset, limit=2)
            assert reply["status"] == "ok", reply
            assert reply["counts"] == {"added": 1, "removed": 1, "unchanged": 4, "modified": 5}
            assert reply["comparison"] == "declaration_attributes"
            assert reply["declaration_attributes_comparison"] == "performed"
            assert reply["attribute_fingerprint_version"] == 1
            assert reply["behavior_comparison"] == "not_performed"
            assert [reply[f"{side}_sources"][0]["sha256"] for side in ("old", "new")] == [
                hashlib.sha256(path.read_bytes()).hexdigest()
                for path in declaration_attribute_files
            ]
            rows.extend(reply["items"])
            offset = reply["next_offset"]
            assert offset is None or offset == len(rows)
        assert len(rows) == reply["total"] == 7
        assert [r["descriptor"] for r in rows] == sorted({r["descriptor"] for r in rows})
        changes = {r["descriptor"].rsplit("->", 1)[-1]: r for r in rows}
        assert {key: row.get("changed_components") for key, row in changes.items()} == {
            "Lreview/Catalog;": ["access_flags", "superclass", "interfaces", "annotations"],
            "amount:I": ["static_initial_value"],
            "exposure:I": ["access_flags"],
            "pad:Ljava/lang/String;": None,
            "qualified:I": ["annotations"],
            "removed:I": None,
            "update(II)V": ["access_flags", "annotations", "parameter_annotations"],
        }
        cls = changes["Lreview/Catalog;"]
        assert cls["old_attributes"]["superclass"] == "Lfixture/BaseA;"
        assert cls["new_attributes"]["interfaces"] == ["Lfixture/InterfaceB;"]
        assert cls["new_attributes"]["access_flags"] == 0x11
        assert changes["removed:I"]["new_attributes"] is None
        assert changes["pad:Ljava/lang/String;"]["old_attributes"] is None
        assert changes["exposure:I"]["old_attributes"]["access_flags"] == 2
        for value in (
            "catalog-old",
            "catalog-new",
            "update-old",
            "update-new",
            "z_stable",
            "a_pad",
        ):
            assert value not in json.dumps(rows)
        for kind in ("class", "field", "method"):
            filtered = service.diff_dex_sessions(*keys, **base, kind=kind, change="modified")
            assert filtered["items"] == [
                r for r in rows if r["kind"] == kind and r["change"] == "modified"
            ]
        code = service.diff_dex_sessions(*keys, comparison="method_instructions", change="modified")
        assert {r["descriptor"].split("->")[1] for r in code["items"]} == {"codeOnly()I"}
    finally:
        service.close()


def test_declaration_attributes_continue_at_byte_limit(declaration_attribute_files):
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(declaration_attribute_files[0].parent,),
            max_output_bytes=4096,
        )
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"]
            for path in declaration_attribute_files
        ]
        args = {"comparison": "declaration_attributes"}
        offset, names = 0, []
        while offset is not None:
            page = service.diff_dex_sessions(*keys, **args, offset=offset, limit=100)
            assert page["status"] == "ok", page
            names.extend(row["descriptor"] for row in page["items"])
            offset = page["next_offset"]
            if offset is not None:
                assert page["page_limited_by"] == "response_bytes"
                assert offset == len(names)
        assert len(names) == len(set(names)) == page["total"] == 7
    finally:
        service.close()


def test_invalid_annotation_directory_is_not_a_successful_partial_diff(declaration_attribute_files):
    old = declaration_attribute_files[0]
    damaged = old.with_name("invalid-declarations.dex")
    data = bytearray(old.read_bytes())
    with_pointer = struct.unpack_from("<I", data, 100)[0] + 20
    struct.pack_into("<I", data, with_pointer, len(data) + 16)
    data[12:32] = hashlib.sha1(data[32:]).digest()
    struct.pack_into("<I", data, 8, zlib.adler32(data[12:]))
    damaged.write_bytes(data)
    service = DroidAscService(replace(Settings.from_env(), allowed_roots=(old.parent,)))
    try:
        keys = [service.open_dex_session([str(path)])["session_id"] for path in (old, damaged)]
        assert service.diff_dex_sessions(*keys)["status"] == "ok"
        diff = service.diff_dex_sessions(*keys, comparison="declaration_attributes")
        assert diff["status"] == "error" and diff["diagnostic"] == "invalid_declaration_metadata"
        assert "items" not in diff
    finally:
        service.close()


@pytest.mark.parametrize(
    "comparison,diagnostic",
    [
        ("declaration_attributes", "declaration_workspace_error"),
        ("declarations", "inventory_limit"),
    ],
)
def test_declaration_inventories_report_workspace_exhaustion(
    declaration_attribute_files, comparison, diagnostic
):
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(declaration_attribute_files[0].parent,),
            max_xref_index_bytes=4096,
        )
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"]
            for path in declaration_attribute_files
        ]
        diff = service.diff_dex_sessions(*keys, comparison=comparison)
        assert diff["status"] == "error" and diff["diagnostic"] == diagnostic
        assert "items" not in diff and "counts" not in diff
    finally:
        service.close()


def test_declaration_sort_keys_keep_utf16_order_and_roundtrip():
    names = ["Ldemo/\ue000;", "Ldemo/\U00010000;", "Ldemo/\U0010ffff;", "Ldemo/\u00c9;", "Ldemo/z;"]
    assert sorted(names, key=key) == sorted(names, key=utf16_key)
    assert [decode_key(key(name)) for name in names] == names
    assert len(key(names[-1])) == len(names[-1])


@pytest.fixture(scope="session")
def location_files(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("method_locations_old", "method_locations_new"))


def test_method_locations_preserve_shifted_equal_instructions_and_page(location_files):
    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(location_files[0].parent,))
    )
    try:
        keys = [service.open_dex_session([str(path)])["session_id"] for path in location_files]
        args = {
            "comparison": "method_locations",
            "method_descriptor": "Lreview/Locations;->edits()I",
        }
        offset, rows = 0, []
        while offset is not None:
            reply = service.diff_dex_sessions(*keys, **args, offset=offset, limit=1)
            assert reply["status"] == "ok", reply
            assert reply["method_change"] == "modified"
            assert reply["offset_unit"] == "16_bit_code_units"
            assert reply["counts"] == {"added": 1, "removed": 1, "modified": 1}
            assert reply["behavior_comparison"] == "not_performed"
            rows.extend(reply["items"])
            offset = reply["next_offset"]
            assert offset is None or offset == len(rows)
        assert [(r["component"], r["change"]) for r in rows] == [
            ("instructions", "added"),
            ("instructions", "modified"),
            ("instructions", "removed"),
        ]
        assert [
            tuple(
                tuple(
                    r[f"{side}_span"][key]
                    for key in ("start_offset", "end_offset", "instruction_count")
                )
                for side in ("old", "new")
            )
            for r in rows
        ] == [((1, 1, 0), (1, 2, 1)), ((3, 4, 1), (4, 5, 1)), ((6, 8, 1), (7, 7, 0))]
        filtered = service.diff_dex_sessions(*keys, **args, change="modified")
        assert filtered["items"] == [rows[1]]
        assert filtered["counts"] == reply["counts"] and filtered["total"] == 1
        summary = service.diff_dex_sessions(*keys, comparison="method_instructions")
        original = next(r for r in summary["items"] if r["descriptor"] == args["method_descriptor"])
        assert all(
            original[f"{side}_instructions"] == reply[f"{side}_instructions"]
            for side in ("old", "new")
        )
        args["method_descriptor"] = "Lreview/Locations;->edits(I)I"
        same = service.diff_dex_sessions(*keys, **args)
        assert same["method_change"] == "unchanged" and same["items"] == []
        args["method_descriptor"] = "Lreview/Locations;->frame()V"
        frame = service.diff_dex_sessions(*keys, **args)
        assert frame["items"] == [
            {
                "component": "frame",
                "change": "modified",
                "old_frame": {"registers": 1, "input_words": 0, "output_words": 0},
                "new_frame": {"registers": 2, "input_words": 0, "output_words": 0},
            }
        ]
        args["method_descriptor"] = "Lreview/Absent;->method()V"
        assert service.diff_dex_sessions(*keys, **args)["code"] == "method_not_found"
    finally:
        service.close()


def test_method_locations_reports_exception_offsets_not_pool_indices(method_metadata_files):
    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(method_metadata_files[0].parent,))
    )
    try:
        keys = [
            service.open_dex_session([str(path)])["session_id"] for path in method_metadata_files
        ]

        def select(name):
            return service.diff_dex_sessions(
                *keys,
                comparison="method_locations",
                method_descriptor=f"Lreview/Metadata;->{name}()V",
            )

        handlers = select("changedHandler")
        (row,) = handlers["items"]
        assert row["component"] == "exception_table" and row["change"] == "modified"
        assert row["old_region"] == {
            "start_offset": 0,
            "end_offset": 2,
            "handlers": [],
            "catch_all_offset": 2,
        }
        assert row["new_region"] == {**row["old_region"], "catch_all_offset": 4}
        (typed,) = select("changedType")["items"]
        assert typed["old_region"]["handlers"] == [
            {"type_descriptor": "Ljava/lang/ArithmeticException;", "target_offset": 2}
        ]
        assert typed["new_region"]["handlers"] == [
            {"type_descriptor": "Ljava/lang/IllegalStateException;", "target_offset": 2}
        ]
        for name in ("stableCatch", "stableSite"):
            assert select(name)["method_change"] == "unchanged"
        assert select("padPool")["method_change"] == "added"
        (site,) = select("changedSite")["items"]
        assert (
            site["old_span"]
            == site["new_span"]
            == {
                "start_offset": 1,
                "end_offset": 4,
                "instruction_count": 1,
            }
        )
    finally:
        service.close()


def test_instruction_span_alignment_preserves_equal_gaps_with_repeated_tokens():
    generator = random.Random(328)
    for _ in range(200):
        old = generator.choices(range(4), k=generator.randrange(20))
        new = generator.choices(range(4), k=generator.randrange(20))
        changes = list(instruction_spans(list(enumerate(old)), list(enumerate(new))))
        prior_old = prior_new = 0
        for a, b, c, d in changes:
            assert prior_old <= a <= b <= len(old) and prior_new <= c <= d <= len(new)
            assert old[prior_old:a] == new[prior_new:c]
            assert old[a:b] != new[c:d]
            prior_old, prior_new = b, d
        assert old[prior_old:] == new[prior_new:]


def test_exact_method_locations_continue_when_bytes_shorten_pages(tmp_path_factory):
    roots = [tmp_path_factory.mktemp("wide-locations") for _ in range(2)]
    for index, directory in enumerate(roots, 1):
        lines = "".join(f"const/16 v0, {i}\nconst/4 v1, {index}\n" for i in range(32))
        (directory / "Wide.smali").write_text(
            ".class public Lreview/Wide;\n.super Ljava/lang/Object;\n"
            ".method public static edit()V\n.registers 2\n" + lines + "return-void\n.end method\n",
            encoding="ascii",
        )
    files = assemble_smali(tmp_path_factory, roots)
    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(files[0].parent,), max_output_bytes=4096)
    )
    try:
        keys = [service.open_dex_session([str(path)])["session_id"] for path in files]
        offset, rows = 0, []
        while offset is not None:
            page = service.diff_dex_sessions(
                *keys,
                comparison="method_locations",
                method_descriptor="Lreview/Wide;->edit()V",
                offset=offset,
            )
            assert page["status"] == "ok", page
            rows.extend(page["items"])
            offset = page["next_offset"]
            if offset is not None:
                assert page["page_limited_by"] == "response_bytes" and offset == len(rows)
        assert len(rows) == page["total"] == 32
        assert [r["old_span"]["start_offset"] for r in rows] == list(range(2, 96, 3))
        assert all(r["old_span"] == r["new_span"] for r in rows)
    finally:
        service.close()


def test_candidates_redaction_locations_fingerprints_and_budget(review_service):
    service, (old, new) = review_service
    result = service.secret_candidates(old, limit=1)
    assert result["status"] == "ok", result
    rows = result["items"]
    while result["has_more"]:
        result = service.secret_candidates(old, offset=result["next_offset"], limit=1)
        rows += result["items"]
    expected = {
        "aws_access_key_id": "AKIA0000000000000000",
        "credential_assignment": "synthetic_example_value_12345",
        "private_key_marker": "-----BEGIN PRIVATE KEY-----",
    }
    assert {row["pattern"] for row in rows} == set(expected)
    for row in rows:
        assert (
            row["candidate_sha256"] == hashlib.sha256(expected[row["pattern"]].encode()).hexdigest()
        )
        assert row["dex_entry"] == "classes.dex" and row["string_index"] >= 0
        assert row["redacted"] == "[REDACTED]" and row["confidence"] == "candidate"
    assert all(value not in json.dumps(rows) for value in expected.values())
    assert result["coverage_complete"] and result["credential_validity"] == "not_checked"
    only = service.secret_candidates(old, pattern="aws_access_key_id")
    assert only["total"] == 1 and only["items"][0]["utf16_offset"] == 0
    assert service.secret_candidates(new)["total"] == 0
    budget = service.secret_candidates(old, max_scan_bytes=1)
    assert budget["status"] == "error" and budget["diagnostic"] == "secret_scan_limit"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"kind": "body"},
        {"change": "modified"},
        {"offset": -1},
        {"limit": 0},
        {"comparison": "unknown"},
        {"comparison": "method_instructions", "kind": "field"},
        {"comparison": "method_instructions", "change": "unchanged"},
        {"comparison": "method_locations"},
        {"comparison": "method_locations", "method_descriptor": "Lreview/C;->keep"},
        {
            "comparison": "method_locations",
            "method_descriptor": "Lreview/C;->keep()I",
            "kind": "field",
        },
        {"method_descriptor": "Lreview/C;->keep()I"},
    ],
)
def test_diff_validates_query(review_service, kwargs):
    service, (old, new) = review_service
    with pytest.raises(ValueError):
        service.diff_dex_sessions(old, new, **kwargs)


@pytest.mark.parametrize(
    "kwargs", [{"pattern": "regex"}, {"max_scan_bytes": True}, {"max_scan_bytes": 0}]
)
def test_candidates_validate_query(review_service, kwargs):
    service, (old, _) = review_service
    with pytest.raises(ValueError):
        service.secret_candidates(old, **kwargs)


def test_diff_close_and_missing_session(review_service):
    service, (old, new) = review_service
    service.sessions.close(new)
    assert service.diff_dex_sessions(old, new)["code"] == "session_not_found"


def test_secret_values_require_explicit_opt_in(review_service):
    service, (old, _) = review_service
    shown = service.secret_candidates(old, include_values=True)
    assert shown["status"] == "ok" and shown["values_included"]
    assert all(
        hashlib.sha256(row["value"].encode()).hexdigest() == row["candidate_sha256"]
        for row in shown["items"]
    )
    hidden = service.secret_candidates(old)
    assert not hidden["values_included"]
    assert all("value" not in row for row in hidden["items"])
    with pytest.raises(ValueError):
        service.secret_candidates(old, include_values="true")


def test_wide_candidate_strings_keep_exact_ranges_across_byte_limited_pages(tmp_path_factory):
    root = tmp_path_factory.mktemp("wide-candidates")
    prefix = "p" * 72_000 + "\U0001f680 "
    marker = "-----BEGIN PRIVATE KEY-----"
    oversized = "synthetic_" + "x" * 280_000
    literals = [prefix + marker, "password=" + oversized]
    literals.append(" ".join(f"token=synthetic_{i:03d}" for i in range(47)))
    (root / "Wide.smali").write_text(
        ".class public Lreview/Wide;\n.super Ljava/lang/Object;\n"
        ".method public static candidates()V\n.registers 1\n"
        + "".join(
            f"const-string v0, {json.dumps(value, ensure_ascii=False)}\n" for value in literals
        )
        + "return-void\n.end method\n",
        encoding="utf-8",
    )
    (dex,) = assemble_smali(tmp_path_factory, (root,))
    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(dex.parent,), max_output_bytes=4096)
    )
    try:
        aid = service.open_dex_session([str(dex)])["session_id"]
        for include_values in (False, True):
            offset, rows = 0, []
            while offset is not None:
                reply = service.secret_candidates(
                    aid, limit=100, offset=offset, include_values=include_values
                )
                assert reply["status"] == "ok" and reply["coverage_complete"], reply
                assert reply["total"] == 49 and not reply["skipped_oversize_strings"]
                assert not reply["capped_pattern_string_pairs"]
                rows.extend(reply["items"])
                offset = reply["next_offset"]
                if offset is not None:
                    assert offset == len(rows)
                    assert reply["page_limited_by"] == "response_bytes"
            assert len(rows) == 49
            assert len({row["candidate_sha256"] for row in rows}) == 49
            [tail] = [row for row in rows if row["pattern"] == "private_key_marker"]
            assert tail["utf16_offset"] == len(prefix) + 1
            assert tail["candidate_character_offset"] == len(prefix)
            assert tail["length_utf16"] == tail["candidate_characters"] == len(marker)
            [large] = [row for row in rows if row["candidate_characters"] == len(oversized)]
            assert large["candidate_character_offset"] == large["utf16_offset"] == 9
            assert large["candidate_sha256"] == hashlib.sha256(oversized.encode()).hexdigest()
            assert "value" not in large
            if include_values:
                assert large["value_omitted"] == "response_bytes"
                assert tail["value"] == marker
            else:
                assert all("value" not in row and "value_omitted" not in row for row in rows)
    finally:
        service.close()


def test_long_token_candidates_and_unicode_assignment_ranges(tmp_path_factory):
    root = tmp_path_factory.mktemp("candidate-pattern-boundaries")
    tokens = [
        f"eyJ{'A' * header}.{'B' * payload}.{'C' * signature}"
        for header, payload, signature in ((8, 8, 8), (2049, 8, 8), (8, 4097, 8), (8, 8, 2049))
    ]
    long_token = "eyJ" + "A" * 140_000 + "." + "B" * 140_000 + "." + "C" * 8
    prefix = "\U0001f680: "
    assignment = "password\u00a0=\u2003synthetic_example\u00a0comment"
    literals = [prefix + token + "!" for token in tokens + [long_token]] + [assignment]
    literals += ["x" + tokens[0], "eyJ" + "A" * 50_000 + "." + "B" * 7 + "." + "C" * 8]
    (root / "Candidates.smali").write_text(
        ".class public Lreview/Candidates;\n.super Ljava/lang/Object;\n"
        ".method public static candidates()V\n.registers 1\n"
        + "".join(
            f"const-string v0, {json.dumps(value, ensure_ascii=False)}\n" for value in literals
        )
        + "return-void\n.end method\n",
        encoding="utf-8",
    )
    (dex,) = assemble_smali(tmp_path_factory, (root,))
    service = DroidAscService(replace(Settings.from_env(), allowed_roots=(dex.parent,)))
    try:
        handle = service.open_dex_session([str(dex)])["session_id"]
        expected = {}
        for token in tokens + [long_token]:
            expected[hashlib.sha256(token.encode()).hexdigest()] = ("jwt_like", len(prefix), token)
        suffix = "synthetic_example"
        expected[hashlib.sha256(suffix.encode()).hexdigest()] = (
            "credential_assignment",
            assignment.index(suffix),
            suffix,
        )
        for reveal in (False, True):
            rows, offset = [], 0
            while offset is not None:
                page = service.secret_candidates(
                    handle, limit=2, offset=offset, include_values=reveal
                )
                assert page["status"] == "ok" and page["coverage_complete"], page
                assert page["total"] == len(expected)
                rows.extend(page["items"])
                offset = page["next_offset"]
            assert {row["candidate_sha256"] for row in rows} == expected.keys()
            for row in rows:
                pattern, start, value = expected[row["candidate_sha256"]]
                assert row["pattern"] == pattern
                assert row["candidate_character_offset"] == start
                assert row["utf16_offset"] == start + (pattern == "jwt_like")
                assert row["length_utf16"] == row["candidate_characters"] == len(value)
                if reveal and value != long_token:
                    assert row["value"] == value
                else:
                    assert "value" not in row
                    assert row.get("value_omitted") == ("response_bytes" if reveal else None)
            assert page["pattern_version"] == 3
        assert service.secret_candidates(handle, max_scan_bytes=1024)["diagnostic"] == (
            "secret_scan_limit"
        )
    finally:
        service.close()
