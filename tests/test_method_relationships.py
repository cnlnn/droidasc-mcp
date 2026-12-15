"""Declared virtual-method navigation over authored, independent DEX members."""

import os
import sys
import zipfile

import pytest
from conftest import assemble_smali
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_integration import http_endpoint as http_endpoint

ROOT = "Lfixture/local/Root;"
MID = "Lfixture/local/Mid;"
SIDE = "Lfixture/local/Side;"
BASE = "Lfixture/local/Base;"
LOCAL = "Lfixture/local/Local;"
ABSTRACT = "Lfixture/remote/AbstractChild;"
CHILD = "Lfixture/remote/Child;"
GRAND = "Lfixture/remote/Grand;"
FORWARDED = "Lfixture/remote/Forwarded;"
OUTSIDE = "Loutside/Missing;"
EXTERNAL_CHILD = "Lfixture/remote/ExternalChild;"
WIDE_CHILDREN = tuple(f"Lfixture/{'expanded' * 15}/Child{i:02d};" for i in range(32))


def write_class(
    root, name, *, base="Ljava/lang/Object;", interfaces=(), flags="public", methods=()
):
    lines = [f".class {flags} {name}", f".super {base}"]
    lines.extend(f".implements {interface}" for interface in interfaces)
    for header, body in methods:
        lines.append(f".method {header}")
        if body:
            lines.extend((".locals 1", *body))
        lines.append(".end method")
    filename = name.rsplit("/", 1)[-1].removesuffix(";") + ".smali"
    (root / filename).write_text("\n".join(lines) + "\n", encoding="ascii")


@pytest.fixture(scope="session")
def relationship_dex_files(tmp_path_factory):
    first = tmp_path_factory.mktemp("relationship-first")
    second = tmp_path_factory.mktemp("relationship-second")
    ret = ("return-void",)
    null = ("const/4 v0, 0x0", "return-object v0")
    abstract_run = (("public abstract run()V", ()),)
    write_class(first, ROOT, flags="public interface abstract", methods=abstract_run)
    write_class(
        first, MID, interfaces=(ROOT,), flags="public interface abstract", methods=abstract_run
    )
    write_class(first, SIDE, interfaces=(ROOT,), flags="public interface abstract")
    write_class(
        first,
        BASE,
        methods=(
            ("public run()V", ret),
            ("public run(I)V", ret),
            ("public cap()V", ret),
            ("hidden()V", ret),
            ("private privateOnly()V", ret),
            ("public static staticOnly()V", ret),
            ("protected bridgeCase()Ljava/lang/Object;", null),
        ),
    )
    write_class(first, LOCAL, base=BASE, methods=(("public hidden()V", ret),))
    write_class(
        second,
        ABSTRACT,
        interfaces=(ROOT,),
        flags="public abstract",
        methods=abstract_run,
    )
    write_class(
        second,
        CHILD,
        base=BASE,
        interfaces=(MID, SIDE),
        methods=(
            ("public run()V", ret),
            ("public run(I)V", ret),
            ("public hidden()V", ret),
            ("public privateOnly()V", ret),
            ("public static staticOnly()V", ret),
            ("public bridgeCase()Ljava/lang/String;", null),
            (
                "public bridge synthetic bridgeCase()Ljava/lang/Object;",
                (
                    f"invoke-virtual {{p0}}, {CHILD}->bridgeCase()Ljava/lang/String;",
                    "move-result-object v0",
                    "return-object v0",
                ),
            ),
        ),
    )
    write_class(second, GRAND, base=CHILD, methods=(("public run()V", ret),))
    write_class(second, FORWARDED, base=LOCAL, methods=(("public hidden()V", ret),))
    write_class(second, EXTERNAL_CHILD, base=OUTSIDE, methods=(("public unresolved()V", ret),))
    for name in WIDE_CHILDREN:
        write_class(second, name, base=BASE, methods=(("public cap()V", ret),))
    return assemble_smali(tmp_path_factory, (first, second))


