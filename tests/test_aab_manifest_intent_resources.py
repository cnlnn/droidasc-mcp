"""AAB intent resources are tied to compiled types and the selected module."""

import hashlib
import zipfile
import zlib

import pytest
from mcp import Client
from test_aab_proto_manifest import ANDROID, FORMAT, call, element, embedded
from test_aab_resource_ids import config_value, record, scalar

from droidasc_mcp.server import build_server

PACKAGE = "fixture.intents"
HOST_ID = 0x7F010000
SELECTOR = f"0x{HOST_ID:08x}"
RAW = "@string/display_host"


def manifest():
    def attribute(name, compiled=None):
        body = embedded(1, ANDROID) + embedded(2, name) + embedded(3, RAW)
        return embedded(4, body + (embedded(6, compiled) if compiled is not None else b""))

    ref = embedded(1, scalar(HOST_ID, field=2) + embedded(3, f"{PACKAGE}:string/host"))
    literal = embedded(2, embedded(1, RAW))
    data = embedded(
        1,
        embedded(3, "data")
        + attribute("host", ref)
        + attribute("pathPrefix", literal)
        + attribute("scheme"),
    )
    intent = element("intent-filter", children=(data,))
    activity = element("activity", [(ANDROID, "name", ".Main")], (intent,))
    app = element("application", children=(activity,))
    return element("manifest", [("", "package", PACKAGE)], (app,), namespace=True)


def table(host):
    def string(number, name, value):
        return record(number, name) + config_value(embedded(2, embedded(1, value)))

    entries = string(0, "host", host), string(1, "display_host", "name-only.invalid")
    return embedded(2, record(127, PACKAGE, record(1, "string", *entries)))


def fixture(path, tables):
    proto = manifest()
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for module, data in tables.items():
            archive.writestr(f"{module}/manifest/AndroidManifest.xml", proto)
            if data is not None:
                archive.writestr(f"{module}/resources.pb", data)
    return path


def paging_fixture(path, values):
    activities = "".join(
        f'<activity android:name=".{name}"><intent-filter>'
        f'<data android:host="@string/{name}"/></intent-filter></activity>'
        for name in values
    )
    xml = (
        f'<manifest xmlns:android="{ANDROID}" package="{PACKAGE}">'
        f"<application>{activities}</application></manifest>"
    )
    entries = [
        record(number, name) + config_value(embedded(2, embedded(1, value)))
        for number, (name, value) in enumerate(values.items())
    ]
    resource_table = embedded(2, record(127, PACKAGE, record(1, "string", *entries)))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("base/manifest/AndroidManifest.xml", xml)
        archive.writestr("base/resources.pb", resource_table)
    return hashlib.sha256(resource_table).hexdigest()


