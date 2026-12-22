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

# Scoring. Structure weighs more than the signature, because a header is easy to
# damage or to disguise. A signature shorter than _FULL_SIGNATURE bytes counts for
# less, so two letters such as "BM" are never enough on their own.
_SIGNATURE_WEIGHT = 0.4
_CLUE_WEIGHT = 0.6
_THRESHOLD = 0.35
_FULL_SIGNATURE = 6
_JUNK_PENALTY = 0.1

# Other files often contain whole images. Clues only count when the start of the
# file points to the same type: by a signature of at least this strength, or by a
# structure that has to come early.
_ANCHOR_STRENGTH = 0.25
_ANCHOR_WINDOW = 512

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


# A bare chunk name proves nothing: text about PNG files contains it too. Ask for
# the length before it, or for the bytes that must follow it.
_IHDR = re.compile(rb"\x00\x0dIHDR|IHDR\0\0")
_IDAT = re.compile(rb"\x00...IDAT|IDAT[\x08-\x78][\x01\x5e\x9c\xda]", re.DOTALL)
_IEND = re.compile(rb"\0\0\0\0IEND|IEND\xae\x42\x60\x82")
_DQT = re.compile(rb"\xff\xdb\x00[\x43\x84]")
_SOF = re.compile(rb"\xff[\xc0-\xc2]\x00[\x0b\x11\x14]\x08")
_DHT = re.compile(rb"\xff\xc4[\x00\x01].[\x00\x01\x10\x11]", re.DOTALL)
_SOS = re.compile(rb"\xff\xda\x00[\x08\x0a\x0c\x0e][\x01-\x04]")
_GIF_BLOCK = re.compile(rb"\x21\xf9\x04|\x2c\0\0\0\0")


def _png_clues(data: bytes) -> dict[str, bool]:
    return {
        "IHDR": _IHDR.search(data) is not None,
        "IDAT": _IDAT.search(data) is not None,
        "IEND": _IEND.search(data) is not None,
    }


def _jpeg_clues(data: bytes) -> dict[str, bool]:
    return {
        "DQT": _DQT.search(data) is not None,
        "SOF": _SOF.search(data) is not None,
        "DHT": _DHT.search(data) is not None,
        "SOS": _SOS.search(data) is not None,
        "EOI": b"\xff\xd9" in data[-64:],
    }


def _gif_clues(data: bytes) -> dict[str, bool]:
    return {
        "BLOCK": _GIF_BLOCK.search(data, 0, 2048) is not None,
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

_EARLY: dict[FileType, tuple[re.Pattern[bytes], ...]] = {
    FileType.PNG: (_IHDR,),
    FileType.JPEG: (_DQT, _SOF, _DHT),
}


def _strength(match: SignatureMatch) -> float:
    share = match.matched / match.expected
    if match.inserted:
        share -= _JUNK_PENALTY
    return max(0.0, share) * min(1.0, match.matched / _FULL_SIGNATURE)


def _is_anchored(data: bytes, file_type: FileType, strength: float) -> bool:
    if strength >= _ANCHOR_STRENGTH or file_type is FileType.BMP:  # BMP clues are all early
        return True
    patterns = _EARLY.get(file_type, ())
    return any(pattern.search(data, 0, _ANCHOR_WINDOW) for pattern in patterns)


def _candidate(data: bytes, file_type: FileType) -> Candidate:
    matches = (match_signature(data, signature) for signature in SIGNATURES[file_type])
    signature = max(matches, key=_strength)
    strength = _strength(signature)
    clues = _CLUES[file_type](data)
    found: tuple[str, ...] = ()
    if _is_anchored(data, file_type, strength):
        found = tuple(name for name, present in clues.items() if present)
    score = _SIGNATURE_WEIGHT * strength + _CLUE_WEIGHT * len(found) / len(clues)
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
