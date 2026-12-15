"""Read binary Android resource declarations and their configured values."""

import struct
from bisect import bisect_right
from functools import lru_cache, partial

from .archive_errors import ArchiveError
from .resource_configurations import decode_arsc_configuration
from .resource_symbols import (
    AMBIGUOUS,
    INHERITED,
    group_resource_ids,
    inventory_name,
    inventory_symbol,
    render_resource_symbols,
)
from .resource_values import primitive_value, signed_int32

# AOSP libs/androidfw/include/androidfw/ResourceTypes.h (blob e330410e...).
_CHUNK = struct.Struct("<HHI")
_TYPE_HEADER = struct.Struct("<BBHIII")
_ENTRY = struct.Struct("<HHI")
_VALUE = struct.Struct("<HBBI")
_MAP_HEADER = struct.Struct("<II")
_MAP_VALUE = struct.Struct("<IHBBI")
_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_SPARSE_ENTRY = struct.Struct("<HH")
_POOL_HEADER = struct.Struct("<5I")
_SPAN = struct.Struct("<3I")
_TABLE = 0x0002
_STRING_POOL = 0x0001
_PACKAGE = 0x0200
_TYPE = 0x0201
_SPARSE = 0x01
_OFFSET16 = 0x02
_COMPLEX = 0x01
_COMPACT = 0x08
_VALUE_STRING = 0x03
_VALUE_REFERENCES = {0x01: "resource", 0x02: "attribute", 0x07: "resource", 0x08: "attribute"}
_MAP_TYPES = {
    "style": "style",
    "configVarying": "style",
    "array": "array",
    "plurals": "plurals",
    "attr": "attribute",
    "^attr-private": "attribute",
}
_ATTR_METADATA = {
    0x01000000 + i: key
    for i, key in enumerate(("format_flags", "min_int", "max_int", "localization"))
}
_QUANTITIES = {
    0x01000004 + i: quantity
    for i, quantity in enumerate(("other", "zero", "one", "two", "few", "many"))
}


def _invalid(reason):
    return ArchiveError(
        "invalid_resource_table", f"Invalid Android binary resource table: {reason}"
    )


def _u32(data, offset):
    return _U32.unpack_from(data, offset)[0]


def _chunk(data, start):
    remaining = len(data) - start
    if remaining < _CHUNK.size:
        raise _invalid("truncated chunk header")
    kind, header, size = _CHUNK.unpack_from(data, start)
    if not _CHUNK.size <= header <= size <= remaining or (header | size) & 3:
        raise _invalid("chunk bounds or alignment")
    return kind, header, data[start : start + size]


def _children(data, offset):
    while offset < len(data):
        kind, header, child = _chunk(data, offset)
        yield offset, kind, header, child
        offset += len(child)


def _packed_length(data, offset, end, width):
    if offset + width > end:
        raise _invalid("truncated string length")
    first = data[offset] if width == 1 else _U16.unpack_from(data, offset)[0]
    offset += width
    marker = 1 << (8 * width - 1)
    if first & marker:
        if offset + width > end:
            raise _invalid("truncated extended string length")
        second = data[offset] if width == 1 else _U16.unpack_from(data, offset)[0]
        return ((first ^ marker) << (8 * width)) | second, offset + width
    return first, offset


def _value_text_part(part):
    raw, encoding = part
    return raw, "android-utf-8" if encoding == "utf-8" else encoding


