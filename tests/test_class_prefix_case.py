"""Opt-in folded class prefixes preserve declaration identity and pagination."""

import hashlib
import os
import sys
import zipfile

import pytest
from mcp import Client, StdioServerParameters
from test_aab_proto_manifest import call
from test_integration import http_endpoint as http_endpoint
from test_large_multidex import standard_dex


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_class_prefix_case_on_artifact_handle(transport, request, tmp_path, monkeypatch):
    mixed = tmp_path / "class-prefix.aar"
    with zipfile.ZipFile(mixed, "w") as archive:
        archive.writestr("classes.dex", standard_dex("Alpha"))
        archive.writestr("classes2.dex", standard_dex("alphaInner"))
        archive.writestr("classes3.dex", standard_dex("NotAlpha"))
        archive.writestr("classes4.dex", standard_dex("\u00c4lpha"))
        archive.writestr("classes5.dex", standard_dex("\u212ailo"))
        archive.writestr("oracle/Alpha.class", b"jvm class path only")
        archive.writestr("oracle/alphaJvm.class", b"jvm class path only")
    jar = tmp_path / "class-prefix.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("oracle/Alpha.class", b"jvm class path only")
    digest = hashlib.sha256(mixed.read_bytes()).hexdigest()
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
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        mode = tools["apk_list_classes"].input_schema["properties"]["prefix_case_sensitive"]
        assert mode["type"] == "boolean" and mode["default"] is True
        opened = await call(
            client, "load_artifact", path=str(mixed), max_uncompressed_bytes=1024**2
        )
        assert opened["status"] == "ok" and opened["sha256"] == digest
        analysis = {"analysis_id": opened["analysis_id"]}

        async def query(**args):
            page = await call(client, "apk_list_classes", **analysis, **args)
            assert page["status"] == "ok" and page["artifact_sha256"] == digest
            return page

        upper = "ORACLE.ALPHA"
        lower = "oracle.Alpha"
        case = {"prefix_case_sensitive": False}
        fold = {"prefix": upper, **case}
        assert (await query(prefix=lower))["items"] == [
            {"class_name": "Loracle/Alpha;", "dex_entry": "classes.dex"}
        ]
        assert (await query(prefix=upper, case_sensitive=False))["total"] == 0
        assert (await query(prefix="LORACLE/ALPHA", **case))["total"] == 2
        first = await query(**fold, limit=1)
        assert first["total"] == 2 and first["next_offset"] == 1 and first["has_more"]
        second = await query(**fold, limit=1, offset=1)
        assert second["next_offset"] is None and not second["has_more"]
        dex_rows = first["items"] + second["items"]
        assert dex_rows == [
            {"class_name": "Loracle/Alpha;", "dex_entry": "classes.dex"},
            {"class_name": "Loracle/alphaInner;", "dex_entry": "classes2.dex"},
        ]
        assert (await query(**fold, class_scope="dex", offset=2))["items"] == []
        assert (await query(prefix="ALPHA", **case))["total"] == 0
        assert (await query(prefix="LORACLE/ALPHA;", **case))["items"] == dex_rows[:1]
        assert (await query(prefix="ORACLE.\u00e4LPHA", **case))["items"] == [
            {"class_name": "Loracle/\u00c4lpha;", "dex_entry": "classes4.dex"}
        ]
        assert (await query(prefix="oracle.KILO", **case))["items"] == [
            {"class_name": "Loracle/\u212ailo;", "dex_entry": "classes5.dex"}
        ]
        assert (await query(query="Alpha", case_sensitive=False))["total"] == 3
        assert (await query(**fold, query="ALPHA", case_sensitive=False))["items"] == dex_rows
        assert (await query(**fold, query="Alpha", case_sensitive=True))["items"] == dex_rows[:1]
        assert (await query(prefix=upper, query="Alpha", case_sensitive=False))["total"] == 0

        jvm_rows = await query(**fold, class_scope="jvm")
        assert jvm_rows["class_scope"] == "jvm" and jvm_rows["total"] == 2
        assert [(row["class_name"], row["path"]) for row in jvm_rows["items"]] == [
            ("Loracle/Alpha;", "oracle/Alpha.class"),
            ("Loracle/alphaJvm;", "oracle/alphaJvm.class"),
        ]
        assert (await query(**fold, query="Alpha", case_sensitive=True, class_scope="jvm"))[
            "items"
        ] == jvm_rows["items"][:1]
        assert (await query(prefix=upper, case_sensitive=False, class_scope="jvm"))["total"] == 0
        mixed_rows = await query(**fold, query="alpha", class_scope="all")
        assert mixed_rows["total"] == 4
        assert [(row["class_name"], row["kind"], row["path"]) for row in mixed_rows["items"]] == [
            ("Loracle/Alpha;", "dex_class", "classes.dex"),
            ("Loracle/Alpha;", "jvm_class", "oracle/Alpha.class"),
            ("Loracle/alphaInner;", "dex_class", "classes2.dex"),
            ("Loracle/alphaJvm;", "jvm_class", "oracle/alphaJvm.class"),
        ]
        assert (await query(prefix=upper, case_sensitive=False, class_scope="all"))["total"] == 0

        jvm = await call(client, "load_artifact", path=str(jar), max_uncompressed_bytes=1024**2)
        jvm_id = {"analysis_id": jvm["analysis_id"]}
        jvm_auto = await call(client, "apk_list_classes", **jvm_id, **fold)
        assert jvm_auto["class_scope"] == "jvm" and jvm_auto["items"] == jvm_rows["items"][:1]
        assert (await call(client, "close_artifact", **jvm_id))["closed"]
        assert (await call(client, "close_artifact", **analysis))["closed"]
    assert hashlib.sha256(mixed.read_bytes()).hexdigest() == digest


