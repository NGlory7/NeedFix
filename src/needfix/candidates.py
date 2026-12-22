"""Hints about where to look first.

A repeat is only a hint. Healthy files contain repeats too, so a repeat is never a
reason to delete anything.
"""

import re
from dataclasses import dataclass

_MAX_UNIT = 4
_MIN_COUNT = 3


@dataclass(frozen=True, slots=True)
class RepeatHint:
    offset: int
    length: int
    unit: bytes


def _pattern(min_length: int) -> re.Pattern[bytes]:
    """Match a unit of 1 to 4 bytes that repeats often enough, shortest unit first."""
    options = []
    for size in range(1, _MAX_UNIT + 1):
        count = max(_MIN_COUNT, -(-min_length // size))
        # A fixed count: an open one stores a step for every repeat of a long run.
        options.append(rb"(%b)\%d{%d}" % (b"." * size, size, count - 1))
    return re.compile(b"|".join(options), re.DOTALL)


def find_repeats(
    data: bytes, start: int = 0, end: int | None = None, min_length: int = 6, limit: int = 20
) -> tuple[RepeatHint, ...]:
    """Find the longest repeats of any bytes between start and end, in file order."""
    end = len(data) if end is None else min(end, len(data))
    pattern = _pattern(min_length)
    hints: list[RepeatHint] = []
    position = start
    while match := pattern.search(data, position, end):
        assert match.lastindex is not None
        unit: bytes = match[match.lastindex]
        position = match.end()
        while position < end and data[position] == data[position - len(unit)]:
            position += 1
        hints.append(RepeatHint(match.start(), position - match.start(), unit))
    longest = sorted(hints, key=lambda hint: hint.length, reverse=True)[:limit]
    return tuple(sorted(longest, key=lambda hint: hint.offset))
