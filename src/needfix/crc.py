"""Find inserted bytes with nothing but the CRC-32 of the original data.

A CRC-32 is linear: every byte contributes to it on its own. Moving a byte one
place multiplies its contribution by a constant, so the effect of cutting bytes
out can be calculated without running the CRC over the data again.
"""

import time
from array import array

type Deletions = tuple[tuple[int, int], ...]
"""Offset and length of each stretch to delete, in ascending order."""

_ONES = 0xFFFFFFFF
_POLYNOMIAL = 0xEDB88320
_MAX_FOR_TWO = 1024 * 1024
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


def remove(data: bytes, deletions: Deletions) -> bytes:
    """Return the data without the given stretches."""
    parts = []
    position = 0
    for offset, length in deletions:
        parts.append(data[position:offset])
        position = offset + length
    parts.append(data[position:])
    return b"".join(parts)


def _one_piece(data: bytes, surplus: int, start: int, end: int) -> list[Deletions]:
    """Run the CRC forwards and backwards; the junk is where both meet."""
    backwards = array("I", [end])
    state = end
    for value in reversed(data[surplus:]):
        state = _down(state) ^ value
        backwards.append(state)
    backwards.reverse()  # now item i is the state needed in front of data[surplus + i:]

    found: list[Deletions] = []
    state = start
    for offset, needed in enumerate(backwards):
        # If the byte before is the same as the last deleted one, the cut one place
        # earlier gives the same result.
        if state == needed and (not offset or data[offset - 1] != data[offset + surplus - 1]):
            found.append(((offset, surplus),))
        if offset + surplus < len(data):
            state = _up(state ^ data[offset])
    return found


def _contributions(data: bytes) -> array[int]:
    """Item i is what data[:i] adds to the CRC, measured from the start of the data."""
    weights = [1 << bit for bit in range(8)]
    total = 0
    sums = array("I", [0])
    for value in data:
        bit = 0
        while value:
            if value & 1:
                total ^= weights[bit]
            value >>= 1
            bit += 1
        sums.append(total)
        weights = [_down(weight) for weight in weights]
    return sums


def _shifted_far(sums: array[int], count: int) -> array[int]:
    """Apply `_up` count times to every item, with one table for each byte of the state."""
    moved = [1 << bit for bit in range(32)]
    for _ in range(count):
        moved = [_up(state) for state in moved]
    tables = []
    for byte in range(4):
        table = [0]
        for bit in range(8):
            table += [state ^ moved[8 * byte + bit] for state in table]
        tables.append(table)
    a, b, c, d = tables
    return array("I", [a[s & 255] ^ b[s >> 8 & 255] ^ c[s >> 16 & 255] ^ d[s >> 24] for s in sums])


def _two_pieces(
    data: bytes, surplus: int, start: int, end: int, limit: int, deadline: float | None
) -> list[Deletions]:
    """Split the CRC into one part for each cut and look for parts that match."""

    def shifted(sums: array[int]) -> array[int]:
        return array("I", [state >> 8 ^ _TABLE[state & 255] for state in sums])

    plain = _contributions(data)
    both = _shifted_far(plain, surplus)
    goal = end
    for _ in range(len(data) - surplus):
        goal = _down(goal)
    goal ^= start ^ both[-1]

    found: list[Deletions] = []
    middle = plain
    for first in range(1, surplus):
        if deadline is not None and time.monotonic() > deadline:
            break
        second = surplus - first
        middle = shifted(middle)
        # What is known after cutting `first` bytes at a, and before cutting the rest at b.
        left = [a ^ b for a, b in zip(plain, middle[first:], strict=False)]
        right = [a ^ b ^ goal for a, b in zip(middle, both[second:], strict=False)]
        common = set(left).intersection(right)
        if not common:
            continue
        cuts: dict[int, list[int]] = {}
        for a, value in enumerate(left):
            if value in common and (not a or data[a - 1] != data[a + first - 1]):
                cuts.setdefault(value, []).append(a)
        for b, value in enumerate(right):
            if value not in common or (b and data[b - 1] == data[b + second - 1]):
                continue
            for a in cuts.get(value, ()):
                if a + first >= b:
                    break
                found.append(((a, first), (b, second)))
                if len(found) == limit:
                    return found
    return found


def find_end(data: bytes, prefix_crc: int) -> int | None:
    """The first place where the next four bytes are the CRC of everything before them."""
    state = prefix_crc ^ _ONES
    for end in range(len(data) - 3):
        if state ^ _ONES == int.from_bytes(data[end : end + 4]):
            return end
        state = _up(state ^ data[end])
    return None


def find_deletions(
    data: bytes,
    surplus: int,
    prefix_crc: int,
    crc: int,
    *,
    max_pieces: int = 2,
    limit: int = 2000,
    deadline: float | None = None,
) -> list[Deletions]:
    """List the ways to delete `surplus` bytes in few pieces so that the CRC is right.

    `prefix_crc` is the CRC of whatever comes before the data. Two pieces are only
    tried when one is not enough. Different solutions give different results. The
    more data there is, the more solutions fit by accident.
    """
    if not 0 <= surplus <= len(data):
        return []
    start, end = prefix_crc ^ _ONES, crc ^ _ONES
    if surplus == 0:
        state = start
        for value in data:
            state = _up(state ^ value)
        return [()] if state == end else []
    found = _one_piece(data, surplus, start, end)
    if found or max_pieces < 2 or len(data) > _MAX_FOR_TWO:
        return found[:limit]
    return _two_pieces(data, surplus, start, end, limit, deadline)
