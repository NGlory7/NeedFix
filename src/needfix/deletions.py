"""Bytes that are taken out of some data, by their places in the untouched data."""

from collections.abc import Container

type Deletions = tuple[tuple[int, int], ...]
"""Offset and length of each stretch to delete, in ascending order."""


def remove(data: bytes, deletions: Deletions) -> bytes:
    """Return the data without the given stretches."""
    parts = []
    position = 0
    for offset, length in deletions:
        parts.append(data[position:offset])
        position = offset + length
    parts.append(data[position:])
    return b"".join(parts)


def with_removed(offset: int, deletions: Deletions) -> int:
    """Where a byte was before the deletions, which are in order."""
    for start, length in deletions:
        if start <= offset:
            offset += length
    return offset


def place_after(offset: int, deletions: Deletions) -> int:
    """Where a byte is after the deletions, or what follows if it is deleted itself."""
    return offset - sum(min(length, max(0, offset - start)) for start, length in deletions)


def joined(
    deletions: Deletions, offset: int, length: int, borders: Container[int] = ()
) -> Deletions:
    """The deletions with one more, all counted from the start of the same data.

    Two that touch become one, unless they touch at a border.
    """
    result: list[tuple[int, int]] = []
    for start, size in sorted((*deletions, (offset, length))):
        end = sum(result[-1]) if result else -1
        if start < end or (start == end and start not in borders):
            first = result[-1][0]
            result[-1] = first, max(sum(result[-1]), start + size) - first
        else:
            result.append((start, size))
    return tuple(result)
