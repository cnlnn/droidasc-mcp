"""Combined DEX and explicitly selected JAR hierarchy with independent origins."""

import hashlib
import os
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_aab_proto_manifest import call
from test_class_hierarchy_navigation import hierarchy_dex_files as hierarchy_dex_files
from test_integration import http_endpoint as http_endpoint
from test_jvm_class_hierarchy import OBJECT, classfile
from test_jvm_class_outline import archive

from droidasc_mcp.service import DroidAscService

JAR_TYPES = {
    "fixture/Top.class": classfile(
        "fixture/Top", interfaces=("fixture/JarInterface", "absent/External"), flags=0x601
    ),
    "fixture/JarInterface.class": classfile("fixture/JarInterface", flags=0x601),
    "fixture/JarOnly.class": classfile("fixture/JarOnly", "fixture/JarParent"),
    "fixture/JarParent.class": classfile("fixture/JarParent"),
    # This entry must never be consulted: the exact identity is in the supplied DEX.
    "fixture/Parent.class": classfile("unexpected/Different"),
    "java/lang/Object.class": classfile(OBJECT, parent=None),
    "META-INF/versions/11/absent/External.class": classfile("absent/External", flags=0x601),
}


@pytest.fixture
def artifacts(tmp_path, hierarchy_dex_files):
    apk, jar = tmp_path / "classes.apk", tmp_path / "platform.jar"
    with zipfile.ZipFile(apk, "w") as fixture:
        for dex_name, path in zip(
            ("classes.dex", "classes2.dex"), hierarchy_dex_files, strict=True
        ):
            fixture.writestr(dex_name, path.read_bytes())
    archive(jar, JAR_TYPES)
    return apk, jar


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_combined_platform_navigation(artifacts, tmp_path, request, monkeypatch, transport):
    apk, jar = artifacts
    apk_sha, jar_sha = [hashlib.sha256(path.read_bytes()).hexdigest() for path in artifacts]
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
        listed = next(
            tool
            for tool in (await client.list_tools()).tools
            if tool.name == "apk_get_class_hierarchy"
        )
        assert listed.input_schema["properties"]["platform_analysis_id"]["default"] is None
        schema = Draft202012Validator(listed.output_schema)

        async def load(path):
            artifact = await call(
                client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2
            )
            assert artifact["status"] == "ok", artifact
            return artifact["analysis_id"]

        app, platform = await load(apk), await load(jar)

        async def query(**arguments):
            result = await call(
                client,
                "apk_get_class_hierarchy",
                **{
                    "analysis_id": app,
                    "class_name": "fixture.Outer",
                    "hierarchy_view": "navigation",
                    **arguments,
                },
            )
            schema.validate(result)
            return result

        initial = await query()
        assert initial["artifact_sha256"] == apk_sha and "platform" not in initial
        assert not any(row.get("definition_origin") for row in initial["items"])
        assert (await query(platform_analysis_id=platform, hierarchy_view="direct"))[
            "code"
        ] == "invalid_query"
        assert (await query(platform_analysis_id=app))["code"] == "invalid_platform_handle"
        assert (await query(platform_analysis_id="not-loaded"))["code"] == "session_not_found"
        assert (await query(class_name="fixture.JarOnly"))["code"] == "class_not_found"

        # An already opened handle continues to inspect the original verified snapshot.
        archive(jar, {"fixture/JarOnly.class": classfile("fixture/JarOnly")})
        rows, offsets, offset = [], [], 0
        while offset is not None:
            result = await query(platform_analysis_id=platform, offset=offset, limit=2)
            assert result["status"] == "ok" and result["offset"] == len(rows), result
            assert (
                result["class_definition_origin"] == "dex" and result["dex_entry"] == "classes.dex"
            )
            assert result["runtime_target_resolution"] == "not_performed"
            assert result["scope"] == "supplied_dex_and_platform_jar_declarations"
            assert (
                result["input_id"] == initial["input_id"] and result["artifact_sha256"] == apk_sha
            )
            assert result["platform"]["analysis_id"] == platform
            assert result["platform"]["artifact_sha256"] == jar_sha
            assert result["platform"]["scope"] == "base_jar_entries_only"
            assert not result["hierarchy_cycle_detected"]
            rows.extend(result["items"])
            offsets.append(offset)
            offset = result["next_offset"]
            assert offset == (len(rows) if result["has_more"] else None)
        assert offsets == list(range(0, len(rows), 2))
        assert rows == (await query(platform_analysis_id=platform, limit=200))["items"]
        for relation in ("inner_class", "direct_subclass", "direct_implementor"):
            assert [r for r in rows if r["relation"] == relation] == [
                r for r in initial["items"] if r["relation"] == relation
            ]
        transitive = {r["type_descriptor"]: r for r in rows if r["relation"] == "supertype"}
        assert transitive["Lfixture/Parent;"]["definition_origin"] == "dex"
        assert transitive["Lfixture/Top;"]["depth"] == 2
        assert transitive["Lfixture/Top;"]["definition_origin"] == "platform_jar"
        assert transitive["Lfixture/JarInterface;"]["depth"] == 3
        assert transitive["Labsent/External;"]["definition_origin"] == "not_supplied"
        specific = [r for r in rows if r["relation"] == "platform_superinterface"]
        assert [r["type_descriptor"] for r in specific] == [
            "Lfixture/JarInterface;",
            "Labsent/External;",
        ]
        for edge in specific:
            assert edge["from_type_descriptor"] == "Lfixture/Top;"
            origin = edge["from_platform_definition"]
            assert origin["class_entry"] == "fixture/Top.class" and origin["crc_verified"]
            assert (
                origin["class_sha256"]
                == hashlib.sha256(JAR_TYPES[origin["class_entry"]]).hexdigest()
            )
        assert "platform_definition" not in specific[1]
        root = await query(class_name="fixture.JarOnly", platform_analysis_id=platform)
        assert root["class_definition_origin"] == "platform_jar" and "dex_entry" not in root
        assert root["platform_definition"]["class_entry"] == "fixture/JarOnly.class"
        assert [
            (r["from_type_descriptor"], r["type_descriptor"])
            for r in root["items"]
            if r["relation"] == "platform_superclass"
        ] == [
            ("Lfixture/JarOnly;", "Lfixture/JarParent;"),
            ("Lfixture/JarParent;", "Ljava/lang/Object;"),
        ]
        assert (await call(client, "close_artifact", analysis_id=platform))["closed"]
        assert (await query(platform_analysis_id=platform, offset=2))["code"] == "session_not_found"
        unchanged = await query()
        assert {k: v for k, v in unchanged.items() if k != "query_cache"} == initial
        assert (await call(client, "close_artifact", analysis_id=app))["closed"]


