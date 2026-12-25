"""Data that was hidden behind the end of a picture.

A picture is complete without it, so the repair leaves it out. But it can be the most
interesting part of the file, so it is worth knowing what it is.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from needfix.edits import Edit, EditKind

_KNOWN = (
    (b"PK\x03\x04", "zip"),
    (b"PK\x05\x06", "zip"),
    (b"Rar!\x1a\x07", "rar"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b\x08", "gz"),
    (b"BZh", "bz2"),
    (b"\xfd7zXZ\0", "xz"),
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"OggS", "ogg"),
    (b"ID3", "mp3"),
    (b"\x7fELF", "elf"),
    (b"SQLite format 3\0", "sqlite"),
)
_LONGEST_JUNK = 64
"""Fewer bytes than that are more likely junk, if nothing is known about them."""
_SHORTEST_TEXT = 6
_LONGEST_UNIT = 4
"""Junk may be a few bytes again and again, which by chance are letters."""
_BITMAP_HEADERS = (12, 40, 52, 56, 64, 108, 124)


@dataclass(frozen=True, slots=True)
class Extra:
    offset: int
    data: bytes
    suffix: str
    """How the name of such a file ends, or `bin` if its type is not known."""
    length: int = 0
    """The number of bytes. They are forgotten as soon as they are written."""


def find_extra(data: bytes, edits: Iterable[Edit]) -> Extra | None:
    """What the repair has left out behind the end, unless it looks like junk."""
    for edit in edits:
        behind = edit.kind is EditKind.DELETE and edit.reason == "trailing"
        if behind and edit.offset + edit.length == len(data):
            return _examined(data[edit.offset :], edit.offset)
    return None


def _examined(content: bytes, offset: int) -> Extra | None:
    known = known_file(content, _LONGEST_JUNK)
    # What stands in front of a file is junk or belongs to the picture, unless it can be read.
    if known and not is_text(content[: known[0]]):
        place, suffix = known
        found = content[place:]
        return Extra(offset + place, found, suffix, len(found))
    text = is_text(content)
    if text or len(content) > _LONGEST_JUNK:
        return Extra(offset, content, "txt" if text else "bin", len(content))
    return None


def known_file(content: bytes, most: int = 0) -> tuple[int, str] | None:
    """Where a file of a known type begins, not farther away than that, and how its name
    ends."""
    found = [
        (place, suffix)
        for signature, suffix in _KNOWN
        if (place := content.find(signature, 0, most + len(signature))) >= 0
    ]
    if content.startswith(b"BM") and int.from_bytes(content[14:18], "little") in _BITMAP_HEADERS:
        found.append((0, "bmp"))
    return min(found, default=None)


def is_text(content: bytes) -> bool:
    """Whether somebody could read this."""
    coded = content.rstrip(b"\0\x1a")
    try:
        if content.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = content[: len(content) // 2 * 2].decode("utf-16")
        else:
            text = coded.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    text = text.strip("\0\x1a \t\r\n")
    if len(text) < _SHORTEST_TEXT or not all(c.isprintable() or c.isspace() for c in text):
        return False
    return not any(text[size:] == text[:-size] for size in range(1, _LONGEST_UNIT + 1))
