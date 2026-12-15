"""Static resource evidence on intent filters, from original binary XML and ARSC."""

import hashlib
import json
import os
import struct
import sys
import zipfile

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_apk_resource_ids import chunk, package, pool, res_type, table
from test_integration import http_endpoint as http_endpoint

ANDROID = "http://schemas.android.com/apk/res/android"
NS = "{" + ANDROID + "}"
PACKAGE = "example.intentresources"
SCHEME, ALIAS, HOST, PATH, CYCLE, BAD_TYPE = range(0x7F010000, 0x7F010006)
EXTERNAL = 0x01040000
ABSENT = 0x7F0100FE
NO_INDEX = 0xFFFFFFFF


def binary_manifest():
    """Produce the XML tree directly; integers are typed references, not text."""
    strings = {}

    def idx(value):
        return strings.setdefault(value, len(strings))

    android = idx(ANDROID)
    prefix = idx("android")

    def node(kind, extension):
        return chunk(kind, struct.pack("<II", 1, NO_INDEX), extension)

    namespace = struct.pack("<II", prefix, android)

    def element(tag, attrs=(), *children):
        name = idx(tag)
        encoded = bytearray()
        for key, value in attrs:
            ns = android if key.startswith(NS) else NO_INDEX
            key = idx(key.removeprefix(NS))
            if isinstance(value, int):
                raw, typed, data = NO_INDEX, 0x01, value
            else:
                raw = data = idx(value)
                typed = 0x03
            encoded.extend(struct.pack("<IIIHBBI", ns, key, raw, 8, 0, typed, data))
        start = struct.pack("<II6H", NO_INDEX, name, 20, 20, len(attrs), 0, 0, 0)
        end = struct.pack("<II", NO_INDEX, name)
        return node(0x0102, start + encoded) + b"".join(children) + node(0x0103, end)

    def data(**attrs):
        return element("data", [(NS + name, value) for name, value in attrs.items()])

    action = element("action", [(NS + "name", "android.intent.action.VIEW")])
    category = element("category", [(NS + "name", "android.intent.category.BROWSABLE")])
    main = element(
        "activity",
        [(NS + "name", ".Main")],
        element(
            "intent-filter",
            [(NS + "autoVerify", "true")],
            action,
            category,
            data(scheme=ALIAS, host=HOST, port="8080", pathSuffix="@7F010002"),
            element("uri-relative-filter-group", [(NS + "allow", "false")], data(query=HOST)),
        ),
        element("intent-filter", (), data(path=PATH, pathPrefix=ABSENT, host=EXTERNAL)),
    )
    secondary = element(
        "activity-alias",
        [(NS + "name", ".Alias"), (NS + "targetActivity", ".Main")],
        element("intent-filter", (), data(scheme=CYCLE, host=BAD_TYPE)),
    )
    manifest = element(
        "manifest", [("package", PACKAGE)], element("application", (), main, secondary)
    )
    return chunk(
        3, b"", pool(list(strings)) + node(0x0100, namespace) + manifest + node(0x0101, namespace)
    )


