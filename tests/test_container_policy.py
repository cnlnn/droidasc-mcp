"""Artifact load validates its request without loading the archive worker."""

import subprocess
import sys

import pytest

from droidasc_mcp.archive_errors import ArchiveError
from droidasc_mcp.container_policy import module_selection, validate_budget


@pytest.mark.parametrize("kind", ["apk", "dex", "jar", "aar", "aab", "apks", "xapk", "zip"])
def test_module_is_optional_but_selects_only_aab(kind):
    assert module_selection(kind, None) is None
    if kind == "aab":
        assert module_selection(kind, "*") == "*"
    else:
        with pytest.raises(ArchiveError) as caught:
            module_selection(kind, "*")
        assert caught.value.code == "invalid_query"
        assert str(caught.value) == "module requires an AAB name, 1-100 distinct names, or *"


def test_aab_module_order_exact_names_and_count():
    assert module_selection("aab", "base-x_2.0") == "base-x_2.0"
    entries = [f"module{index:03}" for index in reversed(range(100))]
    assert module_selection("aab", entries) == entries[::-1]
    assert entries[0] == "module099"


@pytest.mark.parametrize(
    "selection",
    [
        ".",
        "..",
        "x/y",
        "na\u00efve",
        ["*"],
        ["base", "base"],
        [],
        [f"module{index}" for index in range(101)],
        True,
    ],
)
def test_invalid_aab_module_selection_has_the_original_error(selection):
    with pytest.raises(ArchiveError) as caught:
        module_selection("aab", selection)
    assert caught.value.code == "invalid_query"
    assert str(caught.value) == "module requires an AAB name, 1-100 distinct names, or *"


def test_budget_bounds_and_validation(settings):
    assert validate_budget(1, settings) == 1
    assert validate_budget(settings.max_apk_bytes, settings) == settings.max_apk_bytes
    for invalid in (True, 1.0, "1", 0, -1, settings.max_apk_bytes + 1):
        with pytest.raises(ValueError) as caught:
            validate_budget(invalid, settings)
        assert str(caught.value) == (
            "max_uncompressed_bytes must be positive and within the input byte limit"
        )


def test_containers_still_exports_the_shared_validators():
    from droidasc_mcp import containers

    assert containers.module_selection is module_selection
    assert containers.validate_budget is validate_budget


def test_fresh_parent_process_does_not_import_archive_modules_on_load(apk_file):
    script = """
import sys
from contextlib import closing
from pathlib import Path

from droidasc_mcp.config import Settings
from droidasc_mcp.service import DroidAscService

path = Path(sys.argv[1])
archive_modules = {"droidasc_mcp.containers", "droidasc_mcp.archive_worker"}
assert not archive_modules.intersection(sys.modules)
with closing(DroidAscService(Settings(allowed_roots=(path.parent,)))) as service:
    result = service.load_artifact(str(path))
    assert result["status"] == "ok" and result["artifact_type"] == "apk", result
    assert not archive_modules.intersection(sys.modules)
    assert service.close_artifact(result["analysis_id"])["closed"]
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(apk_file)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr
