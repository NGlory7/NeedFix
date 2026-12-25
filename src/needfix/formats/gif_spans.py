"""Set right how far the pixels between two pieces of junk are shifted.

If the first piece is left out at a slightly wrong place, a few pixels too many or too few come
out, and all rows up to the next piece are shifted. A wrong place there can make up for it, so
the picture still has the right size. But where it is shifted it is less smooth. Shifting the
pixels is easy, so the best shift is looked for first and then places that lead to it.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from needfix.deletions import Deletions
from needfix.formats.gif import MOST_REST, Picture
from needfix.formats.gif_grid import Cell
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_tries import tries
from needfix.formats.gif_view import brightness, roughness

_FARTHEST = 48
_NEAR = 6
"""Until the next code for a new dictionary, a wrong place may still change the number."""
_MOST_TRIES = 8
_CLEARLY = 0.999


@dataclass(frozen=True, slots=True)
class Stop:
    """A block with junk, as it is read now."""

    cell: Cell
    number: int
    """Of the block in the picture."""
    lzw: Lzw
    """In front of the block."""
    begin: int
    end: int
    """How many pixels there are in front of the block and behind it."""
    cuts: Deletions


@dataclass(frozen=True, slots=True)
class Seen:
    """The picture that these deletions give."""

    deletions: Deletions
    light: bytes
    roughness: float
    stops: tuple[Stop, ...]
    complete: bool
    """Whether all pixels are there and the code for the end follows them."""


class Spans:
    def __init__(
        self, data: bytes, picture: Picture, cells: Sequence[Cell], stopped: Callable[[], bool]
    ) -> None:
        self._data, self._picture, self._cells = data, picture, cells
        self._stopped = stopped
        self._light = brightness(picture.palette)

    def _block(self, cell: Cell) -> bytes:
        return self._data[cell.start : cell.start + cell.size + cell.junk]

    def view(self, deletions: Deletions) -> Seen:
        """Decode the picture as far as it goes."""
        lzw = Lzw(self._picture.code_size, self._picture.pixels)
        parts, stops = [], []
        for number, cell in enumerate(self._cells):
            if not cell.junk:
                parts.append(lzw.feed(self._block(cell)))
                continue
            end = cell.start + cell.size + cell.junk
            cuts = tuple(cut for cut in deletions if cell.start <= cut[0] < end)
            before, begin, place = lzw.copy(), lzw.pixels, cell.start
            for offset, length in cuts:
                parts.append(lzw.feed(self._data[place:offset]))
                place = offset + length
            parts.append(lzw.feed(self._data[place:end]))
            stops.append(Stop(cell, number, before, begin, lzw.pixels, cuts))
        complete = lzw.complete and lzw.ended and lzw.rest <= MOST_REST
        light = b"".join(parts).translate(self._light)
        rough = roughness(light, self._picture)
        return Seen(deletions, light, rough, tuple(stops), complete)

    def settle(self, view: Seen) -> Seen:
        """Go on as long as another shift makes the picture smoother."""
        while not self._stopped():
            for _, number, shift in sorted(self._better_shifts(view)):
                smooth = view.roughness * _CLEARLY
                others = self.shifted(view, number, shift)
                better = next((other for other in others if other.roughness < smooth), None)
                if better:
                    view = better
                    break
                if self._stopped():
                    return view
            else:
                break
        return view

    def _better_shifts(self, view: Seen) -> Iterator[tuple[float, int, int]]:
        """The shifts of all spans that would make the picture smoother."""
        for number in range(len(view.stops) - 1):
            for rough, shift in self.shifts(view, number)[:2]:
                if rough < view.roughness * _CLEARLY:
                    yield rough, number, shift

    def shifts(self, view: Seen, number: int) -> list[tuple[float, int]]:
        """How rough the picture is if the pixels behind this stop are shifted by some pixels,
        the smoothest first."""
        light = view.light
        begin, end = view.stops[number].end, view.stops[number + 1].begin
        if end - begin < _FARTHEST:
            return []
        span = light[begin:end]
        found = []
        for shift in range(-_FARTHEST, _FARTHEST + 1):
            if self._stopped():
                return []
            if not shift or begin + shift < 0 or end + shift > len(light):
                continue
            if shift > 0:
                moved = light[:begin] + light[begin : begin + shift] + span + light[end + shift :]
            else:
                moved = light[: begin + shift] + span + light[end + shift :]
            found.append((roughness(moved, self._picture), shift))
        return sorted(found)

    def shifted(self, view: Seen, number: int, shift: int) -> Iterator[Seen]:
        """Complete pictures with this span shifted like that, but nothing behind it."""
        first, second = view.stops[number], view.stops[number + 1]
        for lzw, cuts, _ in self._near(first, first.lzw, first.end + shift - first.begin):
            front = lzw.copy()
            for cell in self._cells[first.number + 1 : second.number]:
                front.feed(self._block(cell))
            if front.broken or front.ended:
                continue
            for _, others, _ in self._near(second, front, second.end - front.pixels):
                if self._stopped():
                    return
                rest = [cut for cut in view.deletions if cut not in (*first.cuts, *second.cuts)]
                other = self.view(tuple(sorted((*rest, *cuts, *others))))
                if other.complete:
                    yield other

    def _near(self, stop: Stop, lzw: Lzw, count: int) -> list[tuple[Lzw, Deletions, int]]:
        """The places in a block that give nearly so many pixels, the nearest first."""
        start = stop.cell.start
        found = []
        pairs = len(stop.cuts) > 1
        for number, (behind, cuts, pixels) in enumerate(
            tries(lzw, self._block(stop.cell), stop.cell.junk, pairs=pairs)
        ):
            miss = abs(len(pixels) - count)
            if miss <= _NEAR:
                here = tuple((start + place, length) for place, length in cuts)
                found.append((miss, number, behind, here))
        found.sort(key=lambda one: one[:2])
        return [(behind, here, miss) for miss, _, behind, here in found[:_MOST_TRIES]]


def settled(
    data: bytes,
    picture: Picture,
    cells: Sequence[Cell],
    deletions: Deletions,
    stopped: Callable[[], bool],
) -> tuple[Deletions, float]:
    """Better places for the junk of a complete picture, and how rough it is then."""
    spans = Spans(data, picture, cells, stopped)
    view = spans.view(deletions)
    if not view.complete:
        return deletions, 0.0
    view = spans.settle(view)
    return view.deletions, view.roughness
