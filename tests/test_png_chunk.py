import random
import time
import zlib

import pytest
from images import chunk

from needfix.edits import EditKind, Evidence, apply_edits
from needfix.formats.png_chunk import fix_chunk, frames

CONTENT = b"Comment\0" + random.Random(1).randbytes(400)
CHUNK = chunk(b"tEXt", CONTENT)
JUNK = b"\x9d\x5a\x11\x7e\xc3"


def fixes(raw, expected=b"tEXt"):
    return list(fix_chunk(raw, expected, time.monotonic() + 20))


def insert(raw, *places):
    for offset, junk in sorted(places, reverse=True):
        raw = raw[:offset] + junk + raw[offset:]
    return raw


def assert_repaired(raw, pieces, expected=b"tEXt"):
    first = fixes(raw, expected)[0]
    assert apply_edits(raw, first.edits) == CHUNK
    assert (first.name, first.content, first.pieces) == (b"tEXt", CONTENT, pieces)
    assert all(edit.evidence is Evidence.CERTAIN for edit in first.edits)
    return first


def test_healthy_chunk_needs_no_edit():
    assert assert_repaired(CHUNK, 0).edits == ()


# length, name, content and CRC, including every border between them
@pytest.mark.parametrize("offset", [0, 1, 3, 4, 5, 7, 8, 9, 200, 415, 416, 417, 419, 420])
@pytest.mark.parametrize("expected", [b"tEXt", None])
def test_one_piece_anywhere(offset, expected):
    edits = assert_repaired(insert(CHUNK, (offset, JUNK)), 1, expected).edits
    assert [edit.kind for edit in edits] == [EditKind.DELETE]


@pytest.mark.parametrize(
    "offsets", [(50, 300), (0, 200), (6, 200), (200, 418), (2, 418), (200, 420), (8, 416)]
)
def test_two_pieces(offsets):
    a, b = offsets
    assert_repaired(insert(CHUNK, (a, JUNK), (b, b"\x07\x08\x09")), 2)


def test_long_junk_is_removed_but_may_be_another_chunk():
    raw = insert(CHUNK, (123, random.Random(2).randbytes(900)))
    first = fixes(raw)[0]
    assert apply_edits(raw, first.edits) == CHUNK
    assert [(e.reason, e.evidence) for e in first.edits] == [("damaged-chunk", Evidence.PROBABLE)]
    harmless = insert(CHUNK, (123, bytes(128 + i % 64 for i in range(900))))
    assert_repaired(harmless, 1)


def test_changed_length_field():
    (edit,) = assert_repaired(b"\x44\x55" + CHUNK[2:], 0).edits
    assert (edit.kind, edit.offset, edit.data) == (EditKind.REPLACE, 0, CHUNK[:4])


@pytest.mark.parametrize("expected", [b"tEXt", None])
def test_changed_name(expected):
    (edit,) = assert_repaired(CHUNK[:4] + b"tE\x02t" + CHUNK[8:], 0, expected).edits
    assert (edit.kind, edit.offset, edit.data) == (EditKind.REPLACE, 4, b"tEXt")


def test_ihdr_length_is_always_known():
    ihdr = chunk(b"IHDR", bytes.fromhex("000000a0000000780802000000"))
    raw = b"\xc4\x91" + ihdr[2:15] + JUNK + ihdr[15:]
    first = fixes(raw, b"IHDR")[0]
    assert apply_edits(raw, first.edits) == ihdr


@pytest.mark.parametrize("offset", range(13))
def test_iend_with_junk_anywhere(offset):
    iend = chunk(b"IEND", b"")
    raw = insert(iend, (offset, JUNK))
    assert apply_edits(raw, fixes(raw, b"IEND")[0].edits) == iend


def test_data_behind_a_damaged_iend_is_reported_apart():
    iend = chunk(b"IEND", b"")
    hidden = random.Random(3).randbytes(5000)
    raw = insert(iend, (10, JUNK)) + hidden
    first = fixes(raw, b"IEND")[0]
    assert apply_edits(raw, first.edits) == iend
    assert [(e.reason, e.offset, e.length) for e in first.edits] == [
        ("junk", 10, 5),
        ("trailing", 17, 5000),
    ]


def test_overwritten_iend():
    iend = chunk(b"IEND", b"")
    raw = iend[:9] + b"\x01\x02" + iend[11:]
    assert apply_edits(raw, fixes(raw, b"IEND")[0].edits) == iend


def test_overwritten_content_is_not_solved():
    assert fixes(CHUNK[:100] + b"\x01\x02\x03" + CHUNK[103:]) == []


def test_content_always_has_the_right_crc():
    raw = insert(CHUNK, (50, JUNK), (300, b"\x07\x08\x09"))
    for fix in fixes(raw):
        repaired = apply_edits(raw, fix.edits)
        assert repaired == chunk(fix.name, fix.content)
        assert int.from_bytes(repaired[-4:]) == zlib.crc32(fix.name + fix.content)


@pytest.mark.parametrize("raw", [b"", b"\0", b"tEXt", bytes(11), bytes(40), b"IDAT" * 5])
def test_nonsense_is_not_solved(raw):
    assert fixes(raw) == [] and fixes(raw, None) == []


def test_first_frame_is_the_undamaged_one():
    raw = insert(CHUNK, (50, JUNK), (90, JUNK), (300, JUNK))
    frame = next(frames(raw, b"tEXt"))
    assert (frame.name, frame.length, frame.body, frame.edits) == (b"tEXt", 408, 8, ())


@pytest.mark.parametrize("front", [b"\x44\x55" + CHUNK[2:4], b"\0\0" + JUNK, JUNK + CHUNK[:4]])
def test_damaged_length_and_junk_behind_the_chunk(front):
    raw = front + CHUNK[4:] + b"\0\0\0\x91\x92"
    assert apply_edits(raw, fixes(raw)[0].edits) == CHUNK


def test_rare_places_are_only_searched_while_there_is_patience():
    now = time.monotonic()
    content = insert(CHUNK, (60, JUNK), (300, b"\x07\x08\x09"))
    crc = insert(CHUNK, (60, JUNK), (418, b"\x07\x08\x09"))
    for raw, impatient in ((content, 1), (crc, 0)):
        assert len(list(fix_chunk(raw, b"tEXt", now + 20, patience=now + 20))) == 1
        assert len(list(fix_chunk(raw, b"tEXt", now + 20, patience=now))) == impatient
