"""Read-only launcher declarations stay separate from runtime resolution."""

import hashlib
import os
import sys
import zipfile

import pytest
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_aab_proto_manifest import ANDROID, call, element
from test_integration import http_endpoint as http_endpoint

from droidasc_mcp.server import build_server

MAIN = "android.intent.action.MAIN"
LAUNCHER = "android.intent.category.LAUNCHER"
TV = "android.intent.category.LEANBACK_LAUNCHER"
MATCH = f"""<intent-filter>
  <action android:name="{MAIN}"/><category android:name="{LAUNCHER}"/>
</intent-filter>"""
MANIFEST = f"""<manifest xmlns:android="{ANDROID}" package="fixture.launchers">
  <application>
    <activity android:name="Target" android:enabled="false"/>
    <meta-data android:name="irrelevant" android:value="x"/>
    <activity android:name=".SplitFilter">
      <intent-filter><action android:name="{MAIN}"/></intent-filter>
      <intent-filter><category android:name="{LAUNCHER}"/></intent-filter>
    </activity>
    <receiver android:name=".NotLauncher">{MATCH}</receiver>
    <activity android:name=".Disabled" android:exported="true" android:enabled="false">
      <intent-filter><action name="{MAIN}"/><category android:name="{TV}"/></intent-filter>
      {MATCH}
    </activity>
    <activity-alias android:name=".PhoneAndTV" android:targetActivity="Target"
        android:exported="false">
      <intent-filter>
        <action android:name="{MAIN}"/>
        <category android:name="{TV}"/>
        <category android:name="{LAUNCHER}"/>
        <category android:name="{TV}"/>
      </intent-filter>
      <intent-filter><action android:name="fixture.OTHER"/></intent-filter>
      {MATCH}
    </activity-alias>
    <activity-alias android:name=".Uncertain" android:targetActivity=".Later"
        android:enabled="@bool/on">
      <intent-filter><action android:name="{MAIN}"/><category android:name="{TV}"/></intent-filter>
    </activity-alias>
    <activity android:name=".Later"/>
    <activity-alias android:name=".Missing" android:targetActivity="@string/target">
      {MATCH}
    </activity-alias>
  </application>
</manifest>"""


def archive_with_manifests(path, manifests):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for entry, manifest in manifests.items():
            archive.writestr(entry, manifest)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_launcher_navigation_pages_without_changing_manifest_default(
    transport, request, tmp_path, monkeypatch
):
    path = tmp_path / "launchers.apk"
    entry = "AndroidManifest.xml"
    original = archive_with_manifests(path, {entry: MANIFEST})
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
        opened = await call(client, "load_artifact", path=str(path))
        assert opened["status"] == "ok" and opened["sha256"] == original
        key = {"analysis_id": opened["analysis_id"]}
        listed = next(
            tool for tool in (await client.list_tools()).tools if tool.name == "apk_get_manifest"
        )
        output = Draft202012Validator(listed.output_schema)

        async def query(**options):
            result = await call(client, "apk_get_manifest", **key, **options)
            output.validate(result)
            return result

        detailed = await query()
        assert (
            detailed["total"] == 8
            and "view" not in detailed
            and "runtime_resolution" not in detailed
        )
        assert all("launcher_filters" not in row for row in detailed["items"])
        assert (await query(view="compact"))["total"] == 8

        rows, offset = [], 0
        while offset is not None:
            result = await query(view="launchers", limit=2, offset=offset, structured_only=True)
            assert result["status"] == "ok", result
            assert result["view"] == "launchers" and result["total"] == 4
            assert result["coverage"] == "declared_launcher_intent_filters"
            assert result["runtime_resolution"] == "not_performed"
            assert (
                not result["resource_values_resolved"] and not result["exported_defaults_resolved"]
            )
            assert result["application_enabled"] is True
            assert result["declared_application_enabled"] is None
            assert result["package_name"] == "fixture.launchers"
            assert result["crc_verified"] and result["entry"]["path"] == entry
            assert result["manifest_sha256"] == hashlib.sha256(MANIFEST.encode()).hexdigest()
            assert result["artifact_sha256"] == original and result["xml_format"] == "text_xml"
            assert "module" not in result and "xml" not in result
            assert result["offset"] == len(rows)
            rows.extend(result["items"])
            offset = result["next_offset"]
            assert offset == (len(rows) if result["has_more"] else None)

        assert [row["name"] for row in rows] == [
            "fixture.launchers.Disabled",
            "fixture.launchers.PhoneAndTV",
            "fixture.launchers.Uncertain",
            "fixture.launchers.Missing",
        ]
        assert [row["source"] for row in rows] == [
            {"entry": entry, "component_index": index} for index in (3, 4, 5, 7)
        ]
        disabled, alias, uncertain, missing = rows
        assert disabled["kind"] == "activity"
        assert disabled["declared_name"] == ".Disabled" and disabled["declared_enabled"] == "false"
        assert disabled["enabled"] is False and disabled["effective_enabled"] is False
        assert disabled["exported"] is True and "target_activity" not in disabled
        assert disabled["launcher_filters"] == [
            {"intent_filter_index": 1, "categories": [LAUNCHER]}
        ]
        assert alias["kind"] == "activity-alias"
        assert alias["enabled"] is None and alias["effective_enabled"] is True
        assert alias["exported"] is False
        assert alias["launcher_filters"] == [
            {"intent_filter_index": 0, "categories": [TV, LAUNCHER]},
            {"intent_filter_index": 2, "categories": [LAUNCHER]},
        ]
        assert alias["declared_target_activity"] == "Target"
        assert alias["target_activity"] == "fixture.launchers.Target"
        assert alias["target_activity_status"] == "declared_before_alias"
        assert alias["target_activity_source"] == {"entry": entry, "component_index": 0}
        assert (
            uncertain["declared_enabled"] == "@bool/on" and uncertain["effective_enabled"] is None
        )
        assert uncertain["launcher_filters"] == [{"intent_filter_index": 0, "categories": [TV]}]
        assert uncertain["target_activity_status"] == "declared_after_alias"
        assert uncertain["target_activity_source"] == {"entry": entry, "component_index": 6}
        assert missing["target_activity"] is None
        assert missing["declared_target_activity"] == "@string/target"
        assert missing["target_activity_status"] == "unresolved_or_missing"
        empty = await query(view="launchers", offset=4)
        assert empty["items"] == [] and not empty["has_more"] and empty["next_offset"] is None
        assert await query() == detailed
        for options in (
            {"include_xml": True},
            {"page_unit": "characters"},
            {"resolve_intent_resources": True},
        ):
            assert (await query(view="launchers", **options))["code"] == "invalid_query"
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_strict_launchers_do_not_hide_duplicates_outside_the_page(settings, tmp_path):
    path = tmp_path / "launchers-ambiguous.apk"
    manifest = f"""<manifest xmlns:android="{ANDROID}" package="fixture.launchers">
      <application android:enabled="false">
        <activity android:name="Target" android:enabled="true">{MATCH}</activity>
        <activity-alias android:name=".Alias" android:targetActivity=".Target">
          {MATCH}
        </activity-alias>
        <activity android:name="fixture.launchers.Target"/>
      </application>
    </manifest>"""
    archive_with_manifests(path, {"AndroidManifest.xml": manifest})
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"], "view": "launchers", "limit": 1}
        strict = await call(client, "apk_get_manifest", **key)
        assert strict["code"] == "invalid_manifest" and strict["retry_allow_ambiguous_activities"]
        first = await call(client, "apk_get_manifest", **key, allow_ambiguous_activities=True)
        assert (
            first["ambiguous_activity_names"] == 1 and first["ambiguous_activity_declarations"] == 2
        )
        assert first["total"] == 2 and first["next_offset"] == 1
        assert (
            first["declared_application_enabled"] == "false"
            and first["application_enabled"] is False
        )
        [target] = first["items"]
        assert target["enabled"] is True and target["effective_enabled"] is False
        assert (
            target["declaration_status"] == "ambiguous_duplicate"
            and target["declaration_count"] == 2
        )
        second = await call(
            client, "apk_get_manifest", **key, allow_ambiguous_activities=True, offset=1
        )
        [alias] = second["items"]
        assert alias["target_activity_status"] == "ambiguous_duplicate"
        assert (
            alias["target_activity_declaration_count"] == 2
            and "target_activity_source" not in alias
        )
        assert alias["effective_enabled"] is False
        assert (await call(client, "apk_get_manifest", **key, offset=2))[
            "code"
        ] == "invalid_manifest"
        assert (await call(client, "close_artifact", analysis_id=opened["analysis_id"]))["closed"]


