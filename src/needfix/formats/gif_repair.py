"""Repair GIF files.

The parts of the file are followed from the first one to the last. Where a part does not begin
as it should, a piece of junk is looked for that makes it right again. Pictures are repaired
with the help of their blocks. GIF files have no checksum, so no repair can be proven right.
"""

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace

from needfix import messages
from needfix.deletions import Deletions
from needfix.edits import Edit, Evidence, apply_edits, untouched
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.bitmap_puzzle import Document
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
from needfix.formats.gif_colours import Colours, junk_place
from needfix.formats.gif_grid import Endings, Grid, grids, picture_size
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_numbers import written_over
from needfix.formats.gif_places import Places, search
from needfix.formats.gif_puzzle import GifPuzzle, healthy_cells
from needfix.formats.gif_view import decoded
from needfix.search import never
from needfix.workers import Team

_LONGEST_JUNK = 64
_PIECE, _WRONG_LETTER, _UNLIKELY, _UNREADABLE = 2.0, 0.5, 0.5, 5.0
"""What speaks against a way to read the first bytes."""
_MOST_PIECES = 0.4
"""If there is more junk per block than that, the blocks have different lengths."""
_FIRST_BYTES = 4096
_MOST_PIXELS = 100_000
"""So many of them are enough to compare colours."""
_MOST_WAYS = 20
_MOST_ENDS = 4
"""So many times, wrong ends of a picture are left out to find the right one."""
_LONGEST_GAP = 700
"""So many bytes of other parts in front of a picture are searched for junk."""
_LOST = 2.0
"""What it costs to delete or skip a picture that can be read."""
_FAR = 4
_LARGEST = 65_535
_MOST_PLACES = 1000
_MOST_SHARES = 4
"""No picture may use more than such a part of the time that is left, if others follow."""


@dataclass(frozen=True, slots=True)
class _Next:
    """The next picture, or the end of the file."""

    offset: int
    picture: Picture | None
    reach: tuple[int, int] = (0, 0)
    """How far to the right and down the picture reaches on the screen."""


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


def _next(data: bytes, offset: int, palette: bytes, *, careful: bool = False) -> _Next | None:
    """Skip the parts in front of the next picture, or None if one of them is damaged.

    In a healthy file, parts for other programs may have any name. Where junk is looked for,
    `careful` only takes the usual ones."""
    while offset < len(data):
        if data[offset] == END:
            return _Next(offset, None)
        if data[offset] != EXTENSION:
            break
        end = chain_end(data, offset + 2)
        kind = data[offset + 1 : offset + 3]
        if end is None:
            return None
        if kind[:1] == CONTROL[1:2]:
            if end - offset != CONTROL_SIZE or kind != CONTROL[1:]:
                return None
        elif careful and kind not in (b"\xff\x0b", b"\x01\x0c") and kind[:1] != b"\xfe":
            return None
        offset = end
    picture = read_picture(data, offset, palette)
    reach = picture_size(data, offset)
    return _Next(offset, picture, reach) if picture and reach else None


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
        found = _next(data, parts, bytes(size), careful=length > 0 or colours > 0)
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


def _work(data: bytes, task: tuple[Picture, Grid, float]) -> Places:
    picture, way, deadline = task
    return search(data, picture, way.cells, lambda: time.monotonic() > deadline)


def _edit_of(colours: Colours) -> Edit:
    offset = colours.begin + colours.place
    return Edit.delete(offset, colours.length, "junk", Evidence.PROBABLE)


def _numbers(head: bytes) -> tuple[int, int]:
    """The width and the height of the screen."""
    return int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")


class _TimeIsUpError(Exception):
    """There is no time left for a picture."""


