"""Minimal AAPT2 protobuf wire reader; callers validate their own message shapes."""


def _varint(data, offset, invalid):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise invalid("truncated varint")
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise invalid("varint overflow")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise invalid("invalid varint")


def wire_fields(data, invalid):
    """Yield field numbers, types and values; callers pass memoryviews to avoid byte copies."""
    offset = 0
    while offset < len(data):
        tag, offset = _varint(data, offset, invalid)
        number, wire = tag >> 3, tag & 7
        if not 0 < number < 1 << 29 or wire not in (0, 1, 2, 5):
            raise invalid("invalid field tag or wire type")
        if wire == 0:
            value, offset = _varint(data, offset, invalid)
        else:
            if wire == 2:
                size, offset = _varint(data, offset, invalid)
            else:
                size = 8 if wire == 1 else 4
            if size > len(data) - offset:
                raise invalid("truncated field")
            value = data[offset : offset + size]
            offset += size
        yield number, wire, value
