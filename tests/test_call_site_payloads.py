import hashlib
import zlib
from contextlib import closing
from dataclasses import replace

import pytest
from conftest import assemble_smali
from dex041_fixture import dex041_container
from pydantic import TypeAdapter

from droidasc_mcp.config import Settings
from droidasc_mcp.contracts import DexResult
from droidasc_mcp.dex_dynamic_operands import DynamicOperands
from droidasc_mcp.native_dex import Dex
from droidasc_mcp.service import DroidAscService

COMPLEX = "Ldynamic/Caller;->dispatch now(I)V"


def service_at(path, **options):
    settings = replace(
        Settings.from_env(),
        allowed_roots=(path.parent,),
        java_executable="java-must-not-run",
        smali_home=None,
        dexlib_home=None,
        **options,
    )
    return closing(DroidAscService(settings))


def load(service, path):
    return service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]


def instructions(service, handle, identity, **query):
    return service.query_dex_session(
        handle,
        operation="disassemble_method",
        method_descriptor=identity,
        **{"offset": 0, "limit": 100, **query},
    )


def test_verbose_call_site_arguments_handoff(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("exact_smali_call_sites",), api=30)
    with service_at(path) as svc:
        key = load(svc, path)
        got = instructions(svc, key, COMPLEX)
        first, second, repeated, tail = got["items"]
        assert got["runtime_target_resolution"] == "not_performed"
        assert [row["instruction_offset"] for row in got["items"]] == [0, 3, 6, 9]
        assert "call_site@0x" in first["instruction"] and "call_site" not in tail
        assert first["call_site"] == repeated["call_site"] != second["call_site"]
        header = first["call_site"]
        assert header["status"] == "ok" and header["index_scope"] == "analyzed_dex"
        assert header["bootstrap"]["reference_descriptor"].startswith(
            "Ldynamic/Bootstrap Class;->link main("
        )
        assert header["bootstrap"]["handle_kind"] == "invoke-static"
        assert header["invoked_name"]["value"] == 'say\n"hi"'
        assert header["invoked_prototype"]["reference_descriptor"] == "()V"
        assert header["argument_count"] == 14

        single_page = instructions(svc, key, COMPLEX, payload_at=0)
        assert TypeAdapter(DexResult).validate_python(single_page) == single_page
        single = single_page["items"]
        assert [row["kind"] for row in single] == [
            "byte",
            "short",
            "int",
            "long",
            "char",
            "float",
            "double",
            "boolean",
            "null",
            "type",
            "field",
            "method",
            "method_type",
            "method_handle",
        ]
        assert [row["value"] for row in single[:5]] == ["-7", "-301", "17", "4294967297", "945"]
        assert [row["bits_hex"] for row in single[5:7]] == ["0x80000000", "0x0000000000000001"]
        assert single[7]["boolean_value"] is True and "value" not in single[8]
        assert single[10]["reference_descriptor"] == "Ldynamic/Type With Space;->the field:I"
        assert single[-1]["method_handle"]["reference_descriptor"] == (
            "Ldynamic/Type With Space;->the method()V"
        )

        rows, offset = [], 0
        while True:
            page = instructions(svc, key, COMPLEX, payload_at=3, offset=offset, limit=2)
            assert page["argument_index_unit"] == "preorder_nodes"
            assert page["call_site"] == second["call_site"]
            assert page["offset_unit"] == "16_bit_code_units"
            rows.extend(page["items"])
            if not page["has_more"]:
                break
            assert page["next_offset"] == offset + len(page["items"])
            offset = page["next_offset"]
        assert len(rows) == page["total"] == 9
        assert [(r["index"], r["parent_index"], r["ordinal"], r["kind"]) for r in rows] == [
            (0, None, 0, "array"),
            (1, 0, 0, "int"),
            (2, 0, 1, "string"),
            (3, 0, 2, "array"),
            (4, 3, 0, "enum"),
            (5, None, 1, "double"),
            (6, None, 2, "float"),
            (7, None, 3, "annotation"),
            (8, 7, 0, "string"),
        ]
        assert rows[5]["bits_hex"] == "0x7ff8000000000000"
        assert rows[6]["bits_hex"] == "0xff800000"
        assert rows[8]["annotation_element"]["value"] == "named value"
        assert rows[8]["value"] == "quoted"
        assert instructions(svc, key, COMPLEX, payload_at=4)["code"] == "payload_not_found"
        flat = instructions(svc, key, COMPLEX, operand_text_format="flat")["items"]
        assert flat[1]["call_site"] == second["call_site"]
        hits = svc.query_dex_session(
            key,
            operation="search_method_bodies",
            value="invoke-custom/range",
            offset=0,
            limit=100,
        )
        assert len(hits["items"]) == 1 and hits["items"][0]["call_site"] == second["call_site"]


