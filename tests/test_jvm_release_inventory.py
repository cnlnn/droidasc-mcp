"""Archive class inventory retains declared JVM release variants and physical paths."""

import hashlib
import io
import zipfile

import pytest
from mcp import Client

from droidasc_mcp.jvm_release import declares_multi_release
from droidasc_mcp.server import build_server

MANIFEST = "META-INF/MANIFEST.MF"
TRUE = b"Manifest-Version: 1.0\r\nMulti-Release: true\r\n\r\n"
CLASS = "org/example/Helper.class"
DESCRIPTOR = "Lorg/example/Helper;"


def write_archive(stream, entries):
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in entries.items():
            archive.writestr(path, data)


def versioned(version):
    return f"META-INF/versions/{version}/{CLASS}"


@pytest.mark.parametrize(
    ("manifest", "declared"),
    [
        (TRUE, True),
        (b"Manifest-Version: 1.0\rMULTI-Release: Tr\r Ue\r\r", True),
        (b"Manifest-Version: 1.0\nTitle: \xf0\x9f\n \x98\x80\nMulti-Release: True\n\n", True),
        (None, False),
        (b"Manifest-Version: 1.0\nMulti-Release: true\n", False),
        (b"Manifest-Version: 1.0\nMulti-Release: false\n\n", False),
        (b"Manifest-Version: 1.0\n\nName: x\nMulti-Release: true\n\n", False),
        (b"Manifest-Version: 1.0\nMulti-Release: false\nmulti-release: true\n\n", False),
        (b"Manifest-Version: 1.0\nMulti-Re\n lease: true\n\n", False),
        (b"Manifest-Version: 1.0\nMulti-Release: true\0\n\n", False),
        (b"Manifest-Version: 1.0\nTitle: \xff\nMulti-Release: true\n\n", False),
        (TRUE + (b"Name: a\r\nDigest: fixture\r\n\r\n" * 3000), False),
    ],
    ids=[
        "standard",
        "case-and-folding",
        "utf8-across-fold",
        "missing",
        "incomplete-main",
        "false",
        "per-entry-attribute",
        "ambiguous-duplicate",
        "malformed-name-fold",
        "nul",
        "invalid-utf8",
        "oversize",
    ],
)
def test_only_complete_valid_bounded_main_section_declares_release(manifest, declared):
    data = io.BytesIO()
    write_archive(data, {} if manifest is None else {MANIFEST: manifest})
    with zipfile.ZipFile(data) as archive:
        assert declares_multi_release(archive) is declared


def test_true_attribute_with_invalid_crc_does_not_declare_release():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(MANIFEST, TRUE)
    corrupt = data.getvalue().replace(TRUE, TRUE.replace(b"true", b"TrUe"), 1)
    with zipfile.ZipFile(io.BytesIO(corrupt)) as archive:
        assert declares_multi_release(archive) is False


async def call(client, tool, **args):
    reply = await client.call_tool(tool, args)
    assert not reply.is_error and reply.structured_content is not None, reply
    return reply.structured_content


