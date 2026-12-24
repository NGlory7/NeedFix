"""Find healthy and damaged segments in a JPEG file.

A segment is a marker of two bytes, a length of two bytes that counts itself, and the
content. The last one is followed by the scan, the compressed picture, which has neither a
length nor a checksum and ends with a marker of its own.
"""

import re
import struct
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import accumulate

from needfix.formats.base import MAX_PIXELS

START = b"\xff\xd8"
END = b"\xff\xd9"
_SOF, _DHT, _SOS, _DQT, _DRI, _APP0 = 0xC0, 0xC4, 0xDA, 0xDB, 0xDD, 0xE0
_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_PROGRESSIVE = frozenset({0xC2, 0xC6, 0xCA, 0xCE})
_READABLE = frozenset({0xC0, 0xC1})
_WHOLE_SCAN = b"\x00\x3f\x00"
"""The end of the SOS segment if the scan holds all details of the picture."""
_NAMES = {_DHT: "DHT", _SOS: "SOS", _DQT: "DQT", _DRI: "DRI", 0xDC: "DNL", 0xCC: "DAC", 0xFE: "COM"}
_NAMES |= {marker: f"SOF{marker - 0xC0}" for marker in _FRAMES}
_NAMES |= {_APP0 + n: f"APP{n}" for n in range(16)}
UNKNOWN = 0
"""Stands for the marker of a segment that could not be recognised."""
_MARKER = re.compile(b"\xff[" + b"".join(re.escape(bytes([marker])) for marker in _NAMES) + b"]")
_FILL = re.compile(rb"\xff*(?=\xff)")
_NOT_STUFFED = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")
# How far behind its expected place a segment may start.
_NEARBY = 64
_MAX_DIMENSION_UNITS = 10  # blocks in one unit of the scan, a limit of the format


@dataclass(frozen=True, slots=True)
class Segment:
    """`content` includes the junk of a damaged segment, and `begin` the junk in front.

    `surplus` is the number of bytes too many, or None when the file does not reveal it.
    """

    marker: int
    begin: int
    offset: int
    end: int
    content: bytes
    surplus: int | None
    healthy: bool

    @property
    def label(self) -> str:
        return _NAMES.get(self.marker, "unknown")


@dataclass(frozen=True, slots=True)
class Table:
    """How many Huffman codes there are of every length, and what they stand for."""

    counts: bytes
    symbols: bytes

    @property
    def valid(self) -> bool:
        room = 1
        for count in self.counts:
            room = 2 * room - count
            if room < 1:  # the code of ones only has to stay free
                return False
        return len(set(self.symbols)) == len(self.symbols) == sum(self.counts) > 0


@dataclass(frozen=True, slots=True)
class Component:
    id: int
    across: int
    down: int
    quantiser: int
    dc: int
    ac: int


