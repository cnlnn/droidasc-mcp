import hashlib
import zipfile
from contextlib import closing
from dataclasses import replace

import pytest
from mcp import Client

from droidasc_mcp.config import Settings
from droidasc_mcp.server import build_server
from droidasc_mcp.service import DroidAscService

DEVICE = {
    "sdkVersion": 32,
    "screenDensity": 320,
    "supportedAbis": ["arm64-v8a", "armeabi-v7a"],
    "supportedLocales": ["fr-FR"],
}
MASTER = "splits/base-master.apk"
FEATURE = "splits/extra-master.apk"
ARM = "splits/base-arm64_v8a.apk"
X86 = "splits/base-x86_64.apk"
FR = "splits/base-fr.apk"
EN = "splits/base-en.apk"


def varint(number):
    prefix = bytearray()
    while number >= 0x80:
        prefix.append((number & 0x7F) | 0x80)
        number >>= 7
    return bytes(prefix) + bytes([number])


def field(number, value):
    if isinstance(value, int):
        return varint(number * 8) + varint(value)
    if isinstance(value, str):
        value = value.encode()
    return varint(number * 8 + 2) + varint(len(value)) + value


def apk(path, targeting=b""):
    metadata = field(1, path.rsplit("/", 1)[-1].removesuffix(".apk"))
    return field(
        2, field(1, targeting) + field(2, path) + field(3, metadata + field(2, not targeting))
    )


def contents(master=MASTER):
    # BuildApksResult wire fixture: one SDK 28+ variant, one on-demand module.
    def abi(value, alternative):
        return field(1, field(1, field(1, value)) + field(2, field(1, alternative)))

    def language(value, alternative):
        return field(3, field(1, value) + field(2, alternative))

    def module(name, delivery, *apks):
        return field(2, field(1, field(1, name) + field(6, delivery)) + b"".join(apks))

    sdk_targeting = field(1, field(1, field(1, field(1, 28))))
    base = module(
        "base",
        1,
        apk(master),
        apk(ARM, abi(3, 5)),
        apk(X86, abi(5, 3)),
        apk(FR, language("fr", "en")),
        apk(EN, language("en", "fr")),
    )
    return field(4, "example.splits") + field(
        1, field(1, sdk_targeting) + base + module("extra", 2, apk(FEATURE))
    )


def write_set(path, raw, *, missing=None, json_toc=False):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        if raw is not None:
            archive.writestr("toc.pb", raw)
        if json_toc:
            archive.writestr("toc.json", b"{}")
        for entry in (MASTER, FEATURE, ARM, X86, FR, EN):
            if entry != missing:
                # The selector does not read or verify children until they are opened.
                archive.writestr(entry, b"selection does not open this content")
    return raw


@pytest.fixture
def bundletool(tmp_path):
    settings = Settings.from_env()
    if not settings.bundletool_jar or not settings.bundletool_jar.is_file():
        pytest.skip("Configure DROIDASC_MCP_BUNDLETOOL_JAR and JDK 17+ for integration")
    return replace(settings, allowed_roots=(tmp_path,))


def test_device_split_selection_reports_unsupported_input_and_missing_backend(tmp_path):
    normal = tmp_path / "normal.apks"
    missing = tmp_path / "old.apks"
    xapk = tmp_path / "similar.xapk"
    json_only = tmp_path / "json.apks"
    ambiguous = tmp_path / "ambiguous.apks"
    write_set(normal, contents())
    write_set(missing, None)
    write_set(xapk, contents())
    write_set(json_only, None, json_toc=True)
    write_set(ambiguous, contents(), json_toc=True)
    settings = replace(Settings.from_env(), allowed_roots=(tmp_path,), bundletool_jar=None)
    with closing(DroidAscService(settings)) as service:
        for path, expected in (
            (normal, "backend_unavailable"),
            (missing, "apks_toc_missing"),
            (xapk, "device_splits_not_applicable"),
            (json_only, "apks_toc_format_unsupported"),
            (ambiguous, "invalid_apks_toc"),
        ):
            handle = service.load_artifact(str(path))
            selection = service.query_artifact(
                handle["analysis_id"], operation="device_splits", device_spec=DEVICE
            )
            assert selection["code"] == expected and "paths" not in selection
            assert service.close_artifact(handle["analysis_id"])["closed"]


@pytest.mark.anyio
async def test_device_selection_matches_profiles_and_requires_valid_toc(tmp_path, bundletool):
    apks = tmp_path / "normal.apks"
    raw = write_set(apks, contents())
    unsafe = tmp_path / "unsafe.apks"
    write_set(unsafe, contents("/" + MASTER))
    missing = tmp_path / "missing.apks"
    write_set(missing, contents(), missing=ARM)
    async with Client(build_server(bundletool)) as client:

        async def call(tool, **args):
            response = await client.call_tool(tool, args)
            assert not response.is_error, response
            return response.structured_content

        opened = await call("load_artifact", path=str(apks))
        handle = {"analysis_id": opened["analysis_id"]}

        async def select(spec=DEVICE, **opts):
            return await call("apk_select_device_splits", **handle, device_spec=spec, **opts)

        selected = await select()
        assert selected["status"] == "ok", selected
        assert set(selected["paths"]) == {MASTER, ARM, FR}
        assert selected["selected_count"] == 3 and selected["toc_entry"] == "toc.pb"
        assert selected["toc_sha256"] == hashlib.sha256(raw).hexdigest()
        assert selected["artifact_sha256"] == opened["sha256"]
        assert (
            selected["backend_sha256"]
            == hashlib.sha256(bundletool.bundletool_jar.read_bytes()).hexdigest()
        )
        android_x86 = {**DEVICE, "supportedAbis": ["x86_64"], "supportedLocales": ["en-US"]}
        other = await select(android_x86, modules=["base", "extra"])
        assert set(other["paths"]) == {MASTER, X86, EN, FEATURE}
        assert other["device_spec_sha256"] != selected["device_spec_sha256"]
        assert (await select({**DEVICE, "sdkVersion": 27}))["code"] == "no_compatible_splits"
        assert (await select({"sdkVersion": 32}))["code"] == "invalid_device_spec"
        assert (await select(modules=["_ALL_", "base"]))["code"] == "invalid_split_modules"

        for malformed, code in ((unsafe, "invalid_apks_toc"), (missing, "split_not_found")):
            bad = await call("load_artifact", path=str(malformed))
            result = await call(
                "apk_select_device_splits", analysis_id=bad["analysis_id"], device_spec=DEVICE
            )
            assert result["code"] == code and "paths" not in result
            await call("close_artifact", analysis_id=bad["analysis_id"])
