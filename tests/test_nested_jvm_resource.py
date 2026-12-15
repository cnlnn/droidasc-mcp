"""Physical JVM origins can be passed directly to a handle-bound raw read."""

import base64
import hashlib
import io
import zipfile

import pytest
from mcp import Client

from droidasc_mcp import archive_worker
from droidasc_mcp.server import build_server

MEMBER = "p/C.class"
JAR = "libs/example.jar"
ORIGIN = f"{JAR}!/{MEMBER}"
PAYLOAD = b"\xca\xfe\xba\xbe" + bytes(range(256)) * 25


def zip_bytes(rows, compression=zipfile.ZIP_DEFLATED):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=compression) as archive:
        for name, data in rows:
            archive.writestr(name, data)
    return stream.getvalue()


def artifact(path, jar, *extra):
    path.write_bytes(
        zip_bytes([("AndroidManifest.xml", b'<manifest package="fixture"/>'), (JAR, jar), *extra])
    )
    return path


async def call(client, name, **arguments):
    reply = await client.call_tool(name, arguments)
    assert not reply.is_error and reply.structured_content is not None, reply
    return reply.structured_content


@pytest.mark.anyio
async def test_nested_jvm_origin_hands_off_to_exact_raw_bytes(settings, tmp_path):
    path = artifact(tmp_path / "library.aar", zip_bytes([(MEMBER, PAYLOAD)]))
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(settings)) as client:
        opened = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        classes = await call(client, "apk_list_classes", **key, class_scope="jvm", query="p.C")
        assert classes["total"] == 1 and classes["items"][0]["path"] == ORIGIN
        selector = {**key, "path": classes["items"][0]["path"]}
        full = await call(client, "apk_get_resource_content", **selector)
        assert full["status"] == "ok" and full["content_complete"] and full["crc_verified"]
        assert full["artifact_sha256"] == original and full["path"] == ORIGIN
        assert full["decoding_status"] == "not_requested" and full["encoding"] == "base64"
        assert base64.b64decode(full["content"], validate=True) == PAYLOAD
        for requested in (997, 140_000):
            collected, offset = bytearray(), 0
            while offset is not None:
                page = await call(
                    client,
                    "apk_get_resource_content",
                    **selector,
                    max_bytes=requested,
                    byte_offset=offset,
                )
                assert page["path"] == ORIGIN and page["artifact_sha256"] == original
                assert page["returned_bytes"] > 0
                collected.extend(base64.b64decode(page["content"], validate=True))
                offset = page["next_byte_offset"]
                assert offset is None or offset == len(collected)
            assert bytes(collected) == PAYLOAD
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
@pytest.mark.parametrize("separator", ["/", "\\"], ids=["zip-path", "windows-selector"])
async def test_nested_resource_scope_budget_and_literal_root_paths(settings, tmp_path, separator):
    jar = zip_bytes([(MEMBER, PAYLOAD), ("note.txt", b"not a JVM class")])
    path = artifact(tmp_path / "ordinary.aar", jar)
    literal = artifact(tmp_path / "literal.aar", jar, (ORIGIN, b"literal top-level entry"))
    selector = ORIGIN.replace("/", separator)
    async with Client(build_server(settings)) as client:
        handles = []
        for fixture, budget in (
            (path, len(jar) - 1),
            (path, len(jar)),
            (path, len(jar) + len(PAYLOAD)),
            (literal, len(jar)),
        ):
            opened = await call(
                client, "load_artifact", path=str(fixture), max_uncompressed_bytes=budget
            )
            handles.append(opened["analysis_id"])
        low, jar_only, good, exact = handles
        for handle in (low, jar_only):
            limited = await call(
                client, "apk_get_resource_content", analysis_id=handle, path=selector
            )
            assert limited["status"] == "error" and limited["code"] == "container_limit"
        bounded = await call(client, "apk_get_resource_content", analysis_id=good, path=selector)
        assert bounded["status"] == "ok" and bounded["crc_verified"] and bounded["path"] == ORIGIN
        for unsupported in (f"{JAR}!/note.txt", f"{JAR}!/inner.jar!/{MEMBER}"):
            row = await call(
                client,
                "apk_get_resource_content",
                analysis_id=good,
                path=unsupported.replace("/", separator),
            )
            assert row["status"] == "not_applicable" and row["code"] == "entry_not_found"
        rooted_leaf = await call(
            client,
            "apk_get_resource_content",
            analysis_id=good,
            path=f"{JAR}!/C:/{MEMBER}".replace("/", separator),
        )
        assert rooted_leaf["status"] == "error" and rooted_leaf["code"] == "unsafe_entry"
        root = await call(client, "apk_get_resource_content", analysis_id=exact, path=selector)
        assert root["status"] == "ok" and root["crc_verified"]
        assert root["content"] == "literal top-level entry" and root["path"] == ORIGIN
        for handle in handles:
            assert (await call(client, "close_artifact", analysis_id=handle))["closed"]


