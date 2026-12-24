import io
import struct
import time

import pytest
from images import jpeg_photo
from PIL import Image, ImageChops, ImageFile, ImageStat

from needfix.errors import NeedFixError
from needfix.formats.jpeg import segments
from needfix.formats.jpeg_painting import paint


def opened(data):
    return Image.open(io.BytesIO(data)).convert("RGB")


def test_part_of_a_picture():
    data = jpeg_photo(400, 300)
    part = paint(data, (100, 60, 260, 140), 1000)
    assert part.mode == "RGB" and part.size == (160, 80)
    assert part.tobytes() == opened(data).crop((100, 60, 260, 140)).tobytes()


@pytest.mark.parametrize("box", [(0, 0, 1600, 1200), (0, 300, 1600, 700), (400, 300, 1200, 900)])
def test_wide_picture_is_made_smaller(box):
    data = jpeg_photo(1600, 1200)
    image = paint(data, box, 200)
    assert image.size == (200, round((box[3] - box[1]) * 200 / (box[2] - box[0])))
    expected = opened(data).crop(box).resize(image.size, Image.Resampling.BOX)
    difference = ImageChops.difference(image, expected).convert("L")
    assert ImageStat.Stat(difference).mean[0] < 6


def test_cut_off_scan_shows_what_there_is():
    data = jpeg_photo(400, 300)
    start = segments(data)[1]
    cut = data[: start + (len(data) - start) // 2]
    for damaged in (cut, cut + b"\xff\xd9"):
        image = paint(damaged, (0, 0, 400, 300), 400)
        top = (0, 0, 400, 80)
        assert image.crop(top).tobytes() == opened(data).crop(top).tobytes()


@pytest.mark.parametrize("mode", ["L", "RGB", "CMYK"])
@pytest.mark.parametrize("subsampling", [0, 2])
def test_every_mode(mode, subsampling):
    data = jpeg_photo(300, 200, subsampling, mode)
    image = paint(data, (50, 50, 250, 150), 100)
    assert image.mode == "RGB" and image.size == (100, 50)


@pytest.mark.parametrize(
    "box, expected",
    [
        ((-50, -20, 100, 40), (0, 0, 150, 60)),
        ((350, 280, 450, 380), (300, 200, 400, 300)),
        ((-10, -10, 900, 900), (0, 0, 400, 300)),
        ((399, 299, 400, 300), (399, 299, 400, 300)),
        ((20, 20, 20, 20), (20, 20, 21, 21)),
    ],
)
def test_box_outside_of_the_picture_is_moved_inside(box, expected):
    data = jpeg_photo(400, 300)
    assert paint(data, box, 1000).tobytes() == opened(data).crop(expected).tobytes()


@pytest.mark.parametrize("data", [b"", b"\xff\xd8\xff\xd9", jpeg_photo(64, 64)[:200]])
def test_no_picture_is_told(data):
    with pytest.raises(NeedFixError):
        paint(data, (0, 0, 10, 10), 10)


def test_huge_size_is_refused():
    data = bytearray(jpeg_photo(64, 64))
    size = data.index(b"\xff\xc0") + 5
    data[size : size + 4] = struct.pack(">HH", 65000, 65000)
    with pytest.raises(NeedFixError):
        paint(bytes(data), (0, 0, 100, 100), 100)
    assert not ImageFile.LOAD_TRUNCATED_IMAGES and Image.MAX_IMAGE_PIXELS


def test_large_picture_is_painted_quickly():
    data = jpeg_photo(4000, 2500, 2)
    begin = time.monotonic()
    paint(data, (0, 0, 4000, 2500), 1600)
    paint(data, (1000, 1000, 1480, 1120), 480)
    assert time.monotonic() - begin < 1.5
