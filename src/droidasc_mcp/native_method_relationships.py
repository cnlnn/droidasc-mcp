"""Paged method declaration relationships from supplied DEX definitions only."""

from collections import deque
from contextlib import ExitStack, contextmanager
from typing import NamedTuple
from zipfile import BadZipFile, ZipFile

from .native_dex import InvalidDex, dex_entries, page_result, utf16_key

_PUBLIC, _PRIVATE, _PROTECTED, _STATIC, _FINAL = 1, 2, 4, 8, 16
_INTERFACE, _CONSTRUCTOR = 0x200, 0x10000


class Definition(NamedTuple):
    entry: str
    offset: int
    flags: int
    parent: str | None
    interfaces: tuple[str, ...]


def _declare(dex, owner, definition, local_name, prototype):
    _, methods = dex.raw_members(definition)
    found = None
    for index, flags, _ in methods:
        row = dex.item(4, index)
        if dex.string(dex.u32(row + 4)) != local_name or dex.proto(dex.u16(row + 2)) != prototype:
            continue
        if dex.type(dex.u16(row)) != owner or found is not None:
            raise InvalidDex("Invalid DEX method declaration ownership or identity")
        found = flags
    return found


def _graph(bundle, owner, local_name, prototype):
    classes = {}
    flags = None
    for entry, dex in dex_entries(bundle):
        for name, cls in dex.classes(ordered=False):
            if name in classes:
                raise InvalidDex("Duplicate class definition across DEX files")
            access = dex.u32(cls + 4)
            parent = dex.u32(cls + 8)
            classes[name] = Definition(
                entry,
                cls,
                access,
                None if access & _INTERFACE or parent == 0xFFFFFFFF else dex.type(parent),
                dex.types(dex.u32(cls + 12)),
            )
            if name == owner:
                flags = _declare(dex, name, cls, local_name, prototype)
    return classes, flags


def _parents(classes, name):
    definition = classes.get(name)
    if definition is None:
        return
    if definition.parent is not None:
        base = classes.get(definition.parent)
        if base is None or not base.flags & (_INTERFACE | _FINAL):
            yield definition.parent
    for name in definition.interfaces:
        base = classes.get(name)
        if base is None or base.flags & _INTERFACE:
            yield name


def _distance(owner, neighbors):
    queue = deque([owner])
    distances = {owner: 0}
    while queue:
        name = queue.popleft()
        for adjacent in neighbors(name):
            if adjacent not in distances:
                distances[adjacent] = distances[name] + 1
                queue.append(adjacent)
    del distances[owner]
    return distances


def _has_cycle(owner, neighbors):
    active, visited = {owner}, {owner}
    stack = [(owner, iter(neighbors(owner)))]
    while stack:
        name, edges = stack[-1]
        adjacent = next(edges, None)
        if adjacent is None:
            active.remove(name)
            stack.pop()
        elif adjacent in active:
            return True
        elif adjacent not in visited:
            active.add(adjacent)
            visited.add(adjacent)
            stack.append((adjacent, iter(neighbors(adjacent))))
    return False


def _children(classes, owner):
    children = {}
    for name in classes:
        for parent in _parents(classes, name):
            if parent in classes or parent == owner:
                children.setdefault(parent, []).append(name)
    return children


def _derived(classes, owner):
    children = _children(classes, owner)

    def neighbors(name):
        return children.get(name, ())

    if _has_cycle(owner, neighbors):
        raise InvalidDex("Cyclic DEX descendants in method relationships")
    return _distance(owner, neighbors)


def _class_chain_has_declaration(classes, declarations, name, cache):
    chain, seen = [], set()
    while name not in cache:
        if name in seen:
            raise InvalidDex("Cyclic DEX superclass declarations")
        if name in declarations:
            cache[name] = True
            break
        definition = classes.get(name)
        if definition is None:
            cache[name] = False
            break
        if definition.flags & _INTERFACE:
            raise InvalidDex("Interface declared as a DEX superclass")
        chain.append(name)
        seen.add(name)
        name = definition.parent
    result = cache[name]
    cache.update(dict.fromkeys(chain, result))
    return result


