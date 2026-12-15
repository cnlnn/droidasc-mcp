"""Static manifest inventory keeps duplicate declarations separate when opted in."""

import hashlib
import os
import sys
import zipfile
from xml.etree import ElementTree

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_aab_proto_manifest import call
from test_integration import http_endpoint as http_endpoint

from droidasc_mcp.server import build_server

NS = "{http://schemas.android.com/apk/res/android}"
PACKAGE = "example.ambiguousdecl"
MANIFEST = b"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="example.ambiguousdecl">
  <application android:permission="example.ambiguousdecl.DEFAULT">
    <activity-alias android:name=".AliasBefore" android:targetActivity=".Repeat"/>
    <activity android:name=".Repeat" android:exported="false" android:enabled="false">
      <meta-data android:name="variant" android:value="first"/>
      <intent-filter><data android:scheme="first"/></intent-filter>
    </activity>
    <meta-data android:name="between_components" android:value="not_a_component"/>
    <receiver android:name=".Repeat" android:exported="true"/>
    <activity-alias android:name=".AliasBetween"
        android:targetActivity="example.ambiguousdecl.Repeat"/>
    <activity android:name="Unique"/>
    <activity-alias android:name=".AliasToEarlier" android:targetActivity=".Unique"/>
    <activity-alias android:name=".AliasToLater" android:targetActivity="Later"/>
    <activity android:name="example.ambiguousdecl.Repeat" android:exported="true"
        android:permission="example.ambiguousdecl.SECOND">
      <meta-data android:name="variant" android:value="second"/>
      <intent-filter><data android:scheme="second"/></intent-filter>
    </activity>
    <activity-alias android:name=".AliasAfter" android:targetActivity="Repeat"/>
    <activity android:name=".Later"/>
    <activity-alias android:name=".AliasMissing" android:targetActivity=".Missing"/>
  </application>
