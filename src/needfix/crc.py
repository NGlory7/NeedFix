"""Find inserted bytes with nothing but the CRC-32 of the original data.

A CRC-32 is linear: every byte contributes to it on its own. Moving a byte one
place multiplies its contribution by a constant, so the effect of cutting bytes
out can be calculated without running the CRC over the data again.
"""

import sys
import time
import zlib
from array import array
from collections.abc import Callable, Iterable, Iterator, Sequence, Set
from functools import cache
from itertools import accumulate
from operator import add, xor

type Deletions = tuple[tuple[int, int], ...]
"""Offset and length of each stretch to delete, in ascending order."""

type Window = tuple[int, int]
"""The first and the last allowed offset."""

_ONES = 0xFFFFFFFF
_POLYNOMIAL = 0xEDB88320
_BLOCK = 1024
_MAX_FOR_TWO = 8 * 1024 * 1024
"""Above this size the search for two pieces needs too much memory."""


def _make_table() -> list[int]:
    table = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (_POLYNOMIAL if value & 1 else 0)
        table.append(value)
    return table


_TABLE = _make_table()
_INVERSE = [0] * 256
for _index, _value in enumerate(_TABLE):
    _INVERSE[_value >> 24] = _index


def _up(state: int) -> int:
    """The state after one zero byte."""
    return state >> 8 ^ _TABLE[state & 255]


def _down(state: int) -> int:
    """The state before one zero byte."""
    index = _INVERSE[state >> 24]
    return (state ^ _TABLE[index]) << 8 & _ONES | index


def accidental_fits(size: int, surplus: int, pieces: int) -> float:
    """How many wrong solutions to expect that have the right CRC nevertheless."""
    ways = (1.0, size + 1.0, size * size / 2 * max(1, surplus - 1))
    return ways[min(pieces, 2)] / 2**32


def remove(data: bytes, deletions: Deletions) -> bytes:
    """Return the data without the given stretches."""
    parts = []
    position = 0
    for offset, length in deletions:
        parts.append(data[position:offset])
        position = offset + length
    parts.append(data[position:])
    return b"".join(parts)


def combine(deletions: Deletions, more: Deletions) -> Deletions:
    """Join deletions with further ones that count from what the first ones leave."""
    kept: list[tuple[int, int | None]] = []
    position = 0
    for offset, length in deletions:
        kept.append((position, offset))
        position = offset + length
    kept.append((position, None))
    result: list[tuple[int, int]] = list(deletions)
    for offset, length in more:
        left = length
        for start, end in kept:
            size = None if end is None else end - start
            if size is not None and offset >= size:
                offset -= size
                continue
            part = left if size is None else min(left, size - offset)
            if part:
                result.append((start + offset, part))
            left -= part
            offset = 0
            if not left:
                break
    joined: list[tuple[int, int]] = []
    for offset, length in sorted(result):
        if joined and sum(joined[-1]) >= offset:
            joined[-1] = joined[-1][0], joined[-1][1] + length
        else:
            joined.append((offset, length))
    return tuple(joined)


def _is_leftmost(data: bytes, offset: int, length: int, low: int = 0) -> bool:
    """Whether the cut one place earlier, if allowed, would give a different result."""
    return offset <= low or data[offset - 1] != data[offset + length - 1]


def _one_piece(data: bytes, surplus: int, start: int, end: int, window: Window) -> list[Deletions]:
    """Run the CRC forwards and backwards; the junk is where both meet."""
    backwards = array("I", [end])
    state = end
    for value in reversed(data[surplus:]):
        state = _down(state) ^ value
        backwards.append(state)
    backwards.reverse()  # now item i is the state needed in front of data[surplus + i:]

    found: list[Deletions] = []
    state = start
    low, high = window
    for offset, needed in enumerate(backwards[: high + 1]):
        if state == needed and offset >= low and _is_leftmost(data, offset, surplus, low):
            found.append(((offset, surplus),))
        if offset + surplus < len(data):
            state = _up(state ^ data[offset])
    return found


def _byte_tables(step: Callable[[int], int], count: int) -> list[list[int]]:
    """Apply a step `count` times to any state with one table lookup for each of its bytes."""
    moved = [1 << bit for bit in range(32)]
    for _ in range(count):
        moved = [step(state) for state in moved]
    tables = []
    for byte in range(4):
        table = [0]
        for bit in range(8):
            table += [state ^ moved[8 * byte + bit] for state in table]
        tables.append(table)
    return tables