def test_combined_worker_leases_both_snapshots_until_result(artifacts, settings, monkeypatch):
    apk, jar = artifacts
    service = DroidAscService(settings)
    halfway, finish = threading.Event(), threading.Event()
    try:
        app, platform = [
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (apk, jar)
        ]
        options = {
            "operation": "get_class_hierarchy",
            "class_name": "fixture.Outer",
            "hierarchy_view": "navigation",
            "offset": 0,
            "limit": 20,
            "threads": 1,
        }
        original = service.runner.query_dex_session

        def paused(root, query, *, platform_hierarchy):
            assert platform_hierarchy["analysis_id"] == platform
            halfway.set()
            assert finish.wait(10)
            return original(root, query, platform_hierarchy=platform_hierarchy)

        monkeypatch.setattr(service.runner, "query_dex_session", paused)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                service.query_dex_session, app, platform_analysis_id=platform, **options
            )
            try:
                assert halfway.wait(10), future.exception(timeout=0)
                assert service.sessions.status()["active_queries"] == 2
                for key in (app, platform):
                    reply = service.close_artifact(key)
                    assert reply["closed"] and reply["cleanup_pending"]
                blocked = service.query_dex_session(app, platform_analysis_id=platform, **options)
                assert blocked["code"] == "session_not_found"
            finally:
                finish.set()
            assert future.result(timeout=10)["status"] == "ok"
        assert service.sessions.entries == {}
    finally:
        service.close()


def test_combined_worker_rechecks_platform_snapshot(artifacts, settings):
    apk, jar = artifacts
    service = DroidAscService(settings)
    try:
        app, platform = [
            service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
            for path in (apk, jar)
        ]
        options = {
            "operation": "get_class_hierarchy",
            "class_name": "fixture.Outer",
            "hierarchy_view": "navigation",
            "offset": 0,
            "limit": 20,
            "threads": 1,
        }
        assert (
            service.query_dex_session(app, platform_analysis_id=platform, **options)["status"]
            == "ok"
        )
        snapshot = service.sessions.entries[platform].snapshot
        with snapshot.open("r+b") as stream:
            stream.seek(10)
            original = stream.read(1)
            stream.seek(10)
            stream.write(bytes([original[0] ^ 1]))
        changed = service.query_dex_session(app, platform_analysis_id=platform, **options)
        assert changed["status"] == "error" and changed["code"] == "input_changed", changed
        assert "items" not in changed
    finally:
        service.close()
