"""Bounded immutable DEX preparations, pinned while supervised queries execute."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import secrets
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .analysis_session import AnalysisSession
from .grouped_references import grouped_reference_page
from .manifest import COMPLETE_COMPACT_PREFIX, MAX_MANIFEST_SNAPSHOT_BYTES, read_snapshot_bytes
from .memory_cache import PageCache
from .reference_cache import (
    MAX_SESSION_BYTES,
    MIN_ENTRY_BYTES,
    ReferenceCache,
    selector,
)
from .reference_cursor import cursor_identity
from .reference_page import operand_query, selected_query
from .runner import _check_cancelled

MANIFEST_CACHE_BYTES = 2 * MAX_MANIFEST_SNAPSHOT_BYTES


def error(code, message):
    return {"status": "error", "code": code, "message": message}


@dataclass
class Entry:
    storage: tempfile.TemporaryDirectory
    info: dict
    size: int
    touched: float
    order: int
    users: int = 0
    closing: bool = False
    index_lock: threading.Lock = field(default_factory=threading.Lock)
    pages: PageCache = field(default_factory=PageCache)
    references: ReferenceCache | None = None
    query_locks: tuple = field(default_factory=lambda: tuple(threading.Lock() for _ in range(32)))
    cursor_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    analysis: AnalysisSession | None = None
    preparation_lock: threading.Lock = field(default_factory=threading.Lock)
    preparation_budget: int = 0
    module: str | list[str] | None = None
    include_embedded_dex: bool = False
    prepared: bool = True
    manifests: dict[str | None | tuple[str | None, bool], dict] = field(default_factory=dict)
    compact_manifest: tuple[int, dict] | None = None
    manifest_lock: threading.Lock = field(default_factory=threading.Lock)
    manifest_bytes: int = 0

    @property
    def root(self):
        root = Path(self.storage.name)
        return root / "dex" if self.analysis is not None else root

    @property
    def snapshot(self):
        return Path(self.storage.name) / "input" / self.analysis.snapshot_name

    @property
    def has_artifact_classes(self):
        return self.analysis is not None or bool(self.info.get("selected_splits"))

    @property
    def dex_provenance(self):
        if self.analysis is None or self.analysis.dex_origin is None:
            return {}
        return {"dex_origin": dict(self.analysis.dex_origin)}

    @property
    def embedded_dex_options(self):
        return {"include_embedded_dex": True} if self.include_embedded_dex else {}

    def class_inventory_input(self, key):
        if self.analysis is None:
            return {
                "analysis_id": key,
                "prepared_path": str(self.root / "analysis.apk"),
                "original_path": self.info["artifact_path"],
                "expected_sha256": self.info["artifact_sha256"],
                "selected_splits": self.info["selected_splits"],
                "prepared_sources": self.info["sources"],
            }
        return {
            "analysis_id": self.analysis.analysis_id,
            "snapshot_path": str(self.snapshot),
            "original_path": str(self.analysis.path),
            "expected_sha256": self.analysis.sha256,
            "expected_size": self.analysis.size_bytes,
            "module": self.module,
            "preparation_budget": self.preparation_budget,
            **self.embedded_dex_options,
            **self.dex_provenance,
        }


class DexSessions:
    def __init__(self, settings, runner):
        self.settings = settings
        self.runner = runner
        self.lock = threading.RLock()
        self.entries: dict[str, Entry] = {}
        self.order = itertools.count()
        self.reserved = 0
        self.opening = 0
        self.closed = False
        self.stop = threading.Event()
        self.reaper = None

    def _drop(self, key):
        entry = self.entries[key]
        self.runner.forget_snapshots(entry.root)
        entry.storage.cleanup()
        del self.entries[key]

    def status(self):
        with self.lock:
            self._expire()
            return {
                "open_count": sum(not entry.closing for entry in self.entries.values()),
                "active_queries": sum(entry.users for entry in self.entries.values()),
                "opening_count": self.opening,
            }

    def _expire(self):
        now = time.monotonic()
        for key, entry in list(self.entries.items()):
            if not entry.users and (
                entry.closing or now - entry.touched >= self.settings.dex_session_ttl_seconds
            ):
                self._drop(key)

    def _sweep(self):
        interval = min(30, self.settings.dex_session_ttl_seconds)
        while not self.stop.wait(interval):
            with self.lock:
                self._expire()

    def _discard_compact_manifests(self, bytes_needed):
        # The store lock protects publication and accounting. A worker that
        # already received a removed path will fall back to parsing the APK.
        for entry in sorted(self.entries.values(), key=lambda item: item.order):
            if bytes_needed <= 0:
                break
            compact = entry.compact_manifest
            if compact is None:
                continue
            snapshot = compact[1]
            try:
                Path(snapshot["path"]).unlink(missing_ok=True)
            except OSError:
                continue
            size = snapshot["budget"]
            entry.compact_manifest = None
            entry.manifest_bytes -= size
            entry.size -= size
            bytes_needed -= size

    def _reserve(self, reservation, *, opening):
        # Caller holds the store lock; active entries include lazy preparation readers.
        if self.closed:
            return error("session_store_closed", "Session store is closed")
        self._expire()
        if reservation > self.settings.max_dex_session_bytes:
            return error("session_capacity", "Preparation exceeds session disk budget")
        bytes_needed = (
            sum(e.size for e in self.entries.values())
            + self.reserved
            + reservation
            - self.settings.max_dex_session_bytes
        )
        if bytes_needed > 0:
            self._discard_compact_manifests(bytes_needed)
        while (opening and len(self.entries) + self.opening >= self.settings.max_dex_sessions) or (
            sum(e.size for e in self.entries.values()) + self.reserved + reservation
            > self.settings.max_dex_session_bytes
        ):
            candidates = [(e.order, key) for key, e in self.entries.items() if not e.users]
            if not candidates:
                return error("session_capacity", "Session capacity is occupied by active analyses")
            self._drop(min(candidates)[1])
        self.opening += int(opening)
        self.reserved += reservation
        if self.reaper is None:
            self.reaper = threading.Thread(
                target=self._sweep, name="droidasc-session-reaper", daemon=True
            )
            self.reaper.start()
        return None

    def load_artifact(self, path, *, budget, module=None, include_embedded_dex=False):
        input_bytes = path.stat().st_size
        return self._load_artifact(
            input_bytes,
            budget,
            module,
            lambda root: self.runner.snapshot_artifact(path, root, input_bytes),
            include_embedded_dex=include_embedded_dex,
        )

    def open_split(self, key, split_path):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed or entry.analysis is None:
                return error("session_not_found", "Artifact handle is unknown, expired, or closed")
            entry.users += 1
        try:
            analysis, path = entry.analysis, entry.snapshot
            if analysis.artifact_type not in {"apks", "xapk"}:
                return error("split_not_applicable", "Select an APK from an APKS or XAPK handle")
            plan = self.runner.snapshot_split(path, analysis, split_path)
            _check_cancelled()
            if plan.get("status") != "ok":
                return plan
            size = plan.get("size_bytes")
            if type(size) is not int or not 0 < size <= self.settings.max_apk_bytes:
                return error("invalid_artifact", "Invalid nested APK snapshot plan")
            return self._load_artifact(
                size,
                entry.preparation_budget,
                None,
                lambda root: self.runner.snapshot_split(
                    path, analysis, split_path, root=root, input_bytes=size
                ),
            )
        finally:
            self._release(key, entry)

    def open_dex_entry(self, key, entry_path):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed or entry.analysis is None:
                return error("session_not_found", "Artifact handle is unknown, expired, or closed")
            entry.users += 1
        try:
            analysis, path, budget = entry.analysis, entry.snapshot, entry.preparation_budget
            plan = self.runner.snapshot_dex_member(
                path, analysis, entry_path, module=entry.module, budget=budget
            )
            _check_cancelled()
            if plan.get("status") != "ok":
                return plan
            size = plan.get("size_bytes")
            if type(size) is not int or not 0 < size <= self.settings.max_apk_bytes:
                return error("invalid_artifact", "Invalid DEX entry snapshot plan")
            if size > budget:
                return error("container_limit", "DEX entry exceeds the artifact expansion budget")
            return self._load_artifact(
                size,
                size,
                None,
                lambda root: self.runner.snapshot_dex_member(
                    path,
                    analysis,
                    entry_path,
                    root=root,
                    input_bytes=size,
                    module=entry.module,
                    budget=budget,
                ),
            )
        finally:
            self._release(key, entry)

    def open_split_set(self, key, split_paths):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed or entry.analysis is None:
                return error("session_not_found", "Artifact handle is unknown, expired, or closed")
            entry.users += 1
        try:
            analysis, path, budget = entry.analysis, entry.snapshot, entry.preparation_budget
            if analysis.artifact_type not in {"apks", "xapk"}:
                return error("split_not_applicable", "Select APKs from an APKS or XAPK handle")
            plan = self.runner.plan_analysis(path, budget, None, analysis, split_paths=split_paths)
            _check_cancelled()
            if plan.get("status") != "ok":
                return plan
            size = plan.get("selected_dex_bytes")
            if type(size) is not int or not 0 < size <= budget:
                return error("invalid_artifact", "Invalid split DEX preparation plan")
            result = self.open(
                [], artifact=path, budget=budget, split=(analysis, split_paths, size)
            )
            if result.get("status") != "ok":
                return result
            return {
                **result,
                "analysis_id": result["session_id"],
                "capabilities": ["dex"],
                "dex_count": (
                    result["source_inventory"]["total"]
                    if "source_inventory" in result
                    else len(result["sources"])
                ),
            }
        finally:
            self._release(key, entry)

    def _load_artifact(self, input_bytes, budget, module, snapshot, *, include_embedded_dex=False):
        reservation = input_bytes + self.settings.max_output_bytes * 2 + 1024**2
        with self.lock:
            failure = self._reserve(reservation, opening=True)
            if failure:
                return failure
        storage, committed = None, False
        try:
            storage = tempfile.TemporaryDirectory(prefix="droidasc-session-")
            root = Path(storage.name)
            result = snapshot(root)
            _check_cancelled()
            if result.get("status") != "ok":
                return result
            try:
                analysis = AnalysisSession.from_snapshot_record(result.get("session"))
            except (KeyError, TypeError, ValueError):
                return error("invalid_artifact", "Invalid artifact snapshot metadata")
            size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
            if size > reservation:
                return error("session_capacity", "Artifact exceeds reserved disk budget")
            with self.lock:
                if self.closed:
                    return error("session_store_closed", "Session store closed during snapshot")
                self.entries[analysis.analysis_id] = Entry(
                    storage,
                    {},
                    size,
                    time.monotonic(),
                    next(self.order),
                    analysis=analysis,
                    preparation_budget=budget,
                    module=copy.deepcopy(module),
                    include_embedded_dex=include_embedded_dex,
                    prepared=False,
                )
                committed = True
            return {
                **analysis.handle(),
                **({"include_embedded_dex": True} if include_embedded_dex else {}),
                "stored_bytes": size,
                "idle_ttl_seconds": self.settings.dex_session_ttl_seconds,
            }
        finally:
            if storage is not None and not committed:
                storage.cleanup()
            with self.lock:
                self.opening -= 1
                self.reserved -= reservation

    def _prepare_analysis(self, entry):
        if entry.prepared:
            return None
        with self.runner._acquire(entry.preparation_lock):
            if entry.prepared:
                return None
            reservation = (
                entry.preparation_budget * 7
                + self.settings.max_output_bytes * 2
                + 1024**2
                + self.settings.max_xref_index_bytes
            )
            prepare_options = entry.embedded_dex_options
            with self.lock:
                self._expire()
                needs_plan = not self.closed and (
                    sum(item.size for item in self.entries.values()) + self.reserved + reservation
                    > self.settings.max_dex_session_bytes
                )
                if not needs_plan:
                    failure = self._reserve(reservation, opening=False)
                    if failure:
                        return failure
            if needs_plan:
                if entry.analysis.artifact_type == "dex":
                    selected = entry.analysis.size_bytes
                else:
                    plan = self.runner.plan_analysis(
                        entry.snapshot,
                        entry.preparation_budget,
                        entry.module,
                        entry.analysis,
                        **prepare_options,
                    )
                    _check_cancelled()
                    if plan.get("status") != "ok":
                        return plan
                    selected = plan.get("selected_dex_bytes")
                    if type(selected) is not int or not 0 <= selected <= entry.preparation_budget:
                        return error("invalid_container", "Invalid DEX preparation plan")
                # ZIP_STORED holds each physical DEX once, with at most one 041
                # import present at a time. Account separately for SQLite's
                # physical cap, JSON, and fixed request/ZIP/progress overhead.
                reservation = (
                    2 * selected
                    + 3 * self.settings.max_output_bytes
                    + 1024**2
                    + len(json.dumps(entry.module))
                    + self.settings.max_xref_index_bytes
                )
                prepare_options["expected_selected_bytes"] = selected
                with self.lock:
                    failure = self._reserve(reservation, opening=False)
                    if failure:
                        return failure
            committed = False
            root = entry.root
            try:
                root.mkdir()
                info = self.runner.prepare_analysis(
                    entry.snapshot,
                    root,
                    entry.preparation_budget,
                    entry.module,
                    entry.analysis,
                    **prepare_options,
                )
                _check_cancelled()
                if info.get("status") != "ok":
                    return info
                size = (
                    sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
                    + self.settings.max_xref_index_bytes
                )
                if size > reservation:
                    return error("session_capacity", "DEX data exceeds reserved disk budget")
                with self.lock:
                    entry.info = copy.deepcopy(info)
                    entry.size += size
                    entry.prepared = committed = True
                return None
            finally:
                if not committed and root.exists():
                    shutil.rmtree(root)
                with self.lock:
                    self.reserved -= reservation

    def _release(self, key, entry):
        with self.lock:
            entry.users -= 1
            entry.touched = time.monotonic()
            entry.order = next(self.order)
            if entry.closing and not entry.users:
                self._drop(key)

    def query_artifact(self, key, query):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed:
                return error("session_not_found", "Artifact handle is unknown, expired, or closed")
            if entry.analysis is None:
                if entry.info.get("selected_splits"):
                    return error(
                        "archive_not_applicable",
                        "Split-set handles contain DEX only; query metadata on the parent "
                        "or an individual APK",
                    )
                return error("session_not_found", "Artifact handle is unknown, expired, or closed")
            entry.users += 1
        try:
            query = {**query, "module_selection": copy.deepcopy(entry.module)}
            inventory = query.get("operation") == "artifact_inventory"
            if inventory:
                query = {
                    **query,
                    "module": entry.module,
                    "max_uncompressed_bytes": entry.preparation_budget,
                    **entry.embedded_dex_options,
                }
            elif (
                query.get("operation")
                in {
                    "resource_inventory",
                    "resource_lookup",
                    "resource_value_page",
                }
                or query.get("resolve_intent_resources") is True
            ):
                query["resource_table_budget"] = entry.preparation_budget
            elif query.get("operation") in {"jvm_class_source", "jvm_class_outline"}:
                query["jvm_entry_budget"] = entry.preparation_budget
            elif query.get("operation") == "device_splits":
                query["apks_toc_budget"] = entry.preparation_budget
            elif (
                query.get("operation") == "read_entry"
                and isinstance(path := query.get("entry_path"), str)
                and "!/" in path
            ):
                query["nested_jar_budget"] = entry.preparation_budget
            result = (
                self._query_manifest(entry, query)
                if query.get("operation") == "manifest_summary"
                and query.get("view", "detailed") in ("detailed", "compact")
                and query.get("compact_xml") is not True
                and query.get("resolve_intent_resources") is not True
                and "manifest" in entry.analysis.capabilities
                and (query.get("module") is None or isinstance(query["module"], str))
                else self.runner.query_archive(entry.snapshot, query, analysis=entry.analysis)
            )
            return {
                **(entry.analysis.handle() if inventory else {}),
                **result,
                "analysis_id": key,
                "artifact_path": str(entry.analysis.path),
                "artifact_sha256": entry.analysis.sha256,
                **entry.dex_provenance,
            }
        finally:
            self._release(key, entry)

    def _query_manifest(self, entry, query):
        module = query.get("module")
        preserve = query.get("allow_ambiguous_activities") is True
        manifest_key = (module, True) if preserve else module
        limit = query.get("limit", 100)
        compact_key = (
            limit
            if entry.analysis.artifact_type == "apk"
            and module is None
            and not preserve
            and query.get("view") == "compact"
            and query.get("offset", 0) == 0
            and type(limit) is int
            else None
        )

        def cached_for_query():
            detailed = entry.manifests.get(manifest_key)
            if detailed is not None:
                return detailed
            compact = entry.compact_manifest
            if compact_key is not None and compact is not None and compact[0] == compact_key:
                return compact[1]
            return None

        with self.lock:
            cached = cached_for_query()
        if cached is None:
            with self.runner._acquire(entry.manifest_lock):
                with self.lock:
                    cached = cached_for_query()
                    available = (
                        self.settings.max_dex_session_bytes
                        - self.reserved
                        - sum(item.size for item in self.entries.values())
                    )
                    budget = min(
                        MAX_MANIFEST_SNAPSHOT_BYTES,
                        MANIFEST_CACHE_BYTES - entry.manifest_bytes,
                        available,
                    )
                    build = cached is None and budget > 0 and not entry.closing and not self.closed
                    compact_write = compact_key if entry.compact_manifest is None else None
                    if build:
                        self.reserved += budget
                if build:
                    try:
                        return self._build_manifest_snapshot(
                            entry, query, manifest_key, budget, compact_write=compact_write
                        )
                    finally:
                        with self.lock:
                            self.reserved -= budget
        return self.runner.query_archive(
            entry.snapshot, query, analysis=entry.analysis, manifest_snapshot=cached
        )

    def _build_manifest_snapshot(self, entry, query, manifest_key, budget, *, compact_write=None):
        storage = Path(entry.storage.name)
        try:
            workspace = tempfile.TemporaryDirectory(prefix="manifest-", dir=storage)
        except OSError:
            return self.runner.query_archive(entry.snapshot, query, analysis=entry.analysis)
        with workspace as root:
            path = Path(root) / "snapshot.json"
            result = self.runner.query_archive(
                entry.snapshot,
                query,
                analysis=entry.analysis,
                manifest_snapshot={
                    "path": str(path),
                    "budget": budget,
                    **({"complete_compact": True} if compact_write is not None else {}),
                },
            )
            _check_cancelled()
            if result.get("status") != "ok":
                return result
            blob = read_snapshot_bytes(path, budget)
            if blob is None:
                return result
            digest = hashlib.sha256(blob).hexdigest()
            try:
                with self.lock:
                    if not entry.closing and not self.closed:
                        target = storage / f"manifest-{secrets.token_hex(12)}.json"
                        path.replace(target)
                        retained = {
                            "path": str(target),
                            "budget": len(blob),
                            "sha256": digest,
                        }
                        if compact_write is not None and blob.startswith(COMPLETE_COMPACT_PREFIX):
                            entry.compact_manifest = (
                                compact_write,
                                {**retained, "complete_compact": True},
                            )
                        else:
                            entry.manifests[manifest_key] = retained
                        entry.manifest_bytes += len(blob)
                        entry.size += len(blob)
            except OSError:
                pass
            return result

    def open(self, paths, *, artifact=None, budget=None, module=None, split=None):
        # Reserve for the ZIP bundle, a temporary single-DEX ZIP, and bounded metadata.
        input_bytes = sum(path.stat().st_size for path in paths) if artifact is None else budget
        normalization = artifact is not None
        if artifact is None:
            for path in paths:
                with path.open("rb") as stream:
                    normalization |= stream.read(8) == b"dex\n041\0"
        index_budget = self.settings.max_xref_index_bytes
        if split is None:
            reservation = (
                input_bytes * (7 if normalization else 2)
                + self.settings.max_output_bytes * 2
                + 1024**2
                + index_budget
            )
        else:
            reservation = 2 * split[2] + self.settings.max_output_bytes * 3 + 1024**2 + index_budget
        with self.lock:
            failure = self._reserve(reservation, opening=True)
            if failure:
                return failure
        storage = None
        committed = False
        try:
            storage = tempfile.TemporaryDirectory(prefix="droidasc-session-")
            root = Path(storage.name)
            if split is not None:
                analysis, selection, selected_bytes = split
                info = self.runner.prepare_analysis(
                    artifact,
                    root,
                    budget,
                    None,
                    analysis,
                    split_paths=selection,
                    expected_selected_bytes=selected_bytes,
                )
            elif artifact is not None:
                info = self.runner.prepare_artifact(artifact, root, budget, module)
            else:
                info = self.runner.prepare_dex(paths, root, input_bytes)
            _check_cancelled()
            if info.get("status") != "ok":
                return info
            size = sum(path.stat().st_size for path in root.iterdir() if path.is_file())
            if size > reservation:
                return error("session_capacity", "Prepared data exceeds reserved disk budget")
            from .dex_provenance import public_dex_metadata

            public_info = public_dex_metadata(info, self.settings.max_output_bytes)
            with self.lock:
                if self.closed:
                    return error("session_store_closed", "Session store closed during preparation")
                key = uuid.uuid4().hex
                self.entries[key] = Entry(
                    storage,
                    copy.deepcopy(info),
                    size + index_budget,
                    time.monotonic(),
                    next(self.order),
                )
                committed = True
                return {
                    **public_info,
                    "session_id": key,
                    "reuse": "validated_dex_bundle",
                    "stored_bytes": size,
                    "reserved_index_bytes": index_budget,
                    "idle_ttl_seconds": self.settings.dex_session_ttl_seconds,
                }
        finally:
            if storage is not None and not committed:
                storage.cleanup()
            with self.lock:
                self.opening -= 1
                self.reserved -= reservation

    def list_dex_sources(self, key, *, offset, limit):
        from .dex_provenance import dex_sources_page

        if type(offset) is not int or offset < 0 or type(limit) is not int or limit <= 0:
            return error("invalid_query", "Require a nonnegative offset and a positive limit")
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed:
                return error("session_not_found", "Session is unknown, expired, or closed")
            entry.users += 1
        try:
            failure = self._prepare_analysis(entry)
            if failure:
                return failure
            return copy.deepcopy(
                dex_sources_page(
                    entry.info, self.settings, offset=offset, limit=limit, **entry.dex_provenance
                )
            )
        finally:
            self._release(key, entry)

    def query(self, key, query, *, class_scope=None):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None or entry.closing or self.closed:
                return error("session_not_found", "Session is unknown, expired, or closed")
            entry.users += 1
        try:
            analysis = entry.analysis
            if class_scope == "all":
                if not entry.has_artifact_classes:
                    return error(
                        "unsupported_class_scope", "Open an artifact handle for class_scope=all"
                    )
                result = self.runner.query_artifact_classes(
                    [entry.class_inventory_input(key)], query
                )
                return {**result, **entry.dex_provenance}
            if class_scope == "jvm" or (
                class_scope == "auto"
                and analysis is not None
                and "jvm-class-inventory" in analysis.capabilities
                and "dex" not in analysis.capabilities
            ):
                return self._query_jvm_classes(key, entry, query)
            failure = self._prepare_analysis(entry)
            if failure:
                return failure
            if query.get("reference_format") == "grouped":
                root = entry.root
                identity = cursor_identity(self.settings, root)
                if identity is None:
                    return error("reference_changed", "Reference preparation is unavailable")
                result = grouped_reference_page(
                    self.settings,
                    key,
                    entry.cursor_key,
                    query,
                    lambda page: self._query_entry(entry, page, reference_chunk=True),
                    identity,
                )
                if identity != cursor_identity(self.settings, root):
                    return error(
                        "reference_changed", "Reference preparation changed during collection"
                    )
            else:
                result = self._query_entry(entry, query)
            return {**result, "session_id": key, **entry.dex_provenance}
        finally:
            self._release(key, entry)

    def query_platform_hierarchy(self, key, platform_key, query):
        with self.lock:
            self._expire()
            dex, platform = (self.entries.get(item) for item in (key, platform_key))
            if self.closed or any(item is None or item.closing for item in (dex, platform)):
                return error("session_not_found", "Both the DEX and platform handles must be open")
            if (
                dex is platform
                or platform.analysis is None
                or platform.analysis.artifact_type != "jar"
                or "jvm-class-inventory" not in platform.analysis.capabilities
            ):
                return error("invalid_platform_handle", "Select a separate open JAR with classes")
            if dex.analysis is not None and "dex" not in dex.analysis.capabilities:
                return error("dex_not_applicable", "The primary handle does not contain DEX")
            dex.users += 1
            platform.users += 1
        try:
            failure = self._prepare_analysis(dex)
            if failure:
                return failure
            _check_cancelled()
            result = self.runner.query_dex_session(
                dex.root, query, platform_hierarchy=platform.class_inventory_input(platform_key)
            )
            return {**result, "session_id": key, **dex.dex_provenance}
        finally:
            self._release(platform_key, platform)
            self._release(key, dex)

    def _query_jvm_classes(self, key, entry, query):
        if entry.analysis is None or entry.analysis.artifact_type == "dex":
            return error("unsupported_class_scope", "JVM class inventory requires an archive")
        result = self.runner.query_archive(
            entry.snapshot,
            {
                "operation": "artifact_inventory",
                "module": entry.module,
                "max_uncompressed_bytes": entry.preparation_budget,
                "class_query": query.get("value") or "",
                "class_prefix": query.get("prefix"),
                "class_case_sensitive": query.get("case_sensitive", False),
                **(
                    {"class_prefix_case_sensitive": False}
                    if query.get("prefix_case_sensitive") is False
                    else {}
                ),
                "offset": query.get("offset", 0),
                "limit": query.get("limit", 200),
            },
            analysis=entry.analysis,
        )
        if result["status"] != "ok":
            return result
        fields = (
            "status",
            "artifact_path",
            "artifact_sha256",
            "items",
            "total",
            "offset",
            "limit",
            "has_more",
            "next_offset",
            "jvm_decompilation",
        )
        return {
            **{field: result[field] for field in fields},
            **{
                field: result[field]
                for field in ("truncated", "page_limited_by", "response_byte_limit")
                if field in result
            },
            "class_scope": "jvm",
            "analysis_id": key,
        }

    @contextmanager
    def _class_view_reservation(self, root, class_name, physical_sources):
        from .archive_errors import ArchiveError
        from .class_directory import ClassDirectory

        try:
            with ClassDirectory(root / "owners.sqlite") as owners:
                selected = owners[class_name]
        except KeyError:
            selected = None
        except ArchiveError as exc:
            yield error(exc.code, str(exc))
            return
        source = next((row for row in physical_sources if row["dex_entry"] == selected), None)
        if source is None:
            yield None
            return

        reservation = source.get("stored_size_bytes", source["size_bytes"]) * 7 + 1024**2
        with self.lock:
            failure = self._reserve(reservation, opening=False)
        if failure:
            yield failure
            return
        try:
            yield reservation
        finally:
            with self.lock:
                self.reserved -= reservation

    def _query_entry(self, entry, query, *, reference_chunk=False):
        from .xref_index import (
            DISCOVERY_OPERATIONS,
            INDEX_OPERATIONS,
            REFERENCE_OPERATIONS,
            STRUCTURE_OPERATIONS,
        )

        root = entry.root
        physical_sources = [
            source for source in entry.info.get("sources", []) if source.get("dex_version") == "041"
        ]
        operation = query.get("operation")
        if operation == "get_method_source" and query.get("source_format") == "java":
            # The worker returns java_unavailable before creating a source view.
            return self.runner.query_dex_session(root, query)
        if operation == "get_class_smali":
            if physical_sources and self.settings.smali_home:
                return self.runner.query_dex_session(
                    root,
                    query,
                    class_smali_view=lambda: self._class_view_reservation(
                        root, query["class_name"], physical_sources
                    ),
                )
            return self.runner.query_dex_session(root, query)
        needs_source_view_budget = operation in {
            "get_class_source",
            "get_method_source",
            "find_refs",
        } or (
            operation == "get_class_source_metadata"
            and any(source.get("logical_header_offset", 0) for source in physical_sources)
        )
        if physical_sources and needs_source_view_budget:
            if operation == "find_refs":
                size = sum(
                    source.get("stored_size_bytes", source["size_bytes"])
                    for source in entry.info["sources"]
                )
            else:
                size = max(source["size_bytes"] for source in physical_sources)
            normalization = operation == "find_refs" or (
                operation != "get_class_source_metadata"
                and query.get("source_format") == "baksmali"
            )
            reservation = size * (7 if normalization else 1) + 1024**2
            with self.lock:
                failure = self._reserve(reservation, opening=False)
            if failure:
                if (
                    operation == "get_class_source_metadata"
                    and failure["code"] == "session_capacity"
                ):
                    # The primary DEX does not require a temporary source view.
                    query = {**query, "_source_snapshot": False}
                    query.pop("_source_view_budget", None)
                    return self.runner.query_dex_session(root, query)
                return failure
            try:
                return self.runner.query_dex_session(
                    root, {**query, "_source_view_budget": reservation}
                )
            finally:
                with self.lock:
                    self.reserved -= reservation
        if (
            operation in {"get_class_source", "get_class_source_metadata"}
            and query.get("class_source_complete") is not True
        ):
            reservation = self.settings.max_output_bytes if not physical_sources else 0
            with self.lock:
                available = self.settings.max_dex_session_bytes - self.reserved
                if reservation + sum(e.size for e in self.entries.values()) > available:
                    reservation = 0
                else:
                    self.reserved += reservation
            try:
                return self.runner.query_dex_session(
                    root, query if reservation else {**query, "_source_snapshot": False}
                )
            finally:
                with self.lock:
                    self.reserved -= reservation
        if query.get("operation") not in (
            INDEX_OPERATIONS | REFERENCE_OPERATIONS | DISCOVERY_OPERATIONS | STRUCTURE_OPERATIONS
        ):
            return self.runner.query_dex_session(root, query)
        native_read = operand_query(query) or query.get("operation") in {
            "find_method_refs",
            "get_method_calls",
            "find_field_refs",
            "find_string_refs",
            "search_refs",
            "search_members",
            "search_strings",
            "search_classes",
        }
        # Equal selectors share a stripe; index publication uses the session builder lock.
        stripe = (
            int.from_bytes(
                hashlib.sha256(
                    json.dumps(
                        selector(query) if selected_query(query) else query,
                        sort_keys=True,
                    ).encode()
                ).digest()[:2],
                "big",
            )
            % 32
        )
        lock = entry.query_locks[stripe] if native_read else entry.index_lock
        with self.runner._acquire(lock):
            _check_cancelled()

            def execute():
                cache = self._reference_cache(entry, root, query)
                if cache is None:
                    return self.runner.query_dex_session(root, query)
                cached = cache.read_chunk(query) if reference_chunk else cache.read(query)
                if cached is not None:
                    return cached
                ticket = cache.begin(query)
                if ticket is None:
                    return self.runner.query_dex_session(root, query)
                publish = False
                try:
                    result = self.runner.query_dex_session(root, query, reference_cache=ticket)
                    publish = True
                    return result
                finally:
                    cache.finish(ticket, publish=publish)

            return (
                execute()
                if reference_chunk or query.get("operation") == "build_xref_index"
                else entry.pages.execute(self.settings, root, query, execute)
            )

    def _reference_cache(self, entry, root, query):
        if not selected_query(query):
            return None
        with self.lock:
            if entry.references is None:
                if not (root / "prepared.json").is_file():
                    return None
                budget = min(
                    MAX_SESSION_BYTES,
                    self.settings.max_dex_session_bytes
                    - self.reserved
                    - sum(e.size for e in self.entries.values()),
                )
                if budget < MIN_ENTRY_BYTES:
                    return None
                entry.references = ReferenceCache(self.settings, root, budget)
                entry.size += budget
            return entry.references

    def close(self, key):
        with self.lock:
            self._expire()
            entry = self.entries.get(key)
            if entry is None:
                return error("session_not_found", "Session is unknown, expired, or closed")
            entry.closing = True
            pending = bool(entry.users)
            if not pending:
                self._drop(key)
            return {"status": "ok", "session_id": key, "cleanup_pending": pending}

    def compare(self, old_key, new_key, query):
        with self.lock:
            self._expire()
            entries = {key: self.entries.get(key) for key in (old_key, new_key)}
            if self.closed or any(entry is None or entry.closing for entry in entries.values()):
                return error("session_not_found", "Both revision sessions must be open")
            for entry in entries.values():
                entry.users += 1
        try:
            for entry in entries.values():
                failure = self._prepare_analysis(entry)
                if failure:
                    return failure
            result = self.runner.query_dex_session(
                entries[old_key].root,
                {
                    **query,
                    "operation": "revision_diff",
                    "other_prepared_root": str(entries[new_key].root),
                },
            )
            return {**result, "old_session_id": old_key, "new_session_id": new_key}
        finally:
            for key, entry in entries.items():
                self._release(key, entry)

    def compare_artifact_classes(self, left_key, right_key, query):
        return self._compare_artifacts(left_key, right_key, query, archive_entries=False)

    def compare_artifact_entries(self, left_key, right_key, query):
        return self._compare_artifacts(left_key, right_key, query, archive_entries=True)

    def _compare_artifacts(self, left_key, right_key, query, *, archive_entries):
        with self.lock:
            self._expire()
            entries = {key: self.entries.get(key) for key in (left_key, right_key)}
            if self.closed or any(
                entry is None or entry.closing or not entry.has_artifact_classes
                for entry in entries.values()
            ):
                return error("session_not_found", "Both artifact handles must be open")
            if archive_entries and any(
                entry.analysis is None or entry.analysis.artifact_type == "dex"
                for entry in entries.values()
            ):
                return error(
                    "archive_not_applicable", "Both handles must have physical ZIP entries"
                )
            for entry in entries.values():
                entry.users += 1
        try:
            compare = (
                self.runner.query_artifact_entries
                if archive_entries
                else self.runner.query_artifact_classes
            )
            return compare(
                [entries[key].class_inventory_input(key) for key in (left_key, right_key)], query
            )
        finally:
            for key, entry in entries.items():
                self._release(key, entry)

    def shutdown(self):
        self.stop.set()
        if self.reaper is not None:
            self.reaper.join(timeout=2)
        with self.lock:
            self.closed = True
            for key, entry in list(self.entries.items()):
                entry.closing = True
                if not entry.users:
                    self._drop(key)
