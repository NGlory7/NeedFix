import random
import time
from dataclasses import replace

import pytest
from bitmaps import HEALTHY, bmp, field, four_bits
from hypothesis import given, settings
from hypothesis import strategies as st

from needfix.edits import EditKind, apply_edits
from needfix.formats.bmp import read_info
from needfix.formats.bmp_repair import repair_header

KINDS = {"24 bit": bmp, "8 bit": lambda: bmp("P"), "4 bit": four_bits, "1 bit": lambda: bmp("1")}


def fixed(data, seconds=10):
    fix = repair_header(data, time.monotonic() + seconds)
    if fix.info:
        assert fix.start <= len(data)
    return fix


def same_picture(info, other):
    """Everything but the sizes of the file and of its pixels, which nobody needs."""
    unused = {"file_size": 0, "stated": 0, "palette": b""}
    return replace(info, **unused) == replace(other, **unused)


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_header_is_left_alone(kind):
    data = HEALTHY[kind]()
    fix = fixed(data)
    assert fix.edits == () and fix.unsolved == ()
    assert fix.info == read_info(data) and fix.start == fix.info.start


@pytest.mark.parametrize("kind", KINDS)
def test_junk_anywhere_in_the_header(kind):
    data = KINDS[kind]()
    info = read_info(data)
    rng = random.Random(kind)
    right = 0
    for place in range(54):
        junk = rng.randbytes(rng.randrange(1, 21))
        damaged = data[:place] + junk + data[place:]
        fix = fixed(damaged)
        assert fix.info and same_picture(fix.info, info), place
        repaired = apply_edits(damaged, fix.edits)
        right += repaired == data
        # Behind the last number that matters, the junk looks like a part of the picture.
        assert len(repaired) in (len(data), len(data) + len(junk))
        assert read_info(repaired) and repaired[:2] == b"BM"
    assert right >= 45


def test_overwritten_start():
    for seed in range(60):
        rng = random.Random(seed)
        data = KINDS[rng.choice(sorted(KINDS))]()
        damaged = bytearray(data)
        # Four of the bytes have no meaning. Alone they are no reason to change a file.
        meaningful = [*range(6), *range(10, 14)]
        for place in {rng.choice(meaningful), *rng.sample(range(14), rng.randrange(4))}:
            damaged[place] ^= rng.randrange(1, 256)
        fix = fixed(bytes(damaged))
        assert apply_edits(bytes(damaged), fix.edits) == data
        assert all(edit.kind is EditKind.REPLACE for edit in fix.edits)


@pytest.mark.parametrize("count", [1, 2, 6])
def test_missing_first_bytes(count):
    data = bmp()
    fix = fixed(data[count:])
    assert apply_edits(data[count:], fix.edits) == data


def test_junk_and_overwritten_bytes_together():
    data = bmp("P")
    for place in (0, 2, 9, 14, 20, 27, 33):
        damaged = field(data[:place] + b"\x31\x99\x07\x55\x12" + data[place:], 0, 0x1234, "<H")
        fix = fixed(damaged)
        assert fix.info and same_picture(fix.info, read_info(data)), place


def test_junk_in_the_palette():
    data = bmp("P")
    colours = (read_info(data).start - 54) // 4
    for seed in range(20):
        rng = random.Random(seed)
        place = rng.randrange(54, 54 + 4 * colours - 40)
        length = rng.randrange(4, 21)
        damaged = data[:place] + rng.randbytes(length) + data[place:]
        fix = fixed(damaged)
        repaired = apply_edits(damaged, fix.edits)
        assert len(repaired) == len(data)
        one, other = (file[54 : 54 + 4 * colours] for file in (repaired, data))
        wrong = sum(a != b for a, b in zip(one, other, strict=True))
        assert wrong <= 24 and repaired[54 + 4 * colours :] == data[54 + 4 * colours :]


def test_other_junk_in_the_picture_does_not_matter():
    data = bmp("L", 200, 120)
    for place in (3, 16, 25, 40):
        damaged = data[:9000] + b"some junk" + data[9000:]
        damaged = damaged[:place] + b"\x91\x02\x5b\x77" + damaged[place:]
        fix = fixed(damaged)
        assert fix.info and same_picture(fix.info, read_info(data)), place


@pytest.mark.parametrize("data", [b"", b"BM", bytes(2000), b"BM" + bytes(200), bmp()[:40]])
def test_nonsense_ends_quietly(data):
    begin = time.monotonic()
    fix = fixed(data, 2)
    assert fix.info is None and time.monotonic() - begin < 4
    assert sum(region.length for region in fix.unsolved) <= len(data)


def test_the_pixels_do_not_begin_behind_the_end():
    """Here the number of colours asks for more of them than there are bytes."""
    data = bmp("P", 17, 9)
    fixed(data[:41] + b"\x01\x00\x01" + data[46:])


@settings(max_examples=60)
@given(st.integers(0, 80), st.binary(min_size=1, max_size=30), st.integers(0, 40))
def test_any_damage_ends_in_time(place, new, gone):
    data = bmp("P", 17, 9)
    damaged = data[:place] + new + data[place + gone :]
    begin = time.monotonic()
    fix = fixed(damaged, 1)
    assert time.monotonic() - begin < 3
    apply_edits(damaged, fix.edits)
