"""Offline deploy variants retain the accepted runtime and refuse an unverified pin."""

import csv
import importlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

ADAPTER = "droidasc_mcp-0.2.6rc2-cp311-abi3-linux_x86_64.whl"
ADAPTER_DIST = "droidasc_mcp-0.2.6rc2.dist-info/"
ENGINE = "droidasc-0.1.2.post3+sourcefixes.4-py3-none-any.whl"
ENGINE_DIST = "droidasc-0.1.2.post3+sourcefixes.4.dist-info/"


@pytest.fixture
def builder(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("build_offline_wheelhouse")


def write_wheel(builder, path, dist, files, *, corrupt=False):
    rows = io.StringIO(newline="")
    writer = csv.writer(rows)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
            writer.writerow(builder.record_row(name, b"bad" if corrupt else data))
        writer.writerow([dist + "RECORD", "", ""])
        archive.writestr(dist + "RECORD", rows.getvalue())


def wheel_tags(tag, *, pure=False):
    return f"Wheel-Version: 1.0\nRoot-Is-Purelib: {str(pure).lower()}\nTag: {tag}\n\n".encode()


@pytest.fixture
def canonical(builder, tmp_path):
    engine, adapter = tmp_path / ENGINE, tmp_path / ADAPTER
    sdist = tmp_path / "droidasc_mcp-0.2.6rc2.tar.gz"
    dependency = tmp_path / "deps"
    dependency.mkdir()
    engine_runtime = {f"droidasc/m{index}.py": str(index).encode() for index in range(80)}
    engine_metadata = "\n".join(
        (
            "Name: droidasc",
            f"Version: {builder.ENGINE_VERSION}",
            "Requires-Dist: axml>=0.0.2",
            "",
            "",
        )
    ).encode()
    engine_files = {
        **engine_runtime,
        ENGINE_DIST + "WHEEL": wheel_tags("py3-none-any", pure=True),
        ENGINE_DIST + "METADATA": engine_metadata,
        ENGINE_DIST + "licenses/LICENSE": b"engine attribution",
    }
    write_wheel(builder, engine, ENGINE_DIST, engine_files)

    metadata = (
        f"Name: droidasc-mcp\nVersion: 0.2.6rc2\nRequires-Dist: {builder.ENGINE_DIRECT}\n"
        f"Requires-Dist: mydep>=1\n\nKeep description including {builder.ENGINE_DIRECT}\n"
    ).encode()
    adapter_files = {
        "droidasc_mcp/__init__.py": b"__version__ = '0.2.6rc2'\n",
        "droidasc_mcp/_dexscan.abi3.so": b"synthetic native module",
        ADAPTER_DIST + "WHEEL": wheel_tags("cp311-abi3-linux_x86_64"),
        ADAPTER_DIST + "METADATA": metadata,
        ADAPTER_DIST + "licenses/NOTICE": b"adapter attribution",
    }
    write_wheel(builder, adapter, ADAPTER_DIST, adapter_files)

    manifest = {
        "version": builder.ENGINE_VERSION,
        "files": {name: {"sha256": builder.sha(data)} for name, data in engine_runtime.items()},
    }
    with tarfile.open(sdist, "w:gz") as archive:
        for name, data in {
            "PKG-INFO": metadata,
            "src/droidasc_mcp/__init__.py": adapter_files["droidasc_mcp/__init__.py"],
            builder.ENGINE_SOURCE + "/manifest.json": json.dumps(manifest).encode(),
        }.items():
            info = tarfile.TarInfo(f"droidasc_mcp-0.2.6rc2/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))

    dependency_dist = "mydep-1.0.dist-info/"
    with zipfile.ZipFile(dependency / "mydep-1.0-py3-none-any.whl", "x") as archive:
        archive.writestr(dependency_dist + "METADATA", b"Name: mydep\nVersion: 1.0\n\n")
    (dependency / "droidasc-0.1.2.post6-py3-none-any.whl").write_bytes(b"unwanted old engine")
    return (sdist, adapter, engine, dependency), adapter_files, engine_files


def input_hashes(builder, package_inputs):
    return {
        name: builder.file_sha(path)
        for name, path in zip(
            ("canonical_sdist", "canonical_wheel", "engine_wheel"), package_inputs[:3], strict=True
        )
    }


def test_offline_zip_reproducible_and_preserves_canonical_payload(builder, canonical, tmp_path):
    inputs, files, _ = canonical
    _, adapter, engine, _ = inputs
    expected = input_hashes(builder, inputs)
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    receipt = builder.build_bundle(*inputs, first, expected=expected)
    assert builder.build_bundle(*inputs, second, expected=expected) == receipt
    assert builder.file_sha(first) == builder.file_sha(second)
    assert input_hashes(builder, inputs) == expected
    with pytest.raises(ValueError, match="new .zip"):
        builder.build_bundle(*inputs, first, expected=expected)

    variant = ADAPTER.replace("-cp311", "-1offline-cp311")
    metadata, wheel_meta, record = (ADAPTER_DIST + item for item in ("METADATA", "WHEEL", "RECORD"))
    with zipfile.ZipFile(first) as bundle:
        assert set(bundle.namelist()) == {
            ENGINE,
            variant,
            "wheelhouse.json",
            "mydep-1.0-py3-none-any.whl",
        }
        assert bundle.read(ENGINE) == engine.read_bytes()
        assert builder.sha(bundle.read(variant)) == receipt["wheels"][variant]
        assert receipt == json.loads(bundle.read("wheelhouse.json"))
        assert receipt["modified_adapter_members"] == sorted([metadata, wheel_meta, record])
        with (
            zipfile.ZipFile(io.BytesIO(bundle.read(variant))) as result,
            zipfile.ZipFile(adapter) as original,
        ):
            assert result.namelist() == original.namelist()
            assert {
                name: result.read(name) for name in files if name not in (metadata, wheel_meta)
            } == {name: original.read(name) for name in files if name not in (metadata, wheel_meta)}
            metadata_bytes = result.read(metadata)
            assert builder.read_headers(metadata_bytes).get_all("Requires-Dist") == [
                builder.ENGINE_REQUIREMENT,
                "mydep>=1",
            ]
            assert metadata_bytes.split(b"\n\n", 1)[1] == files[metadata].split(b"\n\n", 1)[1]
            assert builder.read_headers(result.read(wheel_meta))["Build"] == "1offline"
            assert [
                row
                for row in builder.verify_record(result, ADAPTER_DIST)
                if row[0] not in {metadata, wheel_meta}
            ] == [
                row
                for row in builder.verify_record(original, ADAPTER_DIST)
                if row[0] not in {metadata, wheel_meta}
            ]


def test_offline_zip_rejects_wrong_input_hash(builder, canonical, tmp_path):
    inputs, _, _ = canonical
    expected = input_hashes(builder, inputs) | {"engine_wheel": "0" * 64}
    with pytest.raises(ValueError, match="SHA-256"):
        builder.build_bundle(*inputs, tmp_path / "rejected.zip", expected=expected)
    assert not (tmp_path / "rejected.zip").exists()


def test_bundle_records_constraint_install_command_and_digest(builder, canonical, tmp_path):
    inputs, _, _ = canonical
    constraints = tmp_path / "pins.txt"
    constraints.write_text(
        '# From the frozen dependency lock.\nmydep==1.0 ; python_version >= "3.10"\n',
        encoding="utf-8",
    )
    first, second = tmp_path / "first-pinned.zip", tmp_path / "second-pinned.zip"
    options = {"expected": input_hashes(builder, inputs), "constraints": constraints}
    receipt = builder.build_bundle(*inputs, first, **options)
    assert builder.build_bundle(*inputs, second, **options) == receipt
    assert builder.file_sha(first) == builder.file_sha(second)
    assert receipt["install"][-3:-1] == ["--constraint", "constraints.txt"]
    with zipfile.ZipFile(first) as bundle:
        assert bundle.read("constraints.txt") == b'mydep==1.0; python_version >= "3.10"\n'
        assert receipt["constraints"] == {
            "name": "constraints.txt",
            "sha256": builder.sha(bundle.read("constraints.txt")),
        }


@pytest.mark.parametrize("pin", ["mydep>=1", "mydep==1.*", "mydep[extra]==1", "mydep @ file:///x"])
def test_bundle_rejects_non_exact_constraints(builder, canonical, tmp_path, pin):
    inputs, _, _ = canonical
    constraints = tmp_path / "pins.txt"
    constraints.write_text(pin, encoding="utf-8")
    with pytest.raises(ValueError, match="only exact version pins"):
        builder.build_bundle(
            *inputs,
            tmp_path / "rejected.zip",
            expected=input_hashes(builder, inputs),
            constraints=constraints,
        )
    assert not (tmp_path / "rejected.zip").exists()


@pytest.mark.parametrize("bad", ["wrong-bytes", "record", "signed"])
def test_offline_zip_requires_engine_record_and_canonical_manifest(
    builder, canonical, tmp_path, bad
):
    inputs, _, files = canonical
    engine = inputs[2]
    if bad == "wrong-bytes":
        files["droidasc/m17.py"] = b"mutated engine despite correct version"
    elif bad == "signed":
        files[ENGINE_DIST + "RECORD.jws"] = b"placeholder"
    write_wheel(builder, engine, ENGINE_DIST, files, corrupt=bad == "record")
    with pytest.raises(ValueError, match="canonical source manifest|RECORD|Signed wheels"):
        builder.build_bundle(
            *inputs, tmp_path / "rejected.zip", expected=input_hashes(builder, inputs)
        )
    assert not (tmp_path / "rejected.zip").exists()


def test_offline_zip_refuses_other_direct_requirements(builder, canonical, tmp_path):
    inputs, _, _ = canonical
    dependency = inputs[3] / "mydep-1.0-py3-none-any.whl"
    with zipfile.ZipFile(dependency, "w") as archive:
        archive.writestr(
            "mydep-1.0.dist-info/METADATA",
            b"Name: mydep\nVersion: 1.0\nRequires-Dist: distant @ https://example.invalid/x.whl\n\n",
        )
    with pytest.raises(ValueError, match="Direct dependency"):
        builder.build_bundle(
            *inputs, tmp_path / "rejected.zip", expected=input_hashes(builder, inputs)
        )
    assert not (tmp_path / "rejected.zip").exists()


def test_offline_transform_does_not_accept_a_different_pin(builder, canonical, tmp_path):
    inputs, files, _ = canonical
    adapter = inputs[1]
    field = ADAPTER_DIST + "METADATA"
    files[field] = files[field].replace(builder.ENGINE_REVISION.encode(), b"0" * 40)
    write_wheel(builder, adapter, ADAPTER_DIST, files)
    with pytest.raises(ValueError, match="exact supported engine Git revision"):
        builder.transform_adapter(adapter, tmp_path)
