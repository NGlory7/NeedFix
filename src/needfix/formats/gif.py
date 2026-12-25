"""The parts of a GIF file.

The pixels of a picture come in blocks with their length in front, and a length of zero ends
them. So junk in a block is not only wrong itself: the next length is read at a wrong place.
"""

from collections.abc import Callable
from dataclasses import dataclass

from needfix.formats.base import MAX_PIXELS, Region, Structure
from needfix.formats.gif_lzw import Lzw
from needfix.identify import FileType

SIGNATURES = (b"GIF89a", b"GIF87a")
SCREEN = 13
"""The length of the signature and the size of the picture behind it."""
EXTENSION, PICTURE, END = 0x21, 0x2C, 0x3B
CONTROL = b"\x21\xf9\x04"
CONTROL_SIZE = 8
DESCRIPTOR = 10
"""The length of what is said about a picture in front of its colours."""
_PIECE = 16_384
MOST_REST = 1
"""Some programs write a byte more behind the end of the pixels."""


@dataclass(frozen=True, slots=True)
class Picture:
    """One picture of a file that may have several."""

    offset: int
    data: int
    """Where the length of the first block is."""
    end: int | None
    """Behind the last block, or None if the file ends before."""
    width: int
    height: int
    palette: bytes
    code_size: int
    interlaced: bool

    @property
    def pixels(self) -> int:
        return self.width * self.height


@dataclass(frozen=True, slots=True)
class Block:
    label: str
    offset: int
    length: int
    healthy: bool = True
    picture: Picture | None = None


def palette_size(flags: int) -> int:
    """How many bytes the colours have that these flags speak of."""
    return 3 << (flags & 7) + 1 if flags & 0x80 else 0


def chain_end(data: bytes, offset: int, most: int | None = None) -> int | None:
    """Where the blocks that begin here end, or None if the file ends before or if there are
    more of them than that."""
    count = 0
    while offset < len(data) and count != most:
        if not data[offset]:
            return offset + 1
        offset += data[offset] + 1
        count += 1
    return None


def content(data: bytes, picture: Picture) -> bytes:
    """The data of a picture without the lengths of its blocks."""
    parts, offset = [], picture.data
    while offset < len(data) and data[offset]:
        parts.append(data[offset + 1 : offset + 1 + data[offset]])
        offset += data[offset] + 1
    return b"".join(parts)


def read_picture(data: bytes, offset: int, palette: bytes) -> Picture | None:
    """The picture that begins here, or None if this cannot be one."""
    head = data[offset : offset + DESCRIPTOR]
    if len(head) < DESCRIPTOR or head[0] != PICTURE:
        return None
    width, height = (int.from_bytes(head[i : i + 2], "little") for i in (5, 7))
    colours = offset + DESCRIPTOR
    size = palette_size(head[9])
    start = colours + size
    if not width or not height or start >= len(data) or not 2 <= data[start] <= 8:
        return None
    return Picture(
        offset,
        start + 1,
        chain_end(data, start + 1),
        width,
        height,
        data[colours:start] if size else palette,
        data[start],
        bool(head[9] & 0x40),
    )


def is_complete(
    data: bytes, picture: Picture, still_time: Callable[[], None] = lambda: None
) -> bool:
    """Whether the data of the picture gives all its pixels and nothing else.

    `still_time` is called now and then. It ends the work with an exception."""
    if picture.end is None or picture.pixels > MAX_PIXELS:
        return False
    lzw = Lzw(picture.code_size, picture.pixels)
    whole = content(data, picture)
    for start in range(0, len(whole), _PIECE):
        still_time()
        lzw.feed(whole[start : start + _PIECE])
        if lzw.broken:
            return False
    return lzw.complete and lzw.ended and lzw.rest <= MOST_REST


def blocks(data: bytes, complete: Callable[[bytes, Picture], bool] = is_complete) -> list[Block]:
    """Split a file into its parts up to the first one that cannot be read. `complete` tells
    whether a picture is healthy."""
    if len(data) < SCREEN:
        return [Block("header", 0, len(data), False)]
    found = [Block("header", 0, SCREEN, data.startswith(SIGNATURES))]
    offset = SCREEN + palette_size(data[10])
    palette = data[SCREEN:offset]
    if palette:
        found.append(Block("palette", SCREEN, len(palette), offset <= len(data)))
    while offset < len(data):
        if data[offset] == END:
            found.append(Block("end", offset, 1))
            if offset + 1 < len(data):
                found.append(Block("trailing", offset + 1, len(data) - offset - 1, False))
            return found
        block = None
        if data[offset] == EXTENSION:
            end = chain_end(data, offset + 2)
            control = data[offset + 1 : offset + 2] == CONTROL[1:2]
            right = not control or data[offset : offset + 3] == CONTROL
            if end is not None and right and (not control or end - offset == CONTROL_SIZE):
                block = Block("control" if control else "extension", offset, end - offset)
        elif picture := read_picture(data, offset, palette):
            end = len(data) if picture.end is None else picture.end
            block = Block("picture", offset, end - offset, complete(data, picture), picture)
        if block is None:
            found.append(Block("unknown", offset, len(data) - offset, False))
            return found
        found.append(block)
        offset += block.length
    return found


def analyze(data: bytes) -> Structure:
    """Map all parts of the file. The pictures are decoded to see whether they are healthy."""
    parts = blocks(data)
    regions: list[Region] = []
    for number, part in enumerate(parts):
        surplus = 0 if part.healthy else None
        if part.label == "header" and part.length == SCREEN:
            surplus = 0
        elif part.label == "trailing":
            surplus = part.length
        # Behind a damaged picture the parts are not where they seem to be.
        lost = part.label == "unknown" and parts[number - 1].picture is not None
        if lost and not parts[number - 1].healthy:
            last = regions.pop()
            length = last.length + part.length
            regions.append(Region(last.label, last.offset, length, False, None))
        else:
            regions.append(Region(part.label, part.offset, part.length, part.healthy, surplus))
    complete = any(part.picture for part in parts) and any(part.label == "end" for part in parts)
    return Structure(FileType.GIF, tuple(regions), complete)
