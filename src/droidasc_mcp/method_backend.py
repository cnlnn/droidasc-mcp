"""Independent Smali and Vineflower backends in supervised workers."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from .worker_errors import DroidAscError


def java_command(settings, workspace, source="MethodBridge.java"):
    home = settings.smali_home
    java = settings.java_executable or shutil.which("java")
    if not home or not java:
        return {
            "status": "error",
            "code": "backend_unavailable",
            "message": "Configure DROIDASC_MCP_SMALI_HOME (standalone Smali) and a Java 17+ JDK",
        }
    jars = sorted((home / "lib").glob("*.jar"))
    if not jars:
        return {
            "status": "error",
            "code": "backend_unavailable",
            "message": "Smali home must contain standalone tools under lib/",
        }
    temporary = workspace / "jvm"
    temporary.mkdir()
    return [
        str(java),
        "-Xmx512m",
        "-Xss512k",
        "-XX:+UseSerialGC",
        "-XX:CompressedClassSpaceSize=64m",
        "-XX:ReservedCodeCacheSize=64m",
        "-XX:-CreateCoredumpOnCrash",
        f"-XX:ErrorFile={os.devnull}",
        f"-Djava.io.tmpdir={temporary}",
        f"-Duser.home={temporary}",
        "-Dfile.encoding=UTF-8",
        "--class-path",
        os.pathsep.join(map(str, jars)),
        str(Path(__file__).with_name(source)),
    ]


def query_methods(settings, bundle, entry, query, workspace=None):
    workspace = workspace or bundle.parent
    command = java_command(settings, workspace)
    if isinstance(command, dict):
        return command
    offset, limit = query["offset"], min(query["limit"], settings.max_page_size)
    command += [
        str(bundle),
        entry,
        query["class_name"],
        query["operation"],
        (
            query.get("field_descriptor")
            if query["operation"] == "find_field_refs"
            else query.get("method_descriptor")
        )
        or "",
        query.get("source_format", "auto"),
        str(min(offset, 2**31 - 1)),
        str(min(limit, 2**31 - 1)),
        query.get("field_access", "all"),
        str(bool(query.get("debug_info"))).lower(),
    ]
    return _execute_java(settings, command, workspace, offset, limit)


def query_discovery(settings, bundle, query, workspace):
    command = java_command(settings, workspace, "DiscoveryBridge.java")
    if isinstance(command, dict):
        return command
    offset, limit = query["offset"], min(query["limit"], settings.max_page_size)
    command += [
        str(bundle),
        query["operation"],
        query.get("kind") or "",
        query.get("value") or "",
        query.get("class_name") or "",
        str(min(offset, 2**63 - 1)),
        str(limit),
        str(query.get("case_sensitive", True)).lower(),
        query.get("member_match", "descriptor"),
        query.get("prefix") or "",
    ]
    return _execute_java(settings, command, workspace, offset, limit)


def query_structure(settings, bundle, query, workspace):
    command = java_command(settings, workspace, "StructureBridge.java")
    if isinstance(command, dict):
        return command
    offset, limit = query["offset"], min(query["limit"], settings.max_page_size)
    command += [
        str(bundle),
        query["operation"],
        query.get("class_name") or "",
        query.get("value") or "",
        str(min(offset, 2**63 - 1)),
        str(limit),
        str(query.get("case_sensitive", False)).lower(),
        query.get("method_descriptor") or "",
    ]
    return _execute_java(settings, command, workspace, offset, limit)


def render_class_smali(
    settings, bundle, entry, class_name, debug_info, workspace, *, output_path=None
):
    """Render one class from the selected DEX member to a bounded UTF-8 file."""
    command = java_command(settings, workspace)
    if isinstance(command, dict):
        return command, None
    output = workspace / "class.smali" if output_path is None else output_path
    command += [
        str(bundle),
        entry,
        class_name,
        "class_smali",
        "",
        "baksmali",
        "0",
        "1",
        "all",
        str(debug_info).lower(),
        str(output),
        str(settings.max_output_bytes),
    ]
    result = _execute_java(settings, command, workspace, 0, 1)
    result.pop("offset")
    result.pop("limit")
    if result["status"] != "ok":
        return result, None
    if (
        result.get("class_name") != class_name
        or result.get("format") != "smali"
        or result.get("debug_info") is not debug_info
    ):
        raise DroidAscError("Class Smali backend returned an invalid source identity")
    try:
        with output.open("rb") as stream:
            encoded = stream.read(settings.max_output_bytes + 1)
        if not encoded or len(encoded) > settings.max_output_bytes:
            raise DroidAscError("Class Smali backend returned an invalid source size")
        return result, encoded.decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise DroidAscError("Class Smali backend returned an invalid UTF-8 source file") from exc


def render_jvm_source(settings, data, workspace):
    if workspace is None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(prefix="droidasc-jvm-source-") as root:
            return render_jvm_source(settings, data, Path(root))
    jar = settings.vineflower_jar
    java = settings.java_executable or shutil.which("java")
    if not java or not jar or not jar.is_file():
        return {
            "status": "error",
            "code": "backend_unavailable",
            "message": "Configure DROIDASC_MCP_VINEFLOWER_JAR and a Java runtime",
        }, None
    # Never use archive-controlled class names as paths or load the caller's classpath.
    (workspace / "selected.class").write_bytes(data)
    command = [
        str(java),
        "-Xmx256m",
        "-XX:+UseSerialGC",
        "-XX:CompressedClassSpaceSize=64m",
        "-XX:ReservedCodeCacheSize=64m",
        "-XX:-CreateCoredumpOnCrash",
        "-XX:-UsePerfData",
        "-Djava.io.tmpdir=.",
        "-Duser.home=.",
        "-Dfile.encoding=UTF-8",
        "-Dstdout.encoding=UTF-8",
        "-Dsun.stdout.encoding=UTF-8",
        "-jar",
        str(jar),
        "--thread-count=1",
        "--include-runtime=0",
        "--log-level=error",
        "selected.class",
    ]
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot") if k in os.environ}
    with subprocess.Popen(
        command,
        cwd=workspace,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    ) as process:
        output = process.stdout.read(settings.max_output_bytes + 1)
        if len(output) > settings.max_output_bytes:
            process.kill()
            raise DroidAscError("Decompiled JVM source exceeds configured output limit")
        if process.wait():
            raise DroidAscError("Vineflower failed to render the selected JVM class")
    header, _, source = output.partition(b"\n")
    if (
        not header.startswith(b"==== ")
        or not header.rstrip().endswith(b".java ====")
        or not source.strip()
        or any(line.startswith(b"ERROR:") for line in source.splitlines())
    ):
        raise DroidAscError("Invalid Vineflower source response")
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DroidAscError("Invalid UTF-8 in Vineflower source") from exc
    return {"status": "ok", "backend": "vineflower"}, source


def _execute_java(settings, command, workspace, offset, limit):
    # The caller's supervisor owns this descendant, including cancellation and Job limits.
    try:
        process = subprocess.Popen(
            command, cwd=workspace, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE
        )
    except OSError as exc:
        raise DroidAscError("Could not start configured Java executable") from exc
    with process:
        output = process.stdout.read(settings.max_output_bytes + 1)
        if len(output) > settings.max_output_bytes:
            process.kill()
            raise DroidAscError("Method backend output exceeds configured stream limit")
        if process.wait() != 0:
            raise DroidAscError(
                "Configured Java bridge failed; check its libraries and JDK version"
            )
    try:
        result = json.loads(output)
    except (ValueError, UnicodeError) as exc:
        raise DroidAscError("Method backend returned invalid JSON") from exc
    if not isinstance(result, dict) or "status" not in result:
        raise DroidAscError("Method backend returned an invalid result")
    result.update(offset=offset, limit=limit)
    if "total" in result:
        result["has_more"] = offset + limit < result["total"]
        result["truncated"] = result["has_more"]
        result["next_offset"] = offset + limit if result["has_more"] else None
    return result
