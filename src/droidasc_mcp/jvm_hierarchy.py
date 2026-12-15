"""Follow ClassFile hierarchy declarations in one explicitly selected JAR."""

import hashlib
from collections import deque
from dataclasses import dataclass

from .archive_checks import safe_name
from .archive_errors import ArchiveError
from .jvm_outline import hierarchy_header

_OBJECT = "java/lang/Object"
_FINAL = 0x0010
_INTERFACE = 0x0200
_ANNOTATION = 0x2000
_MODULE = 0x8000


def _invalid(message):
    return ArchiveError("invalid_jvm_class", message)


def base_class_entry(name):
    if (
        not all(name.split("/"))
        or name.startswith("META-INF/")
        or any(character in name for character in ".;[")
    ):
        raise _invalid("Invalid JVM class name in hierarchy declaration")
    path = name + ".class"
    try:
        return safe_name(path)
    except ArchiveError as exc:
        raise _invalid("JVM hierarchy declaration is not a safe class name") from exc


@dataclass(frozen=True)
class ClassHierarchyDefinition:
    kind: str
    flags: int
    name: str
    superclass: str | None
    parents: tuple[tuple[str, str], ...]
    entry: str
    sha256: str
    size: int

    @classmethod
    def read(cls, data, path, *, content_sha256=None):
        flags, name, super_name, interfaces = hierarchy_header(data)
        if flags & _MODULE:
            raise _invalid("JVM hierarchy declaration points to a module descriptor")
        if base_class_entry(name) != path:
            raise _invalid("Class definition name does not match the physical JAR member")
        is_interface = bool(flags & _INTERFACE)
        if flags & _ANNOTATION and not is_interface:
            raise _invalid("JVM annotation definition is not an interface")
        if super_name is None and name != _OBJECT:
            raise _invalid("Only java/lang/Object may omit its superclass")
        if name == _OBJECT and (super_name is not None or is_interface or interfaces):
            raise _invalid("java/lang/Object has an invalid hierarchy declaration")
        if is_interface and super_name != _OBJECT:
            raise _invalid("A JVM interface must identify java/lang/Object in super_class")
        if len(interfaces) != len(set(interfaces)):
            raise _invalid("JVM class declares a duplicate interface")
        if super_name is not None:
            base_class_entry(super_name)
        for interface in interfaces:
            base_class_entry(interface)
        edges = []
        if super_name is not None and not is_interface:
            edges.append(("superclass", super_name))
        interface_relation = "superinterface" if is_interface else "implemented_interface"
        edges.extend((interface_relation, interface) for interface in interfaces)
        return cls(
            "annotation" if flags & _ANNOTATION else "interface" if is_interface else "class",
            flags,
            name,
            super_name,
            tuple(edges),
            path,
            content_sha256 if content_sha256 is not None else hashlib.sha256(data).hexdigest(),
            len(data),
        )


def check_parent_kind(relation, definition):
    if (relation == "superclass") != (definition.kind == "class"):
        raise _invalid("JVM hierarchy target kind conflicts with its declaration")
    if relation == "superclass" and definition.flags & _FINAL:
        raise _invalid("JVM hierarchy declares a final superclass")


def _verify_acyclic(definitions, root):
    active, checked = {root}, set()
    stack = [(root, iter(definitions[root].parents))]
    while stack:
        name, edges = stack[-1]
        edge = next(edges, None)
        if edge is None:
            stack.pop()
            active.remove(name)
            checked.add(name)
        else:
            _, parent = edge
            if parent in active:
                raise _invalid("Cyclic hierarchy in supplied JVM declarations")
            definition = definitions.get(parent)
            if definition is not None and parent not in checked:
                active.add(parent)
                stack.append((parent, iter(definition.parents)))


def class_hierarchy(data, path, read_class, *, offset, limit, root_sha256):
    root = ClassHierarchyDefinition.read(data, path, content_sha256=root_sha256)
    definitions = {root.name: root}
    missing, pending, depths = set(), deque([root]), {root.name: 0}
    items, total = [], 0
    while pending:
        source = pending.popleft()
        for relation, target in source.parents:
            if target not in definitions and target not in missing:
                entry = base_class_entry(target)
                body = read_class(entry)
                if body is None:
                    missing.add(target)
                else:
                    candidate = ClassHierarchyDefinition.read(body, entry)
                    definitions[target] = candidate
                    pending.append(candidate)
            definition = definitions.get(target)
            if definition is not None:
                check_parent_kind(relation, definition)
            depth = depths.setdefault(target, depths[source.name] + 1)
            if offset <= total < offset + limit:
                items.append(
                    {
                        "kind": "hierarchy",
                        "relation": relation,
                        "from_internal_name": source.name,
                        "internal_name": target,
                        "depth": depth,
                        "definition_resolution": "supplied"
                        if definition is not None
                        else "external",
                        **(
                            {
                                "class_entry": definition.entry,
                                "class_sha256": definition.sha256,
                                "class_size_bytes": definition.size,
                                "type_kind": definition.kind,
                                "access_flags": definition.flags,
                                "crc_verified": True,
                            }
                            if definition is not None
                            else {}
                        ),
                    }
                )
            total += 1
    _verify_acyclic(definitions, root.name)
    end = offset + len(items)
    return {
        "status": "ok",
        "section": "hierarchy",
        "coverage": "declared_class_hierarchy_in_base_jar_entries",
        "runtime_resolution": "not_performed",
        "internal_name": root.name,
        "binary_name": root.name.replace("/", "."),
        "superclass": root.superclass if root.kind == "class" else None,
        "classfile_superclass": root.superclass,
        "type_kind": root.kind,
        "access_flags": root.flags,
        "crc_verified": True,
        "external_type_count": len(missing),
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": end < total,
        "next_offset": end if end < total else None,
    }
