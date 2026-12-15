"""Protect the classic native census boundary and the authoritative ZIP fallback."""

import hashlib
import random
import stat
import struct
import zipfile
from dataclasses import asdict
from zlib import crc32

import pytest

from droidasc_mcp import _dexscan, analysis_session, preparation_zip
from droidasc_mcp.archive_checks import MAX_ENTRIES
from droidasc_mcp.archive_errors import ArchiveError

EOCD = struct.Struct("<4s4H2IH")
CENTRAL_BYTES = 46
LOCAL_BYTES = 30
STAMP = struct.pack("<HH32x", 0x000A, 32)
EXTENDED_STAMP = struct.pack("<HH5x", 0x5455, 5)


def _write(path, rows, *, dense=False, comment=b""):
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = comment
        for name, payload, extra, member_comment, method in rows:
            info = zipfile.ZipInfo(name)
            info.extra = extra
            info.comment = member_comment
            info.compress_type = method
            archive.writestr(info, payload)
        if dense:
            for counter in range(1150):
                archive.writestr(f"assets/{counter:04x}/{'a' * 64}.bin", b"")


def _plain(name, payload=b"", extra=b""):
    return name, payload, extra, b"", zipfile.ZIP_STORED


def _central(data):
    magic, _, _, _, count, size, start, comment = EOCD.unpack_from(data, len(data) - EOCD.size)
    assert magic == b"PK\x05\x06" and comment == 0
    assert start + size == len(data) - EOCD.size
    return start, size, count


def _native(data, *, max_entries=MAX_ENTRIES):
    start, size, count = _central(data)
    return _dexscan.classic_zip_census(
        data[start : start + size], start, count, max_entries, zipfile.MAX_EXTRACT_VERSION
    )


def _python(path):
    with preparation_zip.PreparationZipFile(path) as archive:
        entries = archive.inventory
        return (
            len(entries),
            sum(
                info.filename.lower().endswith(".dex") and not info.is_dir()
                for info in archive.infolist()
            ),
            any(name.lower().endswith((".class", ".jar")) for name in entries),
            "AndroidManifest.xml" in entries,
            archive.uncompressed_size,
            archive.largest_dex_size,
        )


def _inspect(path):
    # Analysis ID is generated independently of either parser.
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    normalized = asdict(analysis_session.inspect_snapshot(path, path, path.stat(), digest, 1024**3))
    normalized.pop("analysis_id")
    return normalized


