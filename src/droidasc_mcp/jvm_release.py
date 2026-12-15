"""Read declared JAR release origins without resolving a JVM runtime classpath."""

import re
import zipfile
import zlib

JAR_MANIFEST = "META-INF/MANIFEST.MF"
_MANIFEST_BYTES = 64 * 1024
_HEADER_NAME = re.compile(rb"[A-Za-z0-9][A-Za-z0-9_-]{0,69}")
_VERSION = re.compile(rb"[0-9]+(?:\.[0-9]+)*")
_VERSIONED_MEMBER = re.compile(r"META-INF/versions/([1-9][0-9]{0,9})/(.+)\.class")


def _multi_release_attribute(data):
    main, separator, _ = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").partition(b"\n\n")
    if not separator or b"\0" in main:
        return False
    fields, current = {}, None
    for line in main.split(b"\n"):
        if line.startswith(b" "):
            if current is None:
                return False
            fields[current].extend(line[1:])
            continue
        name, sep, value = line.partition(b": ")
        if not sep or _HEADER_NAME.fullmatch(name) is None:
            return False
        name = name.lower()
        if name in fields or name == b"name":
            return False
        if not fields and name != b"manifest-version":
            return False
        fields[name], current = bytearray(value), name
    if _VERSION.fullmatch(fields[b"manifest-version"]) is None:
        return False
    try:
        for value in fields.values():
            value.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return fields.get(b"multi-release", b"").lower() == b"true"


def declares_multi_release(jar):
    try:
        info = jar.getinfo(JAR_MANIFEST)
        if not 1 <= info.file_size <= _MANIFEST_BYTES or info.flag_bits & 1:
            return False
        with jar.open(info) as stream:
            data = stream.read(_MANIFEST_BYTES + 1)
    except (
        KeyError,
        zipfile.BadZipFile,
        NotImplementedError,
        RuntimeError,
        OSError,
        EOFError,
        zlib.error,
    ):
        return False
    return len(data) == info.file_size and _multi_release_attribute(data)


def declared_class_variant(member):
    match = _VERSIONED_MEMBER.fullmatch(member)
    if match is None:
        return None
    version, name = match.groups()
    release = int(version)
    if (
        not 9 <= release <= 2**31 - 1
        or name.startswith("META-INF/")
        or any(not part or any(char in ".;[" for char in part) for part in name.split("/"))
    ):
        return None
    return f"L{name};", release
