"""Find the blocks of a GIF picture that hold junk.

All blocks but the last one have the same length, and it stands in front of each. So the
places of these bytes are known in advance. Junk moves them, and that tells in which block it
is and how long, but not where in the block.
"""

import heapq
import re
from bisect import bisect_left
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass

from needfix.formats.gif import (
    CONTROL,
    DESCRIPTOR,
    END,
    PICTURE,
    SCREEN,
    SIGNATURES,
    chain_end,
    palette_size,
)
from needfix.search import never

LONGEST_JUNK = 64
_MOST_WAYS = 5
_MOST_MORE = 1.5
"""Ways with so many more pieces of junk are not worth the time."""
_USUAL_SIZES = (255, 254)
_PARTS = re.compile(rb"(?=\x21\xf9\x04|\x21\xff\x0b|\x21\x01\x0c|\x21\xfe|\x2c|\x3b)", re.DOTALL)
_LONGEST_COMMENT = 40
"""In blocks. Longer ones are not worth the time to look for them everywhere."""
_NO_END, _OPEN, _HIDDEN, _OVER, _DOUBTFUL = 0.5, 2.0, 2.0, 1.5, 4.0
"""What it costs, in pieces of junk, if the last byte is not there, if the blocks do not end,
if there is something behind the end of the file, and if the next picture reaches over the side
of the screen. If that picture has no proper end either, it is most likely none."""


@dataclass(frozen=True, slots=True)
class Cell:
    """A block whose content begins here and should have this size."""

    start: int
    size: int
    junk: int
    """How many bytes too many are in the block, or between it and the next one."""


@dataclass(frozen=True, slots=True)
class Grid:
    """One way to read the blocks of a picture."""

    lead: int
    """How many bytes too many are in front of the first block."""
    cells: tuple[Cell, ...]
    end: int
    """Behind the zero that ends the blocks."""
    behind: int
    """How many bytes too many are between the end and the next part of the file."""
    closed: bool
    """Whether the blocks have an end at all."""
    cost: float
    """The number of pieces of junk. What is unlikely for other reasons counts as well."""


@dataclass(frozen=True, slots=True)
class _Ending:
    cost: float
    behind: int


type _Link = tuple[_Link, Cell] | None


def picture_size(data: bytes, offset: int) -> tuple[int, int] | None:
    """How far to the right and down a picture reaches that begins here, or None if none can."""
    if offset + DESCRIPTOR >= len(data) or data[offset] != PICTURE:
        return None
    left, top, width, height = (
        int.from_bytes(data[offset + i : offset + i + 2], "little") for i in (1, 3, 5, 7)
    )
    flags = data[offset + 9]
    start = offset + DESCRIPTOR + palette_size(flags)
    possible = width and height and not flags & 0x18 and start + 1 < len(data)
    if not possible or not 2 <= data[start] <= 8 or not data[start + 1]:
        return None
    return left + width, top + height


def is_part(data: bytes, offset: int, screen: tuple[int, int]) -> bool:
    """Whether another part of the file can begin here. Pictures are not larger than the
    screen, or else too many bytes would look like one."""
    head = data[offset : offset + 3]
    if head[:2] == b"\x21\xfe":
        # These are only two bytes, so what follows the comment has to be right as well.
        end = chain_end(data, offset + 2, _LONGEST_COMMENT)
        return end is not None and data[end : end + 1] in (b"", b"\x21", b"\x2c", b"\x3b")
    if head[:1] != bytes((PICTURE,)):
        return head in (CONTROL, b"\x21\xff\x0b", b"\x21\x01\x0c")
    size = picture_size(data, offset)
    return size is not None and size[0] <= screen[0] and size[1] <= screen[1]


def _is_whole(data: bytes, offset: int) -> bool:
    """Whether the blocks of a picture that begins here lead to another part of the file."""
    end = chain_end(data, offset + DESCRIPTOR + palette_size(data[offset + 9]) + 1)
    return end is not None and data[end : end + 1] in (b"", b"\x21", b"\x2c", b"\x3b")


