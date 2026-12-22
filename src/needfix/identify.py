"""Recognise the type of an image file even when its header is damaged."""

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
