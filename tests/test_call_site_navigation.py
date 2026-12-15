from conftest import assemble_smali
from dex041_fixture import dex041_container
from test_call_site_payloads import COMPLEX, load, service_at

ROOT = "Lnavigation/Calls;->root()V"
LEAF = "Lnavigation/Calls;->leaf()V"
UPSTREAM = "Lnavigation/Calls;->upstream()V"


def call(svc, key, operation, **query):
    return svc.query_dex_session(key, operation=operation, **{"offset": 0, "limit": 100, **query})


def search(svc, key, value, **query):
    return call(svc, key, "search_method_bodies", value=value, **query)


def test_call_site_search_is_explicit_and_locates_nested_values(tmp_path_factory):
    (path,) = assemble_smali(tmp_path_factory, ("exact_smali_call_sites",), api=30)
    with service_at(path) as svc:
        key = load(svc, path)
        assert search(svc, key, "LINK MAIN")["total"] == 0
        first = search(svc, key, "LINK MAIN", body_search_scope="call_site", limit=2)
        second = search(
            svc, key, "LINK MAIN", body_search_scope="call_site", offset=first["next_offset"]
        )
        sites = first["items"] + second["items"]
        assert [row["instruction_offset"] for row in sites] == [0, 3, 6]
        assert all(row["call_site_match"] == {"field": "bootstrap"} for row in sites)
        assert (
            first["call_site_search_complete"]
            and second["match_semantics"] == "literal_static_call_site_values"
        )
        expected = {
            "named value": ("annotation_element", 8),
            "quoted": ("argument_value", 8),
            "0xff800000": ("argument_value", 6),
            "range": ("invoked_name", None),
        }
        for value, (field, index) in expected.items():
            found = search(
                svc, key, value, class_name="Ldynamic/Caller;", body_search_scope="call_site"
            )
            (row,) = found["items"]
            assert row["method_descriptor"] == COMPLEX
            assert row["call_site_match"]["field"] == field
            assert row["call_site_match"].get("argument_index") == index
            assert row["instruction_offset"] == 3
        assert (
            search(svc, key, "LINK MAIN", body_search_scope="call_site", case_sensitive=True)[
                "total"
            ]
            == 0
        )


def test_graph_pages_reachable_dynamic_sites_without_creating_bootstrap_edges(
    tmp_path, tmp_path_factory
):
    source = tmp_path / "Calls.smali"
    invoked = '    invoke-custom {}, site("name", ()V, 17)@Lnavigation/Calls;->bootstrap()V\n'
    source.write_text(
        ".class public Lnavigation/Calls;\n.super Ljava/lang/Object;\n"
        ".method public static bootstrap()V\n.locals 0\nreturn-void\n.end method\n"
        ".method public static root()V\n.locals 0\n"
        "invoke-static {}, Lnavigation/Calls;->leaf()V\n" + invoked + "return-void\n.end method\n"
        ".method public static leaf()V\n.locals 0\n" + invoked * 23 + "return-void\n.end method\n"
        ".method public static upstream()V\n.locals 0\n"
        "invoke-static {}, Lnavigation/Calls;->root()V\n" + invoked + "return-void\n.end method\n",
        encoding="ascii",
    )
    (path,) = assemble_smali(tmp_path_factory, (source,), api=28)
    with service_at(path) as svc:
        key = load(svc, path)
        exact = {"method_descriptor": ROOT, "depth": 1}
        outgoing = call(svc, key, "get_method_calls", method_descriptor=ROOT)
        bounded = call(svc, key, "get_call_graph", **exact, direction="outgoing")
        assert bounded["backend"] == "native-dex-frontier"
        assert bounded["dynamic_sites"] == 24 and bounded["unresolved_sites_truncated"]
        assert len(bounded["unresolved_sites"]) == 20
        (direct,) = outgoing["items"]
        assert direct["callee"] == LEAF
        (site,) = outgoing["unresolved_sites"]
        assert site["caller"] == ROOT and site["instruction_offset"] == 3
        assert site["call_site"]["bootstrap"]["reference_descriptor"].endswith("->bootstrap()V")
        assert not any("callee" in row for row in bounded["unresolved_sites"])

        def collect(direction):
            rows, offset = [], 0
            while True:
                page = call(
                    svc,
                    key,
                    "get_call_graph",
                    **exact,
                    direction=direction,
                    graph_format="dynamic",
                    offset=offset,
                    limit=7,
                )
                assert (
                    page["graph_format"] == "dynamic"
                    and page["runtime_target_resolution"] == "not_performed"
                )
                assert page["reference_semantics"] == "static_dynamic_operands"
                assert "edges" not in page and "edge_count" not in page
                rows.extend(page["items"])
                if not page["has_more"]:
                    assert len(rows) == page["total"]
                    break
                assert page["next_offset"] == len(rows) > offset
                offset = page["next_offset"]
            assert all(
                row["call_site"] == site["call_site"] and "callee" not in row for row in rows
            )
            return rows

        initial = collect("outgoing")
        assert len(initial) == 24
        assert {(row["caller"], row["caller_depth"]) for row in initial} == {(ROOT, 0), (LEAF, 1)}
        assert [row["instruction_offset"] for row in initial if row["caller"] == LEAF] == list(
            range(0, 69, 3)
        )
        assert {row["caller"] for row in collect("incoming")} == {ROOT, UPSTREAM}
        assert len(collect("both")) == 25
        edges = call(
            svc, key, "get_call_graph", **exact, direction="outgoing", graph_format="paged"
        )
        assert edges["total"] == 1 and edges["items"][0]["callee"] == LEAF

        assert call(svc, key, "build_xref_index")["status"] == "ok"
        indexed = call(svc, key, "get_method_calls", method_descriptor=ROOT)
        assert indexed["backend"] == "native-dex-index"
        assert indexed["unresolved_sites"] == outgoing["unresolved_sites"]
        assert collect("outgoing") == initial

    with service_at(path, max_output_bytes=8192) as svc:
        key = load(svc, path)
        query = {
            "method_descriptor": ROOT,
            "depth": 1,
            "direction": "outgoing",
            "graph_format": "dynamic",
        }
        first = call(svc, key, "get_call_graph", **query)
        assert first["page_limited_by"] == "response_bytes"
        assert 0 < first["next_offset"] == len(first["items"]) < 24
        rows = first["items"]
        while first["has_more"]:
            first = call(svc, key, "get_call_graph", **query, offset=first["next_offset"])
            rows += first["items"]
        assert rows == initial


def test_call_site_navigation_respects_logical_dex_boundaries(tmp_path):
    path = tmp_path / "multi.dex"
    path.write_bytes(dex041_container(("First", "With Space"), call_sites=True))
    with service_at(path) as svc:
        key = load(svc, path)
        found = search(svc, key, "value-With Space", body_search_scope="call_site")
        (row,) = found["items"]
        method = "Loracle/With Space;->hello()Ljava/lang/String;"
        assert row["method_descriptor"] == method and row["dex_entry"] == "classes2.dex"
        graph = call(svc, key, "get_call_graph", method_descriptor=method, graph_format="dynamic")
        assert graph["total"] == 1 and graph["items"][0]["call_site"] == row["call_site"]
        assert graph["items"][0]["dex_entry"] == row["dex_entry"]
