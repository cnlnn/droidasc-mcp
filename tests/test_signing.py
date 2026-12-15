"""Signing-container parsing is intentionally independent of APK signature validity."""

import datetime
import hashlib
import io
import struct
import zipfile
from dataclasses import replace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from mcp import Client

from droidasc_mcp.config import Settings
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService


@pytest.fixture(scope="module")
def certificates():
    rows = []
    for name in ("First synthetic signer", "Second synthetic signer"):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        rows.append((key, cert))
    return rows


def unsigned(entries=()):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("assets/data", b"original payload")
        for name, data in entries:
            archive.writestr(name, data)
    return stream.getvalue()


def lp(data):
    return struct.pack("<I", len(data)) + data


def scheme_value(
    certificates, v3=False, signed_suffix=b"", *, signed_sdk=(28, 0x7FFFFFFF), outer_sdk=None
):
    rows = []
    sdk = struct.pack("<II", *signed_sdk) if v3 else b""
    outer = struct.pack("<II", *outer_sdk) if outer_sdk is not None else sdk
    for _, cert in certificates:
        signed = (
            lp(b"")
            + lp(lp(cert.public_bytes(serialization.Encoding.DER)))
            + sdk
            + lp(b"")
            + signed_suffix
        )
        # Empty signatures deliberately establish that inventory is not verification.
        rows.append(lp(lp(signed) + outer + lp(b"") + lp(b"")))
    return lp(b"".join(rows))


def with_block(data, pairs):
    central = struct.unpack_from("<I", data, len(data) - 6)[0]
    encoded = b"".join(
        struct.pack("<QI", len(value) + 4, identifier) + value for identifier, value in pairs
    )
    size = len(encoded) + 24
    block = struct.pack("<Q", size) + encoded + struct.pack("<Q", size) + b"APK Sig Block 42"
    result = bytearray(data[:central] + block + data[central:])
    struct.pack_into("<I", result, len(result) - 6, central + len(block))
    return bytes(result)


@pytest.fixture
def signing_service(tmp_path):
    service = DroidAscService(
        replace(Settings.from_env(), allowed_roots=(tmp_path,), timeout_seconds=30)
    )
    try:
        yield service
    finally:
        service.close()


def inspect(service, tmp_path, data):
    path = tmp_path / "signatures.apk"
    path.write_bytes(data)
    result = service.query_archive(str(path), operation="signing_inventory")
    assert result["apk_sha256"] == hashlib.sha256(data).hexdigest()
    assert path.read_bytes() == data
    return result


def test_unsigned_and_v1_certificate_bag(signing_service, tmp_path, certificates):
    result = inspect(signing_service, tmp_path, unsigned())
    assert result["status"] == "ok" and all(
        not row["container_present"] for row in result["schemes"]
    )
    key, cert = certificates[0]
    blob = (
        pkcs7.PKCS7SignatureBuilder()
        .set_data(b"synthetic SF data")
        .add_signer(cert, key, hashes.SHA256())
        .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    )
    result = inspect(signing_service, tmp_path, unsigned([("META-INF/TEST.RSA", blob)]))
    v1 = result["schemes"][0]
    assert (
        v1["container_present"]
        and v1["containers"][0]["certificates"][0]["sha256"]
        == cert.fingerprint(hashes.SHA256()).hex()
    )
    assert v1["certificate_role"] == "pkcs7_certificate_bag_not_resolved_signer_identity"
    assert result["cryptographic_verification"] == "not_performed"
    assert result["certificate_trust"] == "not_evaluated"


@pytest.mark.anyio
async def test_signing_verification_is_explicit_and_reports_missing_backend(settings, tmp_path):
    apk = tmp_path / "signatures.apk"
    apk.write_bytes(unsigned())
    jar = tmp_path / "library.jar"
    jar.write_bytes(unsigned())
    async with Client(build_server(replace(settings, apksigner_jar=None))) as client:
        for path in (apk, jar):
            opened = await client.call_tool(
                "load_artifact", {"path": str(path), "max_uncompressed_bytes": 1024**2}
            )
            assert not opened.is_error and opened.structured_content["status"] == "ok"
            key = {"analysis_id": opened.structured_content["analysis_id"]}
            default = await client.call_tool("apk_get_signing_info", key)
            assert not default.is_error and "verification" not in default.structured_content
            assert default.structured_content["cryptographic_verification"] == "not_performed"
            assert default.structured_content["v4_sidecar"] == "not_inspected"
            invalid = await client.call_tool(
                "apk_get_signing_info", {**key, "verify": True, "min_sdk": 35, "max_sdk": 24}
            )
            assert invalid.structured_content["code"] == "invalid_query"
            result = await client.call_tool("apk_get_signing_info", {**key, "verify": True})
            assert not result.is_error
            output = result.structured_content
            if path.suffix == ".jar":
                assert output["status"] == "not_applicable"
                assert output["code"] == "signature_verification_not_applicable"
            else:
                assert output["cryptographic_verification"] == "indeterminate"
                assert output["apk_content_integrity"] == "not_verified"
                assert output["verification"]["code"] == "backend_unavailable"
            assert (await client.call_tool("close_artifact", key)).structured_content["closed"]


