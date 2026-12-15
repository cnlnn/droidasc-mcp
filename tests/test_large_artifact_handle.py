"""Large ZIP inventories retain a small open reply and exact member pages."""

import hashlib
import json
import os
import sys
import zipfile

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_dex import empty_dex


@pytest.mark.anyio
@pytest.mark.parametrize("max_output_bytes", [None, 4096], ids=["default", "small-page-budget"])
async def test_large_artifact_has_compact_handle_and_paged_dex_origins_over_stdio(
    tmp_path, max_output_bytes
):
    path = tmp_path / "large-archive.apk"
    count = 16_384
    names = ["classes.dex", *(f"classes{index}.dex" for index in range(2, count + 1))]
    data = empty_dex()
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in names:
            archive.writestr(zipfile.ZipInfo(name), data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    env = {
        **os.environ,
        "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
        "DROIDASC_MCP_TOOL_PROFILE": "artifact",
    }
    if max_output_bytes is not None:
        env["DROIDASC_MCP_MAX_OUTPUT_BYTES"] = str(max_output_bytes)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env=env,
    )
    async with Client(params) as client:

        async def call(tool, **arguments):
            reply = await client.call_tool(tool, arguments)
            assert not reply.is_error and reply.structured_content, reply
            return reply.structured_content

        opened = await call("load_artifact", path=str(path), max_uncompressed_bytes=2 * 1024**2)
        assert opened["status"] == "ok", opened
        assert (opened["dex_count"], opened["entry_count"]) == (count, count)
        assert opened["sha256"] == digest and opened["size_bytes"] == path.stat().st_size
        assert opened["artifact_type"] == "apk" and "dex" in opened["capabilities"]
        assert len(json.dumps(opened).encode()) < 1024
        key = {"analysis_id": opened["analysis_id"]}

        offset = count - 4
        observed = []
        summary_rows = []
        summary_head = await call("apk_get_summary", **key)
        assert summary_head["status"] == "ok", summary_head
        assert summary_head["summary"]["entry_count"] == count
        assert summary_head["dex_count"] == count and "dex_entries" not in summary_head
        if max_output_bytes is not None:
            assert summary_head["page_limited_by"] == "response_bytes"
            assert 0 < summary_head["next_offset"] == len(summary_head["items"]) < 100
            next_page = await call("apk_get_summary", offset=summary_head["next_offset"], **key)
            names_order = sorted(names)
            assert [row["path"] for row in next_page["items"]] == names_order[
                next_page["offset"] : next_page["next_offset"]
            ]
        for start, next_start in ((offset, offset + 2), (offset + 2, None)):
            page = await call("apk_list_entries", kind="dex", offset=start, limit=2, **key)
            assert page["status"] == "ok", page
            assert (page["total"], page["offset"], page["next_offset"]) == (
                count,
                start,
                next_start,
            )
            assert page["has_more"] is (next_start is not None)
            assert page["artifact_sha256"] == digest
            observed.extend(page["items"])
            summary = await call("apk_get_summary", offset=start, limit=2, **key)
            assert summary["status"] == "ok" and summary["dex_count"] == count, summary
            assert summary["next_offset"] == next_start and summary["artifact_sha256"] == digest
            assert "dex_entries" not in summary
            summary_rows.extend(summary["items"])
        expected = sorted(names)[offset:]
        assert [row["path"] for row in observed] == expected
        assert [row["path"] for row in summary_rows if row["kind"] == "dex"] == expected
        with zipfile.ZipFile(path) as original:
            assert [
                (row["kind"], row["size_bytes"], row["compressed_size_bytes"]) for row in observed
            ] == [
                ("dex", original.getinfo(name).file_size, original.getinfo(name).compress_size)
                for name in expected
            ]

        assert (await call("close_artifact", **key))["closed"]
        assert (await call("apk_list_entries", kind="dex", **key))["code"] == "session_not_found"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
