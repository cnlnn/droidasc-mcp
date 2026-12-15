"""Scoped DEX members preserve independent snapshots and original ZIP evidence."""

import base64
import hashlib
import io
import json
import os
import sys
import zipfile
from contextlib import closing

import pytest
from mcp import Client, StdioServerParameters
from test_integration import http_endpoint as http_endpoint
from test_large_multidex import standard_dex
from test_native_dex041 import shared_container

from droidasc_mcp.service import DroidAscService


def digest(data):
    return hashlib.sha256(data).hexdigest()


def origin(parent, path, data):
    return {"entry_path": path, "container_sha256": parent, "entry_sha256": digest(data)}


def make_archive(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def test_member_uses_parent_snapshot_and_individual_expansion_budget(settings, tmp_path):
    path = tmp_path / "code.apk"
    selected = standard_dex("First")
    other = standard_dex("Second")
    make_archive(path, {"classes.dex": selected, "classes2.dex": other})
    original_digest = digest(path.read_bytes())
    with closing(DroidAscService(settings)) as service:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=len(selected))
        assert parent["status"] == "ok", parent
        assert parent["sha256"] == original_digest
        key = parent["analysis_id"]
        make_archive(path, {"classes.dex": other})
        assert digest(path.read_bytes()) != original_digest
        child = service.open_dex_entry(key, "classes.dex")
        assert child["status"] == "ok", child
        assert child["dex_origin"] == origin(original_digest, "classes.dex", selected)
        assert child["sha256"] == digest(selected)
        assert service.close_artifact(key)["closed"]
        row = service.query_dex_session(
            child["analysis_id"], operation="list_classes", offset=0, limit=10
        )
        assert row["status"] == "ok" and row["total"] == 1, row
        assert row["items"][0]["class_name"] == "Loracle/First;"
        assert row["sources"][0]["container_entry"] == "classes.dex"
        assert row["dex_origin"] == child["dex_origin"]
        assert service.sessions.reserved == 0


def test_aab_member_respects_module_selection(settings, tmp_path):
    path = tmp_path / "modular.aab"
    base, feature = standard_dex("Base"), standard_dex("Feature")
    feature_path = "feature/dex/classes.dex"
    asset_path, root_path = "base/assets/marker.dex", "base/root/marker.dex"
    excluded = (
        feature_path,
        "feature/assets/marker.dex",
        "Feature/dex/classes.dex",
        "BUNDLE-METADATA/info/marker.dex",
        "base/unclassified/marker.dex",
    )
    make_archive(
        path,
        {
            "base/dex/classes.dex": base,
            asset_path: feature,
            root_path: feature,
            **dict.fromkeys(excluded, feature),
        },
    )
    with closing(DroidAscService(settings)) as service:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        key = parent["analysis_id"]
        for entry_path in excluded:
            result = service.open_dex_entry(key, entry_path)
            assert result["status"] == "error" and "analysis_id" not in result, result
        assert len(service.sessions.entries) == 1 and service.sessions.reserved == 0
        for entry_path in (asset_path, root_path):
            child = service.open_dex_entry(key, entry_path)
            assert child["status"] == "ok", child
            assert child["dex_origin"] == origin(parent["sha256"], entry_path, feature)
            assert service.close_artifact(child["analysis_id"])["closed"]
        feature_parent = service.load_artifact(
            str(path), module=["feature"], max_uncompressed_bytes=1024**2
        )
        child = service.open_dex_entry(feature_parent["analysis_id"], feature_path)
        assert child["status"] == "ok", child
        assert child["dex_origin"] == origin(parent["sha256"], feature_path, feature)


def test_unique_nested_aar_member_retains_virtual_path(settings, tmp_path):
    nested = io.BytesIO()
    data = standard_dex("Nested")
    entry, virtual = "payload/classes.dex", "classes.jar!/payload/classes.dex"
    with zipfile.ZipFile(nested, "w") as jar:
        jar.writestr(entry, data)
    path = tmp_path / "library.aar"
    make_archive(path, {"classes.jar": nested.getvalue()})
    with closing(DroidAscService(settings)) as service:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        key = parent["analysis_id"]
        summary = service.query_artifact(key, operation="artifact_inventory", include_summary=True)
        assert virtual in summary["dex_entries"]
        child = service.open_dex_entry(key, virtual)
        assert child["status"] == "ok", child
        assert child["dex_origin"] == origin(parent["sha256"], virtual, data)
        classes = service.query_dex_session(
            child["analysis_id"], operation="list_classes", class_scope="all", offset=0, limit=10
        )
        assert classes["status"] == "ok", classes
        assert classes["dex_origin"] == child["dex_origin"]
        assert [(row["class_name"], row["path"]) for row in classes["items"]] == [
            ("Loracle/Nested;", virtual)
        ]


def test_corrupt_member_crc_cannot_publish_a_child(settings, tmp_path):
    path = tmp_path / "bad-crc.apk"
    data = standard_dex("Corrupt")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes.dex", data)
        archive.writestr("classes2.dex", standard_dex("Good"))
    content = bytearray(path.read_bytes())
    start = content.find(data)
    assert start >= 0
    content[start + len(data) - 1] ^= 1
    path.write_bytes(content)
    with closing(DroidAscService(settings)) as service:
        load = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        assert load["status"] == "ok", load
        parent = load["analysis_id"]
        rejected = service.open_dex_entry(parent, "classes.dex")
        assert rejected["status"] == "error" and "analysis_id" not in rejected, rejected
        assert service.sessions.reserved == 0 and len(service.sessions.entries) == 1
        good = service.open_dex_entry(parent, "classes2.dex")
        assert good["status"] == "ok", good


