"""An ordinary APK asset must not be mistaken for a selected Java archive."""

import base64
import hashlib
import io
import os
import sys
import zipfile

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_jvm_class_outline import minimal_class
from test_large_multidex import standard_dex

from droidasc_mcp.server import build_server

OPAQUE_PATH = "assets/metadata.jar"
OPAQUE_BYTES = b"plain archive asset; not bytecode\n"
CLASS_PATH = "oracle/Inventory.class"
TARGET = "Loracle/Target;"


def write_zip(destination, files):
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in files:
            archive.writestr(zipfile.ZipInfo(name), content)


def apk(path, *extras):
    write_zip(path, [("classes.dex", standard_dex("Target")), *extras])
    return path


def jar(data):
    stream = io.BytesIO()
    write_zip(stream, [(CLASS_PATH, data)])
    return stream.getvalue()


async def call(client, tool, **params):
    response = await client.call_tool(tool, params)
    assert response.structured_content is not None, response
    return response.structured_content


async def open_artifact(client, path):
    return await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)


def checked(result):
    assert result["status"] == "ok", result
    return result


@pytest.mark.anyio
async def test_opaque_jar_named_asset_preserves_dex_mcp_workflow(tmp_path):
    path = apk(tmp_path / "opaque.apk", (OPAQUE_PATH, OPAQUE_BYTES))
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    endpoint = StdioServerParameters(
        command=sys.executable,
        args=["-m", "droidasc_mcp"],
        env={
            **os.environ,
            "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path),
            "DROIDASC_MCP_TOOL_PROFILE": "artifact",
        },
        cwd=str(tmp_path),
    )
    async with Client(endpoint) as client:
        opened = checked(await open_artifact(client, path))
        assert opened["sha256"] == sha256
        key = {"analysis_id": opened["analysis_id"]}
        summary = checked(await call(client, "apk_get_summary", **key))
        assert summary["sha256"] == sha256
        assert summary["entry_count"] == 2 and summary["dex_entries"] == ["classes.dex"]
        assert summary["jvm_class_count"] == 0
        default = checked(await call(client, "apk_list_classes", **key))
        assert [row["class_name"] for row in default["items"]] == [TARGET]
        all_classes = checked(await call(client, "apk_list_classes", class_scope="all", **key))
        assert [(row["kind"], row["class_name"], row["path"]) for row in all_classes["items"]] == [
            ("dex_class", TARGET, "classes.dex")
        ]
        jvm = checked(await call(client, "apk_list_classes", class_scope="jvm", **key))
        assert jvm["total"] == 0 and jvm["items"] == []
        outline = checked(await call(client, "apk_get_class_outline", class_name=TARGET, **key))
        assert outline["class_name"] == TARGET
        refs = checked(
            await call(client, "apk_find_string_references", value="value-Target", **key)
        )
        [site] = refs["items"]
        assert refs["total"] == 1 and site["caller"] == TARGET + "->hello()Ljava/lang/String;"
        assets = checked(await call(client, "apk_list_entries", kind="asset", **key))
        assert [(row["kind"], row["path"]) for row in assets["items"]] == [("asset", OPAQUE_PATH)]
        raw = checked(await call(client, "apk_get_resource_content", path=OPAQUE_PATH, **key))
        assert raw["path"] == OPAQUE_PATH and raw["content_complete"] and raw["crc_verified"]
        assert not raw["decoded"] and raw["content"].encode(raw["encoding"]) == OPAQUE_BYTES
        nested = await call(
            client, "apk_get_jvm_class_outline", path=f"{OPAQUE_PATH}!/{CLASS_PATH}", **key
        )
        assert nested["status"] != "ok" and "class_sha256" not in nested, nested
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha256


@pytest.mark.anyio
async def test_valid_nested_jar_keeps_exact_class_origin_and_bytes(tmp_path, settings):
    good_path = "assets/library.jar"
    origin = f"{good_path}!/{CLASS_PATH}"
    payload = minimal_class(internal_name=b"oracle/Inventory")
    path = apk(tmp_path / "mixed.apk", (OPAQUE_PATH, OPAQUE_BYTES), (good_path, jar(payload)))
    async with Client(build_server(settings)) as client:
        key = {"analysis_id": checked(await open_artifact(client, path))["analysis_id"]}
        classes = checked(await call(client, "apk_list_classes", class_scope="all", **key))
        assert {(row["kind"], row["path"], row["class_name"]) for row in classes["items"]} == {
            ("dex_class", "classes.dex", TARGET),
            ("jvm_class", origin, "Loracle/Inventory;"),
        }
        summary = checked(await call(client, "apk_get_summary", **key))
        assert summary["entry_count"] == 3 and summary["jvm_class_count"] == 1
        outline = checked(await call(client, "apk_get_jvm_class_outline", path=origin, **key))
        assert outline["binary_name"] == "oracle.Inventory"
        assert (outline["container_entry"], outline["class_entry"]) == (good_path, CLASS_PATH)
        assert outline["class_sha256"] == hashlib.sha256(payload).hexdigest()
        content = checked(await call(client, "apk_get_resource_content", path=origin, **key))
        assert content["crc_verified"] and content["content_complete"]
        assert base64.b64decode(content["content"], validate=True) == payload
        assert (await call(client, "close_artifact", **key))["closed"]


@pytest.mark.anyio
async def test_required_archives_and_corrupt_zip_layers_remain_errors(tmp_path, settings):
    corrupt_outer = tmp_path / "broken.apk"
    corrupt_outer.write_bytes(b"Not an archive")
    required = apk(tmp_path / "required.aar", ("classes.jar", OPAQUE_BYTES))
    broken_jar = jar(minimal_class(internal_name=b"oracle/Inventory"))[:-22]
    corrupt_inner = apk(tmp_path / "bad-nested.apk", (OPAQUE_PATH, broken_jar))
    bad_crc = apk(tmp_path / "bad-crc.apk", (OPAQUE_PATH, OPAQUE_BYTES))
    bad_crc.write_bytes(bad_crc.read_bytes().replace(OPAQUE_BYTES, b"!" + OPAQUE_BYTES[1:], 1))
    async with Client(build_server(settings)) as client:
        for path in (corrupt_outer, required):
            result = await open_artifact(client, path)
            assert result["status"] == "error" and result["code"] == "invalid_artifact", result
            assert "analysis_id" not in result
        for path in (corrupt_inner, bad_crc):
            opened = checked(await open_artifact(client, path))
            key = {"analysis_id": opened["analysis_id"]}
            summary = await call(client, "apk_get_summary", **key)
            assert summary["status"] == "error" and summary["code"] == "invalid_archive", summary
            classes = await call(client, "apk_list_classes", class_scope="all", **key)
            assert classes["status"] == "error" and classes["code"] == "invalid_archive", classes
            outlined = await call(client, "apk_get_class_outline", class_name=TARGET, **key)
            assert outlined["status"] == "error" and outlined["code"] == "invalid_container", (
                outlined
            )
            assert (await call(client, "close_artifact", **key))["closed"]
