"""Capability routing and budgeted DEX snapshots from Android/JAR containers."""

from __future__ import annotations

import io
import os
import re
import stat
import zipfile
from contextlib import ExitStack, closing, contextmanager

from .archive_checks import MAX_ENTRIES, safe_name
from .archive_errors import ArchiveError
from .archive_worker import _digest, _entries, _identity, _read_nested_jar, page
from .container_policy import is_dex_member, validate_embedded_dex_scope
from .container_policy import module_selection as module_selection
from .container_policy import validate_budget as validate_budget

AAB_METADATA_DIRECTORY = "BUNDLE-METADATA"
_ZIP_RECORD = re.compile(rb"PK(?:\x01\x02|\x03\x04|\x05[\x05\x06]|\x06[\x06-\x08]|\x07\x08)")


def split_name(path):
    if not isinstance(path, str):
        raise ArchiveError("invalid_split", "Split path must identify a nested APK")
    name = safe_name(path)
    if not name.lower().endswith(".apk"):
        raise ArchiveError("invalid_split", "Split path must identify a nested APK")
    return name


def nested_apk_entry(entries, name, maximum):
    info = entries.get(name)
    if info is None or info.is_dir():
        raise ArchiveError("split_not_found", "Nested APK was not found at the selected path")
    if info.flag_bits & 1:
        raise ArchiveError("encrypted_entry", "Nested APK entry is encrypted")
    if not 0 < info.file_size <= maximum:
        raise ArchiveError("input_limit", "Nested APK is empty or exceeds the input byte limit")
    return info


def dex_member_name(path):
    if not isinstance(path, str) or not is_dex_member(path):
        raise ArchiveError("invalid_dex_entry", "Select one exact DEX entry path")
    return safe_name(path)


@contextmanager
def exact_dex_member(archive, entries, kind, name, module, maximum, budget):
    if kind == "aab":
        owner = aab_module(name, navigation=True)
        if owner not in selected_modules(entries, module):
            raise ArchiveError("dex_entry_not_found", "DEX entry is outside the selected modules")

    reader, info = archive, entries.get(name)
    with ExitStack() as nested:
        if kind == "aar" and name.startswith("classes.jar!/"):
            jar = entries.get("classes.jar")
            if jar is not None and not jar.is_dir():
                from .preparation_zip import PreparationZipFile

                raw = _read_nested_jar(archive, jar, budget)
                budget -= len(raw)
                inner = nested.enter_context(PreparationZipFile(io.BytesIO(raw)))
                if len(entries) + len(inner.inventory) > MAX_ENTRIES:
                    raise ArchiveError("entry_limit", "Combined archive inventory exceeds budget")
                member = inner.inventory.get(name.removeprefix("classes.jar!/"))
                if member is not None:
                    if info is not None:
                        raise ArchiveError("ambiguous_entry", "Nested DEX provenance path collides")
                    reader, info = inner, member
        if info is None or info.is_dir():
            raise ArchiveError("dex_entry_not_found", "DEX entry was not found at that exact path")
        if info.flag_bits & 1:
            raise ArchiveError("encrypted_entry", "DEX entry is encrypted")
        if not 0 < info.file_size <= min(maximum, budget):
            raise ArchiveError("input_limit", "DEX entry is empty or exceeds the byte budget")
        yield reader, info


