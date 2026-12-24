"""Follow the compressed picture of a JPEG file block by block.

Only the place and the mean colour of a block are worked out, not its details. A block has
no length, so this is the only way to find the next one. Behind junk the blocks fall into
step again on their own, but then they stand a few places too far on.
"""

import re
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
from math import log2

from needfix.formats.base import Region, Structure
from needfix.formats.jpeg import (
    END,
    START,
    Component,
    Frame,
    Table,
    codes,
    end_of_image,
    read_frame,
    segments,
)
from needfix.identify import FileType
from needfix.workers import Check, go_on

_LONGEST = 16  # bits of a code
_BLOCK = 64
_RESTART = re.compile(rb"\xff[\xd0-\xd7]")
_BARE = re.compile(rb"\xff(?!\x00)")
_MOST_BARE = 1000
_MOST_LOST = 3  # restart markers in a row
_LAST = 100
"""Added to the number of values when a code says that the rest of the block is empty."""
_INVALID = 1 << 20
_BIGGEST_STEP = 11  # bits of a colour difference
_PART = 1 << 16  # bytes that are prepared at once
LONGEST_BLOCK = 256  # bytes; 64 values of at most 27 bits
SKIP = 9
"""How many bits behind an impossible place the next block is assumed."""


@dataclass(frozen=True, slots=True)
class Unstuffed:
    """A scan without the 00 that follows every FF, and without its restart markers."""

    data: bytes
    starts: tuple[int, ...]
    """Where the parts between the restart markers begin."""
    markers: frozenset[int]
    """The places of the restart markers in the original scan."""
    fill: dict[int, int]
    """Where FF bytes stand in front of a marker and mean nothing, and the end of each run."""
    bare: tuple[int, ...]
    """The first places of other FF bytes without a 00 behind them. No healthy scan has any."""
    _dropped: array[int]

    def place(self, index: int) -> int:
        """Where a byte of `data` is in the original scan."""
        return index + bisect_right(self._dropped, index - 1)

    def bare_in_data(self) -> list[int]:
        """Where the FF bytes without a 00 are in `data`."""
        return [bisect_left(range(len(self.data)), place, key=self.place) for place in self.bare]