class _StringPool:
    def __init__(self, data, header):
        if header < 28:
            raise _invalid("truncated symbol string pool")
        count, styles, flags, start, style_start = _POOL_HEADER.unpack_from(data, 8)
        offsets_end = header + (count + styles) * 4
        if offsets_end > len(data) or (count and not offsets_end <= start <= len(data)):
            raise _invalid("string pool offsets are out of bounds")
        end = style_start or len(data)
        if not start <= end <= len(data) or (styles and not style_start):
            raise _invalid("style offsets are out of bounds")
        self.data, self.header, self.count = data, header, count
        self.start, self.end, self.utf8 = start, end, bool(flags & 0x100)
        self.styles = styles

    def name(self, index):
        if index >= self.count:
            raise _invalid("symbol string index is out of bounds")
        start = self.start + _u32(self.data, self.header + 4 * index)
        if self.utf8:
            _, offset = _packed_length(self.data, start, self.end, 1)
            length, offset = _packed_length(self.data, offset, self.end, 1)
            encoding, width = "utf-8", 1
        else:
            length, offset = _packed_length(self.data, start, self.end, 2)
            length *= 2
            encoding, width = "utf-16-le", 2
        stop = offset + length
        if stop + width > self.end or any(self.data[stop : stop + width]):
            raise _invalid("truncated or unterminated symbol string")
        return self.data[offset:stop], encoding

    def _style_offset(self, index):
        if index >= self.styles:
            return None
        offset = _u32(self.data, self.header + 4 * (self.count + index))
        if offset == 0xFFFFFFFF:
            return None
        pos = self.end + offset
        if offset & 3 or pos + _SPAN.size > len(self.data):
            raise _invalid("style span is out of bounds")
        return pos

    def styled(self, index):
        pos = self._style_offset(index)
        return pos is not None and _u32(self.data, pos) != 0xFFFFFFFF

    def spans(self, index):
        pos = self._style_offset(index)
        if pos is None:
            return
        while pos + _SPAN.size <= len(self.data):
            tag, start, last = _SPAN.unpack_from(self.data, pos)
            if tag == 0xFFFFFFFF:
                return
            yield *_value_text_part(self.name(tag)), start, last
            pos += _SPAN.size
        raise _invalid("unterminated style span list")


def _offsets(data, header, flags, count, entries):
    if flags & _SPARSE:
        previous = -1
        for index, offset in _SPARSE_ENTRY.iter_unpack(data[header : header + 4 * count]):
            if index <= previous:
                raise _invalid("sparse entry IDs are not strictly ordered")
            if entries is None or index in entries:
                yield index, offset * 4
            previous = index
    else:
        short = bool(flags & _OFFSET16)
        unit, sentinel, reader = (2, 0xFFFF, _U16) if short else (4, 0xFFFFFFFF, _U32)
        for index in range(count) if entries is None else entries:
            if index < count:
                offset = reader.unpack_from(data, header + unit * index)[0]
                if offset != sentinel:
                    yield index, offset * (4 if short else 1)


def _type_entries(data, header, type_offset, requested):
    if header < 24:
        raise _invalid("truncated type header")
    raw_id, flags, reserved, count, start, config_size = _TYPE_HEADER.unpack_from(data, 8)
    type_id = raw_id + type_offset
    if not raw_id or type_id > 0xFF or reserved or flags & ~(_SPARSE | _OFFSET16):
        raise _invalid("invalid type ID or entry layout")
    index_width = 2 if flags & _OFFSET16 and not flags & _SPARSE else 4
    if (
        not 4 <= config_size <= header - 20
        or count > 0x10000
        or not header + index_width * count <= start <= len(data)
        or start & 3
    ):
        raise _invalid("entry index or configuration bounds")
    if type_id not in requested:
        return
    for index, offset in _offsets(data, header, flags, count, requested[type_id]):
        pos = start + offset
        if offset & 3 or pos + _ENTRY.size > len(data):
            raise _invalid("entry header is out of bounds")
        size_or_key, entry_flags, full_key = _ENTRY.unpack_from(data, pos)
        if entry_flags & _COMPACT:
            if entry_flags & _COMPLEX:
                raise _invalid("compact entry also sets the complex flag")
            key = size_or_key
        else:
            minimum = 16 if entry_flags & _COMPLEX else 8
            if not minimum <= size_or_key <= len(data) - pos:
                raise _invalid("invalid resource entry header size")
            key = full_key
        yield type_id << 16 | index, raw_id - 1, key, (pos, size_or_key, entry_flags, full_key)


