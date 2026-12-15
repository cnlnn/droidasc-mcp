"""Original class/member declaration metadata from a deterministic two-DEX APK."""

import hashlib
import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_integration import http_endpoint as http_endpoint
from test_large_multidex import standard_dex

from droidasc_mcp.server import build_server

OWNER = "Ldeclarations/Catalog;"
WIDE_METHOD = OWNER + "->render(IJLjava/lang/String;)V"
PLAIN_METHOD = OWNER + "->render(I)V"
FIELD = OWNER + "->visible:I"
ZERO = OWNER + "->aZero:I"
COUNTER = OWNER + "->counter:I"
TITLE = OWNER + "->title:Ljava/lang/String;"
ABSENT = OWNER + "->zAbsent:I"
CATALOG = """\
.class public Ldeclarations/Catalog;
.super Ljava/lang/Object;

.annotation runtime Ldeclarations/Note;
    enabled = true
    nested = .subannotation Ldeclarations/Nested;
        color = .enum Ldeclarations/Color;->VIOLET:Ldeclarations/Color;
        type = Ljava/lang/String;
    .end subannotation
    number = -0x2a
    names = {"alpha", "beta"}
    ratio = -0.0f
.end annotation

.annotation build Ldeclarations/BuildMark;
    value = "class-build"
.end annotation

.field public static aZero:I = 0x0
.field public static counter:I = 0x1234
.field public static title:Ljava/lang/String; = "encoded-static"
.field public visible:I
    .annotation build Ldeclarations/FieldMark;
        value = "field-build"
    .end annotation
.end field
.field public static zAbsent:I

.method public render(IJLjava/lang/String;)V
    .registers 5
    .annotation runtime Ldeclarations/MethodNote;
        value = "render-first"
    .end annotation
    .param p1, "size"
        .annotation build Ldeclarations/ParamMark;
            value = "first-param"
        .end annotation
    .end param
    .param p2, "wide"
    .param p4, "note"
        .annotation runtime Ldeclarations/ParamMark;
            value = "third-param"
        .end annotation
    .end param
    return-void
.end method

.method public render(I)V
    .registers 2
    return-void
.end method
"""


@pytest.fixture(scope="session")
def declaration_dex(tmp_path_factory):
    source = tmp_path_factory.mktemp("declaration-metadata-smali")
    (source / "Catalog.smali").write_text(CATALOG, encoding="ascii")
    return assemble_smali(tmp_path_factory, (source,))[0].read_bytes()


