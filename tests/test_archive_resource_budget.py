"""Larger handle-bound resource pages preserve bytes, provenance and worker budgets."""

import base64
import hashlib
import json
import sys
import zipfile

import pytest

from droidasc_mcp import archive_worker as worker
from droidasc_mcp.archive_checks import (
    DEFAULT_ARCHIVE_RESOURCE_BYTES,
    DEFAULT_ARCHIVE_RESPONSE_BYTES,
    MAX_ARCHIVE_RESOURCE_BYTES,
    MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES,
    archive_response_cap,
)

RESOURCE_PATH = "assets/medium + bytes.bin"


def make_archive(tmp_path, data, entry_path=RESOURCE_PATH, *, suffix="apk", compression=8):
    path = tmp_path / f"private.{suffix}"
    with zipfile.ZipFile(path, "w", compression=compression) as out:
        out.writestr(entry_path, data)
    return path


def request_for(
    path, *, entry_path=RESOURCE_PATH, cap=MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES, **query
):
    return {
        "apk_path": str(path),
        "allowed_roots": [str(path.parent)],
        "max_input_bytes": 16 * 1024**2,
        "max_output_bytes": cap,
        "max_page_size": 100,
        "expected_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "original_path": f"external + \u2603.{path.suffix[1:]}",
        "query": {
            "operation": "read_entry",
            "entry_path": entry_path,
            "max_bytes": MAX_ARCHIVE_RESOURCE_BYTES,
            "decode_xml": False,
            **query,
        },
    }


def worker_page(tmp_path, monkeypatch, capsysbinary, request):
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["archive_worker", str(request_path)])
    worker.main()
    data = capsysbinary.readouterr().out
    assert data.endswith(b"\n") and len(data) <= request["max_output_bytes"]
    return json.loads(data), len(data)


def returned_bytes(result):
    if result["encoding"] == "base64":
        return base64.b64decode(result["content"], validate=True)
    assert result["encoding"] == "utf-8"
    return result["content"].encode("utf-8")


@pytest.mark.parametrize(
    ("overrides", "source_bound", "large"),
    [
        ({}, True, True),
        ({"max_bytes": DEFAULT_ARCHIVE_RESOURCE_BYTES + 1}, True, True),
        ({"max_bytes": DEFAULT_ARCHIVE_RESOURCE_BYTES}, True, False),
        ({"max_bytes": MAX_ARCHIVE_RESOURCE_BYTES + 1}, True, False),
        ({"max_bytes": True}, True, False),
        ({"operation": "list_entries"}, True, False),
        ({}, False, False),
    ],
)
def test_large_budget_is_only_for_explicit_source_bound_reads(overrides, source_bound, large):
    query = {"operation": "read_entry", "max_bytes": MAX_ARCHIVE_RESOURCE_BYTES, **overrides}
    assert archive_response_cap(query, source_bound=source_bound) == (
        MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES if large else DEFAULT_ARCHIVE_RESPONSE_BYTES
    )


