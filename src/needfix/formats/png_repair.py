"""Repair a whole PNG file and prove the result."""

import io
import math
import time
import warnings
import zlib
from bisect import bisect_right
from collections.abc import Callable, Generator, Iterable, Iterator
from dataclasses import dataclass, replace
from itertools import islice, takewhile

from PIL import Image

from needfix import messages
from needfix.deletions import Deletions, remove
from needfix.edits import Edit, EditKind, Evidence, apply_edits, rewrite
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.png import SIGNATURE, analyze
from needfix.formats.png_chunk import ChunkFix, Frame, fix_chunk, frames, may_hold_chunk
from needfix.formats.png_many import TWO_PIECES, ManyPieces, near_to_far
from needfix.formats.png_picture import Layout
from needfix.formats.png_repeats import repeated_junk, translated
from needfix.formats.png_stream import PIXEL_FORMATS, Header, StreamCheck, has_a_row
from needfix.identify import SIGNATURES, FileType, match_signature
from needfix.search import never

_IEND = b"\0\0\0\0IEND\xae\x42\x60\x82"
_LONG_HEAD = 256
_SMALLEST_HEADER = 17  # the content and the CRC
_MAX_HEADERS = 20
_OVERHEAD = 12  # length, name and CRC of a chunk
_LONGEST_SPLIT = 64
_SHORTEST_SEARCH = 3.0
_MAX_CHANCE = 1e-4
"""With more accidental solutions to expect than this, a right CRC is no proof."""
_EXACT_SHARE, _RARE_SHARE = 0.8, 0.1
"""How much of the time the search for few pieces and for rare cases may take when there
may be many pieces. Only large chunks need so much, and guessing is hopeless there."""
_LEAST_SPEED = 250_000
"""How many bytes per second the CRC calculations manage at least. They cannot be
interrupted, so they do not start when there is too little time."""
_REPEATS_SHARE = 0.3
"""How much of the time is spent on the rest after junk that repeats itself is left out."""
_MIN_STEP = 4096
_FEWEST_FOR_MANY = 3
_MAX_STREAMS = 64


# --- signature ---------------------------------------------------------------


def signature_edits(head: bytes) -> tuple[Edit, ...]:
    """Turn whatever is in front of the first chunk into the PNG signature.

    There is only one valid signature, so nothing here is a guess.
    """
    if len(head) > _LONG_HEAD:
        # Too long to align: keep an intact signature, or write a new one.
        start = head.find(SIGNATURE)
        if start < 0:
            return (
                Edit.insert(0, SIGNATURE, "signature", Evidence.CERTAIN),
                Edit.delete(0, len(head), "junk", Evidence.CERTAIN),
            )
        after = start + len(SIGNATURE)
        cuts = [(0, start), (after, len(head) - after)]
        return tuple(Edit.delete(o, n, "junk", Evidence.CERTAIN) for o, n in cuts if n)
    return rewrite(head, SIGNATURE, "signature", Evidence.CERTAIN)


# --- verification ------------------------------------------------------------


