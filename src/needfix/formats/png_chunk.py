"""Repair a single PNG chunk that holds at most two pieces of junk.

The CRC of the chunk decides. The content of the junk plays no role.
"""

import time
import zlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import product

from needfix.crc import Window, accidental_fits, find_deletions, find_end
from needfix.deletions import remove
from needfix.edits import Edit, Evidence, rewrite
from needfix.formats.png import CHUNK_NAMES

_OVERHEAD = 12  # length, name and CRC
_LOSABLE_NAMES = [name for name in CHUNK_NAMES if name not in (b"IHDR", b"IDAT", b"IEND")]
_IHDR_LENGTH = 13
_IHDR_START = b"\0\0\0\x0dIHDR"
_IEND = b"\0\0\0\0IEND\xae\x42\x60\x82"
_ALIKE = 8  # so many of the 12 bytes of the last chunk must be right to recognise it
_MAX_START = 256
_MAX_FIELD_JUNK = 1024
"""The longest junk that is looked for inside the length and the name."""


@dataclass(frozen=True, slots=True)
class ChunkFix:
    """A way to repair a chunk. The edits count from the start of the given bytes."""

    name: bytes
    content: bytes
    edits: tuple[Edit, ...]
    pieces: int
    chance: float = 0.0
    """How many wrong repairs with a right CRC are to be expected."""
    before: int = 0
    behind: int = 0
    """Bytes around the chunk that do not belong to it, if they are enough for another
    damaged chunk. No edit covers them."""

    @property
    def untouched(self) -> int:
        """How many bytes at the start of the content were already right."""
        first = min((edit.offset for edit in self.edits), default=8 + len(self.content))
        return max(0, min(first - 8, len(self.content)))


@dataclass(frozen=True, slots=True)
class Frame:
    """A way to read the length and the name in front of the content at `body`."""

    name: bytes
    length: int
    body: int
    edits: tuple[Edit, ...]
    pieces: int
    before: int = 0
    """See ChunkFix."""


def may_hold_chunk(raw: bytes) -> bool:
    """Whether a chunk may hide in these bytes, and nothing else would show its loss.

    Junk can tear the name of a chunk apart, but its letters stay in order. If the name
    was overwritten, the length in front of it may still fit. A picture without its
    header, its data or its end is never taken for complete.
    """

    def has_letters(name: bytes) -> bool:
        place = 0
        for letter in name:
            place = raw.find(letter, place) + 1
            if not place:
                return False
        return True

    if len(raw) < _OVERHEAD:
        return False
    fits = 0 < int.from_bytes(raw[:4]) == len(raw) - _OVERHEAD
    return fits or any(map(has_letters, _LOSABLE_NAMES))


def _delete(offset: int, length: int, reason: str = "junk") -> Edit:
    return Edit.delete(offset, length, reason, Evidence.CERTAIN)


def _doubted(raw: bytes, edits: Iterable[Edit]) -> tuple[Edit, ...]:
    """Do not call a long deletion certain if another damaged chunk may be lost with it."""
    result = []
    for edit in edits:
        if edit.reason == "junk" and edit.length >= _OVERHEAD:
            end = edit.offset + edit.length
            # In front of the content the deletion may begin or end a few bytes earlier.
            lost = raw[:end] if edit.offset < 8 else raw[edit.offset : end + 8]
            if may_hold_chunk(lost):
                edit = replace(edit, reason="damaged-chunk", evidence=Evidence.PROBABLE)
        result.append(edit)
    return tuple(result)


def _span(edit: Edit) -> tuple[int, int]:
    return edit.offset, edit.length


def _replace(offset: int, data: bytes, reason: str) -> Edit:
    return Edit.replace(offset, data, reason, Evidence.CERTAIN)


