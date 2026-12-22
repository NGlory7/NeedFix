"""Recognise the type of an image file even when its header is damaged."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class FileType(StrEnum):
    PNG = "png"
    JPEG = "jpeg"
    GIF = "gif"
    BMP = "bmp"


type Signature = tuple[int | None, ...]
"""Fixed bytes at the start of a file; None stands for any byte."""

SIGNATURES: dict[FileType, tuple[Signature, ...]] = {
    FileType.PNG: (tuple(b"\x89PNG\r\n\x1a\n"),),
    FileType.JPEG: (
        tuple(b"\xff\xd8\xff\xe0\x00\x10JFIF"),
        (*b"\xff\xd8\xff\xe1", None, None, *b"Exif"),
        tuple(b"\xff\xd8\xff\xdb"),
    ),
    FileType.GIF: (tuple(b"GIF89a"), tuple(b"GIF87a")),
    FileType.BMP: (tuple(b"BM"),),
}

# Scoring. Half of the score comes from the signature, half from the clues found
# in the rest of the file. A signature shorter than _FULL_SIGNATURE bytes counts
# for less, so two letters such as "BM" are never enough on their own.
_THRESHOLD = 0.35
_FULL_SIGNATURE = 6
_JUNK_PENALTY = 0.1

# Alignment costs. A whole run of junk costs the same as its first byte, so one
# long insertion counts as one event.
_CHANGED = 4
_MISSING = 5
_JUNK_RUN = 3


@dataclass(frozen=True, slots=True)
class SignatureMatch:
    """How well the start of a file matches a signature.

    Wildcards are not counted. `changed` covers both overwritten and missing
    bytes. `end` is the offset just after the signature in the file.
    """

    expected: int
    matched: int
    inserted: int
    changed: int
    end: int


@dataclass(frozen=True, slots=True, order=True)
class _Path:
    """An alignment of the rest of a signature; the smallest one is the best."""

    cost: int
    inserted: int
    matched: int
    end: int

    def plus(self, cost: int = 0, inserted: int = 0, matched: int = 0) -> "_Path":
        return _Path(self.cost + cost, self.inserted + inserted, self.matched + matched, self.end)


def match_signature(data: bytes, signature: Signature, window: int = 64) -> SignatureMatch:
    """Align a signature with the start of the data, allowing for damage."""
    head = data[:window]
    # Work backwards. after[j] and after_junk[j] are the best alignments of the
    # signature bytes still to come from head[j:]; the second one applies when
    # head[j - 1] was junk, so that more junk is free.
    after = [_Path(0, 0, 0, j) for j in range(len(head) + 1)]
    after_junk = after
    for expected in reversed(signature):
        row = [path.plus(cost=_MISSING) for path in after]
        row_junk = [path.plus(cost=_MISSING) for path in after_junk]
        for j in range(len(head) - 1, -1, -1):
            fits = expected is None or head[j] == expected
            use = after[j + 1].plus(
                cost=0 if fits else _CHANGED, matched=int(fits and expected is not None)
            )
            junk = row_junk[j + 1].plus(inserted=1)
            row[j] = min(row[j], use, junk.plus(cost=_JUNK_RUN))
            row_junk[j] = min(row_junk[j], use, junk)
        after, after_junk = row, row_junk
    best = after[0]
    total = sum(byte is not None for byte in signature)
    return SignatureMatch(total, best.matched, best.inserted, total - best.matched, best.end)


@dataclass(frozen=True, slots=True)
class Candidate:
    type: FileType
    score: float
    signature: SignatureMatch
    clues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Identification:
    """All types from most to least likely; `best` is None when none is convincing."""

    best: Candidate | None
    candidates: tuple[Candidate, ...]


def _png_clues(data: bytes) -> dict[str, bool]:
    # A bare name proves nothing: text about PNG files contains it too. Ask for the
    # length before it, or the bytes that must follow it.
    return {
        "IHDR": re.search(rb"\x00\x0dIHDR|IHDR\0\0", data) is not None,
        "IDAT": re.search(rb"\x00...IDAT|IDAT[\x08-\x78][\x01\x5e\x9c\xda]", data, re.S)
        is not None,
        "IEND": re.search(rb"\0\0\0\0IEND|IEND\xae\x42\x60\x82", data) is not None,
    }


def _jpeg_clues(data: bytes) -> dict[str, bool]:
    return {
        "JFIF/Exif": re.search(rb"JFIF\0|Exif\0\0", data[:4096]) is not None,
        "DQT": re.search(rb"\xff\xdb\x00[\x43\x84]", data) is not None,
        "SOF": re.search(rb"\xff[\xc0-\xc2]\x00[\x0b\x11\x14]\x08", data) is not None,
        "EOI": b"\xff\xd9" in data[-64:],
    }


def _gif_clues(data: bytes) -> dict[str, bool]:
    return {
        "BLOCK": re.search(rb"\x21\xf9\x04|\x2c\0\0\0\0", data[:2048]) is not None,
        "TRAILER": b"\x00\x3b" in data[-64:],
    }


def _bmp_clues(data: bytes) -> dict[str, bool]:
    def number(offset: int, size: int) -> int:
        return int.from_bytes(data[offset : offset + size], "little")

    return {
        "DIB": number(14, 4) in (40, 108, 124),
        "PLANES": number(26, 2) == 1,
        "DEPTH": number(28, 2) in (1, 4, 8, 16, 24, 32),
        "SIZE": abs(number(2, 4) - len(data)) <= 4096 and number(2, 4) > 0,
    }


_CLUES: dict[FileType, Callable[[bytes], dict[str, bool]]] = {
    FileType.PNG: _png_clues,
    FileType.JPEG: _jpeg_clues,
    FileType.GIF: _gif_clues,
    FileType.BMP: _bmp_clues,
}


def _strength(match: SignatureMatch) -> float:
    share = match.matched / match.expected
    if match.inserted:
        share -= _JUNK_PENALTY
    return max(0.0, share) * min(1.0, match.matched / _FULL_SIGNATURE)


def _candidate(data: bytes, file_type: FileType) -> Candidate:
    matches = (match_signature(data, signature) for signature in SIGNATURES[file_type])
    signature = max(matches, key=_strength)
    clues = _CLUES[file_type](data)
    found = tuple(name for name, present in clues.items() if present)
    score = 0.5 * _strength(signature) + 0.5 * len(found) / len(clues)
    return Candidate(file_type, score, signature, found)


def identify(data: bytes) -> Identification:
    """Rank the known types by their signature and by the structure of the file."""
    candidates = sorted(
        (_candidate(data, file_type) for file_type in FileType),
        key=lambda candidate: candidate.score,
        reverse=True,
    )
    best = candidates[0] if candidates[0].score >= _THRESHOLD else None
    return Identification(best, tuple(candidates))
