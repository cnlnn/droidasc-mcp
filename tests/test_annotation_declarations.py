"""Find original direct DEX annotations across declarations and physical DEX files."""

import hashlib
import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_integration import http_endpoint as http_endpoint

MARK = "Ldeclarations/Mark;"
NEAR = "Ldeclarations/MarkNear;"
NESTED_ONLY = "Ldeclarations/NestedOnly;"
OWNER = "Ldeclarations/Main;"
TAIL = "Ldeclarations/Tail;"
FIELD = OWNER + "->number:I"
WIDE_METHOD = OWNER + "->show(IJLjava/lang/String;)V"
SHORT_METHOD = OWNER + "->show(I)V"
NEAR_METHOD = OWNER + "->show(J)V"
TAIL_METHOD = TAIL + "->echo()V"
VISIBILITY_BYTES = {"build": 0, "runtime": 1, "system": 2}

MAIN = """\
.class public Ldeclarations/Main;
.super Ljava/lang/Object;

.annotation runtime Ldeclarations/Mark;
    value = "main"
.end annotation

.field public number:I
    .annotation build Ldeclarations/Mark;
        value = "field"
    .end annotation
.end field

.method public show(IJLjava/lang/String;)V
    .registers 5
    .annotation runtime Ldeclarations/Mark;
        value = "wide"
    .end annotation
    .param p1, "size"
        .annotation build Ldeclarations/Mark;
            value = "first"
        .end annotation
    .end param
    .param p2, "wide"
    .param p4, "message"
        .annotation runtime Ldeclarations/Mark;
            value = "third"
        .end annotation
    .end param
    return-void
.end method

.method public show(I)V
    .registers 2
    .annotation system Ldeclarations/Mark;
        value = "short"
    .end annotation
    return-void
.end method

.method public show(J)V
    .registers 3
    .annotation runtime Ldeclarations/MarkNear;
        value = "near"
    .end annotation
    return-void
.end method
"""

SECOND = """\
.class public Ldeclarations/Tail;
.super Ljava/lang/Object;

.annotation system Ldeclarations/Mark;
    value = "tail"
.end annotation

.annotation runtime Ldeclarations/Wrapper;
    first = .subannotation Ldeclarations/Mark;
        value = "nested does not count as a direct mark"
    .end subannotation
    second = .subannotation Ldeclarations/NestedOnly;
        value = "nested-only annotation"
    .end subannotation
.end annotation

.method public echo()V
    .registers 1
    .annotation build Ldeclarations/Mark;
        value = "tail method"
    .end annotation
    return-void
.end method
"""

EXPECTED = {
    (OWNER, "class", OWNER, "runtime", "classes.dex", None),
    (OWNER, "field", FIELD, "build", "classes.dex", None),
    (OWNER, "method", WIDE_METHOD, "runtime", "classes.dex", None),
    (OWNER, "method", SHORT_METHOD, "system", "classes.dex", None),
    (OWNER, "parameter", WIDE_METHOD, "build", "classes.dex", 0),
    (OWNER, "parameter", WIDE_METHOD, "runtime", "classes.dex", 2),
    (TAIL, "class", TAIL, "system", "classes2.dex", None),
    (TAIL, "method", TAIL_METHOD, "build", "classes2.dex", None),
}


@pytest.fixture(scope="session")
def annotation_declaration_dex(tmp_path_factory):
    sources = []
    for name, smali in (("Main", MAIN), ("Tail", SECOND)):
        source = tmp_path_factory.mktemp(f"annotation-discovery-{name.lower()}")
        (source / f"{name}.smali").write_text(smali, encoding="ascii")
        sources.append(source)
    assembled = assemble_smali(tmp_path_factory, sources)
    return dict(
        zip(("classes.dex", "classes2.dex"), (p.read_bytes() for p in assembled), strict=True)
    )


