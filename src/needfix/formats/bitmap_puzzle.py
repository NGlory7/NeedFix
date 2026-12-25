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

    def fits(self, deletions: Deletions) -> bool:
        """Whether the picture has exactly the right size with them."""

    def image(self, deletions: Deletions) -> Image.Image: ...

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

    def edits(self, solutions: Sequence[Deletions]) -> tuple[Edit, ...]:
        """Everything that has to be changed in the file."""
        found = [*self.rest]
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
