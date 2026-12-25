"""Repair BMP files.

The numbers in the header depend on each other, so only the right deletion makes them agree
again. BMP files have no checksum, so no repair can be proven right.
"""

import io
import struct
import time
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from itertools import accumulate, chain

from PIL import Image

from needfix import messages
from needfix.edits import Edit, Evidence, apply_edits, rewrite
from needfix.errors import NeedFixError
from needfix.extra import known_file
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.bitmap_puzzle import Document
from needfix.formats.bmp import (
    FIRST_PART,
    HEADER_SIZES,
    LONGEST_SHAPE,
    MOST_PADDING,
    SIGNATURE,
    Info,
    read_info,
    read_shape,
)
from needfix.formats.bmp_numbers import contradicts, is_told_twice, other_numbers, roughness
from needfix.formats.bmp_puzzle import BmpPuzzle
from needfix.formats.bmp_rows import LONGEST_JUNK, find_junk
from needfix.search import never

_LONGEST_JUNK = 64
_LAST_NUMBER = 36
"""Behind this place in the second part of the header, nothing matters for the picture."""
_MOST_JUNK = 1024
"""Not farther behind the end that the header tells, another file may begin."""
_LARGEST_GAP = 1024
"""Some programs leave bytes between the header and the pixels."""
_PIECE = 3.0
"""What a deletion costs. A wrong number that can be worked out again is more likely."""
_NUMBER = 2.0
_UNUSUAL, _UNLIKELY, _IMPOSSIBLE = 1.0, 5.0, 50.0
_CLOSE = 0.5
_LEFT_OVER = 1.2
_LONG_SIDE = 30_000
_NARROW = 20
_MOST_PIXELS = 1000
"""That many for each byte are never reached, not even if they are compressed."""
_LARGEST = 2**32 - 1


@dataclass(frozen=True, slots=True)
class HeaderFix:
    """The edits in front of the pixels, and what the header says after them."""

    edits: tuple[Edit, ...]
    info: Info | None
    start: int
    """Where the pixels start in the damaged file."""
    unsolved: tuple[Region, ...]


