import io
import random

import pytest
from images import jpeg_photo
from PIL import Image, ImageChops
from test_jpeg_scan import opened

from needfix.formats.jpeg_scan import overview
from needfix.formats.jpeg_search import stretches
from needfix.formats.jpeg_strips import Stretch, Strips, bits


def luma(data):
    image = Image.open(io.BytesIO(data))
    if image.mode == "RGB":
        image.draft("YCbCr", image.size)
    return image.getchannel(0)


def assert_same(data, layout, picture, rows, count):
    wide, high = layout.frame.unit
    original = luma(data)
    for number, unit in enumerate(rows):
        row, column = divmod(unit, layout.across)
        place = column * wide, row * high, (column + count) * wide, (row + 1) * high
        strip = picture.crop((0, number * high, count * wide, (number + 1) * high))
        assert ImageChops.difference(strip, original.crop(place)).getbbox() is None


def test_bits():
    data = bytes([0b10110011, 0b01010101])
    assert bits(data, 0, 16) == 0b1011001101010101
    assert bits(data, 3, 11) == 0b10011010
    assert bits(data, 5, 5) == 0


@pytest.mark.parametrize("mode", ["RGB", "L", "CMYK"])
@pytest.mark.parametrize("subsampling", [0, 1, 2])
def test_strips_equal_the_original_rows(subsampling, mode):
    data = jpeg_photo(320, 240, subsampling, mode)
    layout, scan = opened(data)
    view = overview(layout, scan)
    rng = random.Random(subsampling)
    rows = [
        rng.randrange(layout.frame.down) * layout.across + rng.randrange(layout.across - 11)
        for _ in range(60)
    ]
    rows = [row for row in rows if row + 12 < layout.units]
    picture = Strips(layout).decode(
        [part for row in rows for part in stretches(view, row, 11)], 11
    )[0]
    assert_same(data, layout, picture, rows, 11)


@pytest.mark.parametrize("quality", [10, 60, 95])
def test_narrow_tables_reach_every_colour(quality):
    """Optimised tables lack the codes for big differences."""
    data = jpeg_photo(320, 240, optimize=True, quality=quality)
    layout, scan = opened(data)
    view = overview(layout, scan)
    rows = [5, layout.units // 2, 0, layout.units - 20]
    rows = [min(row, row // layout.across * layout.across + layout.across - 8) for row in rows]
    picture = Strips(layout).decode([part for row in rows for part in stretches(view, row, 7)], 7)[
        0
    ]
    assert_same(data, layout, picture, rows, 7)


def test_short_rows_are_filled_up():
    data = jpeg_photo()
    layout, scan = opened(data)
    view = overview(layout, scan)
    picture = Strips(layout).decode([*stretches(view, 45, 3), *stretches(view, 90, 7)], 7)[0]
    assert_same(data, layout, picture.crop((0, 0, 24, 8)), [45], 3)
    assert_same(data, layout, picture.crop((0, 8, 56, 16)), [90], 7)


def test_impossible_colour_is_told():
    layout, scan = opened(jpeg_photo(optimize=True))
    view = overview(layout, scan)
    good = stretches(view, 3, 5)[0]
    far = Stretch(5, (10**6, 0, 0), good.bits, good.count, good.after)
    assert Strips(layout).decode([good, far], 5) is None
