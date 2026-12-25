"""Recognise the type of an image file even when its header is damaged."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import islice

from needfix.extra import is_text, known_file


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
_GIF_ANCHOR_WINDOW = 1024  # a GIF colour table alone may take 768 bytes

# Files of these kinds may hold whole images, even right at the start.
_CONTAINERS = {
    b"PK\x03\x04": "ZIP",
    b"%PDF-": "PDF",
    b"ID3": "MP3",
    b"fLaC": "FLAC",
    b"RIFF": "RIFF",
    b"8BPS": "PSD",
    b"II*\0": "TIFF",
    b"MM\0*": "TIFF",
    b"\xd0\xcf\x11\xe0": "OLE",
    b"\0\0\x01\0": "ICO",
    b"\0\0\x02\0": "CUR",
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


@dataclass(frozen=True, slots=True)
class Candidate:
    type: FileType
    score: float
    signature: SignatureMatch
    clues: tuple[str, ...]
    is_whole: bool = False
    """Whether the signature is as it should be, and nothing of the structure is missing."""


@dataclass(frozen=True, slots=True)
class Identification:
    """All types from most to least likely; `best` is None when none is convincing.

    `container` names the kind of file when it merely contains an image.
    """

    best: Candidate | None
    candidates: tuple[Candidate, ...]
    container: str | None = None
    guess: Candidate | None = None
    """If there is no best one: what the file probably was, by what is left of it. Its clues
    are not where they should be."""
    other: str | None = None
    """What the file is instead, if it begins like something else that is known."""

    @property
    def likely(self) -> FileType | None:
        """The type that is worth a repair."""
        found = self.best or self.guess
        return found.type if found else None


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

# Structures that come early in a file and hardly ever appear by chance.
_PNG_EARLY = re.compile(
    rb"\x00\x0dIHDR|IHDR\0\0|IDAT[\x08-\x78][\x01\x5e\x9c\xda]"
    rb"|\x00...(?:IDAT|PLTE|cHRM|eXIf|gAMA|iCCP|iTXt|pHYs|sBIT|sRGB|tEXt|tIME|tRNS|zTXt)",
    re.DOTALL,
)
_JPEG_EARLY = re.compile(b"|".join(p.pattern for p in (_DQT, _SOF, _DHT)), re.DOTALL)
_GIF_EARLY = re.compile(rb"\x21\xf9\x04....\x00\x2c|\x21\xff\x0bNETSCAPE", re.DOTALL)

_LENGTHS = (255, 254)
_FEWEST_BLOCKS = 4
_GIF_END = b"\x00\x3b"
_LONGEST_PALETTE = 768
_PNG_END = b"\0\0\0\0IEND\xae\x42\x60\x82"
_END_WINDOW = 76
_TEXT_WINDOW = 4096
_FEWEST_JPEG_CLUES = 3
_JPEG_TABLES = {"DQT": _DQT, "SOF": _SOF, "DHT": _DHT}
_JPEG_PARTS = re.compile(
    b"|".join(
        b"(?P<%s>%s)" % (name.encode(), part.pattern)
        for name, part in {**_JPEG_TABLES, "SOS": _SOS}.items()
    ),
    re.DOTALL,
)
_TABLES_WINDOW = 4096
_MOST_PARTS = 500_000

# Size of the second header, width, height, planes and depth. Junk of up to 20 bytes
# may sit in between.
_DIB = re.compile(rb"[\x28\x6c\x7c]\0\0\0.{8,28}?\x01\0[\x01\x04\x08\x10\x18\x20]\0", re.DOTALL)
_DIB_OFFSET = 14
_DIB_WINDOW = 96

_INTACT_IMAGE = re.compile(
    rb"\x89PNG\r\n\x1a\n|\xff\xd8\xff[\xe0-\xef\xdb]|GIF8[79]a"
    rb"|BM.{12}[\x28\x6c\x7c]\0\0\0.{8}\x01\0[\x01\x04\x08\x10\x18\x20]\0",
    re.DOTALL,
)
_JPEG_START = b"\xff\xd8"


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


def _has_gif_blocks(data: bytes) -> bool:
    """Whether blocks of the same length follow each other from near the beginning on.

    Every one has its length in front. Some tables look like that as well, so the end of the
    file has to be right, too."""
    if _GIF_END not in data[-64:]:
        return False
    for length in _LENGTHS:
        for start in range(min(len(data), _GIF_ANCHOR_WINDOW + _LONGEST_PALETTE)):
            if data[start] != length:
                continue
            places = range(start, start + _FEWEST_BLOCKS * (length + 1), length + 1)
            if places[-1] >= len(data) or any(data[place] != length for place in places):
                continue
            # In a table something may come back as regularly, but then so does what follows it.
            if len({data[place + 1 : place + 9] for place in places}) == _FEWEST_BLOCKS:
                return True
    return False


def _gif_clues(data: bytes) -> dict[str, bool]:
    return {
        "BLOCK": _GIF_BLOCK.search(data, 0, 2048) is not None or _has_gif_blocks(data),
        "TRAILER": _GIF_END in data[-64:],
    }


def _bmp_clues(data: bytes) -> dict[str, bool]:
    def number(offset: int, size: int) -> int:
        return int.from_bytes(data[offset : offset + size], "little")

    header = _DIB.search(data, 0, _DIB_WINDOW)
    # Junk in front moves the header; an icon has one of its own a little further in.
    if header and _container(data) and header.start() != _DIB_OFFSET:
        header = None
    shift = header.start() - _DIB_OFFSET if header else 0
    file_size = number(2 + shift, 4) if shift >= 0 else 0
    # The other fields are small numbers that mean nothing without the second header.
    dib = header is not None or number(_DIB_OFFSET, 4) in (40, 108, 124)
    planes, depth = number(26, 2) == 1, number(28, 2) in (1, 4, 8, 16, 24, 32)
    # The size of the second header may be wrong. Then everything around it has to be right.
    known = dib or (data.startswith(b"BM") and planes and depth and number(30, 4) <= 6)
    return {
        "DIB": dib,
        "PLANES": header is not None or (known and planes),
        "DEPTH": header is not None or (known and depth),
        "SIZE": known and file_size > 0 and abs(file_size - len(data)) <= 4096,
    }


_CLUES: dict[FileType, Callable[[bytes], dict[str, bool]]] = {
    FileType.PNG: _png_clues,
    FileType.JPEG: _jpeg_clues,
    FileType.GIF: _gif_clues,
    FileType.BMP: _bmp_clues,
}


def _starts_like(data: bytes, file_type: FileType) -> bool:
    """Whether a structure of the type is found where it has to be."""
    match file_type:
        case FileType.PNG:
            return _PNG_EARLY.search(data, 0, _ANCHOR_WINDOW) is not None
        case FileType.JPEG:
            return _JPEG_EARLY.search(data, 0, _ANCHOR_WINDOW) is not None
        case FileType.GIF:
            # The first picture usually repeats the size given in the header.
            size = data[6:10]
            picture = b"\x2c\0\0\0\0" + size
            return (
                _GIF_EARLY.search(data, 0, _GIF_ANCHOR_WINDOW) is not None
                or (any(size) and picture in data[:_GIF_ANCHOR_WINDOW])
                or _has_gif_blocks(data)
            )
        case FileType.BMP:
            return True  # all of its clues are early


def _holds_picture(data: bytes) -> bool:
    """Whether a whole picture begins somewhere behind the start."""
    return any(
        not found[0].startswith(_JPEG_START) or _is_jpeg_start(data, found.start())
        for found in _INTACT_IMAGE.finditer(data, 1)
    )


def _is_jpeg_start(data: bytes, offset: int) -> bool:
    """Whether the first segment of a JPEG file is followed by another one.

    The first bytes alone are so few that packed data of some megabytes contains them by
    chance."""
    segment = offset + len(_JPEG_START)
    length = int.from_bytes(data[segment + 2 : segment + 4])
    following = data[segment + 2 + length : segment + 4 + length]
    return length >= 2 and len(following) == 2 and following[0] == 0xFF and following[1] >= 0xC0


def _container(data: bytes) -> str | None:
    return next((name for start, name in _CONTAINERS.items() if data.startswith(start)), None)


def _strength(match: SignatureMatch) -> float:
    share = match.matched / match.expected
    if match.inserted:
        share -= _JUNK_PENALTY
    return max(0.0, share) * min(1.0, match.matched / _FULL_SIGNATURE)


def _candidate(data: bytes, file_type: FileType) -> Candidate:
    matches = (match_signature(data, signature) for signature in SIGNATURES[file_type])
    signature = max(matches, key=_strength)
    strength = _strength(signature)
    clues = _CLUES[file_type](data)
    found: tuple[str, ...] = ()
    if strength >= _ANCHOR_STRENGTH or _starts_like(data, file_type):
        found = tuple(name for name, present in clues.items() if present)
    score = _SIGNATURE_WEIGHT * strength + _CLUE_WEIGHT * len(found) / len(clues)
    whole = not signature.changed and not signature.inserted and len(found) == len(clues)
    return Candidate(file_type, score, signature, found, whole)


def identify(data: bytes) -> Identification:
    """Rank the known types by their signature and by the structure of the file."""
    candidates = sorted(
        (_candidate(data, file_type) for file_type in FileType),
        key=lambda candidate: candidate.score,
        reverse=True,
    )
    best = candidates[0] if candidates[0].score >= _THRESHOLD else None
    container = _container(data)
    if container is None or not _holds_picture(data):
        container = None
    elif best and best.signature.inserted == 0 and _strength(best.signature) >= _ANCHOR_STRENGTH:
        # The image itself starts here, only its first bytes are disguised.
        container = None
    if container:
        best = None
    if best or container:
        return Identification(best, tuple(candidates), container)
    other = _other(data)
    guess = None if other else _guess(data)
    return Identification(None, tuple(candidates), None, guess, other)


def _other(data: bytes) -> str | None:
    """A kind of file that is no picture."""
    known = known_file(data)
    if known and known[0] == 0:
        return known[1]
    # The window may end within a letter.
    windows = range(_TEXT_WINDOW, _TEXT_WINDOW - 4, -1)
    return _container(data) or ("txt" if any(is_text(data[:end]) for end in windows) else None)


def _jpeg_traces(data: bytes) -> tuple[str, ...]:
    """The clues of a JPEG file, if they stand together: its tables are right in front of the
    picture data. In a large file of another type they come up as well, but anywhere."""
    end = ("EOI",) if _jpeg_clues(data)["EOI"] else ()
    places: dict[str | None, int] = {}
    for part in islice(_JPEG_PARTS.finditer(data), _MOST_PARTS):
        places[part.lastgroup] = part.start()
        if part.lastgroup == "SOS":
            first = part.start() - _TABLES_WINDOW
            tables = (name for name in _JPEG_TABLES if places.get(name, -1) >= max(0, first))
            traces = (*tables, "SOS", *end)
            if len(traces) >= _FEWEST_JPEG_CLUES:
                return traces
    return ()


def _guess(data: bytes) -> Candidate | None:
    """What the file was before its beginning got lost."""
    if _holds_picture(data):  # within something else
        return None
    png = tuple(name for name, there in _png_clues(data).items() if there)
    if _PNG_END in data[-_END_WINDOW:] or {"IDAT", "IEND"} <= set(png):
        return replace(_candidate(data, FileType.PNG), clues=png)
    if jpeg := _jpeg_traces(data):
        return replace(_candidate(data, FileType.JPEG), clues=jpeg)
    return None
