"""Large DEX response metadata is budgeted without dropping input provenance."""

import hashlib
import json
import os
import sys
import zipfile
from contextlib import closing
from dataclasses import replace

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_large_multidex import dex_entries

from droidasc_mcp.service import DroidAscService

SOURCES_URI = "droidasc://session/{session_id}/sources{?offset,limit}"
LAST_CLASS = "Loracle/Scale1024;"
LAST_METHOD = LAST_CLASS + "->hello()Ljava/lang/String;"


def make_apk(path, count):
    names = [f"Scale{number:04d}" for number in range(1, count + 1)]
    entries = dex_entries(names, standard=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in entries.items():
            archive.writestr(zipfile.ZipInfo(name), data)
    return {name: (hashlib.sha256(data).hexdigest(), len(data)) for name, data in entries.items()}


def test_source_resource_budget_advances_by_complete_emitted_rows(settings):
    from droidasc_mcp.dex_provenance import dex_sources_page

    rows = [
        {
            "path": "artifact/" + "x" * 150,
            "dex_entry": f"classes{number}.dex",
            "sha256": f"{number:064x}",
            "size_bytes": 448,
        }
        for number in range(1, 6)
    ]
    info = {"input_id": "f" * 64, "sources": rows}
    bounded = replace(settings, max_output_bytes=680)
    offset, output = 0, []
    while True:
        page = dex_sources_page(info, bounded, offset=offset, limit=len(rows))
        assert page["status"] == "ok" and page["input_id"] == info["input_id"]
        assert 0 < len(page["items"]) < len(rows)
        assert len(json.dumps(page).encode()) + 1 <= bounded.max_output_bytes
        output.extend(page["items"])
        if not page["has_more"]:
            assert page["next_offset"] is None
            break
        assert page["page_limited_by"] == "response_bytes"
        assert page["next_offset"] == offset + len(page["items"])
        offset = page["next_offset"]
    assert output == rows


def check_inventory(result, count):
    assert result["status"] == "ok", (result.get("code"), result.get("message"))
    assert "sources" not in result
    inventory = result["source_inventory"]
    assert inventory == {
        "total": count,
        "input_id": result["input_id"],
        "resource_template": SOURCES_URI,
    }
    return inventory["input_id"]


def test_large_source_inventory_can_reconstruct_all_default_query_provenance(settings, tmp_path):
    path = tmp_path / "large.apk"
    expected = make_apk(path, 1024)
    original_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    small = tmp_path / "small.apk"
    expected_small = make_apk(small, 3)

    with closing(DroidAscService(settings)) as svc:
        handle = svc.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        assert handle["status"] == "ok" and handle["sha256"] == original_digest
        key = handle["analysis_id"]
        tail = svc.query_dex_session(key, operation="list_classes", offset=1000, limit=100)
        input_id = check_inventory(tail, 1024)
        assert (tail["total"], len(tail["items"]), tail["next_offset"]) == (1024, 24, None)
        assert tail["items"][-1]["class_name"] == LAST_CLASS

        outline = svc.query_dex_session(
            key, operation="get_class_outline", class_name=LAST_CLASS, offset=0, limit=100
        )
        assert check_inventory(outline, 1024) == input_id
        assert outline["class_name"] == LAST_CLASS

        refs = svc.query_dex_session(
            key, operation="find_string_refs", value="value-Scale1024", offset=0, limit=100
        )
        assert check_inventory(refs, 1024) == input_id
        assert refs["total"] == 1
        [match] = refs["items"]
        assert match["caller"] == LAST_METHOD
        assert (match["opcode"], match["instruction_offset"]) == ("const-string", 0)

        all_items, offset = [], 0
        while True:
            page = svc.list_dex_sources(key, offset=offset, limit=100)
            assert page["status"] == "ok" and page["input_id"] == input_id
            assert (page["total"], page["offset"], page["limit"]) == (1024, offset, 100)
            assert 0 < len(page["items"]) <= page["limit"]
            all_items.extend(page["items"])
            if not page["has_more"]:
                assert page["next_offset"] is None
                break
            assert page["next_offset"] == offset + len(page["items"]) < page["total"]
            offset = page["next_offset"]
        assert len(all_items) == len(expected)
        assert all(item["path"] == str(path) and item["dex_version"] == "035" for item in all_items)
        assert {
            item["container_entry"]: (item["sha256"], item["size_bytes"]) for item in all_items
        } == (expected)
        origins = {item["dex_entry"]: item["container_entry"] for item in all_items}
        assert len(origins) == len(expected)
        assert (
            origins[tail["items"][-1]["dex_entry"]]
            == origins[match["dex_entry"]]
            == "classes1024.dex"
        )
        assert svc.list_dex_sources(key, offset=1023, limit=100)["items"] == all_items[-1:]
        beyond = svc.list_dex_sources(key, offset=1025, limit=100)
        assert beyond["status"] == "ok" and beyond["input_id"] == input_id
        assert beyond["items"] == [] and not beyond["has_more"] and beyond["next_offset"] is None

        small_key = svc.load_artifact(str(small), max_uncompressed_bytes=1024**2)["analysis_id"]
        difference = svc.diff_dex_sessions(
            key, small_key, kind="method", change="removed", offset=1020, limit=100
        )
        assert difference["status"] == "ok", difference
        assert "old_sources" not in difference and "new_source_inventory" not in difference
        assert difference["old_source_inventory"] == tail["source_inventory"]
        assert difference["old_input_id"] == input_id != difference["new_input_id"]
        assert {
            row["container_entry"]: (row["sha256"], row["size_bytes"])
            for row in difference["new_sources"]
        } == expected_small
        assert difference["total"] == 1021
        [removal] = difference["items"]
        assert (removal["descriptor"], removal["change"]) == (LAST_METHOD, "removed")
        assert origins[removal["old_dex_entry"]] == "classes1024.dex"
        assert svc.close_artifact(small_key)["closed"]

        assert svc.close_artifact(key)["closed"]
        closed = svc.list_dex_sources(key)
        assert (closed["status"], closed["code"]) == ("error", "session_not_found")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == original_digest


def test_large_split_open_keeps_count_and_paged_provenance_after_parent_closes(settings, tmp_path):
    base = tmp_path / "base.apk"
    expected = make_apk(base, 1024)
    split_digest = hashlib.sha256(base.read_bytes()).hexdigest()
    outer = tmp_path / "large.apks"
    split_path = "splits/base.apk"
    with zipfile.ZipFile(outer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.write(base, split_path)

    with closing(DroidAscService(settings)) as svc:
        parent = svc.load_artifact(str(outer), max_uncompressed_bytes=2 * 1024**2)
        assert parent["status"] == "ok", parent
        split = svc.open_split_set(parent["analysis_id"], [split_path])
        input_id = check_inventory(split, 1024)
        assert split["dex_count"] == 1024 and split["selected_splits"] == [split_path]
        assert split["artifact_sha256"] == parent["sha256"]
        assert svc.close_artifact(parent["analysis_id"])["closed"]

        key = split["analysis_id"]
        result = svc.query_dex_session(
            key, operation="find_string_refs", value="value-Scale1024", offset=0, limit=100
        )
        assert check_inventory(result, 1024) == input_id
        [hit] = result["items"]
        assert hit["caller"] == LAST_METHOD
        offset, seen = 0, {}
        while offset is not None:
            page = svc.list_dex_sources(key, offset=offset, limit=100)
            assert page["status"] == "ok" and page["input_id"] == input_id
            for row in page["items"]:
                name = row["split_dex_entry"]
                assert row["split_entry"] == split_path and row["split_apk_sha256"] == split_digest
                assert row["container_entry"] == f"{split_path}!/{name}"
                assert row["dex_entry"] not in seen
                assert (row["sha256"], row["size_bytes"]) == expected[name]
                seen[row["dex_entry"]] = name
            offset = page["next_offset"]
        assert len(seen) == len(expected) and set(seen.values()) == expected.keys()
        assert seen[hit["dex_entry"]] == "classes1024.dex"


@pytest.mark.anyio
async def test_source_inventory_resource_and_inline_compatibility_over_stdio(tmp_path):
    small = tmp_path / "small.apk"
    expected_small = make_apk(small, 3)
    large = tmp_path / "large.apk"
    expected_large = make_apk(large, 1024)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env={
            **os.environ,
            "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
            "DROIDASC_MCP_TOOL_PROFILE": "artifact",
            "DROIDASC_MCP_JAVA": "java-must-not-run",
        },
    )

    async with Client(params) as client:

        async def call(tool, **arguments):
            reply = await client.call_tool(tool, arguments)
            assert not reply.is_error and reply.structured_content, reply
            return reply.structured_content

        async def resource(key, *, offset=0, limit=100):
            uri = f"droidasc://session/{key}/sources?offset={offset}&limit={limit}"
            [content] = (await client.read_resource(uri)).contents
            assert content.mime_type == "application/json"
            return json.loads(content.text)

        templates = {
            item.uri_template: item.mime_type
            for item in (await client.list_resource_templates()).resource_templates
        }
        assert templates[SOURCES_URI] == "application/json"

        small_key = (await call("load_artifact", path=str(small)))["analysis_id"]
        legacy_shape = await call("apk_list_classes", analysis_id=small_key)
        assert legacy_shape["status"] == "ok" and legacy_shape["total"] == 3
        assert "source_inventory" not in legacy_shape
        assert {
            row["container_entry"]: (row["sha256"], row["size_bytes"])
            for row in legacy_shape["sources"]
        } == expected_small
        assert len(legacy_shape["sources"]) == len(expected_small)
        direct_small = await resource(small_key)
        assert direct_small["input_id"] == legacy_shape["input_id"]
        assert direct_small["items"] == legacy_shape["sources"]
        assert (await call("close_artifact", analysis_id=small_key))["closed"]

        large_key = (await call("load_artifact", path=str(large)))["analysis_id"]
        classes = await call("apk_list_classes", analysis_id=large_key, offset=1000, limit=100)
        input_id = check_inventory(classes, 1024)
        assert classes["items"][-1]["class_name"] == LAST_CLASS
        reference = await call(
            "apk_find_string_references", analysis_id=large_key, value="value-Scale1024"
        )
        assert check_inventory(reference, 1024) == input_id
        assert reference["total"] == 1 and reference["items"][0]["caller"] == LAST_METHOD
        end = await resource(large_key, offset=1000)
        assert (end["total"], end["offset"], end["input_id"]) == (1024, 1000, input_id)
        assert len(end["items"]) == 24 and end["next_offset"] is None
        assert all(
            (row["sha256"], row["size_bytes"]) == expected_large[row["container_entry"]]
            for row in end["items"]
        )
        assert (await call("close_artifact", analysis_id=large_key))["closed"]
        assert (await resource(large_key))["code"] == "session_not_found"
