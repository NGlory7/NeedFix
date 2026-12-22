"""Repair a whole PNG file and prove the result."""

import io
import re
import time
import warnings
import zlib
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from itertools import islice

from PIL import Image

from needfix import messages
from needfix.crc import Deletions, remove
from needfix.edits import Edit, EditKind, Evidence, apply_edits, rewrite
from needfix.files import NeedFixError
from needfix.formats.base import Outcome, Region, RepairResult
from needfix.formats.png import SIGNATURE, analyze
from needfix.formats.png_chunk import ChunkFix, Frame, fix_chunk, frames
from needfix.formats.png_many import ManyPieces, near_to_far
from needfix.formats.png_picture import Layout
from needfix.formats.png_stream import PIXEL_FORMATS, Header, StreamCheck, has_a_row
from needfix.identify import SIGNATURES, FileType, match_signature

MAX_PIXELS = 100_000_000
_IEND = b"\0\0\0\0IEND\xae\x42\x60\x82"
_LONG_HEAD = 256
_SMALLEST_HEADER = 17  # the content and the CRC
_MAX_HEADERS = 20
_EXACT_SHARE = 10
"""The search for few pieces gets this part of the time when there may be many."""
_MIN_STEP = 4096
_FEWEST_FOR_MANY = 3
_MAX_STREAMS = 64
_SPLIT_NAME = re.compile(
    b"|".join(
        name[:cut] + b".{1,64}?" + name[cut:] for name in (b"IDAT", b"IEND") for cut in (1, 2, 3)
    ),
    re.DOTALL,
)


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


def _header_fix(frame_edits: tuple[Edit, ...], body: int, old: bytes, new: bytes) -> ChunkFix:
    """Replace the bytes that differ between two contents of the header."""
    edits = list(frame_edits)
    start = 0
    while start < len(old):
        end = start
        while end < len(old) and old[end] != new[end]:
            end += 1
        if end > start:
            edits.append(Edit.replace(body + start, new[start:end], "header", Evidence.CERTAIN))
        start = end + 1
    return ChunkFix(b"IHDR", new, tuple(edits), len(edits))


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
                yield _header_fix(frame.edits, frame.body, old, new)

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
                    yield _header_fix(frame.edits, frame.body, old, new)
        intact = Header.parse(old)
        if intact and intact.total == total:
            right = zlib.crc32(b"IHDR" + old).to_bytes(4)
            crc = Edit.replace(len(self._raw) - 4, right, "crc", Evidence.PROBABLE)
            yield ChunkFix(b"IHDR", old, (*frame.edits, crc), frame.pieces)


# --- picture data ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Part:
    """A chunk with the junk around it."""

    region: Region
    raw: bytes
    expected: bytes | None


def _picture_fixes(raw: bytes, reach: int | None, deadline: float) -> Iterator[ChunkFix]:
    """Every repair of a picture chunk. `reach` is the most that can be unpacked as it is."""
    windows = None if reach is None else near_to_far(reach)
    yield from fix_chunk(raw, b"IDAT", deadline, windows)
    # Perhaps only the CRC was overwritten. The checksum of the picture data decides.
    for frame in frames(raw, b"IDAT"):
        content = raw[frame.body : -4]
        if len(content) == frame.length:
            right = zlib.crc32(b"IDAT" + content).to_bytes(4)
            crc = Edit.replace(len(raw) - 4, right, "crc", Evidence.PROBABLE)
            yield ChunkFix(b"IDAT", content, (*frame.edits, crc), frame.pieces)


