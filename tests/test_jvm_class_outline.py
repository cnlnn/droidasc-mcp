import hashlib
import re
import shutil
import struct
import subprocess
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from mcp import Client

from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.config import Settings
from droidasc_mcp.jvm_outline import class_outline
from droidasc_mcp.server import build_server


def packed(shape, *values):
    return struct.pack(">" + shape, *values)


def minimal_class(*, count=0, internal_name=b"demo/C", extra_pool=b"", extra_slots=0):
    def utf(value):
        return b"\x01" + packed("H", len(value)) + value

    fields = () if not count else tuple(utf(f"text{i:04}".encode()) for i in range(count))
    return b"".join(
        (
            packed("IHHH", 0xCAFEBABE, 0, 52, 6 + count + extra_slots),
            utf(internal_name),
            b"\x07\x00\x01",
            utf(b"java/lang/Object"),
            b"\x07\x00\x03",
            utf(b"Ldemo/" + b"A" * 100 + b";"),
            *fields,
            extra_pool,
            packed("HHHHH", 0x0021, 2, 4, 0, count),
            *(packed("HHHH", 1, 6 + i, 5, 0) for i in range(count)),
            packed("HH", 0, 0),
        )
    )


def outline(data, **options):
    return class_outline(
        data, **{"section": "all", "offset": 0, "limit": 10, "maximum": 262144, **options}
    )


def archive(path, elements):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in elements.items():
            zf.writestr(name, payload)


def test_outline_validates_declaration_boundaries_and_modified_utf8():
    # U+10400 is represented by the surrogate pair D801 DC00 in class files.
    data = minimal_class(
        internal_name=b"demo/\xed\xa0\x81\xed\xb0\x80",
        count=2,
        extra_pool=b"\x05" + b"\0" * 8,
        extra_slots=2,
    )
    parsed = outline(data, section="fields", offset=1, limit=1)
    assert parsed["binary_name"] == "demo.\U00010400"
    assert parsed["superclass"] == "java/lang/Object"
    assert parsed["items"][0]["declaration_index"] == 1 and parsed["total"] == 2
    assert parsed["has_more"] is False
    for length in range(10, len(data)):
        with pytest.raises(ArchiveError) as exc:
            outline(data[:length])
        assert exc.value.code == "invalid_jvm_class"
    for bad in (
        minimal_class() + b"\x00",
        minimal_class(extra_pool=b"\x05" + b"\0" * 8, extra_slots=1),
        minimal_class(extra_pool=b"\xff", extra_slots=1),
        minimal_class(internal_name=b"demo/\xf0\x90\x90\x80"),
        minimal_class(internal_name=b"demo/\xed\xa0\x81"),
    ):
        with pytest.raises(ArchiveError) as exc:
            outline(bad)
        assert exc.value.code == "invalid_jvm_class"


@pytest.mark.anyio
async def test_outline_byte_bounded_pages_and_rejection_without_jvm(tmp_path, settings):
    member = "demo/C.class"
    jar = tmp_path / "library.jar"
    data = minimal_class(count=27)
    archive(jar, {member: data, "demo/Bad.class": minimal_class()[:-1]})
    cfg = replace(
        settings,
        allowed_roots=(tmp_path,),
        java_executable="must-not-run-java",
        smali_home=None,
        max_output_bytes=2100,
        tool_profile="artifact",
    )
    async with Client(build_server(cfg)) as cli:

        async def run(tool, **args):
            output = await cli.call_tool(tool, args)
            assert not output.is_error, output
            return output.structured_content

        digest = await run("load_artifact", path=str(jar), max_uncompressed_bytes=1024 * 1024)
        assert digest["status"] == "ok", digest
        key = {"analysis_id": digest["analysis_id"]}

        async def get(path=member, **opts):
            return await run("apk_get_jvm_class_outline", **key, path=path, **opts)

        assert (await get("demo/Missing.class"))["code"] == "entry_not_found"
        assert (await get("demo/Bad.class"))["code"] == "invalid_jvm_class"
        assert (await get("../" + member))["code"] == "unsafe_entry"
        assert (await get("demo/not_a_class.txt"))["code"] == "invalid_query"
        page = await get(section="fields", limit=100)
        seen = []
        assert page["page_limited_by"] == "response_bytes"
        while True:
            assert page["section_counts"]["fields"] == 27
            assert page["class_sha256"] == hashlib.sha256(data).hexdigest()
            seen += [row["name"] for row in page["items"]]
            if not page["has_more"]:
                break
            assert page["next_offset"] == len(seen) > page["offset"]
            page = await get(section="fields", limit=100, offset=page["next_offset"])
        assert seen == [f"text{i:04}" for i in range(27)]
        assert (await get(section="methods"))["items"] == []
        assert (await get(section="fields", offset=30))["next_offset"] is None