@pytest.mark.anyio
@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_method_relationship_navigation(
    transport, request, tmp_path, monkeypatch, relationship_dex_files
):
    apk = tmp_path / "relationships.apk"
    dex_paths = []
    with zipfile.ZipFile(apk, "w") as archive:
        for entry, dex in zip(("classes.dex", "classes2.dex"), relationship_dex_files, strict=True):
            source = tmp_path / entry
            source.write_bytes(dex.read_bytes())
            dex_paths.append(str(source))
            archive.write(source, entry)
    monkeypatch.setenv("ASC_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("DROIDASC_MCP_TOOL_PROFILE", "artifact")
    monkeypatch.setenv("DROIDASC_MCP_MAX_OUTPUT_BYTES", "8192")
    endpoint = (
        request.getfixturevalue("http_endpoint")
        if transport == "http"
        else StdioServerParameters(
            command=sys.executable,
            args=["-m", "droidasc_mcp"],
            env={**os.environ, "DROIDASC_MCP_ALLOWED_ROOTS": str(tmp_path)},
        )
    )
    async with Client(endpoint) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        assert "apk_get_method_relationships" in tools

        async def call(name, **params):
            response = await client.call_tool(name, params)
            assert not response.is_error, response
            result = response.structured_content
            assert result["status"] == "ok", result
            return result

        key = (await call("load_artifact", path=str(apk)))["analysis_id"]

        async def relationships(method, **params):
            return await call(
                "apk_get_method_relationships", analysis_id=key, method_descriptor=method, **params
            )

        def confirmed(items):
            return {
                (row["relation"], row["method_descriptor"], row["dex_entry"], row["depth"])
                for row in items
                if row["relation"] in {"overrides", "overridden_by", "implements", "implemented_by"}
            }

        child_method = CHILD + "->run()V"
        unpaged = await relationships(child_method)
        assert (
            unpaged["method_descriptor"] == child_method and unpaged["dex_entry"] == "classes2.dex"
        )
        assert unpaged["scope"] == "supplied_dex_declarations_only"
        assert unpaged["runtime_target_resolution"] == "not_performed"
        assert confirmed(unpaged["items"]) == {
            ("overrides", BASE + "->run()V", "classes.dex", 1),
            ("implements", MID + "->run()V", "classes.dex", 1),
            ("implements", ROOT + "->run()V", "classes.dex", 2),
            ("overridden_by", GRAND + "->run()V", "classes2.dex", 1),
        }
        for tool, params in (
            ("asc_query_dex_session", {"session_id": key}),
            ("asc_analyze_dex", {"dex_paths": dex_paths}),
        ):
            legacy = await call(
                tool,
                operation="get_method_relationships",
                method_descriptor=child_method,
                **params,
            )
            assert legacy["items"] == unpaged["items"]
            assert legacy["scope"] == unpaged["scope"]
        rows, offset = [], 0
        while offset is not None:
            page = await relationships(child_method, offset=offset, limit=2)
            assert page["total"] == unpaged["total"] and page["input_id"] == unpaged["input_id"]
            rows.extend(page["items"])
            offset = page["next_offset"]
            assert offset is None or offset == len(rows)
        assert rows == unpaged["items"]
        assert sum(row.get("method_descriptor") == ROOT + "->run()V" for row in rows) == 1
        assert not (await relationships(child_method, offset=len(rows), limit=1))["items"]

        cap_method = BASE + "->cap()V"
        bounded = await relationships(cap_method)
        assert bounded["page_limited_by"] == "response_bytes"
        assert 0 < len(bounded["items"]) < bounded["total"] == len(WIDE_CHILDREN) + 1
        wide_rows, offset = list(bounded["items"]), bounded["next_offset"]
        while offset is not None:
            assert offset == len(wide_rows)
            page = await relationships(cap_method, offset=offset)
            wide_rows.extend(page["items"])
            offset = page["next_offset"]
        assert [row["type_descriptor"] for row in wide_rows] == [
            *WIDE_CHILDREN,
            "Ljava/lang/Object;",
        ]

        root_rows = (await relationships(ROOT + "->run()V"))["items"]
        assert confirmed(root_rows) == {
            ("overridden_by", MID + "->run()V", "classes.dex", 1),
            ("implemented_by", ABSTRACT + "->run()V", "classes2.dex", 1),
            ("implemented_by", CHILD + "->run()V", "classes2.dex", 2),
            ("implemented_by", GRAND + "->run()V", "classes2.dex", 3),
        }
        assert confirmed((await relationships(CHILD + "->run(I)V"))["items"]) == {
            ("overrides", BASE + "->run(I)V", "classes.dex", 1),
        }
        assert confirmed((await relationships(BASE + "->hidden()V"))["items"]) == {
            ("overridden_by", LOCAL + "->hidden()V", "classes.dex", 1),
            ("overridden_by", FORWARDED + "->hidden()V", "classes2.dex", 2),
        }
        for local in (
            "hidden()V",
            "privateOnly()V",
            "staticOnly()V",
            "bridgeCase()Ljava/lang/String;",
        ):
            assert not confirmed((await relationships(CHILD + "->" + local))["items"])
        assert confirmed(
            (await relationships(CHILD + "->bridgeCase()Ljava/lang/Object;"))["items"]
        ) == {("overrides", BASE + "->bridgeCase()Ljava/lang/Object;", "classes.dex", 1)}

        external_child = await relationships(EXTERNAL_CHILD + "->unresolved()V")
        [external] = [row for row in external_child["items"] if row["type_descriptor"] == OUTSIDE]
        assert external["relation"] == "external_supertype"
        assert external["definition_resolution"] == "external" and external["depth"] == 1
        assert "method_descriptor" not in external and "dex_entry" not in external

        missing_declaration = await relationships(OUTSIDE + "->unresolved()V")
        assert missing_declaration["definition_resolution"] == "external"
        assert not confirmed(missing_declaration["items"])
        assert any(
            row["relation"] == "candidate_override"
            and row["method_descriptor"] == EXTERNAL_CHILD + "->unresolved()V"
            and row["dex_entry"] == "classes2.dex"
            and row["depth"] == 1
            for row in missing_declaration["items"]
        )

        async def rejected(descriptor):
            return await client.call_tool(
                "apk_get_method_relationships",
                {"analysis_id": key, "method_descriptor": descriptor},
            )

        missing_method = CHILD + "->run(J)V"
        missing = (await rejected(missing_method)).structured_content
        assert missing["status"] == "error" and missing["code"] == "method_not_found", missing
        assert not missing.get("items")
        for shortcut in ("run()V", "fixture.remote.Child->run()V"):
            invalid = await rejected(shortcut)
            assert invalid.is_error or (invalid.structured_content or {}).get("status") == "error"
        closed = await client.call_tool("close_artifact", {"analysis_id": key})
        assert not closed.is_error and closed.structured_content["closed"]
