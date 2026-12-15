"""Build a local opt-in Linux x86-64 snapshot wheel from a canonical sdist/wheel pair."""

import argparse
import base64
import copy
import csv
import hashlib
import io
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.utils import parse_wheel_filename
from verify_dist import distribution_identity, extract_sdist

PLATFORM_TAG = "linux_x86_64"
HOST_TARGET = "x86_64-unknown-linux-gnu"
RUST_FLAGS = "-Ctarget-feature=+crt-static"
WORKER_RUST_FLAG = "-Copt-level=s"
SOURCE = Path("third_party/droidasc_snapshot")
SOURCE_FILES = ("Cargo.toml", "Cargo.lock", "src/main.rs", "PROVENANCE.md", "NOTICE")
BINARY = "droidasc_mcp/_bin/droidasc-snapshot"
SEAL = BINARY + ".json"
NOTICE = BINARY + ".NOTICE"
PREFERRED = BINARY + ".preferred"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record_row(name, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
    return [name, f"sha256={digest}", str(len(data))]


def wheel_tags(wheel):
    name, _, _, tags = parse_wheel_filename(wheel.name)
    if name != "droidasc-mcp" or {tag.platform for tag in tags} != {PLATFORM_TAG}:
        raise ValueError(f"Expected a canonical {PLATFORM_TAG} droidasc-mcp wheel")
    return {str(tag) for tag in tags}


def _readelf(binary):
    return subprocess.check_output(
        ["readelf", "-W", "-l", "-d", str(binary)],
        env={**os.environ, "LC_ALL": "C"},
        text=True,
    )


def static_pie(binary):
    data = binary.read_bytes()
    if data[:7] != b"\x7fELF\x02\x01\x01" or data[16:20] != b"\x03\x00\x3e\x00":
        raise ValueError("Expected an x86-64 ELF64 PIE")
    headers = _readelf(binary)
    if "INTERP" in headers or "(NEEDED)" in headers:
        raise ValueError("Expected a static PIE without PT_INTERP or DT_NEEDED")
    return data


def build_worker(source, target_dir, *, offline, vendor=None):
    rustc = shutil.which("rustc")
    if rustc is None:
        raise ValueError("rustc is required for the optional snapshot build")
    builder = subprocess.check_output([rustc, "-Vv"], text=True).strip()
    if f"host: {HOST_TARGET}" not in builder.splitlines():
        raise ValueError(f"Expected a Rust {HOST_TARGET} host toolchain")
    env = os.environ.copy()
    for key in ("CARGO_ENCODED_RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
        env.pop(key, None)
    env.pop("RUSTFLAGS", None)
    flags = [RUST_FLAGS, f"--remap-path-prefix={target_dir.parent}=/snapshot-build"]
    command = [
        "cargo",
        "rustc",
        "--release",
        "--locked",
        "--target",
        HOST_TARGET,
        "--target-dir",
        str(target_dir),
    ]
    if offline:
        command.append("--offline")
    if vendor is not None:
        vendor = vendor.resolve(strict=True)
        if not vendor.is_dir():
            raise ValueError("--vendor-dir must be a Cargo vendor directory")
        flags.append(f"--remap-path-prefix={vendor}=/cargo/vendor")
        command.extend(
            [
                "--config",
                'source.crates-io.replace-with="snapshot-local"',
                "--config",
                f"source.snapshot-local.directory={json.dumps(str(vendor), ensure_ascii=False)}",
            ]
        )
    else:
        cache = Path(env.get("CARGO_HOME") or Path.home() / ".cargo").resolve() / "registry/src"
        flags.append(f"--remap-path-prefix={cache}=/cargo/registry/src")
    # Size-optimize the worker crate without changing dependency build flags.
    command.extend(("--", WORKER_RUST_FLAG))
    env.update(RUSTC=rustc, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags), CARGO_INCREMENTAL="0")
    subprocess.run(command, env=env, cwd=source, check=True)
    binary = target_dir / HOST_TARGET / "release/native-snapshot-probe"
    return static_pie(binary), builder


def attach_payload(wheel, target, payload, tags, source_metadata):
    with zipfile.ZipFile(wheel) as original:
        names = original.namelist()
        if len(set(names)) != len(names) or any(
            name.startswith("droidasc_mcp/_bin/") for name in names
        ):
            raise ValueError("Expected a unique canonical wheel without snapshot payloads")
        (wheel_file,) = [name for name in names if name.endswith(".dist-info/WHEEL")]
        dist = wheel_file.removesuffix("WHEEL")
        metadata = BytesParser().parsebytes(original.read(wheel_file))
        if set(metadata.get_all("Tag", [])) != tags or metadata["Root-Is-Purelib"] != "false":
            raise ValueError("Wheel tags or purity disagree with its filename")
        if original.read(dist + "METADATA") != source_metadata:
            raise ValueError("Canonical wheel and sdist metadata differ")
        if any(dist + name in names for name in ("RECORD.jws", "RECORD.p7s")):
            raise ValueError("Will not modify a signed wheel")
        record = dist + "RECORD"
        rows = list(csv.reader(io.StringIO(original.read(record).decode("utf-8"))))
        expected = [
            [record, "", ""] if name == record else record_row(name, original.read(name))
            for name in names
        ]
        if sorted(rows) != sorted(expected):
            raise ValueError("Canonical wheel RECORD does not match its member bytes")
        encoded = io.StringIO(newline="")
        writer = csv.writer(encoded)
        writer.writerows(row for row in rows if row[0] != record)
        writer.writerows(record_row(name, value[0]) for name, value in payload.items())
        writer.writerow([record, "", ""])

        with zipfile.ZipFile(target, "x") as result:
            for info in original.infolist():
                if info.filename != record:
                    result.writestr(copy.copy(info), original.read(info))
            for name, (data, mode) in payload.items():
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | mode) << 16
                result.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
            result.writestr(copy.copy(original.getinfo(record)), encoded.getvalue())


