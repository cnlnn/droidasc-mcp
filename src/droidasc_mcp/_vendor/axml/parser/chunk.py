# Modified for Droid ASC MCP; see bundled PROVENANCE.md.
from __future__ import annotations

from struct import unpack
from typing import BinaryIO, Union

from ..helper.logging import LOGGER
from ..utils.exceptions import ResParserError


class ARSCHeader:
    """
    Object which contains a Resource Chunk.
    This is an implementation of the `ResChunk_header`.

    It will throw an [ResParserError][androguard.core.axml.ResParserError] if the header could not be read successfully.

    It is not checked if the data is outside the buffer size nor if the current
    chunk fits into the parent chunk (if any)!

    The parameter `expected_type` can be used to immediately check the header for the type or raise a [ResParserError][androguard.core.axml.ResParserError].
    This is useful if you know what type of chunk must follow.

    See http://androidxref.com/9.0.0_r3/xref/frameworks/base/libs/androidfw/include/androidfw/ResourceTypes.h#196
    """

    # This is the minimal size such a header must have. There might be other header data too!
    SIZE = 2 + 2 + 4

    def __init__(
        self,
        buff: BinaryIO,
        expected_type: Union[int, None] = None,
        possible_types: Union[set[int], None] = None,
    ) -> None:
        """
        :raises ResParserError: if header malformed
        :param buff: the buffer set to the position where the header starts.
        :param int expected_type: the type of the header which is expected.
        """
        self.start = buff.tell()
        # Make sure we do not read over the buffer:
        if buff.raw.getbuffer().nbytes < self.start + self.SIZE:
            raise ResParserError(
                "Can not read over the buffer size! Offset={}".format(
                    self.start
                )
            )

        # Checking for dummy data between elements
        if possible_types:
            while True:
                cur_pos = buff.tell()
                self._type, self._header_size, self._size = unpack(
                    '<HHL', buff.read(self.SIZE)
                )

                # cases where packers set the EndNamespace with zero size: check we are the end and add the prefix + uri
                if self._size < self.SIZE and (
                    buff.raw.getbuffer().nbytes
                    == cur_pos + self._header_size + 4 + 4
                ):
                    self._size = 24

                if cur_pos == 0 or (
                    self._type in possible_types
                    and self._header_size >= self.SIZE
                    and self._size > self.SIZE
                ):
                    break
                buff.seek(cur_pos)
                buff.read(1)
                LOGGER.warning(
                    "Appears that dummy data are found between elements!"
                )
        else:
            self._type, self._header_size, self._size = unpack(
                '<HHL', buff.read(self.SIZE)
            )

        if expected_type and self._type != expected_type:
            raise ResParserError(
                "Header type is not equal the expected type: Got 0x{:04x}, wanted 0x{:04x}".format(
                    self._type, expected_type
                )
            )

        # Assert that the read data will fit into the chunk.
        # The total size must be equal or larger than the header size
        if self._header_size < self.SIZE:
            raise ResParserError(
                "declared header size is smaller than required size of {}! Offset={}".format(
                    self.SIZE, self.start
                )
            )
        if self._size < self.SIZE:
            raise ResParserError(
                "declared chunk size is smaller than required size of {}! Offset={}".format(
                    self.SIZE, self.start
                )
            )
        if self._size < self._header_size:
            raise ResParserError(
                "declared chunk size ({}) is smaller than header size ({})! Offset={}".format(
                    self._size, self._header_size, self.start
                )
            )

    @property
    def type(self) -> int:
        """
        Type identifier for this chunk
        """
        return self._type

    @property
    def header_size(self) -> int:
        """
        Size of the chunk header (in bytes).  Adding this value to
        the address of the chunk allows you to find its associated data
        (if any).
        """
        return self._header_size

    @property
    def size(self) -> int:
        """
        Total size of this chunk (in bytes).  This is the chunkSize plus
        the size of any data associated with the chunk.  Adding this value
        to the chunk allows you to completely skip its contents (including
        any child chunks).  If this value is the same as chunkSize, there is
        no data associated with the chunk.
        """
        return self._size

    @property
    def end(self) -> int:
        """
        Get the absolute offset inside the file, where the chunk ends.
        This is equal to `ARSCHeader.start + ARSCHeader.size`.
        """
        return self.start + self.size

    def __repr__(self):
        return "<ARSCHeader idx='0x{:08x}' type='{}' header_size='{}' size='{}'>".format(
            self.start, self.type, self.header_size, self.size
        )
