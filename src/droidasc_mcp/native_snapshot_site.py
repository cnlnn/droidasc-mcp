"""Check for Python startup hooks before automatically selecting the native worker."""

import io
import locale
import os
import site
import stat
import sys
from functools import lru_cache
from importlib.machinery import PathFinder
from pathlib import Path


def _fingerprint(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _stat(path):
    try:
        return path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _open_regular(path, fingerprint):
    # Do not block if a file is replaced by a FIFO between stat and open.
    stream = os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb")
    if _fingerprint(os.fstat(stream.fileno())) != fingerprint:
        stream.close()
        raise OSError("Python startup file changed while scanning")
    return stream


@lru_cache(maxsize=16)
def _venv_config(path, fingerprint):
    home = None
    include_system = True
    with io.TextIOWrapper(_open_regular(path, fingerprint), encoding="utf-8") as stream:
        for line in stream:
            key, sep, value = line.partition("=")
            key = key.strip().lower()
            if sep and key == "home":
                home = value.strip()
            elif sep and key == "include-system-site-packages":
                include_system = value.strip().lower() == "true"
        if _fingerprint(os.fstat(stream.fileno())) != fingerprint:
            raise OSError("Python startup file changed while scanning")
    return home, include_system


def _worker_site_dirs(env):
    if (
        sys.flags.no_site
        or env.get("PYTHONHOME")
        or env.get("PYTHONPLATLIBDIR") not in (None, "", sys.platlibdir)
    ):
        return None
    exe_dir = Path(sys.executable).parent
    base = (sys.base_prefix, sys.base_exec_prefix)
    prefixes = (sys.prefix, sys.exec_prefix)
    include_system = True
    for directory in (exe_dir, exe_dir.parent):
        config = directory / "pyvenv.cfg"
        info = _stat(config)
        if info is not None and stat.S_ISREG(info.st_mode):
            home, include_system = _venv_config(config, _fingerprint(info))
            if prefixes != (str(exe_dir.parent),) * 2 or home != getattr(sys, "_home", None):
                return None
            prefixes = (*prefixes, *base) if include_system else prefixes
            break
    else:
        if prefixes != base:
            return None

    dirs = site.getsitepackages(prefixes)
    # The fresh worker is not launched with the server's interpreter flags.
    # An inherited PYTHONNOUSERSITE=1 or an isolated venv does disable it.
    if (
        include_system
        and env.get("PYTHONNOUSERSITE") != "1"
        and os.getuid() == os.geteuid()
        and os.getgid() == os.getegid()
    ):
        if env.get("HOME") != os.environ.get("HOME"):
            return None
        user_base = env.get("PYTHONUSERBASE") or os.path.expanduser("~/.local")
        user = site.getusersitepackages()
        if not user or user_base != site.USER_BASE or not os.path.isabs(user):
            return None
        dirs.append(user)
    return dict.fromkeys(map(Path, dirs))


@lru_cache(maxsize=32)
def _pth_paths(directory, fingerprint):
    # Directory metadata is only a cache key; each target is also restatted.
    return tuple(
        path
        for path in directory.iterdir()
        if path.name.endswith(".pth") and not path.name.startswith(".")
    )


@lru_cache(maxsize=256)
def _pth_entries(path, fingerprint, encoding, utf8_first):
    with _open_regular(path, fingerprint) as stream:
        if utf8_first:
            raw = stream.read()
            try:
                contents = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                contents = raw.decode(encoding)
            lines = contents.splitlines()
        else:
            lines = io.TextIOWrapper(stream, encoding=encoding)
        entries = []
        for line in lines:
            if line.startswith(("import ", "import\t")):
                entries = None
                break
            if not line.startswith("#") and (entry := line.rstrip()):
                entries.append(os.path.abspath(path.parent / entry))
        if _fingerprint(os.fstat(stream.fileno())) != fingerprint:
            raise OSError("Python startup file changed while scanning")
    return None if entries is None else tuple(entries)


def _worker_customization_present(env, dirs, extra):
    # The parent can be isolated even though the worker honors PYTHONPATH and site paths.
    inherited = env.get("PYTHONPATH")
    roots = [*sys.path, *map(os.fspath, dirs), *extra]
    if inherited:
        roots.extend(os.path.abspath(path) for path in inherited.split(os.pathsep))
    paths = list(dict.fromkeys(root for root in roots if isinstance(root, str)))
    names = ["sitecustomize"]
    if site.USER_SITE and Path(site.USER_SITE) in dirs:
        names.append("usercustomize")
    return any(PathFinder.find_spec(name, paths) is not None for name in names)


def can_skip_python_site(env):
    if sys.implementation.name != "cpython" or not (3, 10) <= sys.version_info[:2] <= (3, 14):
        return False
    # CPython maintenance releases have backported the UTF-8-first parser.
    names = getattr(getattr(site.addpackage, "__code__", None), "co_names", ())
    utf8_first = "decode" in names and "splitlines" in names
    if (not utf8_first and "TextIOWrapper" not in names) or (
        utf8_first and not hasattr(locale, "getencoding")
    ):
        return False
    try:
        dirs = _worker_site_dirs(env)
        if dirs is None:
            return False
        encoding = locale.getencoding() if utf8_first else "locale"
        extra = []
        for directory in dirs:
            info = _stat(directory)
            if info is None or not stat.S_ISDIR(info.st_mode):
                continue
            for path in _pth_paths(directory, _fingerprint(info)):
                info = _stat(path)
                if info is None or stat.S_ISDIR(info.st_mode):
                    continue
                if not stat.S_ISREG(info.st_mode):
                    return False
                entries = _pth_entries(path, _fingerprint(info), encoding, utf8_first)
                if entries is None:
                    return False
                extra.extend(entries)
        return not _worker_customization_present(env, dirs, extra)
    except (ImportError, OSError, ValueError):
        return False
