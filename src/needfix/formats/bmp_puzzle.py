"""Other ways to repair the picture of a BMP file."""

import io
import warnings

from PIL import Image

from needfix.deletions import Deletions, place_after, remove, with_removed
from needfix.formats.base import MAX_PIXELS
from needfix.formats.bitmap_puzzle import MOST_CHOICES, Stopped, in_file, is_banned
from needfix.formats.bmp import MOST_PADDING, Info
from needfix.formats.bmp_rows import Piece, Rows


class BmpPuzzle:
    """The header is repaired already, and only the pixels are left to be put right."""

    def __init__(self, data: bytes, info: Info, start: int, head: bytes) -> None:
        self._data, self._info, self._start = data, info, start
        self._head = head  # as it is after the repair
        self._latest: tuple[Deletions, Rows] | None = None
        """The rows without the fixed deletions, for the next question."""

    @property
    def size(self) -> tuple[int, int]:
        return self._info.width, self._info.height

    @property
    def region(self) -> tuple[int, int]:
        return self._start, len(self._data) - self._start

    @property
    def surplus(self) -> int:
        return max(0, len(self._data) - self._start - self._info.size - self._info.extra)

    def solve(self, fixed: Deletions, banned: Deletions, stopped: Stopped) -> Deletions:
        rows, pieces = self._pieces(fixed, stopped)
        way = rows.best(self._allowed(pieces, fixed, banned))
        return self._whole(way.deletions, fixed)

    def others(
        self,
        deletions: Deletions,
        fixed: Deletions,
        banned: Deletions,
        spot: tuple[int, int],
        stopped: Stopped,
    ) -> list[Deletions]:
        place = self.offset_of(spot, deletions)
        rows, pieces = self._pieces(fixed, stopped)
        here = place_after(place, fixed) - self._start
        ways = rows.ways_at(here, self._allowed(pieces, fixed, banned))
        now = self._gone(place, deletions)
        found = []
        for way in ways:
            whole = self._whole(way, fixed)
            if self._gone(place, whole) != now and whole not in found:
                found.append(whole)
            if len(found) == MOST_CHOICES:
                break
        return found

    def finish(
        self, deletions: Deletions, fixed: Deletions, banned: Deletions, stopped: Stopped
    ) -> Deletions:
        return deletions  # they are always complete

    def trouble(self, deletions: Deletions) -> tuple[int, int] | None:
        return None

    def in_front(self, deletions: Deletions, spot: tuple[int, int]) -> Deletions:
        place = self.offset_of(spot, deletions)
        return tuple(cut for cut in deletions if cut[0] <= place)

    def offset_of(self, spot: tuple[int, int], deletions: Deletions) -> int:
        return with_removed(self._place(*spot) + self._start, deletions)

    @staticmethod
    def _gone(place: int, deletions: Deletions) -> int:
        return sum(length for offset, length in deletions if offset <= place)

    def _pieces(self, fixed: Deletions, stopped: Stopped) -> tuple[Rows, list[Piece]]:
        """All pieces that may be junk besides the fixed ones, as far as the time is enough."""
        if self._latest and self._latest[0] == fixed:
            rows = self._latest[1]
            rows.stopped = stopped
        else:
            here = tuple((offset - self._start, length) for offset, length in fixed)
            rows = Rows(remove(self._data[self._start :], here), self._info, stopped)
            if rows.is_ready:
                self._latest = fixed, rows
        return rows, rows.pieces(careful=False)[0]

    def _allowed(self, pieces: list[Piece], fixed: Deletions, banned: Deletions) -> list[Piece]:
        return [
            piece
            for piece in pieces
            if not is_banned(with_removed(piece.place + self._start, fixed), piece.length, banned)
        ]

    def _whole(self, way: Deletions, fixed: Deletions) -> Deletions:
        """With what is behind the picture, if that is too much."""
        found = in_file(((place + self._start, length) for place, length in way), fixed)
        left = self.surplus - sum(length for _, length in found)
        if left > (0 if found else MOST_PADDING):
            gone = sum(length for _, length in found)
            end = len(self._data) - gone - self._info.extra
            found = in_file([(end - left, left)], found)
        return found

    def fits(self, deletions: Deletions) -> bool:
        left = self.surplus - sum(length for _, length in deletions)
        return left == 0 or (not deletions and 0 <= left <= MOST_PADDING)

    def _place(self, row: int, column: int) -> int:
        """Where a pixel is behind the header if nothing is too much."""
        info = self._info
        line = row if info.top_down else info.height - 1 - row
        return line * info.stride + column * info.depth // 8

    def row_of(self, offset: int, deletions: Deletions) -> int:
        info = self._info
        line = max(0, place_after(offset, deletions) - self._start) // info.stride
        line = min(line, info.height - 1)
        return line if info.top_down else info.height - 1 - line

    def reason(self, offset: int, length: int) -> str:
        behind = offset + length >= len(self._data) - self._info.extra
        return "trailing" if behind else "junk"

    def numbers(self, deletions: Deletions) -> bytes:
        return b""

    def image(self, deletions: Deletions, palette: bytes | None = None) -> Image.Image:
        info = self._info
        pixels = remove(self._data, deletions)[self._start :].ljust(info.size, b"\0")
        data = self._head + pixels
        assert info.width * info.height <= MAX_PIXELS
        with warnings.catch_warnings():  # the size was checked before
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["BMP"]) as image:
                return image.convert("RGB")