</manifest>"""

COMPONENTS = [
    ("activity-alias", "AliasBefore"),
    ("activity", "Repeat"),
    ("receiver", "Repeat"),
    ("activity-alias", "AliasBetween"),
    ("activity", "Unique"),
    ("activity-alias", "AliasToEarlier"),
    ("activity-alias", "AliasToLater"),
    ("activity", "Repeat"),
    ("activity-alias", "AliasAfter"),
    ("activity", "Later"),
    ("activity-alias", "AliasMissing"),
]


def check_inventory(result):
    assert result["status"] == "ok", result
    assert result["activity_declaration_policy"] == "preserve_ambiguous"
    assert result["ambiguous_activity_names"] == 1
    assert result["ambiguous_activity_declarations"] == 2
    assert result["total"] == len(COMPONENTS)


def check_markers(items):
    assert [(row["kind"], row["name"]) for row in items] == [
        (kind, f"{PACKAGE}.{name}") for kind, name in COMPONENTS
    ]
    for index, row in enumerate(items):
        assert row["source"] == {"entry": "AndroidManifest.xml", "component_index": index}
        if index in (1, 7):
            assert row["declaration_status"] == "ambiguous_duplicate"
            assert row["declaration_count"] == 2
        else:
            assert row.get("declaration_status") != "ambiguous_duplicate"
            assert "declaration_count" not in row
        if index in (0, 3, 8):
            assert row["target_activity"] == f"{PACKAGE}.Repeat"
            assert row["target_activity_status"] == "ambiguous_duplicate"
            assert row["target_activity_declaration_count"] == 2
        else:
            assert row.get("target_activity_status") != "ambiguous_duplicate"
            assert "target_activity_declaration_count" not in row
    assert items[5]["target_activity"] == f"{PACKAGE}.Unique"
    assert items[5]["target_activity_status"] == "declared_before_alias"
    assert items[6]["target_activity"] == f"{PACKAGE}.Later"
    assert items[6]["target_activity_status"] == "unresolved_or_missing"
    assert items[10]["target_activity"] == f"{PACKAGE}.Missing"
    assert items[10]["target_activity_status"] == "unresolved_or_missing"


def write_apk(path, manifest):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("AndroidManifest.xml", manifest)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_ambiguous_activities_are_preserved_only_with_opt_in(
    transport, request, tmp_path, monkeypatch
):
    apk = tmp_path / "ambiguous-activities.apk"
    original = write_apk(apk, MANIFEST)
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
        key = {"analysis_id": opened["analysis_id"]}

        async def manifest(**params):
            return await call("apk_get_manifest", **key, **params)

        for view in ("detailed", "compact"):
            strict = await manifest(view=view)
            assert strict["status"] == "error" and strict["code"] == "invalid_manifest", strict

        # Compact is exercised first so a cached inventory must not bleed into either view.
        compact = await manifest(view="compact", allow_ambiguous_activities=True)
        check_inventory(compact)
        check_markers(compact["items"])
        assert compact["view"] == "compact" and "declarations" not in compact["items"][1]

        items = []
        offset = 0
        while offset is not None:
            page = await manifest(allow_ambiguous_activities=True, limit=3, offset=offset)
            check_inventory(page)
            assert page["offset"] == len(items) and page["items"]
            items.extend(page["items"])
            offset = page["next_offset"]
            assert page["has_more"] is (len(items) < len(COMPONENTS))
            assert offset == (len(items) if page["has_more"] else None)
        check_markers(items)

        first, second = items[1], items[7]
        assert first["declarations"][NS + "name"] == ".Repeat"
        assert second["declarations"][NS + "name"] == f"{PACKAGE}.Repeat"
        assert (first["exported"], second["exported"]) == (False, True)
        assert (first["effective_enabled"], second["effective_enabled"]) == (False, True)
        assert first["effective_permission"]["value"] == f"{PACKAGE}.DEFAULT"
        assert second["effective_permission"]["value"] == f"{PACKAGE}.SECOND"
        for row, value in [(first, "first"), (second, "second")]:
            assert row["intent_filters"][0]["data"] == [{NS + "scheme": value}]
            assert row["metadata"][0][NS + "value"] == value

        combined = await manifest(view="combined", allow_ambiguous_activities=True)
        check_inventory(combined)
        assert combined["xml_complete"] and combined["items"] == items
        xml = ElementTree.fromstring(combined["xml"])
        raw = ElementTree.fromstring(MANIFEST)
        assert [node.attrib for node in xml.findall("application/activity")] == [
            node.attrib for node in raw.findall("application/activity")
        ]

        xml_only = await manifest(allow_ambiguous_activities=True, include_xml=True)
        assert xml_only["status"] == "error" and xml_only["code"] == "invalid_query", xml_only
        for view in ("detailed", "compact", "combined"):
            strict = await manifest(view=view, allow_ambiguous_activities=False)
            assert strict["status"] == "error" and strict["code"] == "invalid_manifest", strict

        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        parameter = tools["apk_get_manifest"].input_schema["properties"]
        assert parameter["allow_ambiguous_activities"]["default"] is False

        bad_apk = tmp_path / "ambiguous-applications.apk"
        write_apk(bad_apk, b"<manifest><application/><application/></manifest>")
        bad = await call("load_artifact", path=str(bad_apk))
        rejected = await call(
            "apk_get_manifest", analysis_id=bad["analysis_id"], allow_ambiguous_activities=True
        )
        assert rejected["status"] == "error" and rejected["code"] == "invalid_manifest", rejected
        await call("close_artifact", analysis_id=bad["analysis_id"])
        await call("close_artifact", **key)
    assert hashlib.sha256(apk.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_ambiguous_activity_evidence_uses_only_the_selected_aab_module(settings, tmp_path):
    path = tmp_path / "ambiguous-activities.aab"
    base = b"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
        package="example.ambiguousdecl">
      <application><activity android:name=".Repeat"/>
        <activity-alias android:name=".BaseAlias" android:targetActivity=".Repeat"/>
      </application>
    </manifest>"""
    manifests = {"base": base, "feature": MANIFEST}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for module, declaration in manifests.items():
            archive.writestr(f"{module}/manifest/AndroidManifest.xml", declaration)
    original = hashlib.sha256(path.read_bytes()).hexdigest()

    async with Client(build_server(settings)) as client:
        opened = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=4096
        )
        handle = {"analysis_id": opened["analysis_id"]}
        for module, view in [("feature", "compact"), ("base", "detailed")]:
            result = await call(
                client,
                "apk_get_manifest",
                **handle,
                module=module,
                view=view,
                include_xml=module == "feature",
                allow_ambiguous_activities=True,
            )
            entry = f"{module}/manifest/AndroidManifest.xml"
            assert result["status"] == "ok", result
            assert result["module"] == module and result["entry"]["path"] == entry
            assert result["artifact_sha256"] == original
            assert result["activity_declaration_policy"] == "preserve_ambiguous"
            assert [row["source"] for row in result["items"]] == [
                {"entry": entry, "component_index": index} for index in range(result["total"])
            ]
            if module == "feature":
                check_inventory(result)
                assert result["items"][0]["target_activity_status"] == "ambiguous_duplicate"
                assert result["xml_complete"] and result["xml_next_offset"] is None
                xml = ElementTree.fromstring(result["xml"])
                assert xml.find("application/activity").get(NS + "name") == ".Repeat"
            else:
                assert result["ambiguous_activity_names"] == 0
                assert result["ambiguous_activity_declarations"] == 0
                activity, alias = result["items"]
                assert "declaration_count" not in activity
                assert alias["target_activity_status"] == "declared_before_alias"
                assert "target_activity_declaration_count" not in alias

        strict = await call(client, "apk_get_manifest", **handle, module="base")
        assert strict["status"] == "ok" and "activity_declaration_policy" not in strict
        assert (await call(client, "close_artifact", **handle))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original