def test_revision_readbacks_keep_each_selected_member(settings, tmp_path):
    path = tmp_path / "revision.apk"
    left_path, right_path = "classes.dex", "classes2.dex"
    left, right = standard_dex("First"), standard_dex("Second")
    make_archive(path, {left_path: left, right_path: right})
    with closing(DroidAscService(settings)) as service:
        parent = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        key = parent["analysis_id"]
        a = service.open_dex_entry(key, left_path)["analysis_id"]
        b = service.open_dex_entry(key, right_path)["analysis_id"]
        assert service.close_artifact(key)["closed"]
        left_origin, right_origin = (
            origin(parent["sha256"], left_path, left),
            origin(parent["sha256"], right_path, right),
        )
        classes = service.diff_artifact_classes(a, b)
        assert classes["status"] == "ok", classes
        assert (classes["left_dex_origin"], classes["right_dex_origin"]) == (
            left_origin,
            right_origin,
        )
        methods = service.diff_dex_sessions(a, b, kind="method")
        assert methods["status"] == "ok", methods
        assert (methods["old_dex_origin"], methods["new_dex_origin"]) == (left_origin, right_origin)
        assert {
            methods["old_sources"][0]["container_entry"],
            methods["new_sources"][0]["container_entry"],
        } == {left_path, right_path}


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_selected_aab_asset_and_root_dex_handoff_keeps_parent_scope(
    transport, tmp_path, request, monkeypatch
):
    path = tmp_path / "module.aab"
    assets = {
        "base/assets/marker.dex": ("Asset", "asset"),
        "base/root/marker.dex": ("Root", "resource"),
    }
    members = {member: standard_dex(name) for member, (name, _) in assets.items()}
    make_archive(
        path,
        {
            "base/dex/classes.dex": standard_dex("Base"),
            "feature/assets/marker.dex": standard_dex("Feature"),
            **members,
        },
    )
    container_sha = digest(path.read_bytes())
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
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
            reply = await client.call_tool(tool, params)
            assert not reply.is_error, reply
            return reply.structured_content

        parent = await call("load_artifact", path=str(path))
        parent_id = parent["analysis_id"]
        assert parent["sha256"] == container_sha
        before = await call("apk_list_classes", analysis_id=parent_id)
        assert before["selected_modules"] == ["base"]
        assert [row["class_name"] for row in before["items"]] == ["Loracle/Base;"]

        inventory = await call("apk_list_entries", analysis_id=parent_id, scope="selected_modules")
        discovered = {row["path"]: (row["kind"], row["module"]) for row in inventory["items"]}
        assert discovered == {
            "base/dex/classes.dex": ("dex", "base"),
            **{member: (kind, "base") for member, (_, kind) in assets.items()},
        }
        children = {}
        for member in sorted(discovered.keys() & assets.keys()):
            child = await call("apk_open_dex_entry", analysis_id=parent_id, path=member)
            assert child["status"] == "ok", child
            assert child["dex_origin"] == origin(container_sha, member, members[member])
            assert child["sha256"] == digest(members[member])
            children[member] = child["analysis_id"]
        assert (await call("apk_list_classes", analysis_id=parent_id))["items"] == before["items"]
        assert (await call("close_artifact", analysis_id=parent_id))["closed"]

        for member, child_id in children.items():
            class_name = f"Loracle/{assets[member][0]};"
            page = await call("apk_list_classes", analysis_id=child_id)
            assert [row["class_name"] for row in page["items"]] == [class_name]
            assert page["sources"][0]["container_entry"] == member
            outline = await call(
                "apk_get_class_outline", analysis_id=child_id, class_name=class_name
            )
            assert outline["status"] == "ok", outline
            assert outline["dex_origin"] == origin(container_sha, member, members[member])
            assert (await call("close_artifact", analysis_id=child_id))["closed"]


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_member_041_physical_origin_binds_all_logical_headers(
    transport, tmp_path, request, monkeypatch
):
    path = tmp_path / "shared.apk"
    member = "assets/two headers.dex"
    physical = shared_container(("A", "B"), "forward")
    make_archive(path, {member: physical})
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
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
            reply = await client.call_tool(tool, params)
            assert not reply.is_error, reply
            return reply.structured_content

        parent = await call("load_artifact", path=str(path))
        child = await call("apk_open_dex_entry", analysis_id=parent["analysis_id"], path=member)
        assert child["status"] == "ok", child
        expected = origin(digest(path.read_bytes()), member, physical)
        key = child["analysis_id"]
        assert child["dex_origin"] == expected and child["sha256"] == digest(physical)
        assert child["dex_count"] == 1
        assert (await call("close_artifact", analysis_id=parent["analysis_id"]))["closed"]

        entries = await call("apk_list_entries", analysis_id=key, kind="dex")
        assert entries["dex_origin"] == expected
        assert [(row["path"], row["size_bytes"]) for row in entries["items"]] == [
            (member, len(physical))
        ]
        raw = await call("apk_get_resource_content", analysis_id=key, path=member, decode_xml=False)
        assert raw["dex_origin"] == expected and raw["encoding"] == "base64"
        assert base64.b64decode(raw["content"]) == physical

        classes = await call("apk_list_classes", analysis_id=key)
        assert classes["status"] == "ok" and classes["dex_origin"] == expected, classes
        assert [item["class_name"] for item in classes["items"]] == ["Loracle/A;", "Loracle/B;"]
        assert len(classes["sources"]) == 2
        assert all(
            source["container_entry"] == member and source["sha256"] == digest(physical)
            for source in classes["sources"]
        )
        assert len({source["logical_header_offset"] for source in classes["sources"]}) == 2
        [resource] = (await client.read_resource(f"droidasc://session/{key}/sources")).contents
        assert json.loads(resource.text)["dex_origin"] == expected
        assert (await call("close_artifact", analysis_id=key))["closed"]
