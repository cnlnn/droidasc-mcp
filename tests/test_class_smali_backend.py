"""Exact whole-class Baksmali from one physically selected DEX."""

import hashlib
import os
import shutil
import struct
import subprocess
import zipfile
import zlib
from dataclasses import replace

import pytest
from conftest import assemble_smali
from dex041_fixture import dex041_container

from droidasc_mcp.config import Settings
from droidasc_mcp.dex_container import expand
from droidasc_mcp.method_backend import render_class_smali
from droidasc_mcp.worker_errors import DroidAscError

OWNER = "Lclasssmali/Exact;"
SUFFIX = "Lclasssmali/ExactSuffix;"

EXACT = r"""
.class public Lclasssmali/Exact;
.super Ljava/lang/Object;
.source "Fixture.java"
.implements Ljava/lang/Runnable;

.annotation runtime Lclasssmali/Marker;
    nested = .subannotation Lclasssmali/Nested;
        name = "original nested value"
    .end subannotation
    things = {"alpha", "beta"}
.end annotation

.field private static final value:I = 0x2a
    .annotation build Lclasssmali/FieldTag;
        enclosing = Lclasssmali/Exact;
    .end annotation
.end field
.field private static final zLast:I = 0x1

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public run()V
    .registers 1
    return-void
.end method

.method public overloaded(I)V
    .registers 2
    return-void
.end method

.method public overloaded(IJLjava/lang/String;)V
    .registers 6
    .param p4, "text"
        .annotation runtime Lclasssmali/ParameterTag;
        .end annotation
    .end param
    .line 42
    :try_start
    const/4 v0, 0x0
    invoke-static {v0}, Lclasssmali/Exact;->values(I)[I
    :try_end
    return-void
    .catch Ljava/lang/Exception; {:try_start .. :try_end} :handler
    :handler
    move-exception v0
    return-void
.end method

.method public static values(I)[I
    .registers 2
    new-array v0, p0, [I
    fill-array-data v0, :payload
    return-object v0
    :payload
    .array-data 4
        0x10203
        -0x1
    .end array-data
.end method
"""


@pytest.fixture(scope="session")
def class_smali_inputs(tmp_path_factory):
    control = tmp_path_factory.mktemp("class-smali-control")
    (control / "ExactSuffix.smali").write_text(
        f".class public {SUFFIX}\n.super Ljava/lang/Object;\n", encoding="ascii"
    )
    source = tmp_path_factory.mktemp("class-smali-exact")
    (source / "Exact.smali").write_text(EXACT, encoding="ascii")
    (source / "ExactSuffix.smali").write_text(
        f".class public {SUFFIX}\n.super Ljava/lang/Object;\n", encoding="ascii"
    )
    return assemble_smali(tmp_path_factory, (control, source))


@pytest.fixture
def optional_class_smali_settings(settings):
    configured = Settings.from_env()
    java = configured.java_executable or shutil.which("java")
    if configured.smali_home is None or java is None:
        pytest.skip("Configure the optional Smali/JDK backend")
    return replace(
        settings,
        smali_home=configured.smali_home,
        java_executable=java,
        dexlib_home=configured.dexlib_home,
    )


def bundle_for(tmp_path, *files):
    path = tmp_path / "class-smali.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for i, data in enumerate(files, 1):
            archive.writestr(f"classes{i if i > 1 else ''}.dex", data)
    return path


def workspace(tmp_path, name):
    path = tmp_path / name
    path.mkdir()
    return path


def read_uleb(data, pos):
    value = 0
    for shift in range(0, 35, 7):
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return pos, value
    raise AssertionError("Generated fixture has an invalid ULEB128")


