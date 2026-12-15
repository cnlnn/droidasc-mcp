"""Class xrefs can opt in to array roots without changing the raw descriptors."""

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
def array_component_dex(tmp_path_factory):
    [path] = assemble_smali(tmp_path_factory, ("type_array_components",))
    return path


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_array_components_keep_original_type_xref_and_paging(
    transport, request, tmp_path, monkeypatch, array_component_dex
):
    apk = tmp_path / "arrays.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("classes.dex", array_component_dex.read_bytes())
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
        name = "apk_find_type_references"
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == name)
        assert tool.input_schema["properties"]["type_array_scope"]["default"] == "exact"
        schema = Draft202012Validator(tool.output_schema)
        handle = await call(client, "load_artifact", path=str(apk))
        key = {"analysis_id": handle["analysis_id"]}
        assert handle["sha256"] == digest
        element = "Larrays/Element;"
        scope = {"type_array_scope": "include_components"}

        async def refs(descriptor=element, **args):
            page = await call(client, name, **key, type_descriptor=descriptor, **args)
            schema.validate(page)
            return page

        exact = await refs()
        assert exact["status"] == "ok" and exact["total"] == 1
        assert "array_component_expansion" in exact["limitations"]
        assert "array_dimensions" not in exact["items"][0]
        assert (await refs(type_array_scope="exact"))["items"] == exact["items"]
        raw = {}
        for depth in range(4):
            requested = "[" * depth + element
            raw[depth] = (await refs(requested))["items"]
        assert [len(raw[i]) for i in range(4)] == [1, 2, 4, 1]
        page = await refs(**scope, limit=2)
        assert page["type_array_scope"] == "include_components"
        assert page["reference_semantics"] == "exact_type_or_array_root_component"
        assert "array_component_expansion" not in page["limitations"]
        assert page["index"]["reused"] is True
        rows = page["items"].copy()
        while page["next_offset"] is not None:
            assert page["next_offset"] == len(rows)
            page = await refs(**scope, limit=2, offset=page["next_offset"])
            assert page["total"] == 8
            rows += page["items"]
        assert len(rows) == 8
        for depth in range(4):
            assert [
                {k: v for k, v in row.items() if k != "array_dimensions"}
                for row in rows
                if row["array_dimensions"] == depth
            ] == raw[depth]
        assert {r["relation"] for r in rows} == {"declaration", "annotation", "instruction"}
        for relation in ("declaration", "annotation", "instruction"):
            page = await refs(**scope, type_relation=relation)
            assert page["items"] == [row for row in rows if row["relation"] == relation]
        instruction = await refs(**scope, type_relation="instruction")
        [site] = instruction["items"]
        assert site["detail"] == "new-array" and site["instruction_offset"] == 0
        assert site["type_descriptor"] == "[[" + element
        assert site["offset_unit"] == "code_units_from_method_start"
        assert site["target_resolution"] == "not_defined_in_input"
        assert site["target_dex_entry"] is None
        group = await call(
            client,
            "apk_find_type_instructions",
            **key,
            type_name="[[" + element,
            type_match="exact",
            reference_format="grouped",
        )
        assert group["returned_sites"] == 1 and group["next_cursor"] is None
        [found] = group["groups"]
        assert found["matches"] == ["[[" + element]
        assert found["evidence"][0]["instruction_offset"] == site["instruction_offset"]
        for descriptor, extra in (
            ("[[" + element, {}),
            ("I", {}),
            (element, {"type_relation": "operand"}),
        ):
            failed = await refs(descriptor, **scope, **extra)
            assert failed["status"] == "error" and failed["code"] == "invalid_query"
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == digest
