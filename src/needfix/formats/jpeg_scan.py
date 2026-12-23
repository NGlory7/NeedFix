"""Follow the compressed picture of a JPEG file block by block.

Only the place and the mean colour of a block are worked out, not its details. A block has
no length, so this is the only way to find the next one. Behind junk the blocks fall into
step again on their own, but then they stand a few places too far on.
"""

import re
from array import array
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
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

_LONGEST = 16  # bits of a code
_BLOCK = 64
_RESTART = re.compile(rb"\xff[\xd0-\xd7]")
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
    _dropped: array[int]

    def place(self, index: int) -> int:
        """Where a byte of `data` is in the original scan."""
        return index + bisect_right(self._dropped, index - 1)


def unstuffed(raw: bytes, interval: int = 0, units: int = 0) -> Unstuffed:
    """Remove the stuffing. With restart markers, tell after how many units there is one."""
    places = _restarts(raw, -(-units // interval) - 1) if interval else []
    dropped = array("q")
    parts, starts, size, begin = [], [0], 0, 0
    for marker in [*places, len(raw)]:
        place = raw.find(b"\xff\x00", begin, marker)
        while place >= 0:
            dropped.append(place - len(dropped))
            place = raw.find(b"\xff\x00", place + 2, marker)
        parts.append(raw[begin:marker].replace(b"\xff\x00", b"\xff"))
        size += len(parts[-1])
        if len(starts) <= len(places):
            starts.append(size)
            if begin <= marker < len(raw):  # otherwise this marker is lost
                dropped.extend((size - 1, size - 1))
            begin = max(begin, marker + 2)
    return Unstuffed(b"".join(parts), tuple(starts), frozenset(places) - {len(raw)}, dropped)


def _restarts(raw: bytes, count: int) -> list[int]:
    """The places of so many restart markers, which are numbered from 0 to 7 again and again.

    If a marker is lost, its place is that of the next one. Junk may look like a marker, but
    seldom like the right one.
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
    return (places + [len(raw)] * (count - len(places)))[:count]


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
        return sum(self.surpluses)

    @property
    def healthy(self) -> bool:
        return not self.impossible and not any(self.surpluses) and 0 <= self.bits_left < 8


def overview(layout: Layout, data: bytes, starts: Sequence[int] = (0,)) -> Overview:
    """Read all blocks. Data that goes on far too long is cut off.

    With restart markers, `starts` are the places where the parts between them begin.
    """
    if len(starts) == 1:
        blocks = _Reader(layout, data, 0, len(data), layout.units)
        surplus = len(blocks.values) / layout.kinds - layout.units
        return blocks.overview(data, (0,), (surplus,))
    whole = _Reader(layout, data, 0, 0, 0)
    surpluses = []
    for number, (begin, end) in enumerate(zip(starts, (*starts[1:], len(data)), strict=True)):
        units = min(layout.part, layout.units - number * layout.part)
        part = _Reader(layout, data, begin, end, units)
        surplus = len(part.values) / layout.kinds - units
        if not surplus and not 0 <= part.bits_left < 8:
            surplus = 1 / layout.kinds  # something is left, although it cannot be read
        surpluses.append(surplus)
        whole.add(part, units * layout.kinds)
    return whole.overview(data, tuple(starts), tuple(surpluses))


class _Reader:
    """Reads one block after the other, from one byte to another."""

    def __init__(self, layout: Layout, data: bytes, start: int, stop: int, units: int) -> None:
        self._layout = layout
        self.positions, self.values, self.sizes = array("q"), array("i"), array("f")
        self.impossible: list[int] = []
        colours = [0] * (max(layout.component) + 1)
        position, bits = 8 * start, 8 * stop
        kind = begin = 0
        end = -1
        expected = units * layout.kinds
        most = expected + expected // 2 + 1000 * layout.kinds if units else 0
        windows: list[int] = []
        for index in range(most):
            # Up to seven bits fill the last byte. The last blocks may be as short as that.
            if position >= (bits if index < expected else bits - 7):
                break
            if position - 8 * begin >= end:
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
        self._colours = colours
        self.bits_left = bits - position

    def add(self, other: "_Reader", count: int) -> None:
        """Go on with so many blocks of another part. If there are fewer, some are missing."""
        first, there = len(self.values), min(count, len(other.values))
        self.positions += other.positions[:there]
        self.values += other.values[:there]
        self.sizes += other.sizes[:there]
        self.impossible += [first + index for index in other.impossible if index < there]
        for index in range(there, count):
            self.impossible.append(first + index)
            self.positions.append(max(other.positions[-1:] or self.positions[-1:] or [0]))
            self.values.append(other._colours[self._layout.component[index % self._layout.kinds]])
            self.sizes.append(0.0)

    def overview(
        self, data: bytes, starts: tuple[int, ...], surpluses: tuple[float, ...]
    ) -> Overview:
        return Overview(
            self._layout,
            data,
            self.positions,
            self.values,
            self.sizes,
            self.impossible,
            self.bits_left if len(starts) == 1 else 0,
            starts,
            surpluses,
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
            healthy = overview(layout, scan.data, scan.starts).healthy
        regions.append(Region("scan", start, scan_end - start, healthy, 0 if healthy else None))
    if has_end:
        regions.append(Region("EOI", scan_end, len(END), True, 0))
    if end < len(data):
        regions.append(Region("trailing", end, len(data) - end, False, len(data) - end))
    labels = {region.label for region in regions}
    complete = has_end and frame is not None and {"DQT", "SOS"} <= labels
    return Structure(FileType.JPEG, tuple(regions), complete, checked)
