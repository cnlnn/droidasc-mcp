"""A different SDK version reuses only an independently identical cache body."""

import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def merge(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("merge_schema_compatibility")


def write_pair(root, mcp, pydantic):
    root.mkdir()
    input_doc = {
        "schema": 1,
        "source_sha256": "source",
        "mcp_version": mcp,
        "pydantic_version": pydantic,
        "records_sha256": "digest",
        "tools": {"one": {"parameters": {"type": "object"}}},
    }
    output_doc = {
        "schema": 3,
        "contracts_sha256": "source",
        "pydantic_version": pydantic,
        "schemas_sha256": "digest",
        "schemas": {"One": {"properties": {"a": {}, "b": {}}}},
    }
    for name, document in (("input_schemas.json", input_doc), ("output_schemas.json", output_doc)):
        (root / name).write_text(json.dumps(document), encoding="utf-8")


def test_merge_records_exact_dependency_versions_and_is_idempotent(tmp_path, merge):
    primary, proof = tmp_path / "primary", tmp_path / "proof"
    write_pair(primary, "mcp1", "pydantic1")
    write_pair(proof, "mcp2", "pydantic2")
    merge.merge_directories(primary, proof)
    inputs, outputs = tuple(
        primary / name for name in ("input_schemas.json", "output_schemas.json")
    )
    first = inputs.read_bytes(), outputs.read_bytes()
    assert json.loads(first[0])["verified_versions"] == [
        {"mcp_version": "mcp2", "pydantic_version": "pydantic2"}
    ]
    assert json.loads(first[1])["verified_versions"] == [{"pydantic_version": "pydantic2"}]
    merge.merge_directories(primary, proof)
    assert (inputs.read_bytes(), outputs.read_bytes()) == first


@pytest.mark.parametrize("fault", ["output_order", "source", "input_value", "mixed", "premerged"])
def test_merge_rejects_stale_or_different_proof_without_editing_primary(tmp_path, merge, fault):
    primary, proof = tmp_path / "primary", tmp_path / "proof"
    write_pair(primary, "mcp1", "pydantic1")
    write_pair(proof, "mcp2", "pydantic2")
    name = "input_schemas.json" if fault == "input_value" else "output_schemas.json"
    path = proof / name
    document = json.loads(path.read_bytes())
    if fault == "output_order":
        document["schemas"]["One"]["properties"] = {"b": {}, "a": {}}
    elif fault == "source":
        document["contracts_sha256"] = "stale"
    elif fault == "input_value":
        document["tools"]["one"]["parameters"]["type"] = "string"
    elif fault == "mixed":
        document["pydantic_version"] = "pydantic3"
    else:
        document["verified_versions"] = []
    path.write_text(json.dumps(document), encoding="utf-8")
    before = {file.name: file.read_bytes() for file in primary.iterdir()}
    with pytest.raises(ValueError):
        merge.merge_directories(primary, proof)
    assert {file.name: file.read_bytes() for file in primary.iterdir()} == before