def _entry_value(data, entry):
    pos, size, flags, value = entry
    if flags & _COMPLEX:
        return None
    if flags & _COMPACT:
        kind = flags >> 8
    else:
        pos += size
        if pos + _VALUE.size > len(data):
            raise _invalid("truncated resource value")
        size, reserved, kind, value = _VALUE.unpack_from(data, pos)
        if reserved or not _VALUE.size <= size <= len(data) - pos:
            raise _invalid("invalid resource value header")
    return kind, value


def _map_positions(data, header):
    _, flags, _, count, start, _ = _TYPE_HEADER.unpack_from(data, 8)
    return sorted(start + offset for _, offset in _offsets(data, header, flags, count, None))


def _map_entry(data, entry, positions):
    pos, size, _, _ = entry
    next_entry = bisect_right(positions, pos)
    end = min(len(data), positions[next_entry]) if next_entry < len(positions) else len(data)
    start = pos + size
    if start > end:
        raise _invalid("map entry header crosses the next entry")
    parent, count = _MAP_HEADER.unpack_from(data, pos + _ENTRY.size)
    if count > (end - start) // _MAP_VALUE.size:
        raise _invalid("map values cross the entry bounds")
    return parent, data[start : start + count * _MAP_VALUE.size]


def _map_records(records):
    for key, value_size, reserved, kind, value in _MAP_VALUE.iter_unpack(records):
        if not key or value_size != _VALUE.size or reserved:
            raise _invalid("invalid map value")
        yield key, kind, value


def _add_style_references(parent, records, resource_id, edges, configuration_index):
    if parent:
        # The map parent is always treated as TYPE_DYNAMIC_REFERENCE in androidfw.
        target = edges.reference("resource", target_id=parent, dynamic=True, invalid=_invalid)
        edges.add(resource_id, "parent", target, configuration_index=configuration_index)
    for key, kind, value in _map_records(records):
        if not value or kind not in _VALUE_REFERENCES:
            continue
        attribute = edges.reference("attribute", target_id=key, invalid=_invalid)
        target = edges.reference(
            _VALUE_REFERENCES[kind],
            target_id=value,
            dynamic=kind in (0x07, 0x08),
            invalid=_invalid,
        )
        edges.add(
            resource_id,
            "item",
            target,
            attribute=attribute,
            configuration_index=configuration_index,
        )


def _file_bearing_type(symbol_type):
    # Like AAPT2, ordinary string/ID values are never file references.
    raw_type, encoding = symbol_type
    return all(raw_type != name.encode(encoding) for name in ("id", "string"))


def _value_file(value, value_pool):
    if value_pool is None:
        raise _invalid("missing table value string pool")
    raw, encoding = value_pool.name(value)
    prefix = "res/".encode(encoding)
    if raw[: len(prefix)] == prefix and not value_pool.styled(value):
        return raw, encoding
    return None


def _declared_value(values, kind, bits, value_pool, symbol_type):
    if kind in _VALUE_REFERENCES:
        return values.reference(
            kind=_VALUE_REFERENCES[kind],
            target_id=bits,
            dynamic=kind in (0x07, 0x08),
            invalid=_invalid,
        )
    if kind != _VALUE_STRING:
        raw_type, encoding = symbol_type
        if kind == 0x12 and bits == 0 and raw_type == "id".encode(encoding):
            return {"kind": "id", "raw_bits": "0x00000000"}
        return primitive_value(kind, bits)
    if value_pool is None:
        raise _invalid("missing table value string pool")
    if _file_bearing_type(symbol_type) and (path := _value_file(bits, value_pool)) is not None:
        return values.file(_value_text_part(path), invalid=_invalid)
    styled = value_pool.styled(bits)
    return values.string(
        "styled_string" if styled else "string",
        *_value_text_part(value_pool.name(bits)),
        invalid=_invalid,
        spans=value_pool.spans(bits) if styled else (),
    )