def method_reference_candidates(bundle, descriptor):
    """Prove supplied ancestor paths once, independently of the instruction scan."""
    owner, local = descriptor.split("->", 1)
    local, args = local.split("(", 1)
    prototype = "(" + args
    classes, access = _graph(bundle, owner, local, prototype)
    anchor = classes.get(owner)
    if anchor is None or access is None:
        return None, None, {}
    interface_anchor = bool(anchor.flags & _INTERFACE)
    relation = (
        "supplied_superinterface_candidate" if interface_anchor else "supplied_superclass_candidate"
    )
    if not _virtual(access) or not access & _PUBLIC or local in {"<init>", "<clinit>"}:
        return anchor.entry, relation, {}
    children = _children(classes, owner)

    def neighbors(name):
        return children.get(name, ())

    if _has_cycle(owner, neighbors):
        raise InvalidDex("Cyclic DEX descendants in method references")
    descendants = _distance(owner, neighbors)
    possible_class_shadows = set()
    if interface_anchor:
        # A class chain can have a matching declaration even if its types do
        # not themselves implement the requested interface.
        for name in descendants:
            while name not in possible_class_shadows:
                definition = classes.get(name)
                if definition is None or definition.flags & _INTERFACE:
                    break
                possible_class_shadows.add(name)
                name = definition.parent
    declarations = _matching(
        bundle, classes, descendants, possible_class_shadows - descendants.keys(), local, prototype
    )
    result, visited, queue = {}, {owner}, deque([(owner, 0)])
    shadow_cache = {}
    while queue:
        name, depth = queue.popleft()
        for child in neighbors(name):
            if child in visited:
                continue
            visited.add(child)
            if child in declarations:
                continue
            interface_operand = bool(classes[child].flags & _INTERFACE)
            if (
                interface_anchor
                and not interface_operand
                and _class_chain_has_declaration(
                    classes, declarations, classes[child].parent, shadow_cache
                )
            ):
                continue
            result[child] = depth + 1, interface_operand
            queue.append((child, depth + 1))
    return anchor.entry, relation, result


def _matching(bundle, classes, ancestors, descendants, local_name, prototype):
    selected = {}
    for distances in (ancestors, descendants):
        for name in distances:
            if name in classes:
                definition = classes[name]
                selected.setdefault(definition.entry, []).append((name, definition.offset))
    flags = {}
    if selected:
        for entry, dex in dex_entries(bundle):
            for name, definition in selected.get(entry, ()):
                access = _declare(dex, name, definition, local_name, prototype)
                if access is not None:
                    flags[name] = access
    return flags


def _virtual(flags):
    return flags is not None and not flags & (_PRIVATE | _STATIC | _CONSTRUCTOR)


def _visible(base, base_flags, derived):
    # ART checks the base slot's accessibility, not Java source visibility rules.
    if base_flags & (_PUBLIC | _PROTECTED):
        return True
    return base.rpartition("/")[0] == derived.rpartition("/")[0]


def _class_slot(classes, methods, base, derived):
    """Follow exact declarations up to the selected base, allowing a visibility bridge."""
    chain = []
    current = classes[derived].parent
    while current != base:
        definition = classes.get(current)
        if definition is None or definition.flags & (_FINAL | _INTERFACE):
            return False
        chain.append(current)
        current = definition.parent
    slot = base
    for current in reversed(chain):
        access = methods.get(current)
        if _virtual(access) and _visible(slot, methods[slot], current):
            if methods[slot] & _FINAL:
                return False
            slot = current
    return not methods[slot] & _FINAL and _visible(slot, methods[slot], derived)


def _ordered(distances):
    return sorted(distances, key=lambda name: (distances[name], utf16_key(name)))


def _class_descendant_slots(classes, methods, owner, descendants):
    slots = {owner: owner}
    for name in _ordered(descendants):
        slot = slots.get(classes[name].parent)
        if slot is None:
            continue
        access = methods.get(name)
        if _virtual(access) and _visible(slot, methods[slot], name):
            if methods[slot] & _FINAL:
                # A malformed declaration cannot bridge or supersede its final slot.
                continue
            slot = name
            yield name
        slots[name] = slot


