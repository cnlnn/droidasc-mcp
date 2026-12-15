"""Explicit pseudocode, Baksmali and legacy ASC compatibility retain original provenance."""

import hashlib
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from test_native_dex041 import shared_container

from droidasc_mcp.config import Settings
from droidasc_mcp.service import DroidAscService


@pytest.fixture
def configured_settings(tmp_path):
    settings = Settings.from_env()
    if not settings.smali_home or not settings.dexlib_home:
        pytest.skip("Configure standalone Smali and dexlib2 for explicit source compatibility")
    return replace(settings, allowed_roots=(tmp_path,), timeout_seconds=90)


@pytest.mark.parametrize("sharing", ["none", "forward", "backward_compat"])
@pytest.mark.parametrize("source_format", ["pseudocode", "baksmali"])
def test_explicit_jvm_source_receives_selected_logical_file(
    configured_settings, tmp_path, sharing, source_format
):
    path = tmp_path / "source.dex"
    data = shared_container(("A", "B"), sharing)
    path.write_bytes(data)
    # The standalone Smali jars supply the optional bridge's dexlib2 dependency.
    with closing(DroidAscService(replace(configured_settings, dexlib_home=None))) as svc:
        opened = svc.open_dex_session([str(path)])
        key = opened["session_id"]
        root = Path(svc.sessions.entries[key].storage.name)
        original = (root / "analysis.apk").read_bytes()
        path.unlink()
        result = svc.query_dex_session(
            key,
            operation="get_method_source",
            class_name="oracle.B",
            method_descriptor="Loracle/B;->hello()Ljava/lang/String;",
            source_format=source_format,
            offset=0,
            limit=100,
        )
        assert result["status"] == "ok" and "value-B" in result["source"], result
        assert "value-A" not in result["source"]
        assert result["format"] == ("pseudocode" if source_format == "pseudocode" else "smali")
        assert result["source_view"]["kind"] == (
            "selected_header_at_zero_physical_offsets"
            if source_format == "pseudocode"
            else "dexlib2_reencoded_standalone_040"
        )
        assert result["sources"][1]["sha256"] == hashlib.sha256(data).hexdigest()
        assert (root / "analysis.apk").read_bytes() == original and svc.sessions.reserved == 0


@pytest.mark.parametrize("sharing", ["none", "forward", "backward_compat"])
def test_legacy_reference_adapter_retains_standalone_names(configured_settings, tmp_path, sharing):
    path = tmp_path / "legacy.dex"
    data = shared_container(("A", "B"), sharing, references=True)
    path.write_bytes(data)
    # Legacy 041 normalization uses standalone Smali, not the optional Baksmali distribution.
    with closing(DroidAscService(replace(configured_settings, smali_home=None))) as svc:
        opened = svc.open_dex_session([str(path)])
        key = opened["session_id"]
        for kind, value in (("string", "value-B"), ("field", "field")):
            result = svc.query_dex_session(
                key,
                operation="find_refs",
                kind=kind,
                value=value,
                class_name=None,
                fuzzy_class=False,
                threads=1,
                offset=0,
                limit=100,
            )
            assert result["status"] == "ok" and result["total"] >= 1, result
            assert any(
                "oracle/B" in row["raw"] and "classes2.dex" in row["raw"] for row in result["items"]
            ), result
            assert result["compatibility_view"]["requires_java"] is True
            assert result["sources"][1]["sha256"] == hashlib.sha256(data).hexdigest()
            assert svc.sessions.reserved == 0


