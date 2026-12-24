"""Repair everything in front of the scan of a JPEG file.

The segments follow each other without gaps, and most of them have strict rules. So after
the right deletion a damaged stretch can be read as whole segments again. What the rules
leave open is decided by trying to read the scan.
"""

import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from math import log

from needfix.edits import Edit, Evidence, rewrite
from needfix.formats.base import Region
from needfix.formats.jpeg import (
    FRAMES,
    START,
    Frame,
    Segment,
    fits,
    is_marker,
    quantisers_in,
    read_frame,
    segments,
    tables_in,
)
from needfix.formats.jpeg_alarm import misfit_of_rows
from needfix.formats.jpeg_scan import Layout, overview, unstuffed
from needfix.identify import SIGNATURES, FileType, Signature

_LONGEST_JUNK = 64
_LONG_STRETCH = 4096
"""In a longer stretch only its beginning matters, because no other content is so long."""
_OPEN_STRETCH = 1200
"""How much is looked at if it is not known where the scan starts."""
_SOS, _DHT, _DQT, _APP0, _COM = 0xDA, 0xC4, 0xDB, 0xE0, 0xFE
_OPTIONAL = frozenset({0, _COM, *range(0xE0, 0xF0)})
"""Segments that a picture can do without, and those that nobody knows."""
_MOST_TRIED = 24
_SAMPLE = 6000  # bytes of the scan that are read to try a header
_LARGE_SAMPLE = 60_000
_WRONG, _UNREADABLE = 1000.0, 1e6
_COST_OF_A_BYTE = 0.5
_BIGGEST_STEP = 11
_BIGGEST_DETAIL = 10
_JFIF: Signature = (*b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01", *[None] * 6, 0, 0)
_EXIF: Signature = SIGNATURES[FileType.JPEG][1]
_NAMES = (b"JFIF", b"JFXX", b"AVI1")
_TABLE_FIRST = b"\xff\xd8\xff\xdb"

# The tables that the JPEG standard suggests, in the order in which files store them.
_BRIGHTNESS = bytes.fromhex(
    "100b0c0e0c0a100e0d0e1211101318281a181616183123251d283a333d3c3933"
    "383740485c4e404457453738506d51575f626768673e4d71797064785c656763"
)
_COLOUR = bytes.fromhex("1112121815182f1a1a2f63423842") + b"\x63" * 50


@dataclass(frozen=True, slots=True)
class HeaderFix:
    """The edits in front of the scan, and what the header says after them."""

    edits: tuple[Edit, ...]
    frame: Frame | None
    start: int
    """Where the scan starts in the damaged file."""
    unsolved: tuple[Region, ...]


@dataclass(frozen=True, slots=True)
class _Way:
    """One way to read a damaged stretch: its new bytes and where it ends in the file."""

    cost: float
    data: bytes
    edits: tuple[Edit, ...]
    end: int


@cache
def _usual_quantisers() -> frozenset[bytes]:
    """The tables that most programs calculate for the qualities from 1 to 100."""
    tables = set()
    for quality in range(1, 101):
        scale = 5000 // quality if quality < 50 else 200 - 2 * quality
        for table in (_BRIGHTNESS, _COLOUR):
            tables.add(bytes(min(255, max(1, (step * scale + 50) // 100)) for step in table))
    return frozenset(tables)


def _parsed(data: bytes, open_end: bool) -> tuple[int, list[tuple[int, bytes]]] | None:
    """Read whole segments up to the end of the data, or up to the scan."""
    found, position = [], 0
    while position < len(data):
        while data[position : position + 2] == b"\xff\xff":
            position += 1
        length = int.from_bytes(data[position + 2 : position + 4])
        end = position + 2 + length
        if length < 2 or end > len(data) or not is_marker(data, position):
            return None
        marker, content = data[position + 1], data[position + 4 : end]
        if fits(marker, content) is False:
            return None
        found.append((marker, content))
        position = end
        if marker == _SOS:
            return (position, found) if open_end or position == len(data) else None
    return None if open_end else (position, found)


def _cost(found: Sequence[tuple[int, bytes]]) -> float:
    """How unusual the contents of some segments are."""
    cost = 0.0
    for marker, content in found:
        if marker == _DQT:
            for table in (quantisers_in(content) or {}).values():
                cost += _cost_of_quantiser(table)
        elif marker == _DHT:
            for number, codes in (tables_in(content) or {}).items():
                if number >> 4:
                    wrong = sum(
                        s not in (0x00, 0xF0) and not 1 <= s & 15 <= _BIGGEST_DETAIL
                        for s in codes.symbols
                    )
                else:
                    wrong = sum(symbol > _BIGGEST_STEP for symbol in codes.symbols)
                cost += _WRONG * wrong
        elif marker == _APP0 and content.startswith(b"JFIF\0"):
            cost += (content[5] != 1) + (content[7] > 2)
        elif marker == _APP0 and len(content) == 14 and content[:4] not in _NAMES:
            cost += 5
        elif marker in FRAMES:
            parts = [content[i : i + 3] for i in range(6, len(content), 3)]
            factors = [f for part in parts for f in (part[1] >> 4, part[1] & 15)]
            wrong = content[0] != 8 or not any(content[1:3]) or not any(content[3:5])
            wrong |= len({part[0] for part in parts}) < len(parts)
            wrong |= not all(1 <= factor <= 4 for factor in factors)
            wrong |= any(part[2] > 3 for part in parts)
            cost += _WRONG * wrong + (parts[0][0] > 1)
            # The scan does not tell where in its last units the picture ends.
            sides = int.from_bytes(content[1:3]), int.from_bytes(content[3:5])
            cost += sum(0.1 for side in sides if side % 8 and side % 10)
        elif 0xC0 <= marker <= 0xCF:
            cost += _WRONG  # for a kind of coding that hardly any file uses
        elif marker == _SOS:
            cost += 10 * (content[-3:] != b"\x00\x3f\x00")
    return cost


def _cost_of_quantiser(table: bytes) -> float:
    if len(table) > 64:  # numbers of two bytes
        table = bytes(min(255, int.from_bytes(table[i : i + 2])) for i in range(0, 128, 2))
    if table in _usual_quantisers():
        return 0.0
    if 0 in table:
        return _WRONG
    jumps = sum(abs(a - b) for a, b in zip(table, table[1:], strict=False))
    return 1 + jumps / 100


class _HeaderRepair:
    def __init__(self, data: bytes, deadline: float) -> None:
        self._data = data
        self._deadline = deadline
        self._found, self._start = segments(data)
        self._edits: list[Edit] = []
        self._unsolved: list[Region] = []

    def run(self) -> HeaderFix:
        """Repair every damaged stretch between two healthy segments."""
        done: list[list[_Way]] = []
        for begin, end, healthy, open_end in self._stretches():
            raw = self._data[begin:end]
            if healthy:
                done.append([_Way(0.0, raw, (), end)])
                continue
            ways = self._sorted_ways(begin, raw, open_end)
            damaged = [s for s in self._found if begin <= s.begin < end and not s.healthy]
            if ways or len(damaged) < 2 or not begin:
                done.append(ways or [self._without_a_way(begin, raw, open_end)])
                continue
            # Several pieces of junk in neighbouring segments. Look at each one alone.
            for segment in damaged:
                still_open = open_end and segment is damaged[-1]
                raw = self._data[segment.begin : end if still_open else segment.end]
                ways = self._sorted_ways(segment.begin, raw, still_open)
                done.append(ways or [self._without_a_way(segment.begin, raw, still_open)])
        chosen = self._chosen(done)
        header = b"".join(way.data for way in chosen)
        edits = tuple(edit for way in chosen for edit in way.edits)
        start = chosen[-1].end if chosen else self._start
        return HeaderFix(edits, read_frame(segments(header)[0]), start, tuple(self._unsolved))

    def _sorted_ways(self, begin: int, raw: bytes, open_end: bool) -> list[_Way]:
        """The different ways to read a stretch, the most usual one first."""
        ways = sorted(self._ways(begin, raw, open_end), key=lambda way: way.cost)
        return _distinct(ways)

    def _stretches(self) -> Iterator[tuple[int, int, bool, bool]]:
        """Begin and end of what is healthy and what is not, and whether the end is open.

        The start marker belongs to the first segment, because they are damaged together.
        """
        data, found = self._data, self._found
        if not found:
            yield 0, min(len(data), _OPEN_STRETCH), False, True
            return
        begin, healthy = 0, data.startswith(START) and found[0].healthy
        if healthy and _has_wrong_name(data):
            yield 0, found[0].end, False, False
            begin, found = found[0].end, found[1:]
        for number, segment in enumerate(found):
            if segment.healthy != healthy and (number or not data.startswith(START)):
                if segment.begin > begin:
                    yield begin, segment.begin, healthy, False
                begin = segment.begin
            healthy = segment.healthy
        last = found[-1]
        if healthy or (last.marker == _SOS and last.surplus is not None):
            yield begin, self._start, healthy, False
        else:
            yield begin, min(len(data), begin + _OPEN_STRETCH), False, True

    def _ways(self, begin: int, raw: bytes, open_end: bool) -> Iterator[_Way]:
        """All ways to read a stretch after one deletion."""
        head = begin == 0
        fixed = START if head else b""
        if not head or raw.startswith(START) or not open_end:
            yield from self._after_deletion(begin, raw, fixed, open_end)
        if head and not open_end:
            yield from _known_heads(raw)

    def _after_deletion(
        self, begin: int, raw: bytes, fixed: bytes, open_end: bool
    ) -> Iterator[_Way]:
        whole = self._way(begin, raw, 0, 0, fixed, open_end)
        if whole:
            yield whole
        stop = len(raw)
        if stop > _LONG_STRETCH:
            stop = 8
        for length in range(1, min(_LONGEST_JUNK, len(raw)) + 1):
            if time.monotonic() > self._deadline:
                return
            for offset in range(min(stop, len(raw) - length + 1)):
                if offset and raw[offset - 1] == raw[offset + length - 1]:
                    continue  # the same bytes are left as one place earlier
                way = self._way(begin, raw, offset, length, fixed, open_end)
                if way:
                    yield way

    def _way(
        self, begin: int, raw: bytes, offset: int, length: int, fixed: bytes, open_end: bool
    ) -> _Way | None:
        new = raw[:offset] + raw[offset + length :]
        if not new.startswith(fixed):
            return None
        parsed = _parsed(new[len(fixed) :], open_end)
        if parsed is None:
            return None
        size, found = parsed
        size += len(fixed)
        edits: tuple[Edit, ...] = ()
        if length and offset < size:
            edits = (Edit.delete(begin + offset, length, "junk", Evidence.PROBABLE),)
            end = begin + size + length
        elif length:
            return None  # the deletion is behind the header
        else:
            end = begin + size
        # Of two equal ways the one that takes less away is more likely.
        return _Way(_cost(found) + _COST_OF_A_BYTE * length, new[:size], edits, end)

    def _without_a_way(self, begin: int, raw: bytes, open_end: bool) -> _Way:
        """Leave out what a picture does not need, and leave everything else as it is."""
        end = begin + len(raw)
        inside = [s for s in self._found if s.begin < end and s.end > begin and not s.healthy]
        if begin == 0 and not open_end:
            edits = rewrite(raw[:2], START, "signature", Evidence.CERTAIN)
            if len(raw) > 2:
                edits += (Edit.delete(2, len(raw) - 2, "damaged-chunk", Evidence.PROBABLE),)
            return _Way(0.0, START, edits, end)
        if all(s.marker in _OPTIONAL for s in inside) and not open_end:
            edit = Edit.delete(begin, len(raw), "damaged-chunk", Evidence.PROBABLE)
            return _Way(0.0, b"", (edit,), end)
        self._unsolved.append(Region(_label(inside), begin, len(raw), False, None))
        return _Way(0.0, raw, (), self._start if open_end else end)

    def _chosen(self, done: list[list[_Way]]) -> list[_Way]:
        """Try the scan with the ways that the rules leave open."""
        chosen = [ways[0] for ways in done]
        for _ in range(2 if sum(len(ways) > 1 for ways in done) > 1 else 1):
            for number, ways in enumerate(done):
                if len(ways) == 1 or time.monotonic() > self._deadline:
                    continue
                ratings, tried = [], 0
                for way in ways:
                    trial = [*chosen[:number], way, *chosen[number + 1 :]]
                    ratings.append(self._try(trial))
                    tried += ratings[-1] < _UNREADABLE
                    if tried == _MOST_TRIED or time.monotonic() > self._deadline:
                        break
                best = min(range(len(ratings)), key=lambda n: (ratings[n] + ways[n].cost, n))
                chosen[number] = ways[best]
        return chosen

    def _try(self, chosen: list[_Way]) -> float:
        """How badly the scan can be read with a header."""
        frame = read_frame(segments(b"".join(way.data for way in chosen))[0])
        if frame is None or frame.too_large:
            return 10 * _UNREADABLE
        if not frame.readable:
            return _UNREADABLE if not frame.progressive else 0.0
        start = chosen[-1].end

        layout = Layout(frame)
        sample = self._data[start : start + _LARGE_SAMPLE]
        if frame.interval:
            # One part is enough to see whether the tables are right.
            clean = unstuffed(sample, frame.interval, layout.units)
            starts = [place for place in clean.starts if place < len(clean.data)]
            view = overview(layout, clean.data, starts)
            return 100.0 * sum(block < layout.kinds * layout.part for block in view.impossible)
        raw = unstuffed(sample).data
        rating = 100.0 * len(overview(layout, raw[:_SAMPLE]).impossible)
        if rating < _WRONG:
            view = overview(layout, raw)
            rating += 100 * misfit_of_rows(view)
            # The size of the picture says how many units the whole scan has to have.
            share = len(raw) / max(1, len(self._data) - start)
            units = len(view.values) / layout.kinds / min(1.0, share)
            rating += _WRONG * abs(log(max(1.0, units) / layout.units))
        return rating


def _label(inside: Sequence[Segment]) -> str:
    return next((s.label for s in inside if s.marker not in _OPTIONAL), "unknown")


def _distinct(ways: Sequence[_Way]) -> list[_Way]:
    """The first way to every result."""
    seen: dict[tuple[bytes, int], _Way] = {}
    for way in ways:
        seen.setdefault((way.data, way.end), way)
    return [*seen.values()]


def _known_heads(raw: bytes) -> Iterator[_Way]:
    """The beginning of the file, if some of its bytes were changed.

    A header of the usual kind has so many fixed bytes that the rest can be guessed.
    """
    for way in (_like(raw, _JFIF, len(_JFIF)), _exif(raw), _table_first(raw)):
        if way:
            yield way
    if len(raw) < len(_JFIF):
        edits = rewrite(raw, START, "signature", Evidence.CERTAIN)
        yield _Way(_WRONG / 10 + len(raw), START, edits, len(raw))


def _like(raw: bytes, signature: Signature, size: int) -> _Way | None:
    """Fill in the fixed bytes after the deletion that leaves the most of them right."""
    surplus = len(raw) - size
    if not 0 <= surplus <= _LONGEST_JUNK:
        return None
    best: tuple[int, bytes] | None = None
    for offset in range(size + 1 if surplus else 1):
        kept = raw[:offset] + raw[offset + surplus :]
        wrong = sum(b is not None and a != b for a, b in zip(kept, signature, strict=False))
        if best is None or wrong < best[0]:
            best = wrong, kept
    if best is None or best[0] > sum(byte is not None for byte in signature) // 2:
        return None
    wrong, kept = best
    new = bytes(
        a if b is None else b for a, b in zip(kept, (*signature, *[None] * size), strict=False)
    )
    return _Way(float(wrong), new, rewrite(raw, new, "signature", Evidence.CERTAIN), len(raw))


def _exif(raw: bytes) -> _Way | None:
    """The length of the first segment follows from where the next one starts."""
    if len(raw) < 20 or len(raw) - 4 > 0xFFFF:
        return None
    way = _like(raw[:10], _EXIF, 10)
    if way is None:
        return None
    length = len(raw) - 4
    head = way.data[:4] + length.to_bytes(2) + way.data[6:]
    if raw[4:6] != head[4:6] and int.from_bytes(raw[4:6]) < length:
        return None  # rather junk inside the segment
    edits = rewrite(raw[:10], head, "signature", Evidence.CERTAIN)
    return _Way(way.cost, head + raw[10:], edits, len(raw))


def _table_first(raw: bytes) -> _Way | None:
    length = len(raw) - 4
    content = b"\0" + raw[7:]
    if not 0 < length <= 0xFFFF or not fits(_DQT, content):
        return None
    head = _TABLE_FIRST + length.to_bytes(2) + b"\0"
    wrong = sum(a != b for a, b in zip(raw, head, strict=False))
    if wrong > 4:
        return None
    edits = rewrite(raw[:7], head, "signature", Evidence.CERTAIN)
    return _Way(wrong + _cost([(_DQT, content)]), head + raw[7:], edits, len(raw))


def repair_header(data: bytes, deadline: float) -> HeaderFix:
    """Repair everything in front of the scan until the deadline."""
    found, start = segments(data)
    healthy = data.startswith(START) and found and all(segment.healthy for segment in found)
    if healthy and not _has_wrong_name(data):
        return HeaderFix((), read_frame(found), start, ())
    return _HeaderRepair(data, deadline).run()


def _has_wrong_name(data: bytes) -> bool:
    """Whether everything of the usual first segment is right but its name."""
    other = [byte for place, byte in enumerate(_JFIF) if not 6 <= place < 10]
    start = [byte for place, byte in enumerate(data[: len(_JFIF)]) if not 6 <= place < 10]
    same = all(b is None or a == b for a, b in zip(start, other, strict=False))
    return same and len(start) == len(other) and data[6:10] not in _NAMES
