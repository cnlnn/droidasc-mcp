"""The local opt-in builder binds its payload without changing canonical runtime members."""

import csv
import importlib
import io
import json
import stat
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

TAG = "cp311-abi3-linux_x86_64"
WHEEL = f"droidasc_mcp-0.2.5-{TAG}.whl"
ROOT = "droidasc_mcp-0.2.5"
DIST = "droidasc_mcp-0.2.5.dist-info/"
METADATA = b"Name: droidasc-mcp\nVersion: 0.2.5\n\n"


@pytest.fixture
def builder(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("build_snapshot_wheel")


def source_dist(path, parts):
    with tarfile.open(path, "w:gz") as archive:
        for name, data in parts.items():
            member = tarfile.TarInfo(f"{ROOT}/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


def write_wheel(builder, wheel, files, *, corrupt=False, signed=False):
    entries = {**files}
    if signed:
        entries[DIST + "RECORD.jws"] = b"signature"
    record = io.StringIO(newline="")
    writer = csv.writer(record)
    for name, data in entries.items():
        writer.writerow(builder.record_row(name, data if not corrupt else b"invalid"))
    writer.writerow([DIST + "RECORD", "", ""])
    with zipfile.ZipFile(wheel, "w") as out:
        for name, data in entries.items():
            out.writestr(name, data)
        out.writestr(DIST + "RECORD", record.getvalue())


@pytest.fixture
def canonical(builder, tmp_path):
    wheel = tmp_path / WHEEL
    sdist = tmp_path / f"{ROOT}.tar.gz"
    rust = {name: name.encode() for name in builder.SOURCE_FILES}
    module = b"__version__ = '0.2.5'\n"
    files = {
        "droidasc_mcp/__init__.py": module,
        "droidasc_mcp/_dexscan.abi3.so": b"synthetic C extension",
        DIST + "METADATA": METADATA,
        DIST + "WHEEL": f"Root-Is-Purelib: false\nTag: {TAG}\n".encode(),
    }
    source_dist(
        sdist,
        {
            "PKG-INFO": METADATA,
            "src/droidasc_mcp/__init__.py": module,
            **{f"{builder.SOURCE}/{name}": value for name, value in rust.items()},
        },
    )
    write_wheel(builder, wheel, files)
    return sdist, wheel, files, rust


def test_snapshot_stage_is_reproducible_and_does_not_overwrite(
    builder, canonical, tmp_path, monkeypatch
):
    if sys.platform != "linux":
        pytest.skip("Linux-only optional packaging")
    sdist, wheel, files, rust = canonical
    monkeypatch.setattr(builder.platform, "machine", lambda: "x86_64")

    def fake_worker(source, target, *, offline, vendor):
        assert offline and vendor is None and not target.exists()
        assert {name: (source / name).read_bytes() for name in rust} == rust
        return b"fixture static worker", "pinned rustc"

    monkeypatch.setattr(builder, "build_worker", fake_worker)
    out = tmp_path / "first"
    first = builder.stage(sdist, wheel, out, offline=True)
    second = builder.stage(sdist, wheel, tmp_path / "second", offline=True)
    assert first.read_bytes() == second.read_bytes()
    with pytest.raises(FileExistsError):
        builder.stage(sdist, wheel, out, offline=True)

    with zipfile.ZipFile(first) as staged:
        assert {name: staged.read(name) for name in files} == files
        assert staged.read(builder.BINARY) == b"fixture static worker"
        assert (staged.getinfo(builder.BINARY).external_attr >> 16) == stat.S_IFREG | 0o755
        assert staged.read(builder.NOTICE) == rust["NOTICE"]
        seal = json.loads(staged.read(builder.SEAL))
        assert seal["binary_sha256"] == builder.sha(staged.read(builder.BINARY))
        assert seal["source_sha256"] == {name: builder.sha(data) for name, data in rust.items()}
        assert seal["canonical_sdist_sha256"] == builder.sha(sdist.read_bytes())
        assert seal["canonical_wheel_sha256"] == builder.sha(wheel.read_bytes())
        assert seal["worker_rust_flag"] == "-Copt-level=s"
        assert list(csv.reader(io.StringIO(staged.read(DIST + "RECORD").decode())))[-4:] == [
            builder.record_row(name, staged.read(name))
            for name in (builder.BINARY, builder.SEAL, builder.NOTICE)
        ] + [[DIST + "RECORD", "", ""]]
    with zipfile.ZipFile(wheel) as unmodified:
        assert set(unmodified.namelist()) == set(files) | {DIST + "RECORD"}
    preferred = builder.stage(
        sdist, wheel, tmp_path / "preferred", offline=True, prefer_native=True
    )
    with zipfile.ZipFile(preferred) as staged:
        assert staged.read(builder.PREFERRED) == b"native\n"
        assert json.loads(staged.read(builder.SEAL))["prefer_native"] is True


def test_worker_size_optimization_does_not_change_dependency_flags(builder, monkeypatch, tmp_path):
    target = tmp_path / "target"
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    source = tmp_path / "src"
    monkeypatch.setattr(builder.shutil, "which", lambda _: "/usr/bin/rustc")
    banner = f"host: {builder.HOST_TARGET}"
    monkeypatch.setattr(builder.subprocess, "check_output", lambda *a, **k: banner)

    def cargo(command, *, env, cwd, check):
        assert cwd == source and check
        assert command[:3] == ["cargo", "rustc", "--release"]
        assert command[-2:] == ["--", "-Copt-level=s"]
        assert "--locked" in command[:-2] and "--offline" in command[:-2]
        assert "--config" in command[:-2]
        assert "opt-level" not in env["CARGO_ENCODED_RUSTFLAGS"]
        assert env["CARGO_INCREMENTAL"] == "0"

    monkeypatch.setattr(builder.subprocess, "run", cargo)

    def pie(binary):
        assert binary == target / builder.HOST_TARGET / "release/native-snapshot-probe"
        return b"static PIE"

    monkeypatch.setattr(builder, "static_pie", pie)
    assert builder.build_worker(source, target, offline=True, vendor=vendor) == (
        b"static PIE",
        banner,
    )


@pytest.mark.parametrize(
    "bad", ["incorrect-record", "platform", "signed", "already-attached", "metadata"]
)
def test_payload_refuses_invalid_canonical_wheels(builder, canonical, tmp_path, bad):
    _, wheel, files, _ = canonical
    if bad == "platform":
        with pytest.raises(ValueError, match="Expected a canonical"):
            builder.wheel_tags(wheel.with_name(WHEEL.replace("linux_x86_64", "win_amd64")))
        return
    metadata = METADATA
    if bad == "already-attached":
        files[builder.BINARY] = b"prior worker"
    if bad == "metadata":
        metadata = METADATA.replace(b"0.2.5", b"0.2.6")
    write_wheel(builder, wheel, files, corrupt=bad == "incorrect-record", signed=bad == "signed")
    target = tmp_path / "must-not-write.whl"
    with pytest.raises(ValueError):
        builder.attach_payload(wheel, target, {}, {TAG}, metadata)
    assert not target.exists()


@pytest.mark.parametrize("headers", ["  INTERP", "(NEEDED) Shared library", "    LOAD"])
def test_static_elf_check_rejects_loader_dependencies(builder, monkeypatch, tmp_path, headers):
    binary = tmp_path / "probe"
    data = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x03\x00\x3e\x00"
    binary.write_bytes(data)
    monkeypatch.setattr(builder, "_readelf", lambda path: headers)
    if headers.strip() == "LOAD":
        assert builder.static_pie(binary) == data
    else:
        with pytest.raises(ValueError, match="static PIE"):
            builder.static_pie(binary)
