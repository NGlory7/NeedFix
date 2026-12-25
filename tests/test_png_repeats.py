import random
import time
import zlib

import pytest
from images import chunk, photo, png

from needfix.corrupt import CorruptionOptions, JunkStyle, corrupt
from needfix.edits import EditKind, Evidence, apply_edits
from needfix.formats import Outcome
from needfix.formats.png_repair import repair, repair_with_puzzle
from needfix.formats.png_repeats import repeated_junk, repeats, translated
from needfix.identify import FileType
from needfix.screens import open_session
from needfix.session import Phase


def damaged(original, style, count, seed=1, *, header=True):
    options = CorruptionOptions(
        seed=seed, insertions=count, styles=(style,), damage_header=header, min_length=6
    )
    return corrupt(original, options)


def repaired(data, seconds=20):
    result = repair(data, time.monotonic() + seconds)
    assert apply_edits(data, result.edits) == result.data
    return result


@pytest.mark.parametrize("style", [JunkStyle.REPEATED_BYTE, JunkStyle.PATTERN])
@pytest.mark.parametrize("seed", range(3))
def test_many_pieces_that_repeat_themselves(style, seed):
    original = photo()
    damage = damaged(original, style, 12, seed)
    begin = time.monotonic()
    result = repaired(damage.data)
    assert result.outcome is Outcome.VERIFIED and result.data == original
    assert time.monotonic() - begin < 10
    deleted = [edit for edit in result.edits if edit.kind is EditKind.DELETE]
    assert all(edit.evidence is Evidence.CERTAIN for edit in deleted)
    assert sum(edit.length for edit in deleted) == len(damage.data) - len(original)


@pytest.mark.parametrize("value", [0x00, 0x41, 0xFF, 0x9D])
def test_it_does_not_matter_which_byte_it_is(value):
    original = photo()
    data = original
    for place in range(95_000, 5_000, -9_000):
        data = data[:place] + bytes([value]) * (place % 30 + 5) + data[place:]
    assert repaired(data).data == original


def test_two_other_pieces_among_them():
    original = photo()
    rng = random.Random(5)
    data = damaged(original, JunkStyle.REPEATED_BYTE, 6, 3).data
    for place in (60_000, 21_000):
        data = data[:place] + rng.randbytes(8) + data[place:]
    result = repaired(data, 40)
    assert result.outcome is Outcome.VERIFIED and result.data == original


def test_healthy_data_that_repeats_itself_stays():
    """Pixels that are not compressed repeat themselves everywhere."""
    row = b"\0" + bytes([7, 7, 7, 9, 9, 9] * 20)
    pixels = zlib.compress(row * 40, 0)
    header = (40).to_bytes(4) + (40).to_bytes(4) + b"\x08\x02\0\0\0"
    original = b"\x89PNG\r\n\x1a\n" + b"".join(
        chunk(name, content)
        for name, content in ((b"IHDR", header), (b"IDAT", pixels), (b"IEND", b""))
    )
    assert repaired(original).edits == ()
    damage = damaged(original, JunkStyle.REPEATED_BYTE, 1, header=False)
    result = repaired(damage.data)
    assert result.outcome is Outcome.VERIFIED and result.data == original


def test_repeats_are_found_whole():
    noise = bytes(range(1, 60))
    data = noise + b"\x07" * 9 + noise + b"\x08\x09" * 4 + b"\x08" + noise + b"abcabcabca" + noise
    found = [(run.place, run.length, run.unit) for run in repeats(data, 0, len(data))]
    assert found == [(59, 9, 1), (127, 9, 2), (195, 10, 3)]
    assert repeats(noise + b"\x07" * 3 + noise, 0, 200) == []
    assert repeats(b"", 0, 0) == []


def test_edits_of_the_shorter_file_fit_the_longer_one():
    data = b"abXXcdefYYghij"
    left = ((2, 2), (8, 2))
    assert apply_edits(data, translated([], left)) == b"abcdefghij"
    from needfix.edits import Edit

    edits = [
        Edit.replace(0, b"Q", "header", Evidence.PROBABLE),
        Edit.delete(1, 2, "junk", Evidence.CERTAIN),
        Edit.insert(6, b"++", "header", Evidence.PROBABLE),
        Edit.delete(9, 1, "trailing", Evidence.PROBABLE),
    ]
    wanted = apply_edits(b"abcdefghij", edits)
    whole = translated(edits, left)
    assert apply_edits(data, whole) == wanted
    assert whole[1].offset == 1 and whole[1].length == 4  # both together are one piece


def test_no_time_is_lost_if_two_pieces_can_explain_it():
    """A repeat that belongs to the picture must not delay the search for other junk."""
    content = random.Random(2).randbytes(900) + b"\x07" * 12 + random.Random(3).randbytes(900)
    body = chunk(b"IHDR", bytes(13)) + chunk(b"IDAT", content)
    data = b"\x89PNG\r\n\x1a\n" + body[:200] + bytes(range(150, 180)) + body[200:]
    data += chunk(b"IEND", b"")
    assert repeated_junk(data, lambda: False) == ()
    # With much more junk than two pieces, it is worth a try.
    data = data.replace(b"\x07" * 12, b"\x07" * 60)
    assert [length for _, length in repeated_junk(data, lambda: False)] == [60]


@pytest.mark.parametrize("count", [1, 2])
def test_random_junk_is_found_as_before(count):
    original = png(idat_size=10**9)
    result = repaired(damaged(original, JunkStyle.RANDOM, count, header=False).data)
    assert result.outcome is Outcome.VERIFIED and result.data == original


def test_no_puzzle_is_left_and_the_screen_is_done_at_once():
    original = photo()
    data = damaged(original, JunkStyle.REPEATED_BYTE, 10).data
    result, puzzle = repair_with_puzzle(data, time.monotonic() + 20)
    assert result.outcome is Outcome.VERIFIED and puzzle is None
    session = open_session(FileType.PNG, data, 10, 1)
    session.start()
    try:
        view = session.view()
        end = time.monotonic() + 20
        while view.phase is Phase.WORKING and time.monotonic() < end:
            view = session.wait(view.version, 1)
        assert view.phase is Phase.SOLVED and session.output().data == original
    finally:
        session.close()
