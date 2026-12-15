"""Validate DEX inputs and run the public ASC entry point inside one supervised worker."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import zipfile
import zlib
from contextlib import ExitStack
from pathlib import Path

from .archive_checks import MAX_ENTRIES
from .archive_errors import ArchiveError
from .response_limits import dex_response_cap
from .worker_errors import DroidAscError, SourceLineLimit, response_limit
from .worker_runtime import WorkerRuntime, WorkerSettings


class DexInputError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


OWNER_OPERATIONS = {
    "get_class_smali",
    "get_class_source_metadata",
    "get_declaration_metadata",
    "get_method_source",
    "list_classes",
    "get_class_source",
}


def write_json_bounded(path, value, budget):
    """Serialize large directories without allocating full JSON and encoded copies."""
    used, buffered = 0, 0
    chunks = []
    with path.open("wb") as output:
        for chunk in json.JSONEncoder().iterencode(value):
            # The default encoder escapes non-ASCII, including unpaired DEX surrogates.
            used += len(chunk)
            if used > budget:
                raise DexInputError("metadata_limit", "Prepared DEX metadata exceeds budget")
            chunks.append(chunk)
            buffered += len(chunk)
            if buffered >= 65536:
                output.write("".join(chunks).encode("ascii"))
                chunks.clear()
                buffered = 0
        if chunks:
            output.write("".join(chunks).encode("ascii"))
    return used


def preparation_progress(root, completed, total, message):
    # Append instead of replacing a file that a Windows reader may have open.
    encoded = json.dumps({"completed": completed, "total": total, "message": message}).encode()
    with (root / "progress.jsonl").open("ab") as stream:
        stream.write(encoded + b"\n")


def build_class_directory(bundle, records, root, settings, progress):
    from .class_directory import ClassDirectory
    from .native_dex import InvalidDex
    from .native_directory import class_entries

    duplicates = []
    try:
        with ClassDirectory(root / "owners.sqlite", budget=settings.max_output_bytes) as owners:
            for index, (entry, names) in enumerate(class_entries(bundle)):
                record = records[entry]
                record["class_count"] = len(names)
                if len(names) != record["declared_class_count"]:
                    raise DexInputError(
                        "class_count_mismatch",
                        f"Engine class count differs from DEX header: {record['path']}",
                    )
                duplicates.extend(owners.add(names, entry)[: max(0, 20 - len(duplicates))])
                del names
                if progress:
                    preparation_progress(
                        root,
                        len(records) + index + 1,
                        len(records) * 2,
                        "Validated class directory",
                    )
            return len(owners), duplicates, owners.metadata_bytes
    except InvalidDex as exc:
        raise DexInputError("invalid_dex", str(exc)) from exc


class _CliOutputLimit(DroidAscError):
    """The supervised renderer exceeded its configured stdout/stderr bound."""


class BoundedText(io.StringIO):
    def __init__(self, budget: int):
        super().__init__()
        self.budget = budget
        self.used = 0

    def write(self, value: str) -> int:
        self.used += len(value.encode("utf-8", errors="replace"))
        if self.used > self.budget:
            raise _CliOutputLimit("CLI output exceeds configured stream limit")
        return super().write(value)


def __getattr__(name):
    # Preserve existing internal imports without loading the CLI into native workers.
    if name == "PublicCliRunner":
        from .cli_worker import PublicCliRunner

        return PublicCliRunner
    raise AttributeError(name)


def engine_version(request=None):
    if request is not None and "engine_version" in request:
        value = request["engine_version"]
        if not isinstance(value, str) or not value:
            raise DexInputError("invalid_query", "Invalid host engine version")
        return value
    # Compatibility for direct library callers predating host-bound requests.
    from importlib.metadata import version

    return version("droidasc")


def _identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def copy_dex(source: Path, archive: zipfile.ZipFile, entry: str, budget: int) -> dict:
    before = source.stat()
    with source.open("rb") as handle:
        record = copy_dex_stream(handle, before.st_size, str(source), archive, entry, budget)
    if _identity(before) != _identity(source.stat()):
        raise DexInputError("input_changed", "DEX changed during import; retry with stable files")
    return record


def validate_standard_dex_header(header, supplied_size, source):
    if len(header) < 112:
        raise DexInputError("truncated_dex", f"DEX header is truncated: {source}")
    if header[:4] != b"dex\n" or header[7] != 0:
        raise DexInputError("invalid_magic", f"Expected a standard DEX header: {source}")
    version = header[4:7].decode("ascii", errors="replace")
    if version not in {"035", "037", "038", "039", "040"}:
        raise DexInputError("unsupported_dex", f"Unsupported DEX version: {version}")
    size, header_size, endian = struct.unpack_from("<III", header, 32)
    if header_size != 112 or endian != 0x12345678:
        raise DexInputError("unsupported_dex", "Expected a 112-byte little-endian DEX header")
    if size != supplied_size:
        raise DexInputError("size_mismatch", "DEX file_size differs from the supplied file size")
    for start, width in ((56, 4), (64, 4), (72, 12), (80, 8), (88, 8), (96, 32)):
        count, offset = struct.unpack_from("<II", header, start)
        if (count and (offset < 112 or offset % 4 or offset + count * width > size)) or (
            not count and offset
        ):
            raise DexInputError("invalid_table", "DEX ID table is outside the file bounds")
    return version, size, struct.unpack_from("<I", header, 96)[0]


def verify_standard_dex_integrity(header, signature, checksum):
    if signature != header[12:32] or checksum != struct.unpack_from("<I", header, 8)[0]:
        raise DexInputError(
            "integrity_mismatch", "DEX checksum/signature mismatch; input was not repaired"
        )


def copy_dex_stream(handle, supplied_size, source, archive, entry, budget, header=None):
    """Validate and snapshot one standard DEX without an intermediate raw file."""
    if supplied_size > budget:
        raise DexInputError("input_limit", "Combined DEX size exceeds configured size limit")
    header = handle.read(112) if header is None else header
    version, size, class_count = validate_standard_dex_header(header, supplied_size, source)
    digest = hashlib.sha256(header)
    signature = hashlib.sha1(header[32:])
    checksum = zlib.adler32(header[12:])
    copied = len(header)
    with archive.open(entry, "w") as target:
        target.write(header)
        while block := handle.read(min(256 * 1024, size - copied + 1)):
            copied += len(block)
            if copied > size:
                raise DexInputError(
                    "input_changed", "DEX grew during import; retry with stable files"
                )
            digest.update(block)
            signature.update(block)
            checksum = zlib.adler32(block, checksum)
            target.write(block)
    if copied != size:
        raise DexInputError("input_changed", "DEX changed during import; retry with stable files")
    verify_standard_dex_integrity(header, signature.digest(), checksum)
    return {
        "path": source,
        "dex_entry": entry,
        "size_bytes": size,
        "sha256": digest.hexdigest(),
        "dex_version": version,
        "declared_class_count": class_count,
    }


def artifact_dex_selection(settings, request):
    from .containers import selected_dex, selected_split_dex, validate_budget

    artifact = settings.validate_artifact(request["artifact_path"])
    budget = validate_budget(request["max_uncompressed_bytes"], settings)
    options = {
        key: request[key]
        for key in ("expected_sha256", "expected_selected_bytes")
        if request.get(key) is not None
    }
    if "split_paths" in request:
        return artifact, selected_split_dex(
            settings,
            artifact,
            budget,
            request["split_paths"],
            verify_members=not request.get("plan"),
            **options,
        )
    if "include_embedded_dex" in request:
        options["include_embedded_dex"] = request["include_embedded_dex"]
    return artifact, selected_dex(
        settings,
        artifact,
        budget,
        request.get("module"),
        **options,
    )


def prepare_bundle(settings, request, root, common, directory=None):
    from .dex_container import read_container

    remaining, count, sources_bytes = settings.max_apk_bytes, 0, 2
    artifact = None
    member = request.get("dex_origin")

    def next_entry():
        if count >= MAX_ENTRIES:
            raise DexInputError("dex_count_limit", "Too many selected logical DEX files")
        return "classes.dex" if count == 0 else f"classes{count + 1}.dex"

    def append(record, origin=None, split_origin=None):
        nonlocal count, remaining, sources_bytes
        if artifact is not None:
            record.update(path=str(artifact), container_entry=origin)
            if artifact.suffix.lower() == ".aab":
                record["module"] = origin.partition("/")[0]
        elif member is not None:
            record["container_entry"] = member["entry_path"]
        if split_origin is not None:
            split_entry, split_dex_entry, split_apk_sha256 = split_origin
            record.update(
                split_entry=split_entry,
                split_dex_entry=split_dex_entry,
                split_apk_sha256=split_apk_sha256,
            )
        if directory is not None:
            directory.accept(archive, record)
        source_path = request.get("original_path") if request.get("expected_sha256") else None
        public_record = {**record, "path": source_path} if source_path is not None else record
        sources_bytes += len(json.dumps(public_record)) + (2 if count else 0)
        if sources_bytes > settings.max_output_bytes:
            raise DexInputError("metadata_limit", "Prepared DEX metadata exceeds budget")
        common["sources"].append(record)
        count += 1
        remaining -= record.get("stored_size_bytes", record["size_bytes"])
        # Keep the journal small for many tiny DEX files while retaining fine
        # progress on ordinary inputs and the unconditional completion update.
        if request.get("prepare") and (count <= 32 or count % 32 == 0):
            preparation_progress(root, count, None, "Validated DEX snapshot")

    def consume_file(original, index, origin=None, split_origin=None):
        container = read_container(settings, original)
        if container is not None:
            from .dex_views import view_extra

            data, offsets = container
            if len(data) > remaining:
                raise DexInputError(
                    "input_limit", "Combined DEX size exceeds configured size limit"
                )
            digest = hashlib.sha256(data).hexdigest()
            backing = next_entry()
            for offset in offsets:
                entry = next_entry()
                info = zipfile.ZipInfo(entry)
                info.extra = view_extra(backing, offset)
                archive.writestr(info, data if offset == 0 else b"")
                append(
                    {
                        "path": str(original),
                        "dex_entry": entry,
                        "snapshot_entry": backing,
                        "size_bytes": len(data),
                        "stored_size_bytes": len(data) if offset == 0 else 0,
                        "sha256": digest,
                        "dex_version": "041",
                        "declared_class_count": struct.unpack_from("<I", data, offset + 96)[0],
                        "original_dex_version": "041",
                        "container_sha256": digest,
                        "container_size_bytes": len(data),
                        "logical_header_offset": offset,
                        "logical_size_bytes": struct.unpack_from("<I", data, offset + 32)[0],
                        "normalization": "none_physical_logical_view",
                    },
                    origin,
                    split_origin,
                )
            return
        try:
            record = copy_dex(original, archive, next_entry(), remaining)
        except DexInputError as exc:
            exc.source_path = str(original)
            raise
        append(record, origin, split_origin)

    with ExitStack() as stack:
        if request.get("artifact_path"):
            from .containers import prefetched_entries

            artifact, selection = artifact_dex_selection(settings, request)
            inputs, metadata = stack.enter_context(selection)
            inputs = stack.enter_context(
                prefetched_entries(inputs, look_ahead="split_paths" not in request)
            )
            common.update(metadata, input_kind="container", has_manifest=False)
        else:
            inputs = settings.validate_dex_paths(request["paths"])
            size = request.get("expected_selected_bytes")
            if size is not None:
                if len(inputs) != 1 or inputs[0].stat().st_size != size:
                    raise DexInputError("input_changed", "Raw DEX size changed during preparation")
                remaining = min(remaining, size)
        archive = stack.enter_context(
            zipfile.ZipFile(root / "analysis.apk", "w", compression=zipfile.ZIP_STORED)
        )
        for index, item in enumerate(inputs):
            if artifact is None:
                consume_file(item, index)
                continue
            source, info, entry = item
            split_origin = entry if isinstance(entry, tuple) else None
            origin = "!/".join(split_origin[:2]) if split_origin is not None else entry
            header = source.read(112)
            if header[:8] != b"dex\n041\0":
                try:
                    record = copy_dex_stream(
                        source, info.file_size, origin, archive, next_entry(), remaining, header
                    )
                except DexInputError as exc:
                    exc.source_path = origin
                    raise
                append(record, origin, split_origin)
                continue
            # Physical 041 validation needs a complete, seekable private input.
            original = root / f"import-{index}.dex"
            copied = len(header)
            with original.open("wb") as output:
                output.write(header)
                while block := source.read(min(256 * 1024, info.file_size - copied + 1)):
                    copied += len(block)
                    if copied > info.file_size:
                        raise ArchiveError("container_limit", "Expanded DEX exceeds declared size")
                    output.write(block)
            if copied != info.file_size:
                raise ArchiveError("invalid_entry", "DEX size differs from its declaration")
            consume_file(original, index, origin, split_origin)
            original.unlink()
        if artifact is not None:
            common["dex_entries"] = metadata["dex_entries"]
    return count


def analyze(request: dict, root: Path) -> dict:
    settings = WorkerSettings(request)
    query = request["query"]
    runner = WorkerRuntime(settings)
    runner.source_snapshot_path = root / "source.txt" if request.get("source_snapshot") else None
    page = {"offset": query["offset"], "limit": query["limit"]}
    common = {
        "input_kind": "dex_set",
        "coverage": "supplied_files_only",
        "runtime_completeness": "unknown",
        "has_manifest": False,
        "sources": [],
    }
    header = common
    try:
        platform_spec = request.get("platform_hierarchy")
        if platform_spec is not None and (
            not isinstance(platform_spec, dict)
            or not request.get("prepared_root")
            or query["operation"] != "get_class_hierarchy"
            or query.get("hierarchy_view") != "navigation"
        ):
            raise DexInputError("invalid_query", "Platform hierarchy requires prepared navigation")
        if query.get("class_source_complete") is True and (
            query["operation"] != "get_class_source"
            or not request.get("prepared_root")
            or query["offset"] != 0
        ):
            raise DexInputError("invalid_query", "Complete class source requires a prepared handle")
        runner._page_bounds(**page)
        if request.get("plan"):
            _, selection = artifact_dex_selection(settings, request)
            with selection as (inputs, _):
                selected_bytes = sum(info.file_size for _, info, _ in inputs)
            return {"status": "ok", "selected_dex_bytes": selected_bytes}
        if request.get("prepared_root"):
            prepared = Path(request["prepared_root"])
            from .dex_provenance import public_dex_metadata

            with (prepared / "prepared.json").open("rb") as sidecar:
                encoded = sidecar.read(settings.max_output_bytes + 1)
            if len(encoded) > settings.max_output_bytes:
                raise DexInputError("metadata_limit", "Prepared DEX metadata exceeds budget")
            common = json.loads(encoded)["common"]
            if common["engine_version"] != engine_version(request):
                raise DexInputError("engine_changed", "Reopen the session with the current engine")
            header = public_dex_metadata(
                common,
                settings.max_output_bytes,
                encoded_size=len(encoded),
                share=4 if query["operation"] == "revision_diff" else 2,
            )
            from .reference_spool import ReferenceSpool

            with ExitStack() as resources:
                spool = resources.enter_context(
                    ReferenceSpool(
                        request.get("reference_cache"), prepared, settings.max_output_bytes
                    )
                )
                runner.reference_spool = spool
                if platform_spec is not None:
                    from .platform_hierarchy import open_platform_hierarchy

                    runner.platform_hierarchy = resources.enter_context(
                        open_platform_hierarchy(platform_spec, request)
                    )
                result = query_prepared(
                    runner, prepared / "analysis.apk", common, query, root, header=header
                )
                spool.finish(result)
                return result
        if request.get("prepare"):
            preparation_progress(root, 0, None, "Validating and snapshotting input")
        from .preparation_directory import PreparationDirectory

        with PreparationDirectory(root, settings.max_output_bytes) as directory:
            logical_count = prepare_bundle(settings, request, root, common, directory)
        if request.get("expected_sha256") is not None:
            # Bind the prepared bytes (including raw 041 provenance) to the artifact handle.
            hashes = {
                source.get("container_sha256", source["sha256"]) for source in common["sources"]
            }
            actual = common.get("artifact_sha256")
            if (actual is not None and actual != request["expected_sha256"]) or (
                actual is None and hashes != {request["expected_sha256"]}
            ):
                raise DexInputError(
                    "input_changed", "Artifact snapshot no longer matches its handle"
                )
            common.update(
                artifact_path=request["original_path"], artifact_sha256=request["expected_sha256"]
            )
            if (origin := request.get("dex_origin")) is not None:
                if origin["entry_sha256"] != request["expected_sha256"]:
                    raise DexInputError("input_changed", "DEX member does not match its origin")
                common["dex_origin"] = origin
            for source in common["sources"]:
                source["path"] = request["original_path"]
        bundle = root / "analysis.apk"
        count, duplicates, directory_bytes = directory.result
        if duplicates:
            return {
                **common,
                "status": "error",
                "code": "duplicate_class",
                "message": "Duplicate class definitions; select an unambiguous DEX set",
                "duplicates": duplicates,
            }
        common["class_count"] = count
        common["engine_version"] = engine_version(request)
        identity = {
            "schema": 2
            if any("logical_header_offset" in item for item in common["sources"])
            else 1,
            "engine": common["engine_version"],
            "dex_sha256": [
                {"sha256": item["sha256"], "logical_header_offset": item["logical_header_offset"]}
                if "logical_header_offset" in item
                else item["sha256"]
                for item in common["sources"]
            ],
        }
        common["input_id"] = hashlib.sha256(
            json.dumps(identity, sort_keys=True).encode()
        ).hexdigest()
        if request.get("prepare"):
            used = write_json_bounded(
                root / "prepared.json", {"common": common}, settings.max_output_bytes
            )
            if directory_bytes + used > settings.max_output_bytes:
                raise DexInputError("metadata_limit", "Prepared DEX metadata exceeds budget")
            preparation_progress(
                root,
                logical_count * 2,
                logical_count * 2,
                "Validated session ready; indexes remain on demand",
            )
            return {**common, "status": "ok"}
        return query_prepared(runner, bundle, common, query, root)
    except (DexInputError, ArchiveError) as exc:
        return {
            **header,
            "status": "error",
            "code": exc.code,
            "message": str(exc),
            **({"source_path": exc.source_path} if hasattr(exc, "source_path") else {}),
        }
    except DroidAscError as exc:
        return {**header, "status": "error", "code": "engine_error", "message": str(exc)}
    except ValueError as exc:
        return {**header, "status": "error", "code": "invalid_query", "message": str(exc)}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
        return {**header, "status": "error", "code": "invalid_container", "message": str(exc)}


def query_prepared(runner, bundle, common, query, workspace, *, header=None):
    from .reference_page import DEX_PAGE_BYTES, byte_paged_query, reference_page

    result = (
        _select_query_prepared(runner, bundle, common, query, workspace)
        if header is None
        else _select_query_prepared(runner, bundle, common, query, workspace, header=header)
    )
    graph = query["operation"] == "get_call_graph"
    graph_page = graph and query.get("graph_format") in {"paged", "dynamic"}
    ceiling = DEX_PAGE_BYTES
    if graph:
        from .call_graph import MAX_GRAPH_BYTES

        ceiling = MAX_GRAPH_BYTES
    dynamic_page = graph and query.get("graph_format") == "dynamic"
    diagnostics = result.get("items" if dynamic_page else "unresolved_sites", ())
    if any(row.get("opcode") in ("invoke-custom", "invoke-custom/range") for row in diagnostics):
        from contextlib import closing

        from .dex_call_site_view import call_site_diagnostics

        head = result
        if not graph and result.get("items"):
            head = {**result, "items": result["items"][:1]}
        remaining = min(ceiling, runner.settings.max_output_bytes) - len(json.dumps(head)) - 256
        if dynamic_page or remaining > 0:
            with closing(call_site_diagnostics(runner.settings, bundle, diagnostics)) as rows:
                for row, summary in rows:
                    size = len(json.dumps(summary)) + 20
                    if dynamic_page or size <= remaining:
                        row["call_site"] = summary
                        remaining -= size
    if byte_paged_query(query):
        maximum = runner.settings.max_output_bytes
        if query["operation"] == "revision_diff" and query.get("comparison", "declarations") == (
            "declarations"
        ):
            return reference_page(result, maximum, page_ceiling=maximum)
        return reference_page(result, maximum)
    if graph_page:
        return reference_page(result, runner.settings.max_output_bytes, page_ceiling=ceiling)
    return result


def _select_query_prepared(runner, bundle, common, query, workspace, *, header=None):
    header = common if header is None else header
    if (
        query["operation"] in OWNER_OPERATIONS
        or query.get("method_name") is not None
        or query.get("declaration_view") in {"superclass", "interfaces", "class_interfaces"}
    ):
        from .class_directory import ClassDirectory

        with ClassDirectory(bundle.parent / "owners.sqlite") as owners:
            if query.get("method_name") is not None:
                from .native_structure import resolve_method

                owner = query["class_name"]
                try:
                    entry = owners[owner]
                except KeyError:
                    entry = None
                selection = resolve_method(
                    bundle,
                    entry,
                    owner,
                    query["method_name"],
                    query.get("target_descriptor"),
                )
                prototype = query.get("target_descriptor")
                if (
                    query["operation"] == "find_method_refs"
                    and prototype is not None
                    and selection.get("code") in {"class_not_found", "method_not_found"}
                ):
                    # An exact invoke operand need not have a definition in the input.
                    name = query["method_name"]
                    selection = {
                        "status": "ok",
                        "class_name": owner,
                        "method_name": name,
                        "candidate_count": 0,
                        "method_descriptor": f"{owner}->{name}{prototype}",
                        "selector_resolution": "symbolic_method_identity",
                    }
                if selection["status"] != "ok":
                    return {**header, **selection}
                result = _query_prepared(
                    runner,
                    bundle,
                    common,
                    owners,
                    {**query, "method_descriptor": selection["method_descriptor"]},
                    workspace,
                    header,
                )
                return {
                    **result,
                    **{key: value for key, value in selection.items() if key != "status"},
                }
            return _query_prepared(runner, bundle, common, owners, query, workspace, header)
    return _query_prepared(runner, bundle, common, {}, query, workspace, header)


def _query_prepared(runner, bundle, common, owners, query, workspace, header):
    from .xref_index import (
        DISCOVERY_OPERATIONS,
        INDEX_OPERATIONS,
        REFERENCE_OPERATIONS,
        STRUCTURE_OPERATIONS,
        query_index,
    )

    operation = query["operation"]
    page = {"offset": query["offset"], "limit": query["limit"]}
    from .reference_page import operand_query

    if operation == "read_dex_string":
        from .native_string_values import read_dex_string

        return read_dex_string(runner.settings, bundle, header, query)
    if operation == "find_dynamic_refs":
        from .dex_dynamic_references import query_dynamic_references

        return {**header, **query_dynamic_references(runner.settings, bundle, query)}
    if operand_query(query):
        from .native_types import query_types

        return {
            **header,
            **query_types(runner.settings, bundle, query, emit=runner.reference_spool),
        }
    if operation == "find_string_refs":
        from .native_strings import query_strings

        return {
            **header,
            **query_strings(runner.settings, bundle, query, emit=runner.reference_spool),
        }
    if ((bundle.parent / "xrefs.sqlite").is_file() or runner.settings.xref_cache_dir) and (
        (
            operation in REFERENCE_OPERATIONS - {"search_refs"}
            and query.get("reference_view") != "declaration_candidates"
        )
        or (
            operation == "search_members"
            and query.get("case_sensitive", True)
            and query.get("member_match", "descriptor") == "descriptor"
        )
    ):
        indexed = query_index(runner.settings, bundle, common, query, workspace)
        if indexed is not None:
            return {**header, **indexed}
    if operation in {"find_method_refs", "get_method_calls", "find_field_refs", "search_refs"}:
        from .native_dex import query_references

        return {
            **header,
            **query_references(runner.settings, bundle, query, emit=runner.reference_spool),
        }
    if operation in DISCOVERY_OPERATIONS:
        from .native_discovery import query_discovery

        return {**header, **query_discovery(runner.settings, bundle, query, workspace)}
    if operation == "get_method_relationships" and query.get("declaration_view") in {
        "superclass",
        "interfaces",
        "class_interfaces",
    }:
        from .native_method_relationships import (
            query_interface_declarations,
            query_superclass_declaration,
        )

        locate = (
            query_superclass_declaration
            if query["declaration_view"] == "superclass"
            else query_interface_declarations
        )
        return {**header, **locate(runner.settings, bundle, owners, query)}
    if operation in STRUCTURE_OPERATIONS or operation == "list_methods":
        from .native_structure import query_structure

        if operation == "get_declaration_metadata":
            try:
                query = {**query, "owner_entry": owners[query["class_name"]]}
            except KeyError:
                return {**header, "status": "error", "code": "class_not_found"}
        if operation == "get_class_hierarchy" and runner.platform_hierarchy is not None:
            return {
                **header,
                **query_structure(
                    runner.settings, bundle, query, workspace, platform=runner.platform_hierarchy
                ),
            }
        return {**header, **query_structure(runner.settings, bundle, query, workspace)}
    if operation in {"revision_diff", "secret_candidates"}:
        from .review import query_review

        return {**header, **query_review(runner.settings, bundle, header, query, workspace)}
    if operation in INDEX_OPERATIONS:
        indexed = query_index(runner.settings, bundle, common, query, workspace)
        if indexed is not None:
            return {**header, **indexed}
    source_bundle, source_metadata = bundle, {}
    source_format = query.get("source_format", "auto")
    if operation == "get_method_source" and source_format == "java":
        return {
            **header,
            "status": "error",
            "code": "java_unavailable",
            "message": "DEX Java is unsupported; explicitly request pseudocode or smali",
        }
    use_java = operation == "get_class_smali" or source_format == "baksmali"
    if (
        operation
        in {"get_class_smali", "get_class_source", "get_class_source_metadata", "get_method_source"}
        and query.get("class_name") in owners
        and (operation != "get_class_smali" or runner.settings.smali_home)
        and any(
            source["dex_entry"] == owners[query["class_name"]]
            and (
                source.get("logical_header_offset", 0)
                or (source.get("dex_version") == "041" and use_java)
            )
            for source in common["sources"]
        )
    ):
        from .dex_views import source_view

        source_bundle, source_metadata = source_view(
            bundle,
            owners[query["class_name"]],
            workspace,
            query.get("_source_view_budget"),
            java_settings=runner.settings if use_java and runner.settings.smali_home else None,
        )
    if operation == "get_class_smali":
        from .source_metadata import query_class_smali

        name = query["class_name"]
        if name not in owners:
            return {**header, "status": "error", "code": "class_not_found"}
        return query_class_smali(
            runner.settings,
            source_bundle,
            owners[name],
            query,
            workspace,
            header={**header, **source_metadata},
            snapshot_path=vars(runner).get("source_snapshot_path"),
        )
    if operation == "get_class_source_metadata":
        from .source_metadata import query_source_metadata

        name = query.get("class_name")
        if name not in owners:
            return {**header, "status": "error", "code": "class_not_found"}
        return query_source_metadata(
            runner.settings,
            source_bundle,
            owners[name],
            query,
            header={**header, **source_metadata},
            snapshot_root=(
                workspace
                if vars(runner).get("source_snapshot_path") is not None
                and not any(source.get("dex_version") == "041" for source in common["sources"])
                else None
            ),
        )
    if operation == "get_method_source":
        from .method_backend import query_methods

        name = query.get("class_name")
        if not name:
            raise ValueError("class_name is required")
        if name not in owners:
            return {**header, "status": "error", "code": "class_not_found"}
        if source_format == "pseudocode":
            from .source_metadata import query_method_pseudocode

            return query_method_pseudocode(
                runner.settings,
                source_bundle,
                owners[name],
                query,
                header={**header, **source_metadata},
            )
        if not use_java:
            entry = owners[name]
            needs_exact_check = any(
                source["dex_entry"] == entry
                and source["dex_version"] in {"038", "039", "040", "041"}
                for source in common["sources"]
            )
            return {
                **header,
                **asc_method_smali(
                    runner,
                    source_bundle,
                    entry,
                    query,
                    inspect_exact_in=bundle if needs_exact_check else None,
                ),
                **source_metadata,
            }
        result = query_methods(runner.settings, source_bundle, owners[name], query, workspace)
        return {
            **header,
            **result,
            "class_name": name,
            "dex_entry": owners[name],
            **source_metadata,
        }
    if operation == "info":
        return {**header, "status": "ok"}
    if operation == "get_manifest":
        return {
            **header,
            "status": "not_applicable",
            "code": "no_manifest",
            "message": "DEX files do not contain AndroidManifest.xml",
        }
    if operation == "list_classes":
        from .native_dex import page_result

        offset, limit = query["offset"], min(query["limit"], runner.settings.max_page_size)
        total, items = owners.page(
            query.get("prefix"),
            offset,
            limit,
            prefix_case_sensitive=query.get("prefix_case_sensitive", True),
        )
        result = page_result(
            {"total": total, "items": items},
            query,
            runner.settings,
        )
    elif operation == "get_class_source":
        name = query["class_name"]
        if not name:
            raise DexInputError("invalid_query", "class_name is required")
        if name not in owners:
            raise DexInputError("class_not_found", "Class is absent from the supplied DEX files")
        characters = query.get("page_unit") == "characters"
        if query.get("class_source_complete") is True or characters:
            try:
                source = runner.get_complete_class_source(
                    source_bundle, class_name=name, threads=query["threads"]
                )
            except _CliOutputLimit:
                return {**header, **response_limit()}
            base = {
                **header,
                **source_metadata,
                "status": "ok",
                "class_name": name,
                "dex_entry": owners[name],
            }
            if characters:
                from .source_metadata import character_source_page, export_snapshot

                encoded = source.encode()
                base["source_sha256"] = hashlib.sha256(encoded).hexdigest()
                if vars(runner).get("source_snapshot_path") is not None and not any(
                    source.get("dex_version") == "041" for source in common["sources"]
                ):
                    export_snapshot(workspace, encoded, None, runner.settings.max_output_bytes)
                return character_source_page(
                    base, source, None, **page, maximum=runner.settings.max_output_bytes
                )
            return {
                **base,
                "offset": 0,
                "has_more": False,
                "next_offset": None,
                "source": source,
            }
        try:
            result = runner.get_class_source(
                source_bundle,
                class_name=name,
                threads=query["threads"],
                **page,
                **(
                    {"snapshot_path": runner.source_snapshot_path}
                    if vars(runner).get("source_snapshot_path") is not None
                    and not any(source.get("dex_version") == "041" for source in common["sources"])
                    else {}
                ),
            ).as_dict()
        except SourceLineLimit:
            from .source_metadata import source_line_limit

            return {**header, **source_line_limit()}
        result.update(
            {
                "class_name": name,
                "dex_entry": owners[name],
                "source": "\n".join(result.pop("items")),
                **source_metadata,
            }
        )
    elif operation == "find_refs":
        if any(source.get("dex_version") == "041" for source in common["sources"]):
            from .dex_views import legacy_view

            source_bundle, source_metadata = legacy_view(
                runner.settings, bundle, workspace, query.get("_source_view_budget")
            )
        result = runner.find_refs(
            source_bundle,
            kind=query["kind"],
            value=query["value"],
            class_name=query["class_name"],
            fuzzy_class=query["fuzzy_class"],
            threads=query["threads"],
            **page,
        )
        result.update(source_metadata)
    else:
        raise DexInputError("invalid_query", "Unknown DEX operation")
    return {**header, **result, "status": "ok"}


def asc_method_smali(runner, bundle, entry, query, *, inspect_exact_in=None):
    descriptor = query["method_descriptor"]
    owner, signature = descriptor.split("->", 1)
    try:
        if inspect_exact_in is not None:
            from .exact_smali import try_exact_smali_page

            handled, result = try_exact_smali_page(runner, inspect_exact_in, bundle, entry, query)
            if handled:
                return (
                    _smali_result(result, descriptor, owner, entry, query)
                    if result is not None
                    else {
                        "status": "error",
                        "code": "method_not_found",
                        "method_descriptor": descriptor,
                    }
                )
        args = ["disassemble", "--threads", "1", str(bundle), owner, "--method=" + signature]
        if query.get("debug_info"):
            args.append("--debuginfo")
        result = runner._run_paged(args, offset=query["offset"], limit=query["limit"])
    except DroidAscError as exc:
        if str(exc) == (
            "Error: method not found or signature is not defined in the target DEX: " + signature
        ):
            return {"status": "error", "code": "method_not_found", "method_descriptor": descriptor}
        raise
    return _smali_result(result, descriptor, owner, entry, query)


def _smali_result(result, descriptor, owner, entry, query):
    page = result.as_dict()
    source = "\n".join(page.pop("items"))
    return {
        **page,
        "source": source,
        "status": "ok",
        "method_descriptor": descriptor,
        "class_name": owner,
        "dex_entry": entry,
        "backend": "droidasc",
        "backend_version": engine_version(),
        "format": "smali",
        "debug_info": bool(query.get("debug_info")),
        "fell_back": False,
        "fallback_reason": "",
    }


def main():
    request_path = Path(sys.argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result = analyze(request, request_path.parent)
    prepare = request.get("prepare")
    if prepare and result.get("status") == "ok":
        # Preparation metadata already lives in the bounded private sidecar.
        size = request_path.with_name("prepared.json").stat().st_size
        result = {"status": "ok", "prepared_bytes": size}
    elif request["query"].get("operation") == "get_class_source_metadata":
        from .source_metadata import bounded_source_page

        result = bounded_source_page(result, request["max_output_bytes"])
    encoded = json.dumps(result)
    cap = dex_response_cap(request)
    if len(encoded) + 1 > cap and prepare and result.get("status") == "error":
        # Preserve the failure itself without returning the partially prepared source inventory.
        fields = ("status", "code", "message", "source_path", "duplicates")
        encoded = json.dumps({key: result[key] for key in fields if key in result})
        if len(encoded) + 1 > cap:
            encoded = json.dumps({key: result[key] for key in fields[:3] if key in result})
    if len(encoded) + 1 > cap:
        encoded = json.dumps(response_limit())
    print(encoded)


if __name__ == "__main__":
    main()
