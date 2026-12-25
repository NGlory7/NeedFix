"""Bytes in front of the scan of a JPEG file that were written over.

Most of these bytes are the same in nearly every file, or follow from others: the kind and the
length of a segment from its content, and the tables from the ones that the standard suggests.
The size of the picture follows from the number of units in the scan.
"""

from collections.abc import Callable, Collection, Iterator
from dataclasses import replace
from functools import cache
from itertools import product
from math import inf, log

from needfix.edits import Edit, Evidence
from needfix.formats.jpeg import (
    END,
    FRAMES,
    START,
    Frame,
    end_of_image,
    fits,
    is_marker,
    quantisers_in,
    read_frame,
    segments,
    tables_in,
)
from needfix.formats.jpeg_alarm import misfit_of_rows
from needfix.formats.jpeg_scan import Layout, overview, unstuffed
from needfix.workers import Check, go_on

_SOF, _DHT, _SOS, _DQT, _DRI = 0xC0, 0xC4, 0xDA, 0xDB, 0xDD
_APPLICATIONS = range(0xE0, 0xF0)
_COM = 0xFE
_MOST_WRONG = 3
"""Bytes in one segment. If there are more, it is rather junk."""
_MOST_WRONG_IN_A_TABLE = 2
_FARTHEST = 1200
_SAMPLE = 6000  # bytes of the scan that are read to try a header
_LARGE_SAMPLE = 60_000
_WRONG = 1000.0
_HEADER = 1 << 20
_FAR_OFF = 0.08
"""By which share the number of units has to be wrong before all of them are counted."""
_MUCH_BETTER = 0.8
_FEW_UNITS = 200
_MOST_JUNK = 1000
"""Bytes in the scan that need not mean that a number is wrong."""
_MOST_SEGMENTS = 2000
_MOST_JUMPS = 12
_BASELINE = (0xC0, 0xC1)
_TWELVE_BITS = 12
_LARGEST_STEP = 15
_LATE_HEIGHT = b"\xff\xdc\0\4"
"""Few files tell the height behind the scan."""
_NARROW = 4
"""In pictures that are narrower than that, few rows can be compared, so they fit too well."""
_USUAL_SIDES = (8, 10, 16, 20, 40, 50, 100)
"""Most widths and heights can be divided by some of them."""
_LARGEST = 65_500
_FACTORS = (0x11, 0x21, 0x22, 0x12)
"""How many blocks of brightness a unit has across and down, in nearly all files."""
_NAMES_OF_COLOURS = (b"\1", b"\1\2\3", b"\0\1\2", b"RGB", b"\1\2\3\4", b"CMYK")
_PROGRESSIVE = frozenset({0xC2, 0xC6, 0xCA, 0xCE})
_NEARBY = 64

# The tables that the JPEG standard suggests, in the order in which files store them.
_BRIGHTNESS = bytes.fromhex(
    "100b0c0e0c0a100e0d0e1211101318281a181616183123251d283a333d3c3933"
    "383740485c4e404457453738506d51575f626768673e4d71797064785c656763"
)
_COLOUR = bytes.fromhex("1112121815182f1a1a2f63423842") + b"\x63" * 50

# How many codes of every length there are, and what they mean.
_STEPS = (
    bytes((0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0)) + bytes(range(12)),
    bytes((0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0)) + bytes(range(12)),
)
_DETAILS = (
    bytes.fromhex(
        "0002010303020403050504040000017d"
        "01020300041105122131410613516107227114328191a1082342b1c11552d1f0"
        "2433627282090a161718191a25262728292a3435363738393a43444546474849"
        "4a535455565758595a636465666768696a737475767778797a83848586878889"
        "8a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5"
        "c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8"
        "f9fa"
    ),
    bytes.fromhex(
        "00020102040403040705040400010277"
        "000102031104052131061241510761711322328108144291a1b1c109233352f0"
        "156272d10a162434e125f11718191a262728292a35363738393a434445464748"
        "494a535455565758595a636465666768696a737475767778797a828384858687"
        "88898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3"
        "c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8"
        "f9fa"
    ),
)

_TABLES = {0: _STEPS[0], 1: _STEPS[1], 0x10: _DETAILS[0], 0x11: _DETAILS[1]}