@pytest.mark.anyio
async def test_aab_intent_uses_compiled_id_and_exact_selected_module_table(settings, tmp_path):
    hosts = {"base": "base.example", "feature": "feature.example"}
    tables = {module: table(value) for module, value in hosts.items()}
    path = fixture(tmp_path / "intents.aab", tables)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    async with Client(build_server(settings)) as client:
        loaded = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=4096
        )
        key = {"analysis_id": loaded["analysis_id"]}
        for module, value in hosts.items():
            args = {**key, "module": module}
            ordinary = await call(client, "apk_get_manifest", **args)
            enriched = await call(client, "apk_get_manifest", **args, resolve_intent_resources=True)
            assert enriched["status"] == "ok" and enriched["xml_format"] == FORMAT
            assert enriched["artifact_sha256"] == original
            assert enriched["module"] == module
            assert enriched["entry"]["path"] == f"{module}/manifest/AndroidManifest.xml"
            assert enriched["intent_resource_scope"] == "declared_in_artifact_table"
            assert enriched["resource_values_resolved"] is False

            origin = enriched["intent_resource_table"]
            assert origin["status"] == "ok" and origin["module"] == module
            assert origin["entry"]["path"] == f"{module}/resources.pb"
            assert origin["entry"]["crc32"] == f"{zlib.crc32(tables[module]):08x}"
            assert origin["crc_verified"] is True
            assert origin["table_sha256"] == hashlib.sha256(tables[module]).hexdigest()
            assert set(enriched["intent_resource_lookups"]) == {SELECTOR}
            lookup = enriched["intent_resource_lookups"][SELECTOR]
            assert lookup["status"] == "resolved_default" and lookup["symbol_name"] == (
                f"{PACKAGE}:string/host"
            )
            assert len(lookup["candidates"]) == 1
            candidate = lookup["candidates"][0]
            assert candidate["value"] == value and candidate["kind"] == "string"
            assert candidate["configuration"]["qualifiers"] == {}

            plain_filter = ordinary["items"][0]["intent_filters"][0]
            enriched_filter = enriched["items"][0]["intent_filters"][0]
            assert enriched_filter["resource_evidence"] == [
                {
                    "attribute": "host",
                    "data_index": 0,
                    "raw": RAW,
                    "selector": SELECTOR,
                    "status": "resolved_default",
                }
            ]
            assert {k: v for k, v in enriched_filter.items() if k != "resource_evidence"} == (
                plain_filter
            )
            assert plain_filter["data"] == [
                {f"{{{ANDROID}}}{attr}": RAW for attr in ("host", "pathPrefix", "scheme")}
            ]
            assert not any(k.startswith("intent_resource_") for k in ordinary)
            assert (await call(client, "apk_get_manifest", **args)) == ordinary
        assert (await call(client, "close_artifact", **key))["closed"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("local", "code"),
    [(None, "resource_table_not_found"), (b"\x10\x7f", "invalid_resource_table")],
    ids=["missing", "corrupt"],
)
async def test_aab_intent_does_not_fall_back_to_another_module(settings, tmp_path, local, code):
    path = fixture(tmp_path / "unavailable.aab", {"base": local, "feature": table("not-local")})
    async with Client(build_server(settings)) as client:
        loaded = await call(
            client, "load_artifact", path=str(path), module="*", max_uncompressed_bytes=4096
        )
        key = {"analysis_id": loaded["analysis_id"]}
        enriched = await call(
            client, "apk_get_manifest", **key, module="base", resolve_intent_resources=True
        )
        assert enriched["status"] == "ok" and enriched["xml_format"] == FORMAT
        result = enriched["intent_resource_table"]
        assert (result["status"], result["module"], result["code"]) == ("unavailable", "base", code)
        if local is None:
            assert "entry" not in result and "table_sha256" not in result
        else:
            assert result["entry"]["path"] == "base/resources.pb"
            assert result["table_sha256"] == hashlib.sha256(local).hexdigest()
            assert result["crc_verified"] is True
        assert enriched["intent_resource_lookups"] == {}
        assert enriched["items"][0]["intent_filters"][0]["resource_evidence"] == [
            {
                "attribute": "host",
                "data_index": 0,
                "raw": RAW,
                "selector": SELECTOR,
                "status": "unresolved",
                "code": code,
            }
        ]
        ordinary = await call(client, "apk_get_manifest", **key, module="base")
        assert ordinary["status"] == "ok" and "intent_resource_table" not in ordinary
        assert (await call(client, "close_artifact", **key))["closed"]


@pytest.mark.anyio
@pytest.mark.parametrize("oversize", [False, True], ids=["combined-overflow", "oversize-selector"])
async def test_aab_intent_response_budget_preserves_later_components(settings, tmp_path, oversize):
    first_value = "a" * ((300 if oversize else 140) * 1024)
    second_value = "second.example" if oversize else "b" * (140 * 1024)
    path = tmp_path / "bounded-intents.aab"
    expected = paging_fixture(path, {"first": first_value, "second": second_value})
    async with Client(build_server(settings)) as client:
        loaded = await call(client, "load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": loaded["analysis_id"]}
        args = {**key, "limit": 2, "resolve_intent_resources": True, "structured_only": True}
        first = await call(client, "apk_get_manifest", **args)
        assert first["status"] == "ok" and first["total"] == 2
        assert first["has_more"] and first["next_offset"] == 1
        assert first["page_limited_by"] == "response_bytes"
        assert first["intent_resource_table"]["table_sha256"] == expected
        (component,) = first["items"]
        assert component["name"] == f"{PACKAGE}.first"
        (evidence,) = component["intent_filters"][0]["resource_evidence"]
        assert evidence["raw"] == "@string/first" and evidence["attribute"] == "host"
        if oversize:
            assert (evidence["status"], evidence["code"]) == ("unresolved", "response_limit")
        else:
            assert first["intent_resource_table"]["status"] == "ok"
            assert evidence["status"] == "resolved_default"
            assert set(first["intent_resource_lookups"]) == {f"{PACKAGE}:string/first"}
            lookup = first["intent_resource_lookups"][evidence["selector"]]
            assert lookup["candidates"][0]["value"] == first_value

        second = await call(client, "apk_get_manifest", **args, offset=first["next_offset"])
        assert second["status"] == "ok" and not second["has_more"]
        assert second["next_offset"] is None and second["offset"] == 1
        assert second["intent_resource_table"]["table_sha256"] == expected
        assert second["intent_resource_table"]["status"] == "ok"
        (component,) = second["items"]
        assert component["name"] == f"{PACKAGE}.second"
        (evidence,) = component["intent_filters"][0]["resource_evidence"]
        assert evidence["status"] == "resolved_default"
        assert set(second["intent_resource_lookups"]) == {f"{PACKAGE}:string/second"}
        lookup = second["intent_resource_lookups"][evidence["selector"]]
        assert lookup["candidates"][0]["value"] == second_value
        assert (await call(client, "close_artifact", **key))["closed"]