@pytest.mark.anyio
async def test_prefix_keeps_selected_aab_and_prepared_dex_origins(settings, tmp_path):
    from droidasc_mcp.server import build_server

    bundle = tmp_path / "selected.aab"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("base/dex/classes.dex", standard_dex("Alpha"))
        archive.writestr("feature/dex/classes.dex", standard_dex("alphaFeature"))
        archive.writestr("excluded/dex/classes.dex", standard_dex("alphaHidden"))
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    async with Client(build_server(settings)) as client:
        handle = await call(
            client,
            "load_artifact",
            path=str(bundle),
            module=["base", "feature"],
            max_uncompressed_bytes=1024**2,
        )
        assert handle["sha256"] == digest
        key = {"analysis_id": handle["analysis_id"]}
        selector = {**key, "prefix": "ORACLE.ALPHA", "prefix_case_sensitive": False}
        expected = [
            ("Loracle/Alpha;", "base/dex/classes.dex"),
            ("Loracle/alphaFeature;", "feature/dex/classes.dex"),
        ]
        for class_scope in ("auto", "all"):
            listing = await call(client, "apk_list_classes", **selector, class_scope=class_scope)
            assert listing["status"] == "ok" and listing["artifact_sha256"] == digest
            assert listing["total"] == 2
            if class_scope == "all":
                assert listing["selected_modules"] == ["base", "feature"]
                assert [(row["class_name"], row["path"]) for row in listing["items"]] == expected
            else:
                origins = {row["dex_entry"]: row["container_entry"] for row in listing["sources"]}
                assert [
                    (row["class_name"], origins[row["dex_entry"]]) for row in listing["items"]
                ] == expected
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == digest


def test_directory_prefix_folds_supplementary_class_names(tmp_path):
    from droidasc_mcp.class_directory import ClassDirectory

    directory = tmp_path / "classes.sqlite"
    uppercase, lowercase = "Lpkg/\U00010400Demo;", "Lpkg/\U00010428Demo;"
    with ClassDirectory(directory, budget=1024**2) as owner:
        owner.add([uppercase], "classes.dex")
        owner.add([lowercase], "classes2.dex")
    with ClassDirectory(directory) as owner:
        prefix = "Lpkg/\U00010428"
        assert owner.page(prefix, 0, 2) == (
            1,
            [{"class_name": lowercase, "dex_entry": "classes2.dex"}],
        )
        assert owner.page(prefix, 0, 2, prefix_case_sensitive=False) == (
            2,
            [
                {"class_name": uppercase, "dex_entry": "classes.dex"},
                {"class_name": lowercase, "dex_entry": "classes2.dex"},
            ],
        )
