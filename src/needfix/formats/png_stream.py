"""The picture inside a PNG: its header and the compressed rows."""

import math
import struct
import time
import zlib
from dataclasses import dataclass
from functools import cached_property

from needfix.formats.base import MAX_PIXELS

_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_ADAM7 = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)
_OUTPUT_STEP = 256 * 1024
_INPUT_STEP = 256
_MAX_FILTER = 4
_MAX_SIZE = 9 * MAX_PIXELS  # 8 bytes for each pixel, and the filter bytes

PIXEL_FORMATS = tuple((depth, colour) for colour, depths in _DEPTHS.items() for depth in depths)
"""Every allowed pair of bit depth and colour type."""


@dataclass(frozen=True, eq=True)
class Header:
    """The content of an IHDR chunk."""

    width: int
    height: int
    depth: int
    colour: int
    interlaced: bool

    @classmethod
    def parse(cls, content: bytes) -> "Header | None":
        """Read the header, or return None when it describes no valid picture."""
        if len(content) != 13:
            return None
        width, height, depth, colour, method, filters, interlace = struct.unpack(
            ">IIBBBBB", content
        )
        if (
            depth not in _DEPTHS.get(colour, ())
            or method
            or filters
            or interlace > 1
            or not 0 < width < 2**31
            or not 0 < height < 2**31
        ):
            return None
        return cls(width, height, depth, colour, bool(interlace))

    @property
    def bits(self) -> int:
        """Bits per pixel."""
        return self.depth * _CHANNELS[self.colour]

    @cached_property
    def passes(self) -> tuple[tuple[int, int, int], ...]:
        """Start, bytes per row and number of rows of each part of the unpacked data."""
        result = []
        start = 0
        for x, y, dx, dy in _ADAM7 if self.interlaced else ((0, 0, 1, 1),):
            columns, rows = -(-(self.width - x) // dx), -(-(self.height - y) // dy)
            if columns > 0 and rows > 0:
                stride = 1 + (columns * self.bits + 7) // 8  # one byte for the row filter
                result.append((start, stride, rows))
                start += stride * rows
        return tuple(result)

    @property
    def total(self) -> int:
        """The size of the unpacked data."""
        start, stride, rows = self.passes[-1]
        return start + stride * rows


class StreamCheck:
    """Unpack picture data piece by piece without keeping it.

    Without a header only the compression itself is checked. Behind the deadline, or when
    there is more data than any allowed picture needs, nothing fits any more.
    """

    def __init__(self, header: Header | None, deadline: float = math.inf) -> None:
        self._header = header
        self._deadline = deadline
        self._decoder = zlib.decompressobj()
        self.size = 0
        """Number of unpacked bytes so far."""

    def copy(self) -> "StreamCheck":
        twin = StreamCheck(self._header, self._deadline)
        twin._decoder = self._decoder.copy()
        twin.size = self.size
        return twin

    @property
    def ended(self) -> bool:
        """Whether the compressed data came to its end with the right Adler-32."""
        return self._decoder.eof

    @property
    def finished(self) -> bool:
        """Whether the stream ended and gave exactly one picture."""
        return self.ended and (self._header is None or self.size == self._header.total)

    def feed(self, data: bytes) -> bool:
        """Unpack more data; False when it cannot belong to the picture."""
        while not self._decoder.eof:
            try:
                rows = self._decoder.decompress(data, _OUTPUT_STEP)
            except zlib.error:
                return False
            if not self._accept(rows) or time.monotonic() > self._deadline:
                return False
            data = self._decoder.unconsumed_tail
            if not data and len(rows) < _OUTPUT_STEP:
                break
        return True

    def along(self, data: bytes, step: int) -> tuple[list["StreamCheck"], int | None]:
        """Copies of this stream after every `step` bytes of the data that can be unpacked.

        Also tells how much can be unpacked at most, or None when all of it can.
        """
        streams = [self.copy()]
        for start in range(0, len(data), step):
            check = streams[-1].copy()
            if not check.feed(data[start : start + step]):
                check = streams[-1].copy()
                while check.feed(data[start : start + _INPUT_STEP]):
                    start += _INPUT_STEP
                return streams, start + _INPUT_STEP
            streams.append(check)
        return streams, None

    def _accept(self, rows: bytes) -> bool:
        begin, self.size = self.size, self.size + len(rows)
        if self._header is None:
            return self.size <= _MAX_SIZE
        for start, stride, count in self._header.passes:
            first = max(begin, start)
            first += (start - first) % stride
            end = min(self.size, start + stride * count)
            if first < end and max(rows[first - begin : end - begin : stride]) > _MAX_FILTER:
                return False
        return self.size <= self._header.total


def has_a_row(header: Header, data: bytes) -> bool:
    """Whether at least the first row can be unpacked."""
    check = StreamCheck(header)
    needed = header.passes[0][1]
    for start in range(0, len(data), 16):
        if not check.feed(data[start : start + 16]):
            return False
        if check.size >= needed:
            return True
    return False
