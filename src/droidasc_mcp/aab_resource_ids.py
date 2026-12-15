"""Look up module-local AAPT2 symbols and their direct declarations."""

from functools import partial

from .aapt_proto import wire_fields
from .archive_errors import ArchiveError
from .resource_configurations import append_qualifier, configuration_record
from .resource_symbols import (
    AMBIGUOUS,
    UNASSIGNED,
    _response_limit,
    group_resource_ids,
    inventory_name,
    inventory_symbol,
    render_resource_symbols,
)
from .resource_values import float32, primitive_value, signed_int32

_CONFIGURATION_AXES = (
    "",
    "mcc",
    "mnc",
    "locale",
    "layout_direction",
    "screen_width",
    "screen_height",
    "screen_width_dp",
    "screen_height_dp",
    "smallest_screen_width_dp",
    "screen_layout_size",
    "screen_layout_long",
    "screen_round",
    "wide_color_gamut",
    "hdr",
    "orientation",
    "ui_mode_type",
    "ui_mode_night",
    "density",
    "touchscreen",
    "keys_hidden",
    "keyboard",
    "nav_hidden",
    "navigation",
    "sdk_version",
    "product",
    "grammatical_gender",
)
_STRING_AXES = (3, 25)
_PRIMITIVES = {6: 0x10, 7: 0x11, 8: 0x12, 9: 0x1C, 10: 0x1D, 11: 0x1E, 12: 0x1F, 13: 0x05, 14: 0x06}
_QUANTITIES = ("zero", "one", "two", "few", "many", "other")


def _invalid(reason):
    return ArchiveError("invalid_resource_table", f"Invalid AAPT2 resource table: {reason}")


def _records(data, field):
    for number, wire, value in wire_fields(data, _invalid):
        if number == field:
            if wire != 2:
                raise _invalid("unexpected declaration field wire type")
            yield value


def _metadata(data, minimum, maximum):
    number = name = None
    for field, wire, value in wire_fields(data, _invalid):
        if field == 1:
            if wire != 2 or number is not None:
                raise _invalid("invalid or duplicate ID wrapper")
            number = 0
            explicit = False
            for inner, kind, integer in wire_fields(value, _invalid):
                if inner == 1:
                    if kind != 0 or explicit:
                        raise _invalid("invalid or duplicate numeric ID")
                    number = integer
                    explicit = True
            if not minimum <= number <= maximum:
                raise _invalid("numeric ID outside its declared range")
        elif field == 2:
            if wire != 2 or name is not None:
                raise _invalid("invalid or duplicate symbol component")
            name = value
    return number, name


def _single_message(data, fields, label):
    matched_field = matched_value = None
    for field, wire, value in wire_fields(data, _invalid):
        if field in fields:
            if wire != 2 or matched_field is not None:
                raise _invalid(f"invalid or duplicate {label}")
            matched_field, matched_value = field, value
    return matched_field, matched_value


def _decode_configuration(raw, max_output_bytes):
    qualifiers, unrecognized = {}, []
    if raw is not None:
        known, unknown = set(), set()
        for field, kind, value in wire_fields(raw, _invalid):
            if field >= len(_CONFIGURATION_AXES):
                unknown.add(field)
                if len(unknown) * 10 > max_output_bytes:
                    raise _response_limit()
                continue
            is_string = field in _STRING_AXES
            if field in known or kind != (2 if is_string else 0):
                raise _invalid("invalid or duplicate configuration axis")
            known.add(field)
            if is_string:
                if len(value) > max_output_bytes:
                    raise _response_limit()
                try:
                    value = bytes(value).decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise _invalid("invalid configuration text encoding") from exc
                if value and not value.isprintable():
                    raise _invalid("invalid configuration text")
            elif value > 0xFFFFFFFF:
                raise _invalid("configuration axis outside its declared range")
            append_qualifier(qualifiers, unrecognized, _CONFIGURATION_AXES[field], value)
        unrecognized.extend(f"field_{field}" for field in unknown)
    return configuration_record(raw, qualifiers, unrecognized)


def _configured_values(entry, *, provenance):
    # Entry.config_value=6 does not include flag_disabled_config_value=8.
    for config in _records(entry, 6):
        _, value = _single_message(config, (2,), "configuration value")
        if value is None:
            continue
        field, item = _single_message(value, (4, 5), "value alternative")
        if field is not None:
            raw = _single_message(config, (1,), "configuration")[1] if provenance else None
            yield field, item, raw


def _selected_fields(data, types, label):
    found = {}
    for field, wire, value in wire_fields(data, _invalid):
        if field in types:
            if wire != types[field] or field in found:
                raise _invalid(f"invalid or duplicate {label}")
            found[field] = value
    return found


