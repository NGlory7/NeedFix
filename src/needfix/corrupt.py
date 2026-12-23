"""Damage a healthy file in a reproducible way, keeping track of every change.

Without the original of a damaged file there is no way to tell whether a repair
is right. Damaging healthy files gives test cases whose answer is known.
"""

import random
from dataclasses import dataclass
from enum import StrEnum

from needfix import messages
from needfix.edits import Edit, EditKind, Evidence
from needfix.errors import NeedFixError
from needfix.files import MAX_INPUT_BYTES

HEADER_BYTES = 10


class JunkStyle(StrEnum):
    RANDOM = "random"
    REPEATED_BYTE = "repeated-byte"
    PATTERN = "pattern"


@dataclass(frozen=True, slots=True)
class CorruptionOptions:
    seed: int
    insertions: int = 10
    min_length: int = 4
    max_length: int = 20
    styles: tuple[JunkStyle, ...] = tuple(JunkStyle)
    damage_header: bool = False


@dataclass(frozen=True, slots=True)
class Insertion:
    """Junk in the damaged file; the offset refers to the damaged file."""

    offset: int
    length: int
    style: JunkStyle


@dataclass(frozen=True, slots=True)
class CorruptionResult:
    """Applying `undo` to `data` gives the original back."""

    data: bytes
    insertions: tuple[Insertion, ...]
    undo: tuple[Edit, ...]

    def truth(self) -> dict[str, object]:
        """What was done to the file, ready to be written as JSON."""
        return {
            "insertions": [
                {"offset": i.offset, "length": i.length, "style": str(i.style)}
                for i in self.insertions
            ],
            "header_changes": [
                {"offset": edit.offset, "original": edit.data.hex()}
                for edit in self.undo
                if edit.kind is EditKind.REPLACE
            ],
        }


def _junk(rng: random.Random, style: JunkStyle, length: int) -> bytes:
    match style:
        case JunkStyle.RANDOM:
            return rng.randbytes(length)
        case JunkStyle.REPEATED_BYTE:
            return rng.randbytes(1) * length
        case JunkStyle.PATTERN:
            unit = rng.randbytes(rng.randint(2, 3))
            return (unit * length)[:length]


def _validate(original: bytes, options: CorruptionOptions) -> None:
    if options.insertions < 0:
        raise NeedFixError(messages.NEGATIVE_COUNT)
    if not 1 <= options.min_length <= options.max_length:
        raise NeedFixError(messages.BAD_LENGTH_RANGE)
    if not options.styles:
        raise NeedFixError(messages.NO_JUNK_STYLE)
    if options.insertions > len(original) + 1:
        raise NeedFixError(messages.TOO_MANY_INSERTIONS)
    if options.insertions * options.max_length > MAX_INPUT_BYTES:
        raise NeedFixError(messages.too_much_junk(MAX_INPUT_BYTES))


def corrupt(original: bytes, options: CorruptionOptions) -> CorruptionResult:
    """Insert junk at random places and optionally overwrite header bytes."""
    _validate(original, options)
    rng = random.Random(options.seed)
    changed: dict[int, int] = {}
    if options.damage_header:
        header = range(min(HEADER_BYTES, len(original)))
        for position in rng.sample(header, min(rng.randint(1, 4), len(header))):
            changed[position] = original[position] ^ rng.randint(1, 255)
    # Different positions keep at least one original byte between two insertions.
    places = set(rng.sample(range(len(original) + 1), options.insertions))

    data = bytearray()
    insertions: list[Insertion] = []
    undo: list[Edit] = []
    copied = 0
    for position in sorted(places | changed.keys()):
        data += original[copied:position]
        copied = position
        if position in places:
            style = rng.choice(options.styles)
            junk = _junk(rng, style, rng.randint(options.min_length, options.max_length))
            insertions.append(Insertion(len(data), len(junk), style))
            undo.append(Edit.delete(len(data), len(junk), style, Evidence.CERTAIN))
            data += junk
        if position in changed:
            before = original[position : position + 1]
            undo.append(Edit.replace(len(data), before, "header", Evidence.CERTAIN))
            data.append(changed[position])
            copied += 1
    data += original[copied:]
    return CorruptionResult(bytes(data), tuple(insertions), tuple(undo))
