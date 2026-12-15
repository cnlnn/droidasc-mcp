"""Page exact interface declaration candidates attached to a class operand."""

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
def class_interface_dex(tmp_path_factory):
    # The synthetic supplied Object ends the test chain without a host lookup.
    return assemble_smali(
        tmp_path_factory, ("class_interface_declaration", "interface_declaration_parents")
    )


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_class_interface_declaration_navigation(
    transport, request, tmp_path, monkeypatch, class_interface_dex
):
    apk = tmp_path / "class-interfaces.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        for name, path in zip(("classes.dex", "classes2.dex"), class_interface_dex, strict=True):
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
        assert mode["default"] == "relationships" and "class_interfaces" in mode["enum"]
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        assert opened["sha256"] == digest
        key = {"analysis_id": opened["analysis_id"]}
        schema = Draft202012Validator(tool.output_schema)

        async def relationship(method, **args):
            page = await call(client, tool.name, **key, method_descriptor=method, **args)
            schema.validate(page)
            return page

        async def lookup(method, status, completeness="complete", **args):
            page = await relationship(method, declaration_view="class_interfaces", **args)
            assert page["status"] == "ok" and page["artifact_sha256"] == digest
            assert page["method_descriptor"] == method and page["declaration_status"] == status
            assert page["runtime_target_resolution"] == "not_performed"
            assert page["declaration_view"] == "class_interfaces"
            assert page["interface_lookup"] == completeness
            return page

        raw = "Lclassiface/Child;->ping()I"
        calls = await call(
            client,
            "apk_get_method_calls",
            **key,
            method_descriptor="Lclassiface/Child;->call(Lclassiface/Child;)I",
        )
        [operand] = calls["items"]
        assert operand["callee"] == raw and operand["opcode"] == "invoke-virtual"
        assert operand["target_resolution"] == "not_defined_in_input"
        assert (await relationship(raw))["code"] == "method_not_found"
        assert (await relationship(raw, declaration_view="superclass"))[
            "declaration_status"
        ] == "not_found"
        assert (await relationship(raw, declaration_view="interfaces"))[
            "declaration_status"
        ] == "interface_owner_required"

        page = await lookup(raw, "declared_in_superinterface")
        assert page["declaration_count"] == page["total"] == 1
        assert page["unavailable_interface_count"] == page["unavailable_superclass_count"] == 0
        assert page["items"] == [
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
            method_descriptor=page["items"][0]["method_descriptor"],
        )
        assert source["status"] == "ok" and source["method_descriptor"] == "Liface/Root;->ping()I"

        both = "Lclassiface/Child;->both()V"
        superclass = await relationship(both, declaration_view="superclass")
        assert superclass["items"][0]["method_descriptor"] == "Lclassiface/Base;->both()V"
        first = await lookup(both, "multiple_interface_declarations", limit=1)
        second = await lookup(both, "multiple_interface_declarations", limit=1, offset=1)
        assert first["total"] == first["declaration_count"] == 2 and first["next_offset"] == 1
        assert second["next_offset"] is None
        assert [(r["method_descriptor"], r["depth"]) for r in first["items"] + second["items"]] == [
            ("Liface/Right;->both()V", 1),
            ("Liface/Left;->both()V", 2),
        ]
        incomplete = await lookup(
            "Lclassiface/Incomplete;->both()V",
            "interface_search_incomplete",
            completeness="incomplete",
            limit=2,
            offset=2,
        )
        assert incomplete["total"] == 4 and incomplete["declaration_count"] == 2
        assert (
            incomplete["unavailable_interface_count"]
            == incomplete["unavailable_superclass_count"]
            == 1
        )
        assert incomplete["items"] == [
            {
                "relation": "superclass_not_supplied",
                "definition_resolution": "external",
                "depth": 1,
                "type_descriptor": "Loutside/MissingBase;",
            },
            {
                "relation": "superinterface_not_supplied",
                "definition_resolution": "external",
                "depth": 1,
                "type_descriptor": "Loutside/MissingInterface;",
            },
        ]
        assert incomplete["next_offset"] is None
        for local in ("ping()J", "utility()V"):
            assert not (await lookup("Lclassiface/Child;->" + local, "not_found"))["items"]
        for method, status in (
            ("Lclassiface/Child;-><init>()V", "non_inheritable"),
            ("Liface/Root;->ping()I", "class_owner_required"),
            ("Loutside/Unprovided;->ping()I", "owner_not_supplied"),
        ):
            assert not (await lookup(method, status, completeness="not_performed"))["items"]
        for malformed in ("CycleA", "BadSuperClass", "BadInterface"):
            failed = await relationship(
                "Lclassiface/" + malformed + ";->ping()I", declaration_view="class_interfaces"
            )
            assert (
                failed["status"] == "error" and failed["code"] == "invalid_method_declaration_chain"
            )
            assert not failed.get("items")
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == digest


def test_class_interface_navigation_maps_only_selected_dex(
    settings, tmp_path, class_interface_dex, monkeypatch
):
    from droidasc_mcp import native_snapshot
    from droidasc_mcp.class_directory import ClassDirectory
    from droidasc_mcp.native_method_relationships import query_interface_declarations

    bundle = tmp_path / "indexed.apk"
    with zipfile.ZipFile(bundle, "w") as archive:
        for entry, dex in zip(("classes.dex", "classes2.dex"), class_interface_dex, strict=True):
            archive.writestr(entry, dex.read_bytes())
        archive.writestr("classes3.dex", b"unreadable unrelated DEX")
    directory = tmp_path / "owners.sqlite"
    with ClassDirectory(directory, budget=1024**2) as owners:
        owners.add(["Lclassiface/Child;", "Lclassiface/Base;", "Ljava/lang/Object;"], "classes.dex")
        owners.add(["Liface/Left;", "Liface/Right;", "Liface/Root;"], "classes2.dex")
        owners.add(["Lunrelated/Type;"], "classes3.dex")

    opened = set()
    query = native_snapshot.query_dex

    def record(bundle, archive, member):
        opened.add(member.filename)
        return query(bundle, archive, member)

    monkeypatch.setattr(native_snapshot, "query_dex", record)
    with ClassDirectory(directory) as owners:
        result = query_interface_declarations(
            settings,
            bundle,
            owners,
            {
                "class_name": "Lclassiface/Child;",
                "method_descriptor": "Lclassiface/Child;->ping()I",
                "declaration_view": "class_interfaces",
            },
        )
    assert result["status"] == "ok" and result["total"] == 1
    assert opened == {"classes.dex", "classes2.dex"}
