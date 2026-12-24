import io
import random
import struct
import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from images import jpeg, jpeg_photo
from PIL import Image

from needfix.bench import right_share
from needfix.corrupt import CorruptionOptions, corrupt
from needfix.edits import Evidence, apply_edits
from needfix.formats import Outcome
from needfix.formats.jpeg import read_frame, segments, write_segment
from needfix.formats.jpeg_header import _cost, repair_header
from needfix.formats.jpeg_repair import repair

EXIF = write_segment(0xE1, b"Exif\0\0" + bytes(range(200)) * 3)


def photo(**options):
    return jpeg_photo(240, 160, **options)


def with_junk(data, label, seed, longest=20):
    """The file with one piece of junk somewhere in the segment."""
    found, _ = segments(data)
    place = next(segment for segment in found if segment.label == label)
    rng = random.Random(seed)
    offset = rng.randrange(place.offset, place.end)
    return data[:offset] + rng.randbytes(rng.randint(1, longest)) + data[offset:]


def fixed(data):
    """The file with a repaired header, and what the header says then."""
    fix = repair_header(data, time.monotonic() + 20)
    result = apply_edits(data, fix.edits)
    assert fix.frame is not None
    assert read_frame(segments(result)[0]) == fix.frame
    assert result[segments(result)[1] :] == data[fix.start :]
    return result, fix


@pytest.mark.parametrize("subsampling", [0, 2])
def test_healthy_header_is_left_alone(subsampling):
    data = photo(subsampling=subsampling)
    result, fix = fixed(data)
    assert result == data and fix.edits == () and fix.unsolved == ()


@pytest.mark.parametrize("label", ["DQT", "SOF0", "DHT", "SOS", "APP0"])
@pytest.mark.parametrize("seed", range(5))
def test_one_piece_in_a_segment(label, seed):
    data = photo(subsampling=2 * (seed % 2), optimize=seed > 2)
    _, fix = fixed(with_junk(data, label, seed))
    assert fix.frame == read_frame(segments(data)[0])


@pytest.mark.parametrize("quality", [30, 75, 95])
def test_brightness_tables_come_back(quality):
    data = photo(quality=quality)
    for seed in range(6):
        _, fix = fixed(with_junk(data, "DQT", 10 * quality + seed))
        assert fix.frame.quantisers == read_frame(segments(data)[0]).quantisers


@pytest.mark.parametrize(
    "head",
    [
        b"\xff\xd9\xff\xe0\x00\x10JFIF",  # one byte changed
        b"\x12\x34\x56\x78\x00\x10JFIF",  # four bytes changed
        b"\xff\xd8\xff\xe0\x99\x99JFIF",  # the length changed
        b"\xff\xd8\xff\xe0\x00\x10xxxx",  # the name changed
        b"\xaa\xbb\xcc\xff\xd8\xff\xe0\x00\x10JFIF",  # junk in front
        b"\xff\x00\x01\x02\xd8\xff\xe0\x00\x10JFIF",  # junk inside
        b"\xff\xd8\xff\xe0\x00\x10\x07\x07\x07JFIF",
    ],
)
def test_signature_is_restored(head):
    data = photo()
    result, fix = fixed(head + data[10:])
    assert result == data
    assert {edit.evidence for edit in fix.edits} <= {Evidence.CERTAIN, Evidence.PROBABLE}


@pytest.mark.parametrize("change", [(1,), (3,), (4, 5), (0, 1, 2, 3), (2, 7)])
def test_exif_signature_is_restored(change):
    data = photo()
    data = data[:2] + EXIF + data[2:]
    damaged = bytearray(data)
    for place in change:
        damaged[place] ^= 0x5A
    result, _ = fixed(bytes(damaged))
    assert result == data


def test_first_table_right_behind_the_signature():
    data = photo()
    data = data[:2] + data[20:]
    assert data[2:4] == b"\xff\xdb"
    damaged = b"\xf0\xd8\xff\xda" + data[4:]
    result, _ = fixed(damaged)
    assert result == data


