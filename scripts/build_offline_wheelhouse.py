"""Bundle the pinned engine and a resolver-ready adapter variant for offline pip."""

import argparse
import base64
import copy
import csv
import hashlib
import io
import json
import os
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name, parse_wheel_filename
from verify_dist import distribution_identity, extract_sdist

ENGINE_VERSION = "0.1.2.post3+sourcefixes.4"
ENGINE_REVISION = "3076ba5d3bdfb6d987395f4d0a190716556160f2"
ENGINE_SOURCE = "third_party/droidasc_sourcefixes"
ENGINE_DIRECT = (
    "droidasc @ git+https://github.com/cnlnn/droidasc-mcp.git"
    f"@{ENGINE_REVISION}#subdirectory={ENGINE_SOURCE}"
)
ENGINE_REQUIREMENT = f"droidasc=={ENGINE_VERSION}"
BUILD_TAG = "1offline"
CONSTRAINTS = "constraints.txt"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(256 * 1024):
            digest.update(block)
    return digest.hexdigest()


def record_row(name, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
    return [name, "sha256=" + digest, str(len(data))]


def read_headers(data):
    return BytesParser().parsebytes(data, headersonly=True)


def wheel_metadata(archive, wheel):
    name, version, build, tags = parse_wheel_filename(wheel.name)
    dist = "-".join(wheel.name.split("-", 2)[:2]) + ".dist-info/"
    names = archive.namelist()
    if len(set(names)) != len(names) or [
        item for item in names if item.count("/") == 1 and item.endswith(".dist-info/METADATA")
    ] != [dist + "METADATA"]:
        raise ValueError(f"Unexpected wheel layout: {wheel.name}")
    metadata = read_headers(archive.read(dist + "METADATA"))
    if canonicalize_name(metadata.get("Name", "")) != name or metadata.get("Version") != str(
        version
    ):
        raise ValueError(f"Wheel metadata disagrees with filename: {wheel.name}")
    return dist, metadata, name, build, tags


def verify_record(archive, dist):
    names = archive.namelist()
    if any(dist + suffix in names for suffix in ("RECORD.jws", "RECORD.p7s")):
        raise ValueError("Signed wheels are not supported by this builder")
    record = dist + "RECORD"
    rows = list(csv.reader(io.StringIO(archive.read(record).decode("utf-8"))))
    expected = [
        [record, "", ""] if name == record else record_row(name, archive.read(name))
        for name in names
    ]
    if sorted(rows) != sorted(expected):
        raise ValueError("Wheel RECORD does not match its member bytes")
    return rows


def no_direct_urls(metadata, wheel):
    for item in metadata.get_all("Requires-Dist", []):
        if Requirement(item).url is not None:
            raise ValueError(
                f"Direct dependency is not offline resolver-safe: {wheel.name}: {item}"
            )


def verify_engine(engine, manifest):
    with zipfile.ZipFile(engine) as archive:
        dist, metadata, name, build, tags = wheel_metadata(archive, engine)
        if (
            name != "droidasc"
            or metadata["Version"] != ENGINE_VERSION
            or manifest["version"] != ENGINE_VERSION
            or build
            or {str(tag) for tag in tags} != {"py3-none-any"}
        ):
            raise ValueError("Expected the exact sourcefixes.4 pure-Python engine wheel")
        no_direct_urls(metadata, engine)
        verify_record(archive, dist)
        actual = {
            member: sha(archive.read(member))
            for member in archive.namelist()
            if member.startswith(("droidasc/", "dadguard/")) and member.endswith(".py")
        }
        expected = {
            member: item["sha256"]
            for member, item in manifest["files"].items()
            if member.startswith(("droidasc/", "dadguard/")) and member.endswith(".py")
        }
        if len(expected) != 80 or actual != expected:
            raise ValueError("Engine runtime bytes do not match the canonical source manifest")
    return actual


def transform_adapter(adapter, directory):
    with zipfile.ZipFile(adapter) as original:
        dist, metadata, name, build, tags = wheel_metadata(original, adapter)
        if name != "droidasc-mcp" or build:
            raise ValueError("Expected an unmodified canonical droidasc-mcp wheel")
        requirements = metadata.get_all("Requires-Dist", [])
        engine_requirements = [
            item for item in requirements if canonicalize_name(Requirement(item).name) == "droidasc"
        ]
        if engine_requirements != [ENGINE_DIRECT]:
            raise ValueError("Adapter does not pin the exact supported engine Git revision")
        rows = verify_record(original, dist)
        headers, separator, body = original.read(dist + "METADATA").partition(b"\n\n")
        before = f"Requires-Dist: {ENGINE_DIRECT}".encode("ascii")
        after = f"Requires-Dist: {ENGINE_REQUIREMENT}".encode("ascii")
        if not separator or headers.split(b"\n").count(before) != 1:
            raise ValueError("Expected one unfolded engine requirement in canonical metadata")
        updated = b"\n".join(after if line == before else line for line in headers.split(b"\n"))
        updated += separator + body
        no_direct_urls(read_headers(updated), adapter)

        wheel = original.read(dist + "WHEEL")
        wheel_headers = read_headers(wheel)
        if (
            not wheel.endswith(b"\n\n")
            or wheel_headers["Build"] is not None
            or set(wheel_headers.get_all("Tag", [])) != {str(tag) for tag in tags}
        ):
            raise ValueError("Canonical WHEEL tags disagree with its filename")
        changes = {
            dist + "METADATA": updated,
            dist + "WHEEL": wheel[:-1] + f"Build: {BUILD_TAG}\n\n".encode("ascii"),
        }
        encoded = io.StringIO(newline="")
        csv.writer(encoded).writerows(
            record_row(row[0], changes[row[0]]) if row[0] in changes else row for row in rows
        )
        changes[dist + "RECORD"] = encoded.getvalue().encode("utf-8")
        stem, py, abi, platform = adapter.name.rsplit("-", 3)
        target = directory / f"{stem}-{BUILD_TAG}-{py}-{abi}-{platform}"
        with zipfile.ZipFile(target, "x") as variant:
            for info in original.infolist():
                data = changes[info.filename] if info.filename in changes else original.read(info)
                # Stored bytes are reproducible without depending on a particular zlib version.
                variant.writestr(copy.copy(info), data, compress_type=zipfile.ZIP_STORED)

    with zipfile.ZipFile(target) as variant:
        verify_record(variant, dist)
    return target, sorted(changes)


def pinned_constraints(path):
    requirements = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement = Requirement(line)
        pin = list(requirement.specifier)
        if (
            requirement.url is not None
            or requirement.extras
            or len(pin) != 1
            or pin[0].operator != "=="
            or pin[0].version.endswith(".*")
        ):
            raise ValueError("Offline constraints must contain only exact version pins")
        requirements.append(str(requirement))
    if not requirements:
        raise ValueError("Offline constraints file contains no version pins")
    return ("\n".join(requirements) + "\n").encode("utf-8")


def build_bundle(sdist, adapter, engine, wheelhouse, output, *, expected, constraints=None):
    if output.suffix != ".zip" or output.exists():
        raise ValueError("Choose a new .zip bundle destination")
    if not wheelhouse.is_dir():
        raise ValueError("A local dependency wheelhouse directory is required")
    inputs = {"canonical_sdist": sdist, "canonical_wheel": adapter, "engine_wheel": engine}
    if {name: file_sha(path) for name, path in inputs.items()} != expected:
        raise ValueError("Canonical sdist, adapter or engine input SHA-256 does not match")

    with tempfile.TemporaryDirectory(prefix="offline-wheelhouse-", dir=output.parent) as temporary:
        root = Path(temporary)
        source = root / "source"
        source.mkdir()
        with tarfile.open(sdist) as archive:
            extract_sdist(archive, source)
        (project,) = source.iterdir()
        version, adapter_runtime = distribution_identity(project, adapter)
        manifest = (project / ENGINE_SOURCE / "manifest.json").read_bytes()
        engine_runtime = verify_engine(engine, json.loads(manifest))
        variant, changes = transform_adapter(adapter, root)

        wheels = [variant, engine]
        for candidate in sorted(wheelhouse.glob("*.whl")):
            name, _, _, _ = parse_wheel_filename(candidate.name)
            if name in {"droidasc", "droidasc-mcp"}:
                continue  # Never ship a competing candidate from the dependency cache.
            wheels.append(candidate)
        receipt = {
            "schema": 1,
            "scope": "offline companion bundle; not the canonical wheel or a PyPI distribution",
            "adapter_version": version,
            "adapter_build_tag": BUILD_TAG,
            "adapter_payload_sha256": adapter_runtime,
            "engine_version": ENGINE_VERSION,
            "engine_revision": ENGINE_REVISION,
            "engine_source_manifest_sha256": sha(manifest),
            "engine_runtime_sha256": engine_runtime,
            "canonical_inputs": {
                name: {"name": path.name, "sha256": expected[name]} for name, path in inputs.items()
            },
            "modified_adapter_members": changes,
            "install": [
                "python",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--no-index",
                "--find-links",
                ".",
                variant.name,
            ],
        }
        encoded_constraints = None if constraints is None else pinned_constraints(constraints)
        if encoded_constraints is not None:
            receipt["constraints"] = {"name": CONSTRAINTS, "sha256": sha(encoded_constraints)}
            receipt["install"][-1:-1] = ["--constraint", CONSTRAINTS]
        result = root / output.name
        receipt["wheels"] = {}
        with zipfile.ZipFile(result, "x") as bundle:
            for wheel in sorted(wheels, key=lambda path: path.name):
                data = wheel.read_bytes()
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    _, metadata, _, _, _ = wheel_metadata(archive, wheel)
                    no_direct_urls(metadata, wheel)
                receipt["wheels"][wheel.name] = sha(data)
                bundle.writestr(zipfile.ZipInfo(wheel.name), data)
            if receipt["wheels"][engine.name] != expected["engine_wheel"]:
                raise ValueError("Engine wheel changed during assembly")
            if encoded_constraints is not None:
                bundle.writestr(zipfile.ZipInfo(CONSTRAINTS), encoded_constraints)
            bundle.writestr(
                zipfile.ZipInfo("wheelhouse.json"),
                json.dumps(receipt, sort_keys=True, indent=2) + "\n",
            )
        if any(file_sha(path) != expected[name] for name, path in inputs.items()):
            raise ValueError("Canonical input changed during assembly")
        os.link(result, output)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdist", type=Path)
    parser.add_argument("canonical_wheel", type=Path)
    parser.add_argument("engine_wheel", type=Path)
    parser.add_argument("dependency_wheelhouse", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sdist-sha256", required=True)
    parser.add_argument("--canonical-wheel-sha256", required=True)
    parser.add_argument("--engine-wheel-sha256", required=True)
    parser.add_argument("--constraints", type=Path, help="Bundle exact pip constraints")
    args = parser.parse_args()
    try:
        build_bundle(
            args.sdist,
            args.canonical_wheel,
            args.engine_wheel,
            args.dependency_wheelhouse,
            args.output,
            expected={
                "canonical_sdist": args.sdist_sha256,
                "canonical_wheel": args.canonical_wheel_sha256,
                "engine_wheel": args.engine_wheel_sha256,
            },
            constraints=args.constraints,
        )
    except (
        AssertionError,
        KeyError,
        OSError,
        ValueError,
        zipfile.BadZipFile,
        tarfile.TarError,
    ) as exc:
        parser.exit(1, f"Offline wheelhouse build failed: {exc}\n")
    print(f"Built offline wheelhouse: {args.output} (SHA-256 {file_sha(args.output)})")


if __name__ == "__main__":
    main()
