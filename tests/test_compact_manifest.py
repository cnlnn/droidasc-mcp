"""Compact manifest pages preserve the detailed view's declaration semantics."""

import hashlib
import io
import json
import zipfile
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from mcp import Client

from droidasc_mcp import archive_worker
from droidasc_mcp import manifest as manifest_views
from droidasc_mcp.archive_checks import (
    DEFAULT_ARCHIVE_RESPONSE_BYTES,
    MAX_COMPACT_XML_RESPONSE_BYTES,
    archive_response_cap,
)
from droidasc_mcp.runner import DroidAscRunner
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService

ANDROID = "{http://schemas.android.com/apk/res/android}"
MANIFEST = """\
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="fixture.compact"
    android:versionName="1.2" android:versionCode="42">
  <uses-sdk android:minSdkVersion="23" android:targetSdkVersion="35"/>
  <uses-permission android:name="fixture.ACCESS"/>
  <uses-permission-sdk-23 android:name="fixture.MODERN"/>
  <application android:name=".App" android:permission="fixture.APP"
      android:enabled="false" android:debuggable="0x00000000">
    <receiver android:name="Receiver" android:exported="0xffffffff">
      <intent-filter>
        <action android:name="fixture.FIRST"/><action/><action android:name=""/>
        <category android:name="fixture.CATEGORY"/>
      </intent-filter>
      <intent-filter>
        <action android:name="fixture.SECOND"/><action android:name="fixture.FIRST"/>
      </intent-filter>
    </receiver>
    <provider android:name="fixture.compact.Provider" android:enabled="1"
        android:permission="fixture.PROVIDER" android:readPermission="@string/read"
        android:writePermission="">
      <path-permission android:path="/files" android:readPermission="fixture.FILE"/>
    </provider>
    <activity android:name=".Activity" android:permission="fixture.ACTIVITY"/>
    <activity-alias android:name=".Alias" android:targetActivity=".Activity"/>
    <service android:exported="@bool/share" android:enabled="@bool/enabled"/>
  </application>
</manifest>
"""


def write_manifest(tmp_path, manifest):
    path = tmp_path / "manifest.apk"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("AndroidManifest.xml", manifest)
    return path


@pytest.mark.parametrize("limit", [1, 100])
def test_compact_worker_only_materializes_needed_manifest_details(tmp_path, monkeypatch, limit):
    path = write_manifest(tmp_path, MANIFEST)
    sidecar = tmp_path / "snapshot.json"
    source_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    request = {
        "apk_path": str(path),
        "allowed_roots": [str(tmp_path)],
        "max_input_bytes": 1024**2,
        "max_page_size": 100,
        "expected_sha256": source_sha256,
        "query": {"operation": "manifest_summary", "view": "compact", "limit": limit},
        "manifest_snapshot": {"path": str(sidecar), "budget": 1024**2},
    }
    root, _, _ = archive_worker.xml_document(MANIFEST.encode())
    summarize = manifest_views.summarize
    expected = manifest_views.compact_summary(summarize(root, 0, limit))
    full = summarize(root, 0, 100)
    calls = []

    def count_summary(*args, compact=False):
        calls.append(compact)
        return summarize(*args, compact=compact)

    monkeypatch.setattr(manifest_views, "summarize", count_summary)
    snapshots = []
    result = archive_worker.analyze(request, on_validated_manifest=snapshots.append)
    assert result["status"] == "ok" and result["apk_sha256"] == source_sha256
    assert json.dumps({k: v for k, v in result.items() if k in expected}) == json.dumps(expected)
    assert calls == [limit == 100]
    assert len(snapshots) == 1 and not sidecar.exists()

    # The worker may need a continuation even when the item limit fits, if its
    # response byte limit cuts the page. In that case the sidecar remains detailed.
    snapshots[0].export()
    assert calls == ([False] if limit == 1 else [True, False])
    cached = json.loads(sidecar.read_bytes())
    assert cached["source_sha256"] == source_sha256
    assert cached["summary"]["items"] == full["items"]


