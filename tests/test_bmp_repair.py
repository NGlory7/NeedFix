import io
import random
import struct
import time

import pytest
from bitmaps import HEALTHY, bmp, field, four_bits
from hypothesis import given, settings
from hypothesis import strategies as st
from images import _shapes
from PIL import Image

from needfix.bench import right_share
from needfix.deletions import remove
from needfix.edits import apply_edits
from needfix.formats import Outcome
from needfix.formats.bmp import read_info
from needfix.formats.bmp_repair import repair
from needfix.formats.bmp_rows import find_junk


def photo(mode="RGB", width=200, height=150, **options):
    """A smooth picture with a few shapes and a little grain."""
    image = _shapes(width, height)
    image = image.quantize(256) if mode == "P" else image.convert(mode)
    buffer = io.BytesIO()
    image.save(buffer, "BMP", **options)
    return buffer.getvalue()


def with_junk(data, places, seed=0):
    rng = random.Random(seed)
    for place in sorted(places, reverse=True):
        data = data[:place] + rng.randbytes(rng.randrange(4, 21)) + data[place:]
    return data


def places(data, count, seed):
    start = read_info(data).start
    return random.Random(seed).sample(range(start, len(data)), count)


def repaired(data, seconds=30):
    result = repair(data, time.monotonic() + seconds)
    assert apply_edits(data, result.edits) == result.data
    assert result.outcome is not Outcome.VERIFIED
    return result


@pytest.mark.parametrize("mode", ["L", "RGB", "P", "RGBA"])
def test_one_piece_comes_back(mode):
    original = photo(mode)
    same = 0
    for seed in range(8):
        result = repaired(with_junk(original, places(original, 1, seed), seed))
        assert result.outcome is Outcome.OPENS and len(result.data) == len(original)
        assert right_share(original, result.data) > 0.97
        same += result.data == original
    assert same >= 4


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("mode", ["L", "RGB"])
def test_three_pieces(mode, seed):
    original = photo(mode, 300, 200)
    result = repaired(with_junk(original, places(original, 3, seed), seed))
    assert result.outcome is Outcome.OPENS and len(result.data) == len(original)
    assert right_share(original, result.data) > 0.95


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files_are_left_alone(kind):
    data = HEALTHY[kind]()
    result = repaired(data)
    assert result.edits == () and result.data == data
    assert result.outcome is Outcome.OPENS and result.unsolved == ()


@pytest.mark.parametrize("mode", ["L", "RGB", "P"])
@pytest.mark.parametrize("size", [4, 40, 64, 5000])
def test_hidden_data_behind_a_healthy_picture(mode, size):
    original = photo(mode)
    hidden = random.Random(size).randbytes(size)
    result = repaired(original + hidden)
    assert result.data == original
    # So few bytes could just as well be junk in the picture that does not show.
    assert result.outcome is (Outcome.OPENS if size > 64 else Outcome.PARTIAL)
    assert [(edit.offset, edit.length, edit.reason) for edit in result.edits] == [
        (len(original), size, "trailing")
    ]


def test_junk_and_hidden_data_together():
    original = photo("RGB", 300, 200)
    info = read_info(original)
    where = [info.start + row * info.stride + 300 for row in (60, 140)]
    damaged = with_junk(original, where, 5) + bytes(range(200)) + bytes(100)
    result = repaired(damaged)
    assert right_share(original, result.data) > 0.95
    assert [edit.length for edit in result.edits if edit.reason == "trailing"] == [300]


def test_three_pieces_in_one_row_are_worked_out_together():
    """If the gains of close pieces were only added up, more of them would always win."""
    original = photo("RGB", 300, 200)
    info = read_info(original)
    row = info.start + 90 * info.stride
    result = repaired(with_junk(original, [row + 100, row + 380, row + 700], 2))
    assert result.data[: row + 100] == original[: row + 100]
    assert result.data[row + 720 :] == original[row + 720 :]


def test_one_long_piece_is_found_by_its_length():
    original = photo("RGB", 300, 200)
    place = read_info(original).start + 70 * 900 + 333
    junk = random.Random(4).randbytes(1500)
    result = repaired(original[:place] + junk + original[place:])
    assert result.data == original