def _reference_arguments(data):
    # AAPT2 Reference: optional ID/name, private bool and wrapped dynamic bool.
    fields = _selected_fields(data, {1: 0, 2: 0, 3: 2, 4: 0, 5: 2}, "reference field")
    kind, target_id, name = fields.get(1, 0), fields.get(2, 0), fields.get(3)
    private = fields.get(4)
    dynamic = (
        _selected_fields(fields[5], {1: 0}, "dynamic reference flag").get(1, 0)
        if 5 in fields
        else 0
    )
    if (
        kind not in (0, 1)
        or target_id > 0xFFFFFFFF
        or private not in (None, 0, 1)
        or dynamic not in (0, 1)
    ):
        raise _invalid("invalid reference kind, ID, or flag")
    return {
        "kind": "attribute" if kind == 1 else "resource",
        "target_id": target_id or None,
        "name": (name, "utf-8") if name else None,
        "dynamic": bool(dynamic),
        "private": bool(private) if private is not None else None,
        "invalid": _invalid,
    }


def _proto_primitive(data):
    types = {1: 2, 2: 2, 3: 5, 4: 5, 5: 5, **dict.fromkeys(_PRIMITIVES, 0)}
    fields = _selected_fields(data, types, "primitive alternative")
    if not fields:
        return {"kind": "unknown"}
    if len(fields) != 1:
        raise _invalid("multiple primitive alternatives")
    field, data = next(iter(fields.items()))
    if field in (1, 2):
        return {"kind": "null" if field == 1 else "empty"}
    if field in (3, 4, 5):
        bits = int.from_bytes(data, "little")
        if field == 3:
            return primitive_value(0x04, bits)
        return {
            "kind": "legacy_dimension" if field == 4 else "legacy_fraction",
            "raw_bits": f"0x{bits:08x}",
            "value": float32(bits),
        }
    if field == 6 and data >= 0xFFFFFFFF80000000:
        data &= 0xFFFFFFFF  # Negative protobuf int32 is sign-extended on the wire.
    if data > 0xFFFFFFFF or (field == 8 and data not in (0, 1)):
        raise _invalid("primitive value exceeds its declared range")
    return primitive_value(_PRIMITIVES[field], data)


def _proto_int32(value):
    if value >= 0xFFFFFFFF80000000:
        value &= 0xFFFFFFFF
    if value > 0xFFFFFFFF:
        raise _invalid("signed integer exceeds its declared range")
    return signed_int32(value)


def _string_spans(item):
    for span in _records(item, 2):
        fields = _selected_fields(span, {1: 2, 2: 0, 3: 0}, "styled string span")
        if not fields.get(1):
            raise _invalid("styled string span has no tag")
        yield fields[1], "utf-8", fields.get(2, 0), fields.get(3, 0)


def _declared_value(values, kind, item):
    if kind == 1:
        return values.reference(**_reference_arguments(item))
    if kind in (2, 3, 4):
        _, raw = _single_message(item, (1,), "declared string")
        return values.string(
            ("string", "raw_string", "styled_string")[kind - 2],
            raw or b"",
            "utf-8",
            invalid=_invalid,
            spans=_string_spans(item) if kind == 4 else (),
        )
    if kind == 5:
        _, path = _single_message(item, (1,), "file path")
        if not path:
            raise _invalid("empty or missing file path")
        return values.file((path, "utf-8"), invalid=_invalid)
    if kind == 6:
        return {"kind": "id"}
    if kind == 7:
        return _proto_primitive(item)
    return {"kind": "unknown"}


def _member_target(values, encoded, kind):
    if encoded is None:
        raise _invalid("missing compound member reference")
    arguments = _reference_arguments(encoded)
    # Style/styleable keys are attributes even when serialized as plain References.
    if kind == "resource" and arguments["kind"] != kind:
        raise _invalid("invalid compound member reference kind")
    arguments["kind"] = kind
    target = values.target(**arguments)
    if target is None:
        raise _invalid("empty compound member reference")
    return target


def _member_value(values, encoded):
    if encoded is None:
        raise _invalid("missing compound member value")
    return _declared_value(values, *_single_message(encoded, range(1, 8), "member item"))


def _attribute_symbol(values, item):
    fields = _selected_fields(item, {3: 2, 4: 0, 5: 0}, "attribute symbol")
    bits, kind = fields.get(4, 0), fields.get(5, 0) or 0x10
    if bits > 0xFFFFFFFF or kind > 0xFF:
        raise _invalid("attribute symbol exceeds its declared range")
    return {
        "role": "attribute_symbol",
        "target": _member_target(values, fields.get(3), "resource"),
        "value": primitive_value(kind, bits),
    }