def _relationships(classes, methods, owner, ancestors, descendants):
    anchor = classes.get(owner)
    if anchor is not None:
        for name in _ordered(ancestors):
            access = methods.get(name)
            if not _virtual(access) or access & _FINAL:
                continue
            is_interface = bool(classes[name].flags & _INTERFACE)
            if is_interface:
                if not access & _PUBLIC or not methods[owner] & _PUBLIC:
                    continue
            elif not _class_slot(classes, methods, name, owner):
                continue
            edge = "implements" if is_interface and not anchor.flags & _INTERFACE else "overrides"
            yield edge, name, ancestors[name]

    if anchor is not None and not anchor.flags & _INTERFACE:
        for name in _class_descendant_slots(classes, methods, owner, descendants):
            yield "overridden_by", name, descendants[name]
    else:
        for name in _ordered(descendants):
            access = methods.get(name)
            if not _virtual(access):
                continue
            if anchor is None:
                edge = "candidate_override"
            elif methods[owner] & _PUBLIC and access & _PUBLIC:
                edge = "overridden_by" if classes[name].flags & _INTERFACE else "implemented_by"
            else:
                continue
            yield edge, name, descendants[name]

    for name in _ordered(ancestors):
        if name not in classes:
            yield "external_supertype", name, ancestors[name]


@contextmanager
def _indexed_declarations(bundle, owners):
    from .native_snapshot import query_dex

    current_entry, dex, offsets = None, None, {}
    with ZipFile(bundle) as archive, ExitStack() as selected:

        def lookup(name):
            nonlocal current_entry, dex, offsets
            try:
                entry = owners[name]
            except KeyError:
                return None
            if entry != current_entry:
                selected.close()
                try:
                    member = archive.getinfo(entry)
                except KeyError as exc:
                    raise InvalidDex("Missing DEX from the prepared class directory") from exc
                dex = selected.enter_context(query_dex(bundle, archive, member))
                # Keep offsets only for the currently opened, indexed DEX entry.
                offsets = dict(dex.classes(ordered=False))
                current_entry = entry
            cls = offsets.get(name)
            if cls is None:
                raise InvalidDex("Prepared class directory disagrees with DEX class declarations")
            return entry, dex, cls

        yield lookup


def _locate_superclass_declaration(bundle, owners, owner, local, prototype):
    name = owner
    package = owner.rpartition("/")[0]
    stays_in_package = True
    seen = set()
    with _indexed_declarations(bundle, owners) as lookup:
        while True:
            depth = len(seen)
            if name in seen:
                raise InvalidDex("Cyclic DEX superclass declarations")
            seen.add(name)
            definition = lookup(name)
            if definition is None:
                return {
                    "declaration_status": "superclass_not_supplied"
                    if depth
                    else "owner_not_supplied",
                    "blocked_type": name,
                }, None
            entry, dex, cls = definition
            class_access = dex.u32(cls + 4)
            if depth and class_access & (_INTERFACE | _FINAL):
                raise InvalidDex("Interface or final class declared as a DEX superclass")
            stays_in_package &= name.rpartition("/")[0] == package
            access = _declare(dex, name, cls, local, prototype)
            if access is not None:
                visibility = access & (_PUBLIC | _PRIVATE | _PROTECTED)
                if visibility.bit_count() > 1:
                    raise InvalidDex("Conflicting DEX method visibility flags")
                blocked = None
                if visibility == _PRIVATE:
                    blocked = "private"
                elif not visibility and not stays_in_package:
                    blocked = "package_scope"
                if depth and blocked:
                    return {
                        "declaration_status": "restricted_declaration",
                        "blocked_type": name,
                        "blocked_access": blocked,
                    }, None
                relation = "declared_in_superclass" if depth else "declared_in_owner"
                return {"declaration_status": relation}, {
                    "relation": relation,
                    "type_descriptor": name,
                    "depth": depth,
                    "definition_resolution": "supplied",
                    "dex_entry": entry,
                    "method_descriptor": f"{name}->{local}{prototype}",
                    "access_flags": access,
                }
            if local in {"<init>", "<clinit>"}:
                return {"declaration_status": "non_inheritable"}, None
            if class_access & _INTERFACE:
                return {"declaration_status": "interface_out_of_scope"}, None
            parent = dex.u32(cls + 8)
            if parent == 0xFFFFFFFF:
                return {"declaration_status": "not_found"}, None
            name = dex.type(parent)
            if len(name) < 3 or not name.startswith("L") or not name.endswith(";"):
                raise InvalidDex("Invalid DEX superclass type")


