"""Exercise real preparation and queries beyond the former 64 DEX ceiling."""

import hashlib
import io
import struct
import zipfile
import zlib
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from dex041_fixture import dex041_container

from droidasc_mcp.service import DroidAscService


def collect(service, handle, total, *, page_size=17, **query):
    items, offset = [], 0
    while True:
        page = service.query_dex_session(handle, offset=offset, limit=page_size, **query)
        assert page["status"] == "ok", (offset, query, page.get("code"), page.get("message"))
        assert page["total"] == total
        assert 0 < len(page["items"]) <= page_size
        items.extend(page["items"])
        if not page["has_more"]:
            assert page["next_offset"] is None
            assert len(items) == total
            return items
        assert page["next_offset"] == offset + len(page["items"]) < total
        offset = page["next_offset"]


def standard_dex(name):
    # An isolated 041 file has local pointers. Retain them when replacing its
    # two extra header fields with padding in the standard DEX layout.
    data = bytearray(dex041_container((name,)))
    data[4:7] = b"035"
    struct.pack_into("<I", data, 36, 112)
    data_offset = struct.unpack_from("<I", data, 100)[0] + 32
    struct.pack_into("<4I", data, 104, len(data) - data_offset, data_offset, 0, 0)
    data[12:32] = hashlib.sha1(data[32:]).digest()
    struct.pack_into("<I", data, 8, zlib.adler32(data[12:]))
    return data


def dex_entries(names, *, standard=False):
    def content(name):
        return standard_dex(name) if standard else dex041_container((name,))

    return {
        "classes.dex" if index == 1 else f"classes{index}.dex": content(name)
        for index, name in enumerate(names, 1)
    }