def _style_member(values, entry):
    fields = _selected_fields(entry, {3: 2, 4: 2}, "style entry field")
    return {
        "role": "style_item",
        "target": _member_target(values, fields.get(3), "attribute"),
        "value": _member_value(values, fields.get(4)),
    }


def _indexed_member(values, styleable, indexed):
    index, entry = indexed
    _, encoded = _single_message(entry, (3,), "indexed compound entry")
    if styleable:
        return {
            "role": "styleable_attribute",
            "index": index,
            "target": _member_target(values, encoded, "attribute"),
        }
    return {"role": "array_element", "index": index, "value": _member_value(values, encoded)}


def _plural_member(values, entry):
    fields = _selected_fields(entry, {3: 0, 4: 2}, "plural entry")
    quantity = fields.get(3, 0)
    if quantity >= len(_QUANTITIES):
        raise _invalid("unknown plural quantity")
    return {
        "role": "plural_form",
        "quantity": _QUANTITIES[quantity],
        "value": _member_value(values, fields.get(4)),
    }


def _declared_compound(values, kind, compound):
    if kind == 1:
        fields = _selected_fields(compound, {1: 0, 2: 0, 3: 0}, "attribute constraint")
        flags = fields.get(1, 0)
        if flags > 0xFFFFFFFF:
            raise _invalid("attribute flags exceed their declared range")
        metadata = {"format_flags": flags}
        if flags & 4:
            # Proto3 omits numerically zero bounds; AAPT2 writes the full int32 range otherwise.
            minimum, maximum = (_proto_int32(fields.get(key, 0)) for key in (2, 3))
            if minimum != -(1 << 31):
                metadata["min_int"] = minimum
            if maximum != (1 << 31) - 1:
                metadata["max_int"] = maximum
        return values.compound(
            "attribute",
            _records(compound, 4),
            render_member=partial(_attribute_symbol, values),
            **metadata,
        )
    if kind == 2:
        _, parent = _single_message(compound, (1,), "style parent")
        metadata = {} if parent is None else {"parent": _member_target(values, parent, "resource")}
        return values.compound(
            "style", _records(compound, 3), render_member=partial(_style_member, values), **metadata
        )
    if kind in (3, 4):
        return values.compound(
            "styleable" if kind == 3 else "array",
            enumerate(_records(compound, 1)),
            render_member=partial(_indexed_member, values, kind == 3),
        )
    if kind == 5:
        return values.compound(
            "plurals", _records(compound, 1), render_member=partial(_plural_member, values)
        )
    if kind == 6:
        _, raw = _single_message(compound, (1,), "macro body")
        return values.macro(raw or b"", invalid=_invalid)
    return values.compound("unknown")


def _add_style_references(collector, resource_id, style, configuration_index):
    # AAPT2 Style.parent=1; Style.entry=3; Style.Entry.key=3, item=4.
    _, encoded_parent = _single_message(style, (1,), "style parent")
    if encoded_parent is not None:
        arguments = _reference_arguments(encoded_parent)
        if arguments["kind"] != "resource":
            raise _invalid("style parent is not a resource reference")
        parent = collector.reference(**arguments)
        if parent is not None:
            collector.add(resource_id, "parent", parent, configuration_index=configuration_index)
    for entry in _records(style, 3):
        fields = _selected_fields(entry, {3: 2, 4: 2}, "style entry field")
        if 4 not in fields:
            continue
        field, encoded_target = _single_message(fields[4], range(1, 8), "style item alternative")
        if field != 1:
            continue
        target = collector.reference(**_reference_arguments(encoded_target))
        if target is None:
            continue
        if 3 not in fields:
            raise _invalid("style reference has no attribute key")
        arguments = _reference_arguments(fields[3])
        # AAPT2 serializes a style's attribute key as a plain Reference.
        arguments["kind"] = "attribute"
        attribute = collector.reference(**arguments)
        if attribute is None:
            raise _invalid("style reference has no attribute key")
        collector.add(
            resource_id,
            "item",
            target,
            attribute=attribute,
            configuration_index=configuration_index,
        )


def _named(data, field, choices, minimum, maximum):
    longest = max(map(len, choices))
    for child in _records(data, field):
        number, name = _metadata(child, minimum, maximum)
        # Only materialize components short enough to match a requested name.
        if name is not None and len(name) <= longest and (choice := choices.get(bytes(name))):
            yield child, number, choice