@pytest.mark.anyio
async def test_nested_read_keeps_inner_entry_validations(settings, tmp_path):
    with pytest.warns(UserWarning, match="Duplicate name"):
        jars = {"duplicate_entry": zip_bytes([(MEMBER, PAYLOAD), (MEMBER, b"ambiguous")])}
    jars["unsafe_entry"] = zip_bytes([(MEMBER, PAYLOAD), ("../ignored.txt", b"invalid path")])
    async with Client(build_server(settings)) as client:
        for expected, jar in jars.items():
            path = artifact(tmp_path / f"{expected}.aar", jar)
            opened = await call(
                client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2
            )
            key = {"analysis_id": opened["analysis_id"]}
            row = await call(client, "apk_get_resource_content", **key, path=ORIGIN)
            assert row["status"] == "error" and row["code"] == expected
            assert (await call(client, "close_artifact", **key))["closed"]


def test_nested_read_is_not_enabled_for_stateless_archive_reads(tmp_path):
    path = artifact(tmp_path / "archive.apk", zip_bytes([(MEMBER, PAYLOAD)]))
    result = archive_worker.analyze(
        {
            "apk_path": str(path),
            "allowed_roots": [str(tmp_path)],
            "max_input_bytes": 1024**2,
            "max_page_size": 100,
            "query": {
                "operation": "read_entry",
                "entry_path": ORIGIN,
                "nested_jar_budget": 1024**2,
            },
        }
    )
    assert result["status"] == "not_applicable" and result["code"] == "entry_not_found"


def checked_read(path):
    return archive_worker.analyze(
        {
            "apk_path": str(path),
            "allowed_roots": [str(path.parent)],
            "max_input_bytes": 1024**2,
            "max_page_size": 100,
            "expected_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "query": {
                "operation": "read_entry",
                "entry_path": ORIGIN,
                "nested_jar_budget": 1024**2,
            },
        }
    )


@pytest.mark.parametrize("corrupt_layer", ["outer", "inner"])
def test_full_nested_read_preserves_both_zip_crc_checks(tmp_path, corrupt_layer):
    jar = zip_bytes([(MEMBER, PAYLOAD)], zipfile.ZIP_STORED)
    changed = b"!" + PAYLOAD[1:]
    if corrupt_layer == "inner":
        jar = jar.replace(PAYLOAD, changed, 1)
    outer = zip_bytes([(JAR, jar)], zipfile.ZIP_STORED)
    if corrupt_layer == "outer":
        outer = outer.replace(PAYLOAD, changed, 1)
    path = tmp_path / "crc.aar"
    path.write_bytes(outer)
    result = checked_read(path)
    assert result["status"] == "error" and result["code"] == "invalid_archive"
    assert "content" not in result


def test_nested_content_is_not_published_after_snapshot_changes(tmp_path, monkeypatch):
    path = artifact(tmp_path / "snapshot.aar", zip_bytes([(MEMBER, PAYLOAD)]))
    read = archive_worker._nested_class_resource

    def mutate_after_read(*args):
        result = read(*args)
        assert result["crc_verified"]
        with path.open("r+b") as output:
            output.write(b"!")
        return result

    monkeypatch.setattr(archive_worker, "_nested_class_resource", mutate_after_read)
    result = checked_read(path)
    assert result["status"] == "error" and result["code"] == "input_changed"
    assert "content" not in result
