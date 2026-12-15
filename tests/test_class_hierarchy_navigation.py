import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_integration import http_endpoint as http_endpoint

OUTER = "Lfixture/Outer;"
MEMBER = "Lfixture/ObfuscatedMember;"
ANONYMOUS = "Lfixture/ObfuscatedAnonymous;"


@pytest.fixture(scope="session")
def hierarchy_dex_files(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("hierarchy_first", "hierarchy_second"))


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_class_hierarchy_navigation(
    transport, tmp_path, hierarchy_dex_files, request, monkeypatch
):
    fixture = tmp_path / "hierarchy.apk"
    with zipfile.ZipFile(fixture, "w") as archive:
        for name, dex in zip(("classes.dex", "classes2.dex"), hierarchy_dex_files, strict=True):
            archive.writestr(name, dex.read_bytes())
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
    if transport == "http":
        endpoint = request.getfixturevalue("http_endpoint")
    else:
        endpoint = StdioServerParameters(
            command=sys.executable,
            args=["-m", "droidasc_mcp"],
            env={**os.environ, "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path)},
        )
    async with Client(endpoint) as client:

        async def call(name, **params):
            response = await client.call_tool(name, params)
            assert not response.is_error, response
            assert response.structured_content["status"] == "ok", response.structured_content
            return response.structured_content

        key = (await call("load_artifact", path=str(fixture)))["analysis_id"]

        async def hierarchy(owner, **params):
            return await call(
                "apk_get_class_hierarchy", analysis_id=key, class_name=owner, **params
            )

        direct = await hierarchy(OUTER)
        assert "hierarchy_view" not in direct
        assert direct["items"] == (await hierarchy(OUTER, hierarchy_view="direct"))["items"]
        assert direct["total"] == 3
        assert not direct["hierarchy_cycle_detected"]

        rows, offset = [], 0
        while offset is not None:
            page = await hierarchy(OUTER, hierarchy_view="navigation", offset=offset, limit=2)
            assert page["hierarchy_view"] == "navigation" and page["input_id"] == direct["input_id"]
            assert page["total"] == 10
            rows.extend(page["items"])
            offset = page["next_offset"]
            assert offset is None or offset == len(rows)
        assert rows[:3] == direct["items"]
        assert [
            (
                item["type_descriptor"],
                item["depth"],
                item["definition_resolution"],
                item.get("dex_entry"),
            )
            for item in rows
            if item["relation"] == "supertype"
        ] == [
            ("Lfixture/Mid;", 1, "supplied", "classes.dex"),
            ("Lfixture/Parent;", 1, "supplied", "classes.dex"),
            ("Lfixture/Top;", 2, "external", None),
            ("Ljava/lang/Object;", 2, "external", None),
        ]
        assert [
            (item["type_descriptor"], item["definition_resolution"], item.get("dex_entry"))
            for item in rows
            if item["relation"] == "inner_class"
        ] == [
            (ANONYMOUS, "supplied", "classes2.dex"),
            (MEMBER, "supplied", "classes2.dex"),
            ("Lfixture/OutsideMember;", "external", None),
        ]

        anonymous = await call(
            "asc_query_dex_session",
            session_id=key,
            operation="get_class_hierarchy",
            class_name=ANONYMOUS,
            hierarchy_view="navigation",
        )
        assert anonymous["dex_entry"] == "classes2.dex"
        assert [
            item for item in anonymous["items"] if item["relation"].startswith("enclosing_")
        ] == [
            {
                "relation": "enclosing_class",
                "type_descriptor": OUTER,
                "definition_resolution": "supplied",
                "dex_entry": "classes.dex",
            },
            {
                "relation": "enclosing_method",
                "type_descriptor": OUTER,
                "method_descriptor": OUTER + "->choose(I)V",
                "definition_resolution": "supplied",
                "dex_entry": "classes.dex",
            },
        ]
        member = await hierarchy(MEMBER, hierarchy_view="navigation")
        assert [
            item["type_descriptor"]
            for item in member["items"]
            if item["relation"] == "enclosing_class"
        ] == [OUTER]
        assert not any(item["relation"] == "enclosing_method" for item in member["items"])
        closed = await client.call_tool("close_artifact", {"analysis_id": key})
        assert not closed.is_error and closed.structured_content["closed"]
