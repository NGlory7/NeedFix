"""Numbers in the header of a BMP file that were written over.

The size of the picture is told several times: by its width, height and depth, by the size of
its data, by the size of the file and by the file itself. If one of the first three is wrong, the
others agree against it, and it can be worked out again.
"""

import struct
from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import product
from typing import NamedTuple

from needfix.formats.bmp import (
    FIRST_PART,
    HEADER_SIZES,
    LONGEST_SHAPE,
    MOST_PADDING,
    Info,
    read_info,
    read_shape,
)

_NUMBERS = struct.Struct("<IiiHHIIiiI")
_LOWEST = -(2**31)
_MOST_COLOURS = 256
_DEPTHS = (24, 8, 32, 1, 4, 16)
_PIXELS = {1: 8, 2: 4}
"""The depth that each kind of compression has."""
_WITH_PROFILE = 124
_LONGEST_SIDE = 100_000
_SHORTEST_ROW = 64
"""In smaller pictures, anything behind the pixels easily looks like more rows."""
_ROWS_TO_COMPARE = 64
_LARGE_STEP = 40
_BYTE = 0.1
"""Few wrong bytes in a number are more likely than many."""


class _Fields(NamedTuple):
    own: int
    """The size of the second part itself."""
    width: int
    height: int
    planes: int
    depth: int
    compression: int
    stated: int
    """The size of the pixels, or 0."""
    across: int
    down: int
    used: int
    """The number of colours, or 0 if there are as many as possible."""


@dataclass(frozen=True, slots=True)
class Numbers:
    """The second part of a header with other numbers."""

    wrong: int
    """How many numbers are wrong."""
    cost: float
    """A little for each of their bytes that is wrong."""
    part: bytes


def _padded(size: int, wanted: int) -> bool:
    """Whether a file tells this size for that many bytes. Some programs fill up the end."""
    return 0 <= size - wanted <= MOST_PADDING


def contradicts(data: bytes, info: Info) -> bool:
    """Whether the numbers of a header that can be read speak against each other."""
    stated = info.stated
    real = info.file_size - info.start
    if not info.readable:
        # Compressed pixels that need exactly as much room as others are not compressed.
        return stated == info.raw_size == real
    if info.depth == 8 and _has_more_colours(data, info):
        return True
    if _padded(stated, info.size) or not info.file_size:
        return False
    if stated:
        return _padded(real, stated) or _padded(stated, real)
    if data[FIRST_PART] == _WITH_PROFILE:
        return False  # a profile of the colours may follow the pixels
    rows, rest = divmod(real - info.size, info.stride)
    return info.stride >= _SHORTEST_ROW and rows > 0 and not rest and info.file_size == len(data)


def is_told_twice(info: Info) -> bool:
    """Whether another number agrees with the width, the height and the depth. Then nothing is
    wrong with them, and if the file is shorter, its end is missing."""
    sizes = info.stated, info.file_size - info.start
    return info.readable and any(_padded(size, info.raw_size) for size in sizes)


def _is_other_header(data: bytes) -> bool:
    """Whether this is a healthy header of OS/2. The numbers of the short ones have other
    places, and behind the long one, the pixels begin later."""
    size, start = (int.from_bytes(data[place : place + 4], "little") for place in (14, 10))
    if size == 64:
        return start >= FIRST_PART + size
    return size in (12, 16) and data[26:28] != b"\1\0"


def _has_more_colours(data: bytes, info: Info) -> bool:
    """Whether the pixels use colours behind the ones that the header knows, and the file has
    room for them."""
    known = len(info.palette) // 4
    room = info.start - info.palette_start == 4 << info.depth
    return room and known < 1 << info.depth and max(data[info.start : info.end], default=0) >= known


def _differs(old: int, new: int) -> int:
    """The number of bytes that differ between two numbers."""
    both = (old ^ new) & 0xFFFFFFFF
    return sum(byte != 0 for byte in both.to_bytes(4))


