"""Normal-site snapshot subprocesses and conservative pre-zipfile deferral."""

import hashlib
import json
import os
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


def make_apk(path, *, comment=b"", member_comment=b"", name="res/last"):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("classes.dex", b"dex\n035\0")
        archive.writestr("AndroidManifest.xml", b"manifest")
        for number in range(520):
            archive.writestr(f"assets/{number}.png", b"asset")
        info = zipfile.ZipInfo(name)
        info.comment = member_comment
        archive.writestr(info, b"other")
        archive.comment = comment


@pytest.mark.parametrize("variant", ["classic", "comment", "locator", "unicode", "short"])
def test_classic_eof_probe_defers_unproven_layouts(tmp_path, variant):
    from droidasc_mcp import snapshot_zip_census
    from droidasc_mcp.preparation_zip import PreparationZipFile

    source = tmp_path / "input.apk"
    if variant == "short":
        source.write_bytes(b"PK\x05\x06")
    else:
        make_apk(
            source,
            comment=b"comment" if variant == "comment" else b"",
            member_comment=(
                struct.pack("<4sLQL", b"PK\x06\x07", 0, 0, 2) if variant == "locator" else b""
            ),
            name="res/\u00e9" if variant == "unicode" else "res/last",
        )
    result = snapshot_zip_census.try_unloaded_classic_apk_census(source)
    if variant == "classic":
        with PreparationZipFile(source) as archive:
            assert result == (
                len(archive.inventory),
                1,
                False,
                True,
                archive.uncompressed_size,
                archive.largest_dex_size,
            )
    else:
        assert result is None


@pytest.mark.skipif(sys.platform != "linux", reason="The lean worker is Linux-only")
def test_real_normal_site_and_executable_pth_choose_distinct_paths(tmp_path):
    import droidasc_mcp

    root = tmp_path / "root"
    root.mkdir()
    venv = tmp_path / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(venv)],
        capture_output=True,
        check=True,
        timeout=15,
    )
    python = venv / "bin/python"
    site = next(venv.glob("lib/python*/site-packages"))
    module_dir = Path(droidasc_mcp.__file__).parent
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTHON", "DROIDASC_MCP_"))
    }
    env.update(PYTHONPATH=str(module_dir.parent), PYTHONNOUSERSITE="1")
    source = tmp_path / "input.apk"
    make_apk(source)

    def observe(label, source, *, valid=True):
        private_root = root / label
        private_root.mkdir()
        request = private_root / "request.json"
        request.write_text(
            json.dumps(
                {
                    "allowed_roots": [str(tmp_path)],
                    "max_input_bytes": 1 << 20,
                    "max_output_bytes": 1 << 20,
                    "path": str(source),
                    "reserved_input_bytes": source.stat().st_size,
                    "root": str(private_root),
                }
            ),
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                str(python),
                "-X",
                "importtime",
                str(module_dir / "worker_bootstrap.py"),
                "droidasc_mcp.analysis_session",
                str(request),
            ],
            cwd=private_root,
            env=env,
            capture_output=True,
            check=True,
            timeout=15,
        )
        body = json.loads(result.stdout)
        private = private_root / "input" / source.name
        assert not private.samefile(source) and private.read_bytes() == source.read_bytes()
        if valid:
            assert body["status"] == "ok"
            body["session"].pop("analysis_id")
            assert body["session"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        imports = {line.rsplit(b"|", 1)[-1].strip() for line in result.stderr.splitlines()}
        assert b"site" in imports
        return body, imports

    marker = tmp_path / "hook-marker"
    clean, clean_imports = observe("clean", source)
    assert b"zipfile" not in clean_imports
    assert b"droidasc_mcp._dexscan" in clean_imports
    hook_file = site / "report.pth"
    hook_file.write_text(
        f"import pathlib; pathlib.Path({str(marker)!r}).touch()\n", encoding="utf-8"
    )
    hook, hook_imports = observe("hook", source)
    assert marker.is_file() and b"zipfile" in hook_imports
    assert hook == clean

    hook_file.unlink()
    invalid = tmp_path / "not-a-zip.apk"
    invalid.write_bytes(b"no-zip" * 20)
    bad, bad_imports = observe("invalid", invalid, valid=False)
    assert b"zipfile" in bad_imports
    assert bad == {
        "status": "error",
        "code": "invalid_artifact",
        "message": "File is not a zip file",
    }