@cache
def _quantisers_like(table: bytes) -> frozenset[bytes]:
    """The tables that most programs calculate from this one for the qualities from 1 to 100."""
    scales = [5000 // q if q < 50 else 200 - 2 * q for q in range(1, 101)]
    return frozenset(
        bytes(min(255, max(1, (step * scale + 50) // 100)) for step in table) for scale in scales
    )


@cache
def usual_quantisers() -> frozenset[bytes]:
    return _quantisers_like(_BRIGHTNESS) | _quantisers_like(_COLOUR)


def rating(frame: Frame, data: bytes, start: int) -> float:
    """How badly the scan that begins at `start` can be read with this frame."""
    layout = Layout(frame)
    sample = data[start : start + _LARGE_SAMPLE]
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
        share = len(raw) / max(1, len(data) - start)
        units = len(view.values) / layout.kinds / min(1.0, share)
        rating += _WRONG * abs(log(max(1.0, units) / layout.units))
    return rating


class _TimeUpError(Exception):
    """There is no time to read the scan."""


def written_over(data: bytes, limit: Callable[[], bool] = lambda: False) -> tuple[Edit, ...]:
    """What has to be replaced in front of the scan. `limit` tells whether to stop.

    Many healthy files are unusual. So a header without any fault only changes if the scan
    cannot be read with it, but without any fault after that."""

    def check() -> None:
        if limit():
            raise _TimeUpError

    if not data.startswith(START):
        return ()
    found, start = segments(data)
    frame = read_frame(found)
    healthy = frame is not None and all(segment.healthy for segment in found)
    reader = _Reader(data, check)
    before: tuple[Edit, ...] = ()
    try:
        if frame and healthy and not _is_doubtful(frame, data, start, check):
            return ()
        behind = reader.run()
        # Junk moves everything behind it. Then only a part would be right after this.
        if behind is None or not reader.is_whole(behind):
            return ()
        before = () if healthy else reader.edits()
        reader.settle(behind)
        if healthy and not reader.reads_well(behind):
            return ()
    except _TimeUpError:
        return before
    return reader.edits()


def _is_doubtful(frame: Frame, data: bytes, start: int, check: Check) -> bool:
    """Whether the scan does not fit to a header without any fault."""
    content = next(s.content for s in segments(data[:start])[0] if s.marker == frame.marker)
    if frame.marker not in _BASELINE or frame.interval or content[0] == _TWELVE_BITS:
        return False  # it cannot be seen
    if not frame.height and data.find(_LATE_HEIGHT, start) >= 0:
        return False
    # Other programs refuse such a step, even if no block uses it.
    steps = (
        step for number, table in frame.tables.items() if number < 16 for step in table.symbols
    )
    if not frame.readable or max(steps, default=0) > _LARGEST_STEP:
        return True
    return not _reads_well(frame, _scan(data, start), check)


def reads_well(frame: Frame, data: bytes, start: int) -> bool:
    """Whether the scan that begins at `start` fits to this frame without any fault."""
    return frame.readable and _reads_well(frame, _scan(data, start), go_on)


def _scan(data: bytes, start: int) -> bytes:
    end = end_of_image(data, start)
    end -= len(END) * data.endswith(END, start, end)
    return unstuffed(data[start:end]).data


def _reads_well(frame: Frame, raw: bytes, check: Check) -> bool:
    """Whether the scan holds as many units as the size of the picture needs."""
    units = frame.across * frame.down
    if len(raw) <= _LARGE_SAMPLE:
        count = _units(frame, raw, check)
        return count is not None and 0 <= count - units <= 1
    some = _units(frame, raw[:_LARGE_SAMPLE], check)
    if not some:
        return False
    return abs(log(some * len(raw) / _LARGE_SAMPLE / units)) < _FAR_OFF


class _Reader:
    def __init__(self, data: bytes, check: Check = go_on) -> None:
        self._old, self._check = data, check
        self._data = bytearray(data[:_HEADER])
        self._quantisers: set[int] = set()
        self._tables: set[int] = set()
        self._frame: int | None = None
        """Where the frame begins."""

    def edits(self) -> tuple[Edit, ...]:
        found, begin = [], None
        for place in range(len(self._data) + 1):
            differs = place < len(self._data) and self._data[place] != self._old[place]
            if differs and begin is None:
                begin = place
            elif not differs and begin is not None:
                new = bytes(self._data[begin:place])
                found.append(Edit.replace(begin, new, "header", Evidence.PROBABLE))
                begin = None
        return tuple(found)

    def run(self) -> int | None:
        """Go from one segment to the next, and return where the scan begins."""
        place = len(START)
        if not self._begins_right():
            # The first segment has rules of its own, which are applied later.
            place = self._next(place + 1) or len(self._data)
        for _ in range(_MOST_SEGMENTS):
            self._check()
            if place >= len(self._data):
                return None
            end = self._segment(place)
            if end is None:
                # Junk is looked for later. Go on where something can be read again.
                end = self._next(place + 1)
                if end is None:
                    return None
            elif self._data[place + 1] == _SOS:
                return end
            place = end
        return None

    def _begins_right(self) -> bool:
        """Whether the first segment can be read as it is."""
        end = self._stated_end(len(START))
        if end is None or not is_marker(bytes(self._data[2:4]), 0) or not self._goes_on(end):
            return False
        return fits(self._data[3], bytes(self._data[6:end])) is not False

    def is_whole(self, start: int) -> bool:
        """Whether everything but the first segment is in order now."""
        found, end = segments(bytes(self._data[:start]))
        frame = self._read(start)
        healthy = all(segment.healthy for segment in found[1:]) and end == start
        return healthy and frame is not None and (frame.readable or frame.progressive)

    def _next(self, place: int) -> int | None:
        for other in range(place, min(len(self._data), place + _FARTHEST)):
            if is_marker(bytes(self._data[other : other + 2]), 0):
                marker, end = self._data[other + 1], self._stated_end(other)
                if end and fits(marker, bytes(self._data[other + 4 : end])) and self._goes_on(end):
                    return other
        return None

    def _stated_end(self, place: int) -> int | None:
        length = int.from_bytes(self._data[place + 2 : place + 4])
        end = place + 2 + length
        return end if length >= 2 and end <= len(self._data) else None

    def _goes_on(self, place: int) -> bool:
        """Whether another segment may begin here, even if one byte in front of it is wrong."""
        two = bytes(self._data[place : place + 2])
        return len(two) == 2 and (two[0] == 0xFF or is_marker(b"\xff" + two[1:], 0))

    def _segment(self, place: int) -> int | None:
        """Set a segment right, and return where it ends."""
        best: tuple[int, bytes] | None = None
        for new in self._ways(place) if not (known := self._known(place)) else [known]:
            old = self._data[place : place + len(new)]
            wrong = sum(a != b for a, b in zip(old, new, strict=True))
            if wrong <= _MOST_WRONG and (best is None or wrong < best[0]):
                best = wrong, new
        if best is None:
            return None
        new = best[1]
        self._data[place : place + len(new)] = new
        marker, content = new[1], new[4:]
        if marker == _DQT:
            self._quantisers |= set(quantisers_in(content) or ())
        elif marker == _DHT:
            self._tables |= set(tables_in(content) or ())
        elif marker in FRAMES:
            self._frame = place
        return place + len(new)

    def _known(self, place: int) -> bytes | None:
        """The segment that begins here, if it is in order and does not decide how the scan is
        read."""
        end, marker = self._stated_end(place), self._data[place + 1]
        if end is None or not is_marker(bytes(self._data[place : place + 2]), 0):
            return None
        if marker in (_DHT, _SOS, *FRAMES) or not self._goes_on(end):
            return None
        content = bytes(self._data[place + 4 : end])
        return None if fits(marker, content) is False else bytes(self._data[place:end])

    def _ways(self, place: int) -> Iterator[bytes]:
        """What may have been here before."""
        data = self._data
        head, stated = bytes(data[place : place + 4]), self._stated_end(place)
        follows = stated is not None and self._goes_on(stated)
        contents = [(_SOS, one) for count in (3, 1, 4) for one in self._scans(place + 4, count)]
        contents += [(_DQT, self._quantiser(place + 4, count)) for count in (1, 2, 3, 4)]
        contents += [(_DHT, self._huffman(place + 4, usual=usual)) for usual in (False, True)]
        contents += [(_SOF, one) for count in (3, 1, 4) for one in self._frames(place + 4, count)]
        contents.append((_DRI, bytes(data[place + 4 : place + 6])))
        for marker, content in contents:
            end = place + 4 + len(content)
            if not content or end > len(data) or (marker != _SOS and not self._goes_on(end)):
                continue
            kind = head[1] if marker == _SOF and head[1] in FRAMES else marker
            if marker == _DRI and _differs(head, b"\xff\xdd\0\4") > 1:
                continue  # so few bytes are the same by chance
            yield bytes((0xFF, kind)) + (len(content) + 2).to_bytes(2) + content
        if stated is not None and follows and (head[0] == 0xFF or head[1] >= 0xC0):
            content = bytes(data[place + 4 : stated])
            kinds = [head[1]]
            if not is_marker(b"\xff" + head[1:2], 0):
                kinds.append(0xE1 if content[:4] == b"Exif" else _COM)
            for kind in kinds:
                if (kind in _APPLICATIONS or kind == _COM) and fits(kind, content) is not False:
                    yield bytes((0xFF, kind)) + head[2:] + content

        # The length alone may be wrong. A little too short, and it is junk in the segment.
        if head[0] == 0xFF and (head[1] in _APPLICATIONS or head[1] == _COM) and not follows:
            behind = self._next(place + 4)
            if behind and (stated is None or stated > behind):  # or else it is rather junk
                length = (behind - place - 2).to_bytes(2)
                yield head[:2] + length + bytes(data[place + 4 : behind])

    def _quantiser(self, place: int, count: int) -> bytes:
        """So many tables, with single wrong numbers set right."""
        content = b""
        for number in range(count):
            begin = place + 65 * number
            table = bytes(self._data[begin + 1 : begin + 65])
            if len(table) < 64:
                return b""
            kind = self._data[begin]
            if kind > 3:
                kind = next(n for n in range(5) if n not in self._quantisers) % 4
            table = _nearest(table, usual_quantisers())
            if not _is_quantiser(table):
                return b""
            content += bytes((kind,)) + table
        return content

    def _huffman(self, place: int, *, usual: bool) -> bytes:
        """All tables that follow each other here, with single wrong bytes set right. With
        `usual`, those of the standard are also seen where another table can be read."""
        begin, content = place, b""
        while begin < len(self._data) and not (content and self._data[begin] == 0xFF):
            size = 17 + sum(self._data[begin + 1 : begin + 17])
            found = bytes(self._data[begin : begin + size])
            valid = tables_in(found) is not None
            for number, table in _TABLES.items():
                near = _differs(bytes(self._data[begin + 1 : begin + 1 + len(table)]), table)
                same = len(found) == len(table) + 1
                if valid and sorted(found[1:]) == sorted(table):
                    break  # the same in another order, as some programs write it
                if near <= _MOST_WRONG_IN_A_TABLE and (same or usual or not valid):
                    # A few programs give them other numbers.
                    kind = self._data[begin]
                    fine = kind >> 4 == number >> 4 and kind & 15 < 4
                    found, valid = bytes((kind if fine else number,)) + table, True
                    break
            if not valid:
                # Perhaps the next segment begins here with a wrong byte.
                return content if content and self._goes_on(begin) else b""
            content += found
            begin += len(found)
        return content

    def _frames(self, place: int, count: int) -> Iterator[bytes]:
        """The frame of a picture with so many colours."""
        content = bytes(self._data[place : place + 6 + 3 * count])
        if len(content) < 6 + 3 * count:
            return
        names, factors, tables = (content[6 + number :: 3] for number in range(3))
        names = _nearest(names, _NAMES_OF_COLOURS)
        usual = bytes(int(number > 0 and 1 in self._quantisers) for number in range(count))
        known = self._quantisers or {*tables}
        if not known.issuperset(tables):
            tables = usual
        choices = [
            (factor,) if _is_factor(factor) else (_FACTORS if not number else (0x11,))
            for number, factor in enumerate(factors)
        ]
        for chosen in product(*choices):
            parts = b"".join(map(bytes, zip(names, chosen, tables, strict=True)))
            bits = _TWELVE_BITS if content[0] == _TWELVE_BITS else 8
            yield bytes((bits,)) + content[1:5] + bytes((count,)) + parts

    def _scans(self, place: int, count: int) -> Iterator[bytes]:
        """What stands in front of the scan."""
        content = bytes(self._data[place : place + 4 + 2 * count])
        if self._frame is None or len(content) < 4 + 2 * count:
            return
        frame = self._data[self._frame :]
        if frame[1] in _PROGRESSIVE:
            if fits(_SOS, content):
                yield content
            return
        if frame[9] != count:
            return
        tables = content[2:-3:2]
        both = {1, 0x11} <= self._tables
        usual = bytes(0x11 * (number > 0 and both) for number in range(count))
        needed = {number >> 4 for number in tables} | {0x10 | number & 15 for number in tables}
        if not needed <= self._tables:
            tables = usual
        parts = zip(frame[10 : 10 + 3 * count : 3], tables, strict=True)
        yield bytes((count, *(byte for part in parts for byte in part), 0, 63, 0))

    def reads_well(self, start: int) -> bool:
        frame = self._read(start)
        if frame is None or not frame.readable:
            return False
        return _reads_well(frame, _scan(self._old, start), self._check)

    def settle(self, start: int) -> None:
        """Set numbers right that only the scan can tell: the size, and how the colours are
        packed."""
        frame = self._read(start)
        if self._frame is None or frame is None or not frame.readable or frame.interval:
            return
        end = end_of_image(self._old, start)
        if not self._old.endswith(END, start, end):
            return  # the end of the scan is missing
        raw = _scan(self._old, start)
        if _reads_well(frame, raw, self._check):
            return
        count, units = _units(frame, raw, self._check), frame.across * frame.down
        if count and abs(count - units) * len(raw) / count < _MOST_JUNK:
            return  # that can as well be junk in the scan, or some of it is missing
        # In a small picture, junk can give the right number of units with other numbers.
        most = inf
        if (count or units) < _FEW_UNITS:
            now = misfit_of_rows(overview(Layout(frame), raw, check=self._check))
            most = _MUCH_BETTER * (now or _WRONG)
        best: tuple[float, int, bytes] | None = None
        for place, new in self._others(start, frame, count):
            old = bytes(self._data[place : place + len(new)])
            self._data[place : place + len(new)] = new
            other = self._read(start)
            self._data[place : place + len(new)] = old
            if other is None or not other.readable or not _is_right(other, raw, self._check):
                continue
            # Without a result there are too few rows to compare.
            misfit = misfit_of_rows(overview(Layout(other), raw, check=self._check)) or _WRONG
            sides = sorted((other.width, other.height))
            misfit *= max(1.0, sides[1] / sides[0] / _NARROW)
            if misfit <= most and (best is None or misfit < best[0]):
                best = misfit, place, new
        if best:
            _, place, new = best
            self._data[place : place + len(new)] = new

    def _read(self, start: int) -> Frame | None:
        """What the header says. A picture without a height or a width gets one of 1, because
        nothing could be read otherwise."""
        header = bytearray(self._data[:start])
        if self._frame is not None:
            for place in (self._frame + 5, self._frame + 7):
                header[place + 1] |= not any(header[place : place + 2])
        return read_frame(segments(bytes(header))[0])

    def _others(self, start: int, frame: Frame, count: int | None) -> Iterator[tuple[int, bytes]]:
        """Other numbers and their places in the file."""
        assert self._frame is not None
        colours, first = len(frame.components), self._frame
        if colours > 1:
            for factor in _FACTORS:
                if factor != self._data[first + 11]:
                    yield first + 11, bytes((factor,))
            if not _is_factor(self._old[first + 11]):
                return  # that is what is wrong
            tables = start - 3 - 2 * colours
            for number in range(colours):
                for other in (0, 0x11):
                    yield tables + 2 * number + 1, bytes((other,))
        across, down = frame.unit
        if count and count % frame.across == 0:
            high = _side(count // frame.across * down, down, frame.height)
            yield first + 5, high.to_bytes(2)
        if count and count % frame.down == 0:
            wide = _side(count // frame.down * across, across, frame.width)
            yield first + 7, wide.to_bytes(2)


def _units(frame: Frame, raw: bytes, check: Check) -> int | None:
    """How many units there are in the scan, whatever the frame says, or None if it cannot be
    read to its end."""
    view = overview(Layout(replace(frame, height=_LARGEST)), raw, check=check)
    kinds = view.layout.kinds
    if not view.impossible:
        return len(view.values) // kinds
    # The bits that fill up the last byte may look like one more unit.
    first = view.impossible[0]
    return first // kinds if first >= len(view.values) - 3 * kinds else None


def _is_right(frame: Frame, raw: bytes, check: Check) -> bool:
    count = _units(frame, raw, check)
    return count is not None and 0 <= count - frame.across * frame.down <= 1


def _side(most: int, unit: int, found: int) -> int:
    """The width or height with so many units that is most likely."""
    sides = range(min(most, 0xFFFF), max(0, most - unit), -1)

    def unlikely(side: int) -> tuple[int, int]:
        changed = _differs(side.to_bytes(2), found.to_bytes(2))
        return changed, -sum(side % usual == 0 for usual in _USUAL_SIDES)

    return min(sides, key=unlikely, default=found)


def _is_quantiser(table: bytes) -> bool:
    """Whether the steps may follow each other in a table. Any other bytes jump far more."""
    jumps = sum(abs(a - b) for a, b in zip(table, table[1:], strict=False))
    return 0 not in table and jumps <= _MOST_JUMPS * max(table)


def _is_factor(factor: int) -> bool:
    return 1 <= factor >> 4 <= 4 and 1 <= factor & 15 <= 4


def _differs(one: bytes, other: bytes) -> int:
    """How many bytes differ."""
    if len(one) != len(other):
        return max(len(one), len(other))
    return sum(a != b for a, b in zip(one, other, strict=True))


def _nearest(found: bytes, usual: Collection[bytes]) -> bytes:
    """The usual bytes that differ very little from these, or these if there are none."""
    if found in usual:
        return found
    best = min(usual, key=lambda one: _differs(found, one))
    most = min(_MOST_WRONG_IN_A_TABLE, len(found) // 3)
    return best if _differs(found, best) <= most else found
