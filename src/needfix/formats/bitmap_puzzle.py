"""What the repair screen has to know about a picture in which bytes can be counted.

In a BMP and in a GIF file the number of bytes too many is known, and the repair always finds
a place for all of them. If a part of the picture is shifted nevertheless, two pieces of junk
next to each other make up for one another. So the person does not choose single deletions
but how far a part of the picture is shifted, and with that a whole set of them.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from needfix.deletions import Deletions, joined, with_removed
from needfix.edits import Edit, Evidence
from needfix.formats.gif_colours import Colours

MOST_CHOICES = 12
_SAME_PLACE = 2
"""So close to each other, deletions of the same length are the same for a person."""

type Stopped = Callable[[], bool]


class Puzzle(Protocol):
    """All deletions are counted in the damaged file."""

    @property
    def size(self) -> tuple[int, int]:
        """Width and height of the picture."""

    @property
    def region(self) -> tuple[int, int]:
        """Where bytes can be deleted by hand: the offset and the length."""

    @property
    def surplus(self) -> int:
        """How many bytes too many are in the region."""

    def solve(self, fixed: Deletions, banned: Deletions, stopped: Stopped) -> Deletions:
        """The best deletions among those that hold the fixed ones and none of the banned."""

    def others(
        self,
        deletions: Deletions,
        fixed: Deletions,
        banned: Deletions,
        spot: tuple[int, int],
        stopped: Stopped,
    ) -> list[Deletions]:
        """Ways to shift the picture differently at a row and a column, the best one first."""

    def finish(
        self, deletions: Deletions, fixed: Deletions, banned: Deletions, stopped: Stopped
    ) -> Deletions:
        """Keep a solution as far as it can be right, and find the rest of it again."""

    def trouble(self, deletions: Deletions) -> tuple[int, int] | None:
        """The row and the column from which on this solution cannot be right."""

    def in_front(self, deletions: Deletions, spot: tuple[int, int]) -> Deletions:
        """Those on which the picture in front of a place depends."""

    def offset_of(self, spot: tuple[int, int], deletions: Deletions) -> int:
        """The byte of the file from which a pixel comes."""

    def fits(self, deletions: Deletions) -> bool:
        """Whether the picture has exactly the right size with them."""

    def image(self, deletions: Deletions, palette: bytes | None = None) -> Image.Image:
        """What the picture looks like, perhaps with other colours than those in the file."""

    def numbers(self, deletions: Deletions) -> bytes:
        """The numbers of the colours of all pixels, if the picture has any."""

    def row_of(self, offset: int, deletions: Deletions) -> int:
        """The row of the picture that a byte of the file belongs to."""

    def reason(self, offset: int, length: int) -> str:
        """Why these bytes are deleted, as the report says it."""


@dataclass(frozen=True, slots=True)
class Document:
    """A file with one or more pictures, and what can still be decided differently in it."""

    data: bytes
    rest: tuple[Edit, ...]
    """All edits outside of the pictures."""
    pages: tuple[Puzzle, ...]
    solutions: tuple[Deletions, ...]
    """What the engine has deleted in every picture."""
    colours: tuple[Colours, ...] = ()
    """Where there is junk among the colours, and this is all that is known about its place."""

    @property
    def places(self) -> tuple[int, ...]:
        """Where the engine has found the junk among the colours."""
        return tuple(colours.place for colours in self.colours)

    def palette(self, page: int, places: Sequence[int]) -> bytes | None:
        """The colours of a picture, if there was junk among them."""
        for colours, place in zip(self.colours, places, strict=True):
            if page in colours.pages:
                return colours.palette(place)
        return None

    def other_places(
        self, page: int, places: Sequence[int], deletions: Deletions, spot: tuple[int, int]
    ) -> list[tuple[int, ...]]:
        """Where else the junk among the colours of a picture can be, if the colour at this row
        and column looks wrong. The most likely place comes first."""
        for number, colours in enumerate(self.colours):
            if page in colours.pages:
                width = self.pages[page].size[0]
                pixels = self.pages[page].numbers(deletions)
                wrong = pixels[spot[0] * width + spot[1]]
                others = colours.others(places[number], pixels, width, wrong)
                return [(*places[:number], place, *places[number + 1 :]) for place in others]
        return []

    def edits(self, solutions: Sequence[Deletions], places: Sequence[int] = ()) -> tuple[Edit, ...]:
        """Everything that has to be changed in the file."""
        found = [*self.rest]
        for colours, place in zip(self.colours, places or self.places, strict=True):
            offset = colours.begin + place
            found.append(Edit.delete(offset, colours.length, "junk", Evidence.PROBABLE))
        for page, deletions in zip(self.pages, solutions, strict=True):
            found += [
                Edit.delete(offset, length, page.reason(offset, length), Evidence.PROBABLE)
                for offset, length in deletions
            ]
        return tuple(sorted(found, key=lambda edit: (edit.offset, edit.length)))


def in_file(cuts: Iterable[tuple[int, int]], fixed: Deletions) -> Deletions:
    """Deletions that are counted without the fixed ones, together with these."""
    found = fixed
    for offset, length in cuts:
        first, last = (with_removed(place, fixed) for place in (offset, offset + length - 1))
        found = joined(found, first, last + 1 - first)
    return found


def is_banned(offset: int, length: int, banned: Deletions) -> bool:
    return any(size == length and abs(place - offset) <= _SAME_PLACE for place, size in banned)