def test_damaged_comment_is_left_out_and_reported():
    data = photo()
    comment = write_segment(0xFE, b" a picture " * 90)
    damaged = bytearray(data[:2] + comment + data[2:])
    for place in (900, 500, 100, 5):
        damaged[place:place] = b"\x9d" * 25
    result, fix = fixed(bytes(damaged))
    assert result.endswith(data[2:]) and fix.frame == read_frame(segments(data)[0])
    assert [edit.reason for edit in fix.edits] == ["damaged-chunk"]


def test_two_damaged_segments():
    data = photo()
    damaged = with_junk(with_junk(data, "SOS", 3), "DQT", 4)
    _, fix = fixed(damaged)
    assert fix.frame == read_frame(segments(data)[0])


@pytest.mark.parametrize("label", ["DQT", "SOF0"])
def test_missing_segments_end_quietly(label):
    data = photo()
    found, _ = segments(data)
    for segment in reversed(found):
        if segment.label == label:
            data = data[: segment.offset] + data[segment.end :]
    fix = repair_header(data, time.monotonic() + 5)
    assert fix.frame is None or not fix.frame.readable
    assert repair(data, time.monotonic() + 5).outcome is not Outcome.OPENS


@settings(max_examples=60)
@given(st.integers(0, 10**9))
def test_any_damage_ends_in_time(seed):
    rng = random.Random(seed)
    data = bytearray(jpeg(48, 40))
    for _ in range(rng.randrange(1, 6)):
        place = rng.randrange(min(len(data), 700))
        match rng.randrange(3):
            case 0:
                data[place:place] = rng.randbytes(rng.randrange(1, 40))
            case 1:
                del data[place : place + rng.randrange(1, 60)]
            case 2:
                data[place] = rng.randrange(256)
    begin = time.monotonic()
    fix = repair_header(bytes(data), begin + 0.5)
    assert time.monotonic() - begin < 3
    result = apply_edits(bytes(data), fix.edits)
    if fix.frame:
        assert read_frame(segments(result)[0]) == fix.frame


def test_large_damaged_segment_is_fast():
    data = photo()
    large = write_segment(0xE2, random.Random(1).randbytes(60_000).replace(b"\xff", b"\xfe"))
    damaged = data[:2] + large[:30_000] + b"\x07" * 9 + large[30_000:] + data[2:]
    begin = time.monotonic()
    _, fix = fixed(damaged)
    assert time.monotonic() - begin < 3
    assert fix.frame == read_frame(segments(data)[0])


def test_whole_file_with_a_damaged_header():
    data = photo()
    size = data.index(b"\xff\xc0") + 7
    damaged = b"\xf1" + data[1:size] + b"\x31\x32" + data[size:]
    result = repair(damaged, time.monotonic() + 40, 2)
    assert result.data == data and result.outcome is Outcome.OPENS


@pytest.mark.parametrize("seed", range(3))
def test_corrupted_files_open_again(seed):
    data = jpeg_photo(320, 240)
    damaged = corrupt(data, CorruptionOptions(seed=seed, insertions=1, damage_header=True))
    result = repair(damaged.data, time.monotonic() + 40, 2)
    assert right_share(data, result.data) > 0.95
    assert struct.unpack(">H", result.data[:2])[0] == 0xFFD8


@pytest.mark.parametrize("size", [0, 1, 7, 8, 11])
def test_segment_for_another_kind_of_coding(size):
    """Its marker is among those of the frames, but it has a content of its own."""
    data = photo()
    place = segments(data)[0][1].offset
    other = write_segment(0xCC, bytes(range(size)))
    damaged = data[:place] + b"\x07\x99\x13" + other + data[place:]
    fix = repair_header(damaged, time.monotonic() + 10)
    assert fix.frame and (fix.frame.width, fix.frame.height) == Image.open(io.BytesIO(data)).size
    assert _cost([(0xCC, bytes(range(size)))]) >= 1000
