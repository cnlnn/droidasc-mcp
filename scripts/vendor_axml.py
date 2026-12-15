"""Regenerate the private archive decoder from the locked axml 0.0.2 wheel."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "src" / "droidasc_mcp" / "_vendor" / "axml"
SOURCE_SHA256 = "fa2dbda0938425306b32d4601ff4a8b7d0935c62a1ede47e54099dbd2d79b9de"
NOTICE = "# Modified for Droid ASC MCP; see bundled PROVENANCE.md.\n"
DEBUG_COUNTS = {"axml/parser.py": 16, "axml/printer.py": 7}
SHARED_CHUNK = "parser/chunk.py"


def guard_debug(text: str, expected: int) -> str:
    statements = sorted(
        (
            (node.lineno, node.end_lineno)
            for node in ast.walk(ast.parse(text))
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(func := node.value.func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and (func.value.id, func.attr) == ("LOGGER", "debug")
        ),
        reverse=True,
    )
    if len(statements) != expected:
        raise ValueError("Unexpected upstream AXML debug call count")
    lines = text.splitlines(keepends=True)
    for first, last in statements:
        block = lines[first - 1 : last]
        indent = block[0][: -len(block[0].lstrip())]
        lines[first - 1 : last] = [
            f"{indent}if LOGGER.isEnabledFor(DEBUG):\n",
            *("    " + line if line.strip() else line for line in block),
        ]
    return "from logging import DEBUG\n" + "".join(lines)


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError("Unexpected upstream AXML source")
    return text.replace(old, new)


def patch_binary_xml(name: str, text: str) -> str:
    if name == "axml/parser.py":
        text = replace_once(
            text,
            "from ..arsc.parser import ARSCHeader\n",
            "from ..parser.chunk import ARSCHeader\n",
        )
        text = replace_once(
            text,
            "        self.namespaces = []\n",
            "        self.namespaces = []\n"
            "        self._namespace_state = ()\n"
            "        self._namespace_map = {}\n",
        )
        text = replace_once(
            text,
            "        NSMAP = dict()\n        # solve 3) by using a set\n"
            "        for k, v in set(self.namespaces):",
            "        return self._namespace_view().copy()\n\n"
            "    def _namespace_view(self) -> dict[str, str]:\n"
            "        # Reuse the projection while the ordered namespace state is unchanged.\n"
            "        state = tuple(self.namespaces)\n"
            "        if state == self._namespace_state:\n"
            "            return self._namespace_map\n\n"
            "        NSMAP = dict()\n        # solve 3) by using a set\n"
            "        for k, v in set(self.namespaces):",
        )
        return replace_once(
            text,
            "        return NSMAP\n",
            "        self._namespace_state, self._namespace_map = state, NSMAP\n"
            "        return NSMAP\n",
        )
    if text.count("self.axml.nsmap") != 6:
        raise ValueError("Unexpected upstream AXML namespace use")
    text = text.replace("self.axml.nsmap", "self.axml._namespace_view()")
    text = replace_once(text, "from ..arsc.parser import ARSCParser\n", "")
    text = replace_once(
        text,
        "    def __init__(self, raw_buff: bytes):",
        "    def __init__(self, raw_buff: bytes, *, on_attribute=None):",
    )
    text = replace_once(
        text,
        '                    if "{}{}".format(uri, name) in elem.attrib:',
        "                    attribute = uri + name\n"
        "                    if attribute in elem.attrib:",
    )
    text = replace_once(
        text,
        '                    elem.set("{}{}".format(uri, name), value)',
        "                    elem.set(attribute, value)\n"
        '                    if on_attribute is not None and tag == "data":\n'
        "                        on_attribute(elem, attribute, self.axml, i)",
    )
    text = replace_once(
        text,
        "        if not self.__charrange or not self.__replacement:",
        "        if value.isascii() and value.isprintable():\n"
        "            return value\n"
        "        if not self.__charrange or not self.__replacement:",
    )
    return text.rstrip("\n") + "\n"


def patch_source(name: str, original: str) -> str:
    # Preserve the module topology without installing or shadowing top-level axml.
    level = "." * len(Path(name).parts)
    text = re.sub(r"(?m)^from axml\.", f"from {level}", original)
    if name in DEBUG_COUNTS:
        text = patch_binary_xml(name, guard_debug(text, DEBUG_COUNTS[name]))
    elif name == "arsc/parser.py":
        text = replace_once(
            text,
            "from ..parser.stringblock import StringBlock\n",
            "from ..parser.chunk import ARSCHeader as ARSCHeader\n"
            "from ..parser.stringblock import StringBlock\n",
        )
    elif name == "helper/logging.py":
        start, end = text.index("from rich.console"), text.index("\n\nLOGGER:")
        body = text[start:end]
        text = (
            text[:start]
            + "if not getLogger().handlers:\n"
            + "\n".join("    " + line if line else line for line in body.split("\n"))
            + text[end:]
        )
    elif name == "resources/public.py":
        tables = text[text.index("SYSTEM_RESOURCES = ") : text.index("\n\nif __name__")]
        text = (
            "import json\n"
            "from pathlib import Path\n\n"
            "# The generator verifies this bundled table against the ordered public.xml.\n"
            'with Path(__file__).with_name("public.json").open(encoding="utf-8") as stream:\n'
            "    _public_res = json.load(stream)\n\n" + tables.rstrip() + "\n"
        )
    return NOTICE + text if text != original else text


def split_chunk_header(files: dict[str, bytes]) -> None:
    path = "arsc/parser.py"
    text = files[path].decode("utf-8")
    first = text.index("class ARSCHeader:\n")
    last = text.index("class ARSCResTablePackage:\n", first)
    header = text[first:last].rstrip()
    files[path] = (text[:first] + text[last:]).encode("utf-8")
    prelude = (
        "from __future__ import annotations\n\n"
        "from struct import unpack\n"
        "from typing import BinaryIO, Union\n\n"
        "from ..helper.logging import LOGGER\n"
        "from ..utils.exceptions import ResParserError\n\n\n"
    )
    files[SHARED_CHUNK] = (NOTICE + prelude + header + "\n").encode("utf-8")


def check_public_assets(files: dict[str, bytes]) -> None:
    parsed: dict[str, dict[str, int]] = {}
    for entry in ElementTree.fromstring(files["resources/public.xml"]).iter("public"):
        values = parsed.setdefault(entry.attrib["type"], {})
        values[entry.attrib["name"]] = int(entry.attrib["id"], 16)

    def ordered(groups):
        return [(key, list(values.items())) for key, values in groups.items()]

    if ordered(parsed) != ordered(json.loads(files["resources/public.json"])):
        raise ValueError("Bundled public.json is not ordered-equivalent to public.xml")


def regenerate(source: Path, *, check: bool) -> None:
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected the locked upstream axml 0.0.2 wheel")
    with zipfile.ZipFile(source) as wheel:
        files = {
            name.removeprefix("axml/"): wheel.read(name)
            for name in wheel.namelist()
            if name.startswith("axml/") and name != "axml/main.py"
        }
        files["LICENSE"] = wheel.read("axml-0.0.2.dist-info/licenses/LICENSE")
    check_public_assets(files)
    split_chunk_header(files)
    if check:
        actual = {
            file.relative_to(TARGET).as_posix()
            for file in TARGET.rglob("*")
            if file.is_file() and "__pycache__" not in file.parts
        }
        if actual != files.keys() | {"PROVENANCE.md"}:
            raise ValueError("Vendored AXML file inventory does not match")
    for name, data in sorted(files.items()):
        destination = TARGET / name
        if name.endswith(".py"):
            data = patch_source(name, data.decode("utf-8")).encode("utf-8")
        if check:
            if not destination.is_file() or destination.read_bytes() != data:
                raise ValueError(f"Vendored AXML file does not match: {destination}")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    regenerate(args.wheel, check=args.check)


if __name__ == "__main__":
    main()
