"""Other ways to repair one picture of a GIF file."""

from dataclasses import dataclass, replace
from math import inf

from PIL import Image

from needfix.deletions import Deletions, place_after, remove
from needfix.formats.bitmap_puzzle import MOST_CHOICES, Stopped, in_file, is_banned
from needfix.formats.gif import MOST_REST, Picture, chain_end, content
from needfix.formats.gif_grid import Cell, Endings, grids
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_places import search
from needfix.formats.gif_spans import Seen, Spans, Stop
from needfix.formats.gif_tries import tries
from needfix.formats.gif_view import stored_rows

_MOST_SHIFTS = 30
_MOST_TRIES = 200
_MOST_WAYS = 3


@dataclass(frozen=True, slots=True)
class _Blocks:
    """The picture as it is read without the fixed deletions. Places are counted without them."""

    fixed: Deletions
    data: bytes
    lead: int
    cells: tuple[Cell, ...]


def healthy_cells(data: bytes, picture: Picture) -> tuple[Cell, ...]:
    """The blocks of a picture without junk."""
    found, offset = [], picture.data
    while offset < len(data) and data[offset]:
        found.append(Cell(offset + 1, data[offset], 0))
        offset += data[offset] + 1
    return tuple(found)


class GifPuzzle:
    """The blocks of one picture. Everything else in the file is repaired already."""

    def __init__(
        self,
        data: bytes,
        screen: tuple[int, int],
        picture: Picture,
        lead: int,
        cells: tuple[Cell, ...],
    ) -> None:
        self._data, self._screen, self._picture = data, screen, picture
        self._blocks = _Blocks((), data, lead, cells)
        last = cells[-1] if cells else Cell(picture.data, 0, 0)
        self._end = min(len(data), last.start + last.size + last.junk + 1)
        """Behind the zero that ends the blocks."""
        self._surplus = lead + sum(cell.junk for cell in cells)

    @property
    def size(self) -> tuple[int, int]:
        return self._picture.width, self._picture.height

    @property
    def region(self) -> tuple[int, int]:
        return self._picture.data, self._end - 1 - self._picture.data

    @property
    def surplus(self) -> int:
        return self._surplus

    def reason(self, offset: int, length: int) -> str:
        return "junk"

    # What the picture looks like.

    def _decoded(self, deletions: Deletions, end: int | None = None) -> tuple[bytes, bool]:
        """The pixels up to the first error, and whether the picture is complete then."""
        start = self._picture.data
        here = tuple((offset - start, length) for offset, length in deletions)
        blocks = remove(self._data[start : self._end], here)
        if end is not None:
            blocks = blocks[: max(0, place_after(end, deletions) - start)]
        lzw = Lzw(self._picture.code_size, self._picture.pixels)
        pixels = lzw.feed(content(blocks, replace(self._picture, data=0)))
        closed = chain_end(blocks, 0) == len(blocks)
        return pixels, closed and lzw.complete and lzw.ended and lzw.rest <= MOST_REST

    def fits(self, deletions: Deletions) -> bool:
        return self._decoded(deletions)[1]

    def image(self, deletions: Deletions) -> Image.Image:
        """What cannot be decoded is transparent."""
        pixels, _ = self._decoded(deletions)
        width, height = self.size
        colours = self._picture.palette.ljust(768, b"\0")
        image = Image.new("RGBA", (width, height))
        for number, row in enumerate(stored_rows(self._picture)):
            line = pixels[number * width : (number + 1) * width]
            if not line:
                break
            part = Image.frombytes("P", (len(line), 1), line)
            part.putpalette(colours[:768])
            image.paste(part.convert("RGBA"), (0, row))
        return image

    def row_of(self, offset: int, deletions: Deletions) -> int:
        count = len(self._decoded(deletions, offset)[0])
        rows = stored_rows(self._picture)
        return rows[min(count // self._picture.width, len(rows) - 1)]

    # What else could be deleted.

    def _read(self, fixed: Deletions, stopped: Stopped) -> list[_Blocks]:
        """The likely ways to read the blocks without the fixed deletions."""
        if fixed == self._blocks.fixed:
            return [self._blocks]
        data = remove(self._data, fixed)
        ways = grids(data, self._picture.data, Endings(data, self._screen), stopped)
        found = [_Blocks(fixed, data, way.lead, way.cells) for way in ways[:_MOST_WAYS]]
        if found and not stopped():
            self._blocks = found[0]
        return found

    def _whole(self, blocks: _Blocks, cuts: Deletions) -> Deletions:
        lead = ((self._picture.data, blocks.lead),) if blocks.lead else ()
        return in_file((*lead, *cuts), blocks.fixed)

    def solve(self, fixed: Deletions, banned: Deletions, stopped: Stopped) -> Deletions:
        best = fixed
        fewest = inf
        for blocks in self._read(fixed, stopped):
            not_here = tuple((place_after(place, fixed), length) for place, length in banned)
            found = search(blocks.data, self._picture, blocks.cells, stopped, not_here)
            whole = self._whole(blocks, found.deletions)
            if found.complete:
                return whole
            if len(found.unsolved) < fewest:
                best, fewest = whole, len(found.unsolved)
            if stopped():
                return best
        return best

    def others(
        self,
        deletions: Deletions,
        fixed: Deletions,
        banned: Deletions,
        spot: tuple[int, int],
        stopped: Stopped,
    ) -> list[Deletions]:
        ways = self._read(fixed, stopped)
        if not ways:
            return []
        blocks = ways[0]
        known = {(self._picture.data, blocks.lead), *fixed}
        cuts = tuple(
            (place_after(offset, fixed), length)
            for offset, length in deletions
            if (offset, length) not in known
        )
        spans = Spans(blocks.data, self._picture, blocks.cells, stopped)
        view = spans.view(cuts)
        place = stored_rows(self._picture).index(spot[0]) * self._picture.width + spot[1]
        found: list[Deletions] = []
        for other in self._other_views(spans, view, place, stopped):
            whole = self._whole(blocks, other.deletions)
            allowed = not any(is_banned(*cut, banned) for cut in whole)
            if allowed and whole != deletions and whole not in found:
                found.append(whole)
            if len(found) == MOST_CHOICES:
                break
        return found

    def _other_views(self, spans: Spans, view: Seen, place: int, stopped: Stopped) -> list[Seen]:
        before = [n for n, stop in enumerate(view.stops) if stop.begin <= place]
        if not view.stops:
            return []
        number = before[-1] if before else 0
        if view.complete and number + 1 < len(view.stops):
            shifts = [shift for _, shift in spans.shifts(view, number)[:_MOST_SHIFTS]]
            found = [next(spans.shifted(view, number, shift), None) for shift in shifts]
            # Other places without a shift only change a few pixels, so they come last.
            return [other for other in (*found, *spans.shifted(view, number, 0)) if other]
        return self._other_places(spans, view, view.stops[number], stopped)

    def _other_places(self, spans: Spans, view: Seen, stop: Stop, stopped: Stopped) -> list[Seen]:
        """All places in one block, those that lead farthest and to the smoothest picture first."""
        rest = tuple(cut for cut in view.deletions if cut not in stop.cuts)
        cell = stop.cell
        block = self._blocks.data[cell.start : cell.start + cell.size + cell.junk]
        found = []
        for number, (_, cuts, _) in enumerate(tries(stop.lzw, block, cell.junk, pairs=True)):
            if number == _MOST_TRIES or stopped():
                break
            here = tuple((cell.start + place, length) for place, length in cuts)
            if here != stop.cuts:
                found.append(spans.view(tuple(sorted((*rest, *here)))))
        pixels = self._picture.pixels
        found.sort(key=lambda other: (-other.complete, pixels - len(other.light), other.roughness))
        return found