@pytest.mark.anyio
async def test_real_jvm_outline_matches_javap_for_nested_class_origins(tmp_path, settings):
    java = Path(Settings.from_env().java_executable or shutil.which("java") or "java")

    def companion(name):
        return java.with_name(name + java.suffix)

    javac = companion("javac") if companion("javac").is_file() else shutil.which("javac")
    javap = companion("javap") if companion("javap").is_file() else shutil.which("javap")
    if not javac or not javap:
        pytest.skip("JDK tools needed for the independent verifier, not for the outline")
    version = subprocess.run(
        [javac, "-version"], capture_output=True, text=True, check=True, timeout=10
    )
    if (
        not (major := re.search(r"\bjavac (\d+)", version.stdout + version.stderr))
        or int(major[1]) < 17
    ):
        pytest.skip("JDK 17+ needed to compile sealed and record verification fixtures")
    source = Path(__file__).parent / "fixtures/java/jvm_source/outline/Sample.java"
    classes = tmp_path / "classes"
    subprocess.run([javac, "--release", "17", "-d", classes, source], check=True, timeout=20)
    original = {file.relative_to(classes).as_posix(): file for file in classes.rglob("*.class")}
    jar, aar = tmp_path / "fixture.jar", tmp_path / "fixture.aar"
    archive(jar, {name: file.read_bytes() for name, file in original.items()})
    archive(aar, {"libs/fixture.jar": jar.read_bytes()})
    cfg = replace(
        settings,
        allowed_roots=(tmp_path,),
        smali_home=None,
        tool_profile="artifact",
        java_executable="must-not-run-java",
    )
    async with Client(build_server(cfg)) as cli:

        async def run(tool, **args):
            output = await cli.call_tool(tool, args)
            assert not output.is_error, output
            assert output.structured_content["status"] == "ok", output
            return output.structured_content

        opened = await run("load_artifact", path=str(aar), max_uncompressed_bytes=1024 * 1024)
        key = {"analysis_id": opened["analysis_id"]}
        rows = (await run("apk_list_classes", **key, class_scope="jvm"))["items"]
        assert len(rows) == 3 and {row["path"] for row in rows} == {
            "libs/fixture.jar!/" + member for member in original
        }
        for row in rows:
            path = row["path"]
            result = await run("apk_get_jvm_class_outline", **key, path=path)
            current = original[result["class_entry"]]
            assert result["container_entry"] == "libs/fixture.jar"
            assert result["class_sha256"] == hashlib.sha256(current.read_bytes()).hexdigest()
            javap_view = subprocess.check_output(
                [javap, "-p", "-s", current], text=True, timeout=20
            )
            descriptors = re.findall(r"^\s*descriptor: (.+)$", javap_view, re.MULTILINE)
            assert [
                row["descriptor"] for row in result["items"] if row["kind"] in {"fields", "methods"}
            ] == descriptors
            members = [
                (r["name"], r["descriptor"], r["has_code"])
                for r in result["items"]
                if r["kind"] == "methods"
            ]
            if current.name == "Sample.class":
                assert ("overloaded", "(I)I", True) in members
                assert ("overloaded", "(Ljava/lang/String;)I", True) in members
                assert ("declaredOnly", "()Ljava/lang/Object;", False) in members
                assert ("\U00010400", "()V", True) in members
                assert result["section_counts"]["nest_members"] == 2
                assert result["section_counts"]["interfaces"] == 2
                assert result["section_counts"]["permitted_subclasses"] == 1
            elif current.name == "Sample$Pair.class":
                assert result["nest_host"] == "example/outline/Sample"
                components = [r for r in result["items"] if r["kind"] == "record_components"]
                assert [r["name"] for r in components] == ["names", "count"]
                assert components[0]["generic_signature"] == "Ljava/util/List<Ljava/lang/String;>;"
            else:
                assert result["superclass"] == "example/outline/Sample"
                assert ("declaredOnly", "()Ljava/lang/Object;", True) in members