def _opens(data: bytes, header: Header) -> bool:
    """Ask Pillow, which knows nothing about our repair."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                image.load()
                return image.size == (header.width, header.height)
    except Exception:  # Pillow raises many kinds of errors on damaged files
        return False


def _check_size(header: Header) -> None:
    if header.width * header.height > MAX_PIXELS:
        raise NeedFixError(messages.too_many_pixels(header.width, header.height, MAX_PIXELS))


def _read_chunks(data: bytes) -> tuple[list[tuple[bytes, bytes]], int, bool]:
    """Read the chunks as a strict viewer would: name and content, right CRCs, no rest."""
    chunks = []
    passed = 0
    position = len(SIGNATURE)
    while position + 12 <= len(data):
        end = position + 12 + int.from_bytes(data[position : position + 4])
        if end > len(data):
            break
        name, content = data[position + 4 : position + 8], data[position + 8 : end - 4]
        passed += zlib.crc32(content, zlib.crc32(name)) == int.from_bytes(data[end - 4 : end])
        chunks.append((name, content))
        position = end
    return chunks, passed, position == len(data)


def _in_order(names: list[bytes], header: Header) -> bool:
    if names[0] != b"IHDR" or names[-1] != b"IEND" or b"IDAT" not in names:
        return False
    first, count = names.index(b"IDAT"), names.count(b"IDAT")
    return (
        names.count(b"IHDR") == names.count(b"IEND") == 1
        and names[first : first + count] == [b"IDAT"] * count
        and (header.colour != 3 or b"PLTE" in names[:first])
    )


def verify(data: bytes) -> tuple[Outcome, int, int]:
    """Judge a file by its own checksums: the outcome, right checksums and all checksums.

    This is the only place where a file can become VERIFIED.
    """
    if not data.startswith(SIGNATURE):
        return Outcome.FAILED, 0, 0
    chunks, passed, whole = _read_chunks(data)
    total = len(chunks) + 1  # the picture data has a checksum of its own
    header = next((Header.parse(content) for name, content in chunks if name == b"IHDR"), None)
    if header is None or header.width * header.height > MAX_PIXELS:
        return Outcome.FAILED, passed, total
    packed = [content for name, content in chunks if name == b"IDAT"]
    check = StreamCheck(header)
    fits = all(check.feed(content) for content in packed)
    passed += check.ended
    if (
        whole
        and fits
        and check.finished
        and passed == total
        and _in_order([name for name, _ in chunks], header)
        and _opens(data, header)
    ):
        return Outcome.VERIFIED, passed, total
    if check.size >= header.total or has_a_row(header, b"".join(packed)):
        return Outcome.PARTIAL, passed, total
    return Outcome.FAILED, passed, total


# --- header ------------------------------------------------------------------


def _header_fix(frame: Frame, old: bytes, new: bytes) -> ChunkFix:
    """Replace the bytes that differ between two contents of the header."""
    edits = list(frame.edits)
    start = 0
    while start < len(old):
        end = start
        while end < len(old) and old[end] != new[end]:
            end += 1
        if end > start:
            edits.append(
                Edit.replace(frame.body + start, new[start:end], "header", Evidence.CERTAIN)
            )
        start = end + 1
    return ChunkFix(b"IHDR", new, tuple(edits), len(edits), before=frame.before)


def _changed_bytes(content: bytes, crc: int) -> Iterator[bytes]:
    """Every content that differs in one or two bytes and has the right CRC."""
    base = zlib.crc32(b"IHDR" + content)
    single: dict[int, tuple[int, int]] = {}
    for place in range(len(content)):
        for flip in range(1, 256):
            other = bytearray(content)
            other[place] ^= flip
            single[zlib.crc32(b"IHDR" + other) ^ base] = (place, flip)
    wanted = crc ^ base
    pairs: list[tuple[tuple[int, int], ...]] = [(single[wanted],)] if wanted in single else []
    pairs += [
        (one, single[wanted ^ effect])
        for effect, one in single.items()
        if wanted ^ effect in single and single[wanted ^ effect][0] > one[0]
    ]
    for changes in pairs:
        result = bytearray(content)
        for place, flip in changes:
            result[place] ^= flip
        yield bytes(result)


def _sizes(total: int, bits: int) -> Iterator[tuple[int, int]]:
    """Every width and height that unpacks to this many bytes."""
    divisors = {d for d in range(1, int(total**0.5) + 1) if total % d == 0}
    for height in sorted(divisors | {total // d for d in divisors}):
        row = total // height - 1  # without the filter byte
        if row > 0:
            for width in range((row - 1) * 8 // bits + 1, row * 8 // bits + 1):
                yield width, height


class _HeaderSearch:
    """Find the content of a damaged IHDR."""

    def __init__(self, raw: bytes, deadline: float) -> None:
        self._raw = raw
        self._crc = int.from_bytes(raw[-4:])
        self._frame = next(
            (f for f in frames(raw, b"IHDR") if len(raw) - 4 - f.body == f.length), None
        )
        fits = [f for f in islice(fix_chunk(raw, b"IHDR", deadline), 50) if self._usable(f)]
        self.solved = bool(fits)
        """Whether the CRC confirms the candidates with nothing but junk removed."""
        self.candidates = fits[:_MAX_HEADERS] or list(self._by_changes())

    @staticmethod
    def _usable(fix: ChunkFix) -> bool:
        return Header.parse(fix.content) is not None

    def _by_changes(self) -> Iterator[ChunkFix]:
        if self._frame is None:
            return
        frame, old = self._frame, self._raw[self._frame.body : -4]
        for new in _changed_bytes(old, self._crc):
            header = Header.parse(new)
            if header and header.width * header.height <= MAX_PIXELS:
                yield _header_fix(frame, old, new)

    def by_size(self, total: int) -> Iterator[ChunkFix]:
        """Use the size of the unpacked picture data, which has a checksum of its own."""
        if self._frame is None:
            return
        frame, old = self._frame, self._raw[self._frame.body : -4]
        known = (old[8], old[9])
        for depth, colour in sorted(PIXEL_FORMATS, key=lambda pair: pair != known):
            tail = bytes([depth, colour, 0, 0, 0])
            header = Header.parse(b"\0\0\0\1\0\0\0\1" + tail)
            assert header is not None
            for width, height in _sizes(total, header.bits):
                if max(width, height) >= 2**31:
                    continue
                new = width.to_bytes(4) + height.to_bytes(4) + tail
                if zlib.crc32(b"IHDR" + new) == self._crc:
                    yield _header_fix(frame, old, new)
        intact = Header.parse(old)
        if intact and intact.total == total:
            right = zlib.crc32(b"IHDR" + old).to_bytes(4)
            crc = Edit.replace(len(self._raw) - 4, right, "crc", Evidence.PROBABLE)
            yield ChunkFix(b"IHDR", old, (*frame.edits, crc), frame.pieces, before=frame.before)


# --- picture data ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Part:
    """A chunk with the junk around it."""

    region: Region
    raw: bytes
    expected: bytes | None


def _picture_fixes(
    raw: bytes, reach: int | None, deadline: float, patience: float
) -> Iterator[ChunkFix]:
    """Every repair of a picture chunk. `reach` is the most that can be unpacked as it is."""
    windows = None if reach is None else near_to_far(reach)
    yield from fix_chunk(raw, b"IDAT", deadline, windows, patience)
    # Perhaps only the CRC was overwritten. The checksum of the picture data decides.
    for frame in frames(raw, b"IDAT"):
        content = raw[frame.body : -4]
        if len(content) == frame.length:
            right = zlib.crc32(b"IDAT" + content).to_bytes(4)
            crc = Edit.replace(len(raw) - 4, right, "crc", Evidence.PROBABLE)
            edits = (*frame.edits, crc)
            yield ChunkFix(b"IDAT", content, edits, frame.pieces, 1.0, frame.before)


@dataclass(frozen=True, slots=True)
class _Settings:
    """What stays the same for all picture data. The header is None when it is unknown."""

    header: Header | None
    deadline: float
    jobs: int
    stopped: Callable[[], bool]


class _Unit:
    """Damaged picture data with all its repairs, or healthy data in one go."""

    def __init__(self, parts: list[_Part], healthy: bool) -> None:
        self.parts = parts
        self.healthy = healthy
        self.deletions: Deletions = ()
        """The best deletions so far, counted from the content, if there is no repair."""
        self._attempts: dict[tuple[Header | None, int], _Attempt] = {}

    def follow(
        self, stream: StreamCheck, front: bytes, settings: _Settings
    ) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        """The repairs that fit behind the picture data `front`, which the stream has read.

        Each one comes with the stream after it.
        """
        if self.healthy:
            content = b"".join(part.raw[8:-4] for part in self.parts)
            after = stream.copy()
            if after.feed(content):
                yield ChunkFix(b"IDAT", content, (), 0), after
            return
        # What was found before is not searched again.
        key = settings.header, stream.size
        if key not in self._attempts:
            self._attempts[key] = _Attempt(self, stream, front, settings)
        yield from self._attempts[key]

    def close(self) -> None:
        """End all searches, which may still have processes at work."""
        for attempt in self._attempts.values():
            attempt.close()


class _Attempt:
    """The search for a repair of one chunk behind given picture data."""

    def __init__(self, unit: _Unit, stream: StreamCheck, front: bytes, settings: _Settings) -> None:
        self._unit = unit
        self._raw = unit.parts[0].raw
        self._stream = stream
        self._front = front
        self._settings = settings
        self._known: list[tuple[ChunkFix, StreamCheck]] = []
        self._more = self._search()

    def __iter__(self) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        index = 0
        while True:
            if index == len(self._known):
                found = next(self._more, None)
                if found is None:
                    return
                self._known.append(found)
            yield self._known[index]
            index += 1

    def close(self) -> None:
        self._more.close()

    def _search(self) -> Generator[tuple[ChunkFix, StreamCheck]]:
        many = _many_pieces(self._raw, self._front, self._settings)
        if many and (many[1].layout is None or many[1].surplus < _FEWEST_FOR_MANY):
            many = None
        yield from self._few_pieces(many[1].surplus if many else None)
        if many is None:
            return
        frame, problem = many
        search = problem.search(self._settings.jobs, self._settings.stopped)
        for deletions in _closing(search):
            content = remove(problem.body, deletions)
            after = self._stream.copy()
            if after.feed(content):
                cuts = (
                    Edit.delete(frame.body + offset, length, "junk", Evidence.CERTAIN)
                    for offset, length in deletions
                )
                pieces = frame.pieces + len(deletions)
                edits = (*frame.edits, *cuts)
                yield ChunkFix(b"IDAT", content, edits, pieces, 1.0, frame.before), after
        if search.best:
            self._unit.deletions = search.best.deletions

    def _few_pieces(self, surplus: int | None) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        """At most two pieces. With a surplus, the search by the picture comes afterwards."""
        raw, now, end = self._raw, time.monotonic(), self._settings.deadline
        deadline = patience = end
        if surplus is not None:  # leave time for the search by the picture
            deadline = now + _EXACT_SHARE * (end - now)
            patience = max(now + _RARE_SHARE * (end - now), min(end, now + _SHORTEST_SEARCH))
            if surplus > TWO_PIECES:  # there are hardly just two
                deadline = patience
        body = raw[8:-4]
        if len(body) > _LEAST_SPEED * max(0.0, deadline - now):
            return
        starts, reach = [0], None
        streams = [self._stream]  # item i has unpacked body[:starts[i]]
        if raw[4:8] == b"IDAT":
            step = max(_MIN_STEP, len(body) // _MAX_STREAMS)
            streams, reach = self._stream.along(body, step)
            starts = [index * step for index in range(len(streams))]
        for fix in _picture_fixes(raw, reach, deadline, patience):
            # Continue from the last stream in front of the first change.
            index = bisect_right(starts, fix.untouched) - 1
            after = streams[index].copy()
            if after.feed(fix.content[starts[index] :]):
                yield fix, after
            if time.monotonic() > deadline:
                return


def _closing[T](items: Iterable[T]) -> Generator[T]:
    """The items, and the end of what makes them as soon as no more are wanted."""
    iterator = iter(items)
    try:
        yield from iterator
    finally:
        if isinstance(iterator, Generator):
            iterator.close()


def _many_pieces(raw: bytes, front: bytes, settings: _Settings) -> tuple[Frame, ManyPieces] | None:
    """The search in a chunk with too many bytes, if its frame and the header are known."""
    header = settings.header
    frame = next(frames(raw, b"IDAT"), None)
    if header is None or frame is None:
        return None
    body = raw[frame.body : -4]
    surplus = len(body) - frame.length
    if surplus < 1:
        return None
    layout, crc = Layout.of(header), int.from_bytes(raw[-4:])
    return frame, ManyPieces(header, layout, front, body, surplus, b"IDAT", crc, settings.deadline)


def _units(parts: Iterable[_Part]) -> list[_Unit]:
    groups: list[tuple[bool, list[_Part]]] = []
    for part in parts:
        if part.region.healthy and groups and groups[-1][0]:
            groups[-1][1].append(part)
        else:
            groups.append((part.region.healthy, [part]))
    return [_Unit(group, healthy) for healthy, group in groups]


def _share(deadline: float, count: int) -> float:
    """The end of the turn when the rest of the time is shared by `count`."""
    now = time.monotonic()
    return now + max(0.0, deadline - now) / max(1, count)


def _solve_picture(
    units: list[_Unit], settings: _Settings
) -> tuple[list[ChunkFix], StreamCheck | None]:
    """Choose a repair for each unit so that all of them unpack to one picture.

    Returns the longest working choice, and the stream when it proves the choice.
    """
    chosen: list[ChunkFix] = []
    best: list[ChunkFix] = []

    def follow(stream: StreamCheck) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        front = b"".join(fix.content for fix in chosen)
        share = _share(settings.deadline, len(units) - len(chosen))
        return units[len(chosen)].follow(stream, front, replace(settings, deadline=share))

    options = [follow(StreamCheck(settings.header, settings.deadline))] if units else []
    while options:
        over = time.monotonic() > settings.deadline or settings.stopped()
        found = None if over else next(options[-1], None)
        if found is None:
            options.pop()
            if chosen:
                chosen.pop()
            continue
        fix, stream = found
        if len(chosen) + 1 > len(best):
            best = [*chosen, fix]
        if len(chosen) + 1 < len(units):
            chosen.append(fix)
            options.append(follow(stream))
        elif stream.finished:
            return [*chosen, fix], stream
    return best, None


def _salvage(raw: bytes, deletions: Deletions) -> tuple[Edit, ...]:
    """Make a chunk readable that still holds junk, so that a viewer shows its start.

    The deletions are the ones that seem to be right, counted from the content.
    """

    def edit(offset: int, length: int, data: bytes, reason: str) -> Edit:
        kind = EditKind.REPLACE if length else EditKind.INSERT
        new = Edit.insert(offset, data, reason, Evidence.PROBABLE)
        return replace(new, kind=kind, length=length)

    frame = next(frames(raw, b"IDAT"), None)
    if frame:
        start, crc_length = frame.body - 8, 4
        content = remove(raw[frame.body : -4], deletions)
    else:  # the end of the chunk is missing, or its length is damaged
        start = raw.find(b"IDAT") - 4
        if start < 0:
            return (Edit.delete(0, len(raw), "unreadable", Evidence.PROBABLE),)
        content, crc_length, deletions = raw[start + 8 :], 0, ()
    edits = [
        Edit.delete(start + 8 + offset, length, "junk", Evidence.PROBABLE)
        for offset, length in deletions
    ]
    if start:
        edits.append(Edit.delete(0, start, "junk", Evidence.PROBABLE))
    size, crc = len(content).to_bytes(4), zlib.crc32(b"IDAT" + content).to_bytes(4)
    if raw[start : start + 8] != size + b"IDAT":
        edits.append(edit(start, 8, size + b"IDAT", "length"))
    if crc_length == 0 or raw[-4:] != crc:
        edits.append(edit(len(raw) - crc_length, crc_length, crc, "crc"))
    return tuple(edits)


# --- the whole file ----------------------------------------------------------


def _split_off_header(data: bytes, end: int, regions: list[Region]) -> tuple[int, list[Region]]:
    """Find a header chunk whose name is damaged. It sits between signature and next chunk."""
    first = regions[0] if regions else None
    if first and first.label == "unknown":
        return end, regions
    if data.startswith(SIGNATURE):
        start = len(SIGNATURE)
    else:
        start = match_signature(data[: min(end, 64)], SIGNATURES[FileType.PNG][0]).end
    if first is None:
        following = end
    else:
        name = first.label.split()[0].encode()
        following = max(first.offset, data.find(name, first.offset) - 4)
    if following - start < _SMALLEST_HEADER:
        return end, regions
    header = Region("unknown", start, following - start, False, None)
    if first:
        rest = first.offset + first.length - following
        regions[0] = replace(first, offset=following, length=rest, healthy=False, surplus=None)
    return start, [header, *regions]


def _is_split(raw: bytes, start: int, extra: int, name: bytes) -> bool:
    """Whether a chunk starts here whose name has `extra` bytes of junk inside."""
    for kept in (1, 2, 3):
        place = start + 4 + kept
        if raw[start + 4 : place] + raw[place + extra : start + 8 + extra] == name:
            length = int.from_bytes(raw[start : start + 4])
            body = start + 8 + extra
            stored = int.from_bytes(raw[body + length : body + length + 4])
            return zlib.crc32(raw[body : body + length], zlib.crc32(name)) == stored
    return False


def _hidden_start(raw: bytes, deadline: float) -> int | None:
    """Find a picture chunk or the last chunk with a split name behind a damaged chunk."""
    start = raw.find(0, _OVERHEAD)
    while 0 <= start < len(raw) - _OVERHEAD:
        # The length tells how much junk there is if the chunk reaches to the end.
        extra = len(raw) - start - _OVERHEAD - int.from_bytes(raw[start : start + 4])
        if 1 <= extra <= _LONGEST_SPLIT and _is_split(raw, start, extra, b"IDAT"):
            return start
        start = raw.find(0, start + 1)
        if not start % 256 and time.monotonic() > deadline:
            return None
    end = raw.find(_IEND[8:], 2 * _OVERHEAD)
    while end >= 0 and time.monotonic() < deadline:
        for extra in range(1, min(_LONGEST_SPLIT, end - _OVERHEAD - 8) + 1):
            start = end - 8 - extra
            if raw.startswith(_IEND[:4], start) and _is_split(raw, start, extra, b"IEND"):
                return start
        end = raw.find(_IEND[8:], end + 1)
    return None


def _split_off_hidden(data: bytes, regions: Iterable[Region], deadline: float) -> Iterator[Region]:
    for region in regions:
        found = []
        while not region.healthy and region.label != "trailing":
            raw = data[region.offset : region.offset + region.length]
            start = _hidden_start(raw, deadline)
            if start is None:
                break
            length = region.length - start
            found.append(Region("unknown", region.offset + start, length, False, None))
            region = replace(region, length=start, surplus=None)
        yield region
        yield from reversed(found)


def _parts(data: bytes, deadline: float) -> tuple[int, list[_Part]]:
    """The end of the signature and the chunks behind it."""
    head, *regions = analyze(data).regions
    end = head.length
    if all(region.label != "IHDR" for region in regions):
        end, regions = _split_off_header(data, end, regions)
    regions = list(_split_off_hidden(data, regions, deadline))
    has_header = any(region.label == "IHDR" for region in regions)
    parts = []
    for index, region in enumerate(regions):
        label = region.label.split()[0]
        expected = None if label == "unknown" else label.encode()
        if index == 0 and label == "unknown" and not has_header:
            expected = b"IHDR"
        raw = data[region.offset : region.offset + region.length]
        parts.append(_Part(region, raw, expected))
    return end, parts


def _moved(edits: Iterable[Edit], offset: int, probable: bool = False) -> list[Edit]:
    """The edits counted from the start of the file."""
    moved = [replace(edit, offset=edit.offset + offset) for edit in edits]
    return [replace(e, evidence=Evidence.PROBABLE) for e in moved] if probable else moved


def _merged(edits: Iterable[Edit]) -> tuple[Edit, ...]:
    """In order, with insertions at the same place joined to one."""
    result: list[Edit] = []
    for edit in sorted(edits, key=lambda edit: (edit.offset, edit.length)):
        last = result[-1] if result else None
        if last and last.kind is edit.kind is EditKind.INSERT and last.offset == edit.offset:
            result[-1] = replace(edit, data=last.data + edit.data)
        else:
            result.append(edit)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class Puzzle:
    """The first picture chunk that could not be solved and has bytes to delete."""

    offset: int
    """Where the content of the chunk begins in the file."""
    problem: ManyPieces
    behind: bytes
    """What the later chunks contain, damaged or not."""
    region: Region
    """The whole chunk, with the junk around it."""
    others: tuple[Edit, ...] = ()
    """What the repair changed in the rest of the file."""


class _Repair:
    """Collects the edits and the parts that could not be solved."""

    def __init__(
        self, data: bytes, deadline: float, jobs: int, stopped: Callable[[], bool]
    ) -> None:
        self.data = data
        self.deadline = deadline
        self.jobs = jobs
        self.stopped = stopped
        self.edits: list[Edit] = []
        self.unsolved: list[Region] = []
        self.header: _Part | None = None
        self.picture: list[_Part] = []
        self.has_end = False
        self.solved_picture = False
        self.puzzle: Puzzle | None = None
        self.rough: list[Edit] = []
        """The edits that only make the damaged chunk of the puzzle readable."""

    def run(self) -> RepairResult:
        end, parts = _parts(self.data, _share(self.deadline, 10))
        self.edits += signature_edits(self.data[:end])
        for part in parts:
            if part.expected == b"IHDR" and self.header is None:
                self.header = part
            elif part.expected == b"IDAT":
                self.picture.append(part)
            elif part.expected == b"trailing":
                self._delete(part, "trailing", Evidence.CERTAIN)
            else:
                self._other(part)
        if self.header is None or not self.picture:
            return RepairResult(Outcome.FAILED, self.data, (), tuple(self._damaged(parts)), 0, 0)
        self._header_and_picture(self.header)
        if not self.has_end:
            self.edits.append(Edit.insert(len(self.data), _IEND, "iend", Evidence.CERTAIN))
        return self._result()

    @staticmethod
    def _damaged(parts: list[_Part]) -> list[Region]:
        return [part.region for part in parts if not part.region.healthy]

    def _delete(self, part: _Part, reason: str, evidence: Evidence) -> None:
        region = part.region
        self.edits.append(Edit.delete(region.offset, region.length, reason, evidence))

    def _other(self, part: _Part) -> None:
        """Repair a chunk that is neither the header nor picture data."""
        self.has_end |= part.expected == b"IEND"
        if part.region.healthy:
            return
        last = part.region.offset + part.region.length == len(self.data)
        fixes = list(islice(fix_chunk(part.raw, part.expected, _share(self.deadline, 10)), 2))
        name = fixes[0].name if fixes else part.expected
        if name == b"IEND" or (name is None and last and not self.has_end):
            self.has_end = True
            end = next(fix_chunk(part.raw, b"IEND", 0))
            self.edits += _moved(end.edits, part.region.offset)
        elif name == b"IDAT":
            self._late_picture(part)
        elif fixes:
            two = len(fixes) == 2 and fixes[0].pieces == fixes[1].pieces
            unsure = two or fixes[0].chance > _MAX_CHANCE
            self.edits += _moved(fixes[0].edits, part.region.offset, probable=unsure)
            self._around(part, fixes[0])
        elif name is not None and name[:1].isupper():
            self._keep_damaged(part, name)
        elif name is None and not may_hold_chunk(part.raw):
            self._delete(part, "junk", Evidence.CERTAIN)
        else:
            # Pictures open without such a chunk, but not with a damaged one.
            self._delete(part, "damaged-chunk", Evidence.PROBABLE)
            if name is None:
                self.unsolved.append(part.region)

    def _late_picture(self, part: _Part) -> None:
        """Picture data with a damaged name."""
        if self.solved_picture:  # too late, the picture was put together without it
            self._delete(part, "damaged-chunk", Evidence.PROBABLE)
            self.unsolved.append(part.region)
        else:
            self.picture.append(replace(part, expected=b"IDAT"))

    def _around(self, part: _Part, fix: ChunkFix) -> None:
        """Bytes around a repaired chunk may be the remains of another one."""
        size = len(part.raw)
        for start, length in ((0, fix.before), (size - fix.behind, fix.behind)):
            if length:
                region = Region("unknown", part.region.offset + start, length, False, None)
                self._other(_Part(region, part.raw[start : start + length], None))

    def _keep_damaged(self, part: _Part, name: bytes) -> None:
        """Give a chunk that cannot be solved its stated size, so that the others are found."""
        self.unsolved.append(part.region)
        frame = next(frames(part.raw, name), None)
        if frame is None:
            self._delete(part, "damaged-chunk", Evidence.PROBABLE)
            return
        end = frame.body + frame.length
        content = part.raw[frame.body : end]
        edits = list(frame.edits)
        if frame.before:
            edits.append(Edit.delete(0, frame.before, "junk", Evidence.PROBABLE))
        if end < len(part.raw) - 4:
            surplus = len(part.raw) - 4 - end
            edits.append(Edit.delete(end, surplus, "junk", Evidence.PROBABLE))
        right = zlib.crc32(name + content).to_bytes(4)
        edits.append(Edit.replace(len(part.raw) - 4, right, "crc", Evidence.PROBABLE))
        self.edits += _moved(edits, part.region.offset)

    def _header_and_picture(self, part: _Part) -> None:
        """Repair the header and the picture data, which confirm each other."""
        units = _units(self.picture)
        try:
            self._solve(part, units)
        finally:  # also when the user interrupts the program
            for unit in units:
                unit.close()

    def _settings(self, header: Header | None, jobs: int) -> _Settings:
        return _Settings(header, self.deadline, jobs, self.stopped)

    def _solve(self, part: _Part, units: list[_Unit]) -> None:
        search = _HeaderSearch(part.raw, _share(self.deadline, 10))
        fix, choice, proven = None, [], False
        for candidate in search.candidates:
            header = Header.parse(candidate.content)
            assert header is not None
            _check_size(header)
            found, stream = _solve_picture(units, self._settings(header, self.jobs))
            if fix is None or len(found) > len(choice) or stream:
                fix, choice, proven = candidate, found, stream is not None
            if stream:
                break
        if not proven and not search.solved:
            found, stream = _solve_picture(units, self._settings(None, 1))
            sized = next(search.by_size(stream.size), None) if stream else None
            if sized:
                fix = sized
                header = Header.parse(sized.content)
                assert header is not None
                _check_size(header)
                choice, stream = _solve_picture(units, self._settings(header, self.jobs))
                proven = stream is not None
            elif fix is None:
                choice = found
        self.solved_picture = True
        header = Header.parse(fix.content) if fix else None
        self._apply_picture(units, choice, proven, header)
        if not proven and len(choice) == len(units):
            # Every chunk seems right, but the picture is not. Some CRC may fit by accident.
            index = max(range(len(units)), key=lambda index: choice[index].chance)
            if choice[index].chance > _MAX_CHANCE:
                front = b"".join(chosen.content for chosen in choice[:index])
                self._hand_over(units[index].parts[0], front, units[index + 1 :], header)
        if fix is None:
            self.unsolved.append(part.region)
        else:
            self.edits += _moved(fix.edits, part.region.offset)
            self._around(part, fix)

    def _apply_picture(
        self, units: list[_Unit], choice: list[ChunkFix], proven: bool, header: Header | None
    ) -> None:
        for index, unit in enumerate(units):
            if unit.healthy:
                continue
            part = unit.parts[0]
            fix = choice[index] if index < len(choice) else None
            if index > len(choice):  # behind the first unsolved part only the CRC can tell
                share = _share(self.deadline, len(units) - index)
                fix = next(fix_chunk(part.raw, b"IDAT", share), None)
            if fix is None:
                self.unsolved.append(part.region)
                front = b"".join(chosen.content for chosen in choice[:index])
                edits = _moved(self._salvaged(unit, header, front), part.region.offset)
                if index == len(choice):
                    self._hand_over(part, front, units[index + 1 :], header)
                    self.rough = edits
                self.edits += edits
                continue
            unsure = not proven and fix.chance > _MAX_CHANCE
            edits = _moved(fix.edits, part.region.offset, probable=unsure)
            if proven:
                edits = [self._proven(edit, part.region) for edit in edits]
            elif any(edit.reason == "crc" for edit in edits):
                self.unsolved.append(part.region)
            self.edits += edits
            self._around(part, fix)

    def _hand_over(
        self, part: _Part, front: bytes, later: list[_Unit], header: Header | None
    ) -> None:
        many = _many_pieces(part.raw, front, _Settings(header, math.inf, 1, never))
        if many:
            frame, problem = many
            behind = b"".join(other.raw[8:-4] for unit in later for other in unit.parts)
            healthy = list(takewhile(lambda unit: unit.healthy, later))
            problem.behind = b"".join(o.raw[8:-4] for unit in healthy for o in unit.parts)
            problem.final = len(healthy) == len(later)
            self.puzzle = Puzzle(part.region.offset + frame.body, problem, behind, part.region)

    @staticmethod
    def _proven(edit: Edit, region: Region) -> Edit:
        """The picture is right. Only at the ends of its chunks another one may be lost."""
        inside = edit.offset >= region.offset + 8
        inside &= edit.offset + edit.length <= region.offset + region.length - 4
        if edit.reason != "damaged-chunk":
            return replace(edit, evidence=Evidence.CERTAIN)
        return replace(edit, reason="junk", evidence=Evidence.CERTAIN) if inside else edit

    @staticmethod
    def _salvaged(unit: _Unit, header: Header | None, front: bytes) -> tuple[Edit, ...]:
        """Use the deletions that seemed right only if more can be unpacked with them."""
        raw = unit.parts[0].raw
        plain, better = _salvage(raw, ()), _salvage(raw, unit.deletions)

        def unpacked(edits: tuple[Edit, ...]) -> int:
            stream = StreamCheck(header)
            stream.feed(front)
            content = apply_edits(raw, edits)[8:-4]
            for start in range(0, len(content), _MIN_STEP // 64):
                if not stream.feed(content[start : start + _MIN_STEP // 64]):
                    break
            return stream.size

        if not unit.deletions or unpacked(better) < unpacked(plain):
            return plain
        return better

    def _result(self) -> RepairResult:
        if self.puzzle:
            region, rough = self.puzzle.region, {id(edit) for edit in self.rough}
            others = tuple(
                edit
                for edit in self.edits
                if id(edit) not in rough
                and (
                    edit.offset + edit.length <= region.offset
                    or edit.offset >= region.offset + region.length
                )
            )
            self.puzzle = replace(self.puzzle, others=others)
        return _judged(self.data, self.edits, self.unsolved)


def _judged(data: bytes, edits: Iterable[Edit], unsolved: Iterable[Region]) -> RepairResult:
    edits = _merged(edits)
    unsolved = tuple(sorted(unsolved, key=lambda region: region.offset))
    repaired = apply_edits(data, edits)
    outcome, passed, total = verify(repaired)
    unsure = any(edit.evidence is not Evidence.CERTAIN for edit in edits)
    if outcome is Outcome.VERIFIED and (unsure or unsolved):
        outcome = Outcome.OPENS
    return RepairResult(outcome, repaired, edits, unsolved, passed, total)


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a PNG file. The deadline is a value of `time.monotonic()`.

    With more than one job, difficult searches use as many processes.
    """
    return repair_with_puzzle(data, deadline, jobs)[0]