def find_resource_ids_by_names(data, names):
    """Find exact declarations without building an index of the module's other resources."""
    wanted = {}
    for key in names:
        package, kind, entry = (part.encode("utf-8") for part in key)
        wanted.setdefault(package, {}).setdefault(kind, {})[entry] = key
    found = {}
    if not wanted:
        return found
    for package, package_id, types in _named(memoryview(data), 2, wanted, 0, 0xFF):
        for resource_type, type_id, entries in _named(package, 3, types, 1, 0xFF):
            for _, entry_id, key in _named(resource_type, 3, entries, 0, 0xFFFF):
                if key in found:
                    found[key] = AMBIGUOUS
                elif package_id is None or type_id is None or entry_id is None:
                    found[key] = UNASSIGNED
                else:
                    found[key] = package_id << 24 | type_id << 16 | entry_id
    return found


def iter_resource_symbols(data, *, package_name, resource_type, name_prefix, max_output_bytes):
    """Enumerate wire-order declarations, including names without finalized IDs."""
    package_filter = package_name.encode("utf-8") if package_name is not None else None
    type_filter = resource_type.encode("utf-8") if resource_type is not None else None
    prefix = name_prefix.encode("utf-8") if name_prefix is not None else None

    def label(raw):
        return inventory_name(
            (raw, "utf-8") if raw is not None else None, _invalid, max_output_bytes
        )

    for package in _records(memoryview(data), 2):
        package_id, raw_package = _metadata(package, 0, 0xFF)
        if package_filter is not None and raw_package != package_filter:
            continue
        package_label = label(raw_package)
        for type_data in _records(package, 3):
            type_id, raw_type = _metadata(type_data, 1, 0xFF)
            if type_filter is not None and raw_type != type_filter:
                continue
            type_label = label(raw_type)
            for entry in _records(type_data, 3):
                entry_id, raw_name = _metadata(entry, 0, 0xFFFF)
                if prefix is not None and (raw_name is None or raw_name[: len(prefix)] != prefix):
                    continue
                resource_id = (
                    package_id << 24 | type_id << 16 | entry_id
                    if None not in (package_id, type_id, entry_id)
                    else None
                )
                yield inventory_symbol(package_label, type_label, label(raw_name), resource_id)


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
    """Return selected declarations; scan beyond early hits to detect ambiguity."""
    requested = group_resource_ids(ids)
    matches = {}
    value_entries = {}
    # ResourceTable.package=2; Package.type=3; Type.entry=3. Child fields may
    # precede ID/name on the wire, so use a second scan, not a retained index.
    for package in _records(memoryview(data), 2):
        package_id, package_name = _metadata(package, 0, 0xFF)
        if package_id not in requested:
            continue
        types = requested[package_id]
        for resource_type in _records(package, 3):
            type_id, type_name = _metadata(resource_type, 1, 0xFF)
            if type_id not in types:
                continue
            entries = types[type_id]
            for entry in _records(resource_type, 3):
                entry_id, entry_name = _metadata(entry, 0, 0xFFFF)
                if entry_id not in entries:
                    continue
                resource_id = package_id << 24 | type_id << 16 | entry_id
                if resource_id in matches:
                    matches[resource_id] = AMBIGUOUS
                    value_entries.pop(resource_id, None)
                    continue
                matches[resource_id] = tuple(
                    (part, "utf-8") if part is not None else None
                    for part in (package_name, type_name, entry_name)
                )
                if (
                    file_paths is not None
                    or resource_references is not None
                    or (style_references is not None and type_name == b"style")
                    or configurations is not None
                    or values is not None
                ):
                    value_entries[resource_id] = (entry, type_name == b"style")
    for resource_id, (entry, is_style) in value_entries.items():
        for field, value, configuration in _configured_values(
            entry, provenance=configurations is not None
        ):
            index = (
                configurations.add(
                    resource_id, _decode_configuration(configuration, max_output_bytes)
                )
                if configurations is not None
                else None
            )
            want_value = values is not None and values.wants_value()
            if field == 4 and (
                file_paths is not None or resource_references is not None or want_value
            ):
                kind, item = _single_message(value, range(1, 8), "item alternative")
                if want_value:
                    values.add(resource_id, index, _declared_value(values, kind, item))
                if kind == 5 and file_paths is not None:
                    _, path = _single_message(item, (1,), "file path")
                    if not path:
                        raise _invalid("empty or missing file path")
                    file_paths.add(
                        resource_id, (path, "utf-8"), invalid=_invalid, configuration_index=index
                    )
                elif kind == 1 and resource_references is not None:
                    arguments = _reference_arguments(item)
                    if arguments["target_id"] or arguments["name"]:
                        resource_references.add(resource_id, **arguments, configuration_index=index)
            elif field == 5 and (want_value or (is_style and style_references is not None)):
                kind, compound = _single_message(value, range(1, 7), "compound alternative")
                if want_value:
                    values.add(resource_id, index, _declared_compound(values, kind, compound))
                if is_style and style_references is not None and kind == 2:
                    _add_style_references(style_references, resource_id, compound, index)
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