def stage(sdist, wheel, destination, *, offline, prefer_native=False, vendor=None):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise ValueError("The local snapshot builder supports Linux x86-64 only")
    tags = wheel_tags(wheel)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / wheel.name
    if target.exists():
        raise FileExistsError(target)

    with tempfile.TemporaryDirectory(prefix="snapshot-source-") as source_temp:
        extracted = Path(source_temp) / "extracted"
        extracted.mkdir()
        with tarfile.open(sdist) as archive:
            extract_sdist(archive, extracted)
        (project,) = extracted.iterdir()
        distribution_identity(project, wheel)
        source = project / SOURCE
        digests = {name: sha((source / name).read_bytes()) for name in SOURCE_FILES}
        binary, builder = build_worker(
            source, Path(source_temp) / "target", offline=offline, vendor=vendor
        )
        seal = {
            "scope": "local opt-in worker; not a redistributable release artifact",
            "binary_sha256": sha(binary),
            "source_sha256": digests,
            "canonical_sdist_sha256": sha(sdist.read_bytes()),
            "canonical_wheel_sha256": sha(wheel.read_bytes()),
            "rustc": builder,
            "rust_target": HOST_TARGET,
            "rust_flags": RUST_FLAGS,
            "worker_rust_flag": WORKER_RUST_FLAG,
            "source_path_remapping": "build root and Cargo source directory",
            "prefer_native": prefer_native,
        }
        payload = {
            BINARY: (binary, 0o755),
            SEAL: ((json.dumps(seal, sort_keys=True, indent=2) + "\n").encode(), 0o644),
            NOTICE: ((source / "NOTICE").read_bytes(), 0o644),
        }
        if prefer_native:
            payload[PREFERRED] = (b"native\n", 0o644)
        with tempfile.TemporaryDirectory(dir=destination) as wheel_temp:
            complete = Path(wheel_temp) / wheel.name
            attach_payload(wheel, complete, payload, tags, (project / "PKG-INFO").read_bytes())
            # Publish without an overwrite window; the temporary wheel is on this filesystem.
            os.link(complete, target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdist", type=Path)
    parser.add_argument("canonical_wheel", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use only the local Cargo cache")
    parser.add_argument("--vendor-dir", type=Path, help="Use local, locked Cargo registry sources")
    parser.add_argument(
        "--prefer-native",
        action="store_true",
        help="Prefer the worker in this local wheel unless overridden by environment",
    )
    args = parser.parse_args()
    try:
        output = stage(
            args.sdist,
            args.canonical_wheel,
            args.output_dir,
            offline=args.offline,
            prefer_native=args.prefer_native,
            vendor=args.vendor_dir,
        )
    except (
        AssertionError,
        KeyError,
        OSError,
        ValueError,
        zipfile.BadZipFile,
        tarfile.TarError,
        subprocess.CalledProcessError,
    ) as exc:
        parser.exit(1, f"Snapshot wheel build failed: {exc}\n")
    print(f"Built local opt-in wheel: {output}")


if __name__ == "__main__":
    main()
