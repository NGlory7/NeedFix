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
class _Stop:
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
class _View:
    """The picture that these deletions give."""

    deletions: Deletions
    light: bytes
    roughness: float
    stops: tuple[_Stop, ...]


class _Spans:
    def __init__(
        self, data: bytes, picture: Picture, cells: Sequence[Cell], stopped: Callable[[], bool]
    ) -> None:
        self._data, self._picture, self._cells = data, picture, cells
        self._stopped = stopped
        self._light = brightness(picture.palette)

    def _block(self, cell: Cell) -> bytes:
        return self._data[cell.start : cell.start + cell.size + cell.junk]

    def view(self, deletions: Deletions) -> _View | None:
        """Decode the picture, or return None if it is not complete."""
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
            stops.append(_Stop(cell, number, before, begin, lzw.pixels, cuts))
        if not (lzw.complete and lzw.ended and lzw.rest <= MOST_REST):
            return None
        light = b"".join(parts).translate(self._light)
        return _View(deletions, light, roughness(light, self._picture), tuple(stops))

    def settle(self, view: _View) -> _View:
        """Go on as long as another shift makes the picture smoother."""
        while not self._stopped():
            for _, number, shift in sorted(self._better_shifts(view)):
                other = self._shifted(view, number, shift)
                if other:
                    view = other
                    break
                if self._stopped():
                    return view
            else:
                break
        return view

    def _better_shifts(self, view: _View) -> Iterator[tuple[float, int, int]]:
        """For each span, how smooth the picture would be if it was shifted."""
        light = view.light
        for number, (stop, following) in enumerate(zip(view.stops, view.stops[1:], strict=False)):
            begin, end = stop.end, following.begin
            if end - begin < _FARTHEST:
                continue
            span = light[begin:end]
            found = []
            for shift in range(-_FARTHEST, _FARTHEST + 1):
                if self._stopped():
                    return
                if not shift or begin + shift < 0 or end + shift > len(light):
                    continue
                if shift > 0:
                    moved = light[:begin] + light[begin : begin + shift] + span
                    moved += light[end + shift :]
                else:
                    moved = light[: begin + shift] + span + light[end + shift :]
                found.append((roughness(moved, self._picture), number, shift))
            for one in sorted(found)[:2]:
                if one[0] < view.roughness * _CLEARLY:
                    yield one

    def _shifted(self, view: _View, number: int, shift: int) -> _View | None:
        """Look for places that shift this span like that, but nothing behind it."""
        first, second = view.stops[number], view.stops[number + 1]
        wanted = first.end + shift
        for lzw, cuts, _ in self._near(first, first.lzw, wanted - first.begin):
            front = lzw.copy()
            for cell in self._cells[first.number + 1 : second.number]:
                front.feed(self._block(cell))
            if front.broken or front.ended:
                continue
            for _, others, _ in self._near(second, front, second.end - front.pixels):
                if self._stopped():
                    return None
                rest = [cut for cut in view.deletions if cut not in (*first.cuts, *second.cuts)]
                other = self.view(tuple(sorted((*rest, *cuts, *others))))
                if other and other.roughness < view.roughness * _CLEARLY:
                    return other
        return None

    def _near(self, stop: _Stop, lzw: Lzw, count: int) -> list[tuple[Lzw, Deletions, int]]:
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
    spans = _Spans(data, picture, cells, stopped)
    view = spans.view(deletions)
    if view is None:
        return deletions, 0.0
    view = spans.settle(view)
    return view.deletions, view.roughness