def test_two_pieces_in_one_row_do_not_spoil_the_others():
    original = photo("RGB", 300, 200)
    info = read_info(original)
    row = info.start + 90 * info.stride
    where = [row + 150, row + 700, info.start + 30 * info.stride + 9, row + 60 * info.stride]
    result = repaired(with_junk(original, where, 1))
    assert right_share(original, result.data) > 0.9 and len(result.data) == len(original)


def test_a_profile_behind_the_pixels_stays():
    original = HEALTHY["profile behind"]()
    place = read_info(original).start + 3000
    result = repaired(original[:place] + b"\x91\x02\x5b\x77\x31" + original[place:])
    assert result.data.endswith(b"profile" * 40) and len(result.data) == len(original)
    assert result.outcome is Outcome.OPENS


def test_top_down_pictures_and_damaged_headers():
    original = HEALTHY["top down"]()
    place = read_info(original).start + 4000
    damaged = original[:place] + b"\x91\x02\x5b\x77\x31\x08" + original[place:]
    damaged = b"XX\x12\x34" + damaged[4:20] + b"\x99\x42\x17" + damaged[20:]
    result = repaired(damaged)
    assert right_share(original, result.data) > 0.95 and result.outcome is Outcome.OPENS


@pytest.mark.parametrize("size", [(1, 1), (3, 2), (16, 16), (500, 3), (2, 300)])
@pytest.mark.parametrize("mode", ["1", "L", "RGB"])
def test_small_and_plain_pictures(size, mode):
    for image in (Image.new("RGB", size, (200, 30, 90)), _shapes(*size)):
        buffer = io.BytesIO()
        image.convert(mode).save(buffer, "BMP")
        original = buffer.getvalue()
        start = read_info(original).start
        for seed in range(4):
            place = random.Random(seed).randrange(start, len(original) + 1)
            result = repaired(with_junk(original, [place], seed))
            assert result.outcome in (Outcome.OPENS, Outcome.PARTIAL)
            assert len(result.data) == len(original)


def test_four_bits():
    original = four_bits(200, 120)
    place = read_info(original).start + 5000
    result = repaired(original[:place] + b"\x91\x02\x5b\x77\x31" + original[place:])
    assert right_share(original, result.data) > 0.95


def test_budget_is_kept():
    data = bmp("L", 200, 100)
    start = read_info(data).start
    header = field(field(data[:start], 18, 9000), 22, 9000)
    begin = time.monotonic()
    result = repaired(header + bytes(range(1, 251)) * 324_000 + b"junk" * 5, 0.5)
    assert time.monotonic() - begin < 3
    assert not result.in_time
    assert result.outcome is Outcome.PARTIAL and result.unsolved


def test_missing_end():
    original = photo()
    result = repaired(original[:-2000])
    assert result.outcome in (Outcome.PARTIAL, Outcome.FAILED)
    assert result.unsolved


def test_huge_sizes_are_refused():
    from needfix.errors import NeedFixError

    data = field(field(bmp(), 18, 60_000), 22, 60_000)
    try:
        assert repaired(data, 2).outcome is not Outcome.OPENS
    except NeedFixError as error:
        assert "piksel" in str(error)


def test_compressed_files_only_get_their_header_repaired():
    data = photo("P")[:-5000]
    size = int.from_bytes(data[34:38], "little") - 5000
    result = repaired(field(field(field(data, 30, 1), 34, size), 2, len(data)))
    assert not result.checked and result.data[30] == 1


def test_no_way_deletes_more_than_there_is():
    original = photo("L", 120, 80)
    info = read_info(original)
    for seed in range(6):
        damaged = with_junk(original, places(original, 4, seed), seed)[info.start :]
        way = find_junk(damaged, info)
        assert way.finished
        rest = remove(damaged, way.deletions)
        assert len(rest) - way.trailing == info.size


@settings(max_examples=60)
@given(st.integers(0, 2000), st.binary(min_size=1, max_size=40), st.integers(0, 60))
def test_any_damage_ends_quietly(place, new, gone):
    data = bmp("L", 40, 25)
    place %= len(data)
    damaged = data[:place] + new + data[place + gone :]
    result = repaired(damaged, 2)
    if result.outcome is Outcome.OPENS:
        info = read_info(result.data)
        assert info.end <= len(result.data)


def test_numbers_of_the_header_fit_in_the_end():
    original = photo("P")
    damaged = with_junk(b"zz" + original[2:], places(original, 2, 3), 3)
    result = repaired(damaged)
    size = struct.unpack("<I", result.data[2:6])[0]
    assert size == len(result.data) == len(original)
