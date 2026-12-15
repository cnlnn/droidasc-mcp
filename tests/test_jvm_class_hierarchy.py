"""Follow supplied ClassFile declarations without using a host classpath."""

import hashlib
import zipfile
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from mcp import Client
from test_aab_proto_manifest import call
from test_jvm_class_outline import archive, packed

from droidasc_mcp.server import build_server

OBJECT = "java/lang/Object"
ANNOTATION = "java/lang/annotation/Annotation"


def classfile(name, parent=OBJECT, interfaces=(), flags=0x0021):
    names = [name, *([parent] if parent else []), *interfaces]
    pool = []
    for value in names:
        text = value.encode()
        pool.extend((b"\x01" + packed("H", len(text)) + text, b"\x07" + packed("H", len(pool) + 1)))
    return b"".join(
        (
            packed("IHHH", 0xCAFEBABE, 0, 52, len(pool) + 1),
            *pool,
            packed("HHHH", flags, 2, 4 if parent else 0, len(interfaces)),
            *(packed("H", 2 * (i + (3 if parent else 2))) for i in range(len(interfaces))),
            packed("HHH", 0, 0, 0),
        )
    )


def classes():
    return {
        name + ".class": classfile(name, parent, interfaces, flags)
        for name, parent, interfaces, flags in (
            ("demo/App", "demo/Base", ("demo/Left", "demo/Right", "other/Dependency"), 0x21),
            ("demo/Base", OBJECT, ("demo/Left",), 0x21),
            ("demo/Left", OBJECT, ("demo/Top",), 0x601),
            ("demo/Right", OBJECT, ("demo/Top",), 0x601),
            ("demo/Top", OBJECT, (), 0x601),
            ("demo/Mark", OBJECT, (ANNOTATION,), 0x2601),
            (ANNOTATION, OBJECT, (), 0x601),
            (OBJECT, None, (), 0x21),
        )
    }


