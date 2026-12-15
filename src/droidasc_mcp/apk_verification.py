"""Explicit APK verification through the configured Android SDK apksig JAR."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .archive_checks import DEFAULT_ARCHIVE_RESPONSE_BYTES, file_identity
from .archive_errors import ArchiveError


def _open_sidecar(path):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        return os.open(path, flags)
    # Stop concurrent symlink swaps in any component of the already resolved path.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        return os.open(path.name, flags | os.O_NOFOLLOW, dir_fd=parent)
    finally:
        os.close(parent)


def _snapshot_sidecar(value, request, target):
    invalid = "v4_signature_path must name a readable .idsig file under allowed roots"
    try:
        path = Path(value).expanduser().resolve()
        roots = (Path(root) for root in request["v4_signature_roots"])
        if path.suffix.lower() != ".idsig" or not any(path.is_relative_to(r) for r in roots):
            raise ArchiveError("invalid_v4_signature_path", invalid)
        digest = hashlib.sha256()
        with os.fdopen(_open_sidecar(path), "rb") as source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode) or path.resolve(strict=True) != path:
                raise ArchiveError("invalid_v4_signature_path", invalid)
            if before.st_size > request["max_input_bytes"]:
                raise ArchiveError(
                    "v4_signature_size_limit", "v4 signature exceeds input size limit"
                )
            remaining = before.st_size
            with target.open("xb") as snapshot:
                while remaining and (block := source.read(min(remaining, 1024 * 1024))):
                    digest.update(block)
                    snapshot.write(block)
                    remaining -= len(block)
            try:
                with os.fdopen(_open_sidecar(path), "rb") as current:
                    identity = file_identity(before)
                    stable = (
                        not remaining
                        and not source.read(1)
                        and path.resolve(strict=True) == path
                        and all(
                            file_identity(os.fstat(stream.fileno())) == identity
                            for stream in (source, current)
                        )
                    )
            except (OSError, RuntimeError):
                stable = False
            if not stable:
                raise ArchiveError("input_changed", "v4 signature changed during snapshot")
        return {"sha256": digest.hexdigest(), "size_bytes": before.st_size}
    except ArchiveError:
        raise
    except (OSError, ValueError, RuntimeError) as exc:
        raise ArchiveError("invalid_v4_signature_path", invalid) from exc


def verify_apk(apk, request, *, min_sdk, max_sdk, v4_signature_path=None, workspace=None):
    if v4_signature_path is not None and (
        not isinstance(v4_signature_path, str)
        or not v4_signature_path
        or (max_sdk is not None and max_sdk < 30)
    ):
        raise ArchiveError("invalid_query", "Invalid path or Android API range for v4 verification")
    with tempfile.TemporaryDirectory(prefix="apksig-", dir=workspace) as temporary:
        directory = Path(temporary).resolve()
        sidecar = directory / "signature.idsig" if v4_signature_path is not None else None
        sidecar_input = _snapshot_sidecar(v4_signature_path, request, sidecar) if sidecar else None
        return _verify(apk, request, min_sdk, max_sdk, directory, sidecar, sidecar_input)


def _verify(apk, request, min_sdk, max_sdk, temporary, sidecar, sidecar_input):
    details = {
        "backend": "android_apksig",
        "min_sdk_override": min_sdk,
        "max_sdk_override": max_sdk,
    }

    def finish(status, *, v4_status="indeterminate", **fields):
        return {
            "cryptographic_verification": status,
            "apk_content_integrity": (
                "signing_protected_content_verified" if status == "verified" else "not_verified"
            ),
            "verification": {**details, "status": status, **fields},
            **({"v4_sidecar": v4_status} if sidecar else {}),
        }

    if sidecar:
        details["v4_signature"] = sidecar_input
    configured = request.get("apksigner_jar")
    if not configured:
        return finish("indeterminate", code="backend_unavailable")
    jar = Path(configured)
    java = request.get("java_executable") or shutil.which("java")
    if not java:
        return finish("indeterminate", code="backend_unavailable")
    try:
        with jar.open("rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode):
                return finish("indeterminate", code="backend_unavailable")
            original = file_identity(info)
            details["backend_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    except OSError:
        return finish("indeterminate", code="backend_unavailable")

    bridge = Path(__file__).with_name("ApkVerifierBridge.java")
    limit = min(
        request.get("max_output_bytes", DEFAULT_ARCHIVE_RESPONSE_BYTES),
        DEFAULT_ARCHIVE_RESPONSE_BYTES,
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "JDK_JAVA_OPTIONS",
            "JAVA_TOOL_OPTIONS",
            "_JAVA_OPTIONS",
        }
    }
    try:
        command = [
            java,
            "-Xmx512m",
            "-Xss512k",
            "-XX:+UseSerialGC",
            "-XX:CompressedClassSpaceSize=64m",
            "-XX:ReservedCodeCacheSize=64m",
            "-XX:-CreateCoredumpOnCrash",
            f"-XX:ErrorFile={os.devnull}",
            f"-Djava.io.tmpdir={temporary}",
            f"-Duser.home={temporary}",
            "--class-path",
            str(jar),
            str(bridge),
            str(apk),
            str(min_sdk) if min_sdk is not None else "",
            str(max_sdk) if max_sdk is not None else "",
        ]
        if sidecar:
            command.append(str(sidecar))
        # The existing archive supervisor owns this process and its JVM descendants.
        with subprocess.Popen(
            command,
            cwd=temporary,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            output = process.stdout.read(limit + 1)
            if len(output) > limit:
                process.kill()
                return finish("indeterminate", code="backend_output_limit")
            if process.wait() != 0:
                return finish("indeterminate", code="backend_failed")
        if file_identity(jar.stat()) != original:
            return finish("indeterminate", code="backend_changed")
        report = json.loads(output)
    except OSError:
        return finish("indeterminate", code="backend_unavailable")
    except (ValueError, UnicodeError):
        return finish("indeterminate", code="invalid_backend_result")
    if not isinstance(report, dict):
        return finish("indeterminate", code="invalid_backend_result")
    outcome = report.pop("outcome", None)
    if outcome in {"verified", "failed"}:
        if sidecar:
            schemes, issues = report.get("verified_schemes"), report.get("issue_codes")
            if (
                not isinstance(schemes, dict)
                or not isinstance(issues, list)
                or not all(isinstance(code, str) for code in issues)
            ):
                return finish("indeterminate", code="invalid_backend_result")
            if outcome == "verified":
                if schemes.get("v4") is not True:
                    return finish("indeterminate", code="v4_not_verified")
                return finish(outcome, v4_status="verified", **report)
            if any(code.startswith(("V4_SIG_", "V41_SIG_")) for code in issues):
                return finish(outcome, v4_status="failed", **report)
        return finish(outcome, **report)
    if outcome in {"unsupported_manifest_sdk", "apk_format_error", "backend_rejected_input"}:
        return finish("indeterminate", code=outcome)
    return finish("indeterminate", code="invalid_backend_result")
