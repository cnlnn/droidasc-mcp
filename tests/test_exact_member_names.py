"""Exact declaration search follows ambiguous selectors without guessing overloads."""

import hashlib
import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_aab_proto_manifest import call
from test_integration import http_endpoint as http_endpoint


@pytest.fixture(scope="session")
def member_dex(tmp_path_factory):
    [dex] = assemble_smali(tmp_path_factory, ("exact_member_names",))
    return dex


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_exact_member_lookup_preserves_overloads_and_handoff(
    transport, request, tmp_path, member_dex, monkeypatch
):
    apk = tmp_path / "member-names.apk"
    with zipfile.ZipFile(apk, "w") as fixture:
        fixture.writestr("classes.dex", member_dex.read_bytes())
    original = hashlib.sha256(apk.read_bytes()).hexdigest()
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
        listed = {tool.name: tool for tool in (await client.list_tools()).tools}
        member_tool = listed["apk_search_members"]
        mode = member_tool.input_schema["properties"]["member_match"]
        assert mode["default"] == "name" and "exact_name" in mode["enum"]
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        assert opened["status"] == "ok" and opened["sha256"] == original
        analysis = {"analysis_id": opened["analysis_id"]}
        owner = "Lmembernames/Owner;"
        search = {"kind": "method", "query": "pick", "class_name": owner, **analysis}

        async def members(**params):
            result = await call(client, "apk_search_members", **{**search, **params})
            Draft202012Validator(member_tool.output_schema).validate(result)
            assert result["status"] == "ok" and result["artifact_sha256"] == original
            assert result["scope"] == "declarations_in_supplied_files"
            assert result["instruction_scan_complete"] is False
            return result

        default = await members()
        assert [r["name"] for r in default["items"]] == ["Pick", "pick", "pick", "pickExtra"]
        assert default["match_semantics"] == "case_insensitive_literal_substring_of_member_name"
        assert (await members(member_match="descriptor", query="pick(I)"))["total"] == 1
        assert (await members(member_match="exact_name"))["total"] == 3
        assert (await members(member_match="exact_name", query="PICK", case_sensitive=True))[
            "total"
        ] == 0
        all_classes = await members(member_match="exact_name", case_sensitive=True, class_name=None)
        assert [row["class_name"] for row in all_classes["items"]] == [
            "Lmembernames/Other;",
            owner,
            owner,
        ]
        field_search = {"kind": "field", "query": "value", "member_match": "exact_name"}
        assert [r["name"] for r in (await members(**field_search))["items"]] == [
            "Value",
            "value",
            "value",
        ]
        fields = await members(**field_search, case_sensitive=True)
        assert [r["descriptor"] for r in fields["items"]] == [
            owner + "->value:I",
            owner + "->value:Ljava/lang/String;",
        ]

        name = {"class_name": "membernames.Owner", "method_name": "pick", **analysis}
        exact_args = {
            **search,
            "member_match": "exact_name",
            "case_sensitive": True,
        }
        for tool in (
            "apk_get_method_source",
            "apk_disassemble_method",
            "apk_get_method_calls",
            "apk_find_method_references",
            "apk_get_call_graph",
        ):
            result = await call(client, tool, **name)
            Draft202012Validator(listed[tool].output_schema).validate(result)
            assert result["status"] == "error" and result["code"] == "ambiguous_method", result
            assert result["candidate_count"] == 2 and "method_descriptor" not in result
            assert result["candidate_lookup"] == {
                "tool": "apk_search_members",
                "arguments": {**exact_args, "dex_entry": "classes.dex"},
            }

        first = await members(**exact_args, limit=1)
        assert first["total"] == 2 and first["next_offset"] == 1
        assert first["match_semantics"] == "case_sensitive_literal_equality_of_member_name"
        second = await members(**exact_args, offset=first["next_offset"], limit=1)
        assert not second["has_more"] and second["next_offset"] is None
        rows = first["items"] + second["items"]
        assert [r["descriptor"] for r in rows] == [owner + "->pick()I", owner + "->pick(I)I"]
        for row in rows:
            assert row["dex_entry"] == "classes.dex" and row["name"] == "pick"
            selected = await call(
                client, "apk_get_method_source", **analysis, method_descriptor=row["descriptor"]
            )
            assert selected["status"] == "ok" and selected["method_descriptor"] == row["descriptor"]
            assert "candidate_lookup" not in selected

        legacy = await call(
            client,
            "asc_query_dex_session",
            session_id=opened["analysis_id"],
            operation="search_members",
            class_name=owner,
            kind="method",
            value="pick",
            case_sensitive=True,
            member_match="exact_name",
        )
        assert legacy["items"] == rows
        for row in rows:
            inverse = await call(
                client,
                "apk_find_method_references",
                **analysis,
                method_descriptor=row["descriptor"],
            )
            assert inverse["total"] == 0  # Declarations do not require any invoke sites.
        none = await call(client, "apk_get_method_source", **{**name, "method_name": "missing"})
        assert none["code"] == "method_not_found" and "candidate_lookup" not in none
        assert (await call(client, "close_artifact", **analysis))["closed"]
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_named_method_candidates_stay_in_owning_dex(
    tmp_path_factory, tmp_path, member_dex, settings
):
    from droidasc_mcp.server import build_server

    [shadow] = assemble_smali(tmp_path_factory, ("exact_member_names_shadow",))
    apk = tmp_path / "duplicates.apk"
    with zipfile.ZipFile(apk, "w") as fixture:
        fixture.writestr("classes.dex", member_dex.read_bytes())
        fixture.writestr("classes2.dex", shadow.read_bytes())
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(apk), max_uncompressed_bytes=1024**2)
        assert opened["status"] == "ok", opened
        analysis = {"analysis_id": opened["analysis_id"]}
        selection = {"class_name": "membernames.Owner", "method_name": "pick"}
        duplicate = await call(client, "apk_get_method_source", **selection, **analysis)
        assert duplicate["code"] == "duplicate_class" and "candidate_lookup" not in duplicate
        left = await call(client, "apk_open_dex_entry", path="classes.dex", **analysis)
        right = await call(client, "apk_open_dex_entry", path="classes2.dex", **analysis)
        assert left["dex_origin"]["entry_path"] == "classes.dex"
        assert right["dex_origin"]["entry_path"] == "classes2.dex"
        result = await call(
            client, "apk_get_method_source", analysis_id=left["analysis_id"], **selection
        )
        assert result["code"] == "ambiguous_method" and result["candidate_count"] == 2
        lookup = result["candidate_lookup"]
        assert lookup["arguments"]["dex_entry"] == result["dex_entry"] == "classes.dex"
        args = lookup["arguments"]
        selected = await call(client, lookup["tool"], **args)
        assert selected["total"] == 2
        assert {item["dex_entry"] for item in selected["items"]} == {"classes.dex"}
        assert {"Lmembernames/Owner;->pick()I", "Lmembernames/Owner;->pick(I)I"} == {
            item["descriptor"] for item in selected["items"]
        }
        other = await call(
            client,
            lookup["tool"],
            **{**args, "analysis_id": right["analysis_id"], "dex_entry": None},
        )
        assert other["dex_origin"] == right["dex_origin"]
        assert [item["descriptor"] for item in other["items"]] == ["Lmembernames/Owner;->pick(J)V"]
        missing = await call(client, lookup["tool"], **{**args, "dex_entry": "classes3.dex"})
        assert missing["status"] == "error" and missing["code"] == "dex_entry_not_found"
        for child in (left, right):
            assert (await call(client, "close_artifact", analysis_id=child["analysis_id"]))[
                "closed"
            ]
        assert (await call(client, "close_artifact", **analysis))["closed"]
