"""Follow the compressed picture of a JPEG file block by block.

Only the place and the mean colour of a block are worked out, not its details. A block has
no length, so this is the only way to find the next one. Behind junk the blocks fall into
step again on their own, but then they stand a few places too far on.
"""

from array import array
from bisect import bisect_right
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
_LAST = 100
"""Added to the number of values when a code says that the rest of the block is empty."""
_INVALID = 1000
_BIGGEST_STEP = 11  # bits of a colour difference
_PART = 1 << 16  # bytes that are prepared at once
LONGEST_BLOCK = 256  # bytes; 64 values of at most 27 bits
SKIP = 9
"""How many bits behind an impossible place the next block is assumed."""


@dataclass(frozen=True, slots=True)
class Unstuffed:
    """A scan without the 00 that follows every FF."""

    data: bytes
    _dropped: array[int]

    def place(self, index: int) -> int:
        """Where a byte of `data` is in the original scan."""
        return index + bisect_right(self._dropped, index - 1)


def unstuffed(raw: bytes) -> Unstuffed:
    dropped = array("q")
    place = raw.find(b"\xff\x00")
    while place >= 0:
        dropped.append(place - len(dropped))
        place = raw.find(b"\xff\x00", place + 2)
    return Unstuffed(raw.replace(b"\xff\x00", b"\xff"), dropped)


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


def _windows(data: bytes, begin: int, end: int) -> list[int]:
    """For every byte from `begin` on, the number that it forms with the next two."""
    part = data[begin : end + 2]
    part += b"\xff" * (end + 2 - begin - len(part))
    return [a << 16 | b << 8 | c for a, b, c in zip(part, part[1:], part[2:], strict=False)]


class Blocks:
    """The blocks that start at any place of some data. Every one is read only once."""

    def __init__(self, layout: Layout, data: bytes) -> None:
        self._layout = layout
        self._bits = 8 * len(data)
        self.windows = _windows(data, 0, len(data) + LONGEST_BLOCK)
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
    """The blocks that cannot be read; they are left out."""
    bits_left: int

    def step(self, index: int) -> int:
        """The difference between a block and the last one of the same component."""
        index %= len(self.values)
        back = self.layout.previous[index % self.layout.kinds]
        return self.values[index] - (self.values[index - back] if index >= back else 0)

    def colours(self, index: int) -> tuple[int, ...]:
        """The colour of every component in front of a block."""
        found: dict[int, int] = {}
        component, kinds = self.layout.component, self.layout.kinds
        for i in range(max(0, index - 2 * kinds), index):
            found[component[i % kinds]] = self.values[i]
        return tuple(found.get(number, 0) for number in range(max(component) + 1))

    @property
    def surplus(self) -> float:
        """How many units more there are than the picture has."""
        return len(self.values) / self.layout.kinds - self.layout.units

    @property
    def healthy(self) -> bool:
        return not self.impossible and not self.surplus and 0 <= self.bits_left < 8


def overview(layout: Layout, data: bytes) -> Overview:
    """Read all blocks. Data that goes on far too long is cut off."""
    positions, values, sizes = array("q"), array("i"), array("f")
    impossible = []
    colours = [0] * (max(layout.component) + 1)
    position = kind = begin = 0
    end = -1
    bits = 8 * len(data)
    expected = layout.units * layout.kinds
    most = expected + expected // 2 + 1000 * layout.kinds
    windows: list[int] = []
    for index in range(most):
        # Up to seven bits fill the last byte. The last blocks may be as short as that, too.
        if position >= (bits if index < expected else bits - 7):
            break
        if position - 8 * begin >= end:
            begin = position >> 3
            windows = _windows(data, begin, begin + _PART + LONGEST_BLOCK)
            end = 8 * _PART
        found = layout.read(windows, position - 8 * begin, kind)
        if found is None:
            if position >= bits - 7:
                break
            impossible.append(index)
            following, step = position + SKIP, 0
        else:
            following, step = found[0] + 8 * begin, found[1]
        component = layout.component[kind]
        colours[component] += step
        positions.append(position)
        values.append(colours[component])
        sizes.append(log2(following - position))
        position = following
        kind = kind + 1 if kind + 1 < layout.kinds else 0
    return Overview(layout, data, positions, values, sizes, impossible, bits - position)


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
    checked = frame is None or (frame.readable and not frame.interval and not frame.too_large)
    if scan_end > start:
        healthy = frame is not None
        if frame and checked:
            healthy = overview(Layout(frame), unstuffed(data[start:scan_end]).data).healthy
        regions.append(Region("scan", start, scan_end - start, healthy, 0 if healthy else None))
    if has_end:
        regions.append(Region("EOI", scan_end, len(END), True, 0))
    if end < len(data):
        regions.append(Region("trailing", end, len(data) - end, False, len(data) - end))
    labels = {region.label for region in regions}
    complete = has_end and frame is not None and {"DQT", "SOS"} <= labels
    return Structure(FileType.JPEG, tuple(regions), complete, checked)