def query_superclass_declaration(settings, bundle, owners, query):
    owner, descriptor = query["class_name"], query["method_descriptor"]
    local, args = descriptor[len(owner) + 2 :].split("(", 1)
    result = {
        "status": "ok",
        "backend": "native-dex-structure",
        "backend_version": "1",
        "class_name": owner,
        "method_descriptor": descriptor,
        "scope": "supplied_dex_declarations_only",
        "declaration_view": "superclass",
        "interface_lookup": "not_performed",
        "runtime_target_resolution": "not_performed",
    }
    try:
        declaration, row = _locate_superclass_declaration(bundle, owners, owner, local, "(" + args)
    except (InvalidDex, BadZipFile) as exc:
        return {
            **result,
            "status": "error",
            "code": "invalid_method_declaration_chain",
            "message": str(exc),
        }
    total = int(row is not None)
    items = [row] if total and not query.get("offset", 0) else []
    return page_result({**result, **declaration, "items": items, "total": total}, query, settings)


def _interface_declarations(bundle, owners, owner, local, prototype, offset, limit, *, class_owner):
    matches, graph, depth = {}, {}, {owner: 0}
    interfaces = {owner: not class_owner}
    pending = deque([owner])
    declaration_count = unavailable_interfaces = unavailable_superclasses = 0

    def resolved(name, entry, access, relation):
        return {
            "relation": relation,
            "type_descriptor": name,
            "definition_resolution": "supplied",
            "depth": depth[name],
            "dex_entry": entry,
            "method_descriptor": f"{name}->{local}{prototype}",
            "access_flags": access,
        }

    with _indexed_declarations(bundle, owners) as lookup:
        while pending:
            name = pending.popleft()
            is_interface = interfaces[name]
            definition = lookup(name)
            if definition is None:
                if name == owner:
                    return {"declaration_status": "owner_not_supplied", "blocked_type": name}, 0, []
                if is_interface:
                    unavailable_interfaces += 1
                else:
                    unavailable_superclasses += 1
                matches[name] = None
                continue
            entry, dex, cls = definition
            class_access = dex.u32(cls + 4)
            if bool(class_access & _INTERFACE) != is_interface:
                if name == owner:
                    status = "class_owner_required" if class_owner else "interface_owner_required"
                    return {"declaration_status": status}, 0, []
                raise InvalidDex(
                    "Class declared as a DEX superinterface"
                    if is_interface
                    else "Interface declared as a DEX superclass"
                )
            if name != owner and not is_interface and class_access & _FINAL:
                raise InvalidDex("Final class declared as a DEX superclass")
            if local in {"<init>", "<clinit>"}:
                return {"declaration_status": "non_inheritable"}, 0, []
            # Classes contribute graph edges, not class method declarations or precedence.
            access = _declare(dex, name, cls, local, prototype) if is_interface else None
            if access is not None:
                if (access & (_PUBLIC | _PRIVATE | _PROTECTED)).bit_count() > 1:
                    raise InvalidDex("Conflicting DEX method visibility flags")
                if name == owner:
                    items = (
                        [resolved(name, entry, access, "declared_in_owner")] if not offset else []
                    )
                    return (
                        {"declaration_status": "declared_in_owner", "declaration_count": 1},
                        1,
                        items,
                    )
                if access & _PUBLIC and not access & (_STATIC | _CONSTRUCTOR):
                    declaration_count += 1
                    matches[name] = entry, access

            parents = dex.types(dex.u32(cls + 12))
            if len(parents) != len(set(parents)):
                raise InvalidDex("Duplicate DEX superinterface declaration")
            edges = [(parent, True) for parent in parents]
            if not is_interface:
                superclass = dex.u32(cls + 8)
                if superclass != 0xFFFFFFFF:
                    edges.append((dex.type(superclass), False))
            graph[name] = tuple(parent for parent, _ in edges)
            for parent, parent_is_interface in edges:
                if len(parent) < 3 or not parent.startswith("L") or not parent.endswith(";"):
                    raise InvalidDex(
                        "Invalid DEX superinterface type"
                        if parent_is_interface
                        else "Invalid DEX superclass type"
                    )
                if interfaces.setdefault(parent, parent_is_interface) != parent_is_interface:
                    raise InvalidDex("Conflicting DEX superclass and superinterface edges")
                if parent not in depth:
                    depth[parent] = depth[name] + 1
                    pending.append(parent)

    if _has_cycle(owner, lambda name: graph.get(name, ())):
        raise InvalidDex(
            "Cyclic DEX class/interface declarations"
            if class_owner
            else "Cyclic DEX superinterface declarations"
        )
    incomplete = unavailable_interfaces or unavailable_superclasses
    if incomplete:
        status = "interface_search_incomplete"
    elif declaration_count > 1:
        status = "multiple_interface_declarations"
    elif declaration_count:
        status = "declared_in_superinterface"
    else:
        status = "not_found"
    result = {
        "declaration_status": status,
        "interface_lookup": "incomplete" if incomplete else "complete",
        "declaration_count": declaration_count,
        "unavailable_interface_count": unavailable_interfaces,
    }
    if class_owner:
        result["unavailable_superclass_count"] = unavailable_superclasses
    rows = []
    # Materialize full descriptors only on this page, not once per matching interface.
    names = sorted(matches, key=lambda name: (depth[name], utf16_key(name)))
    for name in names[offset : offset + limit]:
        match = matches[name]
        if match is None:
            rows.append(
                {
                    "relation": "superinterface_not_supplied"
                    if interfaces[name]
                    else "superclass_not_supplied",
                    "type_descriptor": name,
                    "definition_resolution": "external",
                    "depth": depth[name],
                }
            )
        else:
            entry, access = match
            rows.append(resolved(name, entry, access, "declared_in_superinterface"))
    return result, len(matches), rows


