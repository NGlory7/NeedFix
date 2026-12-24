"""Find the blocks of a GIF picture that hold junk.

All blocks but the last one have the same length, and it stands in front of each. So the
places of these bytes are known in advance. Junk moves them, and that tells in which block it
is and how long, but not where in the block.
"""

import heapq
import re
from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from needfix.formats.gif import CONTROL, DESCRIPTOR, END, PICTURE, SCREEN, chain_end, palette_size
from needfix.search import never

LONGEST_JUNK = 64
_MOST_WAYS = 5
_USUAL_SIZES = (255, 254)
_PARTS = re.compile(rb"(?=\x21\xf9\x04|\x21\xff\x0b|\x21\x01\x0c|\x21\xfe|\x2c|\x3b)", re.DOTALL)
_NO_END, _OPEN, _HIDDEN = 0.5, 2.0, 2.0
"""What it costs, in pieces of junk, if the last byte is not there, if the blocks do not end,
and if there is something behind the end of the file."""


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


def is_part(data: bytes, offset: int, screen: tuple[int, int]) -> bool:
    """Whether another part of the file can begin here. No picture is larger than the screen."""
    head = data[offset : offset + 3]
    if head[:2] == b"\x21\xfe":
        # These are only two bytes, so what follows the comment has to be right as well.
        end = chain_end(data, offset + 2)
        return end is not None and data[end : end + 1] in (b"", b"\x21", b"\x2c", b"\x3b")
    if head[:1] != bytes((PICTURE,)):
        return head in (CONTROL, b"\x21\xff\x0b", b"\x21\x01\x0c")
    if offset + DESCRIPTOR >= len(data):
        return False
    left, top, width, height = (
        int.from_bytes(data[offset + i : offset + i + 2], "little") for i in (1, 3, 5, 7)
    )
    flags = data[offset + 9]
    start = offset + DESCRIPTOR + palette_size(flags)
    return (
        0 < width <= screen[0] - left
        and 0 < height <= screen[1] - top
        and not flags & 0x18
        and start + 1 < len(data)
        and 2 <= data[start] <= 8
        and data[start + 1] > 0
    )


class Endings:
    """All places in a file where the blocks of a picture can end."""

    def __init__(self, data: bytes, screen: tuple[int, int]) -> None:
        self._data, self._screen = data, screen
        self._found: dict[int, _Ending] = {}
        self._parts: list[int] = []
        self._pictures: list[int] = []
        for match in _PARTS.finditer(data, SCREEN):
            offset = match.start()
            if data[offset] != END:
                if is_part(data, offset, screen):
                    self._add(offset, 0.0, LONGEST_JUNK)
                    self._parts.append(offset)
                    if data[offset] == PICTURE:
                        self._pictures.append(offset)
            elif offset + 1 == len(data):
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

    def follows(self, offset: int) -> bool:
        """Whether a part of the file or its end is at this place."""
        data = self._data
        return data[offset : offset + 1] in (b"", bytes((END,))) or is_part(
            data, offset, self._screen
        )

    def next_part(self, offset: int) -> int | None:
        """The first part that does not begin before this place."""
        number = bisect_left(self._parts, offset)
        return self._parts[number] if number < len(self._parts) else None

    def pictures_behind(self, offset: int) -> int:
        return len(self._pictures) - bisect_left(self._pictures, offset)

    def get(self, place: int, size: int) -> _Ending | None:
        """The ending if the zero is at this place, for blocks of this size."""
        ending = self._found.get(place)
        if ending is None or ending.cost != _HIDDEN:
            return ending
        # If there are blocks behind the end of the file, it is none.
        return _Ending(_HIDDEN + self._links(place, size), 0)

    def _links(self, place: int, size: int) -> int:
        """How many blocks of this size follow each other behind a place."""
        data, step, length = self._data, size + 1, bytes((size,))
        count, place = 0, data.find(length, place)
        while 0 <= place < len(data) - step and count < 50:
            count += data[place + step] == size
            place = data.find(length, place + 1)
        return count


def _ways(
    data: bytes, start: int, size: int, endings: Endings, stopped: Callable[[], bool]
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
        for junk in range(LONGEST_JUNK + 1):
            following = behind + junk
            whole = cost + price(junk)
            if following >= len(data):
                if not junk:
                    rest = Cell(place + 1, len(data) - place - 1, 0)
                    push(whole + _OPEN, len(data), lead, (link, rest), _Ending(_OPEN, 0))
                break
            value = data[following]
            if not value:
                if found := endings.get(following, size):
                    new = (link, Cell(place + 1, length, junk))
                    push(whole + found.cost, following, lead, new, found)
            elif length == size and (value == size or _last(data, following, endings, size)):
                push(whole, following, lead, (link, Cell(place + 1, length, junk)), None)


def _last(data: bytes, place: int, endings: Endings, size: int) -> bool:
    """Whether a last, shorter block can begin here."""
    if data[place] > size:
        return False
    behind = place + 1 + data[place]
    return any(endings.get(behind + junk, size) for junk in range(LONGEST_JUNK + 1))


def grids(
    data: bytes, start: int, endings: Endings, stopped: Callable[[], bool] = never
) -> list[Grid]:
    """The best ways to read the blocks that begin here, the most likely one first."""
    if start >= len(data):
        return []
    found: list[Grid] = []
    for size in dict.fromkeys((data[start], *_USUAL_SIZES)):
        if not size:
            continue
        for number, way in enumerate(_ways(data, start, size, endings, stopped), 1):
            if way not in found:
                found.append(way)
            if number == _MOST_WAYS:
                break
    found.sort(key=lambda way: way.cost)
    return found[:_MOST_WAYS]
