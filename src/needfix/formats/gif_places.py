"""Find out where exactly in the blocks of a GIF picture the junk is.

It is known which blocks have too many bytes, and how many. If they are left out at a wrong
place, a few codes are read wrongly. Most often one of them is impossible, so only a few places
remain. The wrong codes also give a wrong number of pixels, so the rows behind them are
shifted and do not fit to the one above. In the end the picture has to have the right size.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import islice

from PIL import Image, ImageChops

from needfix.deletions import Deletions
from needfix.formats.gif import MOST_REST, Picture
from needfix.formats.gif_grid import Cell
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_spans import settled
from needfix.formats.gif_tries import dead, tries, tries_again
from needfix.formats.gif_view import CALM, MOST_ROWS, Scale, brightness, decoded, line, roughness
from needfix.search import never

_ALIKE = 0.02
_MOST_NEW, _LEAST_PATHS = 40_000, 30
_MOST_PICTURES = 30
_MOST_SIDES = 64
"""So many rows show well enough where the sides of the picture are."""
_SIDE = 1.0
_MISS, _LARGEST_MISS = 5.0, 400
"""What each pixel too many or too few costs in the last block with junk."""
_LEADERS = 3
"""Paths with another dictionary mostly allow the same places as the best ones."""
_ROWS_BEHIND = 2
_PIECE = 300.0
"""What a second piece of junk in a block costs."""


@dataclass(frozen=True, slots=True)
class Places:
    """What has to be deleted so that the picture can be read."""

    deletions: Deletions
    complete: bool
    """Whether all pixels are there and the code for the end follows them."""
    unsolved: tuple[Cell, ...]
    """Blocks in which no place fits."""
    finished: bool = True
    roughness: float = 0.0
    """How much the pixels differ from each other, if the picture is complete."""


@dataclass(frozen=True, slots=True)
class Effort:
    """How much is tried before giving up."""

    places: int
    """So many places in one block are followed."""
    groups: int
    """So many dictionaries are followed into the next block with junk."""
    kept: int
    """So many are kept until then. The rows between show which of them are right."""
    paths: int
    """So many choices for all blocks so far are followed for one dictionary."""
    pairs: bool
    """Whether to look for two pieces in every block."""


EFFORTS = (
    Effort(30, 12, 120, 400, False),
    Effort(80, 60, 600, 2000, False),
    Effort(80, 60, 600, 2000, True),
)


@dataclass(frozen=True, slots=True)
class _Path:
    """One choice for all blocks so far."""

    cost: float
    pixels: int
    deletions: Deletions
    tail: bytes
    """The brightness of the last pixels, at least a row if there is one."""
    fresh: int
    """For so many pixels more it has to be looked whether they fit to the row above."""
    spans: tuple[int, ...] = ()
    """How many pixels there were in front of each block with junk but the first one."""


@dataclass(slots=True)
class _Group:
    """Paths that lead to the same dictionary, so they need to be decoded only once."""

    lzw: Lzw
    paths: list[_Path]
    recent: bytes = b""
    """The brightness of the pixels since the last junk, as far as they are looked at."""

    @property
    def cost(self) -> float:
        return min(path.cost for path in self.paths)


class _Search:
    def __init__(
        self,
        data: bytes,
        picture: Picture,
        cells: Sequence[Cell],
        stopped: Callable[[], bool],
        effort: Effort,
    ) -> None:
        self._effort = effort
        self._data, self._picture, self._cells = data, picture, cells
        self._stopped = stopped
        self._light = brightness(picture.palette)
        self._scale = Scale(b"", picture.width)
        self._keep = (MOST_ROWS + 2) * picture.width
        self._wanted: int | None = None
        self._last = False
        """Whether there is no junk behind the blocks that were read."""
        self._sides = 0
        """Whether the sides of the picture stand out, or the opposite."""

    def find(self) -> Places:
        first = Lzw(self._picture.code_size, 1 << 60)
        groups = [_Group(first, [_Path(0.0, 0, (), b"", 0)])]
        unsolved: list[Cell] = []
        for number, cell in enumerate(self._cells):
            if self._stopped():
                return self._result(groups, unsolved, finished=False)
            if not cell.junk:
                groups = self._go_on(groups, self._data[cell.start : cell.start + cell.size])
                continue
            following = self._following(number)
            found = self._choose(groups, cell, following)
            if not found:
                unsolved.append(cell)
                # The rest is moved to its place at least.
                cut = (cell.start + cell.size, cell.junk)
                for group in groups:
                    group.paths = [
                        replace(path, deletions=(*path.deletions, cut)) for path in group.paths
                    ]
                block = self._data[cell.start : cell.start + cell.size]
                found = self._go_on(groups, block, keep_broken=True)
            groups = found
            if all(group.lzw.broken for group in groups):
                break
        return self._result(groups, unsolved, finished=True)

    def _following(self, number: int) -> bytes:
        """The content of the healthy blocks behind this one."""
        parts = []
        for cell in self._cells[number + 1 :][:40]:
            if cell.junk:
                break
            parts.append(self._data[cell.start : cell.start + cell.size])
        return b"".join(parts)

    def _result(self, groups: list[_Group], unsolved: list[Cell], *, finished: bool) -> Places:
        pixels = self._picture.pixels
        paths = [(group.lzw, path) for group in self._aligned(groups) for path in group.paths]
        exact = [
            path
            for lzw, path in paths
            if lzw.ended and lzw.rest <= MOST_REST and path.pixels == pixels and not lzw.broken
        ]
        if not exact:
            best = min((path for _, path in paths), key=lambda path: path.cost)
            return Places(best.deletions, False, tuple(unsolved), finished)
        exact.sort(key=lambda path: path.cost)
        # The same spans give nearly the same picture.
        spans = list({path.spans: path.deletions for path in reversed(exact)}.values())[::-1]
        first = min(spans[:_MOST_PICTURES], key=self._roughness)
        best_one, rough = settled(self._data, self._picture, self._cells, first, self._stopped)
        return Places(best_one, finished and not unsolved, tuple(unsolved), finished, rough)

    def _roughness(self, deletions: Deletions) -> float:
        pixels = decoded(self._data, self._picture, self._cells, deletions)
        return roughness(pixels.translate(self._light), self._picture)

    def _go_on(
        self, groups: list[_Group], block: bytes, *, keep_broken: bool = False
    ) -> list[_Group]:
        """Decode a block without junk for all paths."""
        found: list[_Group] = []
        for group in groups:
            pixels = group.lzw.feed(block)
            if dead(group.lzw) and not keep_broken and len(groups) > 1:
                continue
            light = pixels.translate(self._light)
            paths = self._continued(group.paths, light)
            if paths:
                recent = (group.recent + light)[-_MOST_SIDES * self._picture.width :]
                found.append(_Group(group.lzw, paths, recent))
        return self._merged(found or groups)

    def _aligned(self, groups: list[_Group]) -> list[_Group]:
        """Judge how far the rows since the last junk are shifted.

        Where a row ends and the next one begins, the brightness jumps from the right side of
        the picture to the left one. This place is the same in all rows, so it stands out. If
        both sides look the same, there is nothing at this place instead.
        """
        for group in groups:
            columns = self._jumps(group.recent)
            group.recent = b""
            if not columns:
                continue
            first = group.paths[0]
            if not first.deletions:
                # Nothing is shifted yet, so this shows what the sides look like.
                side, usual = columns[-first.pixels % len(columns)], sum(columns) / len(columns)
                self._sides = 1 if side > 2 * usual else -1 if side < usual / 2 else 0
            elif self._sides:
                group.paths = [
                    replace(
                        path,
                        cost=path.cost - self._sides * columns[-path.pixels % len(columns)],
                    )
                    for path in group.paths
                ]
        return groups

    def _jumps(self, light: bytes) -> list[float]:
        """How much the brightness jumps from one pixel to the next one, summed up for all
        rows. The first number is for the first pixel of a row if the last row is complete."""
        width = self._picture.width
        rows = (len(light) - 1) // width
        if rows < 2:
            return []
        part = light[-rows * width - 1 :]
        steps = ImageChops.difference(line(part[1:]), line(part[:-1])).tobytes()
        usual = sum(steps) / len(steps) + CALM
        jumps = steps.translate(bytes(min(24, round(3 * i / usual)) for i in range(256)))
        image = Image.frombytes("L", (width, rows), jumps).convert("F")
        image = image.resize((width, 1), Image.Resampling.BOX)
        return [_SIDE * rows * value for value in memoryview(image.tobytes()).cast("f")]

    def _continued(self, paths: Iterable[_Path], light: bytes) -> list[_Path]:
        width = self._picture.width
        found = []
        tails: dict[bytes, bytes] = {}
        costs: dict[tuple[bytes, int], float] = {}
        for path in paths:
            pixels = path.pixels + len(light)
            if pixels > self._picture.pixels:
                continue
            cost, fresh = path.cost, path.fresh
            if fresh:
                # The paths differ by a few pixels. What is usual changes slowly.
                key = path.tail, fresh
                if key not in costs:
                    column = path.pixels % width
                    costs[key] = self._scale.cost(light[:fresh], path.tail, column)
                cost += costs[key]
                fresh = max(0, fresh - len(light))
            if path.tail not in tails:
                tails[path.tail] = (path.tail + light)[-self._keep :]
            found.append(_Path(cost, pixels, path.deletions, tails[path.tail], fresh, path.spans))
        return found

    def _merged(self, groups: list[_Group]) -> list[_Group]:
        """After the code for a new dictionary many paths have the same one."""
        if len(groups) < 2:
            return groups
        found: list[_Group] = []
        for group in groups:
            for other in found:
                if other.lzw.goes_on_like(group.lzw):
                    other.paths += group.paths
                    break
            else:
                found.append(group)
        for group in found:
            # Two places can give as many pixels. But if a span between two pieces is shifted,
            # that is only seen when the whole picture is there.
            best: dict[tuple[int, int, bytes, tuple[int, ...]], _Path] = {}
            for path in group.paths:
                key = path.pixels, path.fresh, path.tail, path.spans
                if key not in best or path.cost < best[key].cost:
                    best[key] = path
            group.paths = self._varied(best.values())
        return found

    def _varied(self, paths: Iterable[_Path]) -> list[_Path]:
        """The best paths, but not too many that have led to the same number of pixels."""
        most = self._effort.paths
        if self._last:  # only those with the right number of pixels are of use now
            return sorted(paths, key=lambda path: path.cost)[:most]
        found, counts = [], Counter[int]()
        for path in sorted(paths, key=lambda path: path.cost):
            counts[path.pixels] += 1
            if counts[path.pixels] <= most * _ALIKE:
                found.append(path)
                if len(found) == most:
                    break
        return found

    def _choose(self, groups: list[_Group], cell: Cell, following: bytes) -> list[_Group]:
        """Try all places in a block with junk."""
        found: list[_Group] = []
        groups = sorted(self._aligned(groups), key=lambda group: group.cost)
        groups = groups[: self._effort.groups]
        self._scale = self._scale_at(groups[0], cell, following)
        self._wanted = self._pixels_after(groups[0], cell)
        known: set[Deletions] = set()
        for number, group in enumerate(groups):
            only = known if number >= _LEADERS and known else None
            found += self._places(group, cell, following, only, known, len(groups))
        found.sort(
            key=lambda group: min(path.cost + self._miss(path.pixels) for path in group.paths)
        )
        return self._merged(found[: self._effort.kept])

    def _pixels_after(self, group: _Group, cell: Cell) -> int | None:
        """How many pixels there have to be behind the last block with junk."""
        behind = [other for other in self._cells if other.start > cell.start]
        if any(other.junk for other in behind):
            return None
        self._last = True
        block = self._data[cell.start : cell.start + cell.size + cell.junk]
        for lzw, _, _ in islice(tries(group.lzw, block, cell.junk, pairs=self._effort.pairs), 3):
            count = 0
            for other in behind:
                count += len(lzw.feed(self._data[other.start : other.start + other.size]))
            if lzw.ended and not dead(lzw):
                return self._picture.pixels - count
        return None

    def _miss(self, *pixels: int) -> float:
        """What it costs if the number of pixels does not lead to the size of the picture."""
        if self._wanted is None:
            return 0.0
        return _MISS * min(_LARGEST_MISS, *(abs(count - self._wanted) for count in pixels))

    def _scale_at(self, group: _Group, cell: Cell, following: bytes) -> Scale:
        """Learn from the rows in front of the junk, or else from the ones behind it."""
        width = self._picture.width
        scale = Scale(group.paths[0].tail, width)
        if scale.known:
            return scale
        block = self._data[cell.start : cell.start + cell.size + cell.junk]
        for lzw, _, _ in tries(group.lzw, block, cell.junk, pairs=self._effort.pairs):
            pixels = lzw.feed(following)
            if len(pixels) > 3 * width:
                light = pixels.translate(self._light)
                return Scale(light[: (MOST_ROWS + 2) * width], width)
        return scale

    def _places(
        self,
        group: _Group,
        cell: Cell,
        following: bytes,
        only: set[Deletions] | None,
        known: set[Deletions],
        groups: int,
    ) -> list[_Group]:
        width = self._picture.width
        block = self._data[cell.start : cell.start + cell.size + cell.junk]
        tried = []
        best = group.paths[0]
        before = {path.pixels for path in group.paths}
        ways = (
            tries(group.lzw, block, cell.junk, pairs=self._effort.pairs)
            if only is None
            else tries_again(group.lzw, block, cell.junk, only)
        )
        most = 2 * self._effort.places
        for lzw, cuts, pixels in ways:
            if self._stopped():
                break
            # Go on until the row below the junk is there as well.
            ahead, offset, more = lzw.copy(), 0, [pixels]
            count = 0
            while count < _ROWS_BEHIND * width and offset < len(following):
                more.append(ahead.feed(following[offset : offset + 64]))
                count += len(more[-1])
                offset += 64
                if ahead.broken:
                    break
            if dead(ahead):
                continue
            light = b"".join(more).translate(self._light)
            cost = self._scale.cost(light, best.tail, best.pixels % width)
            cost += _PIECE * (len(cuts) - 1)
            cost += self._miss(*(count + len(pixels) for count in before))
            tried.append((cost, cuts, lzw, pixels.translate(self._light)))
            if len(tried) > 4 * most:  # each of them holds a whole dictionary
                tried = sorted(tried, key=lambda one: one[0])[:most]
        tried.sort(key=lambda one: one[0])
        found = []
        if only is None:
            known.update(cuts for _, cuts, _, _ in tried[:most])
        # The paths are in order, and the same place adds as much to each of them.
        paths_each = max(_LEAST_PATHS, _MOST_NEW // (groups * self._effort.places))
        for _, cuts, lzw, light in tried[: self._effort.places]:
            here = tuple((cell.start + place, length) for place, length in cuts)
            paths = self._continued(
                (
                    replace(
                        path,
                        cost=path.cost + _PIECE * (len(cuts) - 1),
                        deletions=(*path.deletions, *here),
                        spans=(*path.spans, path.pixels) if path.deletions else (),
                        fresh=len(light) + _ROWS_BEHIND * width,
                    )
                    for path in group.paths[:paths_each]
                ),
                light,
            )
            if paths:
                found.append(_Group(lzw, paths))
        return found


def search(
    data: bytes,
    picture: Picture,
    cells: Sequence[Cell],
    stopped: Callable[[], bool] = never,
    effort: Effort = EFFORTS[0],
) -> Places:
    """The places of the junk in these blocks. They are counted from the start of the file."""
    return _Search(data, picture, cells, stopped, effort).find()