@pytest.mark.anyio
async def test_launcher_queries_are_exact_for_selected_aab_manifest(settings, tmp_path):
    path = tmp_path / "launchers.aab"
    intent = element(
        "intent-filter",
        children=(
            element("action", [(ANDROID, "name", MAIN)]),
            element("category", [(ANDROID, "name", LAUNCHER)]),
        ),
    )
    target = element("activity", attributes=[(ANDROID, "name", ".Target")])
    alias = element(
        "activity-alias",
        attributes=[(ANDROID, "name", ".Alias"), (ANDROID, "targetActivity", "Target")],
        children=(intent,),
    )
    aab = {
        f"{module}/manifest/AndroidManifest.xml": element(
            "manifest",
            [("", "package", "fixture.aab")],
            children=(element("application", children=nodes),),
            namespace=True,
        )
        for module, nodes in [("base", (target, alias)), ("feature", (alias,))]
    }
    archive_with_manifests(path, aab)
    async with Client(build_server(settings)) as client:
        opened = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=1024**2
        )
        assert opened["status"] == "ok", opened
        key = {"analysis_id": opened["analysis_id"], "view": "launchers"}
        assert (await call(client, "apk_get_manifest", **key))["code"] == "ambiguous_module"
        for module, index in [("feature", 0), ("base", 1)]:
            result = await call(client, "apk_get_manifest", **key, module=module)
            assert result["status"] == "ok" and result["module"] == module
            entry = f"{module}/manifest/AndroidManifest.xml"
            assert result["entry"]["path"] == entry and result["entry"]["module"] == module
            assert result["manifest_sha256"] == hashlib.sha256(aab[entry]).hexdigest()
            assert result["xml_format"] == "aapt2_protobuf_xml" and result["crc_verified"]
            [row] = result["items"]
            assert (
                row["name"] == "fixture.aab.Alias"
                and row["target_activity"] == "fixture.aab.Target"
            )
            assert row["source"] == {"entry": entry, "component_index": index}
            if module == "base":
                assert row["target_activity_status"] == "declared_before_alias"
                assert row["target_activity_source"] == {"entry": entry, "component_index": 0}
            else:
                assert row["target_activity_status"] == "unresolved_or_missing"
                assert "target_activity_source" not in row
        assert (await call(client, "close_artifact", analysis_id=opened["analysis_id"]))["closed"]
