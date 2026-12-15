import pytest

from droidasc_mcp import native_method_relationships as relationships
from droidasc_mcp.native_dex import InvalidDex


def definition(parent=None, *, interfaces=(), flags=0, entry="classes.dex"):
    return relationships.Definition(entry, 0, flags, parent, interfaces)


def relation_rows(classes, flags, owner):
    ancestors = relationships._distance(owner, lambda name: relationships._parents(classes, name))
    descendants = relationships._derived(classes, owner)
    return list(relationships._relationships(classes, flags, owner, ancestors, descendants))


def test_package_access_can_bridge_only_through_a_real_overriding_declaration():
    base, bridge, node, child = "Lp/Base;", "Lp/Bridge;", "Lq/Node;", "Lq/Child;"
    classes = {
        base: definition(),
        bridge: definition(base),
        node: definition(base),
        child: definition(bridge, entry="classes2.dex"),
    }
    flags = {base: 0, bridge: 4, node: 1, child: 1}
    assert relation_rows(classes, flags, base) == [
        ("overridden_by", bridge, 1),
        ("overridden_by", child, 2),
    ]
    assert relation_rows(classes, flags, child) == [
        ("overrides", bridge, 1),
        ("overrides", base, 2),
    ]
    assert not relation_rows(classes, flags, node)
    del flags[bridge]
    assert not relation_rows(classes, flags, child)


def test_static_private_and_final_slots_do_not_confirm_descendants():
    base, protected = "Lp/Base;", "Lp/Protected;"
    final, hidden, stat, invalid = "Lp/Final;", "Lp/Hidden;", "Lp/Static;", "Lp/Invalid;"
    classes = {
        base: definition(),
        final: definition(base),
        hidden: definition(base),
        stat: definition(base),
        invalid: definition(final),
        protected: definition(base),
    }
    flags = {base: 1, final: 17, hidden: 2, stat: 9, invalid: 1, protected: 4}
    assert relation_rows(classes, flags, base) == [
        ("overridden_by", final, 1),
        ("overridden_by", protected, 1),
    ]
    assert not relation_rows(classes, flags, invalid)
    assert relation_rows(classes, flags, final) == [("overrides", base, 1)]


def test_raw_dex_narrowing_changes_later_slot_accessibility():
    base, narrow, same, different = "Lp/Base;", "Lq/Narrow;", "Lq/Same;", "Lr/Different;"
    classes = {
        base: definition(),
        narrow: definition(base),
        same: definition(narrow),
        different: definition(narrow),
    }
    flags = {base: 1, narrow: 0, same: 1, different: 1}
    assert relation_rows(classes, flags, base) == [
        ("overridden_by", narrow, 1),
        ("overridden_by", same, 2),
    ]
    assert relation_rows(classes, flags, same) == [
        ("overrides", narrow, 1),
        ("overrides", base, 2),
    ]
    assert not relation_rows(classes, flags, different)


def test_interfaces_distinguish_subinterface_and_abstract_class_declarations():
    root, child, impl = "Ls/Root;", "Ls/Child;", "Ls/Abstract;"
    external, java_object = "Lvendor/Interface;", "Ljava/lang/Object;"
    classes = {
        root: definition(interfaces=(external,), flags=0x200),
        child: definition(interfaces=(root,), flags=0x200),
        impl: definition(java_object, interfaces=(child,), flags=0x400, entry="classes2.dex"),
    }
    flags = {root: 0x401, child: 0x401, impl: 0x401}
    assert relation_rows(classes, flags, root) == [
        ("overridden_by", child, 1),
        ("implemented_by", impl, 2),
        ("external_supertype", external, 1),
    ]
    assert relation_rows(classes, flags, impl) == [
        ("implements", child, 1),
        ("implements", root, 2),
        ("external_supertype", java_object, 1),
        ("external_supertype", external, 3),
    ]
    assert relation_rows(classes, flags, external) == [
        ("candidate_override", root, 1),
        ("candidate_override", child, 2),
        ("candidate_override", impl, 3),
    ]


def test_cyclic_descendants_do_not_report_a_confirmed_relationship():
    left, right = "Lcycle/Left;", "Lcycle/Right;"
    classes = {left: definition(right), right: definition(left)}
    with pytest.raises(InvalidDex, match="Cyclic DEX descendants"):
        relationships._derived(classes, left)
