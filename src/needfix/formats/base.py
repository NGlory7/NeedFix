"""What every file format has to tell about a file."""

from dataclasses import dataclass
from enum import StrEnum

from needfix.edits import Edit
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


class Outcome(StrEnum):
    """How well a repair went."""

    VERIFIED = "verified"
    """Every checksum of the format is right and the picture opens."""
    OPENS = "opens"
    """The picture opens completely, but no checksum proves that it is right."""
    PARTIAL = "partial"
    """Only a part of the picture opens."""
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RepairResult:
    """The repaired file and the edits that lead to it from the damaged one."""

    outcome: Outcome
    data: bytes
    edits: tuple[Edit, ...]
    unsolved: tuple[Region, ...]
    checks_passed: int
    checks_total: int