def frames(raw: bytes, expected: bytes | None) -> Iterator[Frame]:
    """Read the start of a chunk: as it is first, then without one piece of junk."""
    names = CHUNK_NAMES if expected is None else (expected,)
    edits: tuple[Edit, ...]
    room = len(raw) - _OVERHEAD
    length = int.from_bytes(raw[:4])
    if raw[4:8] in names:
        if raw[4:8] == b"IHDR" and length != _IHDR_LENGTH:
            right = _IHDR_LENGTH.to_bytes(4)
            if room >= _IHDR_LENGTH:
                edits = (_replace(0, right, "length"),)
                yield Frame(b"IHDR", _IHDR_LENGTH, 8, edits, 0)
        elif length <= room:
            yield Frame(raw[4:8], length, 8, (), 0)
    for junk in range(1, min(room, _MAX_FIELD_JUNK) + 1):
        for offset in range(8):
            if offset and raw[offset - 1] == raw[offset + junk - 1]:
                continue  # the same as junk one place earlier
            header = raw[:offset] + raw[offset + junk : junk + 8]
            length = int.from_bytes(header[:4])
            if header[4:] in names and length <= room - junk:
                if offset == 0 and junk >= _OVERHEAD:
                    yield Frame(header[4:], length, junk + 8, (), 1, junk)
                else:
                    edits = _doubted(raw, [_delete(offset, junk)])
                    yield Frame(header[4:], length, junk + 8, edits, 1)
    if expected == b"IHDR":
        # Its length and name never change, so they may be damaged in any way.
        for body in range(min(room - _IHDR_LENGTH, _MAX_START) + 9):
            before = body - 8 if body - 8 >= _OVERHEAD else 0
            edits = tuple(
                replace(edit, offset=edit.offset + before)
                for edit in rewrite(raw[before:body], _IHDR_START, "header", Evidence.CERTAIN)
            )
            yield Frame(b"IHDR", _IHDR_LENGTH, body, edits, 1, before)


def _check_values(raw: bytes, surplus: int) -> Iterator[tuple[int, bytes, Edit]]:
    """Read the CRC at the end without one piece of junk of at most `surplus` bytes."""
    # Junk behind the whole chunk comes first. It is likely when there is much junk.
    for kept, junk in product((4, 3, 2, 1), range(1, surplus + 1)):
        start = len(raw) - 4 - junk
        # The same result as with one more byte in front of the junk is left out, so
        # that junk behind the chunk is recognised as such.
        if kept == 4 or raw[start + kept] != raw[start + kept + junk]:
            value = raw[start : start + kept] + raw[start + kept + junk :]
            yield start, value, _delete(start + kept, junk)


def _between_name_and_crc(raw: bytes, expected: bytes | None) -> Iterator[ChunkFix]:
    """Ignore the length: healthy content may still lie between the name and its CRC."""
    names = CHUNK_NAMES if expected is None else (expected,)
    for name in names:
        body = raw.find(name, 0, _MAX_FIELD_JUNK) + 4
        length = find_end(raw[body:], zlib.crc32(name)) if body >= 4 else None
        if length is None:
            continue
        end = body + length + 4
        before = body - 8 if body - 8 >= _OVERHEAD else 0
        start = length.to_bytes(4) + name
        edits = tuple(
            replace(edit, offset=edit.offset + before)
            for edit in rewrite(raw[before:body], start, "length", Evidence.CERTAIN)
        )
        behind = len(raw) - end
        if 0 < behind < _OVERHEAD:
            edits += (_delete(end, behind),)
            behind = 0
        chance = accidental_fits(length, 0, 1)
        edits = _doubted(raw, edits)
        yield ChunkFix(name, raw[body : end - 4], edits, 2, chance, before, behind)