def unstuffed(raw: bytes, interval: int = 0, units: int = 0) -> Unstuffed:
    """Remove the stuffing. With restart markers, tell after how many units there is one."""
    places = _restarts(raw, -(-units // interval) - 1) if interval else []
    dropped = array("i")
    parts, starts, size, begin = [], [0], 0, 0
    fill: dict[int, int] = {}
    bare: list[int] = []
    for marker in [*places, len(raw)]:
        part = raw[begin:marker].rstrip(b"\xff")
        stop = begin + len(part)
        if stop < marker:
            fill[stop] = marker
        place = part.find(b"\xff\x00")
        while place >= 0:
            dropped.append(begin + place - len(dropped))
            place = part.find(b"\xff\x00", place + 2)
        found = (begin + match.start() for match in _BARE.finditer(part))
        bare += islice(found, _MOST_BARE - len(bare))
        parts.append(part.replace(b"\xff\x00", b"\xff"))
        size += len(parts[-1])
        if len(starts) <= len(places):
            starts.append(size)
            if begin <= marker < len(raw):  # otherwise this marker is lost
                dropped.extend(array("i", [size - 1]) * (marker + 2 - stop))
            begin = max(begin, marker + 2)
    markers = frozenset(places) - {len(raw)}
    return Unstuffed(b"".join(parts), tuple(starts), markers, fill, tuple(bare), dropped)


def _restarts(raw: bytes, count: int) -> list[int]:
    """The places of so many restart markers, which are numbered from 0 to 7 again and again.

    If a marker is lost, its place is that of the next one. At the end, there may be fewer.
    Junk may look like a marker, but seldom like the right one.
    """
    seen = [(match.start(), raw[match.start() + 1] & 7) for match in _RESTART.finditer(raw)]
    places: list[int] = []
    for number, (place, name) in enumerate(seen):
        if len(places) >= count:
            break
        lost = (name - len(places)) % 8
        if lost:
            following = seen[number + 1][1] if number + 1 < len(seen) else None
            if lost > _MOST_LOST or following == len(places) % 8:
                continue
            places += [place] * lost
        places.append(place)
    return places[:count]


@lru_cache(maxsize=32)
def _steps(table: Table) -> list[tuple[int, int, int]]:
    """For every 16 bits: the bits of code and value, the difference and its open bits.

    If the value goes beyond the 16 bits, only the code is counted and the third number
    tells how many bits the value has.
    """
    steps = [(0, _INVALID, 0)] * 65536
    for size, code, length in codes(table):
        if size > _BIGGEST_STEP:
            continue
        first, count = code << (_LONGEST - length), 1 << (_LONGEST - length)
        if length + size > _LONGEST:
            steps[first : first + count] = [(length, 0, size)] * count
            continue
        same = 1 << (_LONGEST - length - size)
        for value in range(1 << size):
            entry = (length + size, _signed(value, size), 0)
            begin = first + value * same
            steps[begin : begin + same] = [entry] * same
    return steps


def _signed(value: int, size: int) -> int:
    return value if not size or value >> (size - 1) else value - (1 << size) + 1


@lru_cache(maxsize=32)
def _details(table: Table) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """For every 16 bits: how many bits and how many values they stand for.

    The second list takes as many codes at once as the 16 bits hold, which is faster.
    """
    single = [(0, _INVALID)] * 65536
    lengths = [_LONGEST + 1] * 65536
    for symbol, code, length in codes(table):
        run, size = symbol >> 4, symbol & 15
        if size:
            entry = (length + size, run + 1)
        elif run == 0:
            entry = (length, _LAST)
        elif run == 15:
            entry = (length, 16)
        else:
            continue
        first, count = code << (_LONGEST - length), 1 << (_LONGEST - length)
        single[first : first + count] = [entry] * count
        lengths[first : first + count] = [length] * count
    several = []
    for bits, (used, values) in enumerate(single):
        while used < _LONGEST and values < _LAST:
            rest = (bits << used) & 0xFFFF
            if lengths[rest] > _LONGEST - used:
                break
            more, others = single[rest]
            used, values = used + more, values + others
        several.append((used, values))
    return single, several


class Layout:
    """The order in which the blocks of a picture follow each other.

    A block has a kind, which is its place inside the unit it belongs to.
    """

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.across, self.units = frame.across, frame.across * frame.down
        self.part = frame.interval or self.units
        """Units between two restart markers."""
        self._places: list[tuple[int, int, int]] = []
        self._steps, self._details = [], []
        parts = frame.components
        if len(parts) == 1:
            one = parts[0]
            parts = (Component(one.id, 1, 1, one.quantiser, one.dc, one.ac),)
        self.factors = [(part.across, part.down) for part in parts]
        for number, part in enumerate(parts):
            for y in range(part.down):
                for x in range(part.across):
                    self._places.append((number, x, y))
                    self._steps.append(_steps(frame.tables[part.dc]))
                    self._details.append(_details(frame.tables[16 + part.ac]))
        self.kinds = len(self._places)
        self.row = self.across * self.kinds
        """Blocks from one unit to the one below it."""
        self.component = tuple(number for number, _, _ in self._places)
        lowest = {(number, x): kind for kind, (number, x, _) in enumerate(self._places)}
        self.above = tuple(
            0 if y else self.row + kind - lowest[number, x]
            for kind, (number, x, y) in enumerate(self._places)
        )
        """How far back the block above is, or 0 if it is in the same unit."""
        last = {number: kind for kind, number in enumerate(self.component)}
        self.leading = tuple(self.component.index(number) for number in sorted(last))
        """The first block of every component in a unit."""
        self.previous = tuple(
            self.kinds + kind - last[number] if kind in self.leading else 1
            for kind, number in enumerate(self.component)
        )
        """How far back the last block of the same component is."""

    def is_coarse(self, number: int) -> bool:
        """Whether a component has fewer pixels than another one."""
        most = max(across for across, _ in self.factors), max(down for _, down in self.factors)
        return self.factors[number] != most

    def place(self, index: int) -> tuple[int, int, int]:
        """The component, the column and the row of a block, counted in blocks."""
        unit, kind = divmod(index, self.kinds)
        number, x, y = self._places[kind]
        row, column = divmod(unit, self.across)
        across, down = self.factors[number]
        return number, column * across + x, row * down + y

    def read(self, windows: list[int], position: int, kind: int) -> tuple[int, int] | None:
        """The end of the block that starts at a bit, and its colour difference.

        None stands for a place where no block can start.
        """
        used, step, size = self._steps[kind][
            windows[position >> 3] >> (8 - (position & 7)) & 0xFFFF
        ]
        if step == _INVALID:
            return None
        position += used
        if size:
            value = windows[position >> 3] >> (8 - (position & 7)) & 0xFFFF
            step = _signed(value >> (_LONGEST - size), size)
            position += size
        single, several = self._details[kind]
        values = 1
        while True:
            bits = windows[position >> 3] >> (8 - (position & 7)) & 0xFFFF
            used, more = several[bits]
            total = values + more
            if total >= _BLOCK and total != _BLOCK and not _LAST < total < _LAST + _BLOCK:
                used, more = single[bits]
                total = values + more
                if _BLOCK < total <= _LAST or total >= _LAST + _BLOCK:
                    return None
            position += used
            if total >= _BLOCK:
                return position, step
            values = total


def _windows(data: bytes, begin: int, end: int, stop: int) -> list[int]:
    """For every byte from `begin` on, the number that it forms with the next two.

    Whatever is behind `stop` does not belong to it.
    """
    part = data[begin : min(end + 2, stop)]
    part += b"\xff" * (end + 2 - begin - len(part))
    return [a << 16 | b << 8 | c for a, b, c in zip(part, part[1:], part[2:], strict=False)]


class Blocks:
    """The blocks that start at any place of some data. Every one is read only once."""

    def __init__(self, layout: Layout, data: bytes) -> None:
        self._layout = layout
        self._bits = 8 * len(data)
        self.windows = _windows(data, 0, len(data) + LONGEST_BLOCK, len(data))
        """For every byte the number that it forms with the next two, as `Layout.read` needs it."""
        self._seen: dict[int, tuple[int, int] | None] = {}

    def step(self, position: int, kind: int) -> tuple[int, int] | None:
        """Where the block ends that starts at a bit, and its colour difference."""
        key = position << 4 | kind
        try:
            return self._seen[key]
        except KeyError:
            pass
        found = None
        if position < self._bits:
            found = self._layout.read(self.windows, position, kind)
        self._seen[key] = found
        return found


@dataclass(frozen=True, slots=True)
class Overview:
    """All blocks of a scan from its start to its end, right or wrong."""

    layout: Layout
    data: bytes
    positions: array[int]
    """Where every block starts, in bits."""
    values: array[int]
    """The colour that every block has if all blocks before it are right."""
    sizes: array[float]
    """The logarithm of the length of every block."""
    impossible: list[int]
    """The blocks that cannot be read or are missing; they are left out."""
    bits_left: int
    starts: tuple[int, ...]
    """Where the parts of the scan begin in `data`. Without restart markers it has only one."""
    surpluses: tuple[float, ...]
    """How many units more than it should have each part has."""

    def step(self, index: int) -> int:
        """The difference between a block and the last one of the same component."""
        index %= len(self.values)
        back = self.layout.previous[index % self.layout.kinds]
        first = self._first_of_part(index)
        return self.values[index] - (self.values[index - back] if index - back >= first else 0)

    def _first_of_part(self, index: int) -> int:
        size = self.layout.part * self.layout.kinds
        return index - index % size if len(self.starts) > 1 else 0

    def colours(self, index: int) -> tuple[int, ...]:
        """The colour of every component in front of a block."""
        return self._last_colours(self._first_of_part(index), index)

    def colours_behind(self, index: int) -> tuple[int, ...]:
        """The colour of every component behind a block."""
        return self._last_colours(self._first_of_part(index), index + 1)

    def _last_colours(self, first: int, end: int) -> tuple[int, ...]:
        found: dict[int, int] = {}
        component, kinds = self.layout.component, self.layout.kinds
        for i in range(max(first, end - 2 * kinds), end):
            found[component[i % kinds]] = self.values[i]
        return tuple(found.get(number, 0) for number in range(max(component) + 1))

    def block_at(self, position: int, kind: int) -> int | None:
        """The block of a kind that starts at a bit, if there is one."""
        index = bisect_left(self.positions, position)
        there = index < len(self.positions) and self.positions[index] == position
        return index if there and index % self.layout.kinds == kind else None

    def changed(self, offset: int, gone: int, piece: bytes = b"") -> "Overview":
        """The view after some bytes were deleted and others were put in their place.

        Only the blocks around that place are read again.
        """
        by = len(piece) - gone
        data = self.data[:offset] + piece + self.data[offset + gone :]
        starts = tuple(max(offset, s + by) if s > offset else s for s in self.starts)
        if len(starts) > 1:
            return self._with_changed_part(data, starts, bisect_right(self.starts, offset) - 1, by)
        units, kinds = self.layout.units, self.layout.kinds
        reader = _Reader(self.layout, 0)
        if not self.values or len(self.values) >= reader.most(units):
            return overview(self.layout, data)
        first = max(0, bisect_right(self.positions, 8 * offset) - 1)
        # A block that could not be read may have come to grief only at the changed place.
        near = bisect_left(self.positions, 8 * (offset - LONGEST_BLOCK))
        bad = bisect_left(self.impossible, near)
        if bad < len(self.impossible):
            first = min(first, self.impossible[bad])
        reader.copy(self, 0, first)
        reader.position = self.positions[first]
        behind = 8 * (offset + len(piece))
        joins = reader.read(data, len(data), units, self, 8 * by, behind)
        # How the last blocks are read depends on their number.
        last = len(self.values) - 4 * kinds
        if joins is not None and joins < last:
            reader.copy(self, joins, last, 8 * by)
            if len(reader.values) >= reader.most(units):
                return overview(self.layout, data)
        reader.read(data, len(data), units)
        return reader.overview(data)

    def _with_changed_part(
        self, data: bytes, starts: tuple[int, ...], number: int, by: int
    ) -> "Overview":
        size = self.layout.part * self.layout.kinds
        reader = _Reader(self.layout, 0)
        reader.copy(self, 0, number * size)
        surpluses = list(self.surpluses)
        surpluses[number] = reader.add(_part_of(self.layout, data, starts, number))
        reader.colours = [0] * len(reader.colours)
        reader.copy(self, min(len(self.values), (number + 1) * size), len(self.values), 8 * by)
        return reader.overview(data, starts, tuple(surpluses))

    def end_of(self, index: int) -> int:
        """The bit behind a block."""
        size: float = 2.0 ** self.sizes[index]
        return self.positions[index] + round(size)

    def part_of(self, unit: int) -> tuple[int, int, int, int]:
        """The number of the part a unit is in, its first and last unit and where it ends."""
        if len(self.starts) == 1:
            return 0, 0, self.layout.units, len(self.data)
        size = self.layout.part
        number = min(unit // size, len(self.starts) - 1)
        ends = (*self.starts[1:], len(self.data))
        last = min(self.layout.units, (number + 1) * size)
        return number, number * size, last, ends[number]

    @property
    def surplus(self) -> float:
        """How many units more there are than the picture has."""
        return sum(self.surpluses) - self._missing

    @property
    def _missing(self) -> int:
        """Units in the parts behind the last restart marker that was found."""
        if len(self.starts) == 1:
            return 0
        return max(0, self.layout.units - len(self.starts) * self.layout.part)

    @property
    def healthy(self) -> bool:
        whole = not self.impossible and not any(self.surpluses) and not self._missing
        return whole and 0 <= self.bits_left < 8


def overview(
    layout: Layout, data: bytes, starts: Sequence[int] = (0,), check: Check = go_on
) -> Overview:
    """Read all blocks. Data that goes on far too long is cut off.

    With restart markers, `starts` are the places where the parts between them begin. `check`
    is called again and again and may end this with an exception.
    """
    if len(starts) == 1:
        blocks = _Reader(layout, 0)
        blocks.read(data, len(data), layout.units, check=check)
        return blocks.overview(data)
    parts, surpluses = _Reader(layout, 0), []
    for number in range(len(starts)):
        check()
        surpluses.append(parts.add(_part_of(layout, data, starts, number)))
    return parts.overview(data, tuple(starts), tuple(surpluses))


def _part_of(layout: Layout, data: bytes, starts: Sequence[int], number: int) -> "_Reader":
    """Read what is between two restart markers. It gets exactly as many units as it needs."""
    end = starts[number + 1] if number + 1 < len(starts) else len(data)
    units = min(layout.part, layout.units - number * layout.part)
    part = _Reader(layout, 8 * starts[number])
    part.read(data, end, units)
    part.surplus = len(part.values) / layout.kinds - units
    if not part.surplus and not 0 <= 8 * end - part.position < 8:
        part.surplus = 1 / layout.kinds  # something is left, although it cannot be read
    part.fill_up(units * layout.kinds)
    return part


class _Reader:
    """Reads one block after the other."""

    def __init__(self, layout: Layout, position: int) -> None:
        self._layout = layout
        self.positions, self.values, self.sizes = array("q"), array("i"), array("f")
        self.impossible: list[int] = []
        self.colours = [0] * (max(layout.component) + 1)
        self.position = position
        self.surplus = 0.0

    def most(self, units: int) -> int:
        """So many blocks are read at most if there should be so many units."""
        return (units + units // 2 + 1000) * self._layout.kinds

    def read(
        self,
        data: bytes,
        stop: int,
        units: int,
        known: Overview | None = None,
        moved: int = 0,
        behind: int = 0,
        check: Check = go_on,
    ) -> int | None:
        """Go on up to a byte.

        With another view, stop at the first block behind a bit that is in it as well, so many
        bits further in front, and return its number there.
        """
        layout, colours, position = self._layout, self.colours, self.position
        bits, expected = 8 * stop, units * layout.kinds
        kind = len(self.values) % layout.kinds
        begin, end = 0, -1
        windows: list[int] = []
        joins = None
        for index in range(len(self.values), self.most(units)):
            # Up to seven bits fill the last byte. The last blocks may be as short as that.
            if position >= (bits if index < expected else bits - 7):
                break
            if known and position >= behind:
                joins = known.block_at(position - moved, kind)
                if joins is not None:
                    break
            if not 0 <= position - 8 * begin < end:
                check()
                begin = position >> 3
                part = min(_PART, stop - begin)
                windows = _windows(data, begin, begin + part + LONGEST_BLOCK, stop)
                end = 8 * part
            found = layout.read(windows, position - 8 * begin, kind)
            if found is None:
                if position >= bits - 7:
                    break
                self.impossible.append(index)
                following, step = position + SKIP, 0
            else:
                following, step = found[0] + 8 * begin, found[1]
            component = layout.component[kind]
            colours[component] += step
            self.positions.append(position)
            self.values.append(colours[component])
            self.sizes.append(log2(following - position))
            position = following
            kind = kind + 1 if kind + 1 < layout.kinds else 0
        self.position = position
        return joins

    def copy(self, view: Overview, begin: int, end: int, moved: int = 0) -> None:
        """Take blocks of a view that are so many bits further on here."""
        kinds, first = self._layout.kinds, len(self.values)
        self.positions += array("q", [place + moved for place in view.positions[begin:end]])
        changes = [a - b for a, b in zip(self.colours, view.colours(begin), strict=True)]
        values = view.values[begin:end]
        for place in range(min(kinds, len(values))):
            change = changes[self._layout.component[(begin + place) % kinds]]
            if change:
                values[place::kinds] = array("i", [v + change for v in values[place::kinds]])
        self.values += values
        self.sizes += view.sizes[begin:end]
        low, high = (bisect_left(view.impossible, place) for place in (begin, end))
        self.impossible += [index - begin + first for index in view.impossible[low:high]]
        if end > begin:
            last = view.colours_behind(end - 1)
            self.colours = [a + b for a, b in zip(last, changes, strict=True)]
            self.position = view.end_of(end - 1) + moved

    def fill_up(self, count: int) -> None:
        """Take only so many blocks. If there are fewer, some are missing."""
        place = self.positions[-1] if self.positions else self.position
        first, kinds = len(self.values), self._layout.kinds
        missing = max(0, count - first)
        unit = array("i", [self.colours[number] for number in self._layout.component])
        self.values += (unit * (missing // kinds + 2))[first % kinds :][:missing]
        self.positions += array("q", [place]) * missing
        self.sizes += array("f", [0.0]) * missing
        self.impossible += range(first, count)
        del self.positions[count:], self.values[count:], self.sizes[count:]
        self.impossible = [index for index in self.impossible if index < count]

    def add(self, other: "_Reader") -> float:
        """Put the blocks of the next part behind these and return its surplus."""
        first = len(self.values)
        self.positions += other.positions
        self.values += other.values
        self.sizes += other.sizes
        self.impossible += [first + index for index in other.impossible]
        return other.surplus

    def overview(
        self, data: bytes, starts: tuple[int, ...] = (0,), surpluses: tuple[float, ...] = ()
    ) -> Overview:
        single = len(starts) == 1
        surplus = len(self.values) / self._layout.kinds - self._layout.units
        return Overview(
            self._layout,
            data,
            self.positions,
            self.values,
            self.sizes,
            self.impossible,
            8 * len(data) - self.position if single else 0,
            starts,
            (surplus,) if single else surpluses,
        )


def _signature_region(data: bytes, length: int) -> Region:
    if data[:length] == START:
        return Region("signature", 0, length, True, 0)
    first = data.find(START[:1], 0, length)
    found = first >= 0 and data.find(START[1:], first + 1, length) >= 0
    return Region("signature", 0, length, False, length - len(START) if found else None)


def analyze(data: bytes) -> Structure:
    """Split the file into its signature, its segments, the scan and anything behind it."""
    found, start = segments(data)
    regions = [_signature_region(data, found[0].begin if found else len(data))]
    regions += (Region(s.label, s.begin, s.end - s.begin, s.healthy, s.surplus) for s in found)
    end = end_of_image(data, start)
    has_end = end - start >= len(END) and data.endswith(END, start, end)
    scan_end = end - len(END) if has_end else end
    frame = read_frame(found)
    checked = frame is None or (frame.readable and not frame.too_large)
    if scan_end > start:
        healthy = frame is not None
        if frame and checked:
            layout = Layout(frame)
            scan = unstuffed(data[start:scan_end], frame.interval, layout.units)
            healthy = not scan.bare and overview(layout, scan.data, scan.starts).healthy
        regions.append(Region("scan", start, scan_end - start, healthy, 0 if healthy else None))
    if has_end:
        regions.append(Region("EOI", scan_end, len(END), True, 0))
    if end < len(data):
        regions.append(Region("trailing", end, len(data) - end, False, len(data) - end))
    labels = {region.label for region in regions}
    complete = has_end and frame is not None and {"DQT", "SOS"} <= labels
    return Structure(FileType.JPEG, tuple(regions), complete, checked)