def _declared_map(values, parent, records, value_pool, symbol_type):
    raw_type, encoding = symbol_type
    if raw_type == "id".encode(encoding) and not (parent or records):
        return {"kind": "id"}  # Older toolchains sometimes compiled IDs as empty maps.
    compound_type = next(
        (kind for name, kind in _MAP_TYPES.items() if raw_type == name.encode(encoding)), "unknown"
    )
    metadata = {}
    if parent:
        metadata["parent"] = values.target(
            kind="resource", target_id=parent, dynamic=True, invalid=_invalid
        )
    if compound_type == "attribute":
        for key, kind, bits in _map_records(records):
            if field := _ATTR_METADATA.get(key):
                if kind not in (0x10, 0x11) or field in metadata:
                    raise _invalid("invalid or duplicate attribute map metadata")
                metadata[field] = signed_int32(bits) if field in ("min_int", "max_int") else bits
    return values.compound(
        compound_type,
        (
            (index, item)
            for index, item in enumerate(_map_records(records))
            if compound_type != "attribute" or item[0] not in _ATTR_METADATA
        ),
        render_member=partial(_map_member, values, compound_type, value_pool, symbol_type),
        **metadata,
    )


def _map_member(values, compound_type, value_pool, symbol_type, indexed):
    index, (key, kind, bits) = indexed
    row = {"key_id": f"0x{key:08x}"}
    if compound_type == "array":
        row.update(role="array_element", index=index)
    elif compound_type == "plurals" and key in _QUANTITIES:
        row.update(role="plural_form", quantity=_QUANTITIES[key])
    elif compound_type in ("style", "attribute") and key & 0x00FF0000:
        is_style = compound_type == "style"
        row.update(
            role="style_item" if is_style else "attribute_symbol",
            target=values.target(
                kind="attribute" if is_style else "resource", target_id=key, invalid=_invalid
            ),
        )
    else:
        row["role"] = "map_item"
    row["value"] = _declared_value(values, kind, bits, value_pool, symbol_type)
    return row


def _package_pools(package, header):
    type_pool_at, key_pool_at = _u32(package, 268), _u32(package, 276)
    offset = _u32(package, 284) if header >= 288 else 0
    if offset > 255:
        raise _invalid("type ID offset is out of range")
    wanted = {at for at in (type_pool_at, key_pool_at) if at}
    pools = {}
    for at, kind, size, child in _children(package, header):
        if at in wanted:
            if kind != _STRING_POOL:
                raise _invalid("package symbol offset does not point to a string pool")
            pools[at] = _StringPool(child, size)
    if wanted != pools.keys():
        raise _invalid("package symbol pool is not a direct child")
    return pools.get(type_pool_at), pools.get(key_pool_at), offset


def _package_name(package):
    name_end = next((p for p in range(12, 268, 2) if not any(package[p : p + 2])), 268)
    return package[12:name_end]


