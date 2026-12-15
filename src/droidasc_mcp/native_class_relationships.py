"""DEX declaration navigation beyond direct superclass and interface edges."""

from collections import deque

from .dex_dynamic_operands import ARRAY, METHOD, TYPE, DynamicOperands
from .native_dex import InvalidDex, dex_entries, utf16_key

_ENCLOSING_CLASS = "Ldalvik/annotation/EnclosingClass;"
_ENCLOSING_METHOD = "Ldalvik/annotation/EnclosingMethod;"
_MEMBER_CLASSES = "Ldalvik/annotation/MemberClasses;"
_ENCLOSING = frozenset({_ENCLOSING_CLASS, _ENCLOSING_METHOD})


def _class_type(dex, index):
    descriptor = dex.type(index)
    if len(descriptor) < 3 or not descriptor.startswith("L") or not descriptor.endswith(";"):
        raise InvalidDex("DEX enclosure annotation does not identify a class")
    return descriptor


class EnclosureReader:
    def __init__(self, dex):
        self.dex = dex
        self.values = DynamicOperands(dex)
        self._data_start = dex.header_offset + (120 if dex.version == 41 else 112)

    def _annotations(self, cls):
        dex = self.dex
        directory = dex.u32(cls + 20)
        if not directory:
            return
        if directory < self._data_start or directory % 4:
            raise InvalidDex("Invalid DEX enclosure annotation directory offset")
        dex.check(directory, 16)
        offset = dex.u32(directory)
        if not offset:
            return
        if offset < self._data_start or offset % 4:
            raise InvalidDex("Invalid DEX enclosure annotation set offset")
        count = dex.u32(offset)
        dex.check(offset + 4, count * 4)
        last_type = -1
        for index in range(count):
            item = dex.u32(offset + 4 + 4 * index)
            if item < self._data_start:
                raise InvalidDex("Invalid DEX enclosure annotation item offset")
            dex.check(item, 1)
            visibility = dex.data[item]
            typ, position = dex.leb(item + 1)
            if visibility > 2 or typ <= last_type:
                raise InvalidDex("Invalid DEX enclosure annotation visibility or order")
            last_type = typ
            yield dex.type(typ), visibility, position

    def _value(self, position):
        count, position = self.dex.leb(position)
        if count != 1:
            raise InvalidDex("Invalid DEX enclosure annotation element count")
        name, position = self.dex.leb(position)
        if self.dex.string(name) != "value":
            raise InvalidDex("Invalid DEX enclosure annotation value element")
        return self.values.read_value(position)

    def _members(self, position, count):
        self.dex.check(position, count * 2)
        for _ in range(count):
            position, kind, index = self.values.read_value(position)
            if kind != TYPE:
                raise InvalidDex("Invalid DEX MemberClasses element type")
            yield _class_type(self.dex, index)

    def read(self, cls, selected):
        enclosing, method, members = None, None, ()
        for annotation, visibility, position in self._annotations(cls):
            members_annotation = selected and annotation == _MEMBER_CLASSES
            if annotation not in _ENCLOSING and not members_annotation:
                continue
            if visibility != 2:
                raise InvalidDex("DEX enclosure annotation must have system visibility")
            position, kind, target = self._value(position)
            if members_annotation:
                if kind != ARRAY:
                    raise InvalidDex("Invalid DEX MemberClasses value type")
                members = set(self._members(position, target))
                continue
            if enclosing is not None:
                raise InvalidDex("Conflicting DEX enclosing class and method annotations")
            if annotation == _ENCLOSING_CLASS and kind == TYPE:
                enclosing = _class_type(self.dex, target)
            elif annotation == _ENCLOSING_METHOD and kind == METHOD:
                enclosing = _class_type(self.dex, self.dex.u16(self.dex.item(4, target)))
                if selected:
                    method = self.dex.method(target)
            else:
                raise InvalidDex("Invalid DEX enclosure annotation value type")
        return enclosing, method, members


def _parents(classes, name):
    definition = classes.get(name)
    if definition is not None:
        _, parent, interfaces = definition
        if parent is not None:
            yield parent
        yield from interfaces


def _with_platform_parents(classes, platform, name):
    definition = classes.get(name)
    if definition is not None:
        _, parent, interfaces = definition
        relations = (("superclass", parent),) if parent is not None else ()
        relations += tuple(("interface", interface) for interface in interfaces)
    else:
        relations = platform.parents(name)
    for relation, target in relations:
        if target not in classes:
            platform.check_parent(relation, target)
        yield target