@pytest.mark.parametrize("count", [64, 65, 256])
def test_large_apk_class_and_reference_pages_preserve_each_origin(settings, tmp_path, count):
    path = tmp_path / "physical.apk"
    names = [f"Count{number:03d}" for number in range(1, count + 1)]
    standard = count == 256
    page_size = 91 if standard else 17
    entries = dex_entries(names, standard=standard)
    expected = dict(zip((f"Loracle/{name};" for name in names), entries, strict=True))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for entry, data in entries.items():
            archive.writestr(entry, data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    with closing(DroidAscService(replace(settings, java_executable="java-must-not-run"))) as svc:
        opened = svc.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        assert opened["status"] == "ok" and opened["sha256"] == digest
        assert opened["entry_count"] == count
        handle = opened["analysis_id"]

        classes = collect(svc, handle, count, page_size=page_size, operation="list_classes")
        assert [row["class_name"] for row in classes] == list(expected)
        prepared_entry = {row["class_name"]: row["dex_entry"] for row in classes}

        all_classes = collect(
            svc, handle, count, page_size=page_size, operation="list_classes", class_scope="all"
        )
        assert {row["class_name"]: row["path"] for row in all_classes} == expected
        assert {row.get("logical_header_offset") for row in all_classes} == {
            None if standard else 0
        }

        last = f"Loracle/{names[-1]};"
        outline = svc.query_dex_session(
            handle, operation="get_class_outline", class_name=last, offset=0, limit=17
        )
        assert outline["status"] == "ok" and outline["class_name"] == last

        rows = collect(
            svc,
            handle,
            count,
            page_size=page_size,
            operation="find_string_refs",
            value="value-Count",
        )
        caller_suffix = "->hello()Ljava/lang/String;"
        assert {row["caller"]: row["dex_entry"] for row in rows} == {
            owner + caller_suffix: entry for owner, entry in prepared_entry.items()
        }
        assert all(
            row["opcode"] == "const-string" and row["instruction_offset"] == 0 for row in rows
        )
        tail = collect(svc, handle, 1, operation="find_string_refs", value=f"value-{names[-1]}")
        assert tail[0]["caller"] == last + caller_suffix
        assert svc.close_artifact(handle)["closed"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_large_aab_keeps_module_provenance_and_expansion_budget(settings, tmp_path):
    path = tmp_path / "multi.aab"
    names = [f"Bundle{number:03d}" for number in range(1, 66)]
    modules = ("base", "feature")
    size = 0
    with zipfile.ZipFile(path, "w") as archive:
        for module, classes in zip(modules, (names[:33], names[33:]), strict=True):
            for entry, data in dex_entries(classes, standard=True).items():
                archive.writestr(f"{module}/dex/{entry}", data)
                size += len(data)

    with closing(DroidAscService(replace(settings, java_executable="java-must-not-run"))) as svc:
        opened = svc.open_artifact_session(str(path), module="*", max_uncompressed_bytes=size)
        assert opened["status"] == "ok", (opened.get("code"), opened.get("message"))
        assert opened["class_count"] == len(names)
        assert opened["selected_modules"] == list(modules)
        assert [row["module"] for row in opened["sources"]] == ["base"] * 33 + ["feature"] * 32
        handle = opened["session_id"]
        rows = collect(svc, handle, len(names), page_size=37, operation="list_classes")
        assert [row["class_name"] for row in rows] == [f"Loracle/{name};" for name in names]
        assert svc.close_artifact(handle)["closed"]

        limited = svc.open_artifact_session(str(path), module="*", max_uncompressed_bytes=size - 1)
        assert (limited["status"], limited["code"]) == ("error", "container_limit")
        assert not svc.sessions.entries and not svc.sessions.reserved


def test_large_split_set_combines_over_64_physical_entries_with_split_provenance(
    settings, tmp_path
):
    path = tmp_path / "splits.apks"
    names = [f"Split{number:03d}" for number in range(1, 66)]
    split_names = ("splits/base.apk", "splits/feature.apk")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as outer:
        for split, classes in zip(split_names, (names[:33], names[33:]), strict=True):
            nested = io.BytesIO()
            with zipfile.ZipFile(nested, "w", compression=zipfile.ZIP_STORED) as apk:
                for entry, data in dex_entries(classes).items():
                    apk.writestr(entry, data)
            outer.writestr(split, nested.getvalue())

    with closing(DroidAscService(replace(settings, java_executable="java-must-not-run"))) as svc:
        loaded = svc.load_artifact(str(path), max_uncompressed_bytes=1024**2)
        assert loaded["status"] == "ok"
        combined = svc.open_split_set(loaded["analysis_id"], list(reversed(split_names)))
        assert combined["status"] == "ok", (combined.get("code"), combined.get("message"))
        assert combined["selected_splits"] == list(split_names)
        assert combined["class_count"] == len(names)
        assert len(combined["sources"]) == len(names)
        assert svc.close_artifact(loaded["analysis_id"])["closed"]
        handle = combined["analysis_id"]

        classes = collect(svc, handle, len(names), operation="list_classes", class_scope="all")
        assert [row["class_name"] for row in classes] == [f"Loracle/{name};" for name in names]
        last = classes[-1]
        assert last["path"] == "splits/feature.apk!/classes32.dex"
        assert last["logical_header_offset"] == 0
        refs = collect(svc, handle, 1, operation="find_string_refs", value="value-Split065")
        source = next(
            item for item in combined["sources"] if item["dex_entry"] == refs[0]["dex_entry"]
        )
        assert source["split_entry"] == "splits/feature.apk"
        assert source["split_dex_entry"] == "classes32.dex"
        assert svc.close_artifact(handle)["closed"]


def test_large_dex041_keeps_original_physical_storage_and_last_logical_view(settings, tmp_path):
    names = [f"Logical{number:03d}" for number in range(1, 68)]
    raw = dex041_container(tuple(names))
    path = tmp_path / "logical.dex"
    path.write_bytes(raw)
    offsets = []
    position = 0
    while position < len(raw):
        offsets.append(position)
        position += struct.unpack_from("<I", raw, position + 32)[0]
    assert len(offsets) == len(names) and position == len(raw)

    with closing(DroidAscService(replace(settings, java_executable="java-must-not-run"))) as svc:
        opened = svc.open_dex_session([str(path)])
        assert opened["status"] == "ok", (opened.get("code"), opened.get("message"))
        assert opened["class_count"] == len(names)
        assert [row["logical_header_offset"] for row in opened["sources"]] == offsets
        assert sum(row["stored_size_bytes"] for row in opened["sources"]) == len(raw)
        assert {row["sha256"] for row in opened["sources"]} == {hashlib.sha256(raw).hexdigest()}

        handle = opened["session_id"]
        root = Path(svc.sessions.entries[handle].storage.name)
        with zipfile.ZipFile(root / "analysis.apk") as archive:
            assert archive.read("classes.dex") == raw
            assert archive.read("classes67.dex") == b""
        items = collect(svc, handle, len(names), operation="list_classes")
        assert [row["class_name"] for row in items] == [f"Loracle/{name};" for name in names]
        tail = collect(svc, handle, 1, operation="find_string_refs", value=f"value-{names[-1]}")
        assert tail[0]["dex_entry"] == "classes67.dex"
        assert tail[0]["caller"] == f"Loracle/{names[-1]};->hello()Ljava/lang/String;"
        assert svc.close_artifact(handle)["closed"]
