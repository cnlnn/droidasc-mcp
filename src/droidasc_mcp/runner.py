"""Bounded subprocess adapter for the public droidasc CLI."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import CancelledError as FutureCancelledError
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from .archive_checks import MAX_ENTRIES, archive_response_cap, file_identity
from .config import Settings
from .response_limits import dex_response_cap
from .worker_errors import DroidAscError as DroidAscError
from .worker_errors import SourceLineLimit, page_bounds, response_limit

ReferenceKind = Literal["string", "type", "method", "field", "extends", "impl"]
PREPARATION_PROGRESS = ContextVar("droidasc_preparation_progress", default=None)
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _read_preparation_progress(path):
    try:
        with path.open("rb") as stream:
            start = max(0, stream.seek(0, os.SEEK_END) - 65536)
            stream.seek(start)
            encoded = stream.read(65536)
        lines = encoded.rsplit(b"\n", 2)
        if len(lines) < (3 if start else 2):
            return None
        update = json.loads(lines[-2])
        return update["completed"], update["total"], update["message"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _read_prepared_reply(root, data, request):
    invalid_ack = "Invalid DEX preparation acknowledgement"
    try:
        reply = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise DroidAscError(invalid_ack) from exc
    if not isinstance(reply, dict):
        raise DroidAscError(invalid_ack)
    status = reply.get("status")
    if status == "error" and isinstance(reply.get("code"), str) and reply["code"]:
        return reply
    size = reply.get("prepared_bytes")
    if (
        status != "ok"
        or reply.keys() != {"status", "prepared_bytes"}
        or type(size) is not int
        or not 0 < size <= request["max_output_bytes"]
    ):
        raise DroidAscError(invalid_ack)

    # The completed child may only hand off the fixed file in this private request root.
    path = root / "prepared.json"
    invalid_metadata = "Invalid DEX preparation metadata"
    try:
        before = path.lstat()
        if (
            not stat.S_ISREG(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or before.st_size != size
        ):
            raise DroidAscError(invalid_metadata)
        safe_flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with open(
            path, "rb", opener=lambda file, flags: os.open(file, flags | safe_flags)
        ) as stream:
            opened = os.fstat(stream.fileno())
            # Windows path and handle timestamps may differ. Compare each to its own snapshot.
            if (
                not stat.S_ISREG(opened.st_mode)
                or not os.path.samestat(opened, before)
                or opened.st_size != size
                or (os.name != "nt" and file_identity(opened) != file_identity(before))
            ):
                raise DroidAscError(invalid_metadata)
            encoded = stream.read(size + 1)
            after = os.fstat(stream.fileno())
            if file_identity(path.lstat()) != file_identity(before):
                raise DroidAscError(invalid_metadata)
        if len(encoded) != size or file_identity(after) != file_identity(opened):
            raise DroidAscError(invalid_metadata)
        payload = json.loads(encoded)
    except (OSError, ValueError, RecursionError) as exc:
        raise DroidAscError(invalid_metadata) from exc

    common = payload.get("common") if isinstance(payload, dict) else None
    if (
        not isinstance(common, dict)
        or payload.keys() != {"common"}
        or "status" in common
        or common.get("input_kind") not in ("dex_set", "container")
        or not isinstance(common.get("coverage"), str)
        or not isinstance(common.get("runtime_completeness"), str)
        or type(common.get("has_manifest")) is not bool
        or common.get("engine_version") != request["engine_version"]
        or not isinstance(common.get("input_id"), str)
        or not _SHA256.fullmatch(common["input_id"])
        or type(common.get("class_count")) is not int
        or common["class_count"] < 0
        or any(
            not isinstance(common[key], list)
            or not all(isinstance(value, str) for value in common[key])
            for key in ("dex_entries", "selected_modules", "selected_splits")
            if key in common
        )
    ):
        raise DroidAscError(invalid_metadata)
    sources = common.get("sources")
    if (
        not isinstance(sources, list)
        or not 0 < len(sources) <= MAX_ENTRIES
        or not all(_valid_prepared_source(row) for row in sources)
    ):
        raise DroidAscError(invalid_metadata)
    return {**common, "status": "ok"}


def _valid_prepared_source(row):
    return (
        isinstance(row, dict)
        and all(
            isinstance(row.get(key), str) and row[key]
            for key in ("path", "dex_entry", "dex_version", "sha256")
        )
        and _SHA256.fullmatch(row["sha256"]) is not None
        and all(
            type(row.get(key)) is int and row[key] >= 0 for key in ("size_bytes", "class_count")
        )
    )


@dataclass(frozen=True)
class LinePage:
    items: list[str]
    total: int
    offset: int
    limit: int

    def as_dict(self) -> dict[str, object]:
        return {
            "items": self.items,
            "total": self.total,
            "offset": self.offset,
            "limit": self.limit,
            "truncated": self.offset + len(self.items) < self.total,
            "has_more": self.offset + len(self.items) < self.total,
            "next_offset": (
                self.offset + len(self.items)
                if self.offset + len(self.items) < self.total
                else None
            ),
        }


@dataclass(frozen=True)
class Snapshot:
    created_at: float
    lines: tuple[str, ...]
    size_bytes: int
    metadata: bytes = b""

    @classmethod
    def build(cls, data: bytes, *, sort: bool, budget: int, keepends=False) -> Snapshot:
        if keepends:
            with io.StringIO(data.decode("utf-8"), newline="") as source:
                return cls.from_lines(
                    (line for chunk in source for line in chunk.splitlines(keepends=True)),
                    sort=sort,
                    budget=budget,
                )
        return cls.from_lines(
            (raw.rstrip(b"\r\n").decode("utf-8", errors="replace") for raw in io.BytesIO(data)),
            sort=sort,
            budget=budget,
        )

    @classmethod
    def from_lines(cls, source, *, sort, budget):
        # Account for decoded strings and tuple pointers, not just wire bytes.
        lines = []
        used = sys.getsizeof(())
        if used > budget:
            raise DroidAscError("Decoded snapshot exceeds memory budget; narrow the query")
        pointer_bytes = sys.getsizeof((None,)) - sys.getsizeof(())
        for index, line in enumerate(source):
            if index % 256 == 0:
                _check_cancelled()
            used += sys.getsizeof(line) + pointer_bytes
            if used > budget:
                raise DroidAscError("Decoded snapshot exceeds memory budget; narrow the query")
            lines.append(line)
        if sort:
            lines.sort()
        return cls(time.monotonic(), tuple(lines), used)


class _SourceResult(Exception):
    def __init__(self, result, page_bounds):
        self.result = result
        self.page_bounds = page_bounds


class DroidAscRunner:
    """Runs each ASC operation in a supervised process tree."""

    def __init__(
        self,
        settings: Settings,
        *,
        python_executable: str | None = None,
        module_name: str = "droidasc",
    ) -> None:
        self.settings = settings
        self.python_executable = python_executable or sys.executable
        self.module_name = module_name
        self._slots = threading.BoundedSemaphore(settings.max_parallel)
        self._cache_lock = threading.Lock()
        self._cache = OrderedDict()
        self._inflight: dict[tuple, Future] = {}

    def get_manifest(self, apk: Path, *, offset: int, limit: int) -> LinePage:
        return self._run_paged(["getmanifest", str(apk)], offset=offset, limit=limit)

    def apk_info(self, apk: Path, include_sha256: bool) -> dict:
        with self._acquire(self._slots):
            data = self._execute(
                [str(apk), "sha256" if include_sha256 else "no-hash"],
                module_name="droidasc_mcp.info_worker",
            )
        if len(data) > 256 * 1024:
            raise DroidAscError("APK metadata exceeds response budget")
        return json.loads(data)

    def query_archive(
        self, apk: Path, query: dict, *, analysis=None, manifest_snapshot=None
    ) -> dict:
        if query.get("operation") in {
            "list_entries",
            "manifest_summary",
            "manifest_xml",
            "native_libraries",
            "artifact_inventory",
            "jvm_class_outline",
        }:
            offset, limit = self._page_bounds(query.get("offset", 0), query.get("limit", 100))
            if query.get("operation") == "manifest_xml" and query.get("page_unit") == "characters":
                limit = query.get("limit", 100)
            query = {**query, "offset": offset, "limit": limit}
        response_cap = archive_response_cap(query, source_bound=analysis is not None)
        request = {
            "apk_path": str(apk),
            "allowed_roots": [str(path) for path in self.settings.allowed_roots],
            "max_input_bytes": self.settings.max_apk_bytes,
            "max_output_bytes": self.settings.max_output_bytes,
            "max_page_size": self.settings.max_page_size,
            "query": query,
        }
        if analysis is not None:
            request.update(
                allowed_roots=[str(apk.parent.resolve())],
                expected_sha256=analysis.sha256,
                original_path=str(analysis.path),
            )
            if (dex_origin := getattr(analysis, "dex_origin", None)) is not None:
                request["dex_origin"] = dex_origin
            if query.get("operation") == "signing_inventory" and query.get("verify") is True:
                request["apksigner_jar"] = str(self.settings.apksigner_jar or "")
                request["java_executable"] = self.settings.java_executable
                if query.get("v4_signature_path") is not None:
                    request["v4_signature_roots"] = [str(p) for p in self.settings.allowed_roots]
            elif query.get("operation") == "jvm_class_source":
                request["vineflower_jar"] = str(self.settings.vineflower_jar or "")
                request["java_executable"] = self.settings.java_executable
            elif query.get("operation") == "device_splits":
                request["bundletool_jar"] = str(self.settings.bundletool_jar or "")
                request["java_executable"] = self.settings.java_executable
            if manifest_snapshot is not None:
                request["manifest_snapshot"] = manifest_snapshot
        with tempfile.TemporaryDirectory(prefix="droidasc-apk-") as root:
            request_path = Path(root) / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            with self._acquire(self._slots):
                data = self._execute([str(request_path)], module_name="droidasc_mcp.archive_worker")
        if len(data) > min(self.settings.max_output_bytes, response_cap):
            raise DroidAscError("APK response exceeds response budget")
        return json.loads(data)

    def snapshot_artifact(self, path: Path, root: Path, input_bytes: int) -> dict:
        request = {
            "path": str(path),
            "root": str(root),
            "allowed_roots": [str(path) for path in self.settings.allowed_roots],
            "max_input_bytes": self.settings.max_apk_bytes,
            "reserved_input_bytes": input_bytes,
            "max_output_bytes": self.settings.max_output_bytes,
        }
        return self._snapshot_request(root, request)

    def snapshot_split(self, path, analysis, split_path, *, root=None, input_bytes=None):
        return self._snapshot_archive_selection(
            path,
            analysis,
            {"split_path": split_path},
            "droidasc-split-plan-",
            root,
            input_bytes,
        )

    def snapshot_dex_member(
        self, path, analysis, entry_path, *, root=None, input_bytes=None, module=None, budget=None
    ):
        return self._snapshot_archive_selection(
            path,
            analysis,
            {
                "dex_member_path": entry_path,
                "module": module,
                "max_uncompressed_bytes": self.settings.max_apk_bytes if budget is None else budget,
            },
            "droidasc-dex-member-plan-",
            root,
            input_bytes,
        )

    def _snapshot_archive_selection(self, path, analysis, selection, prefix, root, input_bytes):
        request = {
            "path": str(path),
            "allowed_roots": [str(path.parent.resolve())],
            "max_input_bytes": self.settings.max_apk_bytes,
            "max_output_bytes": self.settings.max_output_bytes,
            "original_path": str(analysis.path),
            "expected_sha256": analysis.sha256,
            **selection,
        }
        if root is None:
            with tempfile.TemporaryDirectory(prefix=prefix) as temporary:
                return self._snapshot_request(Path(temporary), {**request, "plan": True})
        request.update(root=str(root), reserved_input_bytes=input_bytes)
        return self._snapshot_request(root, request)

    def _snapshot_request(self, root, request):
        request_path = root / "snapshot-request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        # The optional native worker only knows how to snapshot the entire APK.
        options = {"native_snapshot": False} if "dex_member_path" in request else {}
        with self._acquire(self._slots):
            data = self._execute(
                [str(request_path)], module_name="droidasc_mcp.analysis_session", **options
            )
        if len(data) > 256 * 1024:
            raise DroidAscError("Artifact metadata exceeds response budget")
        return json.loads(data)

    def query_artifact_classes(self, artifacts, query):
        return self._query_artifact_inventory(
            artifacts, query, module="class_inventory", label="classes"
        )

    def query_artifact_entries(self, artifacts, query):
        return self._query_artifact_inventory(
            artifacts, query, module="archive_diff", label="archive-diff"
        )

    def _query_artifact_inventory(self, artifacts, query, *, module, label):
        offset, limit = self._page_bounds(query["offset"], query["limit"])
        request = {
            "artifacts": artifacts,
            "query": {**query, "offset": offset, "limit": limit},
            "max_input_bytes": self.settings.max_apk_bytes,
            "max_output_bytes": self.settings.max_output_bytes,
            "max_page_size": self.settings.max_page_size,
            "max_xref_index_bytes": self.settings.max_xref_index_bytes,
        }
        with tempfile.TemporaryDirectory(prefix=f"droidasc-{label}-") as temporary:
            request_path = Path(temporary) / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            with self._acquire(self._slots):
                data = self._execute([str(request_path)], module_name=f"droidasc_mcp.{module}")
        if len(data) > 256 * 1024:
            raise DroidAscError("Artifact inventory exceeds response budget")
        return json.loads(data)

    def _analysis_prepare_request(self, path, budget, module, analysis, include_embedded_dex):
        request = self._dex_request([], {"operation": "info", "offset": 0, "limit": 1})
        request.update(
            allowed_roots=[str(path.parent.resolve())],
            expected_sha256=analysis.sha256,
            original_path=str(analysis.path),
        )
        if analysis.artifact_type == "dex":
            request["paths"] = [str(path)]
            if (origin := getattr(analysis, "dex_origin", None)) is not None:
                request["dex_origin"] = origin
        else:
            request.update(artifact_path=str(path), max_uncompressed_bytes=budget, module=module)
            if include_embedded_dex:
                request["include_embedded_dex"] = True
        return request

    def plan_analysis(
        self, path, budget, module, analysis, *, split_paths=None, include_embedded_dex=False
    ):
        request = self._analysis_prepare_request(
            path, budget, module, analysis, include_embedded_dex
        )
        if split_paths is not None:
            request["split_paths"] = split_paths
        with tempfile.TemporaryDirectory(prefix="droidasc-dex-plan-") as temporary:
            return self._run_dex_request({**request, "plan": True}, Path(temporary))

    def prepare_analysis(
        self,
        path,
        root,
        budget,
        module,
        analysis,
        *,
        expected_selected_bytes=None,
        split_paths=None,
        include_embedded_dex=False,
    ):
        request = self._analysis_prepare_request(
            path, budget, module, analysis, include_embedded_dex
        )
        request["prepare"] = True
        if split_paths is not None:
            request["split_paths"] = split_paths
        if expected_selected_bytes is not None:
            request["expected_selected_bytes"] = expected_selected_bytes
        return self._run_dex_request(request, root)

    def analyze_dex(self, paths: list[Path], query: dict) -> dict:
        request = self._dex_request(paths, query)
        # The parent owns temporary storage so cancellation/worker kills also clean it up.
        with tempfile.TemporaryDirectory(prefix="droidasc-dex-") as root:
            return self._run_dex_request(request, Path(root))

    def prepare_dex(self, paths: list[Path], root: Path, input_bytes: int) -> dict:
        request = self._dex_request(paths, {"operation": "info", "offset": 0, "limit": 1})
        request["max_input_bytes"] = min(input_bytes, self.settings.max_apk_bytes)
        request["prepare"] = True
        return self._run_dex_request(request, root)

    def prepare_artifact(
        self, path: Path, root: Path, budget: int, module: str | list[str] | None
    ) -> dict:
        request = self._dex_request([], {"operation": "info", "offset": 0, "limit": 1})
        request.update(
            artifact_path=str(path), max_uncompressed_bytes=budget, module=module, prepare=True
        )
        return self._run_dex_request(request, root)

    def query_dex_session(
        self,
        root: Path,
        query: dict,
        *,
        reference_cache=None,
        class_smali_view=None,
        platform_hierarchy=None,
    ) -> dict:
        request = self._dex_request([], query)
        request["prepared_root"] = str(root)
        if reference_cache is not None:
            request["reference_cache"] = reference_cache
        if platform_hierarchy is not None:
            request["platform_hierarchy"] = platform_hierarchy
        execute = self._run_dex_request
        if class_smali_view is not None:

            def execute(request, workspace):
                with class_smali_view() as view:
                    if isinstance(view, dict):
                        return view
                    if view is not None:
                        request = {
                            **request,
                            "query": {**request["query"], "_source_view_budget": view},
                        }
                    return self._run_dex_request(request, workspace)

        class_smali = (
            query.get("operation") == "get_class_smali" and self.settings.smali_home is not None
        )
        if (
            (
                class_smali
                or query.get("operation") in {"get_class_source", "get_class_source_metadata"}
            )
            and query.get("class_source_complete") is not True
            and "_source_view_budget" not in query
            and query.get("_source_snapshot", True)
        ):
            return self._session_source(root, request, execute=execute)
        with tempfile.TemporaryDirectory(prefix="droidasc-query-") as temporary:
            return execute(request, Path(temporary))

    def _session_source(self, root, request, *, execute):
        from .memory_cache import signature

        query = request["query"]
        source_metadata = query["operation"] == "get_class_source_metadata"
        class_smali = query["operation"] == "get_class_smali"
        characters = query.get("page_unit") == "characters"
        exact_text = source_metadata or class_smali or characters

        def uncached():
            with tempfile.TemporaryDirectory(prefix="droidasc-query-") as temporary:
                return execute(request, Path(temporary))

        try:
            page_bounds = self._page_bounds(query["offset"], query["limit"])
            offset, limit = page_bounds
            if characters:
                limit = query["limit"]
                page_bounds = (offset, limit, query.get("link_index"), query.get("link_field"))
            if class_smali:
                args = [
                    "class-smali",
                    str(root / "analysis.apk"),
                    query["class_name"],
                    "debug" if query.get("debug_info") else "no-debug",
                ]
            elif source_metadata:
                args = ["source-metadata", str(root / "analysis.apk"), query["class_name"]]
            else:
                args = self._class_source_args(
                    root / "analysis.apk", query["class_name"], query["threads"]
                )
            if characters and not class_smali:
                args.append("characters")
        except (ValueError, TypeError, KeyError):
            return uncached()

        def fingerprint():
            if class_smali:
                return signature(self.settings, root, include_dexlib=True)
            return signature(self.settings, root)

        before = fingerprint()
        identity = hashlib.sha256(repr(before).encode()).digest() if before is not None else None

        def load():
            with tempfile.TemporaryDirectory(prefix="droidasc-query-") as temporary:
                workspace = Path(temporary)
                result = execute({**request, "source_snapshot": True}, workspace)
                path = workspace / "source.txt"
                if result.get("status") != "ok" or not path.is_file():
                    raise _SourceResult(result, page_bounds)
                excluded = {
                    "source",
                    "total",
                    "offset",
                    "limit",
                    "truncated",
                    "has_more",
                    "next_offset",
                    "source_start",
                    "source_end",
                    "member_references",
                    "page_limited_by",
                    "response_byte_limit",
                    "page_unit",
                    "link_index",
                    "link_field",
                    "link_value",
                    "link_value_sha256",
                }
                header = {key: value for key, value in result.items() if key not in excluded}
                try:
                    with path.open("rb") as stream:
                        data = stream.read(self.settings.max_output_bytes + 1)
                    if len(data) > self.settings.max_output_bytes:
                        raise _SourceResult(result, page_bounds)
                    if exact_text and hashlib.sha256(data).hexdigest() != result["source_sha256"]:
                        raise _SourceResult(result, page_bounds)
                    if class_smali and before != fingerprint():
                        raise _SourceResult(result, page_bounds)
                    if source_metadata:
                        remaining = self.settings.max_output_bytes - len(data)
                        with (workspace / "source-refs.json").open("rb") as stream:
                            encoded = stream.read(remaining + 1)
                        if len(encoded) > remaining:
                            raise _SourceResult(result, page_bounds)
                        header["_references"] = json.loads(encoded)
                    metadata = json.dumps(header, separators=(",", ":")).encode()
                    snapshot = Snapshot.build(
                        data,
                        sort=False,
                        budget=self.settings.max_output_bytes - sys.getsizeof(metadata),
                        keepends=exact_text,
                    )
                except (DroidAscError, OSError, ValueError, TypeError, KeyError):
                    # A valid page still works when the complete snapshot cannot be retained.
                    raise _SourceResult(result, page_bounds) from None
                return Snapshot(
                    snapshot.created_at,
                    snapshot.lines,
                    snapshot.size_bytes + sys.getsizeof(metadata),
                    metadata,
                )

        try:
            if identity is None:
                return uncached()
            snapshot = self._get_snapshot(args, identity=identity, load=load)
        except _SourceResult as exc:
            # A failed snapshot shares only the leader's page, not the complete source.
            if exc.page_bounds != page_bounds:
                return uncached()
            return json.loads(json.dumps(exc.result))
        except OSError:
            return uncached()
        metadata = json.loads(snapshot.metadata)
        try:
            if characters:
                from .source_metadata import character_source_view

                references = metadata.pop("_references", None)
                return character_source_view(
                    metadata,
                    "".join(snapshot.lines),
                    references,
                    query,
                    self.settings.max_output_bytes,
                )
            if source_metadata or class_smali:
                from .source_metadata import bounded_source_page, source_page

                page = source_page(
                    snapshot.lines, metadata.pop("_references", None), offset=offset, limit=limit
                )
                return bounded_source_page({**metadata, **page}, self.settings.max_output_bytes)
            else:
                page = self._snapshot_page(snapshot, offset=offset, limit=limit).as_dict()
                source = "\n".join(page.pop("items"))
                result = {**metadata, **page, "source": source}
        except (DroidAscError, ValueError, TypeError):
            return uncached()
        size = len(json.dumps(result).encode())
        if size > 256 * 1024:
            return response_limit()
        if size == 256 * 1024:
            # The worker also emits a final newline, counted by the host's wire cap.
            raise DroidAscError("DEX result exceeds response budget; narrow the query")
        return result

    def forget_snapshots(self, root):
        with self._cache_lock:
            for key in list(self._cache):
                if any(Path(arg).is_relative_to(root) for arg in key[0]):
                    del self._cache[key]

    def _dex_request(self, paths: list[Path], query: dict) -> dict:
        from importlib.metadata import version

        return {
            # Resolve afresh at the trusted host boundary, not in every native
            # worker. A package upgrade still invalidates existing preparations.
            "engine_version": version("droidasc"),
            "paths": [str(path) for path in paths],
            "allowed_roots": [str(path) for path in self.settings.allowed_roots],
            "max_input_bytes": self.settings.max_apk_bytes,
            "max_output_bytes": self.settings.max_output_bytes,
            "max_page_size": self.settings.max_page_size,
            "max_xref_index_bytes": self.settings.max_xref_index_bytes,
            "xref_cache_dir": str(self.settings.xref_cache_dir)
            if self.settings.xref_cache_dir
            else None,
            "max_xref_cache_bytes": self.settings.max_xref_cache_bytes,
            "xref_cache_ttl_seconds": self.settings.xref_cache_ttl_seconds,
            "smali_home": str(self.settings.smali_home) if self.settings.smali_home else None,
            "dexlib_home": str(self.settings.dexlib_home) if self.settings.dexlib_home else None,
            "java_executable": self.settings.java_executable,
            "query": query,
        }

    def _run_dex_request(self, request: dict, root: Path) -> dict:
        with self._acquire(self._slots):
            request_path = root / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            data = self._execute([str(request_path)], module_name="droidasc_mcp.dex_worker")
            if len(data) > dex_response_cap(request):
                raise DroidAscError("DEX result exceeds response budget; narrow the query")
            if request.get("prepare"):
                return _read_prepared_reply(root, data, request)
        return json.loads(data)

    @contextmanager
    def _acquire(self, lock):
        deadline = time.monotonic() + self.settings.timeout_seconds
        while True:
            _check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DroidAscError("Analysis queue timed out; retry later")
            if lock.acquire(timeout=min(0.05, remaining)):
                break
        try:
            yield
        finally:
            lock.release()

    def list_classes(
        self,
        apk: Path,
        *,
        prefix: str | None,
        threads: int,
        offset: int,
        limit: int,
    ) -> LinePage:
        args = ["listclass", "--threads", str(_threads(threads)), str(apk)]
        if prefix:
            args.append("--prefix=" + prefix)
        return self._run_paged(args, offset=offset, limit=limit)

    def get_class_source(
        self,
        apk: Path,
        *,
        class_name: str,
        threads: int,
        offset: int,
        limit: int,
        snapshot_path: Path | None = None,
    ) -> LinePage:
        args = self._class_source_args(apk, class_name, threads)
        if snapshot_path is None:
            return self._run_paged(args, offset=offset, limit=limit)
        page = self._run_paged(args, offset=offset, limit=limit)
        snapshot = self._get_snapshot(args)
        partial = snapshot_path.with_suffix(".partial")
        try:
            with partial.open("xb") as stream:
                for line in snapshot.lines:
                    stream.write(line.encode("utf-8") + b"\n")
            partial.replace(snapshot_path)
        except OSError:
            # Export is optional; the original page remains usable.
            with suppress(OSError):
                partial.unlink()
        return page

    def get_complete_class_source(self, apk: Path, *, class_name: str, threads: int) -> str:
        before = file_identity(apk.stat())
        args = self._class_source_args(apk, class_name, threads)
        with self._acquire(self._slots):
            data = self._execute(args)
        if file_identity(apk.stat()) != before:
            raise DroidAscError("APK changed during analysis; retry the query")
        return data.decode("utf-8", errors="replace").removesuffix("\n")

    @staticmethod
    def _class_source_args(apk, class_name, threads):
        return [
            "getclass",
            "--threads",
            str(_threads(threads)),
            str(apk),
            class_name,
        ]

    def find_refs(
        self,
        apk: Path,
        *,
        kind: ReferenceKind,
        value: str | None,
        class_name: str | None,
        fuzzy_class: bool,
        threads: int,
        offset: int,
        limit: int,
    ) -> dict[str, object]:
        # ASC dispatches this token before argparse processes the option terminator.
        if value == "--gui":
            raise ValueError("The droidasc CLI reserves '--gui'; use a narrower search value")
        if kind not in {"string", "type", "method", "field", "extends", "impl"}:
            raise ValueError("Unknown reference kind")
        hierarchy = kind in {"extends", "impl"}
        if hierarchy and (class_name is not None or fuzzy_class):
            raise ValueError("Hierarchy searches use value only; class filters are not supported")
        if kind in {"string", "type", "extends", "impl"}:
            if not value:
                raise ValueError(f"value is required for {kind} searches")
            query_args = [kind, "--", value]
        else:
            if not value and not class_name:
                raise ValueError(f"{kind} search needs value or class_name")
            query_args = [kind]
            if class_name:
                query_args.append("--class=" + class_name)
            if fuzzy_class:
                query_args.append("--fuzzy-class")
            if value:
                query_args.extend(["--", value])

        args = ["findrefs", "--threads", str(_threads(threads)), str(apk), *query_args]
        page = self._run_paged(args, offset=offset, limit=limit)
        parsed = [
            _parse_hierarchy(line, kind) if hierarchy else _parse_reference(line)
            for line in page.items
        ]
        result = page.as_dict()
        result["items"] = parsed
        result["format"] = "cli-text-best-effort"
        result["warning"] = (
            "CLI text may contain embedded newlines; "
            "total counts output lines, not semantic references."
        )
        if hierarchy:
            result["relation_scope"] = "direct"
            result["warning"] = (
                "Direct DEX declarations only, not transitive inheritance or runtime dispatch. "
                "CLI text is parsed best-effort; raw output is preserved."
            )
        return result

    def _run_paged(self, args: list[str], *, offset: int, limit: int) -> LinePage:
        offset, limit = self._page_bounds(offset, limit)
        snapshot = self._get_snapshot(args)
        return self._snapshot_page(snapshot, offset=offset, limit=limit)

    @staticmethod
    def _snapshot_page(snapshot, *, offset, limit):
        items = []
        used = 0
        for line in snapshot.lines[offset : offset + limit]:
            size = len(json.dumps(line, ensure_ascii=True).encode()) * 3 + 256
            if used + size > 256 * 1024:
                if not items:
                    raise SourceLineLimit(
                        "A single line exceeds the response budget; narrow the query"
                    )
                break
            items.append(line)
            used += size
        return LinePage(items, len(snapshot.lines), offset, limit)

    def _get_snapshot(self, args: list[str], *, identity=None, load=None) -> Snapshot:
        apk = next(Path(arg) for arg in args if Path(arg).suffix.lower() == ".apk")
        stat = apk.stat()
        key = (
            tuple(args),
            stat.st_dev,
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
            identity,
        )
        with self._acquire(self._cache_lock):
            now = time.monotonic()
            for old in list(self._cache):
                if now - self._cache[old].created_at > 60:
                    del self._cache[old]
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            pending = self._inflight.get(key)
            leader = pending is None
            if leader:
                pending = Future()
                self._inflight[key] = pending
        # Only identical queries wait for one another. No subprocess runs under the cache lock.
        if not leader:
            deadline = time.monotonic() + self.settings.timeout_seconds
            while True:
                _check_cancelled()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DroidAscError("Snapshot wait timed out; retry later")
                try:
                    return pending.result(timeout=min(0.05, remaining))
                except FutureCancelledError:
                    with self._cache_lock:
                        if self._inflight.get(key) is pending:
                            self._inflight.pop(key)
                    return self._get_snapshot(args, identity=identity, load=load)
                except FutureTimeoutError:
                    pass
        try:
            if load is None:
                with self._acquire(self._slots):
                    data = self._execute(args)
                    snapshot = Snapshot.build(
                        data, sort=args[0] == "findrefs", budget=self.settings.max_output_bytes
                    )
                    del data
            else:
                snapshot = load()
            after = apk.stat()
            if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ):
                raise DroidAscError("APK changed during analysis; retry the query")
            with self._acquire(self._cache_lock):
                while (
                    self._cache
                    and sum(entry.size_bytes for entry in self._cache.values())
                    + snapshot.size_bytes
                    > self.settings.max_output_bytes
                ):
                    self._cache.popitem(last=False)
                if len(self._cache) >= 8:
                    self._cache.popitem(last=False)
                self._cache[key] = snapshot
            pending.set_result(snapshot)
            return snapshot
        except BaseException as exc:
            if isinstance(exc, Exception):
                pending.set_exception(exc)
            else:
                pending.cancel()
            raise
        finally:
            with self._cache_lock:
                if self._inflight.get(key) is pending:
                    self._inflight.pop(key)

    def _page_bounds(self, offset: int, limit: int) -> tuple[int, int]:
        return page_bounds(offset, limit, self.settings.max_page_size)

    def _command(self, args: list[str], module_name: str | None) -> list[str]:
        return [self.python_executable, "-m", module_name or self.module_name, *args]

    def _execute(
        self, args: list[str], *, module_name: str | None = None, native_snapshot: bool = True
    ) -> bytes:
        command = self._command(args, module_name)
        env = os.environ.copy()
        env.setdefault("PYTHONUTF8", "1")
        if not native_snapshot:
            env["DROIDASC_MCP_SNAPSHOT_BACKEND"] = "python"
        try:
            process, job = _start_process(command, env, self.settings.max_worker_memory_bytes)
        except Exception as exc:
            raise DroidAscError("Could not start supervised Droid ASC worker") from exc
        exceeded = threading.Event()
        stopped = threading.Event()
        wakeup = threading.Event()
        drained = (threading.Event(), threading.Event())
        read_errors = []
        buffers = [bytearray(), bytearray()]

        def drain(stream, buffer, cap, done):
            try:
                if os.name == "nt":
                    from .windows_job import read_pipe

                    read = partial(read_pipe, stream, stopped)
                else:
                    read = partial(stream.read, 8192)
                while chunk := read():
                    remaining = cap - len(buffer)
                    buffer.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        exceeded.set()
                        return
            except Exception as exc:
                read_errors.append(exc)
            finally:
                try:
                    stream.close()
                except Exception as exc:
                    read_errors.append(exc)
                finally:
                    done.set()
                    wakeup.set()

        deadline = time.monotonic() + self.settings.timeout_seconds
        memory_check_at = 0.0
        progress_at = 0.0
        last_progress = None
        early_exit_poll = sys.platform == "linux" and module_name == "droidasc_mcp.analysis_session"
        sample_rss = _process_tree_rss
        if sys.platform == "linux" and module_name in {
            "droidasc_mcp.analysis_session",
            "droidasc_mcp.archive_worker",
        }:
            sample_rss = _linux_worker_tree_rss
        progress_callback = PREPARATION_PROGRESS.get()
        progress_path = (
            Path(args[0]).parent / "progress.jsonl"
            if (progress_callback and module_name == "droidasc_mcp.dex_worker" and args)
            else None
        )

        def emit_progress():
            nonlocal last_progress
            if progress_path is not None:
                update = _read_preparation_progress(progress_path)
                if update is not None and update != last_progress:
                    progress_callback(*update)
                    last_progress = update

        started = []
        try:
            readers = [
                threading.Thread(
                    target=drain,
                    args=(stream, buffer, cap, drained[index]),
                    daemon=True,
                    name=f"droidasc-reader-{index}",
                )
                for index, (stream, buffer, cap) in enumerate(
                    (
                        (process.stdout, buffers[0], self.settings.max_output_bytes),
                        (process.stderr, buffers[1], 65536),
                    )
                )
            ]
            for reader in readers:
                reader.start()
                started.append(reader)
            while True:
                # Clear first so a drain that finishes during the checks can wake the wait.
                wakeup.clear()
                _check_cancelled()
                now = time.monotonic()
                if progress_path is not None and (now >= progress_at or process.poll() is not None):
                    progress_at = now + 0.1
                    emit_progress()
                if now >= memory_check_at:
                    if sample_rss(process.pid) > self.settings.max_worker_memory_bytes:
                        raise DroidAscError(
                            "Droid ASC exceeded the configured aggregate worker memory limit"
                        )
                    memory_check_at = now + 0.05
                if exceeded.is_set():
                    raise DroidAscError("Droid ASC output exceeds configured stream limit")
                if read_errors:
                    raise DroidAscError("Droid ASC stream read failed") from read_errors[0]
                if process.poll() is not None and all(done.is_set() for done in drained):
                    break
                if now >= deadline:
                    raise DroidAscError(
                        f"Droid ASC timed out after {self.settings.timeout_seconds} seconds"
                    )
                if early_exit_poll and all(done.is_set() for done in drained):
                    # EOF can arrive just before exit. Allow one short wait after the final wake.
                    if not wakeup.wait(min(0.001, deadline - now)):
                        early_exit_poll = False
                    continue
                wakeup.wait(min(0.01, deadline - now))
            # Exit can occur after a progress read but before the completion poll.
            emit_progress()
            # Readers may finish between the loop's flag check and completion check.
            if exceeded.is_set():
                raise DroidAscError("Droid ASC output exceeds configured stream limit")
            if read_errors:
                raise DroidAscError("Droid ASC stream read failed") from read_errors[0]
            if process.returncode != 0:
                stderr = buffers[1].decode("utf-8", errors="replace")
                if "DROIDASC_MCP_MEMORY_LIMIT_EXCEEDED" in stderr:
                    raise DroidAscError("Droid ASC exceeded the configured worker memory limit")
                detail = _clean_error(stderr)
                raise DroidAscError(f"Droid ASC failed: {detail or process.returncode}")
            return bytes(buffers[0])
        finally:
            try:
                _terminate_process_tree(process, job)
            finally:
                stopped.set()
                for reader in started:
                    reader.join(timeout=1)
                with suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=2)
                if not any(reader.is_alive() for reader in started):
                    for stream in (process.stdout, process.stderr):
                        with suppress(OSError):
                            stream.close()


def _threads(value: int) -> int:
    if value <= 0:
        raise ValueError("threads must be greater than zero")
    return min(value, 32)


def _parse_hierarchy(line: str, kind: str) -> dict[str, str]:
    relation = "extends" if kind == "extends" else "implements"
    match = re.fullmatch(
        rf"(classes(?:[0-9]+)?\.dex) \| (L[^\s;|]+;) {relation} (L[^\s;|]+;)", line
    )
    if not match:
        return {"raw": line}
    dex, class_name, target = match.groups()
    return {
        "dex": dex,
        "class_name": class_name,
        "relation": relation,
        "target": target,
        "raw": line,
    }


def _parse_reference(line: str) -> dict[str, str]:
    parts = line.split(" | ", 2)
    if len(parts) != 3:
        return {"raw": line}
    matched = parts[2]
    if matched.startswith("matched=(") and matched.endswith(")"):
        matched = matched[9:-1]
    return {"dex": parts[0], "method": parts[1], "matched": matched, "raw": line}


def _clean_error(value: str | None) -> str:
    if not value:
        return ""
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    text = " | ".join(lines[-20:])
    return text[-8000:]


def _check_cancelled() -> None:
    from anyio import from_thread

    # Direct library callers are not necessarily running in an AnyIO worker thread.
    with suppress(RuntimeError):
        from_thread.check_cancelled()


def _linux_worker_tree_rss(pid: int) -> int:
    if getattr(sys.modules.get("psutil"), "PROCFS_PATH", "/proc") == "/proc":
        from .linux_group_rss import group_rss

        current = group_rss(pid)
        if current is not None:
            return current
    return _process_tree_rss(pid)


def _process_tree_rss(pid: int) -> int:
    import psutil

    if os.name != "nt":
        total = 0
        for process in psutil.process_iter():
            try:
                if os.getpgid(process.pid) == pid:
                    total += process.memory_info().rss
            except (ProcessLookupError, psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return total
    try:
        owner = psutil.Process(pid)
        processes = [owner, *owner.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return 0
    total = 0
    for process in processes:
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
            total += process.memory_info().rss
    return total


def _native_snapshot_requested(env, executable):
    selected = env.get("DROIDASC_MCP_SNAPSHOT_BACKEND")
    if selected is not None:
        return selected == "native"
    with suppress(OSError):
        if executable.with_suffix(".preferred").is_file():
            from .native_snapshot_site import can_skip_python_site

            return can_skip_python_site(env)
    return False


def _start_process(command, env, memory_limit_bytes=None):
    if os.name == "nt":
        from .windows_job import start_process

        return start_process(command, env, memory_limit_bytes)
    worker_env = env.copy()
    if memory_limit_bytes is not None:
        worker_env["DROIDASC_MCP_WORKER_MEMORY_BYTES"] = str(memory_limit_bytes)
    bootstrap = str(Path(__file__).with_name("worker_bootstrap.py"))
    options = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": worker_env,
        "start_new_session": True,
    }
    worker = [command[0], bootstrap, *command[2:]]
    if (
        sys.platform == "linux"
        and worker_env.get("DROIDASC_MCP_START_GATE") != "1"
        and command[0] == sys.executable
        and command[1:3] == ["-m", "droidasc_mcp.analysis_session"]
        and os.uname().machine == "x86_64"
        and not {"sitecustomize", "usercustomize"}.intersection(sys.modules)
    ):
        native = Path(__file__).with_name("_bin") / "droidasc-snapshot"
        if _native_snapshot_requested(worker_env, native):
            try:
                return subprocess.Popen([str(native), str(os.getpid()), *worker], **options), None
            except OSError as exc:
                # Only an unavailable executable can fall through, never a running worker.
                if exc.errno not in {errno.ENOENT, errno.ENOTDIR, errno.ENOEXEC, errno.EACCES}:
                    raise
    return subprocess.Popen(worker, **options), None


def _terminate_process_tree(process: subprocess.Popen, job=None) -> None:
    if job is not None:
        job.close()
        return
    if os.name == "nt":
        raise DroidAscError("Windows worker has no Job Object")
    # The group can outlive its leader. Never gate cleanup on parent.poll().
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