def declaration_apk(path, declaration_dex):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as apk:
        apk.writestr(zipfile.ZipInfo("classes.dex"), standard_dex("Decoy"))
        apk.writestr(zipfile.ZipInfo("classes2.dex"), declaration_dex)
    return path


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_declaration_metadata_transport(
    transport, request, tmp_path, monkeypatch, declaration_dex
):
    path = declaration_apk(tmp_path / "declarations.apk", declaration_dex)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "artifact")
    endpoint = (
        request.getfixturevalue("http_endpoint")
        if transport == "http"
        else StdioServerParameters(
            command=sys.executable,
            args=["-m", "droidasc_mcp"],
            env={**os.environ, "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path)},
        )
    )
    async with Client(endpoint) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        assert "apk_get_declaration_metadata" in tools

        async def call(tool, **params):
            response = await client.call_tool(tool, params)
            assert not response.is_error and response.structured_content is not None, response
            return response.structured_content

        opened = await call("load_artifact", path=str(path))
        assert opened["status"] == "ok" and opened["sha256"] == original
        key = {"analysis_id": opened["analysis_id"]}

        async def read(**params):
            return await call("apk_get_declaration_metadata", class_name=OWNER, **key, **params)

        result = await read()
        assert result["status"] == "ok", result
        assert result["class_name"] == OWNER and result["dex_entry"] == "classes2.dex"
        assert result["offset_unit"] == "byte"
        assert result["scope"] == "single_dex_class_declaration_metadata"
        assert result["runtime_target_resolution"] == "not_performed"
        assert any(
            src["container_entry"] == "classes2.dex"
            and src["sha256"] == hashlib.sha256(declaration_dex).hexdigest()
            for src in result["sources"]
        )

        rows, offset = [], 0
        while offset is not None:
            page = await read(offset=offset, limit=3)
            assert page["status"] == "ok", page
            assert page["input_id"] == result["input_id"] and page["total"] == result["total"]
            rows.extend(page["items"])
            offset = page["next_offset"]
            assert offset is None or offset == len(rows)
        assert rows == result["items"] and len(rows) == result["total"]
        end = await read(offset=len(rows), limit=3)
        assert end["status"] == "ok" and end["items"] == [] and end["next_offset"] is None
        assert [row["index"] for row in rows] == list(range(len(rows)))
        for row in rows:
            assert 0 < row["dex_offset"] < len(declaration_dex)
            if (parent := row["parent_index"]) is not None:
                assert 0 <= parent < row["index"]
                assert rows[parent]["metadata_source"] == row["metadata_source"]
                assert rows[parent]["declaration_descriptor"] == row["declaration_descriptor"]

        def children(node):
            return [row for row in rows if row["parent_index"] == node["index"]]

        def root(declaration, kind, annotation, visibility, parameter=None):
            expected = [
                row
                for row in rows
                if row["parent_index"] is None
                and row["metadata_source"] == "annotation"
                and row["declaration_descriptor"] == declaration
                and row.get("parameter_index") == parameter
                and row["reference_descriptor"] == f"Ldeclarations/{annotation};"
            ]
            [row] = expected
            assert row["declaration_kind"] == kind and row["kind"] == "annotation"
            assert row["visibility"] == visibility
            assert declaration_dex[row["dex_offset"]] == {"build": 0, "runtime": 1}[visibility]
            return row

        def named(node):
            return {row["annotation_element"]["value"]: row for row in children(node)}

        class_note = root(OWNER, "class", "Note", "runtime")
        notes = named(class_note)
        assert set(notes) == {"enabled", "nested", "number", "names", "ratio"}
        assert notes["enabled"]["kind"] == "boolean" and notes["enabled"]["boolean_value"] is True
        assert notes["number"]["kind"] == "int" and notes["number"]["value"] == "-42"
        assert notes["number"]["bits_hex"] == "0xffffffd6"
        assert notes["ratio"]["kind"] == "float" and notes["ratio"]["bits_hex"] == "0x80000000"
        arr = notes["names"]
        assert arr["kind"] == "array" and arr["child_count"] == 2
        assert [(x["ordinal"], x["kind"], x["value"]) for x in children(arr)] == [
            (0, "string", "alpha"),
            (1, "string", "beta"),
        ]
        nested = notes["nested"]
        assert nested["kind"] == "annotation" and "visibility" not in nested
        assert nested["reference_descriptor"] == "Ldeclarations/Nested;"
        components = named(nested)
        assert components["type"]["kind"] == "type"
        assert components["type"]["reference_descriptor"] == "Ljava/lang/String;"
        assert components["color"]["kind"] == "enum"
        assert components["color"]["reference_descriptor"] == (
            "Ldeclarations/Color;->VIOLET:Ldeclarations/Color;"
        )
        assert named(root(OWNER, "class", "BuildMark", "build"))["value"]["value"] == (
            "class-build"
        )
        assert named(root(FIELD, "field", "FieldMark", "build"))["value"]["value"] == (
            "field-build"
        )
        assert named(root(WIDE_METHOD, "method", "MethodNote", "runtime"))["value"]["value"] == (
            "render-first"
        )
        for index, visibility, marker in (
            (0, "build", "first-param"),
            (2, "runtime", "third-param"),
        ):
            param = root(WIDE_METHOD, "parameter", "ParamMark", visibility, index)
            assert named(param)["value"]["value"] == marker
            assert all(row["parameter_index"] == index for row in children(param))
        assert {
            row["parameter_index"] for row in rows if row["declaration_kind"] == "parameter"
        } == {
            0,
            2,
        }

        initializers = {
            row["declaration_descriptor"]: row
            for row in rows
            if row["metadata_source"] == "static_initializer"
        }
        assert set(initializers) == {ZERO, COUNTER, TITLE}
        assert initializers[ZERO]["kind"] == "int" and initializers[ZERO]["value"] == "0"
        assert initializers[COUNTER]["kind"] == "int" and initializers[COUNTER]["value"] == "4660"
        assert initializers[TITLE]["kind"] == "string"
        assert initializers[TITLE]["value"] == "encoded-static"
        assert declaration_dex[initializers[COUNTER]["dex_offset"]] & 0x1F == 0x04

        wide = await read(method_descriptor=WIDE_METHOD)
        assert wide["status"] == "ok", wide
        assert {(row["declaration_kind"], row.get("parameter_index")) for row in wide["items"]} == {
            ("method", None),
            ("parameter", 0),
            ("parameter", 2),
        }
        assert all(row["declaration_descriptor"] == WIDE_METHOD for row in wide["items"])
        field = await read(field_descriptor=FIELD)
        assert field["status"] == "ok" and len(field["items"]) == 2, field
        assert all(row["declaration_descriptor"] == FIELD for row in field["items"])
        for selector in ({"method_descriptor": PLAIN_METHOD}, {"field_descriptor": ABSENT}):
            empty = await read(**selector)
            assert empty["status"] == "ok" and empty["total"] == 0 and empty["items"] == [], empty
        absent_method = await read(method_descriptor=OWNER + "->render(J)V")
        assert absent_method["status"] == "error" and absent_method["code"] == "method_not_found", (
            absent_method
        )

        query = {
            "operation": "get_declaration_metadata",
            "class_name": OWNER,
            "method_descriptor": WIDE_METHOD,
        }
        generic = await call("asc_query_dex_session", session_id=key["analysis_id"], **query)
        assert generic["status"] == "ok" and generic["items"] == wide["items"]
        dex_path = tmp_path / "original.dex"
        dex_path.write_bytes(declaration_dex)
        stateless = await call("asc_analyze_dex", dex_paths=[str(dex_path)], **query)
        assert stateless["status"] == "ok" and stateless["items"] == wide["items"], stateless

        assert (await call("close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_long_annotation_string_round_trips_from_exact_pool_pointer(
    settings, tmp_path, tmp_path_factory
):
    literal = "begin-" + "0123456789abcdef" * 2560 + "-end"
    source = tmp_path_factory.mktemp("long-declaration-value-smali")
    (source / "LongValue.smali").write_text(
        ".class public Ldeclarations/LongValue;\n.super Ljava/lang/Object;\n"
        ".annotation runtime Ldeclarations/Note;\n"
        f'    value = "{literal}"\n'
        ".end annotation\n",
        encoding="ascii",
    )
    path = declaration_apk(
        tmp_path / "long-declaration.apk",
        assemble_smali(tmp_path_factory, (source,))[0].read_bytes(),
    )
    async with Client(build_server(settings)) as client:

        async def call(tool, **params):
            response = await client.call_tool(tool, params)
            assert not response.is_error and response.structured_content is not None, response
            result = response.structured_content
            assert result["status"] == "ok", result
            return result

        opened = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        metadata = await call(
            "apk_get_declaration_metadata", class_name="Ldeclarations/LongValue;", **key
        )
        [value] = [row for row in metadata["items"] if row["kind"] == "string"]
        assert value["annotation_element"]["value"] == "value"
        assert value["value_truncated"] and "value" not in value
        assert value["value_characters"] == len(literal)
        digest = hashlib.sha256(literal.encode("utf-16-le")).hexdigest()
        assert value["value_sha256_utf16le"] == digest
        chunks, offset = [], 0
        while offset is not None:
            page = await call(
                "apk_read_dex_string",
                dex_entry=metadata["dex_entry"],
                string_index=value["string_index"],
                character_offset=offset,
                max_characters=8192,
                **key,
            )
            assert page["chunk_encoding"] == "text" and page["value_sha256_utf16le"] == digest
            chunks.append(page["chunk"])
            offset = page["next_offset"]
        assert len(chunks) > 1 and "".join(chunks) == literal
        assert (await client.call_tool("close_artifact", key)).structured_content["closed"]
