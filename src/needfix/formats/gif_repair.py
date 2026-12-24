"""Repair GIF files.

The parts of the file are followed from the first one to the last. Where a part does not begin
as it should, a piece of junk is looked for that makes it right again. Pictures are repaired
with the help of their blocks. GIF files have no checksum, so no repair can be proven right.
"""

import time
from collections.abc import Iterator
from dataclasses import dataclass, replace

from needfix import messages
from needfix.edits import Edit, Evidence, apply_edits
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.gif import (
    CONTROL,
    CONTROL_SIZE,
    DESCRIPTOR,
    END,
    EXTENSION,
    SCREEN,
    SIGNATURES,
    Picture,
    blocks,
    chain_end,
    content,
    is_complete,
    palette_size,
    read_picture,
)
from needfix.formats.gif_colours import junk_place
from needfix.formats.gif_grid import Endings, Grid, grids
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_places import EFFORTS, Effort, Places, search
from needfix.formats.gif_view import decoded
from needfix.workers import Team

_LONGEST_JUNK = 64
_PIECE, _WRONG_LETTER, _UNLIKELY, _UNREADABLE = 2.0, 0.5, 0.5, 5.0
"""What speaks against a way to read the first bytes."""
_MOST_PIECES = 0.4
"""If there is more junk per block than that, the blocks have different lengths."""
_MOST_PIXELS = 100_000
"""So many of them are enough to compare colours."""
_MOST_WAYS = 20
_MOST_SHARES = 4
"""No picture may use more than such a part of the time that is left, if others follow."""


@dataclass(frozen=True, slots=True)
class _Next:
    """The next picture, or the end of the file."""

    offset: int
    picture: Picture | None


@dataclass(frozen=True, slots=True)
class _Front:
    """One way to read the signature, the size and the colours of the file."""

    cost: float
    head: bytes
    """The first bytes without the junk in them."""
    place: int
    length: int
    """The junk in the first bytes, or behind them in the colours."""
    parts: int
    """Where the parts behind the colours begin."""


def _next(
    data: bytes, offset: int, palette: bytes, screen: tuple[int, int] | None = None
) -> _Next | None:
    """Skip the parts in front of the next picture, or None if one of them is damaged."""
    while offset < len(data):
        if data[offset] == END:
            return _Next(offset, None)
        if data[offset] != EXTENSION:
            break
        end = chain_end(data, offset + 2)
        kind = data[offset + 1 : offset + 3]
        if end is None:
            return None
        if kind == CONTROL[1:]:
            if end - offset != CONTROL_SIZE:
                return None
        elif kind not in (b"\xff\x0b", b"\x01\x0c") and kind[:1] != b"\xfe":
            return None
        offset = end
    picture = read_picture(data, offset, palette)
    if picture is None or picture.data >= len(data) or not data[picture.data]:
        return None
    if data[offset + 9] & 0x18:
        return None
    if screen:
        left, top = (int.from_bytes(data[offset + i : offset + i + 2], "little") for i in (1, 3))
        if left + picture.width > screen[0] or top + picture.height > screen[1]:
            return None
    return _Next(offset, picture)


def _signature(head: bytes) -> tuple[int, bytes]:
    """How many letters are wrong, and how the signature should be."""
    counts = [(sum(a != b for a, b in zip(head, s, strict=False)), s) for s in SIGNATURES]
    return min(counts, key=lambda item: item[0])


def _fronts(data: bytes) -> Iterator[_Front]:
    """All ways to read the beginning with at most one piece of junk."""

    def way(place: int, length: int, colours: int) -> _Front | None:
        head = (data[:place] + data[place + length : place + length + SCREEN])[:SCREEN]
        if len(head) < SCREEN:
            return None
        cost = _WRONG_LETTER * _signature(head)[0] + _UNLIKELY * (head[12] != 0)
        size = palette_size(head[10])
        parts = SCREEN + length + size + colours
        found = _next(data, parts, bytes(size))
        if found is None or (found.picture is None and found.offset + 1 < len(data)):
            cost += _UNREADABLE
        elif found.picture:
            screen = tuple(int.from_bytes(head[i : i + 2], "little") for i in (6, 8))
            cost += _UNLIKELY * (screen != (found.picture.width, found.picture.height))
            cost += _UNLIKELY * (found.picture.code_size != _bits(found.picture.palette))
        if colours and not size:
            return None
        junk = colours or length
        cost += _PIECE + junk / 1000 if junk else 0
        return _Front(cost, head, SCREEN + size if colours else place, junk, parts)

    if first := way(SCREEN, 0, 0):
        yield first
    for length in range(1, _LONGEST_JUNK + 1):
        if colours := way(SCREEN, 0, length):
            yield colours
        for place in range(SCREEN):
            if found := way(place, length, 0):
                yield found


