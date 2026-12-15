"""Exact interface declarations preserve original operand, branching and paging evidence."""

import hashlib
import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from jsonschema import Draft202012Validator
from mcp import Client, StdioServerParameters
from test_aab_proto_manifest import call
from test_integration import http_endpoint as http_endpoint


@pytest.fixture(scope="session")
def interface_dex(tmp_path_factory):
    return assemble_smali(
        tmp_path_factory, ("interface_declaration_owner", "interface_declaration_parents")
    )


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_interface_declaration_navigation(
    transport, request, tmp_path, monkeypatch, interface_dex
):
    apk = tmp_path / "interfaces.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        for name, path in zip(("classes.dex", "classes2.dex"), interface_dex, strict=True):
            archive.writestr(name, path.read_bytes())
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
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
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        tool = tools["apk_get_method_relationships"]
        mode = tool.input_schema["properties"]["declaration_view"]
        assert mode["default"] == "relationships" and "interfaces" in mode["enum"]
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        assert opened["sha256"] == digest
        key = {"analysis_id": opened["analysis_id"]}

        async def relationship(method, **args):
            page = await call(client, tool.name, **key, method_descriptor=method, **args)
            Draft202012Validator(tool.output_schema).validate(page)
            return page

        async def lookup(method, status, completeness="complete", **args):
            page = await relationship(method, declaration_view="interfaces", **args)
            assert page["status"] == "ok" and page["artifact_sha256"] == digest
            assert page["method_descriptor"] == method and page["declaration_status"] == status
            assert (
                page["runtime_target_resolution"] == "not_performed"
                and page["declaration_view"] == "interfaces"
            )
            assert page["interface_lookup"] == completeness
            return page

        raw = "Liface/Child;->ping()I"
        calls = await call(
            client,
            "apk_get_method_calls",
            **key,
            method_descriptor="Liface/Caller;->call(Liface/Child;)I",
        )
        [operand] = calls["items"]
        assert operand["callee"] == raw and operand["opcode"] == "invoke-interface"
        assert (await relationship(raw))["code"] == "method_not_found"
        assert (await relationship(raw, declaration_view="superclass"))[
            "declaration_status"
        ] == "interface_out_of_scope"

        declaration = await lookup(raw, "declared_in_superinterface")
        assert (
            declaration["declaration_count"] == 1
            and declaration["unavailable_interface_count"] == 0
        )
        assert declaration["items"] == [
            {
                "relation": "declared_in_superinterface",
                "depth": 2,
                "definition_resolution": "supplied",
                "method_descriptor": "Liface/Root;->ping()I",
                "type_descriptor": "Liface/Root;",
                "access_flags": 1025,
                "dex_entry": "classes2.dex",
            }
        ]
        source = await call(
            client,
            "apk_get_method_source",
            **key,
            method_descriptor=declaration["items"][0]["method_descriptor"],
        )
        assert source["status"] == "ok" and source["method_descriptor"] == "Liface/Root;->ping()I"

        both = "Liface/Child;->both()V"
        first = await lookup(both, "multiple_interface_declarations", limit=1)
        assert first["total"] == first["declaration_count"] == 2 and first["next_offset"] == 1
        second = await lookup(both, "multiple_interface_declarations", limit=1, offset=1)
        assert second["next_offset"] is None and second["declaration_count"] == 2
        assert [r["method_descriptor"] for r in first["items"] + second["items"]] == [
            "Liface/Left;->both()V",
            "Liface/Right;->both()V",
        ]
        incomplete = await lookup(
            "Liface/Incomplete;->ping()I", "interface_search_incomplete", completeness="incomplete"
        )
        assert incomplete["interface_lookup"] == "incomplete"
        assert incomplete["declaration_count"] == incomplete["unavailable_interface_count"] == 1
        assert incomplete["items"][0] == {
            "relation": "superinterface_not_supplied",
            "definition_resolution": "external",
            "depth": 1,
            "type_descriptor": "Loutside/Ghost;",
        }
        assert incomplete["items"][1]["method_descriptor"] == "Liface/Root;->ping()I"
        both_incomplete = await lookup(
            "Liface/Incomplete;->both()V",
            "interface_search_incomplete",
            completeness="incomplete",
            limit=1,
            offset=2,
        )
        assert (
            both_incomplete["declaration_count"] == 2
            and both_incomplete["unavailable_interface_count"] == 1
        )
        assert both_incomplete["total"] == 3 and both_incomplete["items"] == incomplete["items"][:1]
        own = await lookup(
            "Liface/Child;->own()V", "declared_in_owner", completeness="not_performed"
        )
        assert own["items"][0]["depth"] == 0 and own["interface_lookup"] == "not_performed"
        assert (await lookup("Liface/Child;->ping()J", "not_found"))["items"] == []
        assert (await lookup("Liface/Child;->utility()V", "not_found"))["items"] == []
        assert (
            await lookup(
                "Liface/Caller;->ping()I", "interface_owner_required", completeness="not_performed"
            )
        )["items"] == []
        assert (
            await lookup(
                "Liface/Child;-><init>()V", "non_inheritable", completeness="not_performed"
            )
        )["items"] == []
        failed = await relationship("Liface/CycleA;->ping()I", declaration_view="interfaces")
        assert failed["status"] == "error" and failed["code"] == "invalid_method_declaration_chain"
        assert not failed.get("items")
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == digest


def test_diamond_navigation_only_opens_owner_and_selected_interface_dex(
    settings, tmp_path, interface_dex, monkeypatch
):
    from droidasc_mcp import native_snapshot
    from droidasc_mcp.class_directory import ClassDirectory
    from droidasc_mcp.native_method_relationships import query_interface_declarations

    bundle = tmp_path / "analysis.apk"
    with zipfile.ZipFile(bundle, "w") as archive:
        for name, dex in zip(("classes.dex", "classes2.dex"), interface_dex, strict=True):
            archive.writestr(name, dex.read_bytes())
        archive.writestr("classes3.dex", b"unrelated bytes never opened")
    listed = tmp_path / "owners.sqlite"
    with ClassDirectory(listed, budget=1024**2) as owners:
        owners.add(["Liface/Child;"], "classes.dex")
        owners.add(["Liface/Left;", "Liface/Right;", "Liface/Root;"], "classes2.dex")
        owners.add(["Lunrelated/Other;"], "classes3.dex")

    opened = []
    query = native_snapshot.query_dex

    def record(bundle, archive, member):
        opened.append(member.filename)
        return query(bundle, archive, member)

    monkeypatch.setattr(native_snapshot, "query_dex", record)
    with ClassDirectory(listed) as owners:
        result = query_interface_declarations(
            settings,
            bundle,
            owners,
            {
                "class_name": "Liface/Child;",
                "method_descriptor": "Liface/Child;->ping()I",
                "offset": 0,
                "limit": 1,
            },
        )
    assert [row["method_descriptor"] for row in result["items"]] == ["Liface/Root;->ping()I"]
    assert opened == ["classes.dex", "classes2.dex"]
