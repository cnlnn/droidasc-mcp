"""Optional native preference must not skip Python executable path hooks."""

import os
import sys
import zipfile

import pytest

from droidasc_mcp import native_snapshot_site as startup

pytestmark = pytest.mark.skipif(
    sys.platform != "linux"
    or sys.implementation.name != "cpython"
    or not (3, 10) <= sys.version_info[:2] <= (3, 14),
    reason="CPython Linux native-preferred site compatibility",
)


@pytest.fixture
def scan(tmp_path, monkeypatch):
    monkeypatch.setattr(startup, "_worker_site_dirs", lambda env: [tmp_path])
    startup._pth_paths.cache_clear()
    startup._pth_entries.cache_clear()
    return lambda: startup.can_skip_python_site({})


def test_path_only_and_hidden_files_allow_preference(tmp_path, scan):
    (tmp_path / "normal.pth").write_bytes(b"# import xyz\nexample\n import xyz\n")
    (tmp_path / ".hidden.pth").write_bytes(b"import xyz\n")
    (tmp_path / "not-pth").write_bytes(b"import xyz\n")
    (tmp_path / "directory.pth").mkdir()
    assert scan()
    before = startup._pth_entries.cache_info()
    assert scan()
    assert startup._pth_entries.cache_info().hits == before.hits + 1
    assert startup._pth_entries.cache_info().misses == before.misses


def test_existing_hook_edit_preserves_directory_and_file_mtime(tmp_path, scan):
    hook = tmp_path / "existing.pth"
    hook.write_bytes(b"#mport\tx\n")
    assert scan()
    directory_time = tmp_path.stat().st_mtime_ns
    old = hook.stat()
    hook.write_bytes(b"import\tx\n")
    os.utime(hook, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert tmp_path.stat().st_mtime_ns == directory_time
    assert hook.stat().st_mtime_ns == old.st_mtime_ns
    assert not scan()


def test_add_and_remove_executable_symlink(tmp_path, scan):
    payload = tmp_path / "hook.txt"
    payload.write_bytes(b"import x\n")
    assert scan()
    hook = tmp_path / "active.pth"
    hook.symlink_to(payload)
    assert not scan()
    hook.unlink()
    assert scan()


def test_uncertain_startup_file_keeps_python(tmp_path, scan):
    os.mkfifo(tmp_path / "unsafe.pth")
    assert not scan()


@pytest.mark.parametrize("packed", [False, True])
def test_worker_only_pythonpath_sitecustomize_keeps_python(tmp_path, monkeypatch, packed):
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    monkeypatch.setattr(startup, "_worker_site_dirs", lambda env: [site_dir])
    if packed:
        hook_root = tmp_path / "hooks.zip"
        with zipfile.ZipFile(hook_root, "w") as archive:
            archive.writestr("sitecustomize.py", "import hook\n")
    else:
        hook_root = tmp_path / "hooks"
        hook_root.mkdir()
        (hook_root / "sitecustomize.py").write_text("import hook\n")
    assert not startup.can_skip_python_site({"PYTHONPATH": str(hook_root)})


def test_path_only_file_can_make_a_worker_startup_hook_importable(tmp_path, scan):
    hook_root = tmp_path / "hooks"
    hook_root.mkdir()
    (hook_root / "sitecustomize.py").write_text("import hook\n")
    assert scan()
    (tmp_path / "hooks.pth").write_text("hooks\n")
    assert not scan()


def test_worker_usercustomize_only_matters_when_user_site_is_enabled(tmp_path, monkeypatch):
    enabled = True
    monkeypatch.setattr(startup.site, "USER_SITE", str(tmp_path))
    monkeypatch.setattr(startup, "_worker_site_dirs", lambda env: [tmp_path] if enabled else [])
    (tmp_path / "usercustomize.py").write_text("import hook\n")
    env = {"PYTHONPATH": str(tmp_path)}
    assert not startup.can_skip_python_site(env)
    enabled = False
    assert startup.can_skip_python_site(env)


@pytest.mark.parametrize(
    ("content", "encoding", "modern", "safe"),
    [
        (b"\xef\xbb\xbfimport x\n", "utf-8", True, False),
        (b"\xef\xbb\xbfimport x\n", "utf-8", False, True),
        (b"comment\x85import\tx\n", "latin-1", True, False),
        (b"comment\x85import\tx\n", "latin-1", False, True),
        (b"# comment\rimport\tx\r", "utf-8", False, False),
    ],
)
def test_cpython_parser_variants(tmp_path, content, encoding, modern, safe):
    path = tmp_path / "line.pth"
    path.write_bytes(content)
    entries = startup._pth_entries(path, startup._fingerprint(path.stat()), encoding, modern)
    assert (entries is not None) is safe


def test_current_venv_flags_control_system_and_user_roots(tmp_path, monkeypatch):
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    settings = venv / "pyvenv.cfg"
    settings.write_text("home = /base/bin\ninclude-system-site-packages = false\n")
    monkeypatch.setattr(sys, "executable", str(venv / "bin/python"))
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "exec_prefix", str(venv))
    monkeypatch.setattr(sys, "base_prefix", "/base")
    monkeypatch.setattr(sys, "base_exec_prefix", "/base")
    monkeypatch.setattr(sys, "_home", "/base/bin", raising=False)
    user_base = tmp_path / "user"
    user_site = user_base / "site-packages"
    monkeypatch.setattr(startup.site, "USER_BASE", str(user_base))
    monkeypatch.setattr(startup.site, "getsitepackages", lambda prefixes: list(prefixes))
    monkeypatch.setattr(startup.site, "getusersitepackages", lambda: str(user_site))
    env = {"PYTHONUSERBASE": str(user_base), "HOME": os.environ.get("HOME")}
    assert list(startup._worker_site_dirs(env)) == [venv]
    settings.write_text("home = /base/bin\ninclude-system-site-packages = true\n")
    dirs = list(startup._worker_site_dirs(env))
    assert [str(path) for path in dirs] == [str(venv), "/base", str(user_site)]
    assert list(startup._worker_site_dirs({**env, "PYTHONNOUSERSITE": "1"})) == dirs[:-1]
    settings.write_text("home = /different/bin\ninclude-system-site-packages = true\n")
    assert startup._worker_site_dirs(env) is None