@pytest.mark.anyio
async def test_hierarchy_paging_and_origins_use_only_explicit_jar(settings, tmp_path):
    platform, other = tmp_path / "platform.jar", tmp_path / "other.jar"
    contents = classes()
    # Neither an adjacent JAR nor a versioned copy is a substitute for a base entry.
    dep = classfile("other/Dependency", flags=0x601)
    contents.update(
        {
            "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\r\nClass-Path: other.jar\r\n"
            b"Multi-Release: true\r\n\r\n",
            "META-INF/versions/11/other/Dependency.class": dep,
            "moved/Dependency.class": dep,
        }
    )
    archive(platform, contents)
    archive(other, {"other/Dependency.class": dep})
    original = hashlib.sha256(platform.read_bytes()).hexdigest()
    cfg = replace(settings, java_executable="must-not-start-java", max_output_bytes=1900)
    async with Client(build_server(cfg)) as client:
        tool = next(
            tool
            for tool in (await client.list_tools()).tools
            if tool.name == "apk_get_jvm_class_outline"
        )
        assert tool.input_schema["properties"]["section"]["default"] == "all"
        validator = Draft202012Validator(tool.output_schema)
        loaded = await call(
            client, "load_artifact", path=str(platform), max_uncompressed_bytes=1024**2
        )
        assert loaded["status"] == "ok" and loaded["sha256"] == original
        key = {"analysis_id": loaded["analysis_id"]}

        async def outline(path, **options):
            result = await call(client, "apk_get_jvm_class_outline", **key, path=path, **options)
            validator.validate(result)
            return result

        path = "demo/App.class"
        detailed = await outline(path)
        assert [row["internal_name"] for row in detailed["items"]] == [
            "demo/Left",
            "demo/Right",
            "other/Dependency",
        ]
        assert "type_kind" not in detailed and detailed["section"] == "all"
        offset, rows, byte_limited = 0, [], False
        while offset is not None:
            result = await outline(path, section="hierarchy", offset=offset, limit=100)
            assert result["status"] == "ok" and result["offset"] == len(rows), result
            assert result["section"] == "hierarchy" and result["type_kind"] == "class"
            assert result["coverage"] == "declared_class_hierarchy_in_base_jar_entries"
            assert result["runtime_resolution"] == "not_performed"
            assert result["crc_verified"] and result["external_type_count"] == 1
            assert result["total"] == 8 and result["artifact_sha256"] == original
            assert result["class_sha256"] == hashlib.sha256(contents[path]).hexdigest()
            assert result["class_entry"] == path and result["superclass"] == "demo/Base"
            byte_limited |= result.get("page_limited_by") == "response_bytes"
            rows.extend(result["items"])
            offset = result["next_offset"]
            assert offset == (len(rows) if result["has_more"] else None)
        assert byte_limited
        assert [
            (row["relation"], row["from_internal_name"], row["internal_name"], row["depth"])
            for row in rows
        ] == [
            ("superclass", "demo/App", "demo/Base", 1),
            ("implemented_interface", "demo/App", "demo/Left", 1),
            ("implemented_interface", "demo/App", "demo/Right", 1),
            ("implemented_interface", "demo/App", "other/Dependency", 1),
            ("superclass", "demo/Base", OBJECT, 2),
            ("implemented_interface", "demo/Base", "demo/Left", 1),
            ("superinterface", "demo/Left", "demo/Top", 2),
            ("superinterface", "demo/Right", "demo/Top", 2),
        ]
        for row in rows:
            entry = row["internal_name"] + ".class"
            if entry in contents:
                assert row["definition_resolution"] == "supplied" and row["class_entry"] == entry
                assert row["crc_verified"] and row["class_size_bytes"] == len(contents[entry])
                assert row["class_sha256"] == hashlib.sha256(contents[entry]).hexdigest()
            else:
                assert row["definition_resolution"] == "external"
                assert "class_entry" not in row and "class_sha256" not in row
        mark = await outline("demo/Mark.class", section="hierarchy")
        assert mark["type_kind"] == "annotation" and mark["superclass"] is None
        assert mark["classfile_superclass"] == OBJECT
        [edge] = mark["items"]
        assert edge["relation"] == "superinterface" and edge["internal_name"] == ANNOTATION
        source = await outline("demo/Top.class", section="hierarchy")
        assert source["type_kind"] == "interface" and source["items"] == []
        assert source["superclass"] is None and source["classfile_superclass"] == OBJECT
        base = await outline(OBJECT + ".class", section="hierarchy")
        assert base["items"] == [] and base["classfile_superclass"] is None
        assert not base["has_more"] and base["next_offset"] is None
        assert (await outline(path, section="hierarchy", offset=10))["items"] == []
        assert (await outline("other/Dependency.class", section="hierarchy"))[
            "code"
        ] == "entry_not_found"
        for invalid in ("META-INF/versions/11/other/Dependency.class", "module-info.class"):
            ignored = await outline(invalid, section="hierarchy")
            assert ignored["status"] == "not_applicable"
            assert ignored["code"] == "jvm_hierarchy_not_applicable"
        assert await outline(path) == detailed
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(platform.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_hierarchy_rejects_conflicting_declarations_even_after_page(settings, tmp_path):
    jar = tmp_path / "conflicting.jar"
    contents = classes() | {
        "bad/CycleOne.class": classfile("bad/CycleOne", "bad/CycleTwo"),
        "bad/CycleTwo.class": classfile("bad/CycleTwo", "bad/CycleOne"),
        "bad/Dup.class": classfile("bad/Dup", interfaces=("demo/Top", "demo/Top")),
        "bad/Kind.class": classfile("bad/Kind", "demo/Top"),
        "bad/Alias.class": classfile("bad/Real"),
        "bad/TargetAlias.class": classfile("bad/TargetAlias", "bad/Alias"),
        "bad/Final.class": classfile("bad/Final", flags=0x31),
        "bad/ExtendsFinal.class": classfile("bad/ExtendsFinal", "bad/Final"),
        "bad/Annotation.class": classfile("bad/Annotation", flags=0x2021),
        "bad/Interface.class": classfile("bad/Interface", "demo/Base", flags=0x601),
        "bad/Empty.class": classfile("bad/Empty", None),
        "bad/Truncated.class": classfile("bad/Truncated")[:-1],
    }
    archive(jar, contents)
    cfg = replace(settings, java_executable="must-not-start-java")
    async with Client(build_server(cfg)) as client:
        loaded = await call(client, "load_artifact", path=str(jar), max_uncompressed_bytes=1024**2)
        assert loaded["status"] == "ok", loaded
        key = {"analysis_id": loaded["analysis_id"]}
        for path in contents:
            if not path.startswith("bad/") or path == "bad/Final.class":
                continue
            result = await call(
                client,
                "apk_get_jvm_class_outline",
                **key,
                path=path,
                section="hierarchy",
                offset=50,
                limit=1,
            )
            assert result["status"] == "error" and result["code"] == "invalid_jvm_class", result
            assert "items" not in result
        assert (await call(client, "close_artifact", **key))["closed"]

        with pytest.warns(UserWarning, match="Duplicate name"):
            duplicate = tmp_path / "duplicate.jar"
            with zipfile.ZipFile(duplicate, "w") as archive_file:
                archive_file.writestr("demo/Top.class", contents["demo/Top.class"])
                archive_file.writestr("demo/Top.class", contents["demo/Top.class"])
        rejected = await call(
            client, "load_artifact", path=str(duplicate), max_uncompressed_bytes=1024**2
        )
        assert rejected["status"] == "error" and rejected["code"] == "duplicate_entry", rejected