def other_numbers(data: bytes) -> Iterator[Numbers]:
    """Every way to make the second part of the header agree with the rest of the file."""
    part = data[FIRST_PART : FIRST_PART + LONGEST_SHAPE]
    if len(part) < HEADER_SIZES[0] or _is_other_header(data):
        return
    info = read_info(data)
    if info and is_told_twice(info) and not (info.depth == 8 and _has_more_colours(data, info)):
        return
    file_size, _, start = struct.unpack("<III", data[2:FIRST_PART])
    old = _Fields._make(_NUMBERS.unpack(part[: _NUMBERS.size]))
    depths = [old.depth, *(depth for depth in _DEPTHS if depth != old.depth)]
    for own, depth, packed, used in product(
        HEADER_SIZES, depths, {old.compression, 0}, {old.used, 0}
    ):
        if used > _MOST_COLOURS or _PIXELS.get(packed, depth) != depth:
            continue
        new = old._replace(own=own, planes=1, depth=depth, compression=packed, used=used)
        yield from _with_size(data, old, new, part[_NUMBERS.size :], (start, file_size))


def _with_size(
    data: bytes, old: _Fields, fields: _Fields, behind: bytes, told: tuple[int, int]
) -> Iterator[Numbers]:
    """These numbers with the width and the height as they are, and with one of them worked out."""

    def numbers(width: int, height: int) -> Numbers:
        new = fields._replace(width=width, height=height)
        changed = [_differs(a, b) for a, b in zip(old, new, strict=True)]
        cost = _BYTE * sum(changed)
        return Numbers(sum(map(bool, changed)), cost, _NUMBERS.pack(*new) + behind)

    width, height = old.width, old.height
    if fields != old and width > 0 and height and height != _LOWEST:
        yield numbers(width, height)
    shape = read_shape(numbers(1, 1).part)
    if shape is None or not shape.readable:
        return
    start, file_size = told
    begin = start if shape.start <= start < len(data) else shape.start
    totals = {fields.stated, file_size - begin, len(data) - begin}
    for total in sorted(total for total in totals if 0 < total <= len(data) - begin):
        if 0 < width <= _LONGEST_SIDE:
            down, rest = divmod(total, replace(shape, width=width).stride)
            if down and rest <= MOST_PADDING:
                # The rows of some pictures begin at the top. Then the number is negative.
                sign = min((1, -1), key=lambda sign: _differs(height, sign * down))
                if height != sign * down:
                    yield numbers(width, sign * down)
        for padding in range(MOST_PADDING + 1 if height else 0):
            stride, rest = divmod(total - padding, abs(height))
            if rest or stride < 4 or stride % 4:
                continue
            across = _width(data, begin, shape.depth, stride, width)
            if across != width and across <= _LONGEST_SIDE:
                yield numbers(across, height)


def _some_rows(data: bytes, begin: int, stride: int, high: int = 1) -> Iterator[bytes]:
    """Some rows of the picture, each with the ones behind it if `high` is more than one."""
    count = (len(data) - begin) // stride - high + 1
    step = stride * max(1, count // _ROWS_TO_COMPARE)
    for place in range(begin, begin + count * stride, step):
        yield data[place : place + high * stride]


def roughness(data: bytes, begin: int, stride: int) -> float:
    """How much the rows differ from the ones behind them if they have this length."""
    steps = [
        min(abs(a - b), _LARGE_STEP)
        for two in _some_rows(data, begin, stride, 2)
        for a, b in zip(two[:stride], two[stride:], strict=True)
    ]
    return sum(steps) / len(steps) if steps else float(_LARGE_STEP)


def _width(data: bytes, begin: int, depth: int, stride: int, found: int) -> int:
    """The width of a picture with rows of this length."""
    most = 8 * stride // depth
    fewest = 8 * (stride - 4) // depth + 1
    widths = range(max(1, fewest), most + 1)
    least = min(_differs(found, width) for width in widths)
    likely = [width for width in widths if _differs(found, width) == least]
    # The end of a row that is not used is empty.
    rows = list(_some_rows(data, begin, stride))
    for width in likely:
        used = -(-width * depth // 8)
        if used < stride and not any(any(row[used:stride]) for row in rows):
            return width
    return likely[-1]
