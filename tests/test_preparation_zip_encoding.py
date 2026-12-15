"""Protect the wire-name encoding rules of the preparation reader."""

import struct
import zipfile

import pytest

from droidasc_mcp.preparation_zip import PreparationZipFile

CENTRAL = struct.Struct(zipfile.structCentralDir)
LOCAL = struct.Struct(zipfile.structFileHeader)


def _wire_zip(path, names):
    """Replace same-length placeholders in both ZIP name records."""
    with zipfile.ZipFile(path, "w") as archive:
        for placeholder, _, _ in names:
            archive.writestr(placeholder, placeholder.encode("ascii"))
    data = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        central = archive.start_dir
        for placeholder, wire_name, utf8 in names:
            local = archive.getinfo(placeholder).header_offset
            fields = CENTRAL.unpack_from(data, central)
            name_size, extra_size, comment_size = fields[12:15]
            assert name_size == len(wire_name) == len(placeholder)
            assert LOCAL.unpack_from(data, local)[zipfile._FH_FILENAME_LENGTH] == name_size
            for header, header_size, flags_offset in (
                (central, CENTRAL.size, 8),
                (local, LOCAL.size, 6),
            ):
                start = header + header_size
                assert data[start : start + name_size] == placeholder.encode("ascii")
                data[start : start + name_size] = wire_name
                if utf8:
                    struct.pack_into("<H", data, header + flags_offset, 0x800)
            central += CENTRAL.size + name_size + extra_size + comment_size
    path.write_bytes(data)


def test_mixed_legacy_and_utf8_name_inventory_and_payloads(tmp_path):
    archive_path = tmp_path / "encodings.apk"
    _wire_zip(
        archive_path,
        [
            ("AndroidManifest.xml", b"AndroidManifest.xml", False),
            ("legacy.dex", b"legacy.dex", False),
            ("x.dex", b"\x82.dex", False),
            ("yy.dex", b"\xc3\xa4.dex", True),
            ("zz.dex", b"\xc3\xa9.dex", False),
            ("flagged.dex", b"flagged.dex", True),
        ],
    )
    expected = [
        "AndroidManifest.xml",
        "legacy.dex",
        "\N{LATIN SMALL LETTER E WITH ACUTE}.dex",
        "\N{LATIN SMALL LETTER A WITH DIAERESIS}.dex",
        "\N{BOX DRAWINGS LIGHT VERTICAL AND RIGHT}\N{REVERSED NOT SIGN}.dex",
        "flagged.dex",
    ]
    with zipfile.ZipFile(archive_path) as stdlib, PreparationZipFile(archive_path) as actual:
        assert stdlib.namelist() == list(actual.inventory) == expected
        assert actual.namelist() == expected[1:]
        assert actual.uncompressed_size == sum(info.file_size for info in stdlib.infolist())
        assert actual.largest_dex_size == max(info.file_size for info in stdlib.infolist()[1:])
        for name in expected[1:]:
            assert actual.read(name) == stdlib.read(name)


def test_malformed_flagged_utf8_does_not_fall_back_to_cp437(tmp_path):
    archive_path = tmp_path / "invalid-utf8.apk"
    _wire_zip(archive_path, [("valid.dex", b"valid.dex", False), ("x.dex", b"\xc2.dex", True)])
    with pytest.raises(UnicodeDecodeError):
        zipfile.ZipFile(archive_path)
    with pytest.raises(UnicodeDecodeError):
        PreparationZipFile(archive_path)
