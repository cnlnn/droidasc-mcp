"""Supervised, bounded APK inventory and resource reads without extraction."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import stat
import struct
import sys
import zipfile
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path

from .archive_checks import (
    DEFAULT_ARCHIVE_RESOURCE_BYTES,
    DEFAULT_ARCHIVE_RESPONSE_BYTES,
    MAX_ARCHIVE_RESOURCE_BYTES,
    MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES,
    MAX_ENTRIES,
    archive_entries,
    archive_response_cap,
    large_resource_page,
    safe_name,
)
from .archive_checks import file_digest as _digest
from .archive_checks import file_identity as _identity
from .archive_errors import ArchiveError, DuplicateActivityDeclarationError
from .container_policy import is_dex_member
from .manifest import (
    COMPLETE_COMPACT_PREFIX,
    MAX_MANIFEST_SNAPSHOT_BYTES,
    PRESERVE_AMBIGUOUS_ACTIVITIES,
    compact_summary,
    read_snapshot_bytes,
)

MAX_READ_BYTES = DEFAULT_ARCHIVE_RESOURCE_BYTES
MAX_XML_BYTES = 4 * 1024 * 1024
MAX_XML_NODES = 20_000
AAPT2_PROTOBUF_XML = "aapt2_protobuf_xml"
KINDS = {"manifest", "resource", "asset", "native", "dex", "metadata", "other"}


class _DecoderWarnings(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.reported = False

    def emit(self, record):
        self.reported = True


def _native_library_parts(name, artifact_kind):
    if not name.endswith(".so"):
        return None
    parts = name.split("/")
    if len(parts) == 3 and (parts[0] == "lib" or artifact_kind == "aar" and parts[0] == "jni"):
        return parts[1], parts[2]
    return None


def entry_kind(name, artifact_kind=None):
    if artifact_kind == "aab":
        from .containers import AAB_METADATA_DIRECTORY, aab_module

        if name == "BundleConfig.pb" or name.startswith(AAB_METADATA_DIRECTORY + "/"):
            return "metadata"
        if aab_module(name, navigation=True) is not None:
            relative = name.partition("/")[2]
            if relative == "manifest/AndroidManifest.xml":
                return "manifest"
            if relative == "native.pb":
                return "metadata"
            if relative == "resources.pb" or relative.startswith("root/"):
                return "resource"
            if relative.startswith("dex/") and is_dex_member(relative):
                return "dex"
            return entry_kind(relative)
    if name == "AndroidManifest.xml":
        return "manifest"
    if name.startswith("assets/"):
        return "asset"
    if name.startswith("res/") or name == "resources.arsc":
        return "resource"
    if _native_library_parts(name, artifact_kind) is not None:
        return "native"
    if "/" not in name and (
        is_dex_member(name)
        if artifact_kind != "aab"
        else re.fullmatch(r"classes(?:\d+)?\.dex", name)
    ):
        return "dex"
    return "metadata" if name.startswith("META-INF/") else "other"


def entry_row(info, artifact_kind=None, *, kind=None):
    if kind is None:
        kind = entry_kind(info.filename, artifact_kind)
    row = {
        "path": info.filename,
        "kind": kind,
        "size_bytes": info.file_size,
        "compressed_size_bytes": info.compress_size,
        "crc32": f"{info.CRC:08x}",
        "encrypted": bool(info.flag_bits & 1),
        "abi": info.filename.split("/")[-2] if kind == "native" else None,
    }
    if artifact_kind == "aab":
        from .containers import aab_module

        module = aab_module(info.filename, navigation=True)
        if module is not None:
            row["module"] = module
    return row


def page(rows, offset, limit):
    items = rows[offset : offset + limit]
    more = offset + len(items) < len(rows)
    return {
        "items": items,
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "has_more": more,
        "next_offset": offset + len(items) if more else None,
    }


def _native_libraries(entries, artifact_kind, selection, offset, limit):
    modules = None
    if artifact_kind == "aab":
        from .containers import selected_modules

        modules = selected_modules(entries, selection)
    selected = set(modules or ())
    origins, abis = [], set()
    for path, info in entries.items():
        module, _, relative = path.partition("/") if modules is not None else ("", "", path)
        if (modules is not None and module not in selected) or info.is_dir():
            continue
        origin = _native_library_parts(relative, artifact_kind)
        if origin is None:
            continue
        abi, name = origin
        origins.append((abi, name, path))
        abis.add(abi)
    preview, preview_bytes = [], 0
    for abi in sorted(abis)[:100]:
        preview_bytes += len(json.dumps(abi)) + 1
        if preview_bytes > 16 * 1024:
            break
        preview.append(abi)
    result = page(sorted(origins), offset, limit)
    result["items"] = [
        {
            "abi": abi,
            "name": name,
            "path": path,
            "size_bytes": entries[path].file_size,
            "compressed_size_bytes": entries[path].compress_size,
            **({"module": path.partition("/")[0]} if modules is not None else {}),
        }
        for abi, name, path in result["items"]
    ]
    return {
        "status": "ok",
        "native_scope": (
            "not_archive"
            if artifact_kind == "dex"
            else "selected_aab_modules"
            if modules is not None
            else "archive"
        ),
        **({"selected_modules": modules} if modules is not None else {}),
        "abis": preview,
        "abi_count": len(abis),
        "abis_truncated": len(abis) > len(preview),
        **result,
    }


class _ManifestSnapshot:
    """Optional full component snapshot in a private, worker-owned path."""

    def __init__(self, path, budget, source_sha256, digest, complete_compact, activity_policy):
        self.path = path
        self.budget = budget
        self.source_sha256 = source_sha256
        self.digest = digest
        self.complete_compact = complete_compact
        self.activity_policy = activity_policy
        self.pending = None

    @classmethod
    def from_request(cls, request, source_sha256):
        spec, query = request.get("manifest_snapshot"), request["query"]
        if (
            query.get("operation") != "manifest_summary"
            or query.get("view", "detailed") not in ("detailed", "compact")
            or request.get("expected_sha256") != source_sha256
            or not isinstance(spec, dict)
        ):
            return None
        path, budget = spec.get("path"), spec.get("budget")
        digest = spec.get("sha256")
        if (
            not isinstance(path, str)
            or not Path(path).is_absolute()
            or type(budget) is not int
            or budget < 1
            or (
                "sha256" in spec
                and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest))
            )
        ):
            return None
        preserve = query.get("allow_ambiguous_activities") is True
        return cls(
            Path(path),
            min(budget, MAX_MANIFEST_SNAPSHOT_BYTES),
            source_sha256,
            digest,
            complete_compact=not preserve and spec.get("complete_compact") is True,
            activity_policy=PRESERVE_AMBIGUOUS_ACTIVITIES if preserve else None,
        )

    def _checked_bytes(self):
        if self.digest is None:
            return None
        encoded = read_snapshot_bytes(self.path, self.budget)
        if encoded is not None and hashlib.sha256(encoded).hexdigest() == self.digest:
            return encoded
        return None

    def load(self, entry):
        if self.digest is None:
            return None
        try:
            encoded = self._checked_bytes()
            if encoded is None:
                return None
            snapshot = json.loads(encoded)
            if (
                not isinstance(snapshot, dict)
                or snapshot.get("version") != 1
                or snapshot.get("source_sha256") != self.source_sha256
                or snapshot.get("entry") != entry
            ):
                return None
            summary = snapshot.get("summary")
            if (
                isinstance(summary, dict)
                and isinstance(summary.get("items"), list)
                and summary.get("activity_declaration_policy") == self.activity_policy
                and summary.get("xml_format")
                in {"text_xml", "android_binary_xml", AAPT2_PROTOBUF_XML}
                and isinstance(summary.get("decoding_warnings"), list)
            ):
                return summary
        except (OSError, TypeError, ValueError, RecursionError):
            pass
        return None

    def load_complete_compact(self, entry, offset, limit):
        if not self.complete_compact or offset != 0:
            return None
        try:
            encoded = self._checked_bytes()
            if encoded is None or not encoded.startswith(COMPLETE_COMPACT_PREFIX):
                return None
            result = json.loads(encoded[len(COMPLETE_COMPACT_PREFIX) :])
            if (
                not isinstance(result, dict)
                or result.get("status") != "ok"
                or result.get("view") != "compact"
                or result.get("activity_declaration_policy") is not None
                or result.get("apk_sha256") != self.source_sha256
                or not isinstance(result.get("entry"), dict)
                or result["entry"].get("path") != entry
                or result.get("offset") != offset
                or result.get("limit") != limit
                or result.get("has_more") is not False
                or result.get("next_offset") is not None
                or not isinstance(result.get("items"), list)
                or result.get("total") != len(result["items"])
            ):
                return None
            return {
                key: value
                for key, value in result.items()
                if key not in {"apk_path", "apk_size_bytes", "apk_sha256"}
            }
        except (OSError, TypeError, ValueError, RecursionError):
            return None

    def export(self):
        if self.pending is None:
            return
        entry, build_summary = self.pending
        try:
            document = {
                "version": 1,
                "source_sha256": self.source_sha256,
                "entry": entry,
                "summary": build_summary(),
            }
            encoded = bytearray()
            encoder = json.JSONEncoder(separators=(",", ":"), ensure_ascii=True)
            for chunk in encoder.iterencode(document):
                if len(chunk) > self.budget - len(encoded):
                    return
                encoded.extend(chunk.encode("ascii"))
        except (OSError, TypeError, ValueError, RecursionError):
            return
        self._write(encoded)

    def export_complete_compact(self, encoded):
        if self.complete_compact and len(COMPLETE_COMPACT_PREFIX) + len(encoded) <= self.budget:
            self._write(COMPLETE_COMPACT_PREFIX, encoded)

    def _write(self, *chunks):
        # Retained paths belong to the session store, even after eviction.
        if self.digest is not None:
            return
        try:
            handle = self.path.open("xb")
        except OSError:
            return
        try:
            with handle:
                for chunk in chunks:
                    handle.write(chunk)
        except OSError:
            with suppress(OSError):
                self.path.unlink(missing_ok=True)


def _manifest_page(summary, offset, limit):
    return {
        **{key: value for key, value in summary.items() if key != "items"},
        **page(summary["items"], offset, limit),
    }


def _manifest_snapshot_summary(full, xml_format, warnings):
    return {
        "xml_format": xml_format,
        "decoding_warnings": warnings,
        **{
            key: value
            for key, value in full.items()
            if key not in {"offset", "limit", "total", "has_more", "next_offset"}
        },
    }


def _entries(archive):
    return archive_entries(archive, max_entries=MAX_ENTRIES)


def _read(archive, info, budget):
    if info.is_dir():
        raise ArchiveError("entry_is_directory", "Select a file entry")
    if info.flag_bits & 1:
        raise ArchiveError("encrypted_entry", "Encrypted archive entries are unsupported")
    with archive.open(info) as stream:
        data = stream.read(budget + 1)
    complete = len(data) <= budget and len(data) == info.file_size
    return data[:budget], complete


def _read_nested_jar(archive, info, budget):
    if info.file_size > min(64 * 1024**2, budget):
        raise ArchiveError("container_limit", "Nested JAR exceeds expansion budget")
    raw, complete = _read(archive, info, budget)
    if not complete:
        raise ArchiveError("invalid_archive", "Nested JAR is incomplete")
    return raw


def _check_binary_xml(data):
    """Check chunk bounds and balanced tag IDs before a repairing XML decoder runs."""
    offset, roots, stack = 8, 0, []
    while offset < len(data):
        if offset + 8 > len(data):
            raise ArchiveError("invalid_xml", "Binary XML has a truncated chunk header")
        kind, header, size = struct.unpack_from("<HHI", data, offset)
        if header < 8 or size < header or offset + size > len(data):
            raise ArchiveError("invalid_xml", "Binary XML chunk exceeds its document bounds")
        if kind in {0x0102, 0x0103}:
            minimum = 20 if kind == 0x0102 else 8
            if header != 16 or size < header + minimum:
                raise ArchiveError("invalid_xml", "Binary XML tag chunk is incomplete")
            tag = struct.unpack_from("<II", data, offset + header)
            if kind == 0x0102:
                if not stack:
                    roots += 1
                stack.append(tag)
                if len(stack) > 256:
                    raise ArchiveError("xml_limit", "Binary XML exceeds the nesting budget")
            elif not stack or stack.pop() != tag:
                raise ArchiveError("invalid_xml", "Binary XML closing tag does not match")
        offset += size
    if stack or roots != 1:
        raise ArchiveError("invalid_xml", "Binary XML has no single complete element tree")


def xml_document(data):
    """Decode complete Android binary XML or parse text XML with DTDs disabled."""
    return _xml_document(data)


def aab_manifest_document(data):
    return _xml_document(data, protobuf="manifest")


def aab_resource_document(data):
    return _xml_document(data, protobuf="resource")


def _xml_document(data, *, protobuf=None, intent_references=None):
    from lxml import etree

    binary = data[:4] == b"\x03\x00\x08\x00"
    warnings = []
    if binary:
        if len(data) < 8 or int.from_bytes(data[4:8], "little") != len(data):
            raise ArchiveError("invalid_xml", "Binary XML length does not match the entry")
        _check_binary_xml(data)
        from ._vendor.axml.axml import AXMLPrinter
        from ._vendor.axml.utils.exceptions import NoDecoderFoundError, ResParserError

        logger, reported = logging.getLogger("axml"), _DecoderWarnings()
        logger.addHandler(reported)
        try:
            if intent_references is None:
                printer = AXMLPrinter(data)
            else:
                from functools import partial

                from .manifest_intent_resources import capture_axml

                compiled = {}
                printer = AXMLPrinter(data, on_attribute=partial(capture_axml, compiled))
            if not printer.is_valid():
                raise ArchiveError("invalid_xml", "Binary XML is malformed")
            if printer.is_packed():
                warnings.append("decoder_reported_packing_or_format_warning")
            data = printer.get_xml(pretty=False)
            if not isinstance(data, bytes):
                raise ArchiveError("invalid_xml", "Binary XML has no complete document")
        except (
            ValueError,
            IndexError,
            KeyError,
            TypeError,
            struct.error,
            ArithmeticError,
            AssertionError,
            NoDecoderFoundError,
            ResParserError,
        ) as exc:
            raise ArchiveError("invalid_xml", "Binary XML could not be decoded") from exc
        finally:
            logger.removeHandler(reported)
        if reported.reported:
            warnings.append("decoder_logged_warning_or_error")
    if len(data) > MAX_XML_BYTES:
        raise ArchiveError("xml_limit", "Decoded XML exceeds the byte budget")
    try:
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        root = etree.fromstring(data, parser)
        if root.getroottree().docinfo.doctype:
            raise ArchiveError("invalid_xml", "DTD-bearing XML is unsupported")
        if sum(1 for _ in root.iter()) > MAX_XML_NODES:
            raise ArchiveError("xml_limit", "XML exceeds the node budget")
        if binary and intent_references is not None:
            try:
                for original, element in zip(
                    printer.root.iter("data"), root.iter("data"), strict=True
                ):
                    if original in compiled:
                        intent_references[element] = compiled[original]
            except ValueError as exc:
                raise ArchiveError("invalid_xml", "Binary intent data could not be mapped") from exc
        return root, "android_binary_xml" if binary else "text_xml", warnings
    except etree.XMLSyntaxError as exc:
        if protobuf is None or binary:
            raise ArchiveError("invalid_xml", "Entry is not well-formed XML") from exc

    from .aab_xml import decode_aab_xml

    root, warnings = decode_aab_xml(
        data, max_bytes=MAX_XML_BYTES, max_nodes=MAX_XML_NODES, intent_references=intent_references
    )
    if protobuf == "manifest" and root.tag != "manifest":
        raise ArchiveError("invalid_manifest", "Root element must be manifest")
    return root, AAPT2_PROTOBUF_XML, warnings


def _content_options(query, *, max_page_bytes=MAX_READ_BYTES):
    max_bytes = query.get("max_bytes", 16 * 1024)
    if type(max_bytes) is not int or not 1 <= max_bytes <= max_page_bytes:
        raise ArchiveError("invalid_query", f"max_bytes must be between 1 and {max_page_bytes}")
    decode_xml = query.get("decode_xml", True)
    byte_offset = query.get("byte_offset", 0)
    if type(byte_offset) is not int or byte_offset < 0:
        raise ArchiveError("invalid_query", "byte_offset must be a nonnegative integer")
    if type(decode_xml) is not bool:
        raise ArchiveError("invalid_query", "decode_xml must be a boolean")
    return max_bytes, byte_offset, decode_xml


def _content(archive, info, query, *, large_page=None, origin_path=None, decode_document=None):
    max_bytes, byte_offset, decode_xml = _content_options(
        query,
        max_page_bytes=MAX_ARCHIVE_RESOURCE_BYTES if large_page is not None else MAX_READ_BYTES,
    )
    is_xml = info.filename.lower().endswith(".xml") and decode_xml
    # XML needs a complete bounded document; raw reads need only the requested prefix.
    budget = MAX_XML_BYTES if is_xml and info.file_size <= MAX_XML_BYTES else max_bytes
    paged_raw = byte_offset and (not is_xml or info.file_size > MAX_XML_BYTES)
    if paged_raw:
        if info.is_dir() or info.flag_bits & 1:
            raise ArchiveError("invalid_entry", "Select an unencrypted regular file")
        with archive.open(info) as stream:
            stream.seek(min(byte_offset, info.file_size))
            data = stream.read(max_bytes + 1)
        complete = min(byte_offset, info.file_size) + len(data) == info.file_size
    else:
        data, complete = _read(archive, info, budget)
    result = {**entry_row(info), "crc_verified": complete and not paged_raw, "decoded": False}
    if origin_path is not None:
        result["path"] = origin_path
    if is_xml:
        if not complete or info.file_size > MAX_XML_BYTES:
            result["decoding_status"] = "input_limit"
        else:
            try:
                from lxml import etree

                decode = decode_document if decode_document is not None else xml_document
                root, xml_format, warnings = decode(data)
                decoded = etree.tostring(root, encoding="utf-8", pretty_print=True)
                if len(decoded) > MAX_XML_BYTES:
                    raise ArchiveError("xml_limit", "Serialized XML exceeds the byte budget")
                data = decoded
                result.update(
                    decoded=True,
                    decoding_status="ok_with_warnings" if warnings else "ok",
                    decoding_warnings=warnings,
                    xml_format=xml_format,
                )
            except ArchiveError as exc:
                result["decoding_status"] = exc.code
    else:
        result["decoding_status"] = "not_requested"
    result.update(resource_media(info.filename, decoded_xml=result["decoded"]))
    if is_xml and not paged_raw:
        data = data[byte_offset:]
    truncated = not complete or len(data) > max_bytes
    data = data[:max_bytes]
    if large_page is None:
        return {**result, **_content_page(data, byte_offset, truncated)}
    maximum, provenance = large_page
    metadata = {**provenance, **result}
    if origin_path is None:
        metadata.update(entry_row(info, query.get("artifact_kind")))
    return {**result, **_bounded_content_page(data, byte_offset, truncated, metadata, maximum)}


@contextmanager
def _nested_class_member(archive, entries, name, budget):
    # Round-trip the existing first-level JVM inventory origin. Never open a
    # filesystem path, guess between delimiters, or recurse into another JAR.
    jar, sep, leaf = name.partition("!/")
    if not sep or "!/" in leaf or not jar.lower().endswith(".jar"):
        yield None
        return
    if not leaf.lower().endswith(".class") or (outer := entries.get(jar)) is None:
        yield None
        return
    safe_name(jar)
    safe_name(leaf)
    raw = _read_nested_jar(archive, outer, budget)
    with zipfile.ZipFile(io.BytesIO(raw)) as nested:
        inner_entries = _entries(nested)
        if len(entries) + len(inner_entries) > MAX_ENTRIES:
            raise ArchiveError("entry_limit", "Combined archive inventory exceeds entry budget")
        info = inner_entries.get(leaf)
        remaining = budget - len(raw)
        if info is not None and info.file_size > remaining:
            raise ArchiveError("container_limit", "Nested JVM class exceeds expansion budget")
        yield (nested, info, remaining, jar) if info is not None else None


def _nested_class_resource(archive, entries, name, query, budget, large_page):
    with _nested_class_member(archive, entries, name, budget) as origin:
        if origin is None:
            return None
        nested, info, _, _ = origin
        return _content(nested, info, query, large_page=large_page, origin_path=name)


def _query_jvm_class(archive, entries, request, settings, workspace, provenance):
    from .jvm_release import declared_class_variant, declares_multi_release

    query = request["query"]
    name = query.get("entry_path")
    if not isinstance(name, str):
        raise ArchiveError("invalid_query", "A physical JVM class path is required")
    safe_name(name)
    if not name.lower().endswith(".class"):
        raise ArchiveError("invalid_query", "Select an exact .class member from apk_list_classes")
    outline = query["operation"] == "jvm_class_outline"
    hierarchy = outline and query.get("section") == "hierarchy"
    if hierarchy and (
        query["artifact_kind"] != "jar"
        or "!/" in name
        or name.startswith("META-INF/")
        or name == "module-info.class"
    ):
        return {
            "status": "not_applicable",
            "code": "jvm_hierarchy_not_applicable",
            "message": "Select a base class member from an explicitly loaded JAR",
            "entry_path": name,
        }
    budget = query.get("jvm_entry_budget")
    if type(budget) is not int or not 1 <= budget <= settings.max_apk_bytes:
        raise ArchiveError("invalid_query", "Invalid JVM class expansion budget")

    def class_input(owner, info, remaining, container=None):
        if info.file_size > remaining:
            raise ArchiveError("container_limit", "JVM class exceeds expansion budget")
        data, complete = _read(owner, info, remaining)
        if not complete:
            raise ArchiveError("invalid_archive", "JVM class member is incomplete")
        variant = declared_class_variant(info.filename)
        jar_owner = container is not None or query["artifact_kind"] == "jar"
        release = variant[1] if variant and jar_owner and declares_multi_release(owner) else None
        return data, {
            "class_entry": info.filename,
            **({"container_entry": container} if container is not None else {}),
            **({"jvm_release": release} if release is not None else {}),
        }

    if name in entries:
        data, origin = class_input(archive, entries[name], budget)
    elif hierarchy:
        return {"status": "not_applicable", "code": "entry_not_found", "entry_path": name}
    else:
        with _nested_class_member(archive, entries, name, budget) as member:
            if member is None:
                return {"status": "not_applicable", "code": "entry_not_found", "entry_path": name}
            data, origin = class_input(*member)
    meta = {"entry_path": name, **origin}
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        return {"status": "error", "code": "invalid_jvm_class", **meta}
    minor, major = struct.unpack_from(">HH", data, 4)
    meta.update(
        class_sha256=hashlib.sha256(data).hexdigest(),
        class_size_bytes=len(data),
        class_minor_version=minor,
        class_major_version=major,
    )
    if hierarchy:
        return _query_jvm_hierarchy(request, archive, entries, data, budget, {**provenance, **meta})
    if outline:
        return _query_jvm_outline(request, data, {**provenance, **meta})
    return _query_jvm_source(request, settings, data, workspace, {**provenance, **meta})


def _query_jvm_outline(request, data, provenance):
    from .jvm_outline import SECTIONS, class_outline
    from .reference_page import reference_page

    query = request["query"]
    offset, limit = _page_bounds(query, request["max_page_size"])
    section = query.get("section", "all")
    if not isinstance(section, str) or section not in SECTIONS:
        raise ArchiveError("invalid_query", "Unknown JVM outline section")
    ceiling = archive_response_cap(query, source_bound=True)
    maximum = min(ceiling, request["max_output_bytes"])
    try:
        outline = class_outline(data, section=section, offset=offset, limit=limit, maximum=maximum)
    except ArchiveError as exc:
        return {**provenance, "status": "error", "code": exc.code, "message": str(exc)}
    return reference_page({**provenance, **outline}, maximum, page_ceiling=ceiling)


def _query_jvm_hierarchy(request, archive, entries, data, budget, provenance):
    from .jvm_hierarchy import class_hierarchy
    from .reference_page import reference_page

    query = request["query"]
    offset, limit = _page_bounds(query, request["max_page_size"])
    remaining = budget - len(data)

    def read_class(path):
        nonlocal remaining
        info = entries.get(path)
        if info is None:
            return None
        if info.file_size > remaining:
            raise ArchiveError("container_limit", "JVM hierarchy exceeds archive expansion budget")
        content, complete = _read(archive, info, remaining)
        if not complete:
            raise ArchiveError("invalid_archive", "JVM hierarchy class member is incomplete")
        remaining -= len(content)
        return content

    ceiling = archive_response_cap(query, source_bound=True)
    maximum = min(ceiling, request["max_output_bytes"])
    try:
        result = class_hierarchy(
            data,
            provenance["class_entry"],
            read_class,
            offset=offset,
            limit=limit,
            root_sha256=provenance["class_sha256"],
        )
    except ArchiveError as exc:
        return {**provenance, "status": "error", "code": exc.code, "message": str(exc)}
    return reference_page({**provenance, **result}, maximum, page_ceiling=ceiling)


def _query_jvm_source(request, settings, data, workspace, meta):
    from .jvm_outline import hierarchy_header
    from .method_backend import render_jvm_source
    from .source_metadata import character_source_page
    from .worker_errors import DroidAscError

    query = request["query"]
    offset, limit = query.get("offset", 0), query.get("limit", 32_768)
    if type(offset) is not int or offset < 0 or type(limit) is not int or limit < 1:
        raise ArchiveError("invalid_query", "Invalid JVM class source page bounds")
    meta.update(source_format="java", source_scope="single_physical_jvm_class")
    settings = replace(
        settings,
        vineflower_jar=Path(home) if (home := request.get("vineflower_jar")) else None,
        java_executable=request.get("java_executable"),
        max_output_bytes=request["max_output_bytes"],
    )
    try:
        render, encoded = render_jvm_source(settings, data, workspace)
    except (DroidAscError, OSError) as exc:
        return {**meta, "status": "error", "code": "java_backend_error", "message": str(exc)}
    reply = {**meta, **render}
    if encoded is None:
        return reply
    try:
        reply["binary_name"] = hierarchy_header(data)[1].replace("/", ".")
    except ArchiveError as exc:
        return {**meta, "status": "error", "code": exc.code, "message": str(exc)}
    reply["source_sha256"] = hashlib.sha256(encoded).hexdigest()
    return character_source_page(
        reply,
        encoded.decode("utf-8"),
        None,
        offset=offset,
        limit=limit,
        maximum=settings.max_output_bytes,
    )


def resource_media(name=None, *, decoded_xml=False):
    if decoded_xml:
        return {"mime_type": "application/xml", "mime_type_source": "decoded_xml"}
    if name is not None:
        from mimetypes import guess_type

        try:
            # Guess from a virtual basename, never by treating an entry path as a URL.
            mime_type, compression = guess_type("./" + name.rsplit("/", 1)[-1])
        except (OSError, ValueError):
            pass
        else:
            if mime_type and not compression:
                return {"mime_type": mime_type, "mime_type_source": "filename"}
    return {"mime_type": "application/octet-stream", "mime_type_source": "fallback"}


def _content_text(data):
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    # UTF-8 control bytes are binary data too, not useful MCP text.
    return None if any(ord(c) < 32 and c not in "\n\r\t" for c in content) else content


def _content_page_fields(content, encoding, size, byte_offset, truncated):
    return {
        "content": content,
        "encoding": encoding,
        "returned_bytes": size,
        "byte_offset": byte_offset,
        "next_byte_offset": byte_offset + size if truncated else None,
        "truncated": truncated,
        "content_complete": not truncated,
        "status": "partial" if truncated else "ok",
    }


def _content_page(data, byte_offset, truncated):
    content = _content_text(data)
    if content is not None:
        return _content_page_fields(content, "utf-8", len(data), byte_offset, truncated)
    return _content_page_fields(
        base64.b64encode(data).decode("ascii"), "base64", len(data), byte_offset, truncated
    )


def _bounded_content_page(data, byte_offset, truncated, metadata, maximum):
    size = len(data)
    if not size and truncated:
        raise ArchiveError("response_limit", "No resource bytes fit the response budget")

    def page_fields(content, encoding, count):
        return _content_page_fields(
            content, encoding, count, byte_offset, truncated or count < size
        )

    def fits(encoding, count, encoded_size):
        # Empty content reserves its JSON quotes; the parent adds one line terminator.
        empty = {**metadata, **page_fields("", encoding, count)}
        return len(json.dumps(empty)) + encoded_size + 1 <= maximum

    def base64_fits(count):
        return fits("base64", count, 4 * ((count + 2) // 3))

    def text_fits(prefix, count):
        return fits("utf-8", count, len(json.dumps(prefix)) - 2)

    text = _content_text(data)
    if text is not None and text_fits(text, size):
        return page_fields(text, "utf-8", size)
    if base64_fits(size):
        return page_fields(base64.b64encode(data).decode("ascii"), "base64", size)

    def prefix_count(length, prefix_fits):
        # Full pages have different metadata; only partial prefixes are monotonic.
        lo, hi = 0, length
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if prefix_fits(mid):
                lo = mid
            else:
                hi = mid
        return lo

    binary_size = prefix_count(size, base64_fits)
    if text is not None:

        def prefix_fits(count):
            prefix = text[:count]
            return text_fits(prefix, len(prefix.encode("utf-8")))

        prefix = text[: prefix_count(len(text), prefix_fits)]
        prefix_size = len(prefix.encode("utf-8"))
        if prefix_size and prefix_size >= binary_size:
            return page_fields(prefix, "utf-8", prefix_size)
    if binary_size:
        return page_fields(
            base64.b64encode(data[:binary_size]).decode("ascii"), "base64", binary_size
        )
    raise ArchiveError("response_limit", "No resource bytes fit the response budget")


def _page_bounds(query, max_page_size):
    offset, limit = query.get("offset", 0), query.get("limit", 100)
    if type(offset) is not int or offset < 0 or type(limit) is not int:
        raise ArchiveError("invalid_query", "offset and limit must be integers")
    characters = query.get("operation") == "manifest_xml" and query.get("page_unit") == "characters"
    if limit < 1 or (not characters and limit > max_page_size):
        raise ArchiveError("invalid_query", "limit exceeds the configured page budget")
    return offset, limit


def _bounded_manifest_xml(result, maximum, *, encoded_size, source_bound):
    """Keep a contiguous XML prefix and count exactly the requested pagination unit."""
    reserve = 0
    if source_bound:
        # The session owner may add an artifact alias for the APK path and hash.
        reserve = 160 + len(json.dumps(result.get("apk_path", "")))
    budget = maximum - 1 - reserve
    if encoded_size <= budget:
        return result
    characters = result.get("page_unit") == "characters"
    text = result["xml"]
    offset, total = result["offset"], result["total"]
    count = len(text) if characters else min(result["limit"], max(0, total - offset))
    units = text if characters else text.split("\n") if count else []

    def prefix(length):
        end = offset + length
        shown = units[:length]
        return {
            **result,
            "xml": shown if characters else "\n".join(shown),
            "has_more": True,
            "next_offset": end,
            "page_limited_by": "response_bytes",
            "response_byte_limit": maximum - 1,
        }

    lo, hi, best = 1, min(count - 1, max(0, budget)), None
    while lo <= hi:
        size = (lo + hi) // 2
        candidate = prefix(size)
        if len(json.dumps(candidate)) <= budget:
            best, lo = candidate, size + 1
        else:
            hi = size - 1
    if best is not None:
        return best
    if count and not characters:
        return {
            "status": "error",
            "code": "response_limit",
            "message": (
                "A Manifest line does not fit; restart with page_unit=characters and offset=0"
            ),
            "retry_page_unit": "characters",
        }
    return {
        "status": "error",
        "code": "response_limit",
        "message": "No Manifest text fits the response budget",
    }


_RESOURCE_OPERATIONS = {"resource_inventory", "resource_lookup", "resource_value_page"}


def _resource_symbols(archive, entries, query, max_page_size):
    from .resource_symbols import (
        ResourceConfigurations,
        ResourceFilePaths,
        ResourceReferences,
        ResourceStyleReferences,
        inventory_page,
        lookup_resource_references,
    )
    from .resource_values import ResourceValues

    kind = query["artifact_kind"]
    if kind == "aab":
        from . import aab_resource_ids as reader
        from .containers import single_selected_module

        module = single_selected_module(
            entries, query.get("module_selection"), query.get("module"), subject="Resource table"
        )
        scope = {"module": module}
        path = module + "/resources.pb"
    else:
        from . import arsc_resource_ids as reader

        scope = {}
        path = "resources.arsc"
    if path not in entries:
        return {
            "status": "not_applicable",
            "code": "resource_table_not_found",
            **scope,
        }
    info = entries[path]
    if info.file_size > query["resource_table_budget"]:
        raise ArchiveError("resource_table_limit", "Resource table exceeds the handle byte budget")
    data, complete = _read(archive, info, info.file_size)
    if not complete:
        raise ArchiveError("invalid_resource_table", "Could not read a complete resource table")
    reply_budget = query["resource_reply_budget"]
    provenance = {
        "status": "ok",
        **scope,
        "entry": entry_row(info, kind),
        "table_sha256": hashlib.sha256(data).hexdigest(),
        "crc_verified": True,
    }
    if query["operation"] == "resource_inventory":
        offset, limit = _page_bounds(query, max_page_size)
        rows = reader.iter_resource_symbols(
            data, max_output_bytes=reply_budget, **query["parsed_inventory_filters"]
        )
        return {
            **provenance,
            "order": "table",
            **inventory_page(rows, offset, limit, reply_budget),
        }
    prefix = f"{scope['module']}/" if kind == "aab" else ""
    if query["operation"] == "resource_value_page":
        from .resource_value_page import ResourceValuePage

        page_values = ResourceValuePage(
            entries,
            prefix=prefix,
            max_output_bytes=reply_budget,
            value_offset=query["value_offset"],
            member_offset=query["member_offset"],
            limit=query["limit"],
            value_part=query.get("value_part"),
            part_offset=query.get("part_offset", 0),
        )
        items = lookup_resource_references(
            data,
            query["parsed_resource_references"],
            max_output_bytes=reply_budget,
            file_paths=None,
            resource_references=None,
            style_references=None,
            configurations=page_values.configurations,
            values=page_values,
            lookup_ids=reader.lookup_resource_ids,
            find_named_ids=reader.find_resource_ids_by_names,
        )
        return {
            **provenance,
            "items": items,
            "resource_values_resolved": False,
            "resource_value_scope": "declared",
            **({"value_page": page_values.result()} if items[0]["status"] == "ok" else {}),
        }
    file_paths = None
    if query.get("include_file_paths"):
        file_paths = ResourceFilePaths(entries, prefix=prefix, max_output_bytes=reply_budget)
    references = (
        ResourceReferences(max_output_bytes=reply_budget)
        if query.get("include_references")
        else None
    )
    style_references = (
        ResourceStyleReferences(max_output_bytes=reply_budget)
        if query.get("include_style_references")
        else None
    )
    values = (
        ResourceValues(entries, prefix=prefix, max_output_bytes=reply_budget)
        if query.get("include_values")
        else None
    )
    configurations = (
        ResourceConfigurations(max_output_bytes=reply_budget)
        if query.get("include_configurations") or values is not None
        else None
    )
    return {
        **provenance,
        "resource_values_resolved": False,
        **({"resource_value_scope": "declared"} if values is not None else {}),
        "items": lookup_resource_references(
            data,
            query["parsed_resource_references"],
            max_output_bytes=reply_budget,
            file_paths=file_paths,
            resource_references=references,
            style_references=style_references,
            configurations=configurations,
            values=values,
            lookup_ids=reader.lookup_resource_ids,
            find_named_ids=reader.find_resource_ids_by_names,
        ),
    }


def _query(
    archive,
    entries,
    query,
    max_page_size,
    *,
    manifest_snapshot=None,
    large_entry_page=None,
    nested_jar_budget=None,
):
    operation = query["operation"]
    artifact_kind = query.get("artifact_kind")
    view = query.get("view", "detailed")
    unit = query.get("page_unit", "lines")
    if unit != "lines" and (
        unit != "characters"
        or operation != "manifest_xml"
        or query.get("manifest_complete") is True
    ):
        raise ArchiveError("invalid_query", "page_unit=characters requires paged Manifest XML")
    if operation not in {
        "list_entries",
        "read_entry",
        *_RESOURCE_OPERATIONS,
        "manifest_summary",
        "manifest_xml",
        "native_libraries",
        "signing_inventory",
        "artifact_inventory",
    }:
        raise ArchiveError("invalid_query", "Unknown archive operation")
    if operation == "signing_inventory":
        from .signing import inventory

        return inventory(archive.fp, archive, entries)
    if operation in {
        "list_entries",
        "manifest_summary",
        "manifest_xml",
        "native_libraries",
        "artifact_inventory",
    }:
        offset, limit = _page_bounds(query, max_page_size)
    if operation in {"manifest_summary", "manifest_xml"}:
        if view not in ("detailed", "compact", "combined", "launchers"):
            raise ArchiveError("invalid_query", "Unknown Manifest view")
        if operation == "manifest_xml" and view != "detailed":
            raise ArchiveError("invalid_query", "manifest_xml requires the detailed Manifest view")
    if operation == "artifact_inventory":
        from .containers import inspect

        return inspect(archive, entries, query["artifact_kind"], query)
    if operation in _RESOURCE_OPERATIONS:
        return _resource_symbols(archive, entries, query, max_page_size)
    if operation == "native_libraries":
        return _native_libraries(
            entries, artifact_kind, query.get("module_selection"), offset, limit
        )
    if operation == "list_entries":
        kind, prefix = query.get("kind"), query.get("prefix")
        if kind is not None and kind not in KINDS:
            raise ArchiveError("invalid_query", "Unknown APK entry kind")
        if prefix is not None and not isinstance(prefix, str):
            raise ArchiveError("invalid_query", "prefix must be a literal string")
        candidates = entries.items()
        scope = {}
        if query.get("scope") == "selected_modules":
            from .containers import selected_modules

            modules = selected_modules(entries, query.get("module_selection"), require_present=True)
            included = set(modules)
            candidates = (
                (name, info)
                for name, info in candidates
                if (parts := name.partition("/"))[1] and parts[0] in included
            )
            scope = {"entry_scope": "selected_modules", "selected_modules": modules}
        selected = [
            info
            for name, info in candidates
            if (prefix is None or name.startswith(prefix))
            and not info.is_dir()
            and (kind is None or entry_kind(name, artifact_kind) == kind)
        ]
        selected.sort(key=lambda info: info.filename)
        result = page(selected, offset, limit)
        result["items"] = [entry_row(info, artifact_kind, kind=kind) for info in result["items"]]
        if scope:
            for row in result["items"]:
                row["module"] = row["path"].partition("/")[0]
        return {"status": "ok", **scope, **result}
    name = (
        "AndroidManifest.xml"
        if operation in {"manifest_summary", "manifest_xml"}
        else query.get("entry_path")
    )
    module = None
    if (
        artifact_kind != "aab"
        and operation in {"manifest_summary", "manifest_xml"}
        and query.get("module") is not None
    ):
        raise ArchiveError("invalid_query", "module only selects an AAB manifest")
    if artifact_kind == "aab" and operation in {"manifest_summary", "manifest_xml"}:
        from .containers import single_selected_module

        module = single_selected_module(
            entries, query.get("module_selection"), query.get("module"), subject="Manifest"
        )
        name = module + "/manifest/AndroidManifest.xml"
    if not isinstance(name, str):
        raise ArchiveError("invalid_query", "entry_path is required")
    safe_name(name)
    if name not in entries:
        if operation == "read_entry" and nested_jar_budget is not None:
            nested = _nested_class_resource(
                archive, entries, name, query, nested_jar_budget, large_entry_page
            )
            if nested is not None:
                return nested
        return {"status": "not_applicable", "code": "entry_not_found", "entry_path": name}
    info = entries[name]
    if operation == "read_entry":
        row = entry_row(info, artifact_kind)
        decode_document = None
        if artifact_kind == "aab" and "module" in row:
            relative = name.partition("/")[2]
            if relative == "manifest/AndroidManifest.xml":
                decode_document = aab_manifest_document
            elif relative.startswith("res/"):
                decode_document = aab_resource_document
        result = _content(
            archive,
            info,
            query,
            large_page=large_entry_page,
            decode_document=decode_document,
        )
        result.update(row)
        return result
    if operation in {"manifest_summary", "manifest_xml"}:
        if info.file_size > MAX_XML_BYTES:
            raise ArchiveError("xml_limit", "Manifest exceeds the input byte budget")
        provenance = {
            "status": "ok",
            "entry": entry_row(info, artifact_kind),
            **({"module": module} if module is not None else {}),
        }

        def structured_result(summary):
            return {**provenance, **(compact_summary(summary) if view == "compact" else summary)}

        compact_xml = view == "compact" and offset == 0 and query.get("compact_xml") is True
        if manifest_snapshot is not None and view in {"detailed", "compact"} and not compact_xml:
            if manifest_snapshot.complete_compact and view == "compact":
                compact_hit = manifest_snapshot.load_complete_compact(name, offset, limit)
                if compact_hit is not None:
                    return compact_hit
            else:
                cached = manifest_snapshot.load(name)
                if cached is not None:
                    return structured_result(_manifest_page(cached, offset, limit))
        data, complete = _read(archive, info, MAX_XML_BYTES)
        if not complete:
            raise ArchiveError("invalid_xml", "Manifest entry is incomplete")
        intent_references = None
        if query.get("resolve_intent_resources") is True:
            intent_references = {}
            root, xml_format, warnings = _xml_document(
                data,
                protobuf="manifest" if module is not None else None,
                intent_references=intent_references,
            )
        else:
            decode = aab_manifest_document if module is not None else xml_document
            root, xml_format, warnings = decode(data)
        provenance.update(xml_format=xml_format, decoding_warnings=warnings)
        if view == "launchers":
            from .manifest import summarize_launchers

            return {
                **provenance,
                "manifest_sha256": hashlib.sha256(data).hexdigest(),
                "crc_verified": True,
                **summarize_launchers(
                    root,
                    offset,
                    limit,
                    allow_ambiguous_activities=query.get("allow_ambiguous_activities") is True,
                    source_entry=name,
                ),
            }
        manifest_complete = operation == "manifest_xml" and query.get("manifest_complete") is True
        xml = None
        if operation == "manifest_xml" or compact_xml or (view == "combined" and offset == 0):
            from lxml import etree

            decoded = etree.tostring(root, encoding="utf-8", pretty_print=True)
            if xml_format == AAPT2_PROTOBUF_XML and len(decoded) > MAX_XML_BYTES:
                raise ArchiveError("xml_limit", "Serialized XML exceeds the byte budget")
            decoded = decoded.removesuffix(b"\n")
            xml = decoded.decode("utf-8")
            if manifest_complete:
                return {
                    **provenance,
                    "offset": 0,
                    "has_more": False,
                    "next_offset": None,
                    "xml": xml,
                }
        if operation == "manifest_xml":
            if unit == "characters":
                result = page(xml, offset, min(limit, DEFAULT_ARCHIVE_RESPONSE_BYTES))
                result.update(
                    xml=result.pop("items"),
                    limit=limit,
                    page_unit="characters",
                    offset_unit="unicode_code_points",
                    xml_sha256=hashlib.sha256(decoded).hexdigest(),
                )
            else:
                result = page(xml.split("\n"), offset, limit)
                result["xml"] = "\n".join(result.pop("items"))
            return {**provenance, **result}
        from .manifest import summarize

        preserve = query.get("allow_ambiguous_activities") is True
        summary_options = (
            {"allow_ambiguous_activities": True, "source_entry": name} if preserve else {}
        )

        def summarize_page(offset, limit, *, compact=False):
            return summarize(root, offset, limit, compact=compact, **summary_options)

        if intent_references is not None:
            from .manifest_intent_resources import attach_intent_resources, intent_resource_lookup

            budget = query["resource_reply_budget"]
            lookup = intent_resource_lookup(
                archive,
                entries,
                module=module,
                table_budget=query["resource_table_budget"],
                reply_budget=budget,
            )
            result = attach_intent_resources(
                root,
                summarize_page(offset, limit),
                intent_references,
                xml_format=xml_format,
                lookup=lookup,
                budget=budget,
            )
            if view == "combined":
                result.update(
                    view=view,
                    xml_complete=xml is not None,
                    xml_next_offset=None if xml is not None else 0,
                )
                if xml is not None:
                    result["xml"] = xml
            return {**provenance, **result}
        if view == "combined" or compact_xml:
            return {
                **provenance,
                **summarize_page(offset, limit, compact=compact_xml),
                "view": view,
                "xml_complete": xml is not None,
                "xml_next_offset": None if xml is not None else 0,
                **({"xml": xml} if xml is not None else {}),
            }
        new_snapshot = manifest_snapshot is not None and manifest_snapshot.digest is None
        if view == "compact":
            app = root.find("application")
            # Count all immediate children as an upper bound on component rows. Only
            # defer the full summary if the bound fits, or no sidecar can be needed.
            if not new_snapshot or app is None or len(app) <= offset + limit:
                result = summarize_page(offset, limit, compact=True)
                if new_snapshot:

                    def build_summary():
                        return _manifest_snapshot_summary(
                            summarize_page(0, MAX_XML_NODES), xml_format, warnings
                        )

                    manifest_snapshot.pending = name, build_summary
                return {**provenance, **result}
        if not new_snapshot:
            return structured_result(summarize_page(offset, limit))
        summary = _manifest_snapshot_summary(summarize_page(0, MAX_XML_NODES), xml_format, warnings)
        manifest_snapshot.pending = name, lambda: summary
        return structured_result(_manifest_page(summary, offset, limit))
    raise ArchiveError("invalid_query", "Unknown archive operation")


def analyze(request, *, on_validated_manifest=None, workspace=None):
    from .config import Settings

    try:
        settings = Settings(
            allowed_roots=tuple(Path(p) for p in request["allowed_roots"]),
            max_apk_bytes=request["max_input_bytes"],
        )
        apk = settings.validate_entry_input(request["apk_path"])
        query = request["query"]
        query["artifact_kind"] = apk.suffix.lower()[1:]
        jvm_query = query.get("operation") in {"jvm_class_source", "jvm_class_outline"}
        device_splits = query.get("operation") == "device_splits"
        if device_splits:
            if request.get("expected_sha256") is None:
                raise ArchiveError("invalid_query", "Device split selection requires a handle")
            if query["artifact_kind"] != "apks":
                return {"status": "not_applicable", "code": "device_splits_not_applicable"}
        if jvm_query:
            if request.get("expected_sha256") is None:
                raise ArchiveError("invalid_query", "JVM class queries require a loaded artifact")
            if query["artifact_kind"] == "dex":
                return {"status": "not_applicable", "code": "jvm_archive_not_applicable"}
        verify = query.get("operation") == "signing_inventory" and query.get("verify") is True
        if verify:
            if request.get("expected_sha256") is None:
                raise ArchiveError("invalid_query", "Signature verification requires a loaded APK")
            if query["artifact_kind"] != "apk":
                return {"status": "not_applicable", "code": "signature_verification_not_applicable"}
        if request["query"].get("manifest_complete") is True and (
            request["query"].get("operation") != "manifest_xml"
            or request.get("expected_sha256") is None
        ):
            raise ArchiveError("invalid_query", "Complete Manifest requires an artifact handle")
        if query.get("view") == "launchers" and (
            query.get("operation") != "manifest_summary"
            or request.get("expected_sha256") is None
            or query.get("compact_xml") is True
        ):
            raise ArchiveError(
                "invalid_query", "Launcher declarations require a structured handle view"
            )
        preserve_activities = query.get("allow_ambiguous_activities", False)
        if type(preserve_activities) is not bool:
            raise ArchiveError("invalid_query", "allow_ambiguous_activities must be a boolean")
        if preserve_activities and (
            query.get("operation") != "manifest_summary" or request.get("expected_sha256") is None
        ):
            raise ArchiveError(
                "invalid_query",
                "Ambiguous activity inspection requires component rows and a handle",
            )
        resolve_intent = query.get("resolve_intent_resources", False)
        if type(resolve_intent) is not bool:
            raise ArchiveError("invalid_query", "resolve_intent_resources must be a boolean")
        if resolve_intent:
            if (
                query.get("operation") != "manifest_summary"
                or query.get("view") in ("compact", "launchers")
                or request.get("expected_sha256") is None
            ):
                raise ArchiveError(
                    "invalid_query", "Intent resource lookup requires detailed rows and a handle"
                )
            budget = query.get("resource_table_budget")
            if type(budget) is not int or not 1 <= budget <= settings.max_apk_bytes:
                raise ArchiveError("invalid_query", "Invalid resource table expansion budget")
            query["resource_reply_budget"] = min(
                request.get("max_output_bytes", DEFAULT_ARCHIVE_RESPONSE_BYTES),
                archive_response_cap(query, source_bound=True),
            )
        if request["query"].get("operation") in _RESOURCE_OPERATIONS:
            if request.get("expected_sha256") is None:
                raise ArchiveError("invalid_query", "Resource lookup requires a loaded APK or AAB")
            if apk.suffix.lower() not in {".apk", ".aab"}:
                return {"status": "not_applicable", "code": "resource_table_not_applicable"}
            if apk.suffix.lower() == ".apk" and request["query"].get("module") is not None:
                raise ArchiveError("invalid_query", "module only selects an AAB resource table")
            for option in (
                "include_file_paths",
                "include_references",
                "include_style_references",
                "include_configurations",
                "include_values",
            ):
                if type(request["query"].get(option, False)) is not bool:
                    raise ArchiveError("invalid_query", f"{option} must be a boolean")
            from .resource_symbols import parse_inventory_filters, parse_resource_references

            budget = request["query"].get("resource_table_budget")
            if type(budget) is not int or not 1 <= budget <= settings.max_apk_bytes:
                raise ArchiveError("invalid_query", "Invalid resource table expansion budget")
            request["query"]["resource_reply_budget"] = min(
                request.get("max_output_bytes", DEFAULT_ARCHIVE_RESPONSE_BYTES),
                archive_response_cap(request["query"], source_bound=True),
            )
            if request["query"]["operation"] == "resource_inventory":
                request["query"]["parsed_inventory_filters"] = parse_inventory_filters(
                    request["query"]
                )
                _page_bounds(request["query"], request["max_page_size"])
            else:
                request["query"]["parsed_resource_references"] = parse_resource_references(
                    request["query"].get("resource_ids"),
                    request["max_page_size"],
                    max_output_bytes=request["query"]["resource_reply_budget"],
                )
                if request["query"]["operation"] == "resource_value_page":
                    query = request["query"]
                    if len(query["parsed_resource_references"]) != 1:
                        raise ArchiveError("invalid_query", "Supply one exact resource selector")
                    _page_bounds(query, request["max_page_size"])
                    for key in ("value_offset", "member_offset", "part_offset"):
                        cursor = query.get(key, 0 if key == "part_offset" else None)
                        if type(cursor) is not int or cursor < 0:
                            raise ArchiveError(
                                "invalid_query", f"{key} must be a nonnegative integer"
                            )
                    part = query.get("value_part")
                    if part not in (None, "text", "spans") or (
                        part is None and query.get("part_offset", 0)
                    ):
                        raise ArchiveError("invalid_query", "Select value_part=text or spans")
        if request["query"].get("operation") == "list_entries":
            scope = request["query"].get("scope", "archive")
            if scope == "selected_modules":
                if apk.suffix.lower() != ".aab" or request.get("expected_sha256") is None:
                    raise ArchiveError(
                        "invalid_query", "Selected module scope requires a loaded AAB"
                    )
            elif scope != "archive":
                raise ArchiveError("invalid_query", "Unknown archive entry listing scope")
        artifact = (
            request["query"].get("operation") in {"artifact_inventory", "native_libraries"}
            or jvm_query
            or apk.suffix.lower() != ".apk"
        )
        if request["query"].get("operation") == "artifact_inventory":
            request["query"]["artifact_kind"] = apk.suffix.lower()[1:]
            request["query"]["max_input_bytes"] = request["max_input_bytes"]
            if request["query"].get("compare_to"):
                request["query"]["compare_to"] = str(
                    settings.validate_artifact(request["query"]["compare_to"])
                )
        with apk.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > request["max_input_bytes"]:
                raise ArchiveError("input_changed", "APK size or file type changed before analysis")
            source_hash = _digest(handle)
            if (
                request.get("expected_sha256") is not None
                and source_hash != request["expected_sha256"]
            ):
                raise ArchiveError(
                    "input_changed", "Artifact snapshot no longer matches its handle"
                )
            provenance = {
                ("artifact_path" if artifact else "apk_path"): request.get(
                    "original_path", str(apk)
                ),
                ("artifact_sha256" if artifact else "apk_sha256"): source_hash,
                ("artifact_size_bytes" if artifact else "apk_size_bytes"): before.st_size,
            }
            dex_origin = request.get("dex_origin")
            if dex_origin is not None:
                provenance["dex_origin"] = dex_origin
            manifest_snapshot = (
                None if resolve_intent else _ManifestSnapshot.from_request(request, source_hash)
            )
            large_entry_page = None
            if large_resource_page(
                request["query"], source_bound=request.get("expected_sha256") is not None
            ):
                maximum = min(
                    request.get("max_output_bytes", MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES),
                    MAX_ARCHIVE_RESOURCE_RESPONSE_BYTES,
                )
                large_entry_page = maximum, provenance
            if apk.suffix.lower() == ".dex":
                from .raw_dex_entry import query_entry

                result = query_entry(
                    handle,
                    dex_origin["entry_path"] if dex_origin is not None else apk.name,
                    request["query"],
                    request["max_page_size"],
                    large_page=large_entry_page,
                )
            else:
                options = {}
                if manifest_snapshot is not None:
                    options["manifest_snapshot"] = manifest_snapshot
                if large_entry_page is not None:
                    options["large_entry_page"] = large_entry_page
                if (
                    request.get("expected_sha256") is not None
                    and request["query"].get("operation") == "read_entry"
                    and (budget := request["query"].get("nested_jar_budget")) is not None
                ):
                    if type(budget) is not int or not 1 <= budget <= settings.max_apk_bytes:
                        raise ArchiveError("invalid_query", "Invalid nested JAR expansion budget")
                    options["nested_jar_budget"] = budget
                with zipfile.ZipFile(handle) as archive:
                    entries = _entries(archive)
                    if device_splits:
                        from .device_splits import select_device_splits

                        result = select_device_splits(archive, entries, request, workspace)
                    elif jvm_query:
                        result = _query_jvm_class(
                            archive, entries, request, settings, workspace, provenance
                        )
                    else:
                        result = _query(
                            archive, entries, query, request["max_page_size"], **options
                        )
            if verify:
                from .apk_verification import verify_apk

                result.update(
                    verify_apk(
                        apk,
                        request,
                        min_sdk=query.get("min_sdk"),
                        max_sdk=query.get("max_sdk"),
                        v4_signature_path=query.get("v4_signature_path"),
                        workspace=workspace,
                    )
                )
            # Windows stat(path) and fstat(fd) can expose different ctime semantics.
            # Reopen the path so both identity checks use the same handle-based API.
            with apk.open("rb") as current:
                if (
                    _identity(before) != _identity(os.fstat(handle.fileno()))
                    or _identity(before) != _identity(os.fstat(current.fileno()))
                    or source_hash != _digest(handle)
                ):
                    raise ArchiveError("input_changed", "APK changed during analysis; retry")
                with apk.open("rb") as final:
                    if any(
                        _identity(before) != _identity(os.fstat(stream.fileno()))
                        for stream in (handle, current, final)
                    ):
                        raise ArchiveError("input_changed", "APK changed during analysis; retry")
        if manifest_snapshot is not None and manifest_snapshot.pending is not None:
            if on_validated_manifest is not None:
                on_validated_manifest(manifest_snapshot)
            elif result["has_more"]:
                manifest_snapshot.export()
        return {**provenance, **result}
    except ArchiveError as exc:
        return {
            "status": "error",
            "code": exc.code,
            "message": str(exc),
            **(
                {"retry_allow_ambiguous_activities": True}
                if isinstance(exc, DuplicateActivityDeclarationError)
                and request.get("expected_sha256") is not None
                else {}
            ),
        }
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
        return {"status": "error", "code": "invalid_archive", "message": str(exc)}


def main():
    # Keep decoder diagnostics on stderr without installing a terminal renderer.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    request_path = Path(sys.argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    snapshots = []
    result = analyze(request, on_validated_manifest=snapshots.append, workspace=request_path.parent)
    query = request["query"]
    operation = query.get("operation")
    compact_json = (
        result.get("view") in {"compact", "combined", "launchers"}
        or operation == "native_libraries"
    )
    separators = (",", ":") if compact_json else None
    encoded = json.dumps(result, separators=separators)
    response_cap = archive_response_cap(
        query,
        source_bound=request.get("expected_sha256") is not None,
    )
    maximum = min(request["max_output_bytes"], response_cap)
    if (
        operation == "manifest_xml"
        and query.get("manifest_complete") is not True
        and result.get("status") == "ok"
    ):
        bounded = _bounded_manifest_xml(
            result,
            maximum,
            encoded_size=len(encoded),
            source_bound=request.get("expected_sha256") is not None,
        )
        if bounded is not result:
            result = bounded
            encoded = json.dumps(result)
    if len(encoded) + 1 > maximum and result.get("status") == "ok":
        from .reference_page import reference_page

        def bounded_item_page(value, limit, **options):
            if "intent_resource_lookups" in value:
                from .manifest_intent_resources import bound_intent_resource_page

                return bound_intent_resource_page(value, limit, separators=separators)
            return reference_page(value, limit, **options)

        if operation == "resource_value_page":
            from .resource_value_page import bound_value_page

            result = bound_value_page(result, maximum)
            encoded = json.dumps(result, separators=separators)
        if result.get("xml_complete") is True and "xml" in result:
            keep_xml = False
            if result.get("view") == "combined" and response_cap > DEFAULT_ARCHIVE_RESPONSE_BYTES:
                attached = bounded_item_page(
                    result, maximum, page_ceiling=response_cap, compact_json=compact_json
                )
                if attached["status"] == "ok":
                    result, keep_xml = attached, True
            if not keep_xml:
                result.pop("xml")
                result.update(xml_complete=False, xml_next_offset=0)
            encoded = json.dumps(result, separators=separators)
        if operation in {
            "list_entries",
            "manifest_summary",
            "native_libraries",
            "resource_inventory",
            "artifact_inventory",
        }:
            if operation == "list_entries":
                bounded = bounded_item_page(result, maximum, page_ceiling=response_cap)
            else:
                bounded = bounded_item_page(
                    result, maximum, page_ceiling=response_cap, compact_json=compact_json
                )
            if (
                operation == "artifact_inventory"
                and bounded["status"] != "ok"
                and result.get("dex_entries")
                and not query.get("compare_to")
                and query.get("class_query") is None
                and query.get("class_prefix") is None
            ):
                # Unfiltered inventory rows already carry every selected DEX path.
                inventory = result.copy()
                inventory["dex_count"] = len(inventory.pop("dex_entries"))
                bounded = bounded_item_page(inventory, maximum, page_ceiling=response_cap)
            if operation == "native_libraries" and bounded["status"] != "ok" and result["abis"]:
                result.update(abis=[], abis_truncated=True)
                bounded = bounded_item_page(result, maximum, compact_json=compact_json)
            if bounded["status"] == "ok":
                result = bounded
                encoded = json.dumps(result, separators=separators)
    payload = encoded.encode("ascii")
    if len(payload) + 1 > maximum:
        message = (
            "Split resource_ids into smaller batches"
            if operation == "resource_lookup"
            else "Reduce limit or max_bytes"
        )
        payload = json.dumps(
            {"status": "error", "code": "response_limit", "message": message}
        ).encode("ascii")
    elif snapshots and result["status"] == "ok":
        if result.get("has_more"):
            snapshots[0].export()
        elif (
            result.get("view") == "compact"
            and result.get("offset") == 0
            and result.get("has_more") is False
            and result.get("total") == len(result.get("items", ()))
        ):
            snapshots[0].export_complete_compact(payload)
    # Keep the worker's one-byte line terminator on platforms with text newline translation.
    sys.stdout.buffer.write(payload + b"\n")


if __name__ == "__main__":
    main()
