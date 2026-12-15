"""Read the same Linux process-group RSS metric without constructing Process objects."""

import os


def _same_pid_namespace(proc_path):
    # NStgid starts at the proc mount's namespace. More than one ID means
    # directory names and getpgid() use different namespaces, even if IDs match.
    self_pid = str(os.getpid()).encode("ascii")
    with open(os.path.join(proc_path, "self", "status"), "rb") as status:
        for line in status.read(8192).splitlines():
            if line.startswith(b"NStgid:"):
                return line.partition(b":")[2].split() == [self_pid]
    return False


def _in_group(pid, group):
    try:
        return os.getpgid(pid) == group
    except ProcessLookupError:
        return False


def _member_pages(path, pid, group):
    try:
        member = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            rss = os.open("statm", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=member)
            try:
                data = os.read(rss, 256)
            finally:
                os.close(rss)
            if not _in_group(pid, group):
                return 0
            opened = os.fstat(member)
            current = os.lstat(path)
        finally:
            os.close(member)
    except (FileNotFoundError, ProcessLookupError):
        if not _in_group(pid, group):
            return 0
        raise

    if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
        raise ValueError("proc PID identity changed during RSS sampling")
    fields = data.split()
    if (
        len(data) == 256
        or not data.endswith(b"\n")
        or data.count(b"\n") != 1
        or len(fields) != 7
        or not all(s.isdigit() for s in fields)
    ):
        raise ValueError("incomplete proc statm record")
    return int(fields[1])


def group_rss(pid: int, *, proc_path="/proc") -> int | None:
    """Return current group RSS in bytes, or None to retry with the legacy sampler."""
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        if page_size <= 0 or not _same_pid_namespace(proc_path):
            return None
        pages = 0
        with os.scandir(proc_path) as entries:
            for entry in entries:
                name = entry.name
                if not (name.isascii() and name.isdecimal() and name[0] != "0"):
                    continue
                member = int(name)
                if _in_group(member, pid):
                    pages += _member_pages(entry.path, member, pid)
        return pages * page_size
    except (OSError, ValueError):
        return None
