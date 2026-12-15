"""Reverse sites for a supplied declaration without changing raw operands."""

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
def declaration_callers_dex(tmp_path_factory):
    return assemble_smali(tmp_path_factory, ("declaration_callers", "declaration_caller_targets"))


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_declaration_callers_keep_physical_operand_evidence(
    transport, request, tmp_path, monkeypatch, declaration_callers_dex
):
    apk = tmp_path / "declaration-callers.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        for entry, dex in zip(
            ("classes.dex", "classes2.dex"), declaration_callers_dex, strict=True
        ):
            archive.writestr(entry, dex.read_bytes())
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
        name = "apk_find_method_references"
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == name)
        assert tool.input_schema["properties"]["reference_view"]["default"] == "operand"
        schema = Draft202012Validator(tool.output_schema)
        handle = await call(client, "load_artifact", path=str(apk))
        key = {"analysis_id": handle["analysis_id"]}
        assert handle["sha256"] == digest
        view = {"reference_view": "declaration_candidates"}
        target = "Lcalls/Anchor;->ping()I"

        async def refs(method=target, **kwargs):
            result = await call(client, name, **key, method_descriptor=method, **kwargs)
            schema.validate(result)
            return result

        baseline = await refs()
        assert baseline["total"] == 1 and "reference_view" not in baseline
        assert (await refs(reference_view="operand"))["items"] == baseline["items"]
        page = await refs(**view, limit=2)
        assert page["reference_view"] == "declaration_candidates"
        assert page["declaration_dex_entry"] == "classes2.dex"
        assert page["runtime_target_resolution"] == "not_performed"
        assert page["total"] == 4 and page["next_offset"] == 2
        second = await refs(**view, limit=2, offset=page["next_offset"])
        assert second["next_offset"] is None
        rows = page["items"] + second["items"]
        expected = [
            (target, "invoke-interface", 0, "direct_operand", 0),
            ("Lcalls/Leaf;->ping()I", "invoke-virtual", 3, "supplied_superinterface_candidate", 1),
            (
                "Lcalls/ChildIface;->ping()I",
                "invoke-interface",
                6,
                "supplied_superinterface_candidate",
                1,
            ),
            (
                "Lcalls/Partial;->ping()I",
                "invoke-virtual",
                0,
                "supplied_superinterface_candidate",
                1,
            ),
        ]
        assert [
            (
                r["callee"],
                r["opcode"],
                r["instruction_offset"],
                r["declaration_relation"],
                r["declaration_depth"],
            )
            for r in rows
        ] == expected
        assert all(
            r["dex_entry"] == "classes.dex" and r["offset_unit"] == "code_units_from_method_start"
            for r in rows
        )
        assert [r["target_resolution"] for r in rows] == ["defined_in_input"] + [
            "not_defined_in_input"
        ] * 3
        assert {k: rows[0][k] for k in baseline["items"][0]} == baseline["items"][0]

        grouped = await refs(**view, reference_format="grouped", limit=1)
        assert grouped["next_cursor"] and grouped["returned_sites"] == 3
        grouped_next = await refs(
            **view, reference_format="grouped", limit=1, cursor=grouped["next_cursor"]
        )
        assert grouped_next["next_cursor"] is None and grouped_next["returned_sites"] == 1
        flattened = [
            {
                "caller": group["caller"],
                "dex_entry": group["dex_entry"],
                "offset_unit": group["offset_unit"],
                "callee": group["matches"][evidence["target_index"]],
                **{k: v for k, v in evidence.items() if k != "target_index"},
            }
            for group in grouped["groups"] + grouped_next["groups"]
            for evidence in group["evidence"]
        ]
        assert flattened == rows

        other_branch = await refs("Lcalls/Alternate;->ping()I", **view)
        [candidate] = other_branch["items"]
        assert (
            candidate["callee"] == rows[1]["callee"]
            and candidate["declaration_relation"] != "direct_operand"
        )
        overloaded = await refs("Lcalls/Anchor;->ping(I)I", **view)
        assert [r["callee"] for r in overloaded["items"]] == ["Lcalls/Leaf;->ping(I)I"]
        superclass = await refs("Lcalls/ClassBase;->pong()V", **view)
        [candidate] = superclass["items"]
        assert candidate["callee"] == "Lcalls/Leaf;->pong()V"
        assert candidate["declaration_relation"] == "supplied_superclass_candidate"
        overridden = await refs("Lcalls/Override;->ping()I", **view)
        assert [(r["callee"], r["declaration_relation"]) for r in overridden["items"]] == [
            ("Lcalls/Override;->ping()I", "direct_operand"),
            ("Lcalls/BelowOverride;->ping()I", "supplied_superclass_candidate"),
        ]
        assert not (await refs("Lcalls/ClassBase;->utility()V", **view))["items"]
        assert (await refs("Lcalls/Leaf;->ping()I", **view))[
            "code"
        ] == "method_declaration_not_supplied"
        rejected = await call(
            client, name, **key, **view, class_name="Lcalls/Anchor;", method_name="ping"
        )
        assert rejected["status"] == "error" and rejected["code"] == "invalid_query"
        assert "one full method_descriptor" in rejected["message"]
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == digest
