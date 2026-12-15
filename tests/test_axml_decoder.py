"""The bundled AXML path preserves the pinned decoder's archive behavior."""

import logging
import os
import struct
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest
from lxml import etree

import droidasc_mcp
from droidasc_mcp.archive_worker import ArchiveError, xml_document

ANDROID_URI = "http://schemas.android.com/apk/res/android"
ANDROID = "{" + ANDROID_URI + "}"
NO_INDEX = 0xFFFFFFFF
TITLE = "Example \u03b4 & text"
VENDOR = "droidasc_mcp._vendor.axml"


def _chunk(kind, payload):
    return struct.pack("<HHI", kind, 8, 8 + len(payload)) + payload


def _node(kind, payload, comment=NO_INDEX):
    return struct.pack("<HHIII", kind, 16, 16 + len(payload), 1, comment) + payload


def _string_pool(strings, utf8):
    buf, offsets = bytearray(), []
    for text in strings:
        offsets.append(len(buf))
        wide = text.encode("utf-16-le")
        if utf8:
            encoded = text.encode()
            buf += bytes((len(wide) // 2, len(encoded))) + encoded + b"\x00"
        else:
            buf += struct.pack("<H", len(wide) // 2) + wide + b"\x00\x00"
    buf += b"\x00" * (-len(buf) % 4)
    offsets = struct.pack(f"<{len(offsets)}I", *offsets)
    start = 28 + len(offsets)
    return (
        struct.pack(
            "<HH6I", 1, 28, start + len(buf), len(strings), 0, 0x100 if utf8 else 0, start, 0
        )
        + offsets
        + buf
    )


def _manifest_axml(*, utf8=True, stride=20, attr_start=20, warning=None, title=TITLE):
    label = title + ("\U00010437" if warning == "supplementary" else "")
    # The first three string slots are Android framework resource-map attributes.
    strings = [
        "versionCode",
        "alias_for_name" if warning in {"map_repair", "both"} else "name",
        "enabled",
        "android",
        ANDROID_URI,
        "manifest",
        "package",
        "fixture.axml",
        "application",
        "label",
        label,
        "provider",
        ".Provider",
        "exported",
        "readPermission",
        "namespace comment",
    ]
    idx = strings.index
    uri = idx(ANDROID_URI)

    def typed(name, kind, data, *, android=True):
        slot = 1 if name == "name" else idx(name)
        raw = idx(data) if kind == 3 else NO_INDEX
        data = raw if kind == 3 else data
        record = struct.pack("<IIIHBBI", uri if android else NO_INDEX, slot, raw, 8, 0, kind, data)
        return record + b"\x00" * (stride - 20)

    def start(name, *attrs):
        # Deliberately do not pad for the legacy nonstandard attr_start case.
        header = struct.pack("<II6H", NO_INDEX, idx(name), attr_start, stride, len(attrs), 0, 0, 0)
        return _node(0x0102, header + b"".join(attrs))

    def end(name):
        return _node(0x0103, struct.pack("<II", NO_INDEX, idx(name)))

    mapping = [0x0101021B, 0x01010003, 0x0101000E]
    if warning == "unknown_map":
        mapping[1] = 0x02001234
    namespace = struct.pack("<II", idx("android"), uri)
    return _chunk(
        3,
        b"".join(
            (
                _string_pool(strings, utf8),
                _chunk(0x0180, struct.pack("<3I", *mapping)),
                _node(
                    0x0100,
                    namespace,
                    idx("namespace comment") if warning in {"logger", "both"} else NO_INDEX,
                ),
                start(
                    "manifest",
                    typed("package", 3, "fixture.axml", android=False),
                    typed("versionCode", 0x10, 42),
                ),
                start("application", typed("enabled", 0x12, 1), typed("label", 3, label)),
                start(
                    "provider",
                    typed("name", 3, ".Provider"),
                    typed("exported", 0x12, 0),
                    typed("readPermission", 1, 0x7F010012),
                ),
                end("provider"),
                end("application"),
                end("manifest"),
                _node(0x0101, namespace),
            )
        ),
    )


@pytest.mark.parametrize(
    "utf8,stride,attr_start", [(True, 20, 20), (False, 20, 20), (True, 24, 20), (True, 20, 24)]
)
@pytest.mark.parametrize("level", [logging.WARNING, logging.DEBUG])
def test_binary_axml_and_nonstandard_attributes_match_external(
    caplog, utf8, stride, attr_start, level
):
    data = _manifest_axml(utf8=utf8, stride=stride, attr_start=attr_start)
    external = import_module("axml.axml").AXMLPrinter
    bundled = import_module(f"{VENDOR}.axml").AXMLPrinter
    assert external is not bundled and bundled.__module__.startswith(VENDOR + ".")
    assert import_module("axml.axml").AXMLPrinter is external

    def digest(printer_type):
        caplog.clear()
        with caplog.at_level(level):
            printer = printer_type(data)
            return (
                printer.is_valid(),
                printer.is_packed(),
                printer.get_xml(pretty=False),
                [(rec.levelno, rec.getMessage()) for rec in caplog.records],
            )

    old, new = digest(external), digest(bundled)
    assert old == new and new[:2] == (True, False)
    root, fmt, warnings = xml_document(data)
    assert fmt == "android_binary_xml" and warnings == []
    assert etree.tostring(root, encoding="utf-8") == new[2]
    assert root.attrib["package"] == "fixture.axml"
    assert root.attrib[ANDROID + "versionCode"] == "42"
    app, provider = root.find("application"), root.find("application/provider")
    assert app.attrib[ANDROID + "label"] == TITLE and app.attrib[ANDROID + "enabled"] == "true"
    assert provider.attrib[ANDROID + "name"] == ".Provider"
    assert provider.attrib[ANDROID + "readPermission"] == "@7F010012"
    assert provider.attrib[ANDROID + "exported"] == "false"


@pytest.mark.parametrize(
    "case,packed,warning",
    [
        ("logger", False, True),
        ("map_repair", True, False),
        ("both", True, True),
        ("unknown_map", True, True),
        ("supplementary", False, True),
    ],
)
def test_binary_axml_preserves_packing_and_logger_diagnostics(case, packed, warning):
    raw = _manifest_axml(warning=case)
    external = import_module("axml.axml").AXMLPrinter(raw)
    assert external.is_valid() and external.is_packed() is packed
    root, fmt, warnings = xml_document(raw)
    assert fmt == "android_binary_xml"
    assert etree.tostring(root, encoding="utf-8") == external.get_xml(pretty=False)
    assert root.find("application/provider").get(ANDROID + "name") == ".Provider"
    expected = []
    if packed:
        expected.append("decoder_reported_packing_or_format_warning")
    if warning:
        expected.append("decoder_logged_warning_or_error")
    assert warnings == expected


def _check_printer_diagnostics(caplog, raw):
    def read(module):
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger="axml"):
            printer = import_module(module).AXMLPrinter(raw)
        logs = [(rec.levelno, rec.getMessage()) for rec in caplog.records]
        return printer.get_xml(False), printer.is_packed(), logs

    assert read(f"{VENDOR}.axml") == read("axml.axml")


@pytest.mark.parametrize(
    "value",
    ["tag <&> plain", "", "spaces\t with\r\ncontrols", "before\x00after", "a\x01b", "text\x7f"],
)
def test_attribute_value_paths_preserve_xml_and_diagnostics(caplog, value):
    _check_printer_diagnostics(caplog, _manifest_axml(title=value))


def test_namespace_projection_preserves_nested_changes_and_public_copies(caplog):
    strings = ["manifest", "first", "second", "last", "p", "urn:one", "urn:two"]

    def pair(kind, uri):
        return _node(kind, struct.pack("<II", 4, uri))

    def start(name, uri):
        return _node(0x0102, struct.pack("<II6H", uri, name, 20, 20, 0, 0, 0, 0))

    def end(name, uri):
        return _node(0x0103, struct.pack("<II", uri, name))

    raw = _chunk(
        3,
        _string_pool(strings, utf8=True)
        + pair(0x0100, 5)
        + start(0, NO_INDEX)
        + start(1, 5)
        + pair(0x0100, 5)
        + pair(0x0100, 6)
        + start(2, 6)
        + end(2, 6)
        + pair(0x0101, 5)
        + pair(0x0101, 6)
        + end(1, 5)
        + start(3, 5)
        + end(3, 5)
        + end(0, NO_INDEX)
        + pair(0x0101, 5),
    )

    _check_printer_diagnostics(caplog, raw)
    parser = import_module(f"{VENDOR}.axml").AXMLParser(raw)
    next(parser)
    view = parser.nsmap
    assert view == {"p": "urn:one"}
    view.clear()
    assert parser.nsmap == {"p": "urn:one"}
    root, _, warnings = xml_document(raw)
    assert warnings == []
    assert root.find("{urn:one}first/{urn:two}second") is not None
    assert root.find("{urn:one}last") is not None


@pytest.mark.parametrize(
    "mutation,message",
    [
        ("length", "length does not match"),
        ("chunk", "chunk exceeds"),
        ("end", "closing tag does not match"),
        ("pool", "could not be decoded"),
    ],
)
def test_invalid_binary_axml_remains_an_archive_error(mutation, message):
    data = bytearray(_manifest_axml())
    if mutation == "length":
        data.pop()
    elif mutation == "chunk":
        struct.pack_into("<I", data, 12, len(data))
    elif mutation == "end":
        # Invalidate only the name of the root's closing tag before namespace end.
        struct.pack_into("<I", data, len(data) - 28, NO_INDEX)
    elif mutation == "pool":
        struct.pack_into("<H", data, 8, 2)
    with pytest.raises(ArchiveError, match=message) as exc:
        xml_document(bytes(data))
    assert exc.value.code == "invalid_xml"


def test_bundled_android_framework_tables_equal_pinned_upstream():
    external = import_module("axml.resources.public")
    bundled = import_module(f"{VENDOR}.resources.public")
    assert bundled.SYSTEM_RESOURCES is not external.SYSTEM_RESOURCES
    assert bundled.SYSTEM_RESOURCES == external.SYSTEM_RESOURCES
    for name, index in external.SYSTEM_RESOURCES.items():
        for direction, items in index.items():
            assert list(bundled.SYSTEM_RESOURCES[name][direction].items()) == list(items.items())
    assert bundled.SYSTEM_RESOURCES["attributes"]["inverse"][0x01010003] == "name"


def test_axml_uses_its_resource_map_without_importing_the_resource_table_parser(tmp_path):
    code = """
import sys
from importlib.abc import MetaPathFinder
from importlib.resources import files

class NoExternalAXML(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == "axml" or fullname.startswith("axml."):
            raise ImportError("unexpected external AXML dependency")

sys.meta_path.insert(0, NoExternalAXML())
from droidasc_mcp.archive_worker import xml_document

root, fmt, warnings = xml_document(bytes.fromhex(sys.argv[1]))
assert fmt == "android_binary_xml" and warnings == ["decoder_reported_packing_or_format_warning"]
provider = root.find("application/provider")
assert provider.get("{http://schemas.android.com/apk/res/android}name") == ".Provider"
vendor = files("droidasc_mcp._vendor.axml")
for asset in ("LICENSE", "PROVENANCE.md", "resources/public.xml", "resources/public.json"):
    assert vendor.joinpath(*asset.split("/")).is_file(), asset
assert not any(name == "axml" or name.startswith("axml.") for name in sys.modules)
assert "droidasc_mcp._vendor.axml.arsc.parser" not in sys.modules

from droidasc_mcp._vendor.axml.arsc.parser import ARSCHeader
from droidasc_mcp._vendor.axml.parser.chunk import ARSCHeader as SharedHeader

assert ARSCHeader is SharedHeader
"""
    source = str(Path(droidasc_mcp.__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((source, os.environ.get("PYTHONPATH", "")))}
    result = subprocess.run(
        [sys.executable, "-B", "-c", code, _manifest_axml(warning="map_repair").hex()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
