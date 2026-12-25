"""Find out where exactly in the blocks of a GIF picture the junk is.

It is known which blocks have too many bytes, and how many. If they are left out at a wrong
place, a few codes are read wrongly. Most often one of them is impossible, so only a few places
remain. The wrong codes also give a few pixels too many or too few, and everything behind them
is shifted. That shows at the row above, at the sides of the picture, and between the passes of
an interlaced one. So the blocks are gone through from the first one to the last, and those
places are kept with which the picture is smoothest up to the next junk.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from PIL import ImageChops

from needfix.deletions import Deletions
from needfix.formats.bitmap_puzzle import is_banned
from needfix.formats.gif import MOST_REST, Picture
from needfix.formats.gif_grid import Cell
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_tries import Try, dead, tries, tries_again
from needfix.formats.gif_view import brightness, line, roughness_of_rows
from needfix.search import never

_BEAM = 12
"""So many ways are followed."""
_FIRST = 36
"""So many places are looked at closely, after a first look at all of them."""
_SOON = 512
"""How many bytes behind the block are read for the first look."""
_LEADERS = 3
"""If a block may hold two pieces, only the best ways try all pairs of places."""
_ROWS_BEFORE = 80
"""The ways may differ in the last places that were chosen, so these rows count as well."""
_WINDOW = 400_000
"""So many pixels are compared at most. In a large picture that is enough to see a shift."""
_NOISE, _LEAST_NOISE = 2.0, 4.0
"""Pixels from wrong codes differ so much more from each other than the ones around them."""


@dataclass(frozen=True, slots=True)
class Places:
    """What has to be deleted so that the picture can be read."""

    deletions: Deletions
    complete: bool
    """Whether all pixels are there and the code for the end follows them."""
    unsolved: tuple[Cell, ...]
    """Blocks in which no place fits, and those behind them."""
    finished: bool = True
    roughness: float = 0.0
    """How much the pixels differ from each other, if the picture is complete."""


@dataclass(frozen=True, slots=True)
class _Path:
    """One choice for all blocks so far."""

    lzw: Lzw
    light: bytes
    """The brightness of the pixels, without the first ones if they do not matter any more."""
    deletions: Deletions = ()


@dataclass(frozen=True, slots=True)
class _Step:
    """One way to go on with a path."""

    path: _Path
    lzw: Lzw
    cuts: Deletions
    light: bytes
    """Of the new pixels."""


class _Walk:
    def __init__(
        self,
        data: bytes,
        picture: Picture,
        cells: Sequence[Cell],
        banned: Deletions,
        stopped: Callable[[], bool],
    ) -> None:
        self._data, self._picture, self._cells = data, picture, cells
        self._banned, self._stopped = banned, stopped
        self._light = brightness(picture.palette)
        # The rows of the earlier passes are next to those of the later ones.
        self._whole = picture.interlaced and picture.pixels <= _WINDOW

    def go(self) -> Places:
        numbers = [number for number, cell in enumerate(self._cells) if cell.junk]
        start = _Path(Lzw(self._picture.code_size, 1 << 60), b"")
        paths = [self._read(start, 0, numbers[0] if numbers else len(self._cells))]
        for number, following in zip(numbers, [*numbers, len(self._cells)][1:], strict=True):
            found = self._choose(paths, number, following)
            if self._stopped() or not found:
                return self._given_up(paths[0], number)
            paths = found
        best = paths[0]
        if not self._is_complete(best.lzw):
            return Places(best.deletions, False, ())
        rough = 0.0 if self._stopped() else self._roughness(best)
        return Places(best.deletions, True, (), True, rough)

    def _given_up(self, path: _Path, number: int) -> Places:
        """The rest can only be moved to its place."""
        left = tuple(cell for cell in self._cells[number:] if cell.junk)
        cuts = tuple((cell.start + cell.size, cell.junk) for cell in left)
        return Places((*path.deletions, *cuts), False, left, not self._stopped())

    def _roughness(self, path: _Path) -> float:
        lzw = Lzw(self._picture.code_size, self._picture.pixels)
        parts = [lzw.feed(self._content(cell, path.deletions)) for cell in self._cells]
        light = b"".join(parts).translate(self._light)
        return roughness_of_rows(light, self._picture, 0, self._picture.height, _WINDOW)

    def _content(self, cell: Cell, deletions: Deletions) -> bytes:
        end, place, parts = cell.start + cell.size + cell.junk, cell.start, []
        for offset, length in deletions:
            if cell.start <= offset < end:
                parts.append(self._data[place:offset])
                place = offset + length
        return b"".join((*parts, self._data[place:end]))

    def _is_complete(self, lzw: Lzw) -> bool:
        return lzw.pixels == self._picture.pixels and lzw.ended and lzw.rest <= MOST_REST

    def _read(self, path: _Path, first: int, last: int) -> _Path:
        """Go through healthy blocks."""
        content = b"".join(self._content(cell, ()) for cell in self._cells[first:last])
        light = path.lzw.feed(content).translate(self._light)
        return replace(path, light=self._shortened(path.light + light))

    def _shortened(self, light: bytes) -> bytes:
        """Without the rows that are not compared any more."""
        width = self._picture.width
        rows = 0 if self._whole else len(light) // width - _ROWS_BEFORE
        return light[max(0, rows) * width :]

    def _choose(self, paths: list[_Path], number: int, following: int) -> list[_Path]:
        """Leave out the junk in one block at every place, and keep the smoothest pictures."""
        cell = self._cells[number]
        block = self._content(cell, ())
        content = b"".join(
            self._content(other, ()) for other in self._cells[number + 1 : following]
        )
        soon, later = content[:_SOON], content[_SOON:]
        last = following == len(self._cells)

        def best_of(some: Iterable[_Step]) -> list[_Step]:
            read = []
            for step in self._smoothest(list(some), _FIRST):
                light = step.light + step.lzw.feed(later).translate(self._light)
                if not dead(step.lzw) and (not last or self._is_complete(step.lzw)):
                    read.append(replace(step, light=light))
            return self._smoothest(read, _BEAM)

        def steps(path: _Path, ways: Iterable[Try]) -> list[_Step]:
            return self._steps(path, ways, cell, soon)

        found = best_of(
            step
            for path in paths
            for step in steps(path, tries(path.lzw, block, cell.junk, pairs=False))
        )
        if cell.junk > 1 and (not found or self._is_noisy(found[0], cell)):
            some = best_of(
                step
                for path in paths[:_LEADERS]
                for step in steps(path, tries(path.lzw, block, cell.junk, pairs=True))
            )
            # The other ways differ by a few codes only, so they allow the same places.
            known = {
                tuple((place - cell.start, length) for place, length in step.cuts) for step in some
            }
            more = best_of(
                step
                for path in paths[_LEADERS:]
                for step in steps(path, tries_again(path.lzw, block, cell.junk, known))
            )
            found = self._smoothest([*found, *some, *more], _BEAM)
        return [
            _Path(
                step.lzw,
                self._shortened(step.path.light + step.light),
                (*step.path.deletions, *step.cuts),
            )
            for step in found
        ]

    def _steps(self, path: _Path, ways: Iterable[Try], cell: Cell, soon: bytes) -> list[_Step]:
        """All places that allow the first codes behind the junk."""
        found = []
        for lzw, cuts, pixels in ways:
            if self._stopped():
                break
            here = tuple((cell.start + place, length) for place, length in cuts)
            if any(is_banned(*cut, self._banned) for cut in here):
                continue
            pixels += lzw.feed(soon)
            if not dead(lzw):
                found.append(_Step(path, lzw, here, pixels.translate(self._light)))
        return found

    def _smoothest(self, steps: list[_Step], count: int) -> list[_Step]:
        """The best ones. All of them are compared up to the same row."""
        width = self._picture.width
        if len(steps) < 2:
            return steps
        rows = min(len(step.path.light) + len(step.light) for step in steps) // width
        if self._whole:
            rows = min(rows, self._picture.height)
        ranked = []
        for order, step in enumerate(steps):
            if self._stopped():
                return []
            light = step.path.light + step.light
            picture = self._picture if self._whole else replace(self._picture, interlaced=False)
            ranked.append((roughness_of_rows(light, picture, 0, rows, _WINDOW), order))
        ranked.sort()
        return [steps[order] for _, order in ranked[:count]]

    def _is_noisy(self, step: _Step, cell: Cell) -> bool:
        """Whether the pixels of the block look like wrong codes. Then it may hold two pieces."""
        size = len(step.path.lzw.copy().feed(self._content(cell, step.cuts)))
        around = step.path.light[-size:] + step.light[size : 2 * size]
        if size < 2 or len(around) < 2:
            return False
        here, there = (
            sum(ImageChops.difference(line(part[1:]), line(part[:-1])).tobytes()) / len(part)
            for part in (step.light[:size], around)
        )
        return here > _NOISE * there + _LEAST_NOISE


def search(
    data: bytes,
    picture: Picture,
    cells: Sequence[Cell],
    stopped: Callable[[], bool] = never,
    banned: Deletions = (),
) -> Places:
    """The places of the junk in these blocks. They are counted from the start of the file, and
    the banned ones are not used."""
    return _Walk(data, picture, cells, banned, stopped).go()
