"""Read the header of a BMP file and find out what is damaged.

Behind the header, and a palette in pictures with few colours, the rows of the picture follow
without any compression. So the header tells exactly how long the file has to be, but nothing
tells where in the picture bytes were added.
"""

import struct
from dataclasses import dataclass

from needfix.formats.base import Region, Structure
from needfix.identify import FileType

SIGNATURE = b"BM"
_FILE_HEADER = 14
_SHORTEST = 40
HEADER_SIZES = (40, 52, 56, 108, 124)
_WITH_PROFILE = 124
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
    width: int
    height: int
    top_down: bool
    """Usually the lowest row comes first."""
    depth: int
    palette: bytes
    """Four bytes for each colour, or nothing."""
    readable: bool
    """Whether the pixels are not compressed."""
    file_size: int
    """The size of the file according to the header, which some programs leave out."""

    @property
    def stride(self) -> int:
        """Bytes of one row, which always are a multiple of four."""
        return (self.width * self.depth + 31) // 32 * 4

    @property
    def size(self) -> int:
        """Bytes of all rows."""
        return self.stride * self.height

    @property
    def extra(self) -> int:
        """How many bytes behind the pixels the header knows of, such as a colour profile."""
        return max(0, self.file_size - self.start - self.size)


def palette_start(data: bytes) -> int:
    """Where the header ends, if its own size and its kind are right."""
    size, compression = (int.from_bytes(data[at : at + 4], "little") for at in (14, 30))
    masks = {_MASKS: 12, _ALPHA_MASKS: 16}.get(compression, 0) if size == _SHORTEST else 0
    return _FILE_HEADER + size + masks


def read_info(data: bytes) -> Info | None:
    """What the header says, or None if it is damaged. The signature does not matter."""
    if len(data) < _FILE_HEADER + _SHORTEST:
        return None
    file_size, _, start, own_size, width, height, planes, depth, compression = struct.unpack(
        "<IIIIiiHHI", data[2:34]
    )
    if own_size not in HEADER_SIZES or planes != 1 or width <= 0 or not height:
        return None
    if compression not in _COMPRESSIONS or depth not in _DEPTHS.get(compression, _ALL_DEPTHS):
        return None
    used = int.from_bytes(data[46:50], "little")
    if used > 256:
        return None
    colours = used or (1 << depth if 0 < depth <= 8 else 0)
    begin = palette_start(data)
    if start < begin + 4 * colours or start > len(data):
        return None
    return Info(
        start,
        width,
        abs(height),
        height < 0,
        depth,
        data[begin : begin + 4 * colours] if depth <= 8 else b"",
        compression in _DEPTHS,
        file_size,
    )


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
        add("header", min(len(data), _FILE_HEADER + _SHORTEST), False, None)
        add("pixels", len(data), False, None)
        return Structure(FileType.BMP, tuple(regions), False)
    add("header", palette_start(data))
    add("palette", info.start)
    if not info.readable:
        add("pixels", len(data))
        return Structure(FileType.BMP, tuple(regions), True, checked=False)
    surplus = len(data) - info.start - info.size - info.extra
    if surplus > MOST_PADDING:
        add("pixels", len(data) - info.extra, False, surplus)
    else:
        add("pixels", min(len(data), info.start + info.size), surplus >= 0, 0)
    add("rest", len(data))
    return Structure(FileType.BMP, tuple(regions), surplus >= 0)