def identity(row):
    return (
        row["class_name"],
        row["declaration_kind"],
        row["declaration_descriptor"],
        row["visibility"],
        row["dex_entry"],
        row.get("parameter_index"),
    )


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_find_annotation_declarations_transport(
    transport, request, tmp_path, monkeypatch, annotation_declaration_dex
):
    path = tmp_path / "annotation-discovery.apk"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as apk:
        for name, dex in annotation_declaration_dex.items():
            apk.writestr(zipfile.ZipInfo(name), dex)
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
        assert "apk_find_annotation_declarations" in tools

        async def call(tool, **params):
            response = await client.call_tool(tool, params)
            assert not response.is_error and response.structured_content is not None, response
            return response.structured_content

        opened = await call("load_artifact", path=str(path))
        assert opened["status"] == "ok" and opened["sha256"] == original
        key = {"analysis_id": opened["analysis_id"]}

        async def find(annotation_type=MARK, **params):
            return await call(
                "apk_find_annotation_declarations", annotation_type=annotation_type, **key, **params
            )

        all_results = await find()
        assert all_results["status"] == "ok", all_results
        assert all_results["scope"] == "supplied_dex_annotation_declarations"
        assert all_results["offset_unit"] == "byte"
        all_rows = all_results["items"]
        assert all_results["total"] == len(all_rows) == len(EXPECTED)
        assert {identity(row) for row in all_rows} == EXPECTED
        assert {src["container_entry"]: src["sha256"] for src in all_results["sources"]} == {
            name: hashlib.sha256(dex).hexdigest()
            for name, dex in annotation_declaration_dex.items()
        }
        for row in all_rows:
            assert row["annotation_type"] == MARK
            assert ("parameter_index" in row) == (row["declaration_kind"] == "parameter")
            dex = annotation_declaration_dex[row["dex_entry"]]
            assert 0 < row["dex_offset"] < len(dex)
            assert dex[row["dex_offset"]] == VISIBILITY_BYTES[row["visibility"]]

        paged, cursor = [], 0
        while cursor is not None:
            page = await find(offset=cursor, limit=3)
            assert page["status"] == "ok" and page["offset"] == cursor, page
            assert page["total"] == len(all_rows) and page["input_id"] == all_results["input_id"]
            paged.extend(page["items"])
            cursor = page["next_offset"]
            assert page["has_more"] == (cursor is not None)
            assert cursor is None or cursor == len(paged)
        assert paged == all_rows
        end = await find(offset=len(all_rows) + 1, limit=3)
        assert end["status"] == "ok" and end["items"] == [] and end["next_offset"] is None
        assert end["total"] == len(all_rows)

        for kind in ("class", "field", "method", "parameter"):
            filtered = await find(declaration_kind=kind)
            assert filtered["status"] == "ok", filtered
            assert filtered["items"] == [x for x in all_rows if x["declaration_kind"] == kind]
        for visibility in VISIBILITY_BYTES:
            filtered = await find(visibility=visibility)
            assert filtered["status"] == "ok", filtered
            assert filtered["items"] == [x for x in all_rows if x["visibility"] == visibility]
        combo = await find(declaration_kind="parameter", visibility="runtime")
        [parameter] = combo["items"]
        assert (
            parameter["declaration_descriptor"] == WIDE_METHOD and parameter["parameter_index"] == 2
        )

        near = await find(NEAR)
        assert near["status"] == "ok" and near["total"] == 1, near
        assert identity(near["items"][0]) == (
            OWNER,
            "method",
            NEAR_METHOD,
            "runtime",
            "classes.dex",
            None,
        )
        for missing in (NESTED_ONLY, "Ldeclarations/Missing;"):
            absent = await find(missing)
            assert absent["status"] == "ok" and absent["total"] == 0 and absent["items"] == [], (
                absent
            )

        for owner in (OWNER, TAIL):
            metadata = await call("apk_get_declaration_metadata", class_name=owner, **key)
            assert metadata["status"] == "ok", metadata
            round_trip = {
                (
                    row["declaration_kind"],
                    row["declaration_descriptor"],
                    row["visibility"],
                    row["dex_offset"],
                    row.get("parameter_index"),
                )
                for row in metadata["items"]
                if row["parent_index"] is None
                and row["metadata_source"] == "annotation"
                and row["reference_descriptor"] == MARK
            }
            assert round_trip == {
                (
                    row["declaration_kind"],
                    row["declaration_descriptor"],
                    row["visibility"],
                    row["dex_offset"],
                    row.get("parameter_index"),
                )
                for row in all_rows
                if row["class_name"] == owner
            }
            if owner == TAIL:
                assert {
                    row["reference_descriptor"]
                    for row in metadata["items"]
                    if row["kind"] == "annotation" and row["parent_index"] is not None
                } == {MARK, NESTED_ONLY}

        generic = await call(
            "asc_query_dex_session",
            session_id=key["analysis_id"],
            operation="find_annotation_declarations",
            annotation_type=MARK,
            declaration_kind="parameter",
            visibility="runtime",
        )
        assert generic["status"] == "ok" and generic["items"] == combo["items"], generic
        assert (await call("close_artifact", **key))["closed"]
        closed = await find()
        assert closed["status"] == "error" and closed["code"] == "session_not_found", closed
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original