def repair_with_puzzle(
    data: bytes, deadline: float, jobs: int = 1, stopped: Callable[[], bool] = never
) -> tuple[RepairResult, Puzzle | None]:
    """The same, and what a person could help with if the repair is not complete.

    `stopped` is asked again and again whether to end before the deadline.
    """
    if found := _without_repeats(data, deadline, jobs, stopped):
        return found, None
    work = _Repair(data, deadline, jobs, stopped)
    result = work.run()
    return result, None if result.outcome is Outcome.VERIFIED else work.puzzle


def _without_repeats(
    data: bytes, deadline: float, jobs: int, stopped: Callable[[], bool]
) -> RepairResult | None:
    """The repair if junk that repeats itself is left out first, but only if it is proven."""
    limit = time.monotonic() + _REPEATS_SHARE * max(0.0, deadline - time.monotonic())

    def late() -> bool:
        return stopped() or time.monotonic() > limit

    left_out = repeated_junk(data, late)
    if not left_out:
        return None
    try:
        result = _Repair(remove(data, left_out), limit, jobs, stopped).run()
    except NeedFixError:  # the size can be wrong if something healthy was left out
        return None
    if result.outcome is not Outcome.VERIFIED:
        return None
    return replace(result, edits=_merged(translated(result.edits, left_out)))


def repaired_so_far(
    data: bytes, result: RepairResult, puzzle: Puzzle, deletions: Deletions
) -> RepairResult:
    """The result with other deletions in the chunk of the puzzle, without any search."""
    region = puzzle.region
    raw = data[region.offset : region.offset + region.length]
    rough = _moved(_salvage(raw, deletions), region.offset)
    return _judged(data, [*puzzle.others, *rough], result.unsolved)