@cache
def _power(exponent: int, backwards: bool) -> list[list[int]]:
    """The tables for 2 ** exponent steps up, or down."""
    if exponent == 0:
        return _byte_tables(_down if backwards else _up, 1)
    half = _power(exponent - 1, backwards)
    return [list(_apply(half, table)) for table in half]


def shift(difference: int, count: int) -> int:
    """How a difference between two CRCs looks after `count` more equal bytes.

    A negative count goes back to the difference before that many bytes.
    """
    exponent, left = 0, abs(count)
    while left:
        if left & 1:
            (difference,) = _apply(_power(exponent, count < 0), [difference])
        exponent += 1
        left >>= 1
    return difference


def _apply(tables: list[list[int]], states: Iterable[int]) -> array[int]:
    a, b, c, d = tables
    return array(
        "I", [a[s & 255] ^ b[s >> 8 & 255] ^ c[s >> 16 & 255] ^ d[s >> 24] for s in states]
    )


@cache
def _block_table() -> array[int]:
    """Item 256 * i + v is what the byte v at offset i of a block adds to the CRC."""
    table = array("I", range(256))
    row = list(range(256))
    for _ in range(_BLOCK - 1):
        row = [_down(state) for state in row]
        table.extend(row)
    return table


def _contributions(data: bytes) -> array[int]:
    """Item i is what data[:i] adds to the CRC, measured from the start of the data."""
    table = _block_table()
    rows = range(0, 256 * _BLOCK, 256)
    one_block = _byte_tables(_down, _BLOCK)
    back = _byte_tables(_down, 0)  # from the start of the block to the start of the data
    sums = array("I", [0])
    for start in range(0, len(data), _BLOCK):
        added = map(table.__getitem__, map(add, rows, data[start : start + _BLOCK]))
        total = sums[-1]
        sums.extend(total ^ state for state in _apply(back, accumulate(added, xor)))
        back = [list(_apply(one_block, part)) for part in back]
    return sums


# The states of all places are kept as four planes, one for each byte of the state.
# Whole planes can be looked up and combined much faster than single numbers.
type _Planes = tuple[bytes, bytes, bytes, bytes]
_PLANE_TABLES = [bytes(value >> shift & 255 for value in _TABLE) for shift in (0, 8, 16, 24)]


def _to_planes(states: array[int]) -> _Planes:
    if sys.byteorder == "big":
        states = states[:]
        states.byteswap()
    raw = states.tobytes()
    return raw[0::4], raw[1::4], raw[2::4], raw[3::4]


def _from_planes(planes: _Planes) -> array[int]:
    raw = bytearray(4 * len(planes[0]))
    for index, plane in enumerate(planes):
        raw[index::4] = plane
    states = array("I", bytes(raw))
    if sys.byteorder == "big":
        states.byteswap()
    return states


def _combine(one: bytes, other: bytes) -> bytes:
    """Exclusive or of two planes, as far as both reach."""
    length = min(len(one), len(other))
    mixed = int.from_bytes(one[:length], "little") ^ int.from_bytes(other[:length], "little")
    return mixed.to_bytes(length, "little")


def _up_all(planes: _Planes) -> _Planes:
    """`_up` for every place at once."""
    lowest, *higher = planes
    looked_up = [lowest.translate(table) for table in _PLANE_TABLES]
    a, b, c = (_combine(plane, new) for plane, new in zip(higher, looked_up, strict=False))
    return a, b, c, looked_up[3]


def _two_pieces(
    data: bytes,
    surplus: int,
    starts: Sequence[int],
    end: int,
    windows: Sequence[Window],
    deadline: float | None,
) -> Iterator[tuple[int, Deletions]]:
    """Split the CRC into one part for each cut and look for parts that match.

    Each result comes with the start that it belongs to.
    """
    plain = _contributions(data)
    both = _apply(_byte_tables(_up, surplus), plain)
    goal = shift(end, surplus - len(data)) ^ both[-1]
    after = _to_planes(both)

    for low, high in windows:
        before = [state ^ goal for state in plain[low : high + 1]]
        middle = _to_planes(plain)
        for first in range(1, surplus):
            if deadline is not None and time.monotonic() > deadline:
                return
            second = surplus - first
            middle = _up_all(middle)
            # What is known after cutting `first` bytes at a, and before cutting the
            # rest at b.
            near = slice(low + first, high + first + 1)
            left = list(
                map(
                    xor,
                    before,
                    _from_planes(
                        (middle[0][near], middle[1][near], middle[2][near], middle[3][near])
                    ),
                )
            )
            # Another start changes what is known on the left side in the same way everywhere.
            wanted = {state ^ start for start in starts for state in left}
            a, b, c, d = (_combine(m, x[second:]) for m, x in zip(middle, after, strict=True))
            states = _from_planes((a, b, c, d))
            if wanted.isdisjoint(states):
                continue
            hits = [(place, state) for place, state in enumerate(states) if state in wanted]
            common = {state ^ start for _, state in hits for start in starts}
            cuts: dict[int, list[int]] = {}
            for place, state in enumerate(left, low):
                if state in common and _is_leftmost(data, place, first, low):
                    cuts.setdefault(state, []).append(place)
            for place, state in hits:
                if not _is_leftmost(data, place, second):
                    continue
                for start in starts:
                    for earlier in cuts.get(state ^ start, ()):
                        if earlier + first >= place:
                            break
                        yield start, ((earlier, first), (place, second))


