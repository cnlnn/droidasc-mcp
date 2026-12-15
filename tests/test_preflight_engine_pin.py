"""Release preflight checks packaged dependency metadata rather than checkout defaults."""

import importlib
import io
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

SHA = "1" * 40


@pytest.fixture
def preflight(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("preflight_engine_pin")


def requirement(preflight, sha):
    return (
        f"droidasc @ git+{preflight.SOURCE_URL}@{sha}#subdirectory={preflight.SOURCE_SUBDIRECTORY}"
    )


def artifact(path, *requirements):
    metadata = "Metadata-Version: 2.4\nName: droidasc-mcp\nVersion: 1\n"
    metadata += "".join(f"Requires-Dist: {value}\n" for value in requirements) + "\n"
    if path.suffix == ".whl":
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("droidasc_mcp-1.dist-info/METADATA", metadata)
    else:
        with tarfile.open(path, "w:gz") as archive:
            member = tarfile.TarInfo("droidasc_mcp-1/PKG-INFO")
            payload = metadata.encode()
            member.size = len(payload)
            archive.addfile(member, io.BytesIO(payload))
    return path


@pytest.mark.parametrize("suffix", (".whl", ".tar.gz"))
def test_uses_exact_archive_pin(preflight, tmp_path, suffix):
    candidate = artifact(tmp_path / f"candidate{suffix}", requirement(preflight, SHA), "mcp>=2")
    assert preflight.engine_pin(candidate) == SHA


@pytest.mark.parametrize("value", ("droidasc==1", "droidasc @ git+https://other.invalid/fork@tag"))
def test_does_not_resolve_an_unreviewed_dependency(preflight, tmp_path, value):
    with pytest.raises(ValueError, match="immutable, reviewed"):
        preflight.engine_pin(artifact(tmp_path / "candidate.whl", value))


def test_rejects_ambiguous_pins(preflight, tmp_path, monkeypatch, capsys):
    old = artifact(tmp_path / "old.whl", requirement(preflight, SHA))
    new = artifact(tmp_path / "new.tar.gz", requirement(preflight, "2" * 40))
    monkeypatch.setattr(sys, "argv", ["preflight", str(old), str(new)])
    monkeypatch.setattr(preflight, "check_public_pin", lambda _: pytest.fail("must not fetch"))
    with pytest.raises(SystemExit, match="1"):
        preflight.main()
    assert "disagree" in capsys.readouterr().err


def test_fetches_exact_commit_and_checks_package_without_git_config(preflight, monkeypatch):
    calls = []
    monkeypatch.setenv("GIT_CONFIG_COUNT", "3")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "a-user-config-with-a-rewrite")
    monkeypatch.setattr(
        preflight.subprocess, "run", lambda argv, **entry: calls.append((argv, entry))
    )
    preflight.check_public_pin(SHA)
    assert len(calls) == 3
    assert calls[1][0][-5:] == ["--quiet", "--depth=1", "--no-tags", preflight.SOURCE_URL, SHA]
    assert calls[2][0][-1] == f"FETCH_HEAD:{preflight.SOURCE_SUBDIRECTORY}/pyproject.toml"
    assert calls[0][0][2] == calls[1][0][2] == calls[2][0][2]
    assert "GIT_CONFIG_COUNT" not in calls[1][1]["env"]
    assert calls[1][1]["env"]["GIT_CONFIG_GLOBAL"] == preflight.os.devnull
    assert calls[1][1]["env"]["GIT_TERMINAL_PROMPT"] == "0"