@pytest.mark.parametrize("source_format", ["java", "baksmali"])
def test_jvm_source_unavailable_does_not_change_native_or_smali(settings, tmp_path, source_format):
    path = tmp_path / "source.dex"
    path.write_bytes(shared_container(("A", "B"), "forward"))
    with closing(
        DroidAscService(
            replace(
                settings, java_executable="java-must-not-run", smali_home=None, dexlib_home=None
            )
        )
    ) as svc:
        opened = svc.open_dex_session([str(path)])
        original = svc.sessions.settings
        if source_format == "java":
            # No normalization space is needed to report the unavailable backend.
            size = svc.sessions.entries[opened["session_id"]].size
            svc.sessions.settings = replace(original, max_dex_session_bytes=size)
        result = svc.query_dex_session(
            opened["session_id"],
            operation="get_method_source",
            class_name="oracle.B",
            method_descriptor="Loracle/B;->hello()Ljava/lang/String;",
            source_format=source_format,
            offset=0,
            limit=100,
        )
        assert svc.sessions.reserved == 0
        svc.sessions.settings = original
        assert result["status"] == "error" and result["code"] == (
            "java_unavailable" if source_format == "java" else "backend_unavailable"
        ), result
        smali = svc.query_dex_session(
            opened["session_id"],
            operation="get_method_source",
            class_name="oracle.B",
            method_descriptor="Loracle/B;->hello()Ljava/lang/String;",
            source_format="smali",
            offset=0,
            limit=100,
        )
        assert smali["status"] == "ok" and "value-B" in smali["source"], smali
        assert svc.sessions.reserved == 0


@pytest.mark.parametrize("sharing", ["none", "forward", "backward_compat"])
def test_class_source_metadata_uses_selected_logical_file(settings, tmp_path, sharing):
    path = tmp_path / "metadata.dex"
    data = shared_container(("A", "B"), sharing)
    path.write_bytes(data)
    native = replace(
        settings, java_executable="java-must-not-run", smali_home=None, dexlib_home=None
    )
    with closing(DroidAscService(native)) as svc:
        key = svc.open_dex_session([str(path)])["session_id"]
        entry = svc.sessions.entries[key]
        bundle = entry.root / "analysis.apk"
        prepared = bundle.read_bytes()
        for name, alternate, index in (("A", "B", 0), ("B", "A", 1)):
            query = {"class_name": f"oracle.{name}", "offset": 0, "limit": 100, "threads": 1}
            metadata = svc.query_dex_session(key, operation="get_class_source_metadata", **query)
            plain = svc.query_dex_session(key, operation="get_class_source", **query)
            assert metadata["status"] == "ok" and f"value-{name}" in metadata["source"], metadata
            assert f"value-{alternate}" not in metadata["source"]
            assert metadata["source"] == plain["source"]
            assert (
                metadata["source_sha256"] == hashlib.sha256(metadata["source"].encode()).hexdigest()
            )
            assert metadata["sources"][index]["sha256"] == hashlib.sha256(data).hexdigest()
            assert any(
                reference["declaring_class"] == f"Loracle/{name};" and reference["declaration"]
                for reference in metadata["member_references"]
            )
            if index:
                assert metadata["source_view"] == plain["source_view"]
                assert metadata["source_view"]["logical_header_offset"] > 0
                assert metadata["dex_entry"] == "classes2.dex"
            else:
                assert "source_view" not in metadata and metadata["dex_entry"] == "classes.dex"
            assert svc.sessions.reserved == 0 and bundle.read_bytes() == prepared
        stateless = svc.analyze_dex([str(path)], operation="get_class_source_metadata", **query)
        assert stateless == {k: v for k, v in metadata.items() if k != "session_id"}
        assert set(svc.sessions.entries) == {key} and svc.sessions.reserved == 0
    assert path.read_bytes() == data


def test_class_source_metadata_checks_view_reservation(settings, tmp_path):
    path = tmp_path / "metadata.dex"
    path.write_bytes(shared_container(("A", "B"), "forward"))
    with closing(DroidAscService(settings)) as svc:
        key = svc.open_dex_session([str(path)])["session_id"]
        store = svc.sessions
        store.settings = replace(settings, max_dex_session_bytes=store.entries[key].size)
        query = {"operation": "get_class_source_metadata", "offset": 0, "limit": 100}
        primary = svc.query_dex_session(key, class_name="oracle.A", **query)
        assert primary["status"] == "ok" and "value-A" in primary["source"], primary
        secondary = svc.query_dex_session(key, class_name="oracle.B", **query)
        assert secondary["status"] == "error" and secondary["code"] == "session_capacity", secondary
        missing = svc.query_dex_session(key, class_name="oracle.Absent", **query)
        assert missing["status"] == "error" and missing["code"] == "class_not_found", missing
        assert store.reserved == 0 and key in store.entries
