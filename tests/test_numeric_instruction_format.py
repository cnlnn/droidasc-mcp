"""Instruction text spelling is opt-in and consistent between instruction tools."""

import struct
from dataclasses import replace

import pytest
from conftest import assemble_smali
from mcp import Client

from droidasc_mcp.server import build_server


@pytest.mark.anyio
async def test_numeric_literal_format_is_advertised_with_hex_default(settings):
    async with Client(build_server(settings)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        for name in ("apk_disassemble_method", "apk_search_method_bodies"):
            field = tools[name].input_schema["properties"]["numeric_literal_format"]
            assert field["enum"] == ["hex", "decimal"] and field["default"] == "hex"
            assert "numeric_literal_format" not in tools[name].input_schema["required"]
            registers = tools[name].input_schema["properties"]["operand_text_format"]
            assert registers["enum"] == ["braced", "flat"] and registers["default"] == "braced"
            assert "operand_text_format" not in tools[name].input_schema["required"]


@pytest.mark.anyio
async def test_search_copies_decimal_disassembly_on_raw_dex(settings, tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("numeric_instruction_format",))
    async with Client(build_server(replace(settings, allowed_roots=(path.parent,)))) as client:

        async def call(name, **args):
            reply = await client.call_tool(name, args)
            assert not reply.is_error, reply
            return reply.structured_content

        loaded = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        scope = {"analysis_id": loaded["analysis_id"]}
        disassemble = "apk_disassemble_method"
        search = "apk_search_method_bodies"
        identity = "Lprobe/Operands;->scalar(I)I"
        original = (await call(disassemble, **scope, method_descriptor=identity))["items"]
        decimal = (
            await call(
                disassemble, **scope, method_descriptor=identity, numeric_literal_format="decimal"
            )
        )["items"]
        assert [row["instruction_offset"] for row in decimal] == [0, 2, 4, 5, 7, 9]
        assert original[0]["instruction"] == "const/16 v0, 0x1234"
        assert original[1]["instruction"] == "const/16 v1, -0x1234"
        assert original[4]["instruction"] == "add-int/lit8 v0, v0, 0x55"
        assert decimal[0]["instruction"] == "const/16 v0, 4660"
        assert decimal[1]["instruction"] == "const/16 v1, -4660"
        assert decimal[4]["instruction"] == "add-int/lit8 v0, v0, 85"
        for before, after in zip(original, decimal, strict=True):
            assert {**after, "instruction": before["instruction"]} == before
        for index in (2, 3, 5):
            assert decimal[index] == original[index]

        for index in (0, 1, 4):
            query = decimal[index]["instruction"]
            assert (await call(search, **scope, query=query))["total"] == 0
            found = await call(search, **scope, query=query, numeric_literal_format="decimal")
            assert found["items"] == [decimal[index]] and found["instruction_scan_complete"]
        hex_result = await call(search, **scope, query="0x1234")
        assert hex_result["items"] == original[:2]
        page = await call(search, **scope, query="4660", numeric_literal_format="decimal", limit=1)
        later = await call(
            search,
            **scope,
            query="4660",
            numeric_literal_format="decimal",
            offset=page["next_offset"],
            limit=1,
        )
        assert page["items"] + later["items"] == decimal[:2] and not later["has_more"]
        assert (await call(search, **scope, query="0x1234", numeric_literal_format="decimal"))[
            "total"
        ] == 0
        strings = {**scope, "method_descriptor": "Lprobe/Operands;->strings()Ljava/lang/String;"}
        assert await call(disassemble, **strings) == await call(
            disassemble, **strings, numeric_literal_format="decimal"
        )
        assert (
            await call(search, **scope, query="literal[a+b].c", numeric_literal_format="decimal")
        )["total"] == 1
        assert (await call("close_artifact", **scope))["closed"]


@pytest.mark.anyio
async def test_flat_field_operands_match_body_search_without_changing_typed_references(
    settings, tmp_path_factory
):
    (path,) = assemble_smali(tmp_path_factory, ("field_operand_format",))
    async with Client(build_server(replace(settings, allowed_roots=(path.parent,)))) as client:

        async def call(tool, **arguments):
            reply = await client.call_tool(tool, arguments)
            assert not reply.is_error, reply
            return reply.structured_content

        loaded = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        scope = {"analysis_id": loaded["analysis_id"]}
        method = {
            **scope,
            "method_descriptor": "Lprobe/Fields;->access(Lprobe/Fields;Loutside/Owner;)V",
        }
        disassemble, search = "apk_disassemble_method", "apk_search_method_bodies"
        mode = {"operand_text_format": "flat"}
        targets = {
            "Lprobe/Fields;->local:I": ("sget v0", "sput v0"),
            "Lprobe/Fields;->wide:J": ("iget-wide v0, v2", "iput-wide v0, v2"),
            "Loutside/Owner;->global:[Ljava/lang/String;": ("sget-object v0", "sput-object v0"),
            "Loutside/Owner;->flag:Z": ("iget-boolean v0, v3", "iput-boolean v0, v3"),
        }
        default = (await call(disassemble, **method))["items"]
        flat = (await call(disassemble, **method, **mode))["items"]
        for n, (target, (read, write)) in enumerate(targets.items()):
            start = n * 2
            owner_name, typ = target.rsplit(":", 1)
            flat_target = owner_name + " " + typ
            assert [row["instruction"] for row in default[start : start + 2]] == [
                f"{read}, {target}",
                f"{write}, {target}",
            ]
            assert flat[start : start + 2] == [
                {**default[start], "instruction": f"{read}, {flat_target}"},
                {**default[start + 1], "instruction": f"{write}, {flat_target}"},
            ]
            assert (await call(search, **scope, query=flat_target))["total"] == 0
            found = await call(search, **scope, query=flat_target, **mode)
            assert found["items"] == flat[start : start + 2]
            assert (await call(search, **scope, query=target))["items"] == default[
                start : start + 2
            ]
            assert (await call(search, **scope, query=target, **mode))["total"] == 0
            exact = await call("apk_find_field_references", **scope, field_descriptor=target)
            assert [
                (row["field_descriptor"], row["access"], row["instruction_offset"])
                for row in exact["items"]
            ] == [
                (target, "read", start * 2),
                (target, "write", (start + 1) * 2),
            ]

        assert default[8:] == flat[8:]
        assert default[8]["instruction"] == 'const-string v1, "probe->literal:I"'
        assert (await call("close_artifact", **scope))["closed"]


@pytest.mark.anyio
async def test_flat_polymorphic_text_keeps_both_encoded_operands(settings, tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("polymorphic_operand_format",))
    raw = path.read_bytes()
    at = raw.index(b"\xfa\x20")
    method_index, registers, prototype_index = struct.unpack_from("<HHH", raw, at + 2)
    assert registers == 0x10 and raw[at + 8 : at + 10] == b"\xfb\x02"
    range_method, first_register, range_prototype = struct.unpack_from("<HHH", raw, at + 10)
    assert range_method == method_index and first_register == 0
    assert range_prototype != prototype_index

    async with Client(build_server(replace(settings, allowed_roots=(path.parent,)))) as client:

        async def call(name, **args):
            reply = await client.call_tool(name, args)
            assert not reply.is_error, reply
            return reply.structured_content

        opened = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        key = {"analysis_id": opened["analysis_id"]}
        selector = {
            **key,
            "method_descriptor": "Loracle/Caller;->root(Ljava/lang/invoke/MethodHandle;)V",
        }
        menu = {"operand_text_format": "flat"}
        dis, search = "apk_disassemble_method", "apk_search_method_bodies"
        before = {r["instruction_offset"]: r for r in (await call(dis, **selector))["items"]}
        after = {r["instruction_offset"]: r for r in (await call(dis, **selector, **menu))["items"]}
        declared = (
            "Ljava/lang/invoke/MethodHandle;->invokeExact([Ljava/lang/Object;)Ljava/lang/Object;"
        )
        expected = {
            2: f"invoke-polymorphic v0, v1, {method_index}, {prototype_index}",
            6: f"invoke-polymorphic/range v0 .. v1 {method_index} {range_prototype}",
        }
        prototypes = {2: (prototype_index, "(I)I"), 6: (range_prototype, "(I)V")}
        assert before.keys() == after.keys()
        for address, original in before.items():
            if address not in expected:
                assert after[address] == original
                continue
            index, prototype = prototypes[address]
            assert declared in original["instruction"] and prototype in original["instruction"]
            assert "polymorphic_operands" not in original
            assert after[address] == {
                **original,
                "instruction": expected[address],
                "polymorphic_operands": {
                    "method_index": method_index,
                    "prototype_index": index,
                    "declared_method_descriptor": declared,
                    "call_site_prototype": prototype,
                    "index_scope": "analyzed_dex",
                },
            }
            assert (await call(search, **key, query=expected[address]))["total"] == 0
            hits = await call(search, **key, **menu, query=expected[address])
            assert hits["items"] == [after[address]] and hits["instruction_scan_complete"]
        first = await call(search, **key, **menu, query="invoke-polymorphic", limit=1)
        assert first["total"] == 2 and first["next_offset"] == 1
        rest = await call(search, **key, **menu, query="invoke-polymorphic", offset=1)
        assert first["items"] + rest["items"] == [after[address] for address in expected]
        assert (await call("close_artifact", **key))["closed"]


@pytest.mark.anyio
async def test_flat_call_operands_are_searchable_without_changing_defaults(
    settings, tmp_path_factory
):
    (path,) = assemble_smali(tmp_path_factory, ("register_list_format",))
    async with Client(build_server(replace(settings, allowed_roots=(path.parent,)))) as client:

        async def call(name, **args):
            reply = await client.call_tool(name, args)
            assert not reply.is_error, reply
            return reply.structured_content

        loaded = await call("load_artifact", path=str(path), max_uncompressed_bytes=1024**2)
        scope = {"analysis_id": loaded["analysis_id"]}
        method = {**scope, "method_descriptor": "Lprobe/Calls;->caller()V"}
        mode = {"operand_text_format": "flat"}
        disassemble = "apk_disassemble_method"
        search = "apk_search_method_bodies"
        default = (await call(disassemble, **method))["items"]
        expected = {
            5: "invoke-static Lprobe/Calls;->target()V",
            8: "invoke-static v0, Lprobe/Calls;->target(I)V",
            11: "invoke-static v4, v3, v2, v1, v0, Lprobe/Calls;->target(I I I I I)V",
            14: "invoke-static/range v0, Lprobe/Calls;->target(I)V",
            17: "invoke-static/range v0 ... v4, Lprobe/Calls;->target(I I I I I)V",
            20: "filled-new-array v2, v0, [I",
            27: "filled-new-array/range v2 ... v4, [I",
        }
        full_query = expected[8]
        assert (await call(search, **scope, query=full_query))["total"] == 0
        flat_hits = (await call(search, **scope, query=full_query, **mode))["items"]
        assert len(flat_hits) == 1 and flat_hits[0]["instruction_offset"] == 8
        flat = (await call(disassemble, **method, **mode))["items"]
        assert flat == [
            {**row, "instruction": expected.get(row["instruction_offset"], row["instruction"])}
            for row in default
        ]
        for row in flat:
            address = row["instruction_offset"]
            if address in expected:
                reply = await call(search, **scope, query=expected[address], **mode)
                assert reply["items"] == [row] and reply["instruction_scan_complete"]
        assert [r["instruction"] for r in default if r["instruction_offset"] == 17] == [
            "invoke-static/range {v0 .. v4}, Lprobe/Calls;->target(IIIII)V"
        ]
        assert (await call(disassemble, **method, operand_text_format="braced"))["items"] == default
        decimal = (await call(disassemble, **method, numeric_literal_format="decimal", **mode))[
            "items"
        ]
        assert decimal[0]["instruction"] == "const/4 v0, 1" and decimal[5] == flat[5]
        first = await call(search, **scope, query="Lprobe/Calls;->target", limit=2, **mode)
        assert first["next_offset"] == 2 and first["total"] == 5
        rest = await call(search, **scope, query="Lprobe/Calls;->target", offset=2, **mode)
        assert first["items"] + rest["items"] == [
            r for r in flat if r["opcode"].startswith("invoke")
        ]
        assert (await call("close_artifact", **scope))["closed"]