@contextmanager
def stable_archive(path, maximum, *, preparation=False, expected_sha256=None):
    with path.open("rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ArchiveError("input_changed", "Container is no longer a regular file")
        if before.st_size > maximum:
            raise ArchiveError("input_limit", "Container exceeds the input byte budget")
        # Private artifact handles already bind the complete snapshot hash. Reuse
        # it as the expected identity, then verify every byte before publication.
        digest = _digest(handle) if expected_sha256 is None else expected_sha256
        complete = False
        try:
            from .preparation_zip import PreparationZipFile

            archive_type = PreparationZipFile if preparation else zipfile.ZipFile
            with archive_type(handle) as archive:
                entries = archive.inventory if preparation else _entries(archive)
                yield archive, entries, digest
            complete = True
        finally:
            if complete or expected_sha256 is not None:
                with path.open("rb") as current:
                    if (
                        _identity(before) != _identity(os.fstat(handle.fileno()))
                        or _identity(before) != _identity(os.fstat(current.fileno()))
                        or digest != _digest(handle)
                    ):
                        raise ArchiveError(
                            "input_changed", "Container changed during analysis; retry"
                        )
                    # Reopen after hashing: Windows path-stat timestamps can differ from fstat.
                    with path.open("rb") as final:
                        if any(
                            _identity(before) != _identity(os.fstat(stream.fileno()))
                            for stream in (handle, current, final)
                        ):
                            raise ArchiveError(
                                "input_changed", "Container changed during analysis; retry"
                            )


def aab_module(name, *, navigation=False):
    module, separator, relative = name.partition("/")
    if (
        separator
        and module != AAB_METADATA_DIRECTORY
        and re.fullmatch(r"[A-Za-z0-9_.-]+", module)
        and (
            relative == "manifest/AndroidManifest.xml"
            or relative == "resources.pb"
            or relative.startswith(("dex/", "res/", "lib/", "assets/"))
            or (navigation and (relative == "native.pb" or relative.startswith("root/")))
        )
    ):
        return module
    return None


def available_modules(entries):
    return sorted({module for name in entries if (module := aab_module(name)) is not None})


def selected_modules(entries, module, *, require_present=False):
    module = module_selection("aab", module)
    if module == "*":
        chosen = available_modules(entries)
        if len(chosen) > 100:
            raise ArchiveError("module_limit", "Select at most 100 modules")
        if require_present and not chosen:
            raise ArchiveError("module_not_found", "The AAB has no selectable modules")
        return chosen
    if isinstance(module, list):
        if set(module) - set(available_modules(entries)):
            raise ArchiveError("module_not_found", "An explicitly selected AAB module is absent")
        return module
    chosen = module or "base"
    if require_present and chosen not in available_modules(entries):
        raise ArchiveError("module_not_found", "The selected AAB module is absent")
    return [chosen]


def single_selected_module(entries, selection, requested, *, subject):
    chosen = selected_modules(entries, selection)
    if requested is not None:
        if not isinstance(requested, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", requested):
            raise ArchiveError("invalid_query", f"{subject} requires one exact module name")
        if requested not in chosen:
            raise ArchiveError(
                "module_not_selected", f"{subject} module is outside the selected modules"
            )
        return requested
    if len(chosen) != 1:
        raise ArchiveError("ambiguous_module", f"Select one module for this {subject.lower()} read")
    return chosen[0]


def select(entries, kind, module, *, include_embedded_dex=False):
    module = module_selection(kind, module)
    validate_embedded_dex_scope(kind, include_embedded_dex)
    if kind == "aab":
        chosen = set(selected_modules(entries, module, require_present=include_embedded_dex))
        if include_embedded_dex:
            return sorted(
                name
                for name, info in entries.items()
                if is_dex_member(name)
                and not info.is_dir()
                and aab_module(name, navigation=True) in chosen
            )
        return sorted(
            name
            for name in entries
            if name.partition("/")[0] in chosen
            and name.partition("/")[2].startswith("dex/")
            and is_dex_member(name)
            and not entries[name].is_dir()
        )
    return sorted(name for name in entries if is_dex_member(name) and not entries[name].is_dir())


def jvm_member_name(path):
    return "L" + path.rsplit("!/", 1)[-1][:-6] + ";"


def matches_class_name(name, needle, prefix, case_sensitive, *, prefix_case_sensitive=True):
    if prefix and not (name if prefix_case_sensitive else name.lower()).startswith(prefix):
        return False
    if not needle:
        return True
    if needle in (name if case_sensitive else name.lower()):
        return True
    dotted = name[1:-1].replace("/", ".")
    return needle in (dotted if case_sensitive else dotted.lower())


def jvm_release_rows(rows, active, archive, kind):
    from .jvm_release import declared_class_variant, declares_multi_release

    declarations = {}
    for row in rows:
        if row["kind"] == "jvm_class":
            origin, info = active[row["path"]]
            if origin is not archive or kind == "jar":
                variant = declared_class_variant(info.filename)
                if variant is not None:
                    if origin not in declarations:
                        declarations[origin] = declares_multi_release(origin)
                    if declarations[origin]:
                        name, release = variant
                        yield {**row, "class_name": name, "jvm_release": release}
                        continue
        yield row


def capabilities(
    archive,
    entries,
    kind,
    module,
    budget,
    *,
    preparation=False,
    retain_nested=(),
    include_embedded_dex=False,
):
    selected = select(entries, kind, module, include_embedded_dex=include_embedded_dex)
    active = {
        name: (archive, entries[name])
        for name in entries
        if name.lower().endswith((".dex", ".class"))
    }
    nested = ExitStack()
    nested_cost = 0
    nested_names = set()
    try:
        for jar_name in sorted(name for name in entries if name.lower().endswith(".jar")):
            info = entries[jar_name]
            if info.is_dir():
                continue
            raw = _read_nested_jar(archive, info, budget - nested_cost)
            nested_cost += len(raw)
            from .preparation_zip import PreparationZipFile

            inner_stream = io.BytesIO(raw)
            try:
                if preparation and retain_nested:
                    inner = PreparationZipFile(inner_stream, retain_entries=retain_nested)
                else:
                    archive_type = PreparationZipFile if preparation else zipfile.ZipFile
                    inner = archive_type(inner_stream)
            except zipfile.BadZipFile:
                # An APK asset named .jar is not necessarily a ZIP. Its bytes have
                # already been read with CRC and counted against the expansion budget.
                if kind == "apk" and not _ZIP_RECORD.search(raw):
                    continue
                raise
            nested.enter_context(inner)
            inner_entries = inner.inventory if preparation else _entries(inner)
            prefix = jar_name + "!/"
            names = {prefix + name for name in inner_entries}
            if any(name in entries or name in nested_names for name in names):
                raise ArchiveError(
                    "ambiguous_entry", "Nested provenance collides with an entry name"
                )
            if kind == "aar" and jar_name == "classes.jar":
                selected += [prefix + name for name in select(inner_entries, "jar", None)]
            nested_names.update(names)
            active.update(
                {
                    prefix + name: (inner, inner_entries[name])
                    for name in inner_entries
                    if name.lower().endswith((".dex", ".class"))
                }
            )
            if len(entries) + len(nested_names) > MAX_ENTRIES:
                raise ArchiveError("entry_limit", "Combined archive inventory exceeds entry budget")
    except BaseException:
        nested.close()
        raise
    selected.sort()
    classes = sorted(
        name for name in active if name.lower().endswith(".class") and not active[name][1].is_dir()
    )
    splits = sorted(name for name in entries if name.lower().endswith(".apk"))
    modules = available_modules(entries) if kind == "aab" else []
    chosen = selected_modules(entries, module) if kind == "aab" else []
    coverage = "selected_direct_dex_only"
    if kind == "aab":
        scope = "selected_aab_module" if len(chosen) == 1 else "selected_aab_modules"
        coverage = f"{scope}_{'including_embedded_dex' if include_embedded_dex else 'direct_dex'}"
    metadata = {
        "artifact_kind": kind,
        "selected_module": chosen[0] if len(chosen) == 1 else None,
        **({"selected_modules": chosen} if kind == "aab" else {}),
        "modules": modules,
        "dex_entries": selected,
        "jvm_class_count": len(classes),
        "nested_apk_count": len(splits),
        "dex_analysis": bool(selected),
        "jvm_decompilation": False,
        "split_reconstruction": False,
        "coverage": coverage,
    }
    rows = (
        [
            {
                "kind": "dex",
                "path": name,
                "size_bytes": active[name][1].file_size,
                **({"module": name.partition("/")[0]} if kind == "aab" else {}),
            }
            for name in selected
        ]
        + [
            {
                "kind": "jvm_class",
                "path": name,
                "size_bytes": active[name][1].file_size,
                "class_name": jvm_member_name(name),
            }
            for name in classes
        ]
        + [
            {"kind": "nested_apk", "path": name, "size_bytes": entries[name].file_size}
            for name in splits
        ]
    )
    return (
        metadata,
        sorted(rows, key=lambda row: row["path"]),
        nested,
        active,
        selected,
        nested_cost,
    )


def inspect(archive, entries, kind, query):
    budget = query.get("max_uncompressed_bytes", 128 * 1024**2)
    if type(budget) is not int or not 1 <= budget <= 2 * 1024**3:
        raise ArchiveError("invalid_query", "Expansion budget must be within 1 byte and 2 GiB")
    if type(query.get("include_summary", False)) is not bool:
        raise ArchiveError("invalid_query", "include_summary must be a boolean")
    metadata, rows, nested, active, _, used = capabilities(
        archive,
        entries,
        kind,
        query.get("module"),
        budget,
        include_embedded_dex=query.get("include_embedded_dex", False),
    )
    try:
        inventory = rows
        if query.get("class_query") is not None or query.get("class_prefix") is not None:
            needle = query.get("class_query") or ""
            case_sensitive = query.get("class_case_sensitive", False)
            if not case_sensitive:
                needle = needle.lower()
            prefix = query.get("class_prefix") or ""
            prefix_case_sensitive = query.get("class_prefix_case_sensitive", True)
            if not prefix_case_sensitive:
                prefix = prefix.lower()

            def matches(name):
                return matches_class_name(
                    name,
                    needle,
                    prefix,
                    case_sensitive,
                    prefix_case_sensitive=prefix_case_sensitive,
                )

            inventory = [
                row
                for row in jvm_release_rows(rows, active, archive, kind)
                if row["kind"] == "jvm_class"
                and (
                    matches(row["class_name"])
                    or ("jvm_release" in row and matches(jvm_member_name(row["path"])))
                )
            ]
        result = {
            "status": "ok",
            **metadata,
            **page(inventory, query.get("offset", 0), query.get("limit", 100)),
        }
        if query.get("include_summary", False):
            from .artifact_summary import summarize

            result["summary"] = summarize(
                archive, entries, kind, metadata.get("selected_modules", []), budget - used
            )
        if query.get("compare_to"):
            from pathlib import Path

            with stable_archive(Path(query["compare_to"]), query["max_input_bytes"]) as (
                other,
                other_entries,
                digest,
            ):
                other_metadata, other_rows, other_nested, _, _, _ = capabilities(
                    other,
                    other_entries,
                    Path(query["compare_to"]).suffix.lower()[1:],
                    query.get("module"),
                    budget,
                )
                try:
                    old = {row["class_name"] for row in rows if row["kind"] == "jvm_class"}
                    new = {row["class_name"] for row in other_rows if row["kind"] == "jvm_class"}
                    differences = sorted(
                        [{"class_name": name, "change": "added"} for name in new - old]
                        + [{"class_name": name, "change": "removed"} for name in old - new],
                        key=lambda row: row["class_name"],
                    )
                    result.update(
                        comparison="jvm_class_identities_only",
                        behavior_comparison="not_performed",
                        new_artifact_sha256=digest,
                        new_artifact_path=query["compare_to"],
                        counts={
                            "added": len(new - old),
                            "removed": len(old - new),
                            "common": len(old & new),
                        },
                        dex_comparison_required=metadata["dex_analysis"]
                        or other_metadata["dex_analysis"],
                        **page(differences, query.get("offset", 0), query.get("limit", 100)),
                    )
                finally:
                    other_nested.close()
        return result
    finally:
        if nested is not None:
            nested.close()


@contextmanager
def selected_dex(
    settings,
    path,
    budget,
    module,
    *,
    expected_sha256=None,
    expected_selected_bytes=None,
    include_embedded_dex=False,
):
    kind = path.suffix.lower()[1:]
    with stable_archive(
        path, settings.max_apk_bytes, preparation=True, expected_sha256=expected_sha256
    ) as (
        archive,
        entries,
        digest,
    ):
        metadata, _, nested, active, selected, used = capabilities(
            archive,
            entries,
            kind,
            module,
            budget,
            preparation=True,
            include_embedded_dex=include_embedded_dex,
        )
        try:
            if not selected:
                raise ArchiveError(
                    "no_analyzable_dex",
                    "Container has no selected DEX; inspect artifact capabilities"
                    if include_embedded_dex
                    else "Container has no selected direct DEX; inspect artifact capabilities",
                )
            selected_bytes = sum(active[name][1].file_size for name in selected)
            if expected_selected_bytes is not None and selected_bytes != expected_selected_bytes:
                raise ArchiveError("input_changed", "Selected DEX sizes changed during preparation")
            if used + selected_bytes > budget:
                raise ArchiveError(
                    "container_limit", "Nested and DEX bytes exceed expansion budget"
                )

            for name in selected:
                _, info = active[name]
                if info.flag_bits & 1 or info.is_dir():
                    raise ArchiveError(
                        "invalid_entry", "DEX entry must be an unencrypted regular file"
                    )
            metadata = {**metadata, "artifact_path": str(path), "artifact_sha256": digest}
            # Full names already passed safety, duplicate, nested-collision and
            # inventory-limit checks. Member readers only need retained ZipInfos;
            # release resource names before DEX buffers/class directories grow.
            entries.clear()
            yield ((active[name][0], active[name][1], name) for name in selected), metadata
        finally:
            if nested is not None:
                nested.close()


@contextmanager
def selected_split_dex(
    settings,
    path,
    budget,
    split_paths,
    *,
    expected_sha256,
    expected_selected_bytes=None,
    verify_members=True,
):
    if path.suffix.lower() not in {".apks", ".xapk"}:
        raise ArchiveError("split_not_applicable", "Select APKs from an APKS or XAPK handle")
    if not isinstance(split_paths, list) or not split_paths:
        raise ArchiveError("invalid_split", "Select one or more explicit APK paths")
    names = sorted(split_name(item) for item in split_paths)
    if len(set(names)) != len(names):
        raise ArchiveError("invalid_split", "Select each APK path once")
    with stable_archive(path, settings.max_apk_bytes, expected_sha256=expected_sha256) as (
        archive,
        entries,
        digest,
    ):
        combined_names = set()
        apks = [(name, nested_apk_entry(entries, name, settings.max_apk_bytes)) for name in names]
        expanded = sum(info.file_size for _, info in apks)
        if expanded > budget:
            raise ArchiveError("container_limit", "Nested APKs exceed the expansion budget")
        metadata = {
            "artifact_kind": path.suffix.lower()[1:],
            "artifact_path": str(path),
            "artifact_sha256": digest,
            "selected_splits": names,
            "dex_entries": [],
            "coverage": "selected_split_apks_direct_dex",
            "split_reconstruction": False,
        }

        # Stream one split inventory at a time instead of pinning every ZIP reader.
        def inputs():
            from .preparation_zip import PreparationZipFile

            selected_bytes = 0
            for name, info in apks:
                with archive.open(info) as stream:
                    # Seeking to the inner ZIP directory can bypass the outer member's CRC.
                    split_digest = _digest(stream) if verify_members else None
                    with PreparationZipFile(stream) as child:
                        members = child.inventory
                        selected = select(members, "apk", None)
                        members.clear()
                        for member in selected:
                            dex = child.getinfo(member)
                            if dex.flag_bits & 1:
                                raise ArchiveError("invalid_entry", "DEX entry must be unencrypted")
                            composed = f"{name}!/{member}"
                            if composed in combined_names:
                                raise ArchiveError(
                                    "ambiguous_entry", "Nested DEX provenance paths collide"
                                )
                            if len(combined_names) >= MAX_ENTRIES:
                                raise ArchiveError(
                                    "dex_count_limit", "Too many selected DEX entries"
                                )
                            combined_names.add(composed)
                            selected_bytes += dex.file_size
                            if expanded + selected_bytes > budget:
                                raise ArchiveError(
                                    "container_limit", "Nested APKs and DEX exceed expansion budget"
                                )
                            if (
                                expected_selected_bytes is not None
                                and selected_bytes > expected_selected_bytes
                            ):
                                raise ArchiveError(
                                    "input_changed", "Selected DEX sizes changed during preparation"
                                )
                            yield child, dex, (name, member, split_digest)
            if expected_selected_bytes is not None and selected_bytes != expected_selected_bytes:
                raise ArchiveError("input_changed", "Selected DEX sizes changed during preparation")
            if not combined_names:
                raise ArchiveError("no_analyzable_dex", "The selected APKs contain no direct DEX")
            metadata["dex_entries"] = sorted(combined_names)

        with closing(inputs()) as stream:
            yield stream, metadata


@contextmanager
def snapshot_stream(settings, path, root, budget, module):
    from concurrent.futures import ThreadPoolExecutor

    with selected_dex(settings, path, budget, module) as (inputs, metadata):

        def extract(item):
            index, (reader, info, name) = item
            target = root / f"import-{index}.dex"
            copied = 0
            with reader.open(info) as source, target.open("wb") as output:
                while block := source.read(min(256 * 1024, info.file_size - copied + 1)):
                    copied += len(block)
                    if copied > info.file_size:
                        raise ArchiveError("container_limit", "Expanded bytes exceed declared size")
                    output.write(block)
            if copied != info.file_size:
                raise ArchiveError("invalid_entry", "DEX entry size differs from its declaration")
            return target, name

        with ThreadPoolExecutor(max_workers=2) as workers:
            yield workers.map(extract, enumerate(inputs)), metadata


def snapshot(settings, path, root, budget, module):
    with snapshot_stream(settings, path, root, budget, module) as (stream, metadata):
        snapshots = list(stream)
    return (
        [target for target, _ in snapshots],
        [name for _, name in snapshots],
        metadata,
    )


@contextmanager
def prefetched(source, chunk_size=256 * 1024):
    """Overlap bounded ZIP decompression with hashing/copying, without raw files."""
    from queue import Full, Queue
    from threading import Event, Thread

    pending = Queue(maxsize=1)
    stopped = Event()

    def send(value):
        while not stopped.is_set():
            try:
                pending.put(value, timeout=0.05)
                return True
            except Full:
                continue
        return False

    def produce():
        try:
            while block := source.read(chunk_size):
                if not send(block):
                    return
            send(None)
        except BaseException as exc:
            send(exc)

    class Reader:
        name = source.name

        def __init__(self):
            self.block, self.position, self.finished = b"", 0, False

        def read(self, count):
            if not 0 < count <= 256 * 1024:
                raise ValueError("Prefetched reads must be positive and at most 256 KiB")
            if self.position == len(self.block):
                if self.finished:
                    return b""
                block = pending.get()
                if isinstance(block, BaseException):
                    raise block
                if block is None:
                    self.finished = True
                    return b""
                self.block, self.position = block, 0
            start = self.position
            self.position = min(start + count, len(self.block))
            # Short reads are legal: do not concatenate adjacent owned blocks just
            # to fill the request, or duplicate complete chunks on every transfer.
            return self.block[start : self.position]

    worker = Thread(target=produce, name="droidasc-dex-prefetch")
    worker.start()
    try:
        yield Reader()
    finally:
        stopped.set()
        worker.join()


@contextmanager
def prefetched_entries(inputs, *, look_ahead=True):
    from collections import deque

    pending = deque()
    inputs = iter(inputs)

    def advance():
        item = next(inputs, None)
        if item is None:
            return
        reader, info, name = item
        lifetime = ExitStack()
        try:
            source = lifetime.enter_context(reader.open(info))
            stream = lifetime.enter_context(prefetched(source, chunk_size=64 * 1024))
        except BaseException:
            lifetime.close()
            raise
        pending.append((stream, info, name, lifetime))

    def consume():
        while pending:
            stream, info, name, lifetime = pending[0]
            yield stream, info, name
            lifetime.close()
            pending.popleft()
            advance()

    try:
        advance()
        if look_ahead:
            advance()
        yield consume()
    finally:
        for _, _, _, lifetime in pending:
            lifetime.close()
