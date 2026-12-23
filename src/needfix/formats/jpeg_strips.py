"""Decode many stretches of a scan at once.

To compare guesses, their pictures are needed, and unpacking a JPEG file for every guess
would take far too long. So the stretches become the rows of one artificial JPEG file.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import combinations_with_replacement

from PIL import Image

from needfix.formats.jpeg import END, Table, codes, write_header
from needfix.formats.jpeg_scan import Layout

_MAX_LEADING = 3  # units in front of a row that only set the colours
_MAX_PARTS = 3  # steps that one step is split into


@dataclass(frozen=True, slots=True)
class Stretch:
    """Whole units of a scan as a number, with the colours in front of and behind them."""

    units: int
    before: tuple[int, ...]
    bits: int
    count: int
    """How many bits there are."""
    after: tuple[int, ...]


def bits(data: bytes, begin: int, end: int) -> int:
    """The bits from one place to another as a number."""
    first, last = begin >> 3, -(-end >> 3)
    number = int.from_bytes(data[first:last]) >> (8 * last - end)
    return number & ((1 << (end - begin)) - 1)


class Strips:
    def __init__(self, layout: Layout) -> None:
        self._layout = layout
        # With these names every decoder takes the first component for the brightness.
        parts = layout.frame.components
        parts = tuple(replace(part, id=number) for number, part in enumerate(parts, 1))
        self._frame = replace(layout.frame, components=parts, interval=0)
        tables = layout.frame.tables
        self._steps = [_codes(tables[part.dc]) for part in parts]
        self._sizes = [frozenset(steps) for steps in self._steps]
        self._empty = [_codes(tables[16 + part.ac]).get(0) for part in parts]

    def decode(self, stretches: Sequence[Stretch], units: int) -> list[Image.Image] | None:
        """The stretches one below the other, filled up to so many units, by component.

        Rarely the tables lack a code that is needed for a row. Then there is no picture.
        """
        for leading in range(1, _MAX_LEADING + 1):
            packed = self._pack(stretches, units, leading)
            if packed is not None:
                break
        else:
            return None
        wide, high = self._frame.unit
        header = write_header(self._frame, (units + leading) * wide, len(stretches) * high)
        file = io.BytesIO(header + packed.replace(b"\xff", b"\xff\x00") + END)
        try:
            with Image.open(file, formats=["JPEG"]) as image:
                if len(self._frame.components) == 3:
                    image.draft("YCbCr", image.size)
                parts = image.split()
        except (OSError, SyntaxError, ValueError):  # Pillow does not accept the tables
            return None
        return [part.crop((leading * wide, 0, part.width, part.height)) for part in parts]

    def _pack(self, stretches: Sequence[Stretch], units: int, leading: int) -> bytes | None:
        packed = bytearray()
        rest = open_bits = 0
        colours = (0,) * len(self._frame.components)
        for stretch in stretches:
            steps = [new - old for new, old in zip(stretch.before, colours, strict=True)]
            start = self._leading(steps, leading)
            fill = self._leading([0] * len(steps), units - stretch.units)
            if start is None or fill is None:
                return None
            for number, count in (start, (stretch.bits, stretch.count), fill):
                rest = rest << count | number
                open_bits += count
            left = open_bits & 7
            packed += (rest >> left).to_bytes(open_bits >> 3)
            rest &= (1 << left) - 1
            open_bits = left
            colours = stretch.after
        if open_bits:
            packed.append(rest << (8 - open_bits) | (1 << (8 - open_bits)) - 1)
        return bytes(packed)

    def _leading(self, steps: list[int], units: int) -> tuple[int, int] | None:
        """Units without details that change the colours by so much, and their length."""
        order = self._layout.component * units
        parts = []
        for number, step in enumerate(steps):
            parts.append(_split(step, order.count(number), self._sizes[number]))
        number = length = 0
        for component in order:
            terms, empty = parts[component], self._empty[component]
            if terms is None or empty is None:
                return None
            step = terms.pop()
            size = abs(step).bit_length()
            value = step if step >= 0 else step + (1 << size) - 1
            for code, count in (self._steps[component][size], (value, size), empty):
                number = number << count | code
                length += count
        return number, length


def _codes(table: Table) -> dict[int, tuple[int, int]]:
    """The code of every symbol and its length in bits."""
    return {symbol: (code, length) for symbol, code, length in codes(table)}


def _split(step: int, count: int, sizes: frozenset[int]) -> list[int] | None:
    """The step as a sum of so many smaller ones whose sizes in bits are allowed."""
    used = sizes - {0}
    ranges = [(1 << (size - 1), (1 << size) - 1) for size in sorted(used)]
    ranges += [(-high, -low) for low, high in ranges]
    for parts in range(min(count, _MAX_PARTS) + 1):
        idle = count - parts
        if idle and 0 in sizes:
            filling = [0] * idle
        elif idle % 2 == 0 and (used or not idle):
            filling = [ranges[0][0], -ranges[0][0]] * (idle // 2) if idle else []
        else:
            continue
        for chosen in combinations_with_replacement(ranges, parts):
            rest = step - sum(low for low, _ in chosen)
            if 0 <= rest <= sum(high - low for low, high in chosen):
                terms = []
                for low, high in chosen:
                    terms.append(low + min(rest, high - low))
                    rest -= terms[-1] - low
                return filling + terms
    return None
