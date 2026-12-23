import random
import struct
import time

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import jpeg, jpeg_photo

from needfix.formats import analyze
from needfix.formats.jpeg import end_of_image, read_frame, segments
from needfix.identify import FileType


def regions(data):
    return analyze(FileType.JPEG, data).regions


def with_segment(data, marker, content):
    """The file with one more segment right behind the start."""
    return data[:2] + struct.pack(">BBH", 0xFF, marker, len(content) + 2) + content + data[2:]


def assert_covers(data, found):
    end = 0
    for region in found:
        assert region.offset == end and region.length > 0
        end += region.length
    assert end == len(data)


@pytest.mark.parametrize("subsampling", [0, 1, 2])
def test_healthy_file_is_complete(subsampling):
    data = jpeg_photo(subsampling=subsampling)
    structure = analyze(FileType.JPEG, data)
    assert structure.complete
    assert_covers(data, structure.regions)
    labels = [region.label for region in structure.regions]
    assert labels[0] == "signature" and labels[-3:] == ["SOS", "scan", "EOI"]
    assert {"APP0", "DQT", "SOF0", "DHT"} <= set(labels)
    head = [region for region in structure.regions if region.label != "scan"]
    assert all(region.healthy and region.surplus == 0 for region in head)


def test_frame_knows_the_picture():
    frame = read_frame(segments(jpeg_photo(300, 200, subsampling=2))[0])
    assert (frame.width, frame.height) == (300, 200)
    assert [(c.across, c.down) for c in frame.components] == [(2, 2), (1, 1), (1, 1)]
    assert set(frame.tables) == {0x00, 0x10, 0x01, 0x11}
    assert frame.readable and frame.interval == 0


def test_progressive_frame_is_not_readable():
    frame = read_frame(segments(jpeg_photo(progressive=True))[0])
    assert frame.progressive and not frame.readable


@given(st.integers(0, 10**9))
def test_regions_always_cover_the_file(seed):
    rng = random.Random(seed)
    data = bytearray(jpeg(40, 30))
    for _ in range(rng.randrange(6)):
        place = rng.randrange(len(data))
        match rng.randrange(3):
            case 0:
                data[place:place] = rng.randbytes(rng.randrange(1, 30))
            case 1:
                del data[place : place + rng.randrange(1, 40)]
            case 2:
                data[place] = rng.randrange(256)
    assert_covers(data, regions(bytes(data)))


@pytest.mark.parametrize("marker", ["DQT", "SOF0", "DHT", "SOS"])
@pytest.mark.parametrize("length", [1, 7, 40])
def test_junk_in_a_segment_gives_its_surplus(marker, length):
    data = jpeg_photo()
    place = next(r for r in regions(data) if r.label == marker)
    middle = place.offset + place.length // 2 + 1
    broken = data[:middle] + b"\x9d" * length + data[middle:]
    found = regions(broken)
    assert_covers(broken, found)
    damaged = [(r.label, r.surplus) for r in found if not r.healthy and r.label != "scan"]
    assert damaged == [(marker, length)]
    assert [r.label for r in found] == [r.label for r in regions(data)]


def test_junk_between_segments_is_reported_once():
    data = jpeg_photo()
    place = next(r for r in regions(data) if r.label == "SOF0").offset
    broken = data[:place] + b"\x12\xff\x34" + data[place:]
    damaged = [r.surplus for r in regions(broken) if not r.healthy and r.label != "scan"]
    assert damaged == [3]


def test_thumbnail_in_exif_is_not_the_picture():
    inner = jpeg_photo(64, 48)
    content = b"Exif\0\0" + bytes(20) + inner + bytes(9)
    data = with_segment(jpeg_photo(), 0xE1, content)
    found = regions(data)
    assert [r.label for r in found][:2] == ["signature", "APP1"]
    assert read_frame(segments(data)[0]).width == 320
    # Junk in the length or in the content does not lead into the thumbnail either.
    for place in (5, 15):
        broken = data[:place] + b"\x07" * 5 + data[place:]
        assert read_frame(segments(broken)[0]).width == 320
        assert_covers(broken, regions(broken))


def test_data_behind_the_picture_is_trailing():
    data = jpeg_photo()
    start = segments(data)[1]
    assert end_of_image(data, start) == len(data)
    for behind in (b"PK\x03\x04" + bytes(range(256)) * 20, jpeg_photo(64, 48)):
        last = regions(data + behind)[-1]
        assert (last.label, last.offset, last.surplus) == ("trailing", len(data), len(behind))


def test_an_end_marker_inside_the_junk_is_not_the_end():
    data = jpeg_photo()
    start = segments(data)[1]
    middle = start + 5000
    broken = data[:middle] + b"\x31\xff\xd9\x77" + data[middle:]
    assert end_of_image(broken, start) == len(broken)


def test_missing_end_is_told():
    structure = analyze(FileType.JPEG, jpeg_photo()[:-2])
    assert not structure.complete
    assert structure.regions[-1].label == "scan"


@pytest.mark.parametrize("data", [b"\xff", b"\xff\xd8", b"\xff\xd8\xff", b"x" * 50, b"\xff" * 900])
def test_hopeless_data_is_covered(data):
    structure = analyze(FileType.JPEG, data)
    assert_covers(data, structure.regions)
    assert not structure.complete


def test_hostile_files_are_fast():
    sof = struct.pack(">BBHBHHB", 0xFF, 0xC0, 11, 8, 65535, 65535, 1) + b"\x01\x11\x00"
    empty = b"\xff\xfe\x00\x02"
    many = b"\xff\xd8" + empty * 100_000 + jpeg_photo()[2:]
    lies = b"\xff\xd8" + b"\xff\xfe\x00\x09" * 100_000 + jpeg_photo()[2:]
    nested = b"\xff\xd8\xff\xe1\x00\x03" + b"\xff\xd8\xff" * 100_000
    start = time.monotonic()
    for data in (many, lies, nested, b"\xff\xd8" + sof * 50_000):
        assert_covers(data, regions(data))
    assert time.monotonic() - start < 8