def test_call_site_lookup_keeps_dex041_logical_identity(tmp_path):
    path = tmp_path / "dynamic.dex"
    path.write_bytes(dex041_container(("First", "With Space"), call_sites=True))
    with service_at(path) as svc:
        handle = load(svc, path)
        for member, name in enumerate(("First", "With Space"), 1):
            identity = f"Loracle/{name};->hello()Ljava/lang/String;"
            page = instructions(svc, handle, identity, payload_at=0)
            assert page["call_site"]["call_site_index"] == 0
            assert page["dex_entry"] == ("classes.dex" if member == 1 else "classes2.dex")
            assert page["items"][0]["value"] == f"value-{name}"
            assert page["total"] == 1 and page["next_offset"] is None


@pytest.mark.parametrize("corrupt", [False, True])
def test_zero_arguments_and_invalid_header(tmp_path_factory, corrupt):
    (path,) = assemble_smali(tmp_path_factory, ("instruction_diff_old",), api=26)
    if corrupt:
        data = bytearray(path.read_bytes())
        with closing(Dex(data)) as dex:
            _, offset = DynamicOperands(dex).site_values(0)
        data[offset] = 0x04  # First encoded value must be a method handle.
        data[12:32] = hashlib.sha1(data[32:]).digest()
        data[8:12] = zlib.adler32(data[12:]).to_bytes(4, "little")
        path.write_bytes(data)
    with service_at(path) as svc:
        handle = load(svc, path)
        identity = "Lreview/Revision;->dynamic()V"
        first = instructions(svc, handle, identity)["items"][0]
        page = instructions(svc, handle, identity, payload_at=0)
        if corrupt:
            assert first["call_site"]["status"] == "invalid"
            assert page["status"] == "error" and page["code"] == "invalid_call_site"
            hits = svc.query_dex_session(
                handle,
                operation="search_method_bodies",
                value="go",
                body_search_scope="call_site",
                offset=0,
                limit=100,
            )
            assert hits["total"] == 0 and not hits["call_site_search_complete"]
            assert hits["scan_errors"] >= 1
        else:
            assert page["status"] == first["call_site"]["status"] == "ok"
            assert page["total"] == page["call_site"]["argument_count"] == 0
            assert page["items"] == [] and page["next_offset"] is None


def test_large_argument_pages_keep_continuation_and_string_pointer(tmp_path, tmp_path_factory):
    raw = "string-call-site-" * 300 + "final-note"
    source = tmp_path / "Budget.smali"
    source.write_text(
        ".class public Lbudget/Call;\n.super Ljava/lang/Object;\n"
        ".method public static run()V\n.locals 0\n"
        'invoke-custom {}, site("link", ()V, "'
        + raw
        + '", {'
        + ", ".join(map(str, range(100)))
        + "})@Lbudget/Bootstrap;->link()V\n"
        "return-void\n.end method\n",
        encoding="utf-8",
    )
    (path,) = assemble_smali(tmp_path_factory, (source,), api=28)
    with service_at(path, max_output_bytes=8192) as svc:
        key = load(svc, path)
        first = instructions(svc, key, "Lbudget/Call;->run()V", payload_at=0)
        assert first["page_limited_by"] == "response_bytes"
        assert first["total"] == 102 and first["next_offset"] == len(first["items"]) > 0
        long = first["items"][0]
        assert long["value_truncated"] and long["value_characters"] == len(raw)
        assert long["value_sha256_utf16le"] == hashlib.sha256(raw.encode("utf-16-le")).hexdigest()
        fetched = svc.query_dex_session(
            key,
            operation="read_dex_string",
            dex_entry=first["dex_entry"],
            string_index=long["string_index"],
            max_characters=len(raw),
            offset=0,
            limit=100,
        )
        assert fetched["chunk"] == raw
        hits = svc.query_dex_session(
            key,
            operation="search_method_bodies",
            value="final-note",
            body_search_scope="call_site",
            offset=0,
            limit=100,
        )
        assert hits["items"][0]["call_site_match"] == {
            "field": "argument_value",
            "argument_index": 0,
        }
        indexes = [row["index"] for row in first["items"]]
        page = first
        while page["has_more"]:
            page = instructions(
                svc, key, "Lbudget/Call;->run()V", payload_at=0, offset=page["next_offset"]
            )
            indexes.extend(row["index"] for row in page["items"])
        assert indexes == list(range(102))