def query_interface_declarations(settings, bundle, owners, query):
    owner, descriptor = query["class_name"], query["method_descriptor"]
    local, args = descriptor[len(owner) + 2 :].split("(", 1)
    class_owner = query.get("declaration_view") == "class_interfaces"
    result = {
        "status": "ok",
        "backend": "native-dex-structure",
        "backend_version": "1",
        "class_name": owner,
        "method_descriptor": descriptor,
        "scope": "supplied_dex_declarations_only",
        "declaration_view": "class_interfaces" if class_owner else "interfaces",
        "interface_lookup": "not_performed",
        "runtime_target_resolution": "not_performed",
        "declaration_count": 0,
        "unavailable_interface_count": 0,
    }
    if class_owner:
        result["unavailable_superclass_count"] = 0
    offset = query.get("offset", 0)
    limit = min(query.get("limit", 100), settings.max_page_size)
    try:
        declaration, total, rows = _interface_declarations(
            bundle, owners, owner, local, "(" + args, offset, limit, class_owner=class_owner
        )
    except (InvalidDex, BadZipFile) as exc:
        return {
            **result,
            "status": "error",
            "code": "invalid_method_declaration_chain",
            "message": str(exc),
        }
    return page_result({**result, **declaration, "items": rows, "total": total}, query, settings)


def query_method_relationships(settings, bundle, query):
    owner = query["class_name"]
    descriptor = query["method_descriptor"]
    local, prototype = descriptor.split("->", 1)[1].split("(", 1)
    prototype = "(" + prototype
    classes, access = _graph(bundle, owner, local, prototype)
    anchor = classes.get(owner)
    if anchor is not None and access is None:
        return {"status": "error", "code": "method_not_found"}
    result = {
        "status": "ok",
        "backend": "native-dex-structure",
        "backend_version": "1",
        "scope": "supplied_dex_declarations_only",
        "runtime_target_resolution": "not_performed",
        "class_name": owner,
        "method_descriptor": descriptor,
        "definition_resolution": "supplied" if anchor is not None else "external",
    }
    if anchor is not None:
        result.update(dex_entry=anchor.entry, access_flags=access)
    total, items = 0, []
    offset, limit = query.get("offset", 0), min(query.get("limit", 100), settings.max_page_size)
    if not local.startswith("<") and (anchor is None or _virtual(access)):

        def parents(name):
            return _parents(classes, name)

        if _has_cycle(owner, parents):
            raise InvalidDex("Cyclic DEX ancestors in method relationships")
        ancestors = _distance(owner, parents)
        descendants = {} if access is not None and access & _FINAL else _derived(classes, owner)
        if anchor is None and not descendants:
            return {"status": "error", "code": "class_not_found"}
        methods = _matching(bundle, classes, ancestors, descendants, local, prototype)
        if anchor is not None:
            methods[owner] = access
        for edge, name, depth in _relationships(classes, methods, owner, ancestors, descendants):
            if offset <= total < offset + limit:
                row = {"relation": edge, "type_descriptor": name, "depth": depth}
                if name in methods:
                    row.update(
                        dex_entry=classes[name].entry,
                        method_descriptor=f"{name}->{local}{prototype}",
                        access_flags=methods[name],
                        definition_resolution="supplied",
                    )
                else:
                    row["definition_resolution"] = "external"
                items.append(row)
            total += 1
    elif anchor is None:
        return {"status": "error", "code": "class_not_found"}
    return page_result({**result, "items": items, "total": total}, query, settings)
