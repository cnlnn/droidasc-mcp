"""Static configuration axes shared by binary and protobuf resource tables."""

import hashlib
import struct

# Values are in AAPT2 Configuration.proto order; unset is represented by omission.
_ENUMS = {
    "layout_direction": ("ldltr", "ldrtl"),
    "screen_layout_size": ("small", "normal", "large", "xlarge"),
    "screen_layout_long": ("long", "notlong"),
    "screen_round": ("round", "notround"),
    "wide_color_gamut": ("widecg", "nowidecg"),
    "hdr": ("highdr", "lowdr"),
    "orientation": ("port", "land", "square"),
    "ui_mode_type": ("normal", "desk", "car", "television", "appliance", "watch", "vrheadset"),
    "ui_mode_night": ("night", "notnight"),
    "touchscreen": ("notouch", "stylus", "finger"),
    "keys_hidden": ("keysexposed", "keyshidden", "keyssoft"),
    "keyboard": ("nokeys", "qwerty", "12key"),
    "nav_hidden": ("navexposed", "navhidden"),
    "navigation": ("nonav", "dpad", "trackball", "wheel"),
    "grammatical_gender": ("neuter", "feminine", "masculine"),
}


def append_qualifier(qualifiers, unrecognized, axis, value):
    if not value:
        return
    if axis in _ENUMS:
        options = _ENUMS[axis]
        if not 1 <= value <= len(options):
            unrecognized.append(axis)
            return
        value = options[value - 1]
    elif axis == "mnc" and value == 0xFFFF:
        value = 0  # Android distinguishes the explicit mnc00 qualifier from unset.
    elif axis == "density":
        value = {0xFFFE: "anydpi", 0xFFFF: "nodpi"}.get(value, value)
    qualifiers[axis] = value


def configuration_record(raw, qualifiers, unrecognized):
    return {
        "qualifiers": qualifiers,
        "raw_sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None,
        "unrecognized": sorted(set(unrecognized)),
    }


def _locale_code(pair, base, *, region=False):
    first, second = pair
    if not (first or second):
        return ""
    if first & 0x80:
        chars = bytes(
            (
                base + (second & 0x1F),
                base + (((first & 3) << 3) | (second >> 5)),
                base + ((first & 0x7C) >> 2),
            )
        )
        valid = chars.isdigit() if region else chars.isalpha()
    else:
        chars = pair
        valid = chars.isalpha()
    return chars.decode("ascii") if valid else None


def _locale_subtag(raw, minimum, *, alpha=False):
    if not any(raw):
        return ""
    tag = raw.rstrip(b"\0")
    if len(tag) < minimum or not (tag.isalpha() if alpha else tag.isalnum()):
        return None
    return tag.decode("ascii")


def _arsc_locale(data, unrecognized):
    language = _locale_code(data[8:10], ord("a"))
    region = _locale_code(data[10:12], ord("0"), region=True)
    script = _locale_subtag(data[36:40], 4, alpha=True)
    variant = _locale_subtag(data[40:48], 4)
    numbering = _locale_subtag(data[53:61], 3)
    tags = (language, script, region, variant, numbering)
    if any(tag is None for tag in tags) or (not language and any(tags[1:])):
        unrecognized.append("locale")
        return ""
    locale = "-".join(
        part for part in (language, script if not data[52] else "", region, variant) if part
    )
    return f"{locale}-u-nu-{numbering}" if numbering else locale


_ARSC_U16_AXES = (
    (4, "mcc"),
    (6, "mnc"),
    (14, "density"),
    (20, "screen_width"),
    (22, "screen_height"),
    (24, "sdk_version"),
    (26, "minor_version"),
    (30, "smallest_screen_width_dp"),
    (32, "screen_width_dp"),
    (34, "screen_height_dp"),
)

# Binary masks and shifts from ResTable_config. These five axes number yes/no
# in the opposite order from AAPT2 protobuf; swap only the recognized values.
_ARSC_PACKED_AXES = (
    (12, 0xFF, 0, "orientation", False),
    (13, 0xFF, 0, "touchscreen", False),
    (16, 0xFF, 0, "keyboard", False),
    (17, 0xFF, 0, "navigation", False),
    (18, 0x03, 0, "keys_hidden", False),
    (18, 0x0C, 2, "nav_hidden", False),
    (19, 0x03, 0, "grammatical_gender", False),
    (28, 0x0F, 0, "screen_layout_size", False),
    (28, 0x30, 4, "screen_layout_long", True),
    (28, 0xC0, 6, "layout_direction", False),
    (29, 0x0F, 0, "ui_mode_type", False),
    (29, 0x30, 4, "ui_mode_night", True),
    (48, 0x03, 0, "screen_round", True),
    (49, 0x03, 0, "wide_color_gamut", True),
    (49, 0x0C, 2, "hdr", True),
)


def decode_arsc_configuration(raw, *, invalid):
    if len(raw) < 4 or len(raw) % 4 or struct.unpack_from("<I", raw)[0] != len(raw):
        raise invalid("invalid configuration size")
    # Earlier layouts omit the tail. Keep the digest of the actual bytes.
    data = bytes(raw[:64]).ljust(64, b"\0")
    qualifiers, unrecognized = {}, []
    for pos, axis in _ARSC_U16_AXES:
        append_qualifier(qualifiers, unrecognized, axis, struct.unpack_from("<H", data, pos)[0])
    for pos, mask, shift, axis, flip in _ARSC_PACKED_AXES:
        value = (data[pos] & mask) >> shift
        if flip and value in (1, 2):
            value ^= 3
        append_qualifier(qualifiers, unrecognized, axis, value)
    locale = _arsc_locale(data, unrecognized)
    append_qualifier(qualifiers, unrecognized, "locale", locale)
    if (
        data[18] & 0xF0
        or data[19] & 0xFC
        or data[29] & 0xC0
        or data[48] & 0xFC
        or data[49] & 0xF0
        or any(data[50:52])
        or data[52] not in (0, 1)
        or any(raw[61:])
    ):
        unrecognized.append("binary_extension")
    return configuration_record(raw, qualifiers, unrecognized)