def _package_entries(
    package,
    header,
    requested,
    *,
    package_id,
    file_paths,
    value_pool,
    resource_references,
    style_references,
    configurations,
    values,
):
    package_name = (_package_name(package), "utf-16-le")
    types, keys, offset = _package_pools(package, header)
    matches = {}
    raw_slots = {}
    for _, kind, size, child in _children(package, header):
        if kind != _TYPE:
            continue
        map_positions = None
        configuration = None
        for number, type_index, key_index, entry in _type_entries(child, size, offset, requested):
            slot = (type_index, key_index)
            previous = matches.get(number)
            if previous is AMBIGUOUS:
                continue
            if raw_slots.get(number) != slot:
                raw_slots[number] = slot
                if types is None or keys is None:
                    matches[number] = INHERITED
                    continue
                name = (package_name, types.name(type_index), keys.name(key_index))
                # Identical names on different configurations describe one symbol.
                matches[number] = name if previous is None or previous == name else AMBIGUOUS
            else:
                name = previous
            if not isinstance(matches[number], tuple):
                continue
            source_id = package_id << 24 | number
            configuration_index = None
            if configurations is not None:
                if configuration is None:
                    configuration_size = _u32(child, 20)
                    configuration = decode_arsc_configuration(
                        child[20 : 20 + configuration_size],
                        invalid=_invalid,
                    )
                configuration_index = configurations.add(source_id, configuration)
            want_value = values is not None and values.wants_value()
            if entry[2] & _COMPLEX:
                raw_type, encoding = name[1]
                want_style = style_references is not None and raw_type == "style".encode(encoding)
                if want_style or want_value:
                    if map_positions is None:
                        map_positions = _map_positions(child, size)
                    parent, records = _map_entry(child, entry, map_positions)
                    if want_style:
                        _add_style_references(
                            parent, records, source_id, style_references, configuration_index
                        )
                    if want_value:
                        values.add(
                            source_id,
                            configuration_index,
                            _declared_map(values, parent, records, value_pool, name[1]),
                        )
                continue
            want_file = file_paths is not None and _file_bearing_type(name[1])
            if not want_file and resource_references is None and not want_value:
                continue
            value_kind, value = _entry_value(child, entry)
            if want_value:
                values.add(
                    source_id,
                    configuration_index,
                    _declared_value(values, value_kind, value, value_pool, name[1]),
                )
            if want_file and value_kind == _VALUE_STRING:
                file = _value_file(value, value_pool)
                if file is not None:
                    file_paths.add(
                        source_id, file, invalid=_invalid, configuration_index=configuration_index
                    )
            if resource_references is not None and value and value_kind in _VALUE_REFERENCES:
                resource_references.add(
                    source_id,
                    _VALUE_REFERENCES[value_kind],
                    target_id=value,
                    dynamic=value_kind in (0x07, 0x08),
                    invalid=_invalid,
                    configuration_index=configuration_index,
                )
    return matches


def _resource_table(data):
    kind, header, application = _chunk(memoryview(data), 0)
    if kind != _TABLE or header < 12 or len(application) != len(data):
        raise _invalid("expected one complete RES_TABLE chunk")
    return application, header


def _packages(application, header):
    packages = 0
    for _, kind, size, child in _children(application, header):
        if kind != _PACKAGE:
            continue
        packages += 1
        if size < 284:
            raise _invalid("truncated package header")
        package_id = _u32(child, 8)
        if package_id > 255:
            raise _invalid("package ID is out of range")
        yield package_id, size, child
    if packages != _u32(application, 8):
        raise _invalid("package count does not match table header")


def _inventory_type_chunks(package, header, offset):
    groups = {}
    for _, kind, size, child in _children(package, header):
        if kind == _TYPE:
            if size < 24 or not 1 <= child[8] <= 255 - offset:
                raise _invalid("invalid type inventory header or ID")
            groups.setdefault(child[8] + offset, []).append((size, child))
    return groups


def _inventory_slots(chunks, type_id, offset, keys):
    matches, conflicts = {}, {}
    for size, child in chunks:
        for number, _, key, _ in _type_entries(child, size, offset, {type_id: None}):
            key = 0 if keys is None else key
            previous = matches.setdefault(number, key)
            if previous != key:
                conflicts.setdefault(number, {previous}).add(key)
    return matches, conflicts


def iter_resource_symbols(data, *, package_name, resource_type, name_prefix, max_output_bytes):
    """Enumerate distinct APK IDs/keys, merging configurations of the same symbol."""
    application, header = _resource_table(data)
    encoded_package = package_name.encode("utf-16-le") if package_name is not None else None
    for package_id, size, package in _packages(application, header):
        raw_package = _package_name(package)
        if encoded_package is not None and raw_package != encoded_package:
            continue
        package_label = inventory_name((raw_package, "utf-16-le"), _invalid, max_output_bytes)
        types, keys, offset = _package_pools(package, size)
        for type_id, chunks in sorted(_inventory_type_chunks(package, size, offset).items()):
            type_label = (
                inventory_name(types.name(type_id - offset - 1), _invalid, max_output_bytes)
                if types is not None
                else None
            )
            if (resource_type is not None and type_label != resource_type) or (
                name_prefix is not None and (keys is None or type_label is None)
            ):
                continue
            matches, conflicts = _inventory_slots(chunks, type_id, offset, keys)
            for number, key in sorted(matches.items()):
                resource_id = package_id << 24 | number
                if keys is None or type_label is None:
                    yield inventory_symbol(package_label, type_label, None, resource_id)
                    continue
                names = dict.fromkeys(
                    inventory_name(keys.name(index), _invalid, max_output_bytes)
                    for index in (sorted(conflicts[number]) if number in conflicts else (key,))
                )
                for label in names:
                    if name_prefix is None or label.startswith(name_prefix):
                        yield inventory_symbol(package_label, type_label, label, resource_id)