def _bits(palette: bytes) -> int:
    """The size of the codes for this many colours."""
    return max(2, (len(palette) // 3 - 1).bit_length())


def _work(data: bytes, task: tuple[Picture, Grid, Effort, float]) -> Places:
    picture, way, effort, deadline = task
    return search(data, picture, way.cells, lambda: time.monotonic() > deadline, effort)


@dataclass(frozen=True, slots=True)
class _Loose:
    """Junk among colours. Its place depends on the picture, which may be damaged as well."""

    begin: int
    damaged: bytes
    length: int
    place: int

    @property
    def palette(self) -> bytes:
        return self.damaged[: self.place] + self.damaged[self.place + self.length :]


class _TimeIsUpError(Exception):
    """There is no time left for a picture."""


class _Repair:
    def __init__(self, data: bytes, deadline: float, jobs: int) -> None:
        self._data, self._deadline, self._jobs = data, deadline, jobs
        self._edits: list[Edit] = []
        self._unsolved: list[Region] = []
        self._in_time = True
        self._screen = (0, 0)
        self._head = data[:SCREEN]
        self._colours = b""
        self._loose: _Loose | None = None
        self._extent = (0, 0)
        self._pictures = 0

    def run(self) -> RepairResult:
        offset = self._repair_front()
        endings = Endings(self._data, self._screen)
        while offset is not None:
            offset = self._repair_part(offset, endings)
        self._repair_screen()
        edits = tuple(sorted(self._edits, key=lambda edit: (edit.offset, edit.length)))
        repaired = apply_edits(self._data, edits)
        parts = blocks(repaired)
        pictures = [part.picture for part in parts if part.picture]
        healthy = parts[-1].label == "end" and all(part.healthy for part in parts)
        if healthy and pictures and not self._unsolved:
            outcome = Outcome.OPENS
        elif any(_shows_something(repaired, picture) for picture in pictures[:1]):
            outcome = Outcome.PARTIAL
        else:
            outcome = Outcome.FAILED
        return RepairResult(
            outcome, repaired, edits, tuple(self._unsolved), 0, 0, in_time=self._in_time
        )

    def _repair_front(self) -> int | None:
        """Repair the first bytes, and return where the parts of the file begin."""
        front = min(_fronts(self._data), key=lambda way: way.cost, default=None)
        if front is None:
            self._unsolved.append(Region("header", 0, len(self._data), False, None))
            return None
        data = self._data
        head = _signature(front.head)[1] + front.head[6:]
        colours_at = front.parts - palette_size(head[10])
        if front.length and front.place >= SCREEN:  # junk in the colours
            colours_at -= front.length
            damaged = data[colours_at : front.parts]
            place = self._place_in_colours(damaged, front.length, front.parts, head)
            self._loose = _Loose(colours_at, damaged, front.length, place)
            self._delete(colours_at + place, front.length)
            self._colours = self._loose.palette
        else:
            if front.length:
                self._delete(front.place, front.length)
            self._colours = data[colours_at : front.parts]
        self._head = head
        self._screen = (
            int.from_bytes(head[6:8], "little"),
            int.from_bytes(head[8:10], "little"),
        )
        self._front_edits(front, head)
        found = _next(data, front.parts, self._colours)
        if found and found.picture and (_signature(front.head)[0] or front.length):
            # The first picture nearly always fills the whole screen.
            self._screen = found.picture.width, found.picture.height
        elif found and found.picture and not _next(data, front.parts, b"", self._screen):
            self._screen = found.picture.width, found.picture.height
        return front.parts

    def _front_edits(self, front: _Front, head: bytes) -> None:
        """Set right what was overwritten in the first bytes."""
        begin = None
        for number in range(len(SIGNATURES[0]) + 1):
            differs = number < len(SIGNATURES[0]) and front.head[number] != head[number]
            if differs and begin is None:
                begin = number
            elif begin is not None and (not differs or self._place(front, number) != number):
                self._replace(self._place(front, begin), head[begin:number])
                begin = number if differs else None

    @staticmethod
    def _place(front: _Front, number: int) -> int:
        """Where a byte of the first ones is in the damaged file."""
        return number + front.length if front.place <= number < SCREEN else number

    def _repair_screen(self) -> None:
        """The screen is as large as the pictures. This only matters if something was wrong."""
        width, height = self._extent
        if not self._edits or not width or (width, height) == self._size():
            return
        front = Edit.delete(0, 1, "", Evidence.PROBABLE)
        junk = [e for e in self._edits if not e.data and e.offset < SCREEN]
        front = junk[0] if junk else front
        for number, value in ((6, width), (8, height)):
            new = value.to_bytes(2, "little")
            for i in range(2):
                if self._head[number + i] != new[i]:
                    place = number + i
                    if junk and front.offset <= place:
                        place += front.length
                    self._replace(place, new[i : i + 1])

    def _size(self) -> tuple[int, int]:
        return (
            int.from_bytes(self._head[6:8], "little"),
            int.from_bytes(self._head[8:10], "little"),
        )

    def _delete(self, offset: int, length: int, reason: str = "junk") -> None:
        self._edits.append(Edit.delete(offset, length, reason, Evidence.PROBABLE))

    def _replace(self, offset: int, new: bytes) -> None:
        self._edits.append(Edit.replace(offset, new, "header", Evidence.PROBABLE))

    def _repair_part(self, offset: int, endings: Endings) -> int | None:
        """Repair the next picture and what is in front of it. Return where to go on."""
        data = self._data
        found = _next(data, offset, self._colours, self._screen)
        # A single byte can look like the end by chance, but not often so near to a part.
        if found and found.picture is None and found.offset + 1 < len(data):
            gap = self._gap(offset, limit=found.offset + 1)
            found = gap or found
        elif found is None:
            found = self._gap(offset)
        if found is None:
            return self._skip(offset, endings)
        if found.picture is None:
            if found.offset + 1 < len(data):
                self._delete(found.offset + 1, len(data) - found.offset - 1, "trailing")
            return None
        picture = found.picture
        if picture.pixels > MAX_PIXELS:
            raise NeedFixError(messages.too_many_pixels(picture.width, picture.height, MAX_PIXELS))
        self._pictures += 1
        self._grow(found.offset, picture)
        if picture.end is not None and endings.follows(picture.end) and is_complete(data, picture):
            return self._end(picture.end)
        return self._repair_picture(picture, endings)

    def _end(self, offset: int) -> int | None:
        """Go on behind a picture. If nothing follows, the last byte is missing."""
        if offset < len(self._data):
            return offset
        self._edits.append(Edit.insert(len(self._data), bytes((END,)), "header", Evidence.PROBABLE))
        return None

    def _grow(self, offset: int, picture: Picture) -> None:
        # Junk may be in front of these numbers, but not between them if they were understood.
        head = self._data[offset : offset + DESCRIPTOR]
        left, top = (int.from_bytes(head[i : i + 2], "little") for i in (1, 3))
        right, bottom = left + picture.width, top + picture.height
        if right > self._screen[0] or bottom > self._screen[1]:
            right, bottom = picture.width, picture.height
        self._extent = max(self._extent[0], right), max(self._extent[1], bottom)

    def _skip(self, offset: int, endings: Endings) -> int | None:
        """Leave out what cannot be read, up to the next part that can."""
        following = next(filter(self._is_picture, endings.parts_behind(offset + 1)), None)
        end = len(self._data) if following is None else following
        self._unsolved.append(Region("unknown", offset, end - offset, False, None))
        self._edits = [edit for edit in self._edits if edit.offset < offset]
        if not self._pictures and following is None:
            return None
        self._delete(offset, end - offset, "unreadable")
        return self._end(end)

    def _is_picture(self, offset: int) -> bool:
        """Whether a picture begins here, seen without knowing what is in front of it."""
        found = _next(self._data, offset, self._colours, self._screen)
        if found is None or found.picture is None:
            return False
        if self._data.startswith(CONTROL, offset):
            return True
        end = found.picture.end
        return found.offset == offset and end is not None and end < len(self._data)

    def _gap(self, offset: int, limit: int | None = None) -> _Next | None:
        """Find one piece of junk in front of the next picture."""
        data = self._data
        reach = offset
        while data[reach : reach + 1] == bytes((EXTENSION,)):
            end = chain_end(data, reach + 2)
            if end is None or end - reach > 400:
                break
            reach = end
        reach += DESCRIPTOR + _LONGEST_JUNK + CONTROL_SIZE
        ways: dict[tuple[int, Picture | None], tuple[float, int, int, _Next]] = {}
        for length in range(1, _LONGEST_JUNK + 1):
            for place in range(offset, min(reach, limit or reach)):
                if place > offset and data[place - 1 : place] == data[place + length - 1 :][:1]:
                    continue
                found = self._without(offset, place, length)
                if found is None:
                    continue
                cost = length / 1000 + self._doubt(found, offset, place, length)
                key = found.offset, found.picture
                if key not in ways or cost < ways[key][0]:
                    ways[key] = cost, place, length, found
        if not ways:
            return None
        _, place, length, found = self._fitting(sorted(ways.values(), key=lambda way: way[0]))
        begin = found.offset + DESCRIPTOR
        if found.picture and begin <= place < found.picture.data - 1:
            # Any place among the colours leads to the same picture data.
            start = found.picture.data - 1
            damaged = data[begin:start]
            head = data[found.offset : begin]
            place = self._place_in_colours(damaged, length, start, self._head, head)
            self._loose = _Loose(begin, damaged, length, place)
            place += begin
            found = replace(found, picture=replace(found.picture, palette=self._loose.palette))
        self._delete(place, length)
        return found

    def _fitting(self, ways: list[tuple[float, int, int, _Next]]) -> tuple[float, int, int, _Next]:
        """The first way with as many pixels in the data as the picture should have."""
        for way in ways[:_MOST_WAYS]:
            picture = way[3].picture
            if picture is None or (picture.end is not None and is_complete(self._data, picture)):
                return way
        return ways[0]

    def _without(self, offset: int, place: int, length: int) -> _Next | None:
        """What follows if these bytes are left out. Places are those of the damaged file."""
        data = self._data
        behind = place + length
        rest = data[behind : behind + 1500]
        found = _next(data[offset:place] + rest, 0, self._colours, self._screen)
        if found is None:
            return None

        def back(position: int) -> int:
            position += offset
            return position + length if position >= place else position

        if found.picture is None:
            end = back(found.offset)
            return _Next(end, None) if end + 1 == len(data) else None
        picture = found.picture
        start = back(picture.data)
        return _Next(
            back(found.offset),
            replace(picture, offset=back(picture.offset), data=start, end=chain_end(data, start)),
        )

    def _doubt(self, found: _Next, offset: int, place: int, length: int) -> float:
        """What speaks against this place."""
        picture = found.picture
        if picture is None:
            return 0.0
        # A picture must not disappear in a comment that is far too long.
        cost = (found.offset - offset) / 1000
        if picture.code_size != _bits(picture.palette):
            cost += 2 * _UNLIKELY
        if (picture.width, picture.height) != self._screen:
            cost += _UNLIKELY
        size = self._data[picture.data]
        behind = picture.data + 1 + size
        if self._data[behind : behind + 1] not in (bytes((size,)), b"\0"):
            cost += _UNLIKELY
        return cost

    def _place_in_colours(
        self, damaged: bytes, length: int, start: int, head: bytes, own: bytes = b""
    ) -> int:
        """Where the junk is in these colours: the picture is smoothest without it."""
        found = _next(self._data, start, bytes(len(damaged) - length))
        size = len(damaged) - length
        if own:  # these are the colours of the picture whose data follows
            width, height = (int.from_bytes(own[i : i + 2], "little") for i in (5, 7))
            code_size, begin = self._data[start], start + 1
        elif found and found.picture:
            width, height = found.picture.width, found.picture.height
            code_size, begin = found.picture.code_size, found.picture.data
        else:
            return size
        if not 2 <= code_size <= 8:
            return size
        picture = Picture(begin, begin, None, width, height, b"", code_size, False)
        lzw = Lzw(code_size, min(picture.pixels, _MOST_PIXELS))
        pixels = lzw.feed(content(self._data[: begin + _MOST_PIXELS // 2], picture))
        return junk_place(damaged, length, pixels, width)

    def _settle_colours(self, loose: _Loose, pixels: bytes, width: int) -> bytes | None:
        """Look for the junk among the colours again. Return them if they change."""
        self._loose = None
        place = junk_place(loose.damaged, loose.length, pixels, width)
        if place == loose.place:
            return None
        old, new = (
            Edit.delete(loose.begin + at, loose.length, "junk", Evidence.PROBABLE)
            for at in (loose.place, place)
        )
        self._edits[self._edits.index(old)] = new
        settled = replace(loose, place=place)
        if self._colours == loose.palette:
            self._colours = settled.palette
        return settled.palette

    def _repair_picture(self, picture: Picture, endings: Endings) -> int | None:
        now = time.monotonic()
        others = min(endings.pictures_behind(picture.data), _MOST_SHARES - 1)
        limit = now + max(0.0, self._deadline - now) / (1 + others)
        ways = grids(self._data, picture.data, endings, lambda: time.monotonic() > limit)
        ways = [way for way in ways if way.cost <= 2 + _MOST_PIECES * len(way.cells)]
        if not ways:
            self._pictures -= 1
            return self._skip(picture.offset, endings)
        way, places = self._solve(picture, ways, limit)
        if self._loose and places.complete and picture.palette == self._loose.palette:
            pixels = decoded(self._data, picture, way.cells, places.deletions)
            if palette := self._settle_colours(self._loose, pixels[:_MOST_PIXELS], picture.width):
                picture = replace(picture, palette=palette)
                again = self._solve(picture, ways, limit)
                if again[1].complete:
                    way, places = again
        self._in_time = self._in_time and places.finished
        if way.lead:
            self._delete(picture.data, way.lead)
        for offset, length in places.deletions:
            self._delete(offset, length)
        if not places.complete:
            junk = places.unsolved or [cell for cell in way.cells if cell.junk]
            first, last = (junk[0], junk[-1]) if junk else (way.cells[0], way.cells[-1])
            begin, end = first.start, last.start + last.size + last.junk
            self._unsolved.append(Region("picture", begin, end - begin, False, None))
        if not way.closed:
            self._close(way)
            return None
        return self._end(way.end)

    def _close(self, way: Grid) -> None:
        """The file ends inside a picture, so end it there."""
        last = way.cells[-1]
        if last.size:
            self._replace(last.start - 1, bytes((last.size,)))
            new = bytes((0, END))
        else:
            self._replace(last.start - 1, b"\0")
            new = bytes((END,))
        self._edits.append(Edit.insert(len(self._data), new, "header", Evidence.PROBABLE))

    def _solve(self, picture: Picture, ways: list[Grid], limit: float) -> tuple[Grid, Places]:
        """Find the places of the junk, first with little effort, then with more."""
        first = _work(self._data, (picture, ways[0], EFFORTS[0], limit))
        # With one piece all places were tried. With more of them, a smoother picture may exist.
        enough = sum(cell.junk > 0 for cell in ways[0].cells) < 2
        if not first.finished or (first.complete and enough):
            return ways[0], first
        # A way with another piece of junk is as unlikely as one that needs more effort.
        rounds: dict[int, list[tuple[Grid, Effort]]] = {}
        for way in ways:
            for number, effort in enumerate(EFFORTS):
                rounds.setdefault(number + round(way.cost - ways[0].cost), []).append((way, effort))
        del rounds[0][0]
        found = [(ways[0], first)]

        def check() -> None:
            if time.monotonic() > limit:
                raise _TimeIsUpError

        with Team(_work, self._data, self._jobs) as team:
            try:
                for number in range(len(EFFORTS)):
                    # The last effort is only for blocks with two pieces.
                    if number == len(EFFORTS) - 1 and any(p.complete for _, p in found):
                        break
                    ones = rounds.get(number, [])
                    tasks = [(picture, way, effort, limit) for way, effort in ones]
                    for n, places in team.map(tasks, check):
                        found.append((ones[n][0], places))
            except _TimeIsUpError:
                pass
        complete = [one for one in found if one[1].complete]
        if complete:
            # A way with more pieces of junk has to be clearly better.
            return min(complete, key=lambda one: (one[1].roughness * one[0].cost, one[1].deletions))
        self._in_time = self._in_time and time.monotonic() <= limit
        return min(found, key=lambda one: len(one[1].unsolved))


def _shows_something(data: bytes, picture: Picture) -> bool:
    if picture.pixels > MAX_PIXELS:
        return False
    lzw = Lzw(picture.code_size, picture.pixels)
    lzw.feed(content(data, picture))
    return lzw.pixels > 0


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a GIF file. The deadline is a value of `time.monotonic()`."""
    return _Repair(data, deadline, jobs).run()
