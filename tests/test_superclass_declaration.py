"""Navigate to an exact declaration in supplied superclass bytes only."""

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
def declaration_chain_dex(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("declaration_chain_owner", "declaration_chain_base"))


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_exact_superclass_declaration_navigation(
    transport, request, tmp_path, monkeypatch, declaration_chain_dex
):
    artifact = tmp_path / "declarations.apk"
    with zipfile.ZipFile(artifact, "w") as archive:
        for name, path in zip(("classes.dex", "classes2.dex"), declaration_chain_dex, strict=True):
            archive.writestr(name, path.read_bytes())
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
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
        prop = tool.input_schema["properties"]["declaration_view"]
        assert prop["default"] == "relationships" and "superclass" in prop["enum"]
        opened = await call(
            client, "load_artifact", path=str(artifact), max_uncompressed_bytes=1024**2
        )
        assert opened["status"] == "ok" and opened["sha256"] == digest
        key = {"analysis_id": opened["analysis_id"]}

        async def lookup(target, **args):
            page = await call(client, tool.name, method_descriptor=target, **key, **args)
            Draft202012Validator(tool.output_schema).validate(page)
            return page

        caller = "Lchain/Child;->call()I"
        raw = "Lchain/Child;->pick()I"
        body = await call(client, "apk_get_method_calls", **key, method_descriptor=caller)
        [site] = body["items"]
        assert site["callee"] == raw and site["target_resolution"] == "not_defined_in_input"
        default = await lookup(raw)
        assert default["code"] == "method_not_found" and "declaration_status" not in default

        async def navigate(target, status, **args):
            page = await lookup(target, declaration_view="superclass", **args)
            assert page["status"] == "ok" and page["artifact_sha256"] == digest, page
            assert page["declaration_status"] == status and page["method_descriptor"] == target
            assert page["runtime_target_resolution"] == "not_performed"
            return page

        inherited = await navigate(raw, "declared_in_superclass", limit=1)
        assert inherited["total"] == 1 and inherited["next_offset"] is None
        [target] = inherited["items"]
        assert target == {
            "relation": "declared_in_superclass",
            "type_descriptor": "Lchain/Base;",
            "depth": 2,
            "definition_resolution": "supplied",
            "dex_entry": "classes2.dex",
            "method_descriptor": "Lchain/Base;->pick()I",
            "access_flags": 9,
        }
        assert (await navigate(raw, "declared_in_superclass", offset=1))["items"] == []
        source = await call(
            client, "apk_get_method_source", **key, method_descriptor=target["method_descriptor"]
        )
        assert (
            source["status"] == "ok" and source["method_descriptor"] == target["method_descriptor"]
        )
        after = await call(client, "apk_get_method_calls", **key, method_descriptor=caller)
        assert {k: v for k, v in after.items() if k != "query_cache"} == {
            k: v for k, v in body.items() if k != "query_cache"
        }

        own = await navigate("Lchain/Child;->own()V", "declared_in_owner")
        assert own["items"][0]["depth"] == 0 and own["items"][0]["dex_entry"] == "classes.dex"
        near = await navigate("Lchain/Child;->pick(I)I", "declared_in_superclass")
        assert near["items"][0]["method_descriptor"] == "Lchain/Middle;->pick(I)I"
        assert (await navigate("Lchain/Child;->pick()D", "superclass_not_supplied"))["items"] == []
        assert (await navigate("Lchain/Child;-><init>()V", "non_inheritable"))["items"] == []
        hidden = await navigate("Lchain/Child;->hidden()V", "restricted_declaration")
        assert hidden["blocked_access"] == "private" and hidden["items"] == []
        across_package = await navigate(
            "Loutside/Through;->packageLocal()V", "restricted_declaration"
        )
        assert across_package["blocked_access"] == "package_scope" and across_package["items"] == []
        local = await navigate("Lchain/Child;->packageLocal()V", "declared_in_superclass")
        assert local["items"][0]["access_flags"] == 8
        external = await navigate("Lchain/ExternalChild;->unknown()V", "superclass_not_supplied")
        assert external["blocked_type"] == "Loutside/Unknown;" and external["items"] == []
        assert (await navigate("Lchain/Interface;->unknown()V", "interface_out_of_scope"))[
            "items"
        ] == []
        assert (await navigate("Loutside/Unknown;->unknown()V", "owner_not_supplied"))[
            "items"
        ] == []
        cycle = await lookup("Lchain/CycleA;->unknown()V", declaration_view="superclass")
        assert cycle["status"] == "error" and cycle["code"] == "invalid_method_declaration_chain"
        assert not cycle.get("items")
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == digest


def test_superclass_navigation_opens_only_indexed_dex_members(
    settings, tmp_path, declaration_chain_dex, monkeypatch
):
    from droidasc_mcp import native_snapshot
    from droidasc_mcp.class_directory import ClassDirectory
    from droidasc_mcp.native_method_relationships import query_superclass_declaration

    bundle = tmp_path / "analysis.apk"
    with zipfile.ZipFile(bundle, "w") as archive:
        for name, dex in zip(("classes.dex", "classes2.dex"), declaration_chain_dex, strict=True):
            archive.writestr(name, dex.read_bytes())
        archive.writestr("classes3.dex", b"unrelated bytes never opened")
    directory = tmp_path / "owners.sqlite"
    with ClassDirectory(directory, budget=1024**2) as owners:
        owners.add(["Lchain/Child;"], "classes.dex")
        owners.add(["Lchain/Middle;", "Lchain/Base;"], "classes2.dex")
        owners.add(["Lunrelated/Other;"], "classes3.dex")

    opened = []
    query_dex = native_snapshot.query_dex

    def record(bundle, archive, member):
        opened.append(member.filename)
        return query_dex(bundle, archive, member)

    monkeypatch.setattr(native_snapshot, "query_dex", record)
    with ClassDirectory(directory) as owners:
        result = query_superclass_declaration(
            settings,
            bundle,
            owners,
            {
                "class_name": "Lchain/Child;",
                "method_descriptor": "Lchain/Child;->pick()I",
                "offset": 0,
                "limit": 1,
            },
        )
    assert [row["method_descriptor"] for row in result["items"]] == ["Lchain/Base;->pick()I"]
    assert opened == ["classes.dex", "classes2.dex"]


@pytest.mark.anyio
async def test_duplicate_superclass_definition_never_selects_a_target(
    settings, tmp_path, declaration_chain_dex
):
    from droidasc_mcp.server import build_server

    artifact = tmp_path / "duplicate.apk"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("classes.dex", declaration_chain_dex[0].read_bytes())
        archive.writestr("classes2.dex", declaration_chain_dex[1].read_bytes())
        archive.writestr("classes3.dex", declaration_chain_dex[1].read_bytes())
    async with Client(build_server(settings)) as client:
        opened = await call(
            client, "load_artifact", path=str(artifact), max_uncompressed_bytes=1024**2
        )
        key = {"analysis_id": opened["analysis_id"]}
        result = await call(
            client,
            "apk_get_method_relationships",
            **key,
            method_descriptor="Lchain/Child;->pick()I",
            declaration_view="superclass",
        )
        assert (
            result["status"] == "error"
            and result["code"] == "duplicate_class"
            and not result.get("items")
        )
        assert (await call(client, "close_artifact", **key))["closed"]