def lookup_resource_ids(
    data,
    ids,
    *,
    max_output_bytes,
    file_paths=None,
    resource_references=None,
    style_references=None,
    configurations=None,
    values=None,
):
    application, header = _resource_table(data)
    requested = group_resource_ids(ids)
    value_pool = None
    if file_paths is not None or values is not None:
        for _, kind, size, child in _children(application, header):
            if kind == _STRING_POOL:
                value_pool = _StringPool(child, size)
                break
    matches = {}
    for package_id, size, child in _packages(application, header):
        if package_id not in requested:
            continue
        found = _package_entries(
            child,
            size,
            requested[package_id],
            package_id=package_id,
            file_paths=file_paths,
            value_pool=value_pool,
            resource_references=resource_references,
            style_references=style_references,
            configurations=configurations,
            values=values,
        )
        for number, name in found.items():
            number |= package_id << 24
            matches[number] = AMBIGUOUS if number in matches else name
    return render_resource_symbols(
        ids,
        matches,
        max_output_bytes=max_output_bytes,
        invalid=_invalid,
        file_paths=file_paths,
        resource_references=resource_references,
        style_references=style_references,
        configurations=configurations,
        values=values,
    )


def _requested_type_names(types, keys, offset, wanted):
    type_encoding = "utf-8" if types.utf8 else "utf-16-le"
    key_encoding = "utf-8" if keys.utf8 else "utf-16-le"
    encoded_types = {name.encode(type_encoding): entries for name, entries in wanted.items()}
    max_length = max(map(len, encoded_types))
    requested = {}
    for i in range(min(types.count, 255 - offset)):
        raw_name, _ = types.name(i)
        entries = encoded_types.get(raw_name) if len(raw_name) <= max_length else None
        if entries is not None:
            requested[i + 1 + offset] = {
                key.encode(key_encoding): name for key, name in entries.items()
            }
    return requested


def _key_matcher(keys, key_names):
    candidates = {raw for names in key_names.values() for raw in names}
    max_length = max(map(len, candidates))

    # Configurations reuse the same key pool. Bound the cache, not the search.
    @lru_cache(maxsize=4096)
    def match(index):
        raw_name, _ = keys.name(index)
        return bytes(raw_name) if len(raw_name) <= max_length and raw_name in candidates else None

    return match


def find_resource_ids_by_names(data, names):
    application, header = _resource_table(data)
    requested = {}
    for name in names:
        package_name, kind, entry = name
        requested.setdefault(package_name.encode("utf-16-le"), {}).setdefault(kind, {})[entry] = (
            name
        )

    found, inherited = {}, set()
    for package_id, size, package in _packages(application, header):
        wanted = requested.get(_package_name(package))
        if not wanted:
            continue
        types, keys, offset = _package_pools(package, size)
        if types is None or keys is None:
            inherited.update(name for entries in wanted.values() for name in entries.values())
            continue
        key_names = _requested_type_names(types, keys, offset, wanted)
        if not key_names:
            continue
        all_entries = dict.fromkeys(key_names)
        key_match = _key_matcher(keys, key_names)
        for _, kind, type_header, child in _children(package, size):
            if kind != _TYPE:
                continue
            for number, _, key, _ in _type_entries(child, type_header, offset, all_entries):
                name = key_names[number >> 16].get(key_match(key))
                if name is not None:
                    full_id = package_id << 24 | number
                    previous = found.get(name)
                    found[name] = full_id if previous is None or previous == full_id else AMBIGUOUS
    found.update(dict.fromkeys(inherited, INHERITED))
    return found