@pytest.mark.anyio
async def test_v4_sidecar_is_opt_in_and_scoped(settings, tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    apk = root / "unsigned.apk"
    apk.write_bytes(unsigned())
    sidecar = root / "unsigned.apk.idsig"
    sidecar.write_bytes(b"test sidecar")
    directory = root / "directory.idsig"
    directory.mkdir()
    oversized = root / "oversized.idsig"
    with oversized.open("wb") as stream:
        stream.truncate(settings.max_apk_bytes + 1)
    outside = tmp_path / "outside.idsig"
    outside.write_bytes(b"outside")
    symlink = root / "escape.idsig"
    symlink.symlink_to(outside)
    async with Client(
        build_server(replace(settings, allowed_roots=(root,), apksigner_jar=None))
    ) as client:
        opened = await client.call_tool(
            "load_artifact", {"path": str(apk), "max_uncompressed_bytes": 1024**2}
        )
        key = {"analysis_id": opened.structured_content["analysis_id"]}

        async def signing(**options):
            reply = await client.call_tool("apk_get_signing_info", {**key, **options})
            assert not reply.is_error
            return reply.structured_content

        assert (await signing(verify=True))["v4_sidecar"] == "not_inspected"
        options = {"verify": True, "v4_signature_path": str(sidecar)}
        assert (await signing(v4_signature_path=str(sidecar)))["code"] == "invalid_query"
        assert (await signing(**options, max_sdk=29))["code"] == "invalid_query"
        for invalid in (outside, symlink, apk, directory, root / "missing.idsig"):
            result = await signing(verify=True, v4_signature_path=str(invalid))
            assert result["code"] == "invalid_v4_signature_path"
        assert (await signing(verify=True, v4_signature_path=str(oversized)))["code"] == (
            "v4_signature_size_limit"
        )
        result = await signing(**options, min_sdk=30)
        assert result["cryptographic_verification"] == result["v4_sidecar"] == "indeterminate"
        assert result["certificate_trust"] == "not_evaluated"
        assert result["verification"]["code"] == "backend_unavailable"
        assert result["verification"]["v4_signature"] == {
            "sha256": hashlib.sha256(sidecar.read_bytes()).hexdigest(),
            "size_bytes": sidecar.stat().st_size,
        }
        assert (await client.call_tool("close_artifact", key)).structured_content["closed"]


@pytest.mark.parametrize("scheme,identifier", [("v2", 0x7109871A), ("v3", 0xF05368C0)])
def test_scheme_multisigner_metadata_is_unverified(
    signing_service, tmp_path, certificates, scheme, identifier
):
    data = with_block(unsigned(), [(identifier, scheme_value(certificates, v3=scheme == "v3"))])
    result = inspect(signing_service, tmp_path, data)
    assert result["status"] == "ok", result
    row = next(row for row in result["schemes"] if row["scheme"] == scheme)
    assert len(row["signers"]) == 2
    assert [r["certificates"][0]["sha256"] for r in row["signers"]] == [
        cert.fingerprint(hashes.SHA256()).hex() for _, cert in certificates
    ]
    assert result["apk_content_integrity"] == "not_verified"
    tampered = data.replace(b"original payload", b"modified payload")
    again = inspect(signing_service, tmp_path, tampered)
    assert again["schemes"] == result["schemes"] and again["apk_sha256"] != result["apk_sha256"]


@pytest.mark.parametrize(
    "pairs",
    [
        [(0x7109871A, b"\x01")],
        [(0x7109871A, lp(b""))],
        [(0x7109871A, b""), (0x7109871A, b"")],
        [(0x1B93AD61, b"invalid v3.1")],
    ],
)
def test_malformed_is_partial_not_unsigned(signing_service, tmp_path, pairs):
    result = inspect(signing_service, tmp_path, with_block(unsigned(), pairs))
    assert result["status"] == "partial" and result["diagnostics"]
    assert result["cryptographic_verification"] == "not_performed"


def test_v31_rotated_signer_inventory_is_separate_and_unverified(
    signing_service, tmp_path, certificates
):
    old = scheme_value(certificates[:1], v3=True, signed_sdk=(28, 32))
    rotated = scheme_value(certificates[1:], v3=True, signed_sdk=(33, 0x7FFFFFFF))
    result = inspect(
        signing_service,
        tmp_path,
        with_block(unsigned(), [(0xF05368C0, old), (0x1B93AD61, rotated)]),
    )
    assert result["status"] == "ok" and not result["diagnostics"]
    schemes = {row["scheme"]: row for row in result["schemes"]}
    for scheme, (_, certificate), bounds in zip(
        ("v3", "v3.1"), certificates, ((28, 32), (33, 0x7FFFFFFF)), strict=True
    ):
        assert schemes[scheme]["container_present"]
        (signer,) = schemes[scheme]["signers"]
        assert (signer["min_sdk"], signer["max_sdk"]) == bounds
        assert (
            signer["certificates"][0]["sha256"]
            == hashlib.sha256(certificate.public_bytes(serialization.Encoding.DER)).hexdigest()
        )
        assert signer["rotation_lineage"] == "not_parsed_or_verified"
    assert result["cryptographic_verification"] == "not_performed"
    assert result["apk_content_integrity"] == "not_verified"
    assert result["certificate_trust"] == "not_evaluated"


@pytest.mark.parametrize(
    "signed_sdk, outer_sdk, message",
    [
        ((33, 42), (32, 42), "Signer SDK ranges disagree"),
        ((33, 42), (33, 43), "Signer SDK ranges disagree"),
        ((42, 33), (42, 33), "Signer SDK range is invalid"),
        ((33, 0x80000000), (33, 0x80000000), "Signer SDK range is invalid"),
    ],
)
def test_v31_invalid_sdk_ranges_preserve_block_and_v3_evidence(
    signing_service, tmp_path, certificates, signed_sdk, outer_sdk, message
):
    old = scheme_value(certificates[:1], v3=True, signed_sdk=(28, 32))
    rotated = scheme_value(certificates[1:], v3=True, signed_sdk=signed_sdk, outer_sdk=outer_sdk)
    result = inspect(
        signing_service,
        tmp_path,
        with_block(unsigned(), [(0xF05368C0, old), (0x1B93AD61, rotated)]),
    )
    assert result["status"] == "partial" and result["cryptographic_verification"] == "not_performed"
    assert result["diagnostics"] == [
        {"scheme": "v3.1", "code": "invalid_signing_block", "message": message}
    ]
    v3, v31 = result["schemes"][2:]
    assert len(v3["signers"]) == 1
    assert v31 == {"scheme": "v3.1", "container_present": True, "certificate_extraction": "error"}


def test_invalid_v1_and_unknown_signing_pair(signing_service, tmp_path):
    result = inspect(signing_service, tmp_path, unsigned([("META-INF/BROKEN.RSA", b"invalid")]))
    assert result["status"] == "partial" and result["schemes"][0]["container_present"]
    result = inspect(signing_service, tmp_path, with_block(unsigned(), [(0x42726577, b"padding")]))
    assert result["status"] == "ok" and result["unknown_signing_block_ids"] == ["0x42726577"]


@pytest.mark.parametrize(
    "v3,suffix,expected",
    [
        (False, lp(b""), "ok"),
        (False, lp(b"unexpected"), "partial"),
        (False, b"\x00", "partial"),
        (False, lp(b"") + lp(b""), "partial"),
        (True, lp(b""), "partial"),
    ],
)
def test_apksig_v2_empty_extension_is_not_arbitrary_trailing_data(
    signing_service, tmp_path, certificates, v3, suffix, expected
):
    identifier = 0xF05368C0 if v3 else 0x7109871A
    data = with_block(
        unsigned(), [(identifier, scheme_value(certificates, v3=v3, signed_suffix=suffix))]
    )
    result = inspect(signing_service, tmp_path, data)
    assert result["status"] == expected, result
    row = next(row for row in result["schemes"] if row["scheme"] == ("v3" if v3 else "v2"))
    assert row["container_present"]
    if expected == "ok":
        assert len(row["signers"]) == len(certificates)
    else:
        assert row["certificate_extraction"] == "error"
