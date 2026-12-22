"""Find healthy and damaged chunks in a PNG file.

A chunk is a 4 byte length, a 4 byte name, the data and a CRC-32 of name and data.
"""

import re
import zlib
from bisect import bisect_left

from needfix.formats.base import Region, Structure
from needfix.identify import SIGNATURES, FileType, match_signature

SIGNATURE = b"\x89PNG\r\n\x1a\n"
_OVERHEAD = 12  # length, name and CRC
_IHDR_LENGTH = 13
CHUNK_NAMES = (
    b"IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP sBIT bKGD hIST pHYs sPLT "
    b"tIME tEXt zTXt iTXt eXIf cICP acTL fcTL fdAT iDOT caBX"
).split()
_NAME_PATTERN = re.compile(b"|".join(CHUNK_NAMES))
# How far behind its expected place a chunk with an unreadable length may start.
_NEARBY = 64
_MAX_WORK = 32  # how often the CRC of the whole file may be calculated


class _Chunks:
    """Every place in the file where a chunk may start."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._work = 0
        self._all = [m.start() - 4 for m in _NAME_PATTERN.finditer(data, 4)]
        self._plausible = [start for start in self._all if self.stated_end(start) <= len(data)]

    def raw_name(self, start: int) -> bytes:
        return self._data[start + 4 : start + 8]

    def stated_length(self, start: int) -> int:
        return int.from_bytes(self._data[start : start + 4])

    def stated_end(self, start: int) -> int:
        """The end of the chunk according to its own length field."""
        return start + _OVERHEAD + self.stated_length(start)

    def crc_fits(self, start: int, end: int, name: bytes | None = None) -> bool:
        """Whether the CRC is right if the chunk ends here (and has this name)."""
        if not start + _OVERHEAD <= end <= len(self._data):
            return False
        # Many overlapping chunks, each with a long length, would take forever.
        self._work += end - start
        if self._work > _MAX_WORK * len(self._data) + 2**24:
            return False
        content = memoryview(self._data)[start + 8 : end - 4]
        stored = int.from_bytes(self._data[end - 4 : end])
        return zlib.crc32(content, zlib.crc32(name or self.raw_name(start))) == stored

    def is_valid(self, start: int) -> bool:
        return self.raw_name(start).isalpha() and self.crc_fits(start, self.stated_end(start))

    def name(self, start: int) -> bytes | None:
        """The name of the chunk; a damaged one is recovered with the help of the CRC."""
        raw = self.raw_name(start)
        if raw in CHUNK_NAMES or self.is_valid(start):
            return raw
        end = self.stated_end(start)
        return next((name for name in CHUNK_NAMES if self.crc_fits(start, end, name)), None)

    def starts_at(self, position: int) -> bool:
        """Whether a chunk starts right here, even one with an unknown or damaged name."""
        if self.raw_name(position) in CHUNK_NAMES or self.is_valid(position):
            return True
        end = self.stated_end(position)
        if self.stated_length(position) == 0:  # an empty chunk is easily confused with zeros
            return self.name(position) is not None
        return end == len(self._data) or self._first(self._all, end) == end

    def next(self, minimum: int, expected: int | None) -> int | None:
        """The first believable chunk start from `minimum` on.

        A name inside text or compressed data is skipped, because the bytes before
        it are not a sensible length. If the length itself is damaged, the chunk is
        still accepted close to the place where it is `expected`.
        """
        believable = self._first(self._plausible, minimum)
        if expected is not None and expected >= minimum:
            if self.starts_at(expected):
                return expected
            nearby = self._first(self._all, expected)
            if nearby is not None and nearby <= expected + _NEARBY:
                believable = nearby if believable is None else min(believable, nearby)
        return self._first(self._all, minimum) if believable is None else believable

    def is_hidden_between(self, begin: int, start: int) -> bool:
        """Whether the gap in front of a chunk looks like a chunk of its own, not junk."""
        gap = start - begin
        return gap > _NEARBY or 0 < self.stated_length(begin) <= gap - _OVERHEAD

    @staticmethod
    def _first(starts: list[int], minimum: int) -> int | None:
        index = bisect_left(starts, minimum)
        return starts[index] if index < len(starts) else None


def _signature_region(data: bytes, length: int) -> Region:
    if data[:length] == SIGNATURE:
        return Region("signature", 0, length, True, 0)
    match = match_signature(data[:length], SIGNATURES[FileType.PNG][0])
    surplus = length - len(SIGNATURE) if match.matched == match.expected else None
    return Region("signature", 0, length, False, surplus)


def _chunk_regions(data: bytes, chunks: _Chunks, begin: int, start: int) -> list[Region]:
    """List the chunk regions from `begin` on; the first chunk starts at `start`.

    Bytes between `begin` and `start` are junk in front of that chunk.
    """
    regions: list[Region] = []
    idat_count = 0
    following: int | None = start
    name: bytes | None = None
    while following is not None:
        start = following
        if chunks.is_hidden_between(begin, start):
            regions.append(Region("unknown", begin, start - begin, False, None))
            begin = start
        name = chunks.name(start)
        label = name.decode("ascii") if name else "unknown"
        if name == b"IDAT":
            idat_count += 1
            label = f"IDAT #{idat_count}"

        end = chunks.stated_end(start)
        junk_in_front = start - begin
        surplus: int | None = junk_in_front
        named = chunks.raw_name(start) == name
        if chunks.is_valid(start) or not named:
            healthy = named and junk_in_front == 0
            following = chunks.next(end, end) if name != b"IEND" and end < len(data) else None
        else:
            healthy = False
            readable = end <= len(data) or name == b"IHDR"
            if name == b"IHDR":
                end = start + _OVERHEAD + _IHDR_LENGTH
            following = chunks.next(start + 8, end if readable else None)
            stop = len(data) if following is None else following
            # If the CRC fits up to the next chunk, only the length field is wrong.
            if not chunks.crc_fits(start, stop):
                surplus = stop - begin - (end - start) if readable and stop >= end else None
            end = stop
        regions.append(Region(label, begin, end - begin, healthy, surplus))
        begin = end
    rest = len(data) - begin
    if rest and name == b"IEND":
        regions.append(Region("trailing", begin, rest, False, rest))
    elif rest:
        regions.append(Region("unknown", begin, rest, False, None))
    return regions


def analyze(data: bytes) -> Structure:
    """Split the file into its signature, its chunks and anything after the end."""
    chunks = _Chunks(data)
    first = chunks.next(0, len(SIGNATURE))
    if first is None:
        return Structure(FileType.PNG, (_signature_region(data, len(data)),), False)
    # After an intact signature, junk belongs to the first chunk.
    intact = data.startswith(SIGNATURE) and first >= len(SIGNATURE)
    begin = len(SIGNATURE) if intact else first
    regions = (_signature_region(data, begin), *_chunk_regions(data, chunks, begin, first))
    labels = [r.label for r in regions if r.label not in ("signature", "unknown")]
    complete = labels[:1] == ["IHDR"] and "IDAT #1" in labels and "IEND" in labels
    return Structure(FileType.PNG, regions, complete)
