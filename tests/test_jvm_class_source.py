import hashlib
import io
import os
import shutil
import subprocess
import zipfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from mcp import Client

from droidasc_mcp.config import Settings
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService

BASE = "example/handoff/Variant.class"
INNER = "example/handoff/Variant$Inner.class"
VERSIONED = "META-INF/versions/11/" + BASE
MANIFEST = b"Manifest-Version: 1.0\r\nMulti-Release: true\r\n\r\n"
FIXTURES = Path(__file__).parent / "fixtures" / "java" / "jvm_source"


def archive(path, elements):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in elements.items():
            zf.writestr(name, payload)


@pytest.fixture(scope="module")
def real_jvm_classes(tmp_path_factory):
    settings = Settings.from_env()
    java = settings.java_executable or shutil.which("java")
    sibling = Path(java).with_name("javac" + (".exe" if os.name == "nt" else "")) if java else None
    javac = sibling if sibling and sibling.is_file() else shutil.which("javac")
    if not settings.vineflower_jar or not javac:
        pytest.skip("Configure Vineflower and a JDK for JVM source acceptance")
    root = tmp_path_factory.mktemp("jvm-source")
    classes = {}
    for folder, release in (("base", "8"), ("v11", "11")):
        output = root / folder
        output.mkdir()
        subprocess.run(
            [javac, "--release", release, "-d", output, FIXTURES / folder / "Variant.java"],
            capture_output=True,
            check=True,
            timeout=20,
        )
        classes[BASE if release == "8" else VERSIONED] = (output / BASE).read_bytes()
        if release == "8":
            classes[INNER] = (output / INNER).read_bytes()
    return classes


@pytest.mark.anyio
async def test_jvm_source_handoff_uses_physical_variants_and_pages(tmp_path, real_jvm_classes):
    jar, aar = tmp_path / "lib.jar", tmp_path / "library.aar"
    archive(jar, {"META-INF/MANIFEST.MF": MANIFEST, **real_jvm_classes})
    archive(aar, {"classes.jar": jar.read_bytes()})
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,))
    async with Client(build_server(settings)) as cli:

        async def run(tool, **args):
            result = await cli.call_tool(tool, args)
            assert not result.is_error, result
            return result.structured_content

        for path, prefix in ((jar, ""), (aar, "classes.jar!/")):
            opened = await run("load_artifact", path=str(path))
            key = {"analysis_id": opened["analysis_id"]}
            rows = (await run("apk_list_classes", **key, class_scope="jvm"))["items"]
            assert {row["path"] for row in rows} == {prefix + name for name in real_jvm_classes}
            for member, name, major, marker in (
                (BASE, "Variant", 52, "release-eight"),
                (VERSIONED, "Variant", 55, "release-eleven"),
                (INNER, "Variant$Inner", 52, "exact-inner-member"),
            ):
                params = {**key, "path": prefix + member}
                page = await run("apk_get_jvm_class_source", **params)
                assert page["status"] == "ok" and marker in page["source"], page
                assert page["class_major_version"] == major
                assert page["binary_name"] == "example.handoff." + name
                assert page["class_entry"] == member
                assert page.get("jvm_release") == (11 if member == VERSIONED else None)
                assert page.get("container_entry") == ("classes.jar" if prefix else None)
                assert page["class_sha256"] == hashlib.sha256(real_jvm_classes[member]).hexdigest()
                assert page["artifact_sha256"] == opened["sha256"]
                assert page["source_sha256"] == hashlib.sha256(page["source"].encode()).hexdigest()
                if path == jar and member == BASE:
                    chunks = []
                    split = await run("apk_get_jvm_class_source", **params, limit=135)
                    while split["has_more"]:
                        chunks.append(split["source"])
                        assert split["source_sha256"] == page["source_sha256"]
                        assert split["next_offset"] == sum(map(len, chunks))
                        split = await run(
                            "apk_get_jvm_class_source",
                            **params,
                            limit=135,
                            offset=split["next_offset"],
                        )
                    assert "".join(chunks + [split["source"]]) == page["source"]
            assert (await run("close_artifact", **key))["closed"]


def test_jvm_source_exact_paths_precede_nested_and_validate_input(tmp_path):
    path = tmp_path / "mixed.aar"
    jar = "libs/example.jar"
    outer = b"\xca\xfe\xba\xbe\x00\x00\x00\x34\x00\x01"
    embedded = io.BytesIO()
    archive(embedded, {BASE: b"not a JVM class"})
    archive(path, {jar: embedded.getvalue(), jar + "!/" + BASE: outer, INNER: b"junk"})
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,), vineflower_jar=None)
    with closing(DroidAscService(settings)) as service:
        opened = service.load_artifact(str(path))
        assert opened["status"] == "ok", opened
        key = opened["analysis_id"]

        def run(name):
            return service.query_artifact(key, operation="jvm_class_source", entry_path=name)

        result = run(jar + "!/" + BASE)
        assert result["code"] == "backend_unavailable"
        assert result["class_sha256"] == hashlib.sha256(outer).hexdigest()
        assert result["class_entry"] == jar + "!/" + BASE and "container_entry" not in result
        assert run(INNER)["code"] == "invalid_jvm_class"
        assert run(BASE)["code"] == "entry_not_found"
        assert run("../" + BASE)["code"] == "unsafe_entry"
        assert run(jar + "!/another.jar!/" + BASE)["code"] == "entry_not_found"
        assert run(jar)["code"] == "invalid_query"
