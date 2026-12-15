import hashlib
import struct
import zipfile

import pytest
from mcp import Client
from test_aab_proto_manifest import call, embedded
from test_aab_resource_ids import record, scalar
from test_apk_resource_ids import package, pool, res_type, table
from test_archive_resource_budget import make_archive, request_for, worker_page
from test_compound_resource_values import array_item, compound, proto_table, string

from droidasc_mcp.server import build_server

TOOL = "apk_get_resource_value_page"
ID = "0x7f010000"


def arsc_fixture(members, *, localized=False, utf8=True):
    maps = [(0x01000001 + i, 3, i) for i in range(len(members))]
    chunks = [res_type(1, {0: (0, ("map", 0, maps))})]
    if localized:
        fr = struct.pack("<I4x2s2x", 12, b"fr")
        chunks.append(res_type(1, {0: (0, ("map", 0, maps[:2]))}, configuration=fr))
    return table(
        package("example", 127, ["array"], ["labels"], chunks), values=pool(members, utf8=utf8)
    )


def proto_fixture(members):
    record_value = compound(4, b"".join(array_item(string(item)) for item in members))
    # Two declarations can share the same exact configuration encoding.
    entry = record(0, "labels") + record_value + compound(4, array_item(string("second")))
    title = record(1, "single") + embedded(6, embedded(2, embedded(4, string("scalar"))))
    return proto_table(record(1, "array", entry, title))


@pytest.mark.anyio
async def test_page_follows_members_then_each_declaration_even_duplicate_configuration(
    tmp_path, settings
):
    path = tmp_path / "shapes.aab"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("base/resources.pb", proto_fixture(["first", "repeat", "repeat"]))
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=4096)
        key = {"analysis_id": opened["analysis_id"], "module": "base"}
        aggregate = await call(
            client, "apk_lookup_resource_ids", **key, resource_ids=[ID], include_values=True
        )
        values = aggregate["items"][0]["values"]
        assert (
            len(values) == 2
            and values[0]["configuration_index"] == values[1]["configuration_index"] == 0
        )
        selector = aggregate["items"][0]["symbol_name"]
        first = await client.call_tool(
            TOOL, {**key, "resource": selector, "member_limit": 2, "structured_only": True}
        )
        assert not first.is_error and not first.content
        assert first.structured_content["items"][0]["resource_id"] == ID
        one = first.structured_content["value_page"]
        assert one["next_member_offset"] == 2 and one["next_value_offset"] is None
        assert one["total_members"] == 3 and one["total_values"] == 2
        assert one["configuration"] == aggregate["items"][0]["configurations"][0]
        two = (
            await call(
                client,
                TOOL,
                **key,
                resource=ID,
                member_offset=one["next_member_offset"],
                member_limit=2,
            )
        )["value_page"]
        assert two["next_member_offset"] is None and two["next_value_offset"] == 1
        assert one["value"]["members"] + two["value"]["members"] == values[0]["members"]
        three = (
            await call(client, TOOL, **key, resource=ID, value_offset=two["next_value_offset"])
        )["value_page"]
        assert three["next_value_offset"] is None and three["value"] == values[1]
        assert three["configuration"] == one["configuration"]
        tail = await call(client, TOOL, **key, resource=ID, value_offset=2)
        assert tail["value_page"] == {
            "value_offset": 2,
            "total_values": 2,
            "next_value_offset": None,
        }
        scalar = await call(client, TOOL, **key, resource="0x7f010001")
        assert scalar["value_page"]["value"]["value"] == "scalar"
        assert "next_member_offset" not in scalar["value_page"]
        invalid = await call(client, TOOL, **key, resource="0x7f010001", member_offset=1)
        assert invalid["code"] == "invalid_query"
        missing = await call(client, TOOL, **key, resource="0x7f010003")
        assert missing["items"][0]["status"] == "not_applicable" and "value_page" not in missing
        await call(client, "close_artifact", analysis_id=opened["analysis_id"])


