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
_MOST_PADDING = 3


@dataclass(frozen=True, slots=True)
class Extra:
    offset: int
    data: bytes
    suffix: str
    """How the name of such a file ends, or `bin` if its type is not known."""


def find_extra(data: bytes, edits: Iterable[Edit]) -> Extra | None:
    """What the repair has left out behind the end, unless it looks like junk."""
    for edit in edits:
        behind = edit.kind is EditKind.DELETE and edit.reason == "trailing"
        if not behind or edit.offset + edit.length != len(data):
            continue
        content = data[edit.offset :]
        if known := known_file(content):
            place, suffix = known
            return Extra(edit.offset + place, content[place:], suffix)
        if _is_text(content) or len(content) > _LONGEST_JUNK:
            return Extra(edit.offset, content, "txt" if _is_text(content) else "bin")
    return None


def known_file(content: bytes) -> tuple[int, str] | None:
    """Where a file of a known type begins, and how its name ends. A few bytes in front of it
    may belong to the picture."""
    for place in range(_MOST_PADDING + 1):
        for signature, suffix in _KNOWN:
            if content.startswith(signature, place):
                return place, suffix
    return None


def _is_text(content: bytes) -> bool:
    try:
        text = content.decode("utf-8").strip()
    except UnicodeDecodeError:
        return False
    # One letter again and again is no text.
    several = len(set(text)) >= _SHORTEST_TEXT // 2
    return (
        len(text) >= _SHORTEST_TEXT
        and several
        and all(c.isprintable() or c.isspace() for c in text)
    )