@pytest.mark.parametrize("debug", [False, True])
def test_whole_exact_class_matches_baksmali_cli(
    tmp_path, optional_class_smali_settings, class_smali_inputs, debug
):
    settings = optional_class_smali_settings
    path = bundle_for(tmp_path, *(dex.read_bytes() for dex in class_smali_inputs))
    result, text = render_class_smali(
        settings, path, "classes2.dex", OWNER, debug, workspace(tmp_path, "render")
    )
    version = result.pop("backend_version")
    assert isinstance(version, str) and version
    assert result == {
        "status": "ok",
        "backend": "dexlib2-baksmali",
        "format": "smali",
        "debug_info": debug,
        "class_name": OWNER,
    }

    jars = os.pathsep.join(map(str, sorted((settings.smali_home / "lib").glob("*.jar"))))
    oracle = tmp_path / "baksmali-cli"
    subprocess.run(
        [
            str(settings.java_executable),
            "-cp",
            jars,
            "com.android.tools.smali.baksmali.Main",
            "disassemble",
            "--debug-info",
            str(debug).lower(),
            str(class_smali_inputs[1]),
            "-o",
            str(oracle),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    assert text == (oracle / "classsmali" / "Exact.smali").read_bytes().decode("utf-8")
    for expected in (
        ".class public Lclasssmali/Exact;",
        ".super Ljava/lang/Object;",
        ".implements Ljava/lang/Runnable;",
        ".field private static final value:I = 0x2a",
        ".annotation build Lclasssmali/FieldTag;",
        ".subannotation Lclasssmali/Nested;",
        'name = "original nested value"',
        ".end field",
        "overloaded(I)V",
        "overloaded(IJLjava/lang/String;)V",
        ".param p4",
        ".annotation runtime Lclasssmali/ParameterTag;",
        ".catch Ljava/lang/Exception;",
        ".array-data 4",
    ):
        assert expected in text
    assert (".line 42" in text) is debug and (SUFFIX not in text)
    if debug:
        rebuilt = tmp_path / "rebuilt.dex"
        subprocess.run(
            [
                str(settings.java_executable),
                "-cp",
                jars,
                "com.android.tools.smali.smali.Main",
                "assemble",
                str(tmp_path / "render" / "class.smali"),
                "-o",
                str(rebuilt),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        assert rebuilt.is_file()


def test_class_smali_rejects_wrong_member_duplicate_and_over_budget(
    tmp_path, optional_class_smali_settings, class_smali_inputs
):
    settings = optional_class_smali_settings
    normal = [dex.read_bytes() for dex in class_smali_inputs]
    duplicated = bytearray(normal[1])
    count, table = struct.unpack_from("<II", duplicated, 96)
    assert count == 2
    duplicated[table + 32 : table + 36] = duplicated[table : table + 4]

    duplicate_field, duplicate_method = bytearray(normal[1]), bytearray(normal[1])
    (class_data,) = struct.unpack_from("<I", duplicate_field, table + 24)
    pos = class_data
    counts = []
    for _ in range(4):
        pos, count = read_uleb(duplicate_field, pos)
        counts.append(count)
    assert counts[:3] == [2, 0, 2]
    for _ in range(2):
        pos, _ = read_uleb(duplicate_field, pos)
    assert 0 < duplicate_field[pos] < 0x80
    duplicate_field[pos] = 0  # Reuse the first field index.
    for _ in range(5):
        pos, _ = read_uleb(duplicate_method, pos)
    assert 0 < duplicate_method[pos] < 0x80
    duplicate_method[pos] = 0  # Reuse the first direct method index.

    path = bundle_for(tmp_path, *normal, duplicated, duplicate_field, duplicate_method)
    for cfg, entry, code in (
        (settings, "classes.dex", "class_not_found"),
        (settings, "classes3.dex", "ambiguous_class_definition"),
        (settings, "classes4.dex", "duplicate_field_definition"),
        (settings, "classes5.dex", "duplicate_method_definition"),
        (replace(settings, max_output_bytes=512), "classes2.dex", "class_smali_limit"),
    ):
        root = workspace(tmp_path, code)
        result, text = render_class_smali(cfg, path, entry, OWNER, False, root)
        assert result["status"] == "error" and result["code"] == code, result
        assert text is None
        assert not (root / "class.smali").exists()


def test_class_smali_unconfigured_backend_is_explicit(settings, tmp_path):
    result, text = render_class_smali(
        settings, tmp_path / "not-opened.zip", "classes.dex", OWNER, False, tmp_path
    )
    assert result["status"] == "error" and result["code"] == "backend_unavailable"
    assert text is None


@pytest.mark.parametrize("invalid", ["opcode", "array_width", "annotation_value"])
def test_class_smali_names_decode_errors_and_removes_partial_text(
    tmp_path, optional_class_smali_settings, class_smali_inputs, invalid
):
    data = bytearray(class_smali_inputs[1].read_bytes())
    (table,) = struct.unpack_from("<I", data, 100)
    if invalid == "opcode":
        # The authored first direct method is the constructor, after two static fields.
        (pos,) = struct.unpack_from("<I", data, table + 24)
        for _ in range(11):
            pos, code_offset = read_uleb(data, pos)
        assert data[code_offset + 16] == 0x70  # invoke-direct
        data[code_offset + 16] = 0x73  # unused standard opcode
    elif invalid == "array_width":
        payload = bytes.fromhex("000304000200000003020100ffffffff")
        assert data.count(payload) == 1
        data[data.index(payload) + 2] = 3
    else:
        # A reserved encoded_value tag is discovered by Baksmali after the class prefix.
        (directory,) = struct.unpack_from("<I", data, table + 20)
        (annotation_set,) = struct.unpack_from("<I", data, directory)
        (annotation,) = struct.unpack_from("<I", data, annotation_set + 4)
        pos = annotation + 1
        for _ in range(3):
            pos, _ = read_uleb(data, pos)
        data[pos] = 0x01
    data[12:32] = hashlib.sha1(data[32:]).digest()
    struct.pack_into("<I", data, 8, zlib.adler32(data[12:]))

    path = bundle_for(tmp_path, data)
    root = workspace(tmp_path, "render")
    result, text = render_class_smali(
        optional_class_smali_settings, path, "classes.dex", OWNER, False, root
    )
    assert result["status"] == "error" and result["code"] == "invalid_class_smali", result
    assert text is None and not (root / "class.smali").exists()


def test_class_smali_file_io_error_is_not_a_decode_error(
    tmp_path, optional_class_smali_settings, class_smali_inputs
):
    path = bundle_for(tmp_path, class_smali_inputs[1].read_bytes())
    root = workspace(tmp_path, "render")
    occupied = root / "class.smali"
    occupied.write_bytes(b"not created by the renderer")
    with pytest.raises(DroidAscError, match="Configured Java bridge failed"):
        render_class_smali(optional_class_smali_settings, path, "classes.dex", OWNER, False, root)
    assert occupied.read_bytes() == b"not created by the renderer"


def test_class_smali_second_logical_041_member(tmp_path, optional_class_smali_settings):
    settings = optional_class_smali_settings
    if settings.dexlib_home is None:
        pytest.skip("Configure standalone dexlib2 for DEX 041 normalization")
    container = tmp_path / "input.dex"
    container.write_bytes(dex041_container(("A", "B"), shared_strings=True))
    views = expand(settings, container, workspace(tmp_path, "normalize"))
    assert views[1][1]["logical_header_offset"] > 120
    assert views[1][1]["normalization"] == "dexlib2_reencoded_standalone_040"
    path = bundle_for(tmp_path, *(view.read_bytes() for view, _ in views))
    selected, text = render_class_smali(
        settings, path, "classes2.dex", "Loracle/B;", False, workspace(tmp_path, "render")
    )
    assert selected["status"] == "ok", selected
    assert ".class public Loracle/B;" in text
    assert '"value-B"' in text and '"value-A"' not in text
