import hashlib
import zlib
from contextlib import closing

import pytest
from conftest import assemble_smali
from dex041_fixture import dex041_container
from test_call_site_navigation import call
from test_call_site_payloads import COMPLEX, instructions, load, service_at

from droidasc_mcp.dex_dynamic_operands import DynamicOperands
from droidasc_mcp.native_dex import Dex

OWNER = "Ldynamic/Type With Space;"
METHOD = f"{OWNER}->the method()V"
FIELD = f"{OWNER}->the field:I"
BOOT = (
    "Ldynamic/Bootstrap Class;->link main(Ljava/lang/invoke/MethodHandles$Lookup;"
    "Ljava/lang/String;Ljava/lang/invoke/MethodType;)Ljava/lang/invoke/CallSite;"
)


def refs(svc, key, kind, value, **query):
    return call(svc, key, "find_dynamic_refs", dynamic_reference_kind=kind, value=value, **query)


def test_call_site_reverse_lookup_has_lossless_argument_handoff(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("exact_smali_call_sites",), api=30)
    with service_at(path) as svc:
        key = load(svc, path)
        assert call(svc, key, "find_method_refs", method_descriptor=BOOT)["total"] == 0
        assert call(svc, key, "find_method_refs", method_descriptor=METHOD)["total"] == 0
        assert call(svc, key, "find_field_refs", field_descriptor=FIELD)["total"] == 0
        boot = refs(svc, key, "method", BOOT)
        assert boot["instruction_scan_complete"] and boot["runtime_target_resolution"] == (
            "not_performed"
        )
        assert [row["instruction_offset"] for row in boot["items"]] == [0, 3, 6]
        assert all(row["relation"] == "bootstrap_handle" for row in boot["items"])
        assert all(row["handle_kind"] == "invoke-static" for row in boot["items"])
        assert all("callee" not in row for row in boot["items"])
        first = refs(svc, key, "method", METHOD, limit=1)
        assert first["total"] == 4 and first["next_offset"] == 1
        rest = refs(svc, key, "method", METHOD, offset=first["next_offset"])
        rows = first["items"] + rest["items"]
        assert [
            (row["instruction_offset"], row["relation"], row["argument_index"]) for row in rows
        ] == [
            (0, "argument_method", 11),
            (0, "argument_handle", 13),
            (6, "argument_method", 11),
            (6, "argument_handle", 13),
        ]
        for row in rows:
            page = instructions(
                svc,
                key,
                row["caller"],
                payload_at=row["instruction_offset"],
                offset=row["argument_index"],
                limit=1,
            )
            assert page["dex_entry"] == row["dex_entry"]
            assert page["call_site"]["call_site_index"] == row["call_site_index"]
            (arg,) = page["items"]
            ref = arg.get("method_handle", arg)
            assert ref["reference_descriptor"] == METHOD
            assert ref["reference_index"] == row["reference_index"]
        assert [
            (r["relation"], r["argument_index"]) for r in refs(svc, key, "field", FIELD)["items"]
        ] == [
            ("argument_field", 10),
            ("argument_field", 10),
        ]
        (enum,) = refs(svc, key, "field", "Ldynamic/Enum;->YES:Ldynamic/Enum;")["items"]
        assert (enum["relation"], enum["argument_index"]) == ("argument_enum", 4)
        (annotation,) = refs(svc, key, "type", "Ldynamic/Marker;")["items"]
        assert (annotation["relation"], annotation["argument_index"]) == (
            "argument_annotation_type",
            7,
        )
        typ = refs(svc, key, "type", OWNER)["items"]
        assert [r["relation"] for r in typ] == ["argument_type", "argument_prototype"] * 2
        assert [r.get("parameter_index") for r in typ] == [None, 0, None, 0]
        assert refs(svc, key, "prototype", f"({OWNER})V")["total"] == 2
        with pytest.raises(ValueError, match="exact Dalvik descriptor"):
            refs(svc, key, "field", METHOD)


