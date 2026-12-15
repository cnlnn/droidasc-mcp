"""Shared resource IDs and bounded table response rendering."""

import json
import re
from bisect import bisect_left

from .archive_checks import safe_name
from .archive_errors import ArchiveError

_ID = re.compile(r"(?:[@?]\*?)?0[xX]([0-9a-fA-F]{8})")
_AXML_ID = re.compile(r"[@?](android:)?([0-9a-fA-F]{8})")
_NAMED_REF = re.compile(r"(?:([@?])\*?)?([^\s:/@?*]+):([^\s:/@?*]+)/([^\s:/@?*]+)")
AMBIGUOUS = object()
INHERITED = object()
UNASSIGNED = object()


def parse_resource_references(raw, max_page_size, *, max_output_bytes):
    if not isinstance(raw, list) or not 1 <= len(raw) <= max_page_size:
        raise ArchiveError("invalid_query", f"Supply 1 to {max_page_size} resource references")
    refs = []
    name_bytes_lower_bound = 0
    for value in raw:
        match = _ID.fullmatch(value) if isinstance(value, str) else None
        axml = _AXML_ID.fullmatch(value) if match is None and isinstance(value, str) else None
        if match is None and axml is None:
            if isinstance(value, str) and len(value) > max_output_bytes:
                raise _response_limit()
            name = _NAMED_REF.fullmatch(value) if isinstance(value, str) else None
            if not name or not value.isprintable() or (name[1] == "?" and name[3] != "attr"):
                raise ArchiveError(
                    "invalid_query", "Use an eight-digit hex resource ID or package:type/name"
                )
            parts = (name[2], name[3], name[4])
            # All named rows echo the name, so reject before encoding lookup keys.
            name_bytes_lower_bound += sum(map(len, parts)) + 2
            if name_bytes_lower_bound > max_output_bytes:
                raise _response_limit()
            refs.append(parts)
            continue
        resource_id = int(match[1] if match else axml[2], 16)
        if axml and axml[1] and resource_id >> 24 != 1:
            raise ArchiveError("invalid_query", "The android: prefix requires package ID 0x01")
        if not resource_id & 0x00FF0000:
            raise ArchiveError("invalid_query", "Android resource IDs require a nonzero type byte")
        refs.append(resource_id)
    return refs


def group_resource_ids(ids):
    requested = {}
    for resource_id in ids:
        package_id, tail = divmod(resource_id, 1 << 24)
        type_id, entry_id = divmod(tail, 1 << 16)
        requested.setdefault(package_id, {}).setdefault(type_id, set()).add(entry_id)
    return requested


def _name(part, invalid):
    try:
        name = bytes(part[0]).decode(part[1]) if part is not None else ""
    except UnicodeDecodeError as exc:
        raise invalid("invalid string encoding in symbol name") from exc
    if not name or any(char.isspace() or not char.isprintable() or char in "/:" for char in name):
        raise invalid("invalid symbol component")
    return name


def _response_limit():
    return ArchiveError("response_limit", "Split resource_ids into smaller batches")


def inventory_name(part, invalid, max_output_bytes):
    if part is not None:
        raw, encoding = part
        if len(raw) // (2 if encoding == "utf-16-le" else 1) > max_output_bytes:
            raise ArchiveError(
                "response_limit", "A resource symbol does not fit the response budget"
            )
    return _name(part, invalid)


def inventory_symbol(package, resource_type, name, resource_id):
    row = {"package": package, "name_status": "declared" if name is not None else "inherited"}
    if resource_type is not None:
        row["resource_type"] = resource_type
    if name is not None:
        row.update(name=name, resource_name=f"{package}:{resource_type}/{name}")
    if resource_id is not None:
        row["resource_id"] = f"0x{resource_id:08x}"
    return row


def parse_inventory_filters(query):
    filters = {key: query.get(key) for key in ("package_name", "resource_type", "name_prefix")}
    if filters["name_prefix"] == "":
        filters["name_prefix"] = None
    for key, value in filters.items():
        if value is not None and (
            not isinstance(value, str)
            or not value.isprintable()
            or any(char.isspace() or char in "/:" for char in value)
        ):
            raise ArchiveError("invalid_query", f"{key} must be a literal resource name component")
    return filters