@pytest.mark.anyio
async def test_compact_manifest_mcp_roundtrip_and_detailed_default(settings, tmp_path):
    path = write_manifest(tmp_path, MANIFEST)
    original_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(replace(settings, tool_profile="artifact"))) as client:
        tool = next(t for t in (await client.list_tools()).tools if t.name == "apk_get_manifest")
        view = tool.input_schema["properties"]["view"]
        assert view["default"] == "detailed"
        assert set(view["enum"]) == {"compact", "detailed", "combined", "launchers"}
        output = Draft202012Validator(tool.output_schema)
        loaded = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not loaded.is_error, loaded
        args = {"analysis_id": loaded.structured_content["analysis_id"]}

        async def query(**options):
            response = await client.call_tool("apk_get_manifest", {**args, **options})
            assert not response.is_error, response
            output.validate(response.structured_content)
            return response.structured_content

        detailed = await query()
        assert detailed == await query(view="detailed")
        path.unlink()
        path.write_bytes(b"replacement")
        compact = await query(view="compact")
        assert compact["view"] == "compact"
        assert compact["status"] == detailed["status"] == "ok"
        assert compact["analysis_id"] == args["analysis_id"]
        assert compact["artifact_path"] == str(path)
        assert compact["artifact_sha256"] == original_sha256
        assert compact["entry"] == detailed["entry"]
        assert compact["entry"]["path"] == "AndroidManifest.xml"
        assert compact["total"] == detailed["total"] == 5
        assert compact["next_offset"] is None
        assert compact["resource_values_resolved"] is False
        assert compact["exported_defaults_resolved"] is False
        assert len(json.dumps(compact)) < len(json.dumps(detailed))
        assert compact["package_name"] == "fixture.compact"
        assert compact["version_name"] == "1.2"
        assert compact["version_code"] == "42"
        assert compact["min_sdk"] == "23"
        assert compact["target_sdk"] == "35"
        assert compact["application_name"] == ".App"
        assert compact["application_permission"] == "fixture.APP"
        assert compact["debuggable"] is False
        assert sorted(compact["permissions"]) == ["fixture.ACCESS", "fixture.MODERN"]

        for row, original in zip(compact["items"], detailed["items"], strict=True):
            for key in ("kind", "name", "exported", "enabled"):
                assert row[key] == original[key]
            for key, attribute in (
                ("permission", "permission"),
                ("read_permission", "readPermission"),
                ("write_permission", "writePermission"),
            ):
                assert row[key] == original["declarations"].get(ANDROID + attribute)
                effective = f"effective_{key}"
                assert row[effective] == original.get(effective, {}).get("value")
            assert not {"source", "declarations", "intent_filters", "path_permissions"} & row.keys()
            assert original["source"]["entry"] == "AndroidManifest.xml"

        receiver, provider, _, alias, unresolved = compact["items"]
        assert receiver["name"] == "fixture.compact.Receiver" and receiver["exported"] is True
        assert receiver["intent_actions"] == ["fixture.FIRST", "fixture.SECOND", "fixture.FIRST"]
        assert receiver["effective_permission"] == "fixture.APP"
        assert provider["enabled"] is True and provider["intent_actions"] == []
        assert provider["effective_read_permission"] == "@string/read"
        assert provider["effective_write_permission"] is None
        assert alias["effective_permission"] is None
        assert unresolved["name"] is unresolved["enabled"] is unresolved["exported"] is None

        xml = await query(include_xml=True)
        assert xml == await query(include_xml=True, view="detailed")
        assert xml["status"] == "ok" and "<manifest" in xml["xml"] and "items" not in xml
        with_xml = await query(include_xml=True, view="compact")
        assert with_xml == {
            **compact,
            "xml": xml["xml"],
            "xml_complete": True,
            "xml_next_offset": None,
        }
        assert await query(view="compact") == compact