def test_constants_and_polymorphic_have_typed_offsets(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("dynamic_references",), api=30)
    with service_at(path) as svc:
        key = load(svc, path)
        for kind, value, handle, op, dynamic, direct in (
            ("method", "Ldynamic/Target;->method()V", "invoke-static", "find_method_refs", 0, 2),
            ("field", "Ldynamic/Target;->value:I", "static-get", "find_field_refs", 5, 7),
        ):
            (hit,) = refs(svc, key, kind, value)["items"]
            assert (hit["opcode"], hit["relation"], hit["instruction_offset"]) == (
                "const-method-handle",
                "constant_handle",
                dynamic,
            )
            (ordinary,) = call(svc, key, op, **{f"{kind}_descriptor": value})["items"]
            assert ordinary["instruction_offset"] == direct
            body = instructions(svc, key, hit["caller"])["items"]
            page = instructions(svc, key, hit["caller"], payload_at=dynamic)
            assert page["scope"] == "single_dex_method_handle_operand"
            (operand,) = page["items"]
            assert operand == next(row for row in body if row["instruction_offset"] == dynamic)
            assert operand["instruction"] == f"const-method-handle v0, {handle}@{value}"
            assert operand["method_handle"] == {
                "status": "ok",
                "handle_index": hit["handle_index"],
                "index_scope": "analyzed_dex",
                "handle_kind": handle,
                "reference_kind": kind,
                "reference_index": hit["reference_index"],
                "reference_descriptor": value,
            }
            matching = call(svc, key, "search_method_bodies", value=f"{handle}@{value}")
            assert matching["items"] == [operand]
        full = refs(svc, key, "type", "I")["items"]
        assert [(r["instruction_offset"], r["opcode"]) for r in full] == [
            (9, "const-method-type"),
        ] * 3 + [(11, "invoke-polymorphic")] * 2 + [(15, "invoke-polymorphic/range")] * 2
        assert [(r["prototype_component"], r.get("parameter_index")) for r in full[:3]] == [
            ("return", None),
            ("parameter", 0),
            ("parameter", 1),
        ]
        assert [r["relation"] for r in refs(svc, key, "prototype", "(I)I")["items"]] == [
            "polymorphic_prototype",
            "polymorphic_prototype",
        ]


def write_dex(path, data):
    data[12:32] = hashlib.sha1(data[32:]).digest()
    data[8:12] = zlib.adler32(data[12:]).to_bytes(4, "little")
    path.write_bytes(data)


def test_malformed_tail_is_not_reported_as_complete(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("exact_smali_call_sites",), api=30)
    data = bytearray(path.read_bytes())
    with closing(Dex(bytes(data))) as dex:
        operands = DynamicOperands(dex)
        for _, cls in dex.classes():
            for _, _, code in dex.raw_members(cls)[1]:
                pos, _, _ = next(dex.instructions(code))
                site = operands.site_header(dex.u16(pos + 2))
                first_arg = site.arguments_offset
    data[first_arg] = 0x01
    write_dex(path, data)
    with service_at(path) as svc:
        key = load(svc, path)
        boot = refs(svc, key, "method", BOOT)
        assert boot["scan_errors"] == 2 and not boot["instruction_scan_complete"]
        assert boot["total"] == 1
        assert boot["items"][0]["caller"] == COMPLEX
        assert boot["items"][0]["instruction_offset"] == 3


def test_invalid_handle_is_not_rendered_as_an_unrelated_method(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("dynamic_references",), api=30)
    data = bytearray(path.read_bytes())
    with closing(Dex(bytes(data))) as dex:
        _, cls = next(iter(dex.classes()))
        _, _, code = dex.raw_members(cls)[1][0]
        position, _, opcode = next(dex.instructions(code))
        assert opcode == 0xFE
    data[position + 2 : position + 4] = b"\xff\xff"
    write_dex(path, data)
    with service_at(path) as svc:
        key = load(svc, path)
        page = instructions(svc, key, "Ldynamic/Constants;->refs()V", payload_at=0)
        (row,) = page["items"]
        assert row["instruction"] == "const-method-handle v0, method_handle@0xffff"
        assert row["method_handle"]["status"] == "invalid"
        assert "reference_descriptor" not in row["method_handle"]
        field = refs(svc, key, "field", "Ldynamic/Target;->value:I")
        assert not field["instruction_scan_complete"] and field["scan_errors"] == 1
        assert len(field["items"]) == 1 and field["items"][0]["instruction_offset"] == 5


def test_logical_dex_type_indexes_and_byte_pagination(tmp_path, tmp_path_factory):
    path = tmp_path / "dynamic.dex"
    path.write_bytes(dex041_container(("First", "With Space"), call_sites=True))
    with service_at(path) as svc:
        key = load(svc, path)
        found = refs(svc, key, "prototype", "()Ljava/lang/String;")
        assert [(r["caller"], r["dex_entry"], r["call_site_index"]) for r in found["items"]] == [
            ("Loracle/First;->hello()Ljava/lang/String;", "classes.dex", 0),
            ("Loracle/With Space;->hello()Ljava/lang/String;", "classes2.dex", 0),
        ]
    source = tmp_path / "Many.smali"
    source.write_text(
        ".class public Ldynamic/Many;\n.super Ljava/lang/Object;\n"
        ".method public static many()V\n.locals 1\n"
        + "const-method-type v0, (I)I\n" * 45
        + "return-void\n.end method\n",
        encoding="ascii",
    )
    (path,) = assemble_smali(tmp_path_factory, (source,), api=30)
    with service_at(path, max_output_bytes=3500) as svc:
        key = load(svc, path)
        all_rows, offset = [], 0
        while True:
            page = refs(svc, key, "prototype", "(I)I", offset=offset)
            assert page["total"] == 45
            all_rows.extend(page["items"])
            if not page["has_more"]:
                break
            assert page["page_limited_by"] == "response_bytes"
            assert offset < page["next_offset"] == len(all_rows)
            offset = page["next_offset"]
        assert [r["instruction_offset"] for r in all_rows] == list(range(0, 90, 2))
