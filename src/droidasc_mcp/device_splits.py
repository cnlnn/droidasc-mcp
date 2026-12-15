"""Device-targeted APKS selection without mounting or extracting nested APKs."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .archive_checks import DEFAULT_ARCHIVE_RESPONSE_BYTES, file_digest, file_identity
from .archive_errors import ArchiveError
from .containers import nested_apk_entry, split_name

_MATCH_ERRORS = {
    "invalid_device_spec": "Provide a complete bundletool device specification JSON object",
    "invalid_apks_toc": "Invalid APKS table of contents or noncanonical APK path",
    "invalid_split_modules": "The requested modules are not valid for this device or APKS set",
    "split_selection_failed": "Bundletool could not match this table of contents and device",
}


def _stage_toc(archive, entry, directory, maximum):
    if entry.is_dir() or entry.flag_bits & 1 or not entry.file_size:
        raise ArchiveError("invalid_apks_toc", "APKS table of contents is not a readable file")
    if entry.file_size > maximum:
        raise ArchiveError("container_limit", "APKS table of contents exceeds expansion budget")
    total, digest = 0, hashlib.sha256()
    with archive.open(entry) as source, (directory / entry.filename).open("xb") as target:
        while block := source.read(256 * 1024):
            total += len(block)
            if total > entry.file_size:
                raise ArchiveError("invalid_apks_toc", "APKS table of contents size changed")
            digest.update(block)
            target.write(block)
    if total != entry.file_size:
        raise ArchiveError("invalid_apks_toc", "APKS table of contents is incomplete")
    return digest.hexdigest()


def _match(request, jar, java, root, toc_directory, spec_path, modules):
    bridge = Path(__file__).with_name("DeviceSplitsBridge.java")
    command = [
        java,
        "-Xmx512m",
        "-Xss512k",
        "-XX:+UseSerialGC",
        "-XX:CompressedClassSpaceSize=64m",
        "-XX:ReservedCodeCacheSize=64m",
        "-XX:-CreateCoredumpOnCrash",
        f"-XX:ErrorFile={os.devnull}",
        f"-Djava.io.tmpdir={root}",
        f"-Duser.home={root}",
        "--class-path",
        str(jar),
        str(bridge),
        str(toc_directory),
        str(spec_path),
        *(modules or []),
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS"}
    }
    limit = min(request["max_output_bytes"], DEFAULT_ARCHIVE_RESPONSE_BYTES)
    # The archive worker's process group owns the JVM and handles timeout and cancellation.
    with subprocess.Popen(
        command,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        output = process.stdout.read(limit + 1)
        if len(output) > limit:
            process.kill()
            raise ArchiveError("response_limit", "Bundletool selection exceeds response budget")
        if process.wait() != 0:
            raise ArchiveError("bundletool_failed", "Could not run the configured bundletool JDK")
    try:
        result = json.loads(output)
    except ValueError as exc:
        raise ArchiveError("invalid_backend_result", "Invalid bundletool selection output") from exc
    if not isinstance(result, dict) or not isinstance(outcome := result.get("outcome"), str):
        raise ArchiveError("invalid_backend_result", "Invalid bundletool selection output")
    if outcome in _MATCH_ERRORS:
        raise ArchiveError(outcome, _MATCH_ERRORS[outcome])
    if outcome == "no_compatible_splits":
        return None
    paths = result.get("paths")
    if outcome != "matched" or not isinstance(paths, list) or not paths:
        raise ArchiveError("invalid_backend_result", "Missing compatible APK paths")
    normalized = [split_name(path) for path in paths]
    if len(set(normalized)) != len(normalized):
        raise ArchiveError("invalid_apks_toc", "The matched APKS paths are not unique")
    return normalized


def select_device_splits(archive, entries, request, workspace):
    query = request["query"]
    spec, modules = query.get("device_spec"), query.get("modules")
    if not isinstance(spec, dict) or not spec:
        raise ArchiveError("invalid_device_spec", _MATCH_ERRORS["invalid_device_spec"])
    if modules is not None and (
        not isinstance(modules, list)
        or not modules
        or any(not isinstance(item, str) or not item or "\x00" in item for item in modules)
        or len(set(modules)) != len(modules)
        or ("_ALL_" in modules and len(modules) != 1)
    ):
        raise ArchiveError("invalid_split_modules", "Use distinct exact module names or _ALL_")
    try:
        spec_json = json.dumps(
            spec, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("ascii")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ArchiveError("invalid_device_spec", _MATCH_ERRORS["invalid_device_spec"]) from exc
    toc = entries.get("toc.pb")
    if "toc.json" in entries:
        if toc is not None:
            raise ArchiveError("invalid_apks_toc", "APKS contains both binary and JSON TOCs")
        return {"status": "not_applicable", "code": "apks_toc_format_unsupported"}
    if toc is None:
        return {"status": "not_applicable", "code": "apks_toc_missing"}
    jar_value = request.get("bundletool_jar")
    java = request.get("java_executable") or shutil.which("java")
    if not jar_value or not java:
        raise ArchiveError("backend_unavailable", "Configure bundletool 1.18.3 and JDK 17+")
    jar = Path(jar_value)
    try:
        if not stat.S_ISREG(jar.stat().st_mode):
            raise OSError("Not a regular JAR")
        with jar.open("rb") as backend:
            original = file_identity(os.fstat(backend.fileno()))
            backend_hash = file_digest(backend)
    except OSError as exc:
        raise ArchiveError(
            "backend_unavailable", "Cannot read the configured bundletool JAR"
        ) from exc
    budget = query.get("apks_toc_budget")
    if type(budget) is not int or not 1 <= budget <= request["max_input_bytes"]:
        raise ArchiveError("invalid_query", "Invalid APKS table of contents expansion budget")
    with tempfile.TemporaryDirectory(prefix="bundletool-", dir=workspace) as temporary:
        root = Path(temporary).resolve()
        toc_directory = root / "archive"
        toc_directory.mkdir()
        toc_sha256 = _stage_toc(archive, toc, toc_directory, budget)
        spec_file = root / "device.json"
        spec_file.write_bytes(spec_json)
        try:
            paths = _match(request, jar, java, root, toc_directory, spec_file, modules)
            if file_identity(jar.stat()) != original:
                raise ArchiveError(
                    "backend_changed", "Configured bundletool changed during matching"
                )
        except OSError as exc:
            raise ArchiveError(
                "backend_unavailable", "Cannot run the configured bundletool JDK"
            ) from exc
    meta = {
        "backend": "android_bundletool",
        "backend_sha256": backend_hash,
        "toc_entry": toc.filename,
        "toc_sha256": toc_sha256,
        "device_spec_sha256": hashlib.sha256(spec_json).hexdigest(),
        "selection_scope": "declared_device_targeting",
        "requested_modules": modules,
    }
    if paths is None:
        return {"status": "not_applicable", "code": "no_compatible_splits", **meta}
    for path in paths:
        nested_apk_entry(entries, path, request["max_input_bytes"])
    return {"status": "ok", "paths": paths, "selected_count": len(paths), **meta}