@pytest.mark.anyio
async def test_compact_xml_is_attached_only_to_first_component_page(settings, tmp_path):
    components = "".join(f'<activity android:name=".Page{i:03d}"/>' for i in range(105))
    path = write_manifest(
        tmp_path,
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
        'package="fixture.pages"><application>' + components + "</application></manifest>",
    )
    config = replace(settings, tool_profile="artifact", max_page_size=1000)
    async with Client(build_server(config)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error, opened
        args = {
            "analysis_id": opened.structured_content["analysis_id"],
            "view": "compact",
            "include_xml": True,
            "response_byte_limit": MAX_COMPACT_XML_RESPONSE_BYTES,
        }

        async def query(**options):
            response = await client.call_tool("apk_get_manifest", {**args, **options})
            assert not response.is_error, response
            result = response.structured_content
            assert result["status"] == "ok", result
            assert result["artifact_sha256"] == opened.structured_content["sha256"]
            return result

        complete = await query()
        assert complete["xml_complete"] is True and complete["xml_next_offset"] is None
        assert complete["xml"].count("<activity ") == complete["total"] == 105
        assert len(complete["items"]) == 105 and complete["next_offset"] is None

        first = await query(limit=100)
        assert first["xml"] == complete["xml"] and first["xml_complete"] is True
        assert first["next_offset"] == len(first["items"]) == 100
        tail = await query(limit=100, offset=first["next_offset"])
        assert {"xml", "xml_complete", "xml_next_offset"}.isdisjoint(tail)
        assert tail["next_offset"] is None and not tail["has_more"]
        assert first["items"] + tail["items"] == complete["items"]


@pytest.mark.anyio
async def test_manifest_can_omit_only_the_duplicate_success_text(settings, tmp_path):
    path = write_manifest(tmp_path, MANIFEST)
    config = replace(settings, tool_profile="artifact")
    async with Client(build_server(config)) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not opened.is_error, opened
        args = {
            "analysis_id": opened.structured_content["analysis_id"],
            "view": "compact",
            "include_xml": True,
        }
        original = await client.call_tool("apk_get_manifest", args)
        optimized = await client.call_tool("apk_get_manifest", {**args, "structured_only": True})
        assert not original.is_error and not optimized.is_error
        assert original.structured_content["xml_complete"] is True
        assert len(original.content) == 1
        assert json.loads(original.content[0].text) == original.structured_content
        assert optimized.structured_content == original.structured_content
        assert optimized.content == []
        missing = {**args, "analysis_id": "missing"}
        before = await client.call_tool("apk_get_manifest", missing)
        after = await client.call_tool("apk_get_manifest", {**missing, "structured_only": True})
        assert before.content and after == before


@pytest.mark.parametrize("configured_cap", [300 * 1024, MAX_COMPACT_XML_RESPONSE_BYTES])
@pytest.mark.anyio
async def test_opt_in_compact_xml_exceeds_default_only_within_configured_cap(
    settings, tmp_path, monkeypatch, configured_cap
):
    payload = "\u0394" * 400
    metadata = "".join(
        f'<meta-data android:name="fixture.{i}" android:value="{payload}"/>' for i in range(300)
    )
    path = write_manifest(tmp_path, MANIFEST.replace("</application>", metadata + "</application>"))
    config = replace(settings, tool_profile="artifact", max_output_bytes=configured_cap)
    runner = DroidAscRunner(config)
    execute = runner._execute
    output_sizes = []

    def capture(*args, **kwargs):
        result = execute(*args, **kwargs)
        if kwargs.get("module_name") == "droidasc_mcp.archive_worker":
            assert result.endswith(b"\n")
            output_sizes.append(len(result))
        return result

    monkeypatch.setattr(runner, "_execute", capture)
    async with Client(build_server(config, runner=runner)) as client:
        loaded = await client.call_tool(
            "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
        )
        assert not loaded.is_error, loaded
        key = {"analysis_id": loaded.structured_content["analysis_id"]}
        opts = {**key, "view": "compact", "include_xml": True}
        tool = next(t for t in (await client.list_tools()).tools if t.name == "apk_get_manifest")
        validator = Draft202012Validator(tool.output_schema)

        async def query(options):
            result = await client.call_tool("apk_get_manifest", options)
            assert not result.is_error, result
            validator.validate(result.structured_content)
            return result.structured_content

        default = await query(opts)
        assert default["status"] == "ok" and default["total"] == len(default["items"]) == 5
        assert default["artifact_sha256"] == loaded.structured_content["sha256"]
        assert "xml" not in default and default["xml_complete"] is False
        assert default["xml_next_offset"] == 0 and default["next_offset"] is None
        assert output_sizes[-1] <= DEFAULT_ARCHIVE_RESPONSE_BYTES

        assert await query({**opts, "response_byte_limit": 300 * 1024}) == default
        expanded = await query({**opts, "response_byte_limit": MAX_COMPACT_XML_RESPONSE_BYTES})
        assert output_sizes[-1] <= configured_cap
        if configured_cap == MAX_COMPACT_XML_RESPONSE_BYTES:
            assert output_sizes[-1] > DEFAULT_ARCHIVE_RESPONSE_BYTES
            assert expanded["xml"].count("<meta-data ") == 300
            assert expanded["xml"].count(payload) == 300
            assert expanded["xml_complete"] is True and expanded["xml_next_offset"] is None
            assert {k: v for k, v in expanded.items() if not k.startswith("xml")} == {
                k: v for k, v in default.items() if not k.startswith("xml")
            }
        else:
            assert expanded == default

        for wrong_scope in (key, {**key, "include_xml": True}, {**key, "view": "compact"}):
            error = await query(
                {**wrong_scope, "response_byte_limit": MAX_COMPACT_XML_RESPONSE_BYTES}
            )
            assert error["status"] == "error" and error["code"] == "invalid_query"
        for invalid_cap in (DEFAULT_ARCHIVE_RESPONSE_BYTES - 1, MAX_COMPACT_XML_RESPONSE_BYTES + 1):
            rejected = await client.call_tool(
                "apk_get_manifest", {**opts, "response_byte_limit": invalid_cap}
            )
            assert rejected.is_error


@pytest.mark.parametrize(
    ("source_bound", "overrides"),
    [
        (False, {}),
        (True, {"operation": "manifest_xml"}),
        (True, {"operation": "read_entry"}),
        (True, {"view": "combined"}),
        (True, {"compact_xml": False}),
        (True, {"offset": 1}),
        (True, {"response_byte_limit": MAX_COMPACT_XML_RESPONSE_BYTES + 1}),
        (True, {"response_byte_limit": str(MAX_COMPACT_XML_RESPONSE_BYTES)}),
    ],
)
def test_compact_xml_archive_response_cap_requires_valid_bound_first_page(source_bound, overrides):
    query = {
        "operation": "manifest_summary",
        "view": "compact",
        "compact_xml": True,
        "offset": 0,
        "response_byte_limit": MAX_COMPACT_XML_RESPONSE_BYTES,
    }
    assert archive_response_cap(query, source_bound=True) == MAX_COMPACT_XML_RESPONSE_BYTES
    assert archive_response_cap({**query, **overrides}, source_bound=source_bound) == (
        DEFAULT_ARCHIVE_RESPONSE_BYTES
    )


@pytest.mark.parametrize("include_xml", [False, True])
def test_compact_manifest_byte_limited_pages_continue_across_views(
    settings, tmp_path, monkeypatch, include_xml
):
    action = "fixture." + "\u0394\\&quot;" * 10
    components = "".join(
        f'<activity android:name=".Page{i:02d}"><intent-filter>'
        f'<action android:name="{action}"/>'
        "</intent-filter></activity>"
        for i in range(12)
    )
    path = write_manifest(
        tmp_path,
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
        'package="fixture.pages"><application>' + components + "</application></manifest>",
    )
    compact_query = {"operation": "manifest_summary", "view": "compact", "limit": 100}
    full = DroidAscService(settings)
    try:
        opened = full.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        expected = full.query_artifact(opened["analysis_id"], **compact_query)
        assert expected["status"] == "ok" and expected["next_offset"] is None
        assert expected["total"] == 12 and len(expected["items"]) == 12
    finally:
        full.close()

    maximum = 2450
    bounded = DroidAscService(replace(settings, max_output_bytes=maximum))
    try:
        opened = bounded.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        key = opened["analysis_id"]
        raw_page = []
        execute = bounded.runner._execute

        def capture(*args, **kwargs):
            result = execute(*args, **kwargs)
            raw_page[:] = [result]
            return result

        monkeypatch.setattr(bounded.runner, "_execute", capture)
        pieces = []
        offset = 0
        while offset is not None:
            page = bounded.query_artifact(
                key, offset=offset, **compact_query, compact_xml=include_xml and offset == 0
            )
            assert page["status"] == "ok", page
            assert page["analysis_id"] == key and page["artifact_sha256"] == opened["sha256"]
            assert page["offset"] == offset and page["total"] == expected["total"]
            assert raw_page[0].endswith(b"\n") and len(raw_page[0]) <= maximum
            pieces.extend(page["items"])
            if page["has_more"]:
                assert page["page_limited_by"] == "response_bytes"
                assert page["response_byte_limit"] == maximum - 1
                assert page["next_offset"] == offset + len(page["items"]) > offset
                assert page["truncated"] is True
            else:
                assert page["next_offset"] is None
            if offset == 0:
                assert page["has_more"], "fixture must exceed the worker byte budget"
                detailed = bounded.query_artifact(key, operation="manifest_summary", limit=1)
                assert detailed["status"] == "ok", detailed
                assert detailed["items"][0]["effective_permission"]["source"] == "none"
            assert "xml" not in page
            if include_xml and offset == 0:
                assert page["xml_complete"] is False and page["xml_next_offset"] == 0
            else:
                assert {"xml_complete", "xml_next_offset"}.isdisjoint(page)
            offset = page["next_offset"]
        assert pieces == expected["items"]
    finally:
        bounded.close()


@pytest.mark.parametrize("limit", [1, 100])
def test_compact_manifest_retains_validation_of_qualified_activity_names(settings, tmp_path, limit):
    manifest = MANIFEST.replace(
        "</application>", '<activity android:name="Activity"/></application>'
    )
    path = write_manifest(tmp_path, manifest)
    service = DroidAscService(settings)
    try:
        opened = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        for view in ("detailed", "compact"):
            result = service.query_artifact(
                opened["analysis_id"], operation="manifest_summary", view=view, limit=limit
            )
            assert result["status"] == "error" and result["code"] == "invalid_manifest"
            assert "items" not in result
    finally:
        service.close()


def test_compact_manifest_worker_fits_even_with_newline_translation(tmp_path, monkeypatch):
    result = {"status": "ok", "view": "compact", "package_name": "\u0394"}
    expected = json.dumps(result, separators=(",", ":")).encode("ascii") + b"\n"
    request_path = tmp_path / "request.json"
    request_path.write_text(
        json.dumps({"max_output_bytes": len(expected), "query": {"operation": "manifest_summary"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(archive_worker, "analyze", lambda *args, **kwargs: result)
    monkeypatch.setattr(archive_worker.sys, "argv", ["archive_worker", str(request_path)])
    with io.BytesIO() as buffer, io.TextIOWrapper(buffer, encoding="ascii", newline="\r\n") as out:
        with monkeypatch.context() as patch:
            patch.setattr(archive_worker.sys, "stdout", out)
            archive_worker.main()
        out.flush()
        assert buffer.getvalue() == expected


@pytest.mark.anyio
async def test_compact_manifest_respects_module_and_configured_page_size(settings, tmp_path):
    path = tmp_path / "manifest.aab"
    with zipfile.ZipFile(path, "w") as archive:
        for module in ("base", "feature"):
            archive.writestr(
                f"{module}/manifest/AndroidManifest.xml",
                MANIFEST.replace("fixture.compact", f"fixture.{module}"),
            )
    config = replace(settings, tool_profile="artifact", max_page_size=3)
    async with Client(build_server(config)) as client:
        loaded = await client.call_tool(
            "load_artifact",
            {"path": str(path), "module": "*", "max_uncompressed_bytes": 1024**2},
        )
        assert not loaded.is_error, loaded
        args = {"analysis_id": loaded.structured_content["analysis_id"], "view": "compact"}

        async def query(**options):
            response = await client.call_tool("apk_get_manifest", {**args, **options})
            assert not response.is_error, response
            return response.structured_content

        assert (await query())["code"] == "ambiguous_module"
        assert (await query(include_xml=True))["code"] == "ambiguous_module"
        feature = await query(module="feature")
        base = await query(module="base")
        for result, module in ((feature, "feature"), (base, "base")):
            assert result["status"] == "ok" and result["module"] == module
            assert result["entry"]["path"] == f"{module}/manifest/AndroidManifest.xml"
            assert result["limit"] == result["next_offset"] == len(result["items"]) == 3
            assert result["package_name"] == f"fixture.{module}"
        feature_with_xml = await query(module="feature", include_xml=True)
        assert feature_with_xml["entry"] == feature["entry"]
        assert feature_with_xml["artifact_sha256"] == feature["artifact_sha256"]
        assert feature_with_xml["items"] == feature["items"]
        assert feature_with_xml["xml_complete"] is True
        assert 'package="fixture.feature"' in feature_with_xml["xml"]
        tail = await query(module="feature", include_xml=True, offset=feature["next_offset"])
        assert tail["module"] == "feature" and tail["next_offset"] is None
        assert "xml" not in tail
        assert [row["name"] for row in tail["items"]] == ["fixture.feature.Alias", None]
