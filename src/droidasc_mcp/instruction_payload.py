"""Read checked Dalvik pseudo-instructions and page their original values."""

import struct


class Payload:
    # Keep a useful inline preview without letting one table consume the instruction page.
    INLINE_ENTRIES = 64

    def __init__(self, dex, position):
        self.data = dex.data
        kind = self.data[position + 1]
        size = dex.u16(position + 2)
        self.width = None
        if kind == 3:
            self.opcode = "array-payload"
            self.width, self.count = size, dex.u32(position + 4)
            self.entries = position + 8
            self.prefix = f"{self.opcode} {self.width} {{"
        else:
            self.count = size
            self.opcode = "packed-switch-payload" if kind == 1 else "sparse-switch-payload"
            self.keys = None if kind == 1 else position + 4
            self.first_key = self.i32(position + 4) if kind == 1 else None
            self.entries = position + 8 if kind == 1 else position + 4 + 4 * size
            self.prefix = self.opcode + " {"

    def i32(self, position):
        return struct.unpack_from("<i", self.data, position)[0]

    def array_value(self, index):
        start = self.entries + index * self.width
        return int.from_bytes(self.data[start : start + self.width], "little", signed=True)

    def switch_value(self, index):
        key = self.first_key + index if self.keys is None else self.i32(self.keys + 4 * index)
        return key, self.i32(self.entries + 4 * index)

    def entry(self, index):
        if self.width is not None:
            value = self.array_value(index)
            bits = value & ((1 << (8 * self.width)) - 1)
            return {
                "index": index,
                "signed_value": str(value),
                "bits_hex": f"0x{bits:0{self.width * 2}x}",
            }
        key, displacement = self.switch_value(index)
        return {"index": index, "key": key, "target_relative_code_units": displacement}

    def metadata(self):
        return {
            "element_count": self.count,
            "inline_complete": self.count <= self.INLINE_ENTRIES,
            **({"element_width_bytes": self.width} if self.width is not None else {}),
        }

    def entry_text(self, index):
        if self.width is not None:
            return hex(self.array_value(index))
        key, displacement = self.switch_value(index)
        return f"{hex(key)} -> {displacement:+d}"

    def preview(self):
        stop = min(self.count, self.INLINE_ENTRIES)
        last = "" if self.count == stop else ", ..."
        return self.prefix + ", ".join(self.entry_text(i) for i in range(stop)) + last + "}"

    def find_in_text(self, needle):
        """Search the complete display spelling, including separators across chunks."""
        if self.count <= self.INLINE_ENTRIES:
            return self.preview().find(needle)
        carry, consumed = "", 0
        for start in range(0, self.count, 256):
            stop = min(start + 256, self.count)
            head = ", " if start else self.prefix
            tail = "}" if stop == self.count else ""
            chunk = head + ", ".join(self.entry_text(i) for i in range(start, stop)) + tail
            text = carry + chunk
            at = text.find(needle)
            if at >= 0:
                return consumed - len(carry) + at
            consumed += len(chunk)
            carry = text[1 - len(needle) :] if len(needle) > 1 else ""
        return -1