@pytest.mark.parametrize("format", ["apk", "aab"])
def test_worker_retains_complete_original_members_through_adaptive_pages(
    tmp_path, monkeypatch, capsysbinary, format
):
    values = [f"sample-{i:03}-" + "\u2603" * 36 for i in range(20)]
    if format == "apk":
        raw = arsc_fixture(values, localized=True)
        entry = "resources.arsc"
    else:
        raw = proto_fixture(values)
        entry = "base/resources.pb"
    path = make_archive(tmp_path, raw, entry, suffix=format)
    request = request_for(
        path,
        cap=2500,
        operation="resource_value_page",
        resource_table_budget=len(raw),
        resource_ids=[ID],
        value_offset=0,
        member_offset=0,
        limit=20,
    )
    observed, pages = [], 0
    while True:
        reply, length = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert reply["status"] == "ok", reply
        assert reply["table_sha256"] == hashlib.sha256(raw).hexdigest() and reply["crc_verified"]
        page = reply["value_page"]
        assert page["total_members"] == len(values) and page["total_values"] == 2
        assert (
            page["value"]["configuration_index"] == 0 and page["configuration"]["qualifiers"] == {}
        )
        observed += [
            (member["index"], member["value"]["value"]) for member in page["value"]["members"]
        ]
        pages += 1
        if page["next_member_offset"] is None:
            assert page["next_value_offset"] == 1
            break
        assert page["next_member_offset"] == len(observed) and page["next_value_offset"] is None
        assert page["page_limited_by"] == "response_bytes" and length <= 2500
        request["query"]["member_offset"] = page["next_member_offset"]
    assert observed == list(enumerate(values)) and pages > 1
    request["query"].update(value_offset=page["next_value_offset"], member_offset=0)
    reply, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    page = reply["value_page"]
    assert page["configuration"]["qualifiers"] == ({"locale": "fr"} if format == "apk" else {})
    assert page["value"]["configuration_index"] == (1 if format == "apk" else 0)
    assert page["next_member_offset"] is None and page["next_value_offset"] is None


def test_oversize_member_keeps_prior_prefix_and_never_advances_over_unread_content(
    tmp_path, monkeypatch, capsysbinary
):
    raw = proto_fixture(["small", "x" * 16000, "last"])
    path = make_archive(tmp_path, raw, "base/resources.pb", suffix="aab")
    request = request_for(
        path,
        cap=2200,
        operation="resource_value_page",
        resource_table_budget=len(raw),
        resource_ids=[ID],
        value_offset=0,
        member_offset=0,
        limit=20,
    )
    first, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert first["value_page"]["next_member_offset"] == 1
    assert [item["value"]["value"] for item in first["value_page"]["value"]["members"]] == ["small"]
    request["query"]["member_offset"] = first["value_page"]["next_member_offset"]
    blocked, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert blocked["code"] == "response_limit" and "value_page" not in blocked
    assert "value_part=text" in blocked["message"]


@pytest.mark.parametrize("format", ["apk", "aab"])
def test_text_parts_round_trip_unicode_and_only_then_continue_members(
    tmp_path, monkeypatch, capsysbinary, format
):
    long_text = "start\0\n" + '\u2603\U0001f642"\\' * 512 + "end"
    values = ["before", long_text, "after"]
    if format == "apk":
        entry, raw = "resources.arsc", arsc_fixture(values, utf8=False)
    else:
        entry, raw = "base/resources.pb", proto_fixture(values)
    path = make_archive(tmp_path, raw, entry, suffix=format)
    request = request_for(
        path,
        cap=2550,
        operation="resource_value_page",
        resource_table_budget=len(raw),
        resource_ids=[ID],
        value_offset=0,
        member_offset=1,
        limit=20,
        value_part="text",
        part_offset=0,
    )
    seen, offset = [], 0
    while True:
        reply, wire = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert reply["status"] == "ok", reply
        assert reply["table_sha256"] == hashlib.sha256(raw).hexdigest() and reply["crc_verified"]
        page = reply["value_page"]
        (one,) = page["value"]["members"]
        assert (one["index"], one["value"]) == (1, {"kind": "string"})
        part = page["part_page"]
        assert part["unit"] == "code_points" and part["offset"] == offset and part["count"] > 0
        assert part["count"] == len(part["text"]) and part["total"] == len(long_text)
        assert part["text_sha256"] == hashlib.sha256(long_text.encode()).hexdigest()
        assert part["text_utf16_units"] == len(long_text.encode("utf-16-le")) // 2
        seen.append(part["text"])
        offset += part["count"]
        if part["next_offset"] is None:
            assert page["next_member_offset"] == 2 and page["next_value_offset"] is None
            break
        assert part["next_offset"] == offset and page["next_member_offset"] is None
        assert page["page_limited_by"] == "response_bytes" and wire <= 2550
        request["query"]["part_offset"] = offset
    assert "".join(seen) == long_text and len(seen) > 1
    request["query"].update(part_offset=0, value_part=None, member_offset=2)
    tail, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert tail["value_page"]["value"]["members"][0]["value"]["value"] == "after"