@dataclass(frozen=True, slots=True)
class _Way:
    """One way to read a damaged header."""

    cost: float
    info: Info
    first: bytes
    """The first part, as it has to be."""
    place: int
    """Where the second part begins in the damaged file."""
    offset: int = 0
    length: int = 0
    """The deletion in the second part, counted from its start."""
    second: bytes = b""
    """The second part, if numbers in it were written over."""


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a BMP file. The deadline is a value of `time.monotonic()`.

    One process is enough, so the number of jobs does not matter.
    """
    return repair_with_puzzle(data, deadline, jobs)[0]


def repair_with_puzzle(
    data: bytes, deadline: float, jobs: int = 1, given_up: Callable[[], bool] = never
) -> tuple[RepairResult, Document | None]:
    """The repair, and what can still be decided differently in it, if anything."""
    now = time.monotonic()
    header = repair_header(data, now + max(0.0, deadline - now) / 4)
    info = header.info
    if info is None:
        return RepairResult(Outcome.FAILED, data, (), header.unsolved, 0, 0), None
    too_much = info.readable and info.end > 2 * len(data) + _MOST_JUNK
    too_much = too_much and not is_told_twice(info)
    if too_much or info.width * info.height > _MOST_PIXELS * len(data):
        # This cannot be the size of the picture.
        header_region = Region("header", 0, min(header.start, len(data)), False, None)
        return RepairResult(Outcome.FAILED, data, (), (header_region,), 0, 0), None
    if info.width * info.height > MAX_PIXELS:
        raise NeedFixError(messages.too_many_pixels(info.width, info.height, MAX_PIXELS))
    edits, start = [*header.edits], header.start
    if not info.readable:
        repaired = apply_edits(data, edits)
        outcome = Outcome.OPENS if _opens(repaired) else Outcome.FAILED
        return RepairResult(outcome, repaired, tuple(edits), (), 0, 0, checked=False), None

    # Another file behind the picture tells where the picture ends, whatever junk is in it.
    end = start + info.size + info.extra
    if hidden := known_file(data[end : end + 2 * _MOST_JUNK], _MOST_JUNK):
        place = end + hidden[0]
        result, document = repair_with_puzzle(data[:place], deadline, jobs, given_up)
        cut = Edit.delete(place, len(data) - place, "trailing", Evidence.PROBABLE)
        if document:
            document = replace(document, data=data, rest=(*document.rest, cut))
        return replace(result, edits=(*result.edits, cut)), document
    way = find_junk(data[start:], info, lambda: time.monotonic() > deadline or given_up())
    edits += [
        Edit.delete(start + place, length, "junk", Evidence.PROBABLE)
        for place, length in way.deletions
    ]
    # Whatever the header knows of behind the picture belongs to the file.
    behind = way.trailing - info.extra
    left = behind > (0 if way.deletions else MOST_PADDING)
    if left:
        edits.append(Edit.delete(len(data) - behind, behind, "trailing", Evidence.PROBABLE))
    # A lot of data behind a healthy picture was hidden there. A few bytes could just as well be
    # junk that does not show.
    sure = not left or (behind > LONGEST_JUNK and way.clear and not way.deletions)
    repaired = apply_edits(data, edits)
    missing = info.end > len(repaired)
    if len(repaired) < info.start + info.stride or not (missing or _opens(repaired)):
        outcome = Outcome.FAILED  # not even one row is left
    elif missing or not way.finished or not sure:
        outcome = Outcome.PARTIAL
    else:
        outcome = Outcome.OPENS
    unsolved: tuple[Region, ...] = ()
    if missing or not way.finished or not sure:
        unsolved = (Region("pixels", start, len(data) - start, False, None),)
    result = RepairResult(outcome, repaired, tuple(edits), unsolved, 0, 0, in_time=way.finished)
    if missing:
        return result, None
    head = apply_edits(data[:start], header.edits)
    cuts = tuple((edit.offset, edit.length) for edit in edits[len(header.edits) :])
    return result, Document(data, header.edits, (BmpPuzzle(data, info, start, head),), (cuts,))


def _opens(data: bytes) -> bool:
    try:
        with warnings.catch_warnings():  # the caller has checked the size
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["BMP"]) as image:
                image.load()
    except Exception:  # Pillow raises many kinds of errors on damaged files
        return False
    return True


def repair_header(data: bytes, deadline: float) -> HeaderFix:
    """Repair everything in front of the pixels until the deadline."""
    info = read_info(data)
    way = None
    agrees = info and _agrees(info, len(data)) and not contradicts(data, info)
    if info and info.readable and info.end > len(data):
        # If the size of the file is right, only its end is missing.
        agrees = 0 <= info.file_size - info.end <= MOST_PADDING
    if info and agrees and data.startswith(SIGNATURE):
        way = _Way(0.0, info, data[:FIRST_PART], FIRST_PART)
    ways = chain(_ways(data, deadline), _with_other_numbers(data))
    way = way or _best(data, list(ways))
    if way is None:
        end = min(len(data), FIRST_PART + HEADER_SIZES[0])
        return HeaderFix((), None, 0, (Region("header", 0, end, False, None),) if end else ())
    edits = _changes(data[: way.place], way.first)
    if way.second:
        second = _changes(data[FIRST_PART : FIRST_PART + len(way.second)], way.second)
        edits += [replace(edit, offset=edit.offset + FIRST_PART) for edit in second]
    moved = way.place - FIRST_PART + way.length
    if way.length:
        place = way.place + way.offset
        edits.append(Edit.delete(place, way.length, "junk", Evidence.PROBABLE))
    info = way.info
    surplus = len(data) - moved - info.end
    if info.depth <= 8 and surplus > 0:
        begin = info.palette_start + moved
        end = begin + len(info.palette)
        piece = _junk_in_palette(data[begin : end + _LONGEST_JUNK], end - begin, surplus)
        if piece:
            offset, length = piece
            edits.append(Edit.delete(begin + offset, length, "junk", Evidence.PROBABLE))
            palette = data[begin : begin + offset] + data[begin + offset + length : end + length]
            info = replace(info, palette=palette)
            moved += length
    return HeaderFix(tuple(edits), info, info.start + moved, ())


def _best(data: bytes, ways: list[_Way]) -> _Way | None:
    best = min(ways, key=lambda way: way.cost, default=None)
    if best is None or not best.second:
        return best
    # A height and a width that were worked out may both fit. Only one gives even rows.
    close: dict[int, _Way] = {}
    for way in ways:
        if way.second and way.info.readable and way.cost < best.cost + _CLOSE:
            known = close.get(way.info.stride)
            if known is None or way.cost < known.cost:
                close[way.info.stride] = way
    if len(close) < 2:
        return best
    return min(close.values(), key=lambda way: roughness(data, way.info.start, way.info.stride))


def _changes(old: bytes, new: bytes) -> list[Edit]:
    """The edits in the first part. If nothing was added or lost, every byte stays in place."""
    if len(old) != len(new):
        return [*rewrite(old, new, "header", Evidence.PROBABLE)]
    edits, begin = [], None
    for place in range(len(old) + 1):
        differs = place < len(old) and old[place] != new[place]
        if differs and begin is None:
            begin = place
        elif not differs and begin is not None:
            edits.append(Edit.replace(begin, new[begin:place], "header", Evidence.PROBABLE))
            begin = None
    return edits


def _agrees(info: Info, length: int) -> bool:
    """Whether the size of the file fits. Junk in the picture only makes the file longer."""
    return info.end <= length and (not info.file_size or info.end <= info.file_size <= length)


def _ways(data: bytes, deadline: float) -> Iterator[_Way]:
    """Every way to read the header if some of it is deleted or worked out again."""
    sizes = {size.to_bytes(4, "little") for size in HEADER_SIZES}
    for place in range(FIRST_PART + _LONGEST_JUNK + 1):
        if time.monotonic() > deadline:
            return
        part = data[place : place + LONGEST_SHAPE + _LONGEST_JUNK]
        whole = part[:4] in sizes
        pieces = [(0, 0)] if whole else []
        pieces += [
            (offset, length)
            for offset in range(_LAST_NUMBER if whole else 4)
            for length in range(1, _LONGEST_JUNK + 1)
        ]
        for offset, length in pieces:
            if (part[:offset] + part[offset + length :][:4])[:4] not in sizes:
                continue
            rest = part[:offset] + part[offset + length :]
            shape = read_shape(rest)
            if shape:
                left = len(data) - place - length + FIRST_PART
                cost, first = _first_part(data[:place], shape, left)
                cost += _cost(shape, rest) + (_PIECE + length / 100 if length else 0.0)
                if not length and place == FIRST_PART:
                    cost += _left_over(first, shape, left)
                file_size, _, start = struct.unpack("<III", first[2:])
                info = replace(shape, start=start, file_size=file_size)
                if start <= left:
                    yield _Way(cost, info, first, place, offset, length)


def _with_other_numbers(data: bytes) -> Iterator[_Way]:
    """Every way to read the header if nothing was added to it, but numbers are wrong."""
    for numbers in other_numbers(data):
        shape = read_shape(numbers.part)
        if shape is None:
            continue
        cost, first = _first_part(data[:FIRST_PART], shape, len(data))
        cost += _cost(shape, numbers.part) + _NUMBER * numbers.wrong + numbers.cost
        cost += _left_over(first, shape, len(data))
        file_size, _, start = struct.unpack("<III", first[2:])
        info = replace(shape, start=start, file_size=file_size)
        if start <= len(data):
            yield _Way(cost, info, first, FIRST_PART, second=numbers.part)


def _cost(shape: Info, part: bytes) -> float:
    """How unusual it is what the second part of a header says."""
    stated, across, down = struct.unpack("<Iii", part[20:32])
    cost = _UNUSUAL * (stated != 0 and not 0 <= stated - shape.size <= MOST_PADDING)
    cost += _UNUSUAL * (max(abs(across), abs(down)) > 100_000)
    if not shape.readable:
        # Compressed pixels hardly ever need exactly as much room as others.
        cost += _NUMBER + _UNUSUAL if stated == shape.raw_size else _UNUSUAL
    colours = len(shape.palette) // 4
    cost += _UNUSUAL / 2 * (colours > (1 << shape.depth if 0 < shape.depth <= 8 else 0))
    cost += _UNUSUAL / 2 * (shape.palette_start != FIRST_PART + HEADER_SIZES[0])
    cost += _UNLIKELY * (max(shape.width, shape.height) > _LONG_SIDE)
    sides = shape.width, shape.height
    cost += _UNUSUAL / 2 * (max(sides) > _NARROW * min(sides))
    cost += _IMPOSSIBLE * (shape.width * shape.height > MAX_PIXELS)
    return float(cost)


def _first_part(found: bytes, shape: Info, length: int) -> tuple[float, bytes]:
    """The first part that needs the fewest changes, for a file of this length."""
    more = len(found) - FIRST_PART
    if more > 0:
        tries = [found[:at] + found[at + more :] for at in range(FIRST_PART + 1)]
    else:
        tries = [found[:at] + bytes(-more) + found[at:] for at in range(len(found) + 1)]
    changes = _PIECE + abs(more) / 100 if more else 0.0
    best = min((_corrected(first, shape, length) for first in tries), key=lambda item: item[0])
    return best[0] + changes, best[1]


def _corrected(first: bytes, shape: Info, length: int) -> tuple[float, bytes]:
    file_size, reserved, start = struct.unpack("<III", first[2:])
    cost = _NUMBER * (not first.startswith(SIGNATURE)) + _UNUSUAL * (reserved != 0)
    gap = start - shape.start
    if not (0 <= gap <= _LARGEST_GAP and start + shape.size <= length):
        cost += _NUMBER
        start = shape.start
        gap = 0
    # Colours that the header does not know, or rows.
    cost += _UNUSUAL / 2 * (gap != 0)
    end = start + shape.size
    if MOST_PADDING < file_size - end <= length - end:
        rows = shape.readable and (file_size - end) % shape.stride == 0
        cost += _NUMBER + _UNUSUAL / 2 if rows else 1.5
    if not end <= file_size <= length:
        cost += _NUMBER
        file_size = length if 0 <= length - end <= MOST_PADDING else min(end, _LARGEST)
    cost += _IMPOSSIBLE * (end > length)  # then the end of the picture is missing
    return cost, SIGNATURE + struct.pack("<III", file_size, 0, start)


def _left_over(first: bytes, shape: Info, length: int) -> float:
    """What it costs that there are bytes that belong to nothing, although nothing is deleted.

    This does not speak against a deletion: with more junk among the pixels, the longest one in
    the header would be the best, because it leaves nothing over."""
    file_size, _, start = struct.unpack("<III", first[2:])
    end = start + shape.size
    is_told = 0 <= file_size - end <= MOST_PADDING
    return _LEFT_OVER if length > (file_size if is_told else end + MOST_PADDING) else 0.0


def _junk_in_palette(data: bytes, size: int, surplus: int) -> tuple[int, int] | None:
    """The offset and length of junk in a palette of this size.

    Every colour has a fourth byte without a meaning, which is the same for all of them.
    """
    usual = Counter(data[3:size:4]).most_common(1)[0][0] if size >= 8 else 0
    front = [0, *accumulate(i % 4 == 3 and value != usual for i, value in enumerate(data))]
    if not front[size]:
        return None
    found = []
    for length in range(1, min(surplus, _LONGEST_JUNK, len(data) - size) + 1):
        # The bytes behind the junk belong to a colour as if it was not there.
        behind = ((i - length) % 4 == 3 and value != usual for i, value in enumerate(data))
        sums = [0, *accumulate(behind)]
        rest, offset = min(
            (front[offset] + sums[size + length] - sums[offset + length], offset)
            for offset in range(size + 1)
        )
        if rest < front[size]:
            # If this is the only junk in the file, its length is known.
            found.append((rest, length != surplus, length, offset))
    if not found:
        return None
    _, _, length, offset = min(found)
    return offset, length