def binary_resource_table():
    values = ["demo-link", "mobile.example.test", "/fr-only"]
    default = res_type(
        1,
        {
            0: (0, ("full", 0x03, 0)),
            1: (1, ("compact", 0x01, SCHEME)),
            2: (2, ("full", 0x03, 1)),
            4: (4, ("full", 0x01, CYCLE)),
            5: (5, ("full", 0x10, 123)),
        },
    )
    localized = res_type(
        1, {3: (3, ("full", 0x03, 2))}, configuration=struct.pack("<I4x2s2x", 12, b"fr")
    )
    return table(
        package(
            PACKAGE,
            0x7F,
            ["string"],
            ["scheme", "alias", "host", "path", "cycle", "bad_type"],
            [default, localized],
        ),
        values=pool(values),
    )


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_manifest_intent_resource_evidence_transport(
    transport, request, tmp_path, monkeypatch
):
    apk = tmp_path / "intent-resource-fixture.apk"
    raw_manifest, raw_table = binary_manifest(), binary_resource_table()
    with zipfile.ZipFile(apk, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(zipfile.ZipInfo("AndroidManifest.xml"), raw_manifest)
        archive.writestr(zipfile.ZipInfo("resources.arsc"), raw_table)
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

        async def call(tool, **params):
            response = await client.call_tool(tool, params)
            assert not response.is_error and response.structured_content is not None, response
            return response.structured_content

        opened = await call("load_artifact", path=str(apk))
        assert opened["status"] == "ok" and opened["sha256"] == original
        key = {"analysis_id": opened["analysis_id"], "view": "detailed"}
        baseline = await call("apk_get_manifest", **key)
        assert baseline["status"] == "ok" and baseline["resource_values_resolved"] is False
        main, alias = baseline["items"]
        raw = main["intent_filters"][0]["data"][0]
        assert raw == {
            NS + "scheme": "@7F010001",
            NS + "host": "@7F010002",
            NS + "port": "8080",
            NS + "pathSuffix": "@7F010002",
        }
        assert "resource_evidence" not in main["intent_filters"][0]
        assert alias["target_activity"] == PACKAGE + ".Main"

        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert "resolve_intent_resources" in tools["apk_get_manifest"].input_schema["properties"]
        enhanced = await call("apk_get_manifest", **key, resolve_intent_resources=True)
        assert enhanced["status"] == "ok" and enhanced["resource_values_resolved"] is False
        evidence_table = enhanced["intent_resource_table"]
        assert (
            evidence_table["status"] == "ok" and evidence_table["entry"]["path"] == "resources.arsc"
        )
        assert evidence_table["table_sha256"] == hashlib.sha256(raw_table).hexdigest()
        assert evidence_table["crc_verified"] is True
        first, second = enhanced["items"][0]["intent_filters"]
        assert first["data"][0] == raw
        assert second["data"] == main["intent_filters"][1]["data"]
        [relative] = first["uri_relative_filter_groups"]
        assert relative["declarations"][NS + "allow"] == "false"
        assert relative["data"] == [{NS + "query": "@7F010002"}]

        pairs = {
            (row.get("relative_group_index"), row["data_index"], row["attribute"]): row
            for row in first["resource_evidence"]
        }
        # pathSuffix is a literal TYPE_STRING spelling identical to the host's reference.
        assert len(first["resource_evidence"]) == 3
        assert set(pairs) == {(None, 0, "scheme"), (None, 0, "host"), (0, 0, "query")}
        assert pairs[None, 0, "scheme"]["selector"] == f"0x{ALIAS:08x}"
        lookups = enhanced["intent_resource_lookups"]
        scheme = lookups[f"0x{ALIAS:08x}"]
        assert scheme["status"] == "unresolved" and scheme["code"] == "resource_alias_not_followed"
        [alias_target] = scheme["candidates"]
        assert alias_target["kind"] == "reference"
        assert alias_target["target"]["resource_id"] == f"0x{SCHEME:08x}"
        host = pairs[None, 0, "host"]
        query = pairs[0, 0, "query"]
        assert host["selector"] == query["selector"] == f"0x{HOST:08x}"
        assert host["raw"] == query["raw"] == "@7F010002"
        assert host["status"] == query["status"] == "resolved_default"
        host_lookup = lookups[host["selector"]]
        assert host_lookup["status"] == "resolved_default"
        assert host_lookup["symbol_name"] == PACKAGE + ":string/host"
        [default_host] = host_lookup["candidates"]
        assert (default_host["kind"], default_host["value"]) == ("string", "mobile.example.test")
        assert default_host["configuration"]["qualifiers"] == {}

        second_rows = {row["attribute"]: row for row in second["resource_evidence"]}
        path = second_rows["path"]
        assert path["raw"] == "@7F010003" and path["status"] == "configuration_dependent"
        [localized] = lookups[path["selector"]]["candidates"]
        assert localized["configuration"]["qualifiers"] == {"locale": "fr"}
        assert localized["value"] == "/fr-only"
        assert second_rows["pathPrefix"]["status"] == second_rows["host"]["status"] == "unresolved"
        assert second_rows["host"]["raw"] == "@android:01040000"

        [alias_filter] = enhanced["items"][1]["intent_filters"]
        assert {row["attribute"] for row in alias_filter["resource_evidence"]} == {"scheme", "host"}
        assert all(row["status"] == "unresolved" for row in alias_filter["resource_evidence"])

        head = await call("apk_get_manifest", **key, resolve_intent_resources=True, limit=1)
        assert head["next_offset"] == 1 and head["items"] == enhanced["items"][:1]
        assert head["intent_resource_table"] == evidence_table
        assert f"0x{CYCLE:08x}" not in head["intent_resource_lookups"]
        tail = await call(
            "apk_get_manifest", **key, resolve_intent_resources=True, limit=1, offset=1
        )
        assert tail["next_offset"] is None and tail["items"] == enhanced["items"][1:]
        assert tail["intent_resource_table"] == evidence_table
        assert host["selector"] not in tail["intent_resource_lookups"]
        combined = await call(
            "apk_get_manifest",
            analysis_id=opened["analysis_id"],
            view="combined",
            resolve_intent_resources=True,
        )
        assert combined["xml_complete"] and "@7F010002" in combined["xml"]
        assert combined["items"] == enhanced["items"]

        await call("close_artifact", analysis_id=opened["analysis_id"])
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == original


def test_intent_resource_byte_page_discards_only_the_detached_lookup():
    from droidasc_mcp.manifest_intent_resources import bound_intent_resource_page

    selectors = f"0x{HOST:08x}", f"0x{PATH:08x}"
    rows = [{"intent_filters": [{"resource_evidence": [{"selector": key}]}]} for key in selectors]
    values = {key: {"candidates": [{"kind": "string", "value": key * 45}]} for key in selectors}
    result = {
        "status": "ok",
        "offset": 12,
        "total": 14,
        "items": rows,
        "has_more": False,
        "truncated": False,
        "next_offset": None,
        "intent_resource_table": {"status": "ok"},
        "intent_resource_lookups": values,
    }
    maximum, separators = 1024, (",", ":")
    assert len(json.dumps(result, separators=separators)) + 1 > maximum
    first = bound_intent_resource_page(result, maximum, separators=separators)
    assert len(json.dumps(first, separators=separators)) + 1 <= maximum
    assert first["total"] == 14 and first["offset"] == 12 and first["next_offset"] == 13
    assert first["has_more"] and first["truncated"] and first["page_limited_by"] == "response_bytes"
    assert first["items"] == rows[:1] and first["intent_resource_lookups"] == {
        selectors[0]: values[selectors[0]]
    }
    assert len(result["items"]) == len(result["intent_resource_lookups"]) == 2
    next_page = {
        **result,
        "offset": first["next_offset"],
        "items": rows[1:],
        "intent_resource_lookups": {selectors[1]: values[selectors[1]]},
    }
    assert bound_intent_resource_page(next_page, maximum, separators=separators) == next_page