def inventory_page(rows, offset, limit, budget):
    items, used, total, full = [], 0, 0, False
    for ordinal, row in enumerate(rows):
        total = ordinal + 1
        if ordinal < offset or full or len(items) == limit:
            continue
        used += len(json.dumps(row)) + (2 if items else 0)
        if used >= budget:
            full = True
            continue
        items.append(row)
    if full and not items:
        raise ArchiveError("response_limit", "A resource symbol does not fit the response budget")
    end = offset + len(items)
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": end < total,
        "next_offset": end if end < total else None,
        **(
            {"page_limited_by": "response_bytes", "response_byte_limit": budget - 1} if full else {}
        ),
    }


def lookup_resource_references(
    data,
    refs,
    *,
    max_output_bytes,
    file_paths,
    resource_references,
    style_references,
    configurations,
    values=None,
    lookup_ids,
    find_named_ids,
):
    options = {
        "max_output_bytes": max_output_bytes,
        "file_paths": file_paths,
        "resource_references": resource_references,
        "style_references": style_references,
        "configurations": configurations,
        "values": values,
    }
    names = {ref for ref in refs if isinstance(ref, tuple)}
    if not names:
        return lookup_ids(data, refs, **options)

    found = find_named_ids(data, names)
    targets = [found.get(ref) if isinstance(ref, tuple) else ref for ref in refs]
    ids = list(dict.fromkeys(target for target in targets if isinstance(target, int)))
    rows_by_id = dict(zip(ids, lookup_ids(data, ids, **options), strict=True)) if ids else {}
    rows = []
    used = 2
    for ref, target in zip(refs, targets, strict=True):
        if isinstance(ref, int):
            row = rows_by_id[ref]
        else:
            name = f"{ref[0]}:{ref[1]}/{ref[2]}"
            if isinstance(target, int):
                row = dict(rows_by_id[target], resource_name=name)
                if row["status"] == "ok" and row["symbol_name"] != name:
                    raise ArchiveError(
                        "invalid_resource_table", "Named and numeric declarations differ"
                    )
            else:
                code = {
                    AMBIGUOUS: "ambiguous_resource_name",
                    INHERITED: "resource_symbol_pool_unavailable",
                    UNASSIGNED: "resource_id_unassigned",
                }.get(target, "resource_name_not_declared")
                row = {"resource_name": name, "status": "not_applicable", "code": code}
        used += len(json.dumps(row)) + (2 if rows else 0)
        if used > max_output_bytes:
            raise _response_limit()
        rows.append(row)
    return rows


class ResourceConfigurations:
    def __init__(self, *, max_output_bytes):
        self.remaining = max_output_bytes
        self.by_id = {}

    def add(self, resource_id, configuration):
        records = self.by_id.setdefault(resource_id, {})
        digest = configuration["raw_sha256"]
        if digest not in records:
            self.remaining -= len(json.dumps(configuration)) + 2
            if self.remaining < 0:
                raise _response_limit()
            records[digest] = (len(records), configuration)
        return records[digest][0]

    def for_id(self, resource_id):
        return [config for _, config in self.by_id.get(resource_id, {}).values()]


def _mention_configuration(row, index):
    if index is None:
        return 0
    indices = row.get("configuration_indices")
    if indices is None:
        row["configuration_indices"] = [index]
        return len(', "configuration_indices": []') + len(str(index))
    pos = bisect_left(indices, index)
    if pos == len(indices) or indices[pos] != index:
        indices.insert(pos, index)
        return 2 + len(str(index))
    return 0


class ResourceFilePaths:
    def __init__(self, entries, *, prefix, max_output_bytes):
        self.entries = entries
        self.prefix = prefix
        self.max_output_bytes = max_output_bytes
        self.remaining = max_output_bytes
        self.by_id = {}

    def add(self, resource_id, part, *, invalid, configuration_index=None):
        raw, encoding = part
        if len(raw) // (2 if encoding == "utf-16-le" else 1) > self.max_output_bytes:
            raise _response_limit()
        try:
            name = safe_name(bytes(raw).decode(encoding))
        except (ArchiveError, UnicodeDecodeError) as exc:
            raise invalid("invalid file reference path") from exc
        if name.endswith("/"):
            raise invalid("file reference points to a directory path")
        path = self.prefix + name
        targets = self.by_id.setdefault(resource_id, {})
        if path not in targets:
            info = self.entries.get(path)
            status = (
                "member_present" if info is not None and not info.is_dir() else "member_missing"
            )
            row = {"path": path, "status": status}
            _mention_configuration(row, configuration_index)
            self.remaining -= len(json.dumps(row)) + 2
            targets[path] = row
        else:
            self.remaining -= _mention_configuration(targets[path], configuration_index)
        if self.remaining < 0:
            raise _response_limit()

    def for_id(self, resource_id):
        targets = self.by_id.get(resource_id, {})
        return [targets[path] for path in sorted(targets)]


