"""Byte-level oracles for native declaration metadata addressing and validation."""

import hashlib
import struct
import zipfile
import zlib
from contextlib import closing

import pytest
from dex041_fixture import dex041_container

from droidasc_mcp.native_declaration_metadata import (
    DeclarationMetadata,
    query_annotation_declarations,
)
from droidasc_mcp.native_dex import Dex, InvalidDex
from droidasc_mcp.service import DroidAscService


def annotated_file(*, container=True, name="B", visibility=1, nested=False):
    data = bytearray(dex041_container(("A", name) if container else (name,)))
    header = struct.unpack_from("<I", data, 32)[0] if container else 0
    classes = struct.unpack_from("<I", data, header + 100)[0]
    directory = struct.unpack_from("<I", data, header + 52)[0]
    annotation_set, annotation = directory + 16, directory + 24
    map_count = struct.unpack_from("<I", data, directory)[0]
    old_map = list(struct.iter_unpack("<HHII", data[directory + 4 :]))
    assert len(old_map) == map_count and old_map[-1][0] == 0x1000
    del data[directory:]
    struct.pack_into("<I", data, classes + 20, directory)
    data.extend(struct.pack("<6I", annotation_set, 0, 0, 0, 1, annotation))
    # Element hello (string_id=4) is a string or an annotation value of type_id=1.
    value = (0x1D, 1, 0) if nested else (0x17, 5, 0)
    data.extend(bytes([visibility, 0, 1, 4, *value, 0]))
    map_offset = len(data)
    new_map = [
        *old_map[:-1],
        (0x2006, 0, 1, directory),
        (0x1003, 0, 1, annotation_set),
        (0x2004, 0, 1, annotation),
        (0x1000, 0, 1, map_offset),
    ]
    data.extend(struct.pack("<I", len(new_map)))
    for section in new_map:
        data.extend(struct.pack("<HHII", *section))
    struct.pack_into("<I", data, header + 32, len(data) - header)
    struct.pack_into("<I", data, header + 52, map_offset)
    if not container:
        data[:8] = b"dex\n040\0"
        struct.pack_into("<I", data, 36, 112)
        start = next(section[3] for section in old_map if section[0] == 0x2001)
        struct.pack_into("<II", data, 104, len(data) - start, start)
    for base in (0, header) if container else (0,):
        size = struct.unpack_from("<I", data, base + 32)[0]
        if container:
            struct.pack_into("<II", data, base + 112, len(data), base)
        data[base + 12 : base + 32] = hashlib.sha1(data[base + 32 : base + size]).digest()
        struct.pack_into("<I", data, base + 8, zlib.adler32(data[base + 12 : base + size]))
    return data, header, directory, annotation


def test_second_logical_dex_declaration_offsets_are_physical(settings, tmp_path):
    data, header, _, annotation = annotated_file()
    path = tmp_path / "annotated.dex"
    path.write_bytes(data)
    with closing(DroidAscService(settings)) as service:
        analysis = service.load_artifact(str(path), max_uncompressed_bytes=settings.max_apk_bytes)
        assert analysis["status"] == "ok", analysis
        result = service.query_dex_session(
            analysis["analysis_id"],
            operation="get_declaration_metadata",
            class_name="Loracle/B;",
            offset=0,
            limit=10,
        )
    assert result["status"] == "ok", result
    assert result["offset_unit"] == "byte"
    assert annotation > header > 0
    root, value = result["items"]
    assert (root["dex_offset"], root["visibility"], root["declaration_kind"]) == (
        annotation,
        "runtime",
        "class",
    )
    assert (value["dex_offset"], value["parent_index"]) == (annotation + 4, root["index"])
    assert value["value"] == "value-B"


@pytest.mark.parametrize("variant", ["directory", "data_end"])
def test_declaration_metadata_validates_directory_and_decoded_data_bounds(settings, variant):
    data, _, directory, annotation = annotated_file(container=False)
    if variant == "directory":
        struct.pack_into("<III", data, directory + 8, 1, 0, 1)
        match = "annotation directory owner, index, or order"
    else:
        start = struct.unpack_from("<I", data, 108)[0]
        struct.pack_into("<I", data, 104, annotation + 5 - start)
        match = "encoded value exceeds its data section"
    dex = Dex(bytes(data))
    try:
        ((name, position),) = dex.classes()
        fields, methods = dex.raw_members(position)
        reader = DeclarationMetadata(settings, dex)
        with pytest.raises(InvalidDex, match=match):
            list(reader.rows(name, position, fields, methods, None, None))
    finally:
        dex.close()


def test_annotation_discovery_pages_only_attached_matching_roots(settings, tmp_path):
    first, _, _, first_annotation = annotated_file(container=False, name="A", nested=True)
    second, _, _, second_annotation = annotated_file(container=False, visibility=0)
    path = tmp_path / "roots.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("classes2.dex", second)
        archive.writestr("classes.dex", first)

    def search(annotation_type="Ljava/lang/Object;", **query):
        return query_annotation_declarations(
            settings, path, {"annotation_type": annotation_type, **query}
        )

    first_page = search(limit=1)
    assert (first_page["total"], first_page["next_offset"]) == (2, 1)
    [runtime] = first_page["items"]
    [build] = search(offset=1, limit=1)["items"]
    assert runtime == {
        "class_name": "Loracle/A;",
        "declaration_kind": "class",
        "declaration_descriptor": "Loracle/A;",
        "annotation_type": "Ljava/lang/Object;",
        "visibility": "runtime",
        "dex_entry": "classes.dex",
        "dex_offset": first_annotation,
    }
    assert (build["class_name"], build["dex_entry"], build["dex_offset"]) == (
        "Loracle/B;",
        "classes2.dex",
        second_annotation,
    )
    assert search(visibility="build")["items"] == [build]
    assert search(declaration_kind="parameter")["total"] == 0
    assert search("Ljava/lang/String;")["total"] == 0
    assert search("Lmissing/Annotation;")["total"] == 0