async def load(client, path):
    handle = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
    assert handle["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    return handle["analysis_id"]


@pytest.mark.anyio
async def test_jar_package_search_and_diff_preserve_declared_variant_origins(settings, tmp_path):
    left, right = tmp_path / "left.jar", tmp_path / "right.jar"
    irrelevant = [versioned("09"), versioned(8), versioned("+10"), versioned(999999999999)]
    base = {
        MANIFEST: TRUE,
        CLASS: b"base physical member",
        **{name: b"ordinary archive name" for name in irrelevant},
    }
    write_archive(left, {**base, versioned(9): b"v9", versioned(10): b"v10"})
    write_archive(right, {**base, versioned(9): b"v9", versioned(11): b"v11"})

    async with Client(build_server(settings)) as client:
        left_id, right_id = await load(client, left), await load(client, right)
        args = {
            "analysis_id": left_id,
            "class_scope": "jvm",
            "prefix": "org.example.",
            "query": "Helper",
            "limit": 1,
        }
        pages, offset = [], 0
        while offset is not None:
            page = await call(client, "apk_list_classes", **args, offset=offset)
            assert page["total"] == 3 and page["jvm_decompilation"] is False
            pages.extend(page["items"])
            offset = page["next_offset"]
        assert {row.get("jvm_release", -1): row["path"] for row in pages} == {
            -1: CLASS,
            9: versioned(9),
            10: versioned(10),
        }
        assert all(row["class_name"] == DESCRIPTOR and row["kind"] == "jvm_class" for row in pages)
        assert all("logical_header_offset" not in row for row in pages)

        for scope in ("jvm", "all", "auto"):
            scoped = {"analysis_id": left_id, "class_scope": scope, "prefix": "org.example."}
            for query in ("org.example.Helper", "EXAMPLE.HELPER", DESCRIPTOR):
                found = await call(client, "apk_list_classes", **scoped, query=query)
                assert found["total"] == 3
                assert sorted(row["path"] for row in found["items"]) == sorted(
                    row["path"] for row in pages
                )
            wrong_case = await call(
                client, "apk_list_classes", **scoped, query="EXAMPLE.HELPER", case_sensitive=True
            )
            assert wrong_case["total"] == 0

        raw_search = await call(
            client,
            "apk_list_classes",
            analysis_id=left_id,
            class_scope="jvm",
            prefix="META-INF/versions/9/",
            query="Helper",
        )
        assert raw_search["items"] == [row for row in pages if row.get("jvm_release") == 9]
        all_rows = await call(client, "apk_list_classes", analysis_id=left_id, class_scope="jvm")
        controls = [row for row in all_rows["items"] if row["path"] in irrelevant]
        assert len(controls) == len(irrelevant)
        assert all(row["class_name"] == f"L{row['path'][:-6]};" for row in controls)
        assert all("jvm_release" not in row for row in controls)

        diff = await call(
            client,
            "apk_diff",
            left_analysis_id=left_id,
            right_analysis_id=right_id,
        )
        assert diff["counts"] == {"added": 1, "removed": 1, "common": 6}
        assert diff["behavior_comparison"] == "not_performed"
        assert {
            (row["change"], row["jvm_release"], row["path"], row["class_name"])
            for row in diff["items"]
        } == {
            ("removed", 10, versioned(10), DESCRIPTOR),
            ("added", 11, versioned(11), DESCRIPTOR),
        }
        for key in (left_id, right_id):
            assert (await call(client, "close_artifact", analysis_id=key))["closed"]


@pytest.mark.anyio
async def test_nested_release_manifest_is_local_to_its_jar(settings, tmp_path):
    primary = io.BytesIO()
    variant_path = f"META-INF/versions/9/{CLASS}"
    write_archive(primary, {MANIFEST: TRUE, variant_path: b"release variant"})
    plain = io.BytesIO()
    write_archive(plain, {variant_path: b"looks versioned but is not declared"})
    aar = tmp_path / "nested.aar"
    write_archive(
        aar,
        {
            "AndroidManifest.xml": b'<manifest package="fixture.nested"/>',
            "classes.jar": primary.getvalue(),
            "libs/plain.jar": plain.getvalue(),
            MANIFEST: TRUE,
            variant_path: b"AAR top-level non-JAR member",
        },
    )
    async with Client(build_server(settings)) as client:
        key = await load(client, aar)
        result = await call(client, "apk_list_classes", analysis_id=key, class_scope="jvm")
        rows = {row["path"]: row for row in result["items"]}
        first = rows[f"classes.jar!/{variant_path}"]
        assert first["class_name"] == DESCRIPTOR and first["jvm_release"] == 9
        for control in (variant_path, f"libs/plain.jar!/{variant_path}"):
            assert rows[control]["class_name"] == f"L{variant_path[:-6]};"
            assert "jvm_release" not in rows[control]
        assert (await call(client, "close_artifact", analysis_id=key))["closed"]