@dataclass(frozen=True, slots=True)
class Frame:
    """All that has to be known to read the scan."""

    marker: int
    width: int
    height: int
    components: tuple[Component, ...]
    tables: dict[int, Table]
    """The key is 16 for the tables of the details, plus the number of the table."""
    quantisers: dict[int, bytes]
    interval: int
    """Units between two restart markers, or 0 without such markers."""
    readable: bool
    """Whether this program can follow the scan block by block."""

    @property
    def progressive(self) -> bool:
        return self.marker in _PROGRESSIVE

    def colour_step(self, component: Component) -> int:
        """By how much the colour of a block changes if its number in the scan does by one."""
        table = self.quantisers[component.quantiser]
        # A damaged table may start with 0.
        return max(1, table[0] if len(table) <= 64 else int.from_bytes(table[:2]))

    @property
    def too_large(self) -> bool:
        return self.width * self.height > MAX_PIXELS

    @property
    def unit(self) -> tuple[int, int]:
        """Width and height of one unit of the scan in pixels."""
        if len(self.components) == 1:
            return 8, 8
        return (
            8 * max(component.across for component in self.components),
            8 * max(component.down for component in self.components),
        )

    @property
    def across(self) -> int:
        return -(-self.width // self.unit[0])

    @property
    def down(self) -> int:
        return -(-self.height // self.unit[1])


def tables_in(content: bytes) -> dict[int, Table] | None:
    tables, position = {}, 0
    while position < len(content):
        counts = content[position + 1 : position + 17]
        end = position + 17 + sum(counts)
        if len(counts) < 16 or end > len(content) or content[position] & 0xEC:
            return None
        table = Table(counts, content[position + 17 : end])
        if not table.valid:
            return None
        tables[content[position]] = table
        position = end
    return tables or None


def quantisers_in(content: bytes) -> dict[int, bytes] | None:
    tables, position = {}, 0
    while position < len(content):
        kind = content[position]
        end = position + (129 if kind >> 4 else 65)
        if kind >> 4 > 1 or kind & 15 > 3 or end > len(content):
            return None
        tables[kind & 15] = content[position + 1 : end]
        position = end
    return tables or None


def fits(marker: int, content: bytes) -> bool | None:
    """Whether the content can belong to such a segment, or None if anything can."""
    if marker == _DQT:
        return quantisers_in(content) is not None
    if marker == _DHT:
        return tables_in(content) is not None
    if marker in _FRAMES:
        count = content[5] if len(content) > 5 else 0
        return 1 <= count <= 4 and len(content) == 6 + 3 * count
    if marker == _SOS:
        count = content[0] if content else 0
        if not 1 <= count <= 4 or len(content) != 4 + 2 * count:
            return False
        first, last, _ = content[-3:]
        return first <= last <= 63 and all(not t & 0xCC for t in content[2:-3:2])
    if marker == _DRI:
        return len(content) == 2
    if marker == _APP0 and content.startswith(b"JFIF\0"):
        return len(content) >= 14 and len(content) == 14 + 3 * content[12] * content[13]
    return None


def is_marker(data: bytes, position: int) -> bool:
    """Whether a segment may start here."""
    return _MARKER.match(data, position) is not None


class _Walk:
    """Follows the segments of a file from one to the next."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._known = (0, -1)
        """From the first place on, the next chained segment is at the second one."""
        self._pictures = True
        """Whether a whole picture may still follow."""
        self._fill = (0, -1)
        """The first and the last place of the fill bytes that were seen last."""

    def is_marker(self, position: int) -> bool:
        return is_marker(self._data, position)

    def stated_end(self, start: int) -> int:
        """The end according to the length, or 0 if there is no such length."""
        length = int.from_bytes(self._data[start + 2 : start + 4])
        end = start + 2 + length
        return end if length >= 2 and end <= len(self._data) else 0

    def after_fill(self, position: int) -> int:
        """Any number of FF bytes may stand in front of a marker."""
        first, last = self._fill
        if not first <= position <= last:  # many segments may end in the same fill bytes
            match = _FILL.match(self._data, position)
            last = match.end() if match else position
            self._fill = position, last
        return last

    def fits(self, start: int) -> bool | None:
        end = self.stated_end(start)
        return fits(self._data[start + 1], self._data[start + 4 : end]) if end else False

    def is_chained(self, start: int) -> bool:
        """Whether a segment starts here and leads to the next one."""
        end = self.stated_end(start) if self.is_marker(start) else 0
        if not end or self.fits(start) is False:
            return False
        return self._data[start + 1] == _SOS or self.is_marker(self.after_fill(end))

    def next_chained(self, position: int) -> int | None:
        """The next segment that leads to another one, but not inside a thumbnail."""
        start, found = self._known
        if not start <= position <= found:
            found = self._search(position)
            self._known = (position, found)
        return found if found < len(self._data) else None

    def _search(self, position: int) -> int:
        while match := _MARKER.search(self._data, position):
            start = match.start()
            picture = self._data.find(START + b"\xff", position, start + 3)
            if self._pictures and picture >= 0:
                end = self._data.find(END, picture)
                self._pictures = end >= 0
                if self._pictures:
                    position = end + 2
                    continue
            if self.is_chained(start):
                return start
            position = start + 1
        return len(self._data)

    def nearby(self, position: int) -> int | None:
        """A segment that may start at or shortly behind this place."""
        for match in _MARKER.finditer(self._data, position, position + _NEARBY + 2):
            if self.fits(match.start()) is not False:
                return match.start()
        return None


def _scan_start(data: bytes, start: int) -> int | None:
    """Where a damaged SOS segment ends: behind the numbers that it always ends with."""
    place = data.find(_WHOLE_SCAN, start + 4, start + 14 + _NEARBY)
    return place + 3 if place >= 0 else None


def _first_segment(data: bytes, walk: _Walk) -> int | None:
    if data.startswith(START):
        return len(START)
    # Junk in front of the start is not the same as a thumbnail inside something else.
    place = data.find(START, 0, 2 * _NEARBY)
    while place >= 0:
        behind = place + len(START)
        if walk.is_chained(walk.after_fill(behind)):
            return behind
        place = data.find(START, behind, 2 * _NEARBY)
    return walk.next_chained(0)


def segments(data: bytes) -> tuple[list[Segment], int]:
    """The segments in front of the scan, and where the scan starts.

    Without a scan, that is the end of the file.
    """
    walk = _Walk(data)
    first = _first_segment(data, walk)
    found: list[Segment] = []
    if first is None:
        return found, len(data)
    begin, simple = first, False
    while begin < len(data):
        start = walk.after_fill(begin)
        front = 0
        if not walk.is_marker(start):
            following = walk.next_chained(begin)
            if following is None or following - begin > _NEARBY:
                stop = len(data) if following is None else following
                found.append(Segment(UNKNOWN, begin, begin, stop, data[begin:stop], None, False))
                begin = stop
                continue
            start, front = following, following - begin
        segment = _segment(data, walk, begin, start, front, simple)
        found.append(segment)
        begin = segment.end
        simple |= segment.marker in _READABLE
        if segment.marker == _SOS:
            break
    return found, begin


def _segment(data: bytes, walk: _Walk, begin: int, start: int, front: int, simple: bool) -> Segment:
    """The segment at `start` with `front` bytes of junk before it.

    A simple picture has only one scan, which starts with the same numbers in every file.
    """
    marker, end, fits = data[start + 1], walk.stated_end(start), walk.fits(start)

    def until(stop: int, surplus: int | None, healthy: bool = False) -> Segment:
        content = data[start + 4 : stop]
        return Segment(marker, begin, start, stop, content, surplus, healthy and not front)

    if marker == _SOS:
        if fits and (not simple or data[end - 3 : end] == _WHOLE_SCAN):
            return until(end, front, healthy=True)
        stop = _scan_start(data, start)
        if stop is None:
            return until(max(end, min(len(data), start + 4)), None)
        surplus = stop - end if end and 0 <= stop - end <= _NEARBY else None
        return until(stop, None if surplus is None else front + surplus)
    if end and walk.is_marker(walk.after_fill(end)):
        return until(end, front, healthy=fits is not False)
    following = walk.next_chained(min(len(data), start + 4))
    if end and not (following and following <= end + _NEARBY):
        close = walk.nearby(end)
        following = close if close is not None else following
    if following is None:
        return until(len(data), None)
    if end and end <= following <= end + _NEARBY:
        return until(following, front + following - end)
    if end and end < following and fits is not False:
        return until(end, front, healthy=True)
    return until(following, None)


def end_of_image(data: bytes, start: int) -> int:
    """The end of the picture whose scan starts at `start`, with the marker for the end.

    That is the end of the file if there is no such marker.
    """
    place = data.find(END, start)
    while place >= 0:
        behind = place + len(END)
        following = data.find(END, behind)
        if following < 0 or not _goes_on(data, behind, following):
            return behind
        place = following
    return len(data)


def _goes_on(data: bytes, begin: int, end: int) -> bool:
    """Whether this looks like more of a scan, where almost every FF is followed by 00."""
    if data.find(START + b"\xff", begin, end) >= 0:
        return False  # another picture, which may be hidden behind something else
    stuffed = data.count(b"\xff\x00", begin, end)
    others = sum(1 for _ in _NOT_STUFFED.finditer(data, begin, end))
    return stuffed >= 3 and stuffed > 3 * others


def _last(found: Iterable[Segment], markers: Iterable[int]) -> bytes | None:
    wanted = frozenset(markers)
    return next((s.content for s in reversed([*found]) if s.marker in wanted), None)


def read_frame(found: Sequence[Segment]) -> Frame | None:
    """Put together what the segments say, or return None if something is missing."""
    tables: dict[int, Table] = {}
    quantisers: dict[int, bytes] = {}
    for segment in found:
        if segment.marker == _DHT:
            tables |= tables_in(segment.content) or {}
        elif segment.marker == _DQT:
            quantisers |= quantisers_in(segment.content) or {}
    marker = next((s.marker for s in found if s.marker in _FRAMES), _SOF)
    size, chosen, interval = _last(found, {marker}), _last(found, {_SOS}), _last(found, {_DRI})
    if not size or not chosen or not fits(marker, size) or not fits(_SOS, chosen):
        return None
    height, width = struct.unpack(">HH", size[1:5])
    used = dict(zip(chosen[1:-3:2], chosen[2:-3:2], strict=True))
    components = tuple(
        Component(id_, factors >> 4, factors & 15, quantiser, used[id_] >> 4, used[id_] & 15)
        for id_, factors, quantiser in zip(size[6::3], size[7::3], size[8::3], strict=True)
        if id_ in used
    )
    if not components or not width:
        return None
    needed = {component.dc for component in components}
    needed |= {16 + component.ac for component in components}
    blocks = sum(component.across * component.down for component in components)
    readable = (
        marker in _READABLE
        and size[0] == 8
        and height > 0
        and len(components) == size[5] == chosen[0]
        and len(components) != 2  # Pillow does not know what these mean
        and all(1 <= c.across <= 4 and 1 <= c.down <= 4 for c in components)
        and (blocks <= _MAX_DIMENSION_UNITS or len(components) == 1)
        and chosen[-3:] == _WHOLE_SCAN
        and needed <= set(tables)
        and all(component.quantiser in quantisers for component in components)
    )
    return Frame(
        marker,
        width,
        height,
        components,
        tables,
        quantisers,
        int.from_bytes(interval) if interval and len(interval) == 2 else 0,
        readable,
    )


def write_segment(marker: int, content: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(content) + 2) + content


def write_header(frame: Frame, width: int, height: int) -> bytes:
    """The start of a file for a picture of another size that is coded in the same way."""
    size = struct.pack(">BHHB", 8, height, width, len(frame.components))
    size += b"".join(bytes((c.id, c.across << 4 | c.down, c.quantiser)) for c in frame.components)
    chosen = bytes([len(frame.components)])
    chosen += b"".join(bytes((c.id, c.dc << 4 | c.ac)) for c in frame.components)
    return b"".join(
        [
            START,
            *(
                write_segment(_DQT, bytes([(len(t) > 64) << 4 | number]) + t)
                for number, t in frame.quantisers.items()
            ),
            write_segment(frame.marker, size),
            *(
                write_segment(_DHT, bytes([number]) + t.counts + t.symbols)
                for number, t in frame.tables.items()
            ),
            write_segment(_SOS, chosen + _WHOLE_SCAN),
        ]
    )


def codes(table: Table) -> Iterator[tuple[int, int, int]]:
    """Every symbol of a table with its code and the length of the code in bits."""
    code = 0
    ends = [0, *accumulate(table.counts)]
    for length, (first, end) in enumerate(zip(ends, ends[1:], strict=False), 1):
        for symbol in table.symbols[first:end]:
            yield symbol, code, length
            code += 1
        code <<= 1
