"""What every file format has to tell about a file."""

from dataclasses import dataclass

from needfix.identify import FileType


@dataclass(frozen=True, slots=True)
class Region:
    """A stretch of the file that belongs to one part of the format.

    `surplus` is the number of bytes that should not be there, or None when the
    file does not reveal it.
    """

    label: str
    offset: int
    length: int
    healthy: bool
    surplus: int | None


@dataclass(frozen=True, slots=True)
class Structure:
    """The regions cover the whole file, in order and without gaps.

    `complete` tells whether every part the format requires was found.
    """

    type: FileType
    regions: tuple[Region, ...]
    complete: bool