@dataclass(frozen=True, slots=True)
class _Settings:
    """What stays the same for all picture data. The header is None when it is unknown."""

    header: Header | None
    deadline: float
    jobs: int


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

    def _search(self) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        many = self._many_pieces()
        yield from self._few_pieces(_EXACT_SHARE if many else 1)
        if many is None:
            return
        frame, problem = many
        search = problem.search(self._settings.jobs)
        for deletions in search:
            content = remove(problem.body, deletions)
            after = self._stream.copy()
            if after.feed(content):
                cuts = (
                    Edit.delete(frame.body + offset, length, "junk", Evidence.CERTAIN)
                    for offset, length in deletions
                )
                pieces = frame.pieces + len(deletions)
                yield ChunkFix(b"IDAT", content, (*frame.edits, *cuts), pieces), after
        if search.best:
            self._unit.deletions = search.best.deletions

    def _many_pieces(self) -> tuple[Frame, ManyPieces] | None:
        """The problem for the search by the picture, if it can be used here."""
        header, raw = self._settings.header, self._raw
        layout = Layout.of(header) if header else None
        frame = next(frames(raw, b"IDAT"), None)
        if header is None or layout is None or frame is None:
            return None
        body = raw[frame.body : -4]
        surplus = len(body) - frame.length
        if surplus < _FEWEST_FOR_MANY:
            return None
        crc = int.from_bytes(raw[-4:])
        return frame, ManyPieces(
            header, layout, self._front, body, surplus, b"IDAT", crc, self._settings.deadline
        )

    def _few_pieces(self, share: int) -> Iterator[tuple[ChunkFix, StreamCheck]]:
        raw, deadline = self._raw, _share(self._settings.deadline, share)
        body = raw[8:-4]
        starts, reach = [0], None
        streams = [self._stream]  # item i has unpacked body[:starts[i]]
        if raw[4:8] == b"IDAT":
            step = max(_MIN_STEP, len(body) // _MAX_STREAMS)
            streams, reach = self._stream.along(body, step)
            starts = [index * step for index in range(len(streams))]
        for fix in _picture_fixes(raw, reach, deadline):
            # Continue from the last stream in front of the first change.
            index = bisect_right(starts, fix.untouched) - 1
            after = streams[index].copy()
            if after.feed(fix.content[starts[index] :]):
                yield fix, after
            if time.monotonic() > deadline:
                return


def _units(parts: Iterable[_Part]) -> list[_Unit]:
    units: list[_Unit] = []
    for part in parts:
        if part.region.healthy and units and units[-1].healthy:
            units[-1] = _Unit([*units[-1].parts, part], True)
        else:
            units.append(_Unit([part], part.region.healthy))
    return units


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

    options = [follow(StreamCheck(settings.header))] if units else []
    while options:
        found = next(options[-1], None) if time.monotonic() < settings.deadline else None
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


def _hidden_start(raw: bytes) -> int | None:
    """Find a chunk with a split name at the end of a damaged one."""
    for match in _SPLIT_NAME.finditer(raw, 12):
        start = match.start() - 4
        name = b"IDAT" if match[0].endswith((b"DAT", b"AT", b"T")) else b"IEND"
        length = int.from_bytes(raw[start : start + 4])
        end = match.end() + length + 4
        if end > len(raw) or (name == b"IDAT" and end != len(raw)):
            continue
        crc = zlib.crc32(raw[match.end() : end - 4], zlib.crc32(name))
        if crc == int.from_bytes(raw[end - 4 : end]):
            return start
    return None


def _split_off_hidden(data: bytes, regions: Iterable[Region]) -> Iterator[Region]:
    for region in regions:
        found = []
        while not region.healthy and region.label != "trailing":
            start = _hidden_start(data[region.offset : region.offset + region.length])
            if start is None:
                break
            length = region.length - start
            found.append(Region("unknown", region.offset + start, length, False, None))
            region = replace(region, length=start, surplus=None)
        yield region
        yield from reversed(found)


def _parts(data: bytes) -> tuple[int, list[_Part]]:
    """The end of the signature and the chunks behind it."""
    head, *regions = analyze(data).regions
    end = head.length
    if all(region.label != "IHDR" for region in regions):
        end, regions = _split_off_header(data, end, regions)
    regions = list(_split_off_hidden(data, regions))
    parts = []
    for index, region in enumerate(regions):
        label = region.label.split()[0]
        expected = None if label == "unknown" else label.encode()
        if index == 0 and label == "unknown":
            expected = b"IHDR"
        raw = data[region.offset : region.offset + region.length]
        parts.append(_Part(region, raw, expected))
    return end, parts


def _moved(edits: Iterable[Edit], offset: int, probable: bool = False) -> list[Edit]:
    """The edits counted from the start of the file."""
    moved = [replace(edit, offset=edit.offset + offset) for edit in edits]
    return [replace(e, evidence=Evidence.PROBABLE) for e in moved] if probable else moved


def _merged(edits: list[Edit]) -> tuple[Edit, ...]:
    """In order, with insertions at the same place joined to one."""
    result: list[Edit] = []
    for edit in sorted(edits, key=lambda edit: (edit.offset, edit.length)):
        last = result[-1] if result else None
        if last and last.kind is edit.kind is EditKind.INSERT and last.offset == edit.offset:
            result[-1] = replace(edit, data=last.data + edit.data)
        else:
            result.append(edit)
    return tuple(result)


class _Repair:
    """Collects the edits and the parts that could not be solved."""

    def __init__(self, data: bytes, deadline: float, jobs: int) -> None:
        self.data = data
        self.deadline = deadline
        self.jobs = jobs
        self.edits: list[Edit] = []
        self.unsolved: list[Region] = []
        self.header: _Part | None = None
        self.picture: list[_Part] = []
        self.has_end = False

    def run(self) -> RepairResult:
        end, parts = _parts(self.data)
        self.edits += signature_edits(self.data[:end])
        for index, part in enumerate(parts):
            if part.expected == b"IHDR" and self.header is None:
                self.header = part
            elif part.expected == b"IDAT":
                self.picture.append(part)
            elif part.expected == b"trailing":
                self._delete(part, "trailing", Evidence.CERTAIN)
            else:
                self._other(part, last=index == len(parts) - 1)
        if self.header is None or not self.picture:
            return RepairResult(Outcome.FAILED, self.data, (), tuple(self._damaged(parts)), 0, 0)
        needs_proof = any(edit.evidence is Evidence.PROBABLE for edit in self.edits)
        needs_proof |= self._header_and_picture(self.header)
        if not self.has_end:
            self.edits.append(Edit.insert(len(self.data), _IEND, "iend", Evidence.CERTAIN))
        return self._result(needs_proof)

    @staticmethod
    def _damaged(parts: list[_Part]) -> list[Region]:
        return [part.region for part in parts if not part.region.healthy]

    def _delete(self, part: _Part, reason: str, evidence: Evidence) -> None:
        region = part.region
        self.edits.append(Edit.delete(region.offset, region.length, reason, evidence))

    def _other(self, part: _Part, last: bool) -> None:
        """Repair a chunk that is neither the header nor picture data."""
        self.has_end |= part.expected == b"IEND"
        if part.region.healthy:
            return
        offset = part.region.offset
        fixes = list(islice(fix_chunk(part.raw, part.expected, _share(self.deadline, 10)), 2))
        if fixes and fixes[0].name == b"IDAT":
            self.picture.append(replace(part, expected=b"IDAT"))
        elif fixes:
            self.has_end |= fixes[0].name == b"IEND"
            unsure = len(fixes) == 2 and fixes[0].pieces == fixes[1].pieces
            self.edits += _moved(fixes[0].edits, offset, probable=unsure)
        elif part.expected is None and last and not self.has_end:
            self.has_end = True
            self.edits += _moved(next(fix_chunk(part.raw, b"IEND", 0)).edits, offset)
        elif part.expected is not None and part.expected[:1].isupper():
            self._keep_damaged(part, part.expected)
        else:
            # Pictures open without such a chunk, but not with a damaged one.
            self._delete(part, "damaged-chunk", Evidence.PROBABLE)
            if part.expected is None:
                self.unsolved.append(part.region)

    def _keep_damaged(self, part: _Part, name: bytes) -> None:
        self.unsolved.append(part.region)
        frame = next(frames(part.raw, name), None)
        if frame and len(part.raw) - 4 - frame.body == frame.length:
            right = zlib.crc32(name + part.raw[frame.body : -4]).to_bytes(4)
            crc = Edit.replace(len(part.raw) - 4, right, "crc", Evidence.PROBABLE)
            self.edits += _moved((*frame.edits, crc), part.region.offset)

    def _header_and_picture(self, part: _Part) -> bool:
        """Repair the header and the picture data, which confirm each other.

        Returns whether the header is only probably right.
        """
        units = _units(self.picture)
        search = _HeaderSearch(part.raw, _share(self.deadline, 10))
        fix, choice, proven = None, [], False
        for candidate in search.candidates:
            header = Header.parse(candidate.content)
            assert header is not None
            _check_size(header)
            found, stream = _solve_picture(units, _Settings(header, self.deadline, self.jobs))
            if fix is None or len(found) > len(choice) or stream:
                fix, choice, proven = candidate, found, stream is not None
            if stream:
                break
        if not proven and not search.solved:
            found, stream = _solve_picture(units, _Settings(None, self.deadline, 1))
            sized = next(search.by_size(stream.size), None) if stream else None
            if sized:
                fix = sized
                header = Header.parse(sized.content)
                assert header is not None
                _check_size(header)
                choice, stream = _solve_picture(units, _Settings(header, self.deadline, self.jobs))
                proven = stream is not None
            elif fix is None:
                choice = found
        if fix is None:
            self.unsolved.append(part.region)
        else:
            self.edits += _moved(fix.edits, part.region.offset)
        self._apply_picture(units, choice, proven)
        return fix is not None and any(e.evidence is Evidence.PROBABLE for e in fix.edits)

    def _apply_picture(self, units: list[_Unit], choice: list[ChunkFix], proven: bool) -> None:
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
                self.edits += _moved(_salvage(part.raw, unit.deletions), part.region.offset)
                continue
            edits = _moved(fix.edits, part.region.offset, probable=not proven and fix.pieces > 1)
            if proven:
                edits = [replace(edit, evidence=Evidence.CERTAIN) for edit in edits]
            elif any(edit.reason == "crc" for edit in edits):
                self.unsolved.append(part.region)
            self.edits += edits

    def _result(self, needs_proof: bool) -> RepairResult:
        edits = _merged(self.edits)
        repaired = apply_edits(self.data, edits)
        outcome, passed, total = verify(repaired)
        if outcome is Outcome.VERIFIED and (needs_proof or self.unsolved):
            outcome = Outcome.OPENS
        unsolved = tuple(sorted(self.unsolved, key=lambda region: region.offset))
        return RepairResult(outcome, repaired, edits, unsolved, passed, total)


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a PNG file. The deadline is a value of `time.monotonic()`.

    With more than one job, difficult searches use as many processes.
    """
    return _Repair(data, deadline, jobs).run()