def _supertype_distances(classes, owner, *, parent_resolver=None):
    distance = {owner: 0}
    pending = deque([owner])
    while pending:
        child = pending.popleft()
        parents = _parents(classes, child) if parent_resolver is None else parent_resolver(child)
        for parent in parents:
            if parent not in distance:
                distance[parent] = distance[child] + 1
                pending.append(parent)
    del distance[owner]
    return distance


def _supertype_cycle(classes, owner, *, parent_resolver=None):
    # A diamond revisits completed nodes; only edges into the active path are cycles.
    def parents(name):
        return _parents(classes, name) if parent_resolver is None else parent_resolver(name)

    active, visited = {owner}, {owner}
    stack = [(owner, parents(owner))]
    while stack:
        name, declarations = stack[-1]
        parent = next(declarations, None)
        if parent is None:
            active.remove(name)
            stack.pop()
        elif parent in active:
            return True
        elif parent not in visited:
            active.add(parent)
            visited.add(parent)
            stack.append((parent, parents(parent)))
    return False


def _defines_method(bundle, entry, owner, descriptor):
    for _, dex in dex_entries(bundle, entry=entry):
        for name, definition in dex.classes(ordered=False):
            if name == owner:
                _, methods = dex.raw_members(definition)
                return any(dex.method(index) == descriptor for index, _, _ in methods)
    raise InvalidDex("DEX inventory disagrees with enclosing method owner")


def _row(relation, typ, entry, **fields):
    row = {
        "relation": relation,
        "type_descriptor": typ,
        "definition_resolution": "supplied" if entry is not None else "external",
        **fields,
    }
    if entry is not None:
        row["dex_entry"] = entry
    return row


def resolved_hierarchy_row(classes, platform, relation, target, **fields):
    definition = classes.get(target)
    dex_entry = definition[0] if definition is not None else None
    row = _row(relation, target, dex_entry, **fields)
    if platform is not None:
        if dex_entry is not None:
            row["definition_origin"] = "dex"
        elif origin := platform.origin(target):
            row.update(
                definition_resolution="supplied",
                definition_origin="platform_jar",
                platform_definition=origin,
            )
        else:
            row["definition_origin"] = "not_supplied"
    return row


class ClassRelationships:
    def __init__(self, owner):
        self.owner = owner
        self.enclosing = None
        self.method = None
        self.inner = set()

    def add(self, reader, name, definition):
        enclosing, method, members = reader.read(definition, name == self.owner)
        if name == self.owner:
            if enclosing == name or name in members:
                raise InvalidDex("Self-referential DEX enclosure annotation")
            self.enclosing, self.method = enclosing, method
            self.inner.update(members)
        elif enclosing == self.owner:
            self.inner.add(name)

    def append_rows(self, bundle, classes, add, *, platform=None):
        def entry(name):
            definition = classes.get(name)
            return definition[0] if definition is not None else None

        def parents(name):
            return _with_platform_parents(classes, platform, name)

        parent_resolver = parents if platform is not None else None

        distances = _supertype_distances(classes, self.owner, parent_resolver=parent_resolver)
        super_types = sorted(distances, key=lambda name: (distances[name], utf16_key(name)))
        for typ in super_types:
            add(resolved_hierarchy_row(classes, platform, "supertype", typ, depth=distances[typ]))
        if self.enclosing is not None:
            enclosing_entry = entry(self.enclosing)
            add(_row("enclosing_class", self.enclosing, enclosing_entry))
            if self.method is not None:
                defined = enclosing_entry is not None and _defines_method(
                    bundle, enclosing_entry, self.enclosing, self.method
                )
                add(
                    _row(
                        "enclosing_method",
                        self.enclosing,
                        enclosing_entry if defined else None,
                        method_descriptor=self.method,
                    )
                )
        for typ in sorted(self.inner, key=utf16_key):
            add(_row("inner_class", typ, entry(typ)))
        if platform is not None:
            for typ in (self.owner, *super_types):
                if typ in classes or (origin := platform.origin(typ)) is None:
                    continue
                for relation, target in platform.parents(typ):
                    add(
                        resolved_hierarchy_row(
                            classes,
                            platform,
                            "platform_" + relation,
                            target,
                            depth=distances.get(target, 0),
                            from_type_descriptor=typ,
                            from_platform_definition=origin,
                        )
                    )
        return _supertype_cycle(classes, self.owner, parent_resolver=parent_resolver)
