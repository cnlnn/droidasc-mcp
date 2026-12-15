"""Explicit AAB embedded DEX selection keeps code within the chosen modules."""

import hashlib
import os
import sys
import zipfile
from contextlib import closing

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_large_multidex import standard_dex

from droidasc_mcp.service import DroidAscService

BASE = "base/dex/classes.dex"
EMBEDDED = "base/assets/optional/embedded.dex"
ROOT = "feature/root/optional/root.dex"
SINGLE_SCOPE = "selected_aab_module_including_embedded_dex"
UNION_SCOPE = "selected_aab_modules_including_embedded_dex"


@pytest.fixture
def embedded_bundle(tmp_path):
    paths = {
        BASE: "Base",
        EMBEDDED: "Embedded",
        ROOT: "Root",
        "base/extra/not-code.dex": "Extra",
        "feature/manifest/not-code.dex": "ManifestDex",
        "BUNDLE-METADATA/assets/not-code.dex": "MetadataDex",
        "outside.dex": "OutsideDex",
    }
    entries = {path: bytes(standard_dex(name)) for path, name in paths.items()}
    bundle = tmp_path / "embedded.aab"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("feature/manifest/AndroidManifest.xml", '<manifest package="feature"/>')
        for path, data in entries.items():
            archive.writestr(path, data)
    return bundle, entries


def load(service, path, **options):
    options = {"max_uncompressed_bytes": 1024**2, **options}
    result = service.load_artifact(str(path), **options)
    assert result["status"] == "ok", result
    return result["analysis_id"]


def code_paths(service, key):
    result = service.query_dex_session(
        key, operation="list_classes", class_scope="all", offset=0, limit=100
    )
    assert result["status"] == "ok", result
    return {row["class_name"]: row["path"] for row in result["items"]}


def test_aab_embedded_dex_selection_flows_through_summary_code_and_diff(settings, embedded_bundle):
    path, entries = embedded_bundle
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with closing(DroidAscService(settings)) as service:
        direct = load(service, path)
        base = load(service, path, include_embedded_dex=True)
        union = load(service, path, module=["feature", "base"], include_embedded_dex=True)
        default_origins = {"Loracle/Base;": (BASE, "base")}
        base_origins = {**default_origins, "Loracle/Embedded;": (EMBEDDED, "base")}
        union_origins = {**base_origins, "Loracle/Root;": (ROOT, "feature")}
        for key, chosen, coverage, origins in (
            (direct, ["base"], "selected_aab_module_direct_dex", default_origins),
            (base, ["base"], SINGLE_SCOPE, base_origins),
            (union, ["base", "feature"], UNION_SCOPE, union_origins),
        ):
            summary = service.query_artifact(
                key, operation="artifact_inventory", include_summary=True
            )
            assert summary["status"] == "ok", summary
            assert summary["artifact_sha256"] == digest
            assert summary["selected_modules"] == chosen and summary["coverage"] == coverage
            assert summary["dex_entries"] == sorted(origin[0] for origin in origins.values())
            assert code_paths(service, key) == {name: origin[0] for name, origin in origins.items()}
            info = service.query_dex_session(key, operation="info", offset=0, limit=100)
            assert info["status"] == "ok", info
            assert {(row["container_entry"], row["module"]) for row in info["sources"]} == set(
                origins.values()
            )
            for row in info["sources"]:
                assert row["sha256"] == hashlib.sha256(entries[row["container_entry"]]).hexdigest()

        result = service.diff_artifact_classes(direct, union)
        assert result["status"] == "ok", result
        assert result["left_sha256"] == result["right_sha256"] == digest
        assert "left_include_embedded_dex" not in result
        assert result["right_include_embedded_dex"] is True
        assert result["left_selected_modules"] == ["base"]
        assert result["right_selected_modules"] == ["base", "feature"]
        assert result["counts"] == {"added": 2, "removed": 0, "common": 1}
        assert {(row["path"], row["change"]) for row in result["items"]} == {
            (EMBEDDED, "added"),
            (ROOT, "added"),
        }


