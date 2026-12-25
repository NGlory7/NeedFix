"""All ways to leave junk out of one block of a GIF picture."""

from collections.abc import Iterable, Iterator

from needfix.deletions import Deletions
from needfix.formats.gif import MOST_REST
from needfix.formats.gif_lzw import Lzw

_MOST_PAIRS = 10_000

type Try = tuple[Lzw, Deletions, bytes]
"""How to go on behind a block, what was left out in it, and its pixels."""


def dead(lzw: Lzw) -> bool:
    """Whether this cannot be the data of a picture."""
    return lzw.broken or lzw.rest > MOST_REST


def tries_again(lzw: Lzw, block: bytes, junk: int, known: Iterable[Deletions]) -> Iterator[Try]:
    """Try only what was possible for another dictionary."""
    front, begin, reached = lzw.copy(), b"", 0
    for cuts in sorted(known):
        begin += front.feed(block[reached : cuts[0][0]])
        reached = cuts[0][0]
        if front.broken or front.ended:
            return
        behind, pixels = front.copy(), begin
        for number, (place, length) in enumerate(cuts, 1):
            end = cuts[number][0] if number < len(cuts) else len(block)
            pixels += behind.feed(block[place + length : end])
        if not dead(behind):
            yield behind, cuts, pixels


def tries(lzw: Lzw, block: bytes, junk: int, *, pairs: bool) -> Iterator[Try]:
    """All ways to leave out the junk so that only possible codes remain."""
    front, parts = lzw.copy(), []
    some = False
    unlikely: list[Try] = []
    for place in range(len(block) - junk + 1):
        if place:
            parts.append(front.feed(block[place - 1 : place]))
            if front.broken or front.ended:
                break
            if block[place - 1] == block[place + junk - 1]:
                continue  # the result is the same as for the place before
        behind = front.copy()
        pixels = behind.feed(block[place + junk :])
        if dead(behind):
            continue
        found = behind, ((place, junk),), b"".join(parts) + pixels
        if lzw.regular and not behind.regular:
            unlikely.append(found)
        else:
            some = True
            yield found
    if junk > 1 and (pairs or not some):
        yield from _pairs(lzw, block, junk)
    if not some:
        yield from unlikely


def _pairs(lzw: Lzw, block: bytes, junk: int) -> Iterator[Try]:
    """Two pieces in one block."""
    ranges = _ranges(lzw, block, junk)
    left = _MOST_PAIRS
    for first, places, others in ranges:
        left -= len(places) * len(others)
        if left < 0 and left != _MOST_PAIRS - len(places) * len(others):
            return
        front = lzw.copy()
        begin = front.feed(block[: places.start])
        for place in places:
            if place > places.start:
                begin += front.feed(block[place - 1 : place])
            if front.broken or front.ended:
                break
            middle = front.copy()
            start = max(place + 1, others.start)
            between = middle.feed(block[place + first : start + first])
            for other in range(start, others.stop):
                if other > start:
                    between += middle.feed(block[other + first - 1 : other + first])
                if middle.broken or middle.ended:
                    break
                behind = middle.copy()
                pixels = behind.feed(block[other + junk :])
                if not dead(behind):
                    cuts = (place, first), (other + first, junk - first)
                    yield behind, cuts, begin + between + pixels


def _ranges(lzw: Lzw, block: bytes, junk: int) -> list[tuple[int, range, range]]:
    """Where two pieces in one block can be, for every length of the first one.

    In front of the first piece, between them and behind the second one only possible codes
    may stand. Behind it they begin at the same places whatever the ones before mean.
    """
    begins, front = lzw.possible(block, 0)
    size = len(block) - junk
    last = front.index(False) if False in front else len(front) - 1
    _, back = lzw.possible(block, junk)
    first = max((number for number, right in enumerate(back) if not right), default=-1)
    found = []
    for length in range(1, junk):
        _, middle = lzw.possible(block, length)
        low, high = min(last + 1, first), max(last, first - 1)
        if last < first and not all(middle[last + 1 : first]):
            continue
        if last >= first:
            low, high = first + 1, last
        while 0 < low <= len(middle) and middle[low - 1]:
            low -= 1
        while high + 1 < len(middle) and middle[high + 1]:
            high += 1

        def place(number: int) -> int:
            return begins[min(max(number, 0), len(begins) - 1)] // 8

        places = range(max(0, place(low - 1)), min(size, place(last) + 3) + 1)
        others = range(max(1, place(first)), min(size, place(high + 1) + 3) + 1)
        if places and others:
            found.append((length, places, others))
    found.sort(key=lambda one: len(one[1]) * len(one[2]))
    return found