def _reference_key(row):
    return (
        row["kind"],
        row.get("resource_id", ""),
        row.get("resource_name", ""),
        row["dynamic"],
        int(row["private"]) if "private" in row else -1,
    )


class _ResourceEdges:
    def __init__(self, *, max_output_bytes):
        self.max_output_bytes = max_output_bytes
        self.remaining = max_output_bytes
        self.by_id = {}

    def reference(self, kind, *, target_id=None, name=None, dynamic=False, private=None, invalid):
        target_name = ""
        if name is not None:
            raw, encoding = name
            if len(raw) > self.max_output_bytes:
                raise _response_limit()
            try:
                target_name = bytes(raw).decode(encoding)
            except UnicodeDecodeError as exc:
                raise invalid("invalid reference name encoding") from exc
            if any(char.isspace() or not char.isprintable() for char in target_name):
                raise invalid("invalid reference name")
        if not target_id and not target_name:
            return None
        row = {"kind": kind, "dynamic": dynamic}
        if target_id:
            row["resource_id"] = f"0x{target_id:08x}"
        if target_name:
            row["resource_name"] = target_name
        if private is not None:
            row["private"] = private
        return row

    def _add_row(self, resource_id, key, row, configuration_index):
        targets = self.by_id.setdefault(resource_id, {})
        if key in targets:
            self.remaining -= _mention_configuration(targets[key], configuration_index)
        else:
            _mention_configuration(row, configuration_index)
            self.remaining -= len(json.dumps(row)) + 2
            targets[key] = row
        if self.remaining < 0:
            raise _response_limit()

    def for_id(self, resource_id):
        targets = self.by_id.get(resource_id, {})
        return [targets[key] for key in sorted(targets)]


class ResourceReferences(_ResourceEdges):
    def add(
        self,
        resource_id,
        kind,
        *,
        target_id=None,
        name=None,
        dynamic=False,
        private=None,
        invalid,
        configuration_index=None,
    ):
        row = self.reference(
            kind,
            target_id=target_id,
            name=name,
            dynamic=dynamic,
            private=private,
            invalid=invalid,
        )
        if row is not None:
            self._add_row(resource_id, _reference_key(row), row, configuration_index)


class ResourceStyleReferences(_ResourceEdges):
    def add(self, resource_id, role, target, *, attribute=None, configuration_index=None):
        row = {"role": role, "target": target}
        if attribute is not None:
            row["attribute"] = attribute
        key = (
            role == "item",
            _reference_key(attribute) if attribute else (),
            _reference_key(target),
        )
        self._add_row(resource_id, key, row, configuration_index)


def render_resource_symbols(
    ids,
    matches,
    *,
    max_output_bytes,
    invalid,
    file_paths=None,
    resource_references=None,
    style_references=None,
    configurations=None,
    values=None,
):
    rows = []
    used = 2  # Array brackets; the worker also checks the full response envelope.
    for resource_id in ids:
        row = {"resource_id": f"0x{resource_id:08x}"}
        parts = matches.get(resource_id)
        if isinstance(parts, tuple):
            # Raw encoded lengths give a lower bound before allocating decoded strings.
            if (
                sum(
                    len(raw) // (2 if encoding == "utf-16-le" else 1)
                    for raw, encoding in (part for part in parts if part is not None)
                )
                > max_output_bytes
            ):
                raise _response_limit()
            package, kind, entry = (_name(part, invalid) for part in parts)
            row.update(status="ok", symbol_name=f"{package}:{kind}/{entry}")
            if file_paths is not None:
                row["files"] = file_paths.for_id(resource_id)
            if resource_references is not None:
                row["references"] = resource_references.for_id(resource_id)
            if style_references is not None:
                row["style_references"] = style_references.for_id(resource_id)
            if configurations is not None:
                configs = configurations.for_id(resource_id)
                if configs is not None:
                    row["configurations"] = configs
            if values is not None:
                declared = values.for_id(resource_id)
                if declared is not None:
                    row["values"] = declared
        else:
            code = {
                AMBIGUOUS: "ambiguous_resource_id",
                INHERITED: "resource_symbol_pool_unavailable",
            }.get(parts, "resource_id_not_declared")
            row.update(status="not_applicable", code=code)
        used += len(json.dumps(row)) + (2 if rows else 0)
        if used > max_output_bytes:
            raise _response_limit()
        rows.append(row)
    return rows