def test_aab_embedded_dex_keeps_missing_modules_and_expansion_budget(settings, embedded_bundle):
    path, entries = embedded_bundle
    with closing(DroidAscService(settings)) as service:
        missing = load(service, path, module=["does-not-exist"], include_embedded_dex=True)
        for result in (
            service.query_artifact(missing, operation="artifact_inventory"),
            service.query_dex_session(missing, operation="info", offset=0, limit=100),
        ):
            assert (result["status"], result["code"]) == ("error", "module_not_found"), result

        budget = len(entries[BASE]) + len(entries[EMBEDDED]) - 1
        normal = load(service, path, max_uncompressed_bytes=budget)
        assert code_paths(service, normal) == {"Loracle/Base;": BASE}
        expanded = load(service, path, max_uncompressed_bytes=budget, include_embedded_dex=True)
        rejected = service.query_dex_session(expanded, operation="info", offset=0, limit=100)
        assert (rejected["status"], rejected["code"]) == ("error", "container_limit"), rejected
        assert service.close_artifact(expanded)["closed"]


def test_duplicate_embedded_class_only_blocks_combined_code_scope(settings, tmp_path):
    path = tmp_path / "duplicate.aab"
    data = standard_dex("Base")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(BASE, data)
        archive.writestr(EMBEDDED, data)
    archive_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    dex_sha = hashlib.sha256(data).hexdigest()

    with closing(DroidAscService(settings)) as service:
        normal = load(service, path)
        assert code_paths(service, normal) == {"Loracle/Base;": BASE}
        expanded = load(service, path, include_embedded_dex=True)
        rejected = service.query_dex_session(expanded, operation="info", offset=0, limit=10)
        assert (rejected["status"], rejected["code"]) == ("error", "duplicate_class"), rejected

        children = []
        for entry in (BASE, EMBEDDED):
            child = service.open_dex_entry(expanded, entry)
            assert child["status"] == "ok", child
            assert child["dex_origin"] == {
                "container_sha256": archive_sha,
                "entry_path": entry,
                "entry_sha256": dex_sha,
            }
            children.append(child["analysis_id"])
        assert len(set(children)) == 2
        assert service.close_artifact(expanded)["closed"]
        for child in children:
            classes = service.query_dex_session(child, operation="list_classes", offset=0, limit=10)
            assert classes["status"] == "ok", classes
            assert [row["class_name"] for row in classes["items"]] == ["Loracle/Base;"]


def test_opt_in_embedded_dex_is_aab_only(settings, tmp_path):
    path = tmp_path / "ordinary.apk"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes.dex", standard_dex("Base"))
    with closing(DroidAscService(settings)) as service:
        assert load(service, path, include_embedded_dex=False)
        invalid = service.load_artifact(
            str(path), max_uncompressed_bytes=1024**2, include_embedded_dex=True
        )
        assert (invalid["status"], invalid["code"]) == ("error", "invalid_query"), invalid


@pytest.mark.anyio
async def test_aab_embedded_dex_option_and_scope_over_stdio(tmp_path, embedded_bundle):
    path, _ = embedded_bundle
    endpoint = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env={
            **os.environ,
            "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
            "DROIDASC_MCP_TOOL_PROFILE": "artifact",
            "DROIDASC_MCP_JAVA": "java-must-not-run",
        },
    )
    async with Client(endpoint) as client:

        async def call(tool, **arguments):
            reply = await client.call_tool(tool, arguments)
            assert not reply.is_error and reply.structured_content is not None, reply
            return reply.structured_content

        listed = {tool.name: tool for tool in (await client.list_tools()).tools}
        schema = listed["load_artifact"].input_schema
        option = schema["properties"]["include_embedded_dex"]
        assert option["type"] == "boolean" and option["default"] is False
        assert "include_embedded_dex" not in schema["required"]

        handle = await call("load_artifact", path=str(path), module="*", include_embedded_dex=True)
        key = handle["analysis_id"]
        summary = await call("apk_get_summary", analysis_id=key)
        assert (summary["status"], summary["coverage"]) == ("ok", UNION_SCOPE), summary
        assert {(row["path"], row["module"]) for row in summary["items"]} == {
            (BASE, "base"),
            (EMBEDDED, "base"),
            (ROOT, "feature"),
        }
        classes = await call("apk_list_classes", analysis_id=key, class_scope="all")
        assert {row["class_name"]: row["path"] for row in classes["items"]} == {
            "Loracle/Base;": BASE,
            "Loracle/Embedded;": EMBEDDED,
            "Loracle/Root;": ROOT,
        }
        assert (await call("close_artifact", analysis_id=key))["closed"]
