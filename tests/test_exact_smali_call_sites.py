from contextlib import closing
from dataclasses import replace

import pytest
from conftest import assemble_smali
from dex041_fixture import dex041_container

from droidasc_mcp.config import Settings
from droidasc_mcp.dex_dynamic_operands import DynamicOperands
from droidasc_mcp.exact_smali import _float_literal
from droidasc_mcp.native_dex import Dex
from droidasc_mcp.service import DroidAscService
from droidasc_mcp.worker_errors import DroidAscError


def call_site_instructions(data, identity, header_offset=0):
    with closing(Dex(data, header_offset=header_offset)) as dex:
        dynamic = DynamicOperands(dex)
        (code,) = (
            offset
            for owner, cls in dex.classes(ordered=False)
            if owner == identity.split("->", 1)[0]
            for method, _, offset in dex.raw_members(cls)[1]
            if dex.method(method) == identity
        )
        return [
            (index, opcode, dynamic.call_site(dex.u16(pos + 2)))
            for pos, index, opcode in dex.instructions(code)
            if opcode in (0xFC, 0xFD)
        ]


@pytest.mark.parametrize(
    ("fixture", "api", "identity"),
    [
        ("instruction_diff_old", 26, "Lreview/Revision;->dynamic()V"),
        ("instruction_diff_old", 28, "Lreview/Revision;->dynamic()V"),
        ("exact_smali_call_sites", 30, "Ldynamic/Caller;->dispatch now(I)V"),
    ],
)
def test_default_smali_call_sites_round_trip(tmp_path_factory, fixture, api, identity):
    (path,) = assemble_smali(tmp_path_factory, (fixture,), api=api)
    settings = replace(
        Settings.from_env(),
        allowed_roots=(path.parent,),
        java_executable="java-must-not-run",
        smali_home=None,
        dexlib_home=None,
    )
    original = path.read_bytes()
    assert original[4:7] == {26: b"038", 28: b"039", 30: b"040"}[api]
    expected = call_site_instructions(original, identity)
    assert expected
    with closing(DroidAscService(settings)) as service:
        key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]

        def query(**extra):
            return service.query_dex_session(
                key,
                operation="get_method_source",
                method_descriptor=identity,
                **{"offset": 0, "limit": 100, **extra},
            )

        full = query()
        assert full["status"] == "ok" and not full["fell_back"] and full["backend"] == "droidasc"
        assert "call_site_" in full["source"] and "@L" in full["source"]
        first = query(source_format="smali", limit=1)
        rest = query(source_format="smali", offset=first["next_offset"])
        assert full["source"] == first["source"] + "\n" + rest["source"] and not rest["has_more"]
        if api == 30:
            debug = query(source_format="smali", debug_info=True)
            assert ".line 20" in debug["source"] and ".line 20" not in full["source"]
            assert [opcode for _, opcode, _ in expected] == [0xFC, 0xFD, 0xFC]
            assert expected[0][2] == expected[2][2] != expected[1][2]
        source = path.parent / "RoundTrip.smali"
        cls = f".class public {identity.split('->', 1)[0]}\n.super Ljava/lang/Object;\n\n"
        source.write_text(cls + full["source"] + "\n", encoding="utf-8")
        (roundtrip,) = assemble_smali(tmp_path_factory, (source,), api=api)
        assert call_site_instructions(roundtrip.read_bytes(), identity) == expected
    assert path.read_bytes() == original


def test_default_smali_call_sites_from_both_dex041_headers(settings, tmp_path, tmp_path_factory):
    names = ("First", "With Space")
    original = dex041_container(names, call_sites=True)
    path = tmp_path / "dynamic-container.dex"
    path.write_bytes(original)
    settings = replace(
        settings, java_executable="java-must-not-run", smali_home=None, dexlib_home=None
    )
    with closing(DroidAscService(settings)) as service:
        key = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        for name, other, header in zip(
            names, reversed(names), (0, int.from_bytes(original[32:36], "little")), strict=True
        ):
            identity = f"Loracle/{name};->hello()Ljava/lang/String;"
            result = service.query_dex_session(
                key,
                operation="get_method_source",
                method_descriptor=identity,
                offset=0,
                limit=100,
            )
            assert result["status"] == "ok" and result["backend"] == "droidasc", result
            assert result["method_descriptor"] == identity and not result["fell_back"]
            assert (
                f'"value-{name}"' in result["source"] and f'"value-{other}"' not in result["source"]
            )
            assert result["sources"][bool(header)]["logical_header_offset"] == header
            cls = f".class public Loracle/`{name}`;\n.super Ljava/lang/Object;\n\n"
            source = tmp_path / "RoundTrip.smali"
            source.write_text(cls + result["source"] + "\n", encoding="utf-8")
            (roundtrip,) = assemble_smali(tmp_path_factory, (source,), api=30)
            assert call_site_instructions(
                roundtrip.read_bytes(), identity
            ) == call_site_instructions(original, identity, header)
    assert path.read_bytes() == original


def test_smali_does_not_silently_normalize_nan_payload_bits():
    with pytest.raises(DroidAscError, match="exact NaN payload"):
        _float_literal(0x10, 0x7FC00001)
    with pytest.raises(DroidAscError, match="exact NaN payload"):
        _float_literal(0x11, 0xFFF8000000000000)
