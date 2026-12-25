"""Other ways to repair one picture of a GIF file."""

from dataclasses import dataclass, replace
from math import inf

from PIL import Image

from needfix.deletions import Deletions, place_after, remove, with_removed
from needfix.formats.bitmap_puzzle import MOST_CHOICES, Stopped, in_file, is_banned
from needfix.formats.gif import MOST_REST, Picture, chain_end, content
from needfix.formats.gif_grid import Cell, Endings, grids
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_places import go_on, other_places, search
from needfix.formats.gif_spans import Seen, Spans
from needfix.formats.gif_view import in_order, roughness_of_rows, stored_rows

_MOST_SHIFTS = 30
_MOST_BEFORE = 3
"""The picture often goes wrong only behind the next block with junk, or the one after that."""
_STEP = 8
_AIM, _BEHIND = 16, 24
"""In rows: so far in front of a block, the person may still mean it, and so far behind the
place that the person shows, the choices are followed at least."""
_MOST_WAYS = 3


@dataclass(frozen=True, slots=True)
class _Blocks:
    """The picture as it is read without the fixed deletions. Places are counted without them."""

    fixed: Deletions
    data: bytes
    lead: int
    cells: tuple[Cell, ...]

    @property
    def surplus(self) -> int:
        return self.lead + sum(cell.junk for cell in self.cells)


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

    def numbers(self, deletions: Deletions) -> bytes:
        pixels = self._decoded(deletions)[0].ljust(self._picture.pixels, b"\0")
        return in_order(pixels, self._picture)

    def image(self, deletions: Deletions, palette: bytes | None = None) -> Image.Image:
        """What cannot be decoded is transparent."""
        pixels, _ = self._decoded(deletions)
        width, height = self.size
        colours = (palette or self._picture.palette).ljust(768, b"\0")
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
        # Where the picture ends and how much is too much in it is known.
        gone = sum(length for _, length in fixed)
        ways = [way for way in ways if way.end == self._end - gone]
        read = (_Blocks(fixed, data, way.lead, way.cells) for way in ways)
        found = [blocks for blocks in read if blocks.surplus == self._surplus - gone][:_MOST_WAYS]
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
        spans = Spans(blocks.data, self._picture, blocks.cells, stopped)
        view = spans.view(self._cuts_of(blocks, deletions))
        place = self._place(spot)
        not_here = tuple((place_after(offset, fixed), length) for offset, length in banned)
        others = self._other_views(spans, view, place) if view.complete else []
        if not others:
            others = self._other_places(blocks, spans, view, place, not_here, stopped)
        found: list[Deletions] = []
        for other in others:
            whole = self._whole(blocks, other.deletions)
            allowed = not any(is_banned(*cut, banned) for cut in whole)
            if allowed and whole != deletions and whole not in found:
                found.append(whole)
            if len(found) == MOST_CHOICES:
                break
        return found

    def _other_views(self, spans: Spans, view: Seen, place: int) -> list[Seen]:
        """Complete pictures that are shifted differently behind a block."""
        number = max((n for n, stop in enumerate(view.stops) if stop.begin <= place), default=0)
        if number + 1 >= len(view.stops):
            return []
        shifts = [shift for _, shift in spans.shifts(view, number)[:_MOST_SHIFTS]]
        found = [next(spans.shifted(view, number, shift), None) for shift in shifts]
        # Other places without a shift only change a few pixels, so they come last.
        return [other for other in (*found, *spans.shifted(view, number, 0)) if other]

    def _other_places(
        self,
        blocks: _Blocks,
        spans: Spans,
        view: Seen,
        place: int,
        banned: Deletions,
        stopped: Stopped,
    ) -> list[Seen]:
        """Other places in the blocks in front of the spot, the smoothest pictures first."""
        width = self._picture.width
        near = [n for n, stop in enumerate(view.stops) if stop.begin <= place + _AIM * width]
        found: list[tuple[tuple[int, int], Seen]] = []
        for number in reversed(near[-_MOST_BEFORE:]):
            if found and stopped():
                break
            ways = other_places(
                blocks.data,
                self._picture,
                blocks.cells,
                view.deletions,
                number,
                place + _BEHIND * width,
                stopped,
                banned,
            )
            for way in ways:
                if found and stopped():
                    break
                other = spans.view(way)
                shift = other.stops[number + 1].begin if number + 1 < len(other.stops) else 0
                found.append(((number, shift), other))
        if not found:
            return []
        rows, pixels = min(len(other.light) for _, other in found) // width, self._picture.pixels
        ranked = sorted(
            found,
            key=lambda one: roughness_of_rows(one[1].light, self._picture, 0, rows, pixels),
        )
        # Of those that shift the picture by the same number of pixels, only one is worth a look.
        first = {group: other for group, other in reversed(ranked)}
        best = [other for group, other in ranked if first[group] is other]
        return best + [other for group, other in ranked if first[group] is not other]

    # Going on after a choice.

    def _cuts_of(self, blocks: _Blocks, deletions: Deletions) -> Deletions:
        """These deletions without the fixed ones, and as they are counted without them."""
        known = {(self._picture.data, blocks.lead), *blocks.fixed}
        return tuple(
            (place_after(offset, blocks.fixed), length)
            for offset, length in deletions
            if (offset, length) not in known
        )

    def finish(
        self, deletions: Deletions, fixed: Deletions, banned: Deletions, stopped: Stopped
    ) -> Deletions:
        ways = self._read(fixed, stopped)
        if not ways or self.fits(deletions):
            return deletions
        blocks = ways[0]
        cuts = self._cuts_of(blocks, deletions)
        not_here = tuple((place_after(place, fixed), length) for place, length in banned)
        found = go_on(blocks.data, self._picture, blocks.cells, cuts, stopped, not_here)
        return self._whole(blocks, found.deletions)

    def _place(self, spot: tuple[int, int]) -> int:
        """How many pixels are in front of this row and column in the file."""
        return stored_rows(self._picture).index(spot[0]) * self._picture.width + spot[1]

    def trouble(self, deletions: Deletions) -> tuple[int, int] | None:
        pixels, complete = self._decoded(deletions)
        if complete:
            return None
        row, column = divmod(min(len(pixels), self._picture.pixels - 1), self._picture.width)
        return stored_rows(self._picture)[row], column

    def offset_of(self, spot: tuple[int, int], deletions: Deletions) -> int:
        """Precise to a few bytes, because a code stands for several pixels."""
        place, start = self._place(spot), self._picture.data
        here = tuple((offset - start, length) for offset, length in deletions)
        blocks = remove(self._data[start : self._end], here)
        lzw = Lzw(self._picture.code_size, self._picture.pixels)
        at = 0
        while at < len(blocks) and blocks[at]:
            end = at + 1 + blocks[at]
            for first in range(at + 1, end, _STEP):
                lzw.feed(blocks[first : min(end, first + _STEP)])
                if lzw.pixels > place or lzw.broken:
                    return with_removed(start + first, deletions)
            at = end
        return with_removed(start + max(0, min(at, len(blocks)) - 1), deletions)

    def in_front(self, deletions: Deletions, spot: tuple[int, int]) -> Deletions:
        place = self._place(spot)
        return tuple(cut for cut in deletions if len(self._decoded(deletions, cut[0])[0]) <= place)
