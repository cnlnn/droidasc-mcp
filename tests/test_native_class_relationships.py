import pytest

from droidasc_mcp import native_class_relationships as relationships
from droidasc_mcp.native_dex import InvalidDex


def test_supertype_shortest_distances_distinguish_diamond_from_cycle():
    classes = {
        "Lsample/Leaf;": ("classes2.dex", "Lsample/Parent;", ("Lsample/I;", "Lsample/J;")),
        "Lsample/Parent;": ("classes.dex", "Ljava/lang/Object;", ("Lsample/I;",)),
        "Lsample/I;": ("classes.dex", None, ("Lsample/Common;",)),
        "Lsample/J;": ("classes.dex", None, ("Lsample/Common;",)),
    }
    owner = "Lsample/Leaf;"
    assert relationships._supertype_distances(classes, owner) == {
        "Lsample/Parent;": 1,
        "Lsample/I;": 1,
        "Lsample/J;": 1,
        "Ljava/lang/Object;": 2,
        "Lsample/Common;": 2,
    }
    assert not relationships._supertype_cycle(classes, owner)
    classes["Lsample/Common;"] = ("classes2.dex", None, ("Lsample/I;",))
    assert relationships._supertype_cycle(classes, owner)
    assert owner not in relationships._supertype_distances(classes, owner)


class Enclosure:
    def read(self, definition, selected):
        parent, method, members = definition
        if selected:
            return parent, method, members
        return parent, None, ()


def test_member_and_reverse_edges_dedupe_without_lexical_guess():
    owner = "Lsample/Owner;"
    named = "Lsample/Owner$Named;"
    external = "Lsample/ExternalMember;"
    local = "Lsample/ObfuscatedLocal;"
    unrelated = "Lsample/Owner$NotAChild;"
    classes = {
        owner: ("classes.dex", None, ()),
        named: ("classes.dex", None, ()),
        local: ("classes2.dex", None, ()),
        unrelated: ("classes2.dex", None, ()),
    }
    entries = relationships.ClassRelationships(owner)
    reader = Enclosure()
    entries.add(reader, owner, (None, None, (external, named, named)))
    entries.add(reader, named, (owner, None, ()))
    entries.add(reader, local, (owner, "Lsample/Owner;->run()V", ()))
    entries.add(reader, unrelated, (None, None, ()))
    rows = []
    assert not entries.append_rows(None, classes, rows.append)
    assert rows == [
        {
            "relation": "inner_class",
            "type_descriptor": external,
            "definition_resolution": "external",
        },
        {
            "relation": "inner_class",
            "type_descriptor": local,
            "definition_resolution": "supplied",
            "dex_entry": "classes2.dex",
        },
        {
            "relation": "inner_class",
            "type_descriptor": named,
            "definition_resolution": "supplied",
            "dex_entry": "classes.dex",
        },
    ]


@pytest.mark.parametrize("declared", [False, True])
def test_enclosing_method_resolution_requires_the_full_declaration(monkeypatch, declared):
    owner, outer = "Lsample/Selected;", "Lsample/Outer;"
    method = outer + "->run(Ljava/lang/String;)V"
    classes = {owner: ("classes.dex", None, ()), outer: ("classes2.dex", None, ())}
    entries = relationships.ClassRelationships(owner)
    entries.add(Enclosure(), owner, (outer, method, ()))

    def defines(bundle, entry, candidate_owner, descriptor):
        assert (bundle, entry, candidate_owner, descriptor) == (
            "bundle",
            "classes2.dex",
            outer,
            method,
        )
        return declared

    monkeypatch.setattr(relationships, "_defines_method", defines)
    rows = []
    assert not entries.append_rows("bundle", classes, rows.append)
    assert rows[0] == {
        "relation": "enclosing_class",
        "type_descriptor": outer,
        "definition_resolution": "supplied",
        "dex_entry": "classes2.dex",
    }
    resolution = {"definition_resolution": "external"}
    if declared:
        resolution = {"definition_resolution": "supplied", "dex_entry": "classes2.dex"}
    assert rows[1] == {
        "relation": "enclosing_method",
        "type_descriptor": outer,
        "method_descriptor": method,
        **resolution,
    }


def test_selected_self_enclosure_is_not_reported_as_a_relationship():
    owner = "Lsample/Owner;"
    entries = relationships.ClassRelationships(owner)
    with pytest.raises(InvalidDex, match="Self-referential"):
        entries.add(Enclosure(), owner, (owner, None, ()))