def test_styled_span_pages_preserve_overlaps_and_utf16_coordinates(
    tmp_path, monkeypatch, capsysbinary
):
    text = "\u2603\U0001f642Z" * 1200
    spans = [(f"tag-{i:02d}" + "\u2603" * 28, i, i + 10) for i in range(40)]
    styled = embedded(1, text) + b"".join(
        embedded(2, embedded(1, tag) + scalar(start, field=2) + scalar(last, field=3))
        for tag, start, last in spans
    )
    raw = proto_table(record(1, "string", record(0, "styled") + configured_item(4, styled)))
    path = make_archive(tmp_path, raw, "base/resources.pb", suffix="aab")
    request = request_for(
        path,
        cap=2600,
        operation="resource_value_page",
        resource_table_budget=len(raw),
        resource_ids=[ID],
        value_offset=0,
        member_offset=0,
        limit=20,
        value_part="spans",
        part_offset=0,
    )
    observed, pages = [], 0
    while True:
        reply, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert reply["status"] == "ok", reply
        page = reply["value_page"]
        assert page["value"] == {"kind": "styled_string", "configuration_index": 0}
        part = page["part_page"]
        assert part["unit"] == "spans" and part["total"] == len(spans) and "text" not in part
        assert part["text_sha256"] == hashlib.sha256(text.encode()).hexdigest()
        assert part["count"] == len(part["spans"]) and part["offset"] == len(observed)
        observed += [(s["tag"], s["start_utf16"], s["end_utf16"]) for s in part["spans"]]
        pages += 1
        if part["next_offset"] is None:
            break
        assert part["next_offset"] == len(observed)
        request["query"]["part_offset"] = part["next_offset"]
    assert pages > 1 and observed == [(tag, start, last + 1) for tag, start, last in spans]


def configured_item(field, data):
    return embedded(6, embedded(2, embedded(4, embedded(field, data))))


@pytest.mark.anyio
async def test_exact_part_mcp_handoff_and_selector_rejections(tmp_path, settings):
    path = tmp_path / "parts.aab"
    entries = (
        record(0, "raw") + configured_item(3, embedded(1, "raw\n\U0001f642")),
        record(1, "primitive") + configured_item(7, scalar(4, field=6)),
        record(2, "macro") + compound(6, embedded(1, "macro text")),
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("base/resources.pb", proto_table(record(1, "string", *entries)))
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=4096)
        key = {"analysis_id": opened["analysis_id"], "module": "base"}
        actual = await client.call_tool(
            TOOL, {**key, "resource": ID, "value_part": "text", "structured_only": True}
        )
        assert not actual.is_error and actual.content == []
        page = actual.structured_content["value_page"]
        assert page["value"]["kind"] == "raw_string"
        assert page["part_page"]["text"] == "raw\n\U0001f642"
        macro = await call(client, TOOL, **key, resource="0x7f010002", value_part="text")
        assert macro["value_page"]["part_page"]["text"] == "macro text"
        assert macro["value_page"]["value"]["compound_type"] == "macro"
        for resource, offsets in [
            (ID, {"part_offset": 1}),
            (ID, {"value_part": "spans"}),
            (ID, {"value_part": "text", "part_offset": 99}),
            (ID, {"value_part": "text", "value_offset": 99}),
            (ID, {"value_part": "text", "member_offset": 1}),
            ("0x7f010001", {"value_part": "text"}),
            ("0x7f010002", {"value_part": "spans"}),
        ]:
            error = await call(client, TOOL, **key, resource=resource, **offsets)
            assert error["code"] == "invalid_query", error
        await call(client, "close_artifact", analysis_id=opened["analysis_id"])
