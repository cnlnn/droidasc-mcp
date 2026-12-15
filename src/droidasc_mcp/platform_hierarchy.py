"""Lease-bound platform definitions for an explicitly selected navigation query."""

import zipfile
from contextlib import contextmanager

from .archive_checks import archive_entries
from .archive_errors import ArchiveError
from .jvm_hierarchy import ClassHierarchyDefinition, base_class_entry, check_parent_kind
from .snapshot_evidence import checked_snapshot


def _definition_origin(definition):
    return {
        "class_entry": definition.entry,
        "class_sha256": definition.sha256,
        "class_size_bytes": definition.size,
        "type_kind": definition.kind,
        "access_flags": definition.flags,
        "crc_verified": True,
    }


class PlatformHierarchy:
    def __init__(self, archive, entries, *, identity, budget):
        self.identity = identity
        self.archive = archive
        self.entries = entries
        self.remaining = budget
        self.definitions = {}

    def find(self, descriptor):
        if descriptor not in self.definitions:
            self.definitions[descriptor] = self._load(descriptor)
        return self.definitions[descriptor]

    def _load(self, descriptor):
        if not descriptor.startswith("L") or not descriptor.endswith(";"):
            return None
        try:
            entry = base_class_entry(descriptor[1:-1])
        except ArchiveError:
            # Some DEX names cannot name a physical ClassFile member.
            return None
        info = self.entries.get(entry)
        if info is None or info.is_dir():
            return None
        if info.flag_bits & 1:
            raise ArchiveError("encrypted_entry", "Selected platform class is encrypted")
        if info.file_size > self.remaining:
            raise ArchiveError(
                "container_limit", "Platform hierarchy exceeds archive expansion budget"
            )
        with self.archive.open(info) as stream:
            data = stream.read(info.file_size + 1)
        if len(data) != info.file_size:
            raise ArchiveError("invalid_archive", "Platform class does not match its declared size")
        self.remaining -= len(data)
        return ClassHierarchyDefinition.read(data, entry)

    def origin(self, descriptor):
        definition = self.find(descriptor)
        return _definition_origin(definition) if definition is not None else None

    def parents(self, descriptor):
        definition = self.find(descriptor)
        if definition is not None:
            for relation, name in definition.parents:
                yield relation, f"L{name};"

    def check_parent(self, relation, descriptor):
        definition = self.find(descriptor)
        if definition is not None:
            check_parent_kind(relation, definition)


@contextmanager
def open_platform_hierarchy(spec, request):
    budget = spec["preparation_budget"]
    if type(budget) is not int or not 1 <= budget <= request["max_input_bytes"]:
        raise ArchiveError("invalid_query", "Invalid platform JAR expansion budget")
    with checked_snapshot(spec, request) as (source, size), zipfile.ZipFile(source) as archive:
        yield PlatformHierarchy(
            archive,
            archive_entries(archive),
            identity={
                "analysis_id": spec["analysis_id"],
                "artifact_path": spec["original_path"],
                "artifact_sha256": spec["expected_sha256"],
                "artifact_size_bytes": size,
                "scope": "base_jar_entries_only",
            },
            budget=budget,
        )
