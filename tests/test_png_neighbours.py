"""Damage in several chunks at once. Nothing that was lost may be called verified."""

import random
import struct
import time
import zlib

import pytest
from images import chunk, png

from needfix.edits import Evidence, apply_edits
from needfix.formats import repair as repair_any
from needfix.formats.base import Outcome
from needfix.formats.png_chunk import frames
from needfix.identify import FileType

SIG = b"\x89PNG\r\n\x1a\n"
JUNK = b"\x9d\x5a\x11\x7e\xc3"
IEND = chunk(b"IEND", b"")


def repair(data, seconds=20):
    result = repair_any(FileType.PNG, data, time.monotonic() + seconds)
    assert result is not None and apply_edits(data, result.edits) == result.data
    return result


def build(*chunks):
    return SIG + b"".join(chunk(name, content) for name, content in chunks)


def places(*chunks):
    """Where each chunk starts."""
    result, position = [], len(SIG)
    for _, content in chunks:
        result.append(position)
        position += len(content) + 12
    return result


def insert(data, *pieces):
    for offset, junk in sorted(pieces, reverse=True):
        data = data[:offset] + junk + data[offset:]
    return data


ROWS = b"".join(b"\0" + bytes((x // 8 + y // 8) % 16 for x in range(64)) for y in range(64))
PALETTE = [
    (b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 3, 0, 0, 0)),
    (b"gAMA", struct.pack(">I", 45455)),
    (b"PLTE", bytes(range(48))),
    (b"tRNS", bytes(range(0, 160, 10))),
    (b"IDAT", zlib.compress(ROWS)),
    (b"tEXt", b"Comment\0flag{hidden in the text}"),
    (b"IEND", b""),
]
PICTURE = build(*PALETTE)
STARTS = dict(zip((name for name, _ in PALETTE), places(*PALETTE), strict=True))


@pytest.mark.parametrize(
    ("first", "second"),
    [(b"IHDR", b"gAMA"), (b"gAMA", b"PLTE"), (b"PLTE", b"tRNS"), (b"IDAT", b"tEXt")],
)
@pytest.mark.parametrize("inside", [5, 6, 7])
def test_split_name_behind_any_damaged_chunk(first, second, inside):
    data = insert(
        PICTURE, (STARTS[first] + 10, JUNK), (STARTS[second] + inside, b"\x01\x02\x03\x04")
    )
    result = repair(data)
    assert result.data == PICTURE and result.outcome is Outcome.VERIFIED


@pytest.mark.parametrize("seed", range(40))
def test_two_neighbours_are_exact_or_not_verified(seed):
    rng = random.Random(seed)
    index = rng.randrange(len(PALETTE) - 1)
    pieces = []
    for name, content in PALETTE[index : index + 2]:
        for _ in range(rng.choice([1, 1, 2])):
            junk = rng.randbytes(rng.randint(1, 30))
            pieces.append((STARTS[name] + rng.randrange(len(content) + 12), junk))
    result = repair(insert(PICTURE, *pieces), seconds=4)
    assert result.data == PICTURE or result.outcome is not Outcome.VERIFIED


def test_unsolvable_neighbour_is_reported():
    """The name of tRNS is split and its content overwritten, so it cannot be saved."""
    start = STARTS[b"tRNS"]
    data = bytearray(PICTURE)
    data[start + 10 : start + 14] = b"\xff\xfe\xfd\xfc"
    data = insert(bytes(data), (STARTS[b"PLTE"] + 20, JUNK), (start + 6, JUNK))
    result = repair(data)
    assert result.outcome is Outcome.OPENS
    left_out = [e for e in result.edits if e.evidence is Evidence.PROBABLE]
    assert any(edit.length >= 12 and edit.reason != "junk" for edit in left_out)


def big_text(seed, count):
    """A long text chunk with so much junk that wrong solutions fit its CRC."""
    rng = random.Random(seed)
    chunks = [PALETTE[0], *PALETTE[2:5], (b"iTXt", rng.randbytes(8000)), (b"IEND", b"")]
    start = places(*chunks)[4]
    at = sorted(rng.sample(range(8, 8008), count))
    pieces = [(start + place, rng.randbytes(rng.randint(4, 20))) for place in at]
    original = build(*chunks)
    return original, insert(original, *pieces)


@pytest.mark.parametrize("count", [2, 3, 4])
def test_accidental_crc_outside_the_picture_is_not_verified(count):
    for seed in range(12):
        original, damaged = big_text(seed, count)
        result = repair(damaged, seconds=10)
        assert result.outcome is Outcome.OPENS or result.data == original
        assert result.outcome is not Outcome.VERIFIED or count == 1


def test_small_chunk_with_two_pieces_is_still_verified():
    start = STARTS[b"tEXt"]
    data = insert(PICTURE, (start + 12, JUNK), (start + 30, b"\x01\x02\x03"))
    result = repair(data)
    assert result.data == PICTURE and result.outcome is Outcome.VERIFIED


def test_unproven_picture_chunk_is_only_probable():
    """The second chunk is cut, so only the CRC speaks for the two pieces in the first."""
    content = zlib.compress(ROWS, 0)
    half = len(content) // 2
    chunks = [PALETTE[0], PALETTE[2], (b"IDAT", content[:half]), (b"IDAT", content[half:])]
    data, starts = build(*chunks), places(*chunks)
    damaged = insert(data, (starts[2] + 300, JUNK), (starts[2] + 900, JUNK))[:-600]
    result = repair(damaged, seconds=6)
    assert result.outcome is Outcome.PARTIAL
    junk = [e for e in result.edits if e.reason == "junk" and e.offset < starts[3]]
    assert junk and {edit.evidence for edit in junk} == {Evidence.PROBABLE}


HIDDEN = b"PK\x03\x04" + random.Random(8).randbytes(480)


@pytest.mark.parametrize("inside", [2, 5, 7, 9])
def test_hidden_data_behind_a_damaged_iend_is_reported(inside):
    data = insert(png() + HIDDEN, (len(png()) - 12 + inside, JUNK))
    result = repair(data)
    assert result.data == png() and result.outcome is Outcome.VERIFIED
    (trailing,) = [edit for edit in result.edits if edit.reason == "trailing"]
    assert data[trailing.offset : trailing.offset + trailing.length] == HIDDEN


def test_hidden_data_is_reported_when_the_chunk_before_iend_is_damaged_too():
    data = png()[:-8] + b"\x01\x02\x03\x04" + png()[-4:] + HIDDEN  # the name is overwritten
    result = repair(insert(data, (len(png()) - 200, JUNK)))
    assert result.data == png()
    (trailing,) = [edit for edit in result.edits if edit.reason == "trailing"]
    assert data.endswith(HIDDEN) and trailing.length == len(HIDDEN)


@pytest.mark.parametrize("length", [20, 64, 65, 300, 5000])
def test_junk_of_any_length_behind_the_signature(length):
    result = repair(insert(png(), (8, random.Random(length).randbytes(length))))
    assert result.data == png() and result.outcome in (Outcome.VERIFIED, Outcome.OPENS)


@pytest.mark.parametrize("length", [65, 90])
def test_long_junk_between_chunks_is_junk(length):
    junk = bytes(128 + i % 64 for i in range(length))  # no letters, so it is no lost chunk
    result = repair(insert(PICTURE, (STARTS[b"IDAT"], junk)))
    assert result.data == PICTURE and result.outcome is Outcome.VERIFIED


def test_unsolvable_palette_keeps_the_picture():
    start = STARTS[b"PLTE"]
    pieces = [(start + at, random.Random(at).randbytes(7)) for at in (10, 25, 45)]
    result = repair(insert(PICTURE, *pieces))
    assert result.outcome is Outcome.OPENS
    assert "PLTE" in [region.label for region in result.unsolved]


def test_wrong_guesses_do_not_hide_the_picture(monkeypatch):
    """A partial result is not made worse by the deletions that only seemed right."""
    from needfix.formats import png_repair

    one = png(idat_size=10**9)
    damaged = insert(one, *((60 + 4000 * n, random.Random(n).randbytes(9)) for n in range(2, 9)))

    class Wrong:
        def __init__(self, *_):
            self.best = self
            self.deletions = ((10, 40),)

        def __iter__(self):
            return iter(())

    monkeypatch.setattr(png_repair.ManyPieces, "search", lambda self, *args: Wrong())
    assert repair(damaged, seconds=3).outcome is Outcome.PARTIAL


def not_lost(data, original):
    """The result is exact, or it does not claim to be."""
    result = repair(data, seconds=5)
    return result.data == original or result.outcome is not Outcome.VERIFIED


def test_chunk_inside_a_deletion_that_starts_in_the_length():
    """Three neighbours are damaged. The first bytes of all their lengths are the same."""
    long = random.Random(4).randbytes(60)
    data = insert(
        PICTURE,
        (STARTS[b"gAMA"] + 6, long),
        (STARTS[b"PLTE"] + 3, JUNK),
        (STARTS[b"PLTE"] + 6, long),
        (STARTS[b"tRNS"] + 3, JUNK),
    )
    assert not_lost(data, PICTURE)


def test_neighbour_whose_crc_ends_alike_is_not_lost():
    """The last byte of both CRCs is equal, so junk could also begin one byte earlier."""
    ihdr, idat = PALETTE[0], PALETTE[4]
    first = next(
        content
        for number in range(5000)
        for content in [b"a\0first %d" % number]
        if chunk(b"tEXt", content)[-1] == chunk(b"tEXt", b"b\0second")[-1]
    )
    chunks = [ihdr, PALETTE[2], (b"tEXt", first), (b"tEXt", b"b\0second"), idat, (b"IEND", b"")]
    original, starts = build(*chunks), places(*chunks)
    data = insert(original, (starts[2] + 10, JUNK), (starts[3] + 6, JUNK))
    result = repair(data)
    assert result.data == original and result.outcome is Outcome.VERIFIED


def test_neighbour_with_the_same_length_is_not_lost():
    chunks = [PALETTE[0], PALETTE[2], (b"tEXt", b"a\0flag{1}"), (b"tEXt", b"b\0flag{2}")]
    chunks += [PALETTE[4], (b"IEND", b"")]
    original, starts = build(*chunks), places(*chunks)
    for one in range(8, 25, 3):
        for other in range(1, 8):
            data = insert(original, (starts[2] + one, JUNK), (starts[3] + other, JUNK))
            assert not_lost(data, original)


def test_chunk_in_front_of_a_damaged_iend_is_not_lost():
    chunks = [*PALETTE[:5], (b"tIME", bytes([7, 230, 5, 6, 7, 8, 9])), (b"IEND", b"")]
    original, starts = build(*chunks), places(*chunks)
    for inside in (1, 5, 6, 7):
        long = random.Random(inside).randbytes(40)
        data = insert(
            original, (starts[5] + 5, JUNK), (starts[5] + 7, long), (starts[6] + inside, JUNK)
        )
        assert not_lost(data, original)


def test_long_junk_inside_the_picture_data_is_certain():
    data = insert(PICTURE, (STARTS[b"IDAT"] + 60, random.Random(6).randbytes(3000)))
    result = repair(data)
    assert result.data == PICTURE and result.outcome is Outcome.VERIFIED


@pytest.mark.parametrize("seed", [23, 24, 44, 77, 95, 108, 131, 152])
def test_hopeless_text_in_front_of_a_damaged_iend_is_not_lost(seed):
    """Neither the text nor the end can be recognised. The text is not data behind the end."""
    rng = random.Random(seed)
    pieces = [
        (STARTS[b"tEXt"] + rng.randrange(0, 45), rng.randbytes(rng.randint(1, 60)))
        for _ in range(rng.choice([2, 3, 4]))
    ] + [
        (STARTS[b"IEND"] + rng.randrange(1, 12), rng.randbytes(rng.randint(1, 60)))
        for _ in range(rng.choice([1, 2, 3]))
    ]
    result = repair(insert(PICTURE, *pieces), seconds=4)
    assert result.data == PICTURE or result.outcome is Outcome.OPENS


def test_overwritten_iend_is_told_apart_from_other_bytes():
    hidden = random.Random(2).randbytes(200)
    for damaged in (IEND[:6] + b"\1\2" + IEND[8:], b"\1" + IEND[1:], IEND[:-3] + b"\1\2\3"):
        result = repair(PICTURE[:-12] + damaged + hidden)
        assert result.data == PICTURE
        (trailing,) = [edit for edit in result.edits if edit.reason == "trailing"]
        assert trailing.length == len(hidden)


def test_neighbour_is_not_lost_when_many_pieces_are_searched():
    """Three pieces in the picture data, and tRNS hides in the junk in front of its name."""
    starts, body = STARTS, STARTS[b"IDAT"]
    long = bytes(200 + i % 40 for i in range(26))
    pieces = [(starts[b"tRNS"] + 1, long), (starts[b"tRNS"] + 7, JUNK)]
    pieces += [(body + at, bytes([at]) * 9) for at in (30, 60, 80)]
    for more in ([], [(body + 1, JUNK)]):
        assert not_lost(insert(PICTURE, *pieces, *more), PICTURE)


def test_every_reading_of_a_chunk_doubts_a_long_deletion():
    raw = PICTURE[STARTS[b"tRNS"] : STARTS[b"tEXt"]]
    raw = raw[:6] + JUNK + raw[6:]  # the name of tRNS is split
    found = [f for f in frames(raw, b"IDAT") if f.edits and f.edits[0].length >= 12]
    assert found and all(f.edits[0].reason == "damaged-chunk" for f in found)


def test_bytes_at_the_end_are_reported_with_their_place():
    """Nothing is left of the last chunk, and what is there instead cannot be a chunk."""
    rest = bytes(150 + i % 90 for i in range(200))
    result = repair(PICTURE[:-12] + rest)
    assert result.data == PICTURE and result.outcome is Outcome.VERIFIED
    (edit,) = [edit for edit in result.edits if edit.length]
    assert (edit.reason, edit.offset, edit.length) == ("trailing", len(PICTURE) - 12, 200)