class _Repair:
    def __init__(
        self, data: bytes, deadline: float, jobs: int, given_up: Callable[[], bool] = never
    ) -> None:
        self._data, self._deadline, self._jobs = data, deadline, jobs
        self._original = data
        self._numbers_edits: tuple[Edit, ...] = ()
        """Numbers that were written over. They are right in `_data`, but not in `_original`."""
        self._given_up = given_up
        self._pages: list[tuple[Picture, Grid | None, Deletions]] = []
        """Every picture that can be read, and what is deleted in it."""
        self._edits: list[Edit] = []
        self._unsolved: list[Region] = []
        self._in_time = True
        self._screen = (0, 0)
        self._size_is_doubtful = False
        self._extent = (0, 0)
        self._head = data[:SCREEN]
        self._colours = b""
        self._loose: Colours | None = None
        """Junk among the colours of the next picture. Its place depends on the picture, which
        may be damaged as well."""
        self._among: list[Colours] = []
        """All junk among colours."""
        self._known: dict[tuple[int, int], bool] = {}
        """Which pictures are healthy, by the place and the number of their pixels."""
        self._first: int | None = None
        """Where the first part behind the colours begins."""
        self._at = 0
        """Everything in front of this place is done."""

    def run(self) -> tuple[RepairResult, Document | None]:
        try:
            healthy = self._find_healthy()
            if (not healthy or self._is_unusual()) and self._set_numbers_right():
                healthy = self._find_healthy()
            if not healthy:
                self._repair()
        except _TimeIsUpError:
            # What was not looked at stays as it is.
            self._in_time = False
            left = len(self._data) - self._at
            self._unsolved.append(Region("unknown", self._at, left, False, None))
        rest = tuple(edit for edit in self._edits if edit not in map(_edit_of, self._among))
        document = Document(
            self._original,
            (*rest, *untouched(self._numbers_edits, self._edits)),
            tuple(self._page(picture, way) for picture, way, _ in self._pages),
            tuple(deletions for _, _, deletions in self._pages),
            tuple(self._with_pages(colours) for colours in self._among),
        )
        edits = document.edits(document.solutions)
        repaired = apply_edits(self._original, edits)
        # The pictures were looked at before, so only see whether their parts are in order.
        parts = blocks(repaired, lambda data, picture: True)
        pictures = [part.picture for part in parts if part.picture]
        whole = parts[-1].label == "end" and len(pictures) == len(self._pages)
        if whole and pictures and not self._unsolved and all(p.healthy for p in parts):
            outcome = Outcome.OPENS
        elif any(_shows_something(repaired, picture) for picture in pictures[:1]):
            outcome = Outcome.PARTIAL
        else:
            outcome = Outcome.FAILED
        result = RepairResult(
            outcome, repaired, edits, tuple(self._unsolved), 0, 0, in_time=self._in_time
        )
        return result, document if self._pages else None

    def _is_unusual(self) -> bool:
        """Whether the only picture fills the screen, or is larger, and does not begin at its
        corner. In an animation, pictures may come in from the side."""
        if len(self._pages) != 1:
            return False
        picture = self._pages[0][0]
        left, top = _numbers(self._data[picture.offset - 5 : picture.offset + 5])
        size = picture.width, picture.height
        for begin, length, screen in zip((left, top), size, self._screen, strict=True):
            if screen and (length > screen or (begin and length == screen)):
                return True
        return False

    def _set_numbers_right(self) -> bool:
        """Replace numbers that were written over, if there are any."""
        now = time.monotonic()
        limit = now + max(0.0, self._deadline - now) / 4

        def still_time() -> None:
            self._still_time()
            if time.monotonic() > limit:
                raise _TimeIsUpError

        try:
            self._numbers_edits = written_over(self._data, still_time)
        except _TimeIsUpError:
            self._still_time()  # only this search has to end
            return False
        if self._numbers_edits:
            self._data = apply_edits(self._data, self._numbers_edits)
            self._head = self._data[:SCREEN]
            self._known.clear()
            self._edits, self._pages = [], []
        return bool(self._numbers_edits)

    def _with_pages(self, colours: Colours) -> Colours:
        palette = colours.palette()
        pages = [n for n, (picture, _, _) in enumerate(self._pages) if picture.palette == palette]
        return replace(colours, pages=tuple(pages))

    def _still_time(self) -> None:
        if time.monotonic() > self._deadline or self._given_up():
            raise _TimeIsUpError

    def _is_complete(self, picture: Picture) -> bool:
        key = picture.data, picture.pixels
        if key not in self._known:
            self._known[key] = is_complete(self._data, picture, self._still_time)
        return self._known[key]

    def _find_healthy(self) -> bool:
        """Whether there is nothing to repair but perhaps something behind the end."""
        parts = blocks(self._data, lambda _, picture: self._is_complete(picture))
        behind = parts[-1] if parts[-1].label == "trailing" else None
        parts = parts[:-1] if behind else parts
        pictures = [part.picture for part in parts if part.picture]
        if parts[-1].label != "end" or not pictures or not all(p.healthy for p in parts):
            return False
        head = self._data[:SCREEN]
        self._screen = _numbers(head)
        # Junk that begins like the end is not the end, and neither is a picture a comment.
        hidden = [
            (part.offset + 1, part.offset + part.length) for part in parts if not part.picture
        ]
        if behind and not self._data.startswith(SIGNATURES, behind.offset):
            hidden.append((behind.offset, len(self._data)))
        if any(self._holds_pictures(*place) for place in hidden):
            return False
        self._pages = [(picture, None, ()) for picture in pictures]
        if behind:
            self._delete(behind.offset, behind.length, "trailing")
        return True

    def _holds_pictures(self, first: int, last: int) -> bool:
        """Whether the pictures of an animation go on between these places."""
        place = self._data.find(CONTROL, first, last)
        while place >= 0:
            found = _next(self._data, place, b"", careful=True)
            if found and found.picture and found.picture.end and found.offset < last:
                other = max(self._data.rfind(sign, first, place) for sign in SIGNATURES)
                return other < 0  # or else it is another file
            place = self._data.find(CONTROL, place + 1, last)
        return False

    def _repair(self) -> None:
        offset = self._first = self._repair_front()
        endings = Endings(self._data, self._screen, lambda: time.monotonic() > self._deadline)
        try:
            while offset is not None:
                self._at = offset
                self._still_time()
                offset = self._repair_part(offset, endings)
        except _TimeIsUpError:
            self._repair_screen(in_time=False)
            raise
        self._repair_screen()

    def _page(self, picture: Picture, way: Grid | None) -> GifPuzzle:
        cells = healthy_cells(self._data, picture) if way is None else way.cells
        return GifPuzzle(self._data, self._screen, picture, way.lead if way else 0, cells)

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
            self._loose = Colours(colours_at, damaged, front.length, place)
            self._among.append(self._loose)
            self._delete(colours_at + place, front.length)
            self._colours = self._loose.palette()
        else:
            if front.length:
                self._delete(front.place, front.length)
            self._colours = data[colours_at : front.parts]
        self._head = head
        self._front_edits(front, head)
        # The size may be damaged as well, so see how far the pictures reach.
        self._size_is_doubtful = bool(front.length and front.place < SCREEN)
        self._size_is_doubtful |= _signature(front.head)[0] > 0
        self._screen = _numbers(head)
        first = _next(data, front.parts, b"")
        self._size_is_doubtful |= first is not None and not self._is_on_screen(first)
        if self._size_is_doubtful or not all(self._screen):
            self._screen = self._reach(front.parts) or self._screen
        return front.parts

    def _reach(self, offset: int) -> tuple[int, int] | None:
        """How far the first picture and all those behind the usual part for one reach."""
        found = _next(self._data, offset, b"")
        places = [found.offset] if found and found.picture else []
        place = self._data.find(CONTROL, offset)
        while place >= 0 and len(places) < _MOST_PLACES:
            places.append(place + CONTROL_SIZE)
            place = self._data.find(CONTROL, place + 1)
        sizes = [size for place in places if (size := picture_size(self._data, place))]
        sizes = [size for size in sizes if size[0] * size[1] <= MAX_PIXELS]
        if not sizes:
            return None
        return max(size[0] for size in sizes), max(size[1] for size in sizes)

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

    def _repair_screen(self, *, in_time: bool = True) -> None:
        """Set the size of the screen right if the pictures say that it is wrong.

        In nearly all files the pictures fill the screen. If there are several and nothing else
        in the first bytes is damaged, one of the two numbers has to be right, or both far too
        large. If the time is up, pictures that were not looked at stay on the screen, but their
        own size may be damaged, so they do not make it larger."""
        wanted, size = self._extent, _numbers(self._head)
        damaged = self._edits or self._unsolved or self._has_junk() or not in_time
        if not in_time:
            others = self._first is not None and self._reach(self._first) or (0, 0)
            right, down = (min(a, b) for a, b in zip(others, size, strict=True))
            wanted = max(wanted[0], right), max(wanted[1], down)
        if not damaged or not max(self._extent) or max(wanted) > _LARGEST:
            return
        same = sum(a == b for a, b in zip(size, wanted, strict=True))
        far = all(a > _FAR * b for a, b in zip(size, wanted, strict=True))
        fits = all(a >= b for a, b in zip(size, wanted, strict=True))
        alone = in_time and len(self._pages) == 1
        clear = same == 1 or far or alone or self._size_is_doubtful
        if same == 2 or (fits and not clear):
            return
        junk = [e for e in self._edits if not e.data and e.offset < SCREEN]
        for number, value in ((6, wanted[0]), (8, wanted[1])):
            new = value.to_bytes(2, "little")
            for place in (number, number + 1):
                if self._head[place] != new[place - number]:
                    moved = junk[0].length if junk and junk[0].offset <= place else 0
                    self._replace(place + moved, new[place - number : place - number + 1])

    def _has_junk(self) -> bool:
        return any(deletions for _, _, deletions in self._pages)

    def _delete(self, offset: int, length: int, reason: str = "junk") -> None:
        self._edits.append(Edit.delete(offset, length, reason, Evidence.PROBABLE))

    def _replace(self, offset: int, new: bytes) -> None:
        self._edits.append(Edit.replace(offset, new, "header", Evidence.PROBABLE))

    def _repair_part(self, offset: int, endings: Endings) -> int | None:
        """Repair the next picture and what is in front of it. Return where to go on."""
        data = self._data
        found = _next(data, offset, self._colours)
        if found and found.picture is None:
            following = self._following(found.offset + 1, endings)
            if following is None:
                if found.offset + 1 < len(data):
                    self._delete(found.offset + 1, len(data) - found.offset - 1, "trailing")
                return None
            # One byte of junk looks like the end now and then, but the pictures go on.
            found = self._gap(offset, endings)
        elif found and found.picture and not self._is_on_screen(found):
            found = self._over_the_side(found, offset, endings)
        elif found is None:
            found = self._gap(offset, endings)
        if found is None:
            return self._skip(offset, endings)
        picture = found.picture
        if picture is None:
            return None
        if picture.pixels > MAX_PIXELS:
            if offset == self._first and found.reach == _numbers(self._head):
                size = picture.width, picture.height
                raise NeedFixError(messages.too_many_pixels(*size, MAX_PIXELS))
            return self._skip(offset, endings)  # that is damage and not meant
        right, down = found.reach
        self._extent = max(self._extent[0], right), max(self._extent[1], down)
        if self._is_complete(picture):
            assert picture.end is not None
            self._pages.append((picture, None, ()))
            return self._end(picture.end)
        return self._repair_picture(picture, endings)

    def _over_the_side(self, found: _Next, offset: int, endings: Endings) -> _Next:
        """Such pictures are possible, but more often there is junk in their size."""
        assert found.picture
        if self._is_complete(found.picture):
            return found
        before = [*self._edits], self._loose, [*self._among]
        other = self._gap(offset, endings)
        if other and other.picture and self._is_complete(other.picture):
            return other
        self._edits, self._loose, self._among = before
        return found

    def _is_on_screen(self, found: _Next) -> bool:
        return all(a <= b for a, b in zip(found.reach, self._screen, strict=True))

    def _following(self, offset: int, endings: Endings) -> int | None:
        """Where the pictures go on behind this place, if they do."""
        place = next(filter(self._is_picture, endings.parts_behind(offset)), None)
        if place is None:
            return None
        other = [self._data.find(sign, offset, place) for sign in SIGNATURES]
        return place if max(other) < 0 else None  # or else it is another file

    def _end(self, offset: int) -> int | None:
        """Go on behind a picture. If nothing follows, the last byte is missing."""
        if offset < len(self._data):
            return offset
        self._edits.append(Edit.insert(len(self._data), bytes((END,)), "header", Evidence.PROBABLE))
        return None

    def _skip(self, offset: int, endings: Endings) -> int | None:
        """Leave out what cannot be read, up to the next part that can."""
        following = self._following(offset + 1, endings)
        end = len(self._data) if following is None else following
        self._unsolved.append(Region("unknown", offset, end - offset, False, None))
        self._edits = [edit for edit in self._edits if edit.offset < offset]
        self._among = [colours for colours in self._among if _edit_of(colours) in self._edits]
        if not self._pages and following is None:
            return None
        self._delete(offset, end - offset, "unreadable")
        return self._end(end)

    def _is_picture(self, offset: int) -> bool:
        """Whether a picture begins here, seen without knowing what is in front of it."""
        self._still_time()
        found = _next(self._data, offset, self._colours, careful=True)
        if found is None or found.picture is None or not self._is_on_screen(found):
            return False
        if self._data.startswith(CONTROL, offset):
            return True
        end = found.picture.end
        return found.offset == offset and end is not None and end < len(self._data)

    def _gap(self, offset: int, endings: Endings) -> _Next | None:
        """Find one piece of junk in front of the next picture."""
        data = self._data
        reach = offset
        while data[reach : reach + 1] == bytes((EXTENSION,)) and reach < offset + _LONGEST_GAP:
            end = chain_end(data, reach + 2)
            if end is None or end - reach > 400:
                break
            reach = end
        reach += DESCRIPTOR + _LONGEST_JUNK + CONTROL_SIZE
        ways: dict[tuple[int, Picture | None], tuple[float, int, int, _Next]] = {}
        for length in range(1, _LONGEST_JUNK + 1):
            self._still_time()
            for place in range(offset, reach):
                if place > offset and data[place - 1 : place] == data[place + length - 1 :][:1]:
                    continue
                found = self._without(offset, place, length)
                if found is None or (found.picture and found.picture.pixels > MAX_PIXELS):
                    continue
                cost = length / 1000 + self._doubt(found, offset)
                # Pictures are no junk, and they do not hide in a comment either.
                lost = endings.pictures_between(place, place + length)
                lost += endings.pictures_between(offset, found.offset)
                cost += _LOST * lost
                key = found.offset, found.picture
                if key not in ways or cost < ways[key][0]:
                    ways[key] = cost, place, length, found
        ways = {key: way for key, way in ways.items() if way[0] < _LOST}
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
            self._loose = Colours(begin, damaged, length, place)
            self._among.append(self._loose)
            picture = replace(found.picture, palette=self._loose.palette())
            found = replace(found, picture=picture)
            place += begin
        self._delete(place, length)
        return found

    def _fitting(self, ways: list[tuple[float, int, int, _Next]]) -> tuple[float, int, int, _Next]:
        """The first way with as many pixels in the data as the picture should have."""
        for way in ways[:_MOST_WAYS]:
            picture = way[3].picture
            if picture is None or self._is_complete(picture):
                return way
        return ways[0]

    def _without(self, offset: int, place: int, length: int) -> _Next | None:
        """What follows if these bytes are left out. Places are those of the damaged file."""
        data = self._data
        behind = place + length
        rest = data[behind : behind + 1500]
        head = data[offset:place] + rest
        found = _next(head, 0, self._colours, careful=True)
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
            found.reach,
        )

    def _doubt(self, found: _Next, offset: int) -> float:
        """What speaks against this place."""
        picture = found.picture
        # A picture must not disappear in a comment that is far too long.
        cost = (found.offset - offset) / 1000
        if picture is None:  # the last picture may be the one with the junk
            return cost + 2 * _UNLIKELY
        if picture.code_size != _bits(picture.palette):
            cost += 2 * _UNLIKELY
        if (picture.width, picture.height) != self._screen:
            cost += _UNLIKELY
        if not self._is_on_screen(found):
            cost += 2 * _UNLIKELY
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

    def _settle_colours(self, loose: Colours, pixels: bytes, width: int) -> bytes | None:
        """Look for the junk among the colours again. Return them if they change."""
        self._loose = None
        place = junk_place(loose.damaged, loose.length, pixels, width)
        if place == loose.place:
            return None
        settled = replace(loose, place=place)
        self._edits[self._edits.index(_edit_of(loose))] = _edit_of(settled)
        self._among[self._among.index(loose)] = settled
        if self._colours == loose.palette():
            self._colours = settled.palette()
        return settled.palette()

    def _repair_picture(self, picture: Picture, endings: Endings) -> int | None:
        now = time.monotonic()
        behind = min(endings.pictures_behind(picture.data), _MOST_SHARES - 1)
        limit = now + max(0.0, self._deadline - now) / (1 + behind)

        def stopped() -> bool:
            return time.monotonic() > limit

        ways: list[Grid] = []
        wrong: set[int] = set()
        for _ in range(_MOST_ENDS):
            found = grids(self._data, picture.data, endings, stopped, wrong)
            if time.monotonic() > limit:  # then a likely way may be missing, too
                raise _TimeIsUpError
            ways = [way for way in found if way.cost <= 2 + _MOST_PIECES * len(way.cells)]
            if wrong:  # the next picture is not part of this one
                ways = [w for w in ways if not endings.pictures_between(picture.data, w.end)]
            if ways or not found:
                break
            # Something close to the beginning looks like the end, and hides the right one.
            wrong |= {way.end for way in found}
        if not ways:
            return self._skip(picture.offset, endings)
        way, places = self._solve(picture, ways, limit)
        if not places.complete and places.finished and time.monotonic() < limit:
            # Perhaps all of these ways end at the same wrong place.
            wrong |= {one.end for one in ways}
            others = grids(self._data, picture.data, endings, stopped, wrong)
            if others:
                second = self._solve(picture, others, limit)
                if second[1].complete:
                    way, places = second
        if self._loose and places.complete and picture.palette == self._loose.palette():
            pixels = decoded(self._data, picture, way.cells, places.deletions)
            if palette := self._settle_colours(self._loose, pixels[:_MOST_PIXELS], picture.width):
                picture = replace(picture, palette=palette)
                again = self._solve(picture, ways, limit)
                if again[1].complete:
                    way, places = again
        lead = ((picture.data, way.lead),) if way.lead else ()
        self._pages.append((picture, way, (*lead, *places.deletions)))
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
        """Find the places of the junk, first with the most likely way to read the blocks."""
        first = _work(self._data, (picture, ways[0], limit))
        found = [(ways[0], first)]
        if first.complete or not first.finished or len(ways) == 1:
            self._in_time = self._in_time and first.finished
            return found[0]

        def check() -> None:
            if time.monotonic() > limit or self._given_up():
                raise _TimeIsUpError

        with Team(_work, self._data, self._jobs) as team:
            try:
                tasks = [(picture, way, limit) for way in ways[1:]]
                for number, places in team.map(tasks, check):
                    found.append((ways[number + 1], places))
            except _TimeIsUpError:
                pass
        complete = [one for one in found if one[1].complete]
        if complete:
            # A way with more pieces of junk has to be clearly better.
            return min(complete, key=lambda one: (one[1].roughness * one[0].cost, one[0].cost))
        self._in_time = self._in_time and time.monotonic() <= limit
        return min(found, key=lambda one: (len(one[1].unsolved), one[0].cost))


def _shows_something(data: bytes, picture: Picture) -> bool:
    if picture.pixels > MAX_PIXELS:
        return False
    lzw = Lzw(picture.code_size, picture.pixels)
    lzw.feed(content(data, picture)[:_FIRST_BYTES])
    return lzw.pixels > 0


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a GIF file. The deadline is a value of `time.monotonic()`."""
    return repair_with_puzzle(data, deadline, jobs)[0]


def repair_with_puzzle(
    data: bytes, deadline: float, jobs: int = 1, given_up: Callable[[], bool] = never
) -> tuple[RepairResult, Document | None]:
    """The repair, and what can still be decided differently in it, if anything."""
    return _Repair(data, deadline, jobs, given_up).run()
