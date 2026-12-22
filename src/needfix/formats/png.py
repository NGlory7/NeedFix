"""Find healthy and damaged chunks in a PNG file.

A chunk is a 4 byte length, a 4 byte name, the data and a CRC-32 of name and data.
"""

import re
import zlib
from bisect import bisect_left

from needfix.formats.base import Region, Structure
from needfix.identify import SIGNATURES, FileType, match_signature

_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_OVERHEAD = 12  # length, name and CRC
_NAMES = (
    b"IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP sBIT bKGD hIST pHYs sPLT "
    b"tIME tEXt zTXt iTXt eXIf cICP acTL fcTL fdAT iDOT caBX"
).split()
_NAME_PATTERN = re.compile(b"|".join(_NAMES))
# How far behind its expected place a chunk with an unreadable length may start.
_NEARBY = 64


class _Chunks:
    """Every place in the file where a chunk may start."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._all = [m.start() - 4 for m in _NAME_PATTERN.finditer(data, 4)]
        self._plausible = [start for start in self._all if self.end(start) <= len(data)]

    def name(self, start: int) -> bytes:
        return self._data[start + 4 : start + 8]

    def data_length(self, start: int) -> int:
        return int.from_bytes(self._data[start : start + 4])

    def end(self, start: int) -> int:
        """The end of the chunk according to its own length field."""
        return start + _OVERHEAD + self.data_length(start)

    def is_valid(self, start: int) -> bool:
        end = self.end(start)
        if end > len(self._data):
            return False
        stored = int.from_bytes(self._data[end - 4 : end])
        return zlib.crc32(memoryview(self._data)[start + 4 : end - 4]) == stored

    def starts_at(self, position: int) -> bool:
        """Whether a chunk, possibly of an unknown kind, starts right here."""
        if self.name(position) in _NAMES:
            return True
        return position + _OVERHEAD <= len(self._data) and self.is_valid(position)

    def next(self, minimum: int, expected: int | None) -> int | None:
        """The first believable chunk start from `minimum` on.

        A name inside text or compressed data is skipped, because the bytes before
        it are not a sensible length. If the length itself is damaged, the chunk is
        still accepted close to the place where it is `expected`.
        """
        believable = self._first(self._plausible, minimum)
        if expected is not None:
            nearby = self._first(self._all, max(minimum, expected))
            if nearby is not None and nearby <= expected + _NEARBY:
                believable = nearby if believable is None else min(believable, nearby)
        return self._first(self._all, minimum) if believable is None else believable

    @staticmethod
    def _first(starts: list[int], minimum: int) -> int | None:
        index = bisect_left(starts, minimum)
        return starts[index] if index < len(starts) else None


def _signature_region(data: bytes, length: int) -> Region:
    if data[:length] == _SIGNATURE:
        return Region("signature", 0, length, True, 0)
    match = match_signature(data[:length], SIGNATURES[FileType.PNG][0])
    surplus = length - len(_SIGNATURE) if match.matched == match.expected else None
    return Region("signature", 0, length, False, surplus)


def _chunk_regions(data: bytes, chunks: _Chunks, begin: int, start: int) -> list[Region]:
    """List the chunk regions from `begin` on; the first chunk starts at `start`.

    Bytes between `begin` and `start` are junk in front of that chunk.
    """
    regions: list[Region] = []
    idat_count = 0
    following: int | None = start
    while following is not None:
        start = following
        name, end = chunks.name(start), chunks.end(start)
        label = name.decode("ascii", "replace")
        if name == b"IDAT":
            idat_count += 1
            label = f"IDAT #{idat_count}"
        if chunks.is_valid(start):
            if name == b"IEND" or end == len(data):
                following = None
            elif chunks.starts_at(end):
                following = end
            else:
                following = chunks.next(end, end)
            if following is None and name != b"IEND":
                end = len(data)
            surplus: int | None = end - begin - _OVERHEAD - chunks.data_length(start)
            healthy = surplus == 0
        else:
            readable = chunks.data_length(start) <= len(data)
            following = chunks.next(start + 8, end if readable else None)
            surplus = (len(data) if following is None else following) - begin - (end - start)
            end = len(data) if following is None else following
            healthy = False
            if not readable or surplus < 0:
                surplus = None
        regions.append(Region(label, begin, end - begin, healthy, surplus))
        begin = end
    if begin < len(data):
        regions.append(Region("trailing", begin, len(data) - begin, False, len(data) - begin))
    return regions


def analyze(data: bytes) -> Structure:
    """Split the file into its signature, its chunks and anything after the end."""
    chunks = _Chunks(data)
    first = chunks.next(0, len(_SIGNATURE))
    if first is None:
        return Structure(FileType.PNG, (_signature_region(data, len(data)),), False)
    # After an intact signature, junk belongs to the first chunk.
    intact = data.startswith(_SIGNATURE) and first >= len(_SIGNATURE)
    begin = len(_SIGNATURE) if intact else first
    regions = (_signature_region(data, begin), *_chunk_regions(data, chunks, begin, first))
    labels = {region.label for region in regions}
    return Structure(FileType.PNG, regions, labels >= {"IHDR", "IDAT #1", "IEND"})