def find_end(data: bytes, prefix_crc: int) -> int | None:
    """The first place where the next four bytes are the CRC of everything before them."""
    state = prefix_crc ^ _ONES
    for end in range(len(data) - 3):
        if state ^ _ONES == int.from_bytes(data[end : end + 4]):
            return end
        state = _up(state ^ data[end])
    return None


class LastDeletion:
    """Delete one piece when the CRC of what comes before the data is one of many."""

    def __init__(self, data: bytes, surplus: int, crc: int) -> None:
        self._data = data
        self._surplus = surplus
        self._needed = array("I")
        """Item i is the CRC that must come before the data if the junk is there."""
        if not 0 <= surplus <= len(data):
            return
        state = crc ^ _ONES
        if surplus == 0:
            for value in reversed(data):
                state = _down(state) ^ value
            self._needed.append(state ^ _ONES)
            return
        plain = _contributions(data)
        both = _apply(_byte_tables(_up, surplus), plain)
        state = shift(state, surplus - len(data)) ^ both[-1] ^ _ONES
        one, other = _to_planes(plain), _to_planes(both)
        ends = (bytes([state >> 8 * i & 255]) * len(plain) for i in range(4))
        a, b, c, d = (
            _combine(_combine(x, y[surplus:]), z) for x, y, z in zip(one, other, ends, strict=True)
        )
        self._needed = _from_planes((a, b, c, d))

    def find(
        self, prefix_crcs: Set[int], low: int = 0, high: int | None = None
    ) -> Iterator[tuple[int, Deletions]]:
        """Each fitting CRC with its deletion, which starts between low and high."""
        needed = self._needed[low : None if high is None else high + 1]
        if prefix_crcs.isdisjoint(needed):
            return
        for offset, prefix in enumerate(needed, low):
            if prefix in prefix_crcs:
                if not self._surplus:
                    yield prefix, ()
                elif _is_leftmost(self._data, offset, self._surplus, low):
                    yield prefix, ((offset, self._surplus),)


def find_deletions(
    data: bytes,
    surplus: int,
    prefix_crc: int,
    crc: int,
    *,
    max_pieces: int = 2,
    windows: Sequence[Window] | None = None,
    deadline: float | None = None,
) -> Iterator[Deletions]:
    """Find the ways to delete `surplus` bytes in few pieces so that the CRC is right.

    `prefix_crc` is the CRC of whatever comes before the data. Two pieces are only
    tried when one is not enough. The first piece starts inside one of the `windows`,
    which are tried in the given order. The more data there is, the more solutions
    fit by accident.
    """
    if not 0 <= surplus <= len(data):
        return
    if surplus == 0:
        if zlib.crc32(data, prefix_crc) == crc:
            yield ()
        return
    start, end = prefix_crc ^ _ONES, crc ^ _ONES
    if windows is None:
        windows = [(0, len(data))]
    widest = min(low for low, _ in windows), max(high for _, high in windows)
    found = _one_piece(data, surplus, start, end, widest)
    yield from found
    if not found and max_pieces > 1 and len(data) <= _MAX_FOR_TWO:
        for _, deletions in _two_pieces(data, surplus, [start], end, windows, deadline):
            yield deletions


def find_two(
    data: bytes,
    surplus: int,
    prefix_crcs: Sequence[int],
    crc: int,
    windows: Sequence[Window],
    deadline: float | None = None,
) -> Iterator[tuple[int, Deletions]]:
    """Delete two pieces when the CRC of what comes before the data is one of many.

    Each result comes with that CRC. Many of them take little time if the windows for
    the first piece are small.
    """
    if not 2 <= surplus <= len(data) <= _MAX_FOR_TWO:
        return
    starts = [prefix ^ _ONES for prefix in prefix_crcs]
    for start, deletions in _two_pieces(data, surplus, starts, crc ^ _ONES, windows, deadline):
        yield start ^ _ONES, deletions
