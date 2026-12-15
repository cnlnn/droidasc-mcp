"""Resolved DEX exception regions shared by xrefs and revision comparison."""

from .native_dex import InvalidDex


def try_regions(dex, code):
    count = dex.u16(code + 6)
    if not count:
        return
    units = dex.u32(code + 12)
    tries = code + 16 + 2 * (units + units % 2)
    dex.check(tries, count * 8)
    regions, wanted, previous_end = [], set(), 0
    for index in range(count):
        position = tries + index * 8
        start, length, offset = dex.u32(position), dex.u16(position + 4), dex.u16(position + 6)
        end = start + length
        if not length or start < previous_end or end > units:
            raise InvalidDex("Invalid DEX exception region")
        previous_end = end
        wanted.add(offset)
        regions.append((start, length, offset))

    handlers = tries + count * 8
    size, position = dex.leb(handlers)
    decoded = {}
    for _ in range(size):
        offset = position - handlers
        number, position = signed_leb(dex, position)
        if abs(number) > (len(dex.data) - position) // 2:
            raise InvalidDex("Truncated DEX catch handler")
        found = offset in wanted
        typed = []
        for _ in range(abs(number)):
            typ, position = dex.leb(position)
            address, position = dex.leb(position)
            if address >= units:
                raise InvalidDex("Invalid DEX exception handler address")
            descriptor = dex.type(typ)
            if found:
                typed.append((descriptor, address))
        catch_all = None
        if number <= 0:
            catch_all, position = dex.leb(position)
            if catch_all >= units:
                raise InvalidDex("Invalid DEX catch-all handler address")
        if found:
            decoded[offset] = (tuple(typed), catch_all)
            wanted.remove(offset)
            if not wanted:
                break
    if wanted:
        raise InvalidDex("Invalid DEX catch handler offset")
    for start, length, offset in regions:
        typed, catch_all = decoded[offset]
        yield start, length, typed, catch_all


def catch_types(dex, code):
    for _, _, typed, _ in try_regions(dex, code):
        yield from typed


def signed_leb(dex, position):
    value = 0
    for shift in range(0, 35, 7):
        dex.check(position, 1)
        byte = dex.data[position]
        position += 1
        value |= (byte & 127) << shift
        if not byte & 128:
            if byte & 64:
                value -= 1 << (shift + 7)
            if not -(2**31) <= value < 2**31:
                raise InvalidDex("Invalid signed LEB128")
            return value, position
    raise InvalidDex("Invalid signed LEB128")