class Endings:
    """All places in a file where the blocks of a picture can end."""

    def __init__(
        self, data: bytes, screen: tuple[int, int], stopped: Callable[[], bool] = never
    ) -> None:
        self._data, self._screen = data, screen
        self._found: dict[int, _Ending] = {}
        self._parts: list[int] = []
        self._pictures: list[int] = []
        for number, match in enumerate(_PARTS.finditer(data, SCREEN)):
            if number % 256 == 255 and stopped():
                break
            offset = match.start()
            if data[offset] != END:
                if is_part(data, offset, screen):
                    self._add(offset, 0.0, LONGEST_JUNK)
                    self._parts.append(offset)
                    if data[offset] == PICTURE:
                        self._pictures.append(offset)
                elif picture_size(data, offset):
                    self._add(offset, _OVER if _is_whole(data, offset) else _DOUBTFUL, 0)
            elif offset + 1 == len(data) or data.startswith(SIGNATURES, offset + 1):
                self._add(offset, 0.0, LONGEST_JUNK)
            elif not data[offset - 1]:
                self._add(offset, _HIDDEN, 0)
        self._add(len(data), _NO_END, 0)

    def _add(self, part: int, cost: float, longest: int) -> None:
        for behind in range(min(longest, part - SCREEN - 1) + 1):
            place = part - 1 - behind
            if not self._data[place]:
                whole = cost + (1 + behind / 1000 if behind else 0)
                other = self._found.get(place)
                if other is None or whole < other.cost:
                    self._found[place] = _Ending(whole, behind)

    def parts_behind(self, offset: int) -> list[int]:
        """The parts that do not begin before this place."""
        return self._parts[bisect_left(self._parts, offset) :]

    def pictures_behind(self, offset: int) -> int:
        return len(self._pictures) - bisect_left(self._pictures, offset)

    def pictures_between(self, first: int, last: int) -> int:
        return bisect_left(self._pictures, last) - bisect_left(self._pictures, first)

    def get(self, place: int, size: int) -> _Ending | None:
        """The ending if the zero is at this place, for blocks of this size."""
        ending = self._found.get(place)
        if ending is None or ending.cost != _HIDDEN:
            return ending
        # If there are blocks behind the end of the file, it is none.
        return _Ending(_HIDDEN + self._links(place, size), 0)

    def last_blocks(self, size: int) -> set[int]:
        """Where a last, shorter block can begin."""
        data, found = self._data, set()
        for place in self._found:
            for start in range(max(0, place - LONGEST_JUNK - size - 1), place):
                length = data[start]
                near = 0 <= place - start - 1 - length <= LONGEST_JUNK
                if 0 < length <= size and near:
                    found.add(start)
        return found

    def _links(self, place: int, size: int) -> int:
        """How many blocks of this size follow each other behind a place."""
        data, step, length = self._data, size + 1, bytes((size,))
        # The blocks of another file that was hidden there do not matter.
        other = [found for sign in SIGNATURES if (found := data.find(sign, place)) >= 0]
        last = min((len(data), *other))
        count, place = 0, data.find(length, place)
        while 0 <= place < last - step and count < 50:
            count += data[place + step] == size
            place = data.find(length, place + 1)
        return count


def _ways(
    data: bytes,
    start: int,
    size: int,
    endings: Endings,
    stopped: Callable[[], bool],
    wrong_ends: Collection[int],
) -> Iterator[Grid]:
    """The ways through the lengths of the blocks, those with the least junk first."""
    order = 0
    heap: list[tuple[float, int, int, int, _Link, _Ending | None]] = []

    def push(cost: float, place: int, lead: int, link: _Link, ending: _Ending | None) -> None:
        nonlocal order
        order += 1
        heapq.heappush(heap, (cost, order, place, lead, link, ending))

    def price(junk: int) -> float:
        # Of two ways with as many pieces, the shorter ones are more likely.
        return 1 + junk / 1000 if junk else 0

    for lead in range(LONGEST_JUNK + 1):
        if start + lead < len(data) and data[start + lead]:
            push(price(lead), start + lead, lead, None, None)
    lasts = endings.last_blocks(size)
    visits: dict[int, int] = {}
    steps = 0
    while heap:
        steps += 1
        if steps % 256 == 0 and stopped():
            return
        cost, _, place, lead, link, ending = heapq.heappop(heap)
        if ending is not None:
            cells = []
            while link:
                link, cell = link
                cells.append(cell)
            closed = place < len(data)
            end = min(place + 1, len(data))
            yield Grid(lead, tuple(cells[::-1]), end, ending.behind, closed, cost)
            continue
        if visits.get(place, 0) >= _MOST_WAYS:
            continue
        visits[place] = visits.get(place, 0) + 1
        length = data[place]
        behind = place + 1 + length
        if behind >= len(data):
            rest = Cell(place + 1, len(data) - place - 1, 0)
            push(cost + _OPEN, len(data), lead, (link, rest), _Ending(_OPEN, 0))
            continue
        for junk, value in enumerate(data[behind : behind + LONGEST_JUNK + 1]):
            following = behind + junk
            if not value:
                if following + 1 not in wrong_ends and (found := endings.get(following, size)):
                    new = (link, Cell(place + 1, length, junk))
                    push(cost + price(junk) + found.cost, following, lead, new, found)
            elif length == size and (value == size or following in lasts):
                push(
                    cost + price(junk), following, lead, (link, Cell(place + 1, length, junk)), None
                )


def grids(
    data: bytes,
    start: int,
    endings: Endings,
    stopped: Callable[[], bool] = never,
    wrong_ends: Collection[int] = (),
) -> list[Grid]:
    """The best ways to read the blocks that begin here, the most likely one first.

    None of them ends at a place that is known to be wrong."""
    if start >= len(data):
        return []
    found: list[Grid] = []
    for size in dict.fromkeys((data[start], *_USUAL_SIZES)):
        if not size:
            continue
        for number, way in enumerate(_ways(data, start, size, endings, stopped, wrong_ends), 1):
            if way not in found:
                found.append(way)
            if number == _MOST_WAYS or way.cost > min(one.cost for one in found) + _MOST_MORE:
                break
    found.sort(key=lambda way: way.cost)
    return found[:_MOST_WAYS]
