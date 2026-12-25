"""Read the header of a BMP file and find out what is damaged.

Behind the header, and a palette in pictures with few colours, the rows of the picture follow
without any compression. So the header tells exactly how long the file has to be, but nothing
tells where in the picture bytes were added.
"""

import struct
from dataclasses import dataclass, replace

from needfix.formats.base import Region, Structure
from needfix.identify import FileType

SIGNATURE = b"BM"
FIRST_PART = 14
"""Bytes of the header that are about the file. The others are about the picture."""
_SHORTEST = 40
HEADER_SIZES = (40, 52, 56, 108, 124)
_MOST_COLOURS = 256
LONGEST_SHAPE = 124 + 16 + 4 * _MOST_COLOURS
_PLAIN, _MASKS, _ALPHA_MASKS = 0, 3, 6
_COMPRESSIONS = range(7)
_DEPTHS = {_PLAIN: (1, 4, 8, 16, 24, 32), _MASKS: (16, 32), _ALPHA_MASKS: (16, 32)}
_ALL_DEPTHS = (0, 1, 4, 8, 16, 24, 32)
MOST_PADDING = 3
"""Some programs fill the last bytes up and do not count them."""


@dataclass(frozen=True, slots=True)
class Info:
    """What a header without contradictions says."""

    start: int
    """Where the pixels start."""
    file_size: int
    """The size of the file according to the header, which some programs leave out."""
    width: int
    height: int
    top_down: bool
    """Usually the lowest row comes first."""
    depth: int
    palette_start: int
    palette: bytes
    """Four bytes for each colour, or nothing."""
    readable: bool
    """Whether the pixels are not compressed."""
    stated: int = 0
    """The size of the pixels according to the header, which some programs leave out."""

    @property
    def stride(self) -> int:
        """Bytes of one row, which always are a multiple of four."""
        return (self.width * self.depth + 31) // 32 * 4

    @property
    def raw_size(self) -> int:
        """Bytes of all rows without compression."""
        return self.stride * self.height

    @property
    def size(self) -> int:
        """Bytes of the pixels in the file."""
        return self.raw_size if self.readable else self.stated

    @property
    def end(self) -> int:
        """Where the pixels end."""
        return self.start + self.size

    @property
    def extra(self) -> int:
        """How many bytes behind the pixels the header knows of, such as a colour profile."""
        return max(0, self.file_size - self.end)


def read_shape(part: bytes) -> Info | None:
    """What the second part of the header says, which is everything about the picture.

    It is followed by the palette. The result is about a file in which the pixels come next
    and that does not tell its size.
    """
    if len(part) < _SHORTEST:
        return None
    own_size, width, height, planes, depth, compression = struct.unpack("<IiiHHI", part[:20])
    if own_size not in HEADER_SIZES or planes != 1 or width <= 0 or not height:
        return None
    if compression not in _COMPRESSIONS or depth not in _DEPTHS.get(compression, _ALL_DEPTHS):
        return None
    used = int.from_bytes(part[32:36], "little")
    if used > _MOST_COLOURS:
        return None
    colours = used or (1 << depth if 0 < depth <= 8 else 0)
    masks = {_MASKS: 12, _ALPHA_MASKS: 16}.get(compression, 0) if own_size == _SHORTEST else 0
    begin = own_size + masks
    return Info(
        FIRST_PART + begin + 4 * colours,
        0,
        width,
        abs(height),
        height < 0,
        depth,
        FIRST_PART + begin,
        part[begin : begin + 4 * colours],
        compression in _DEPTHS,
        int.from_bytes(part[20:24], "little"),
    )


def read_info(data: bytes) -> Info | None:
    """What the header says, or None if it is damaged. The signature does not matter."""
    info = read_shape(data[FIRST_PART : FIRST_PART + LONGEST_SHAPE])
    file_size, _, start = struct.unpack("<III", data[2:FIRST_PART].ljust(12, b"\0"))
    if info is None or not info.start <= start <= len(data):
        return None
    return replace(info, start=start, file_size=file_size)


def analyze(data: bytes) -> Structure:
    """Split the file into its signature, its header, the pixels and anything behind them."""
    signed = data.startswith(SIGNATURE)
    regions = [Region("signature", 0, min(2, len(data)), signed, 0 if signed else None)]
    info = read_info(data)

    def add(label: str, end: int, healthy: bool = True, surplus: int | None = 0) -> None:
        begin = regions[-1].offset + regions[-1].length
        if end > begin:
            regions.append(Region(label, begin, end - begin, healthy, surplus))

    if info is None:
        add("header", min(len(data), FIRST_PART + _SHORTEST), False, None)
        add("pixels", len(data), False, None)
        return Structure(FileType.BMP, tuple(regions), False)
    add("header", info.palette_start)
    add("palette", info.start)
    if not info.readable:
        add("pixels", len(data))
        return Structure(FileType.BMP, tuple(regions), True, checked=False)
    surplus = len(data) - info.end - info.extra
    if surplus > MOST_PADDING:
        add("pixels", len(data) - info.extra, False, surplus)
    else:
        add("pixels", min(len(data), info.end), surplus >= 0, 0)
    add("rest", len(data))
    return Structure(FileType.BMP, tuple(regions), surplus >= 0)