def _solutions(
    raw: bytes,
    expected: bytes | None,
    deadline: float,
    patience: float,
    windows: Sequence[Window] | None,
) -> Iterator[ChunkFix]:
    known = list(frames(raw, expected))
    crc = int.from_bytes(raw[-4:])

    def fix(frame: Frame, content: bytes, *more: Edit) -> ChunkFix:
        pieces = frame.pieces + len(more)
        behind = 0
        if more and more[-1].length >= _OVERHEAD and sum(_span(more[-1])) == len(raw):
            behind = more[-1].length
            more = more[:-1]
        edits = tuple(sorted((*frame.edits, *more), key=lambda edit: edit.offset))
        surplus = len(raw) - _OVERHEAD - len(content)
        chance = accidental_fits(len(content), surplus, pieces)
        edits = _doubted(raw, edits)
        return ChunkFix(frame.name, content, edits, pieces, chance, frame.before, behind)

    def cut(frame: Frame, end: int, crc: int, pieces: int) -> Iterator[tuple[bytes, list[Edit]]]:
        body = raw[frame.body : end]
        found = find_deletions(
            body,
            len(body) - frame.length,
            zlib.crc32(frame.name),
            crc,
            max_pieces=pieces,
            windows=windows if frame.body == 8 else None,
            deadline=deadline,
        )
        for deletions in found:
            yield remove(body, deletions), [_delete(frame.body + o, n) for o, n in deletions]

    # No junk at all: the chunk is healthy, or only its length or name was changed.
    plain = raw[8:-4]
    for name in CHUNK_NAMES if expected is None else (expected,):
        if zlib.crc32(plain, zlib.crc32(name)) == crc:
            right = len(plain).to_bytes(4)
            edits = []
            if raw[:4] != right:
                edits.append(_replace(0, right, "length"))
            if raw[4:8] != name:
                edits.append(_replace(4, name, "name"))
            if len(edits) < 2:
                yield ChunkFix(name, plain, tuple(edits), 0)

    # One piece in all, then two. Whatever the frame does not explain is in the rest.
    for total in (1, 2):
        for frame in known:
            left = total - frame.pieces
            surplus = len(raw) - 4 - frame.body - frame.length
            if left < 0 or (surplus == 0) != (left == 0):
                continue
            for content, more in cut(frame, len(raw) - 4, crc, left):
                yield fix(frame, content, *more)
        if total == 2 and time.monotonic() < patience:
            yield from _between_name_and_crc(raw, expected)
        for frame in known:
            left = total - frame.pieces
            surplus = len(raw) - 4 - frame.body - frame.length
            if left < 1 or surplus == 0:
                continue
            for end, value, edit in _check_values(raw, surplus):
                if (end - frame.body == frame.length) != (left == 1):
                    continue
                if total == 2 and time.monotonic() > patience:
                    return
                for content, more in cut(frame, end, int.from_bytes(value), left - 1):
                    yield fix(frame, content, *more, edit)


def _fix_iend(raw: bytes) -> ChunkFix:
    """The last chunk is always the same, so everything else in its place is wrong."""
    same = next((i for i, (a, b) in enumerate(zip(raw, _IEND, strict=False)) if a != b), 12)
    same = min(same, len(raw))
    edits: list[Edit] = []
    end = same
    if same < len(_IEND):
        reach = same + _MAX_FIELD_JUNK
        for split in range(len(_IEND), same, -1):
            first = raw.find(_IEND[same:split], same + 1, reach)
            end = first + split - same
            if first < 0:
                continue
            edits = [_delete(same, first - same)]
            if split < len(_IEND):
                second = raw.find(_IEND[split:], end + 1, end + _MAX_FIELD_JUNK)
                if second < 0:
                    continue
                edits.append(_delete(end, second - end))
                end = second + len(_IEND) - split
            break
        else:
            alike = sum(a == b for a, b in zip(raw, _IEND, strict=False))
            if alike >= _ALIKE:  # it is in its place, but some bytes were changed or lost
                end = min(len(_IEND), len(raw))
                edits = [_replace(0, _IEND, "iend")]
                if end < len(_IEND):
                    edits = list(rewrite(raw, _IEND, "iend", Evidence.CERTAIN))
            else:  # these bytes are something else, and the last chunk is gone
                end = len(raw)
                edits = [Edit.insert(0, _IEND, "iend", Evidence.CERTAIN)]
                if may_hold_chunk(raw):
                    edits.append(_delete(0, len(raw)))
                elif raw:
                    edits.append(_delete(0, len(raw), "trailing"))
    pieces = len(edits)
    if end < len(raw):
        edits.append(_delete(end, len(raw) - end, "trailing"))
    return ChunkFix(b"IEND", b"", _doubted(raw, edits), pieces)


def fix_chunk(
    raw: bytes,
    expected: bytes | None,
    deadline: float,
    windows: Sequence[Window] | None = None,
    patience: float | None = None,
) -> Iterator[ChunkFix]:
    """Find every repair that makes the CRC fit, those with the least junk first.

    `raw` is the chunk with any junk around it and `expected` its name, if known. The
    repairs are calculated one by one, because the later ones take much longer. The
    `windows` tell where in the content the first piece of junk starts, if that is known.
    Two pieces of which one is in the CRC or behind the chunk are rare but take long to
    find, so they are only searched until `patience`, if it ends before the deadline.
    """
    if expected == b"IEND":
        yield _fix_iend(raw)
        return
    if len(raw) < _OVERHEAD:
        return
    seen = set()
    for solution in _solutions(
        raw, expected, deadline, deadline if patience is None else patience, windows
    ):
        key = hash((solution.name, solution.content))
        if key not in seen:
            seen.add(key)
            yield solution
