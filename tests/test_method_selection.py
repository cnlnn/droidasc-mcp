"""Name-based method selection must resolve definitions, never guess an overload."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import assemble_smali
from dex041_fixture import dex041_container

from droidasc_mcp.config import Settings
from droidasc_mcp.service import DroidAscService, _normalize_dex_query


@pytest.fixture(scope="module")
def named_methods(tmp_path_factory):
    paths = assemble_smali(tmp_path_factory, ("structure", "selection"))
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(paths[0].parent,),
            java_executable="java-must-not-run",
            smali_home=None,
            dexlib_home=None,
        )
    )
    opened = service.open_dex_session([str(p) for p in paths])
    assert opened["status"] == "ok", opened
    try:
        yield service, paths, opened
    finally:
        service.close()


@pytest.mark.parametrize(
    "operation",
    [
        "disassemble_method",
        "get_method_source",
        "get_method_calls",
        "find_method_refs",
        "get_call_graph",
    ],
)
@pytest.mark.parametrize("one_shot", [False, True])
@pytest.mark.parametrize("class_name", ["structure.Base", "Lstructure.Base;"])
def test_unique_name_matches_exact_method(named_methods, operation, one_shot, class_name):
    service, paths, opened = named_methods

    def run(**selection):
        args = dict(operation=operation, threads=1, offset=0, limit=1, **selection)
        if one_shot:
            return service.analyze_dex([str(p) for p in paths], **args)
        return service.query_dex_session(opened["session_id"], **args)

    named = run(class_name=class_name, method_name="numeric")
    exact = run(method_descriptor="Lstructure/Base;->numeric()I")
    assert named["status"] == exact["status"] == "ok", (named, exact)
    assert named["method_descriptor"] == "Lstructure/Base;->numeric()I"
    assert named["candidate_count"] == 1
    assert named["input_id"] == exact["input_id"] == opened["input_id"]
    assert named["sources"] == exact["sources"] == opened["sources"]
    for key in ("items", "total", "source", "nodes", "edges", "next_offset", "has_more"):
        assert named.get(key) == exact.get(key), key


def test_class_outline_accepts_wrapped_dotted_owner(named_methods):
    service, _, opened = named_methods
    options = {"operation": "get_class_outline", "offset": 0, "limit": 10}
    plain = service.query_dex_session(opened["session_id"], class_name="structure.Base", **options)
    wrapped = service.query_dex_session(
        opened["session_id"], class_name="Lstructure.Base;", **options
    )
    assert wrapped["status"] == plain["status"] == "ok", wrapped
    assert wrapped.pop("query_cache") == {"hit": True, "scope": "exact_query_page"}
    assert wrapped == plain


def test_method_pseudocode_respects_overloads_without_a_jvm(named_methods):
    service, _, opened = named_methods

    def request(fmt="pseudocode", **kwargs):
        return service.query_dex_session(
            opened["session_id"],
            operation="get_method_source",
            source_format=fmt,
            class_name="structure.Base",
            method_name="text",
            **{"offset": 0, "limit": 100, **kwargs},
        )

    assert request()["code"] == "ambiguous_method"
    no_args = "()Ljava/lang/String;"
    strict = request("java", target_descriptor=no_args)
    assert strict["code"] == "java_unavailable" and "source" not in strict
    first = request(target_descriptor=no_args)
    second = request(target_descriptor="(I)Ljava/lang/String;")
    for response in (first, second):
        assert response["status"] == "ok", response
        assert response["format"] == "pseudocode" and response["fell_back"] is False
    assert "MixedCase" in first["source"] and "MixedCase" not in second["source"]
    page = request(target_descriptor=no_args, limit=1)
    tail = request(target_descriptor=no_args, offset=page["next_offset"])
    assert page["source_sha256"] == tail["source_sha256"] == first["source_sha256"]
    assert page["source"] + tail["source"] == first["source"]


def test_overloads_prototype_and_recovery(named_methods):
    service, _, opened = named_methods

    def run(**selection):
        return service.query_dex_session(
            opened["session_id"], operation="disassemble_method", offset=0, limit=1, **selection
        )

    ambiguous = run(class_name="structure.Base", method_name="text")
    assert ambiguous["status"] == "error", ambiguous
    assert ambiguous["code"] == "ambiguous_method"
    assert ambiguous["candidate_count"] == 2
    assert "list_methods" in ambiguous["message"]
    assert "items" not in ambiguous and "method_descriptor" not in ambiguous
    selected = run(
        class_name="Lstructure/Base;", method_name="text", target_descriptor="(I)Ljava/lang/String;"
    )
    assert selected["status"] == "ok", selected
    assert selected["method_descriptor"] == "Lstructure/Base;->text(I)Ljava/lang/String;"
    assert selected["items"][0]["opcode"] == "const-string/jumbo"
    assert selected["has_more"] and selected["next_offset"] == 1
    rest = service.query_dex_session(
        opened["session_id"],
        operation="disassemble_method",
        method_descriptor=selected["method_descriptor"],
        offset=1,
        limit=1,
    )
    assert rest["status"] == "ok" and rest["items"][0]["opcode"] == "return-object"
    for name, prototype in (("missing", None), ("text", "()V"), ("Text", None)):
        missing = run(class_name="structure.Base", method_name=name, target_descriptor=prototype)
        assert missing["code"] == "method_not_found", missing
        assert missing["candidate_count"] == 0
    assert run(class_name="missing.Owner", method_name="text")["code"] == "class_not_found"
    no_code = run(class_name="structure.Base", method_name="empty")
    assert no_code["status"] == "ok" and no_code["total"] == 0


@pytest.mark.parametrize(
    "selection",
    [
        {"method_name": "numeric"},
        {"class_name": "structure.Base", "method_name": ""},
        {"class_name": "structure.Base", "method_name": "num.*"},
        {"class_name": "structure.Base", "method_name": "numeric()I"},
        {"class_name": "structure.Base", "method_name": "numeric", "fuzzy_class": True},
        {"class_name": "structure.Base", "method_name": "numeric", "target_descriptor": "(V)I"},
        {
            "class_name": "structure.Base",
            "method_name": "numeric",
            "method_descriptor": "Lstructure/Base;->numeric()I",
        },
    ],
)
def test_invalid_name_selection_rejected(selection):
    with pytest.raises(ValueError):
        _normalize_dex_query({"operation": "disassemble_method", **selection})


@pytest.mark.parametrize("operation", ["info", "list_methods", "search_refs", "search_members"])
def test_name_not_silently_ignored_by_unrelated_operations(operation):
    with pytest.raises(ValueError, match="method_name"):
        _normalize_dex_query(
            {
                "operation": operation,
                "method_name": "numeric",
                "class_name": "structure.Base",
                "kind": "method",
            }
        )


def test_exact_external_references_remain_supported(named_methods):
    service, _, opened = named_methods
    external = service.query_dex_session(
        opened["session_id"],
        operation="find_method_refs",
        method_descriptor="Lexternal/Root;->external()V",
        offset=0,
        limit=1,
    )
    assert external["status"] == "ok", external


def test_split_external_invoke_identity_without_a_definition(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("first",), api=30)
    service = DroidAscService(
        replace(
            Settings.from_env(),
            allowed_roots=(path.parent,),
            java_executable="java-must-not-run",
            smali_home=None,
            dexlib_home=None,
        )
    )
    try:
        opened = service.open_dex_session([str(path)])
        assert opened["status"] == "ok", opened

        def query(operation, **args):
            return service.query_dex_session(
                opened["session_id"], operation=operation, offset=0, limit=10, **args
            )

        named = {"class_name": "external.Missing", "method_name": "absent"}
        full = {"method_descriptor": "Lexternal/Missing;->absent()V"}
        assert query("find_method_refs", **named)["code"] == "class_not_found"
        assert query("disassemble_method", **named, target_descriptor="()V")["code"] == (
            "class_not_found"
        )
        for indexed in (False, True):
            if indexed:
                assert query("build_xref_index")["status"] == "ok"
            exact = query("find_method_refs", **full)
            split = query("find_method_refs", **named, target_descriptor="()V")
            assert split["status"] == exact["status"] == "ok", (split, exact)
            assert split["selector_resolution"] == "symbolic_method_identity"
            assert split["candidate_count"] == 0 and "dex_entry" not in split
            assert split["items"] == exact["items"]
            assert split["total"] == exact["total"] == 2
            assert all(
                site["target_resolution"] == "not_defined_in_input" for site in split["items"]
            )

        absent_prototype = query(
            "find_method_refs",
            class_name="fixture.Caller",
            method_name="run",
            target_descriptor="(I)V",
        )
        assert absent_prototype["status"] == "ok" and absent_prototype["total"] == 0
        assert absent_prototype["selector_resolution"] == "symbolic_method_identity"
        assert "dex_entry" not in absent_prototype
    finally:
        service.close()


def test_ambiguous_graph_does_not_build_index(named_methods):
    original, paths, _ = named_methods
    service = DroidAscService(original.settings)
    try:
        opened = service.open_dex_session([str(p) for p in paths])
        key = opened["session_id"]
        result = service.query_dex_session(
            key,
            operation="get_call_graph",
            class_name="structure.Base",
            method_name="text",
            offset=0,
            limit=1,
        )
        assert result["code"] == "ambiguous_method", result
        root = Path(service.sessions.entries[key].storage.name)
        assert not (root / "calls.sqlite").exists()
        assert not (root / "xrefs.sqlite").exists()
        assert not service.sessions.entries[key].pages.pages
    finally:
        service.close()


@pytest.mark.parametrize("name", ["<init>", "<clinit>", "\u5904\u7406", "choose"])
def test_special_names_and_array_prototype(named_methods, name):
    service, _, opened = named_methods
    prototype = "([I[[Ljava/lang/String;)Ljava/lang/Object;" if name == "choose" else "()V"
    result = service.query_dex_session(
        opened["session_id"],
        operation="disassemble_method",
        class_name="selection.Methods",
        method_name=name,
        target_descriptor=prototype,
        offset=0,
        limit=100,
    )
    assert result["status"] == "ok", result
    assert result["method_descriptor"] == f"Lselection/Methods;->{name}{prototype}"
    assert result["dex_entry"] == "classes2.dex"


def test_dex040_outline_handoffs_preserve_legal_spaces(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("selection040",), api=30)
    assert path.read_bytes()[:8] == b"dex\n040\0"
    service = DroidAscService(
        replace(
            Settings.from_env(), allowed_roots=(path.parent,), java_executable="java-must-not-run"
        )
    )
    try:
        loaded = service.load_artifact(str(path))
        assert loaded["status"] == "ok", loaded
        key, owner = loaded["analysis_id"], "Lfixture/Selector;"

        def run(operation, **query):
            return service.query_dex_session(
                key, operation=operation, offset=0, limit=200, threads=1, **query
            )

        outline = run("get_class_outline", class_name=owner)
        assert outline["status"] == "ok", outline
        field = next(row for row in outline["items"] if row["name"] == "last result")
        typ = field["type_descriptor"]
        assert typ == "Lfixture/Payload Type;"
        method = next(
            row
            for row in outline["items"]
            if row["name"] == "status check" and row["parameter_types"] == [typ]
        )
        assert run("get_class_outline", class_name=typ)["class_name"] == typ
        ambiguous = run("disassemble_method", class_name=owner, method_name=method["name"])
        assert ambiguous["code"] == "ambiguous_method" and ambiguous["candidate_count"] == 3
        proto = "(" + "".join(method["parameter_types"]) + ")" + method["return_type"]
        named = run(
            "disassemble_method",
            class_name=owner,
            method_name=method["name"],
            target_descriptor=proto,
        )
        identity = run("disassemble_method", method_descriptor=method["descriptor"])
        assert named["status"] == identity["status"] == "ok", (named, identity)
        assert named["method_descriptor"] == method["descriptor"]
        assert named["candidate_count"] == 1
        assert named["items"] == identity["items"]
        assert [(row["opcode"], row["instruction_offset"]) for row in named["items"]] == [
            ("check-cast", 0),
            ("sput-object", 2),
            ("return-object", 4),
        ]
        compact_proto = proto.replace(" ", "")
        compact = run(
            "disassemble_method",
            class_name=owner,
            method_name=method["name"],
            target_descriptor=compact_proto,
        )
        assert [row["opcode"] for row in compact["items"]] == ["return-object"]
        for signature, quoted_type in (
            (named["method_descriptor"], "Lfixture/`Payload Type`;"),
            (compact["method_descriptor"], "Lfixture/PayloadType;"),
        ):
            source = run("get_method_source", method_descriptor=signature, source_format="smali")
            assert source["status"] == "ok" and not source["fell_back"], source
            assert source["method_descriptor"] == signature
            assert f"`status check`({quoted_type}){quoted_type}" in source["source"]
            assert ("sput-object" in source["source"]) == ("`" in quoted_type)
            if "`" in quoted_type:
                assert f"->`last result`:{quoted_type}" in source["source"]
                debug = run(
                    "get_method_source",
                    method_descriptor=signature,
                    source_format="smali",
                    debug_info=True,
                )
                assert ".line 40" in debug["source"] and ".line 40" not in source["source"]
        for name in ("Payload Type", "PayloadType"):
            narrow = run(
                "get_method_source", method_descriptor=f"{owner}->narrow(Lfixture/{name};)V"
            )
            assert narrow["status"] == "ok" and ("check-cast" in narrow["source"]) == (" " in name)
        unaffected = run(
            "get_method_source",
            class_name=owner,
            method_name=method["name"],
            target_descriptor="()I",
            source_format="smali",
        )
        assert unaffected["status"] == "ok", unaffected
        assert unaffected["method_descriptor"].endswith("->status check()I")
        assert "const/4" in unaffected["source"]
        exact_field = run("find_field_refs", field_descriptor=field["descriptor"])
        field_search = run(
            "search_refs",
            kind="field",
            class_name=owner,
            value=field["name"],
            target_descriptor=typ,
        )
        assert exact_field["status"] == field_search["status"] == "ok"
        assert exact_field["items"] == field_search["items"]
        assert [(row["access"], row["opcode"]) for row in exact_field["items"]] == [
            ("read", "sget-object"),
            ("write", "sput-object"),
        ]
        type_refs = run("find_type_refs", type_descriptor=typ, type_relation="operand")
        assert type_refs["status"] == "ok"
        assert [(row["type_descriptor"], row["opcode"]) for row in type_refs["items"]] == [
            (typ, "check-cast"),
            (typ, "check-cast"),
        ]
    finally:
        service.close()


def test_explicit_baksmali_separates_dex040_prototype_collisions(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("selection040",), api=30)
    settings = replace(Settings.from_env(), allowed_roots=(path.parent,), timeout_seconds=60)
    service = DroidAscService(settings)
    try:
        key = service.load_artifact(str(path))["analysis_id"]
        owner = "Lfixture/Selector;"
        name = "status check"
        for typ, expected in (("Payload Type", "check-cast"), ("PayloadType", "return-object")):
            proto = f"(Lfixture/{typ};)Lfixture/{typ};"
            selector = dict(class_name=owner, method_name=name, target_descriptor=proto)
            first = service.query_dex_session(
                key,
                operation="get_method_source",
                source_format="baksmali",
                offset=0,
                limit=1,
                **selector,
            )
            rest = service.query_dex_session(
                key,
                operation="get_method_source",
                source_format="baksmali",
                debug_info=True,
                offset=first["next_offset"],
                limit=100,
                **selector,
            )
            assert first["status"] == rest["status"] == "ok", (first, rest)
            assert first["backend"] == rest["backend"] == "dexlib2-baksmali"
            assert first["format"] == "smali" and first["has_more"] and not rest["has_more"]
            assert not first["debug_info"] and rest["debug_info"]
            assert (
                first["method_descriptor"] == rest["method_descriptor"] == f"{owner}->{name}{proto}"
            )
            reference = f"Lfixture/`{typ}`;" if " " in typ else f"Lfixture/{typ};"
            assert first["source"] == f".method public static `{name}`({reference}){reference}"
            assert expected in rest["source"] and ".method" not in rest["source"]
            assert ("check-cast" in rest["source"]) == (" " in typ)
    finally:
        service.close()


def test_exact_smali_from_later_dex041_header_without_java(settings, tmp_path):
    path = tmp_path / "two.dex"
    path.write_bytes(dex041_container(("First", "With Space")))
    with closing(
        DroidAscService(replace(settings, java_executable="java-must-not-run"))
    ) as service:
        handle = service.load_artifact(str(path), max_uncompressed_bytes=1024**2)["analysis_id"]
        signature = "Loracle/With Space;->hello()Ljava/lang/String;"
        result = service.query_dex_session(
            handle,
            operation="get_method_source",
            method_descriptor=signature,
            source_format="auto",
            offset=0,
            limit=100,
        )
        assert result["status"] == "ok" and result["method_descriptor"] == signature, result
        assert not result["fell_back"] and result["backend"] == "droidasc"
        assert '"value-With Space"' in result["source"] and '"value-First"' not in result["source"]
        assert result["source_view"]["logical_header_offset"] > 0


@pytest.mark.parametrize("character", [" ", "\u00a0", "\u2008", "\u202f", "\U00010437"])
def test_exact_dex_selectors_are_literal(character):
    name = "A" + character + "B"
    typ = f"Lfixture/{name};"
    proto = f"([[{typ}){typ}"
    owner = "Lfixture/Methods;"
    for query in (
        dict(
            operation="disassemble_method",
            class_name=owner,
            method_name=name,
            target_descriptor=proto,
        ),
        dict(operation="get_method_source", method_descriptor=f"{owner}->{name}{proto}"),
        dict(operation="find_field_refs", field_descriptor=f"{owner}->{name}:{typ}"),
        dict(operation="find_type_refs", type_descriptor=typ),
    ):
        normalized = _normalize_dex_query(query.copy())
        assert {key: normalized[key] for key in query} == query


@pytest.mark.parametrize("character", ["\t", "\n", "\r", "\0", "\u2028", ".", ":", "*"])
def test_dex_exact_selectors_keep_rejecting_non_identifier_characters(character):
    name = "A" + character + "B"
    typ = f"Lfixture/{name};"
    owner = "Lfixture/Methods;"
    for query in (
        dict(operation="disassemble_method", class_name=owner, method_name=name),
        dict(operation="disassemble_method", method_descriptor=f"{owner}->{name}()V"),
        dict(
            operation="disassemble_method",
            class_name=owner,
            method_name="test",
            target_descriptor=f"({typ})V",
        ),
        dict(operation="find_field_refs", field_descriptor=f"{owner}->{name}:{typ}"),
        dict(operation="find_type_refs", type_descriptor=typ),
    ):
        with pytest.raises(ValueError):
            _normalize_dex_query(query)


def test_resolution_checks_only_owning_snapshot_and_rejects_directory_disagreement(
    named_methods,
    monkeypatch,
):
    from contextlib import contextmanager

    from droidasc_mcp import native_snapshot
    from droidasc_mcp.native_structure import resolve_method
    from droidasc_mcp.worker_errors import DroidAscError

    service, _, opened = named_methods
    bundle = Path(service.sessions.entries[opened["session_id"]].storage.name) / "analysis.apk"
    original = native_snapshot.query_dex
    calls = []

    @contextmanager
    def checked(bundle, archive, info):
        calls.append(info.filename)
        with original(bundle, archive, info) as dex:
            yield dex

    monkeypatch.setattr(native_snapshot, "query_dex", checked)
    result = resolve_method(bundle, "classes2.dex", "Lselection/Methods;", "<init>")
    assert result["status"] == "ok" and calls == ["classes2.dex"]
    with pytest.raises(DroidAscError, match="directory disagrees"):
        resolve_method(bundle, "classes.dex", "Lselection/Methods;", "<init>")
    missing = service.query_dex_session(
        opened["session_id"],
        operation="get_method_calls",
        class_name="structure.Child",
        method_name="text",
        offset=0,
        limit=100,
    )
    assert missing["code"] == "method_not_found", missing