def test_large_binary_page_accepts_one_mib_and_retains_existing_default(
    tmp_path, monkeypatch, capsysbinary
):
    original = bytes(range(256)) * (MAX_ARCHIVE_RESOURCE_BYTES // 256)
    path = make_archive(tmp_path, original)
    request = request_for(path)
    whole, encoded_bytes = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert whole["status"] == "ok" and whole["crc_verified"] is True
    assert whole["content_complete"] and whole["next_byte_offset"] is None
    assert whole["encoding"] == "base64" and returned_bytes(whole) == original
    assert whole["returned_bytes"] == MAX_ARCHIVE_RESOURCE_BYTES
    assert MAX_ARCHIVE_RESOURCE_BYTES < encoded_bytes < MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES
    assert whole["apk_sha256"] == request["expected_sha256"]
    assert whole["apk_path"] == request["original_path"]

    request["query"]["max_bytes"] = DEFAULT_ARCHIVE_RESOURCE_BYTES
    default, encoded_bytes = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert default["status"] == "partial" and default["crc_verified"] is False
    assert default["next_byte_offset"] == DEFAULT_ARCHIVE_RESOURCE_BYTES
    assert returned_bytes(default) == original[:DEFAULT_ARCHIVE_RESOURCE_BYTES]
    assert encoded_bytes < DEFAULT_ARCHIVE_RESPONSE_BYTES


def test_entry_larger_than_one_mib_keeps_original_continuation(tmp_path, monkeypatch, capsysbinary):
    original = bytes(range(256)) * ((MAX_ARCHIVE_RESOURCE_BYTES // 256) + 1)
    request = request_for(make_archive(tmp_path, original))
    first, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert first["status"] == "partial" and first["crc_verified"] is False
    assert first["next_byte_offset"] == MAX_ARCHIVE_RESOURCE_BYTES
    request["query"].update(byte_offset=first["next_byte_offset"], max_bytes=256)
    tail, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert tail["status"] == "ok" and tail["crc_verified"] is False
    assert tail["next_byte_offset"] is None and tail["content_complete"]
    assert returned_bytes(first) + returned_bytes(tail) == original


@pytest.mark.parametrize("mode", ["unsigned_archive", "unsigned_dex", "wrong_sha256"])
def test_large_read_rejects_stateless_reads_and_wrong_hash(tmp_path, mode):
    path = make_archive(tmp_path, b"synthetic raw content")
    request = request_for(path)
    if mode == "unsigned_archive":
        request.pop("expected_sha256")
    elif mode == "unsigned_dex":
        path = tmp_path / "original.DEX"
        path.write_bytes(b"raw bytes only")
        request = request_for(path, entry_path=path.name)
        request.pop("expected_sha256")
    else:
        request["expected_sha256"] = "0" * 64
    result = worker.analyze(request)
    assert result["status"] == "error"
    assert result["code"] == ("input_changed" if mode == "wrong_sha256" else "invalid_query")
    assert "content" not in result


@pytest.mark.parametrize("cap", [48 * 1024, MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES])
def test_large_raw_dex_pages_remain_hash_bound_and_lossless(
    tmp_path, monkeypatch, capsysbinary, cap
):
    path = tmp_path / "sample + physical.DEX"
    original = b"dex\n041\0" + bytes(range(256)) * 1024
    path.write_bytes(original)
    request = request_for(path, entry_path=path.name, cap=cap)
    digest, digests = worker._digest, []

    def track_digest(handle):
        value = digest(handle)
        digests.append(value)
        return value

    monkeypatch.setattr(worker, "_digest", track_digest)
    offset, chunks = 0, []
    while True:
        request["query"]["byte_offset"] = offset
        result, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert result["artifact_sha256"] == request["expected_sha256"]
        assert result["artifact_path"] == request["original_path"] and result["path"] == path.name
        assert result["format_validation"] == "not_performed" and not result["decoded"]
        assert "crc_verified" not in result and "crc32" not in result
        assert result["byte_offset"] == offset
        chunk = returned_bytes(result)
        assert len(chunk) == result["returned_bytes"] > 0
        chunks.append(chunk)
        if result["content_complete"]:
            assert result["status"] == "ok" and result["next_byte_offset"] is None
            break
        assert result["status"] == "partial" and result["next_byte_offset"] == offset + len(chunk)
        offset = result["next_byte_offset"]
    assert b"".join(chunks) == original
    assert digests == [request["expected_sha256"]] * (2 * len(chunks))
    assert (len(chunks) == 1) == (cap == MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES)


@pytest.mark.parametrize(
    ("original", "expected_encoding"),
    [
        (b"ordinary text\n" * 18000, "utf-8"),
        ('\U0001f600\u2603\\"\t'.encode() * 24000, "base64"),
        (bytes(range(256)) * 1024, "base64"),
    ],
    ids=["ascii-text", "escaped-unicode", "binary"],
)
def test_configured_ceiling_yields_progressing_complete_bytes(
    tmp_path, monkeypatch, capsysbinary, original, expected_encoding
):
    path = make_archive(tmp_path, original)
    request = request_for(path, cap=48 * 1024)
    offset = 0
    collected = []
    while True:
        request["query"]["byte_offset"] = offset
        result, size = worker_page(tmp_path, monkeypatch, capsysbinary, request)
        assert result["apk_sha256"] == request["expected_sha256"]
        assert result["byte_offset"] == offset
        assert result["crc_verified"] is (offset == 0)
        data = returned_bytes(result)
        assert len(data) == result["returned_bytes"] > 0
        collected.append(data)
        if result["content_complete"]:
            assert result["status"] == "ok" and result["next_byte_offset"] is None
            break
        assert size > request["max_output_bytes"] - 16
        assert result["status"] == "partial" and result["truncated"]
        assert result["encoding"] == expected_encoding
        assert result["next_byte_offset"] == offset + len(data)
        offset = result["next_byte_offset"]
        assert offset < len(original)
    assert b"".join(collected) == original


def test_full_escaped_unicode_switches_encoding_only_when_full_text_does_not_fit(
    tmp_path, monkeypatch, capsysbinary
):
    original = "\U0001f600".encode() * 50000
    path = make_archive(tmp_path, original)
    constrained = request_for(path, cap=300 * 1024)
    page, _ = worker_page(tmp_path, monkeypatch, capsysbinary, constrained)
    assert page["encoding"] == "base64" and page["content_complete"]
    assert returned_bytes(page) == original

    unconstrained = request_for(path)
    page, _ = worker_page(tmp_path, monkeypatch, capsysbinary, unconstrained)
    assert page["encoding"] == "utf-8" and page["content_complete"]
    assert returned_bytes(page) == original


def test_xml_budget_trims_same_buffer_and_keeps_aab_provenance(tmp_path, monkeypatch, capsysbinary):
    from lxml import etree

    entry = "base/res/xml/synthetic.xml"
    original = b"<doc>" + (b"sample " * 40000) + b"</doc>"
    expected = etree.tostring(etree.fromstring(original), encoding="utf-8", pretty_print=True)
    path = make_archive(tmp_path, original, entry, suffix="aab")
    request = request_for(path, entry_path=entry, cap=20 * 1024, decode_xml=True)
    original_parse, original_open, original_digest = (
        worker.aab_resource_document,
        zipfile.ZipFile.open,
        worker._digest,
    )
    seen = []

    def track_parse(data):
        seen.append("decode")
        return original_parse(data)

    def track_open(archive, *args, **kwargs):
        seen.append("open")
        return original_open(archive, *args, **kwargs)

    def track_digest(handle):
        seen.append("digest")
        return original_digest(handle)

    monkeypatch.setattr(worker, "aab_resource_document", track_parse)
    monkeypatch.setattr(zipfile.ZipFile, "open", track_open)
    monkeypatch.setattr(worker, "_digest", track_digest)
    result, size = worker_page(tmp_path, monkeypatch, capsysbinary, request)
    assert seen == ["digest", "open", "decode", "digest"]
    assert result["status"] == "partial" and result["decoded"] and result["crc_verified"]
    assert result["path"] == entry and result["module"] == "base" and result["kind"] == "resource"
    assert result["artifact_sha256"] == request["expected_sha256"]
    assert size > request["max_output_bytes"] - 16
    assert returned_bytes(result) == expected[: result["next_byte_offset"]]


def test_no_room_for_one_byte_is_explicit_error_not_nonprogressing_cursor(
    tmp_path, monkeypatch, capsysbinary
):
    path = make_archive(tmp_path, b"fixture content")
    result, _ = worker_page(tmp_path, monkeypatch, capsysbinary, request_for(path, cap=128))
    assert result["status"] == "error" and result["code"] == "response_limit"
    assert "next_byte_offset" not in result and "content" not in result