def test_native_census_matches_python_for_deterministic_generated_classic_directories(tmp_path):
    rng = random.Random(6427)
    path = tmp_path / "generated.apk"
    for index in range(24):
        rows = []
        for n in range(1 + rng.randrange(23)):
            suffix = rng.choice((".DEX", ".class", ".JaR", ".png", ".dex/", ".APK", ""))
            name = f"sub-dir/{index}/{n}-candidate{suffix}"
            payload = b"" if name.endswith("/") else rng.randbytes(rng.randrange(96))
            extra = rng.choice((b"", STAMP, EXTENDED_STAMP + STAMP, STAMP + b"\0" * 7))
            method = rng.choice((zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            rows.append((name, payload, extra, rng.choice((b"", b"entry comment")), method))
        if index % 2:
            rows.append(_plain("AndroidManifest.xml", b"binary"))
        rng.shuffle(rows)
        _write(path, rows)
        assert _native(path.read_bytes()) == _python(path), index


@pytest.mark.parametrize(("reserved", "native"), [(0, True), (3, True), (4, False)])
def test_census_accepts_only_known_extract_version_reserved_bytes(tmp_path, reserved, native):
    path = tmp_path / "reserved.apk"
    _write(path, [_plain("classes.dex", b"dex"), _plain("AndroidManifest.xml", b"manifest")])
    raw = bytearray(path.read_bytes())
    start, _, _ = _central(raw)
    raw[start + 7] = reserved
    path.write_bytes(raw)
    expected = _python(path)
    assert expected == (2, 1, False, True, 11, 3)
    assert _native(bytes(raw)) == (expected if native else None)


@pytest.mark.parametrize(
    "change",
    [
        "signature",
        "entry_bounds",
        "flags",
        "special",
        "offset",
        "overlap",
        "duplicate",
        "nul",
        "bad_path",
        "truncated_extra",
        "zip64_size",
        "count",
        "entry_limit",
    ],
)
def test_native_rejects_corrupt_or_uncertain_directory_for_authoritative_python(tmp_path, change):
    path = tmp_path / "edge.apk"
    _write(path, [_plain("assets/aa.dex", b"x", STAMP), _plain("assets/bb.dex", b"y")])
    raw = bytearray(path.read_bytes())
    start, size, count = _central(raw)
    first_name = start + CENTRAL_BYTES
    next_record = first_name + len("assets/aa.dex") + len(STAMP)
    next_name = next_record + CENTRAL_BYTES
    if change == "signature":
        raw[start] = 0
    elif change == "entry_bounds":
        struct.pack_into("<H", raw, start + 28, size)
    elif change == "flags":
        struct.pack_into("<H", raw, start + 8, 1)
    elif change == "special":
        struct.pack_into("<I", raw, start + 38, stat.S_IFIFO << 16)
    elif change == "offset":
        struct.pack_into("<I", raw, start + 42, start)
    elif change == "overlap":
        raw[next_record + 42 : next_record + 46] = raw[start + 42 : start + 46]
    elif change == "duplicate":
        raw[next_name : next_name + 13] = raw[first_name : first_name + 13]
    elif change == "nul":
        raw[first_name] = 0
    elif change == "bad_path":
        raw[first_name : first_name + 3] = b"../"
    elif change == "truncated_extra":
        struct.pack_into("<H", raw, first_name + 13 + 2, 33)
    elif change == "zip64_size":
        struct.pack_into("<I", raw, start + 24, 0xFFFFFFFF)
    elif change == "count":
        struct.pack_into("<HH", raw, len(raw) - EOCD.size + 8, count + 1, count + 1)
    maximum = 1 if change == "entry_limit" else MAX_ENTRIES
    assert _native(bytes(raw), max_entries=maximum) is None


def test_worker_uses_dense_native_census_but_member_crc_stays_with_python(tmp_path, monkeypatch):
    path = tmp_path / "dense.apk"
    rows = [
        _plain("AndroidManifest.xml", b"binary"),
        _plain("Classes.DEX", b"abcd", EXTENDED_STAMP + STAMP),
        _plain("directory.dex/", b"", STAMP),
        _plain("archive/tool.Jar", b"tool"),
        _plain("assets/timestamp", b"entry", STAMP + b"\0" * 3647),
        _plain("assets/control-\x7f.bin"),
    ]
    _write(path, rows, dense=True)
    expected = _python(path)
    assert expected == (1156, 1, True, True, 19, 4)
    assert preparation_zip.try_classic_apk_census(path) == expected

    with zipfile.ZipFile(path) as archive:
        entry_offset = archive.getinfo("Classes.DEX").header_offset
    raw = bytearray(path.read_bytes())
    name_bytes, extra_bytes = struct.unpack_from("<HH", raw, entry_offset + 26)
    raw[entry_offset + LOCAL_BYTES + name_bytes + extra_bytes] ^= 1
    path.write_bytes(raw)
    assert preparation_zip.try_classic_apk_census(path) == expected
    with (
        preparation_zip.PreparationZipFile(path) as archive,
        pytest.raises(zipfile.BadZipFile, match="Bad CRC"),
    ):
        archive.read("Classes.DEX")

    def forbidden(*args, **kwargs):
        pytest.fail("The standard worker did not take the supported dense census path")

    monkeypatch.setattr(preparation_zip, "PreparationZipFile", forbidden)
    actual = _inspect(path)
    assert (actual["entry_count"], actual["dex_count"], actual["capabilities"]) == (
        1156,
        1,
        ("dex", "jvm-class-inventory", "manifest", "signing", "archive"),
    )


@pytest.mark.parametrize(
    "shape",
    ["comment", "unknown_extra", "unicode_extra", "utf8", "cp437", "zip64", "prefix", "count"],
)
def test_classic_gate_falls_back_for_other_zip_shapes(tmp_path, monkeypatch, shape):
    path = tmp_path / "other.apk"
    name, payload, extra = "code.dex", b"dex", b""
    if shape == "unknown_extra":
        extra = struct.pack("<HH", 0xCAFE, 0)
    elif shape == "unicode_extra":
        extension = b"\x01" + struct.pack("<I", crc32(name.encode("ascii"))) + b"other.dex"
        extra = struct.pack("<HH", 0x7075, len(extension)) + extension
    elif shape == "utf8":
        name = "\N{LATIN SMALL LETTER E WITH ACUTE}.dex"
    with monkeypatch.context() as patch:
        if shape == "zip64":
            patch.setattr(zipfile, "ZIP64_LIMIT", 256)
        _write(
            path,
            [_plain(name, payload, extra)],
            dense=True,
            comment=b"ZIP" if shape == "comment" else b"",
        )
    if shape in {"prefix", "cp437", "count"}:
        raw = bytearray(path.read_bytes())
        start, _, count = _central(raw)
        if shape == "cp437":
            raw[LOCAL_BYTES] = raw[start + CENTRAL_BYTES] = 0x82
        elif shape == "count":
            struct.pack_into("<HH", raw, len(raw) - EOCD.size + 8, count - 1, count - 1)
        elif shape == "prefix":
            raw = b"SFX\n" + raw
        path.write_bytes(raw)
    assert preparation_zip.try_classic_apk_census(path) is None
    try:
        expected = _python(path)
    except ArchiveError as original:
        # Some zipfile builds apply Unicode Path metadata, and the preparation
        # reader rejects the changed decoded name. Preserve that error too.
        assert shape == "unicode_extra"
        with pytest.raises(ArchiveError) as selected:
            _inspect(path)
        assert (selected.value.code, str(selected.value)) == (original.code, str(original))
    else:
        actual = _inspect(path)
        assert (actual["entry_count"], actual["dex_count"]) == expected[:2]


def test_dense_fast_path_allocation_failure_keeps_canonical_fallback(tmp_path, monkeypatch):
    path = tmp_path / "pressured.apk"
    _write(path, [_plain("classes.dex", b"dex")], dense=True)
    expected = _inspect(path)
    attempts = []

    def no_memory(*args):
        attempts.append(args[1:3])
        raise MemoryError

    monkeypatch.setattr(_dexscan, "classic_zip_census", no_memory)
    assert preparation_zip.try_classic_apk_census(path) is None
    assert _inspect(path) == expected
    assert len(attempts) == 2


def test_unavailable_accelerator_keeps_canonical_fallback(tmp_path, monkeypatch):
    path = tmp_path / "missing-accelerator.apk"
    _write(path, [_plain("classes.dex", b"dex")], dense=True)
    expected = _inspect(path)
    monkeypatch.delattr(_dexscan, "classic_zip_census")
    assert preparation_zip.try_classic_apk_census(path) is None
    assert _inspect(path) == expected


def test_native_metadata_keeps_canonical_size_error_precedence(tmp_path):
    path = tmp_path / "oversized.apk"
    _write(path, [_plain("classes.dex", b"dex"), _plain("assets/data.bin", b"x")], dense=True)
    raw = bytearray(path.read_bytes())
    start, _, _ = _central(raw)
    second = start + CENTRAL_BYTES + len("classes.dex")
    struct.pack_into("<I", raw, start + 24, 0xF0000000)
    for size, error in ((0x40000000, "container_limit"), (1, "input_limit")):
        struct.pack_into("<I", raw, second + 24, size)
        path.write_bytes(raw)
        expected = _python(path)
        assert preparation_zip.try_classic_apk_census(path) == expected
        with pytest.raises(ArchiveError) as selected:
            _inspect(path)
        assert selected.value.code == error
