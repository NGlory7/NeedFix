import io
import random

import pytest
from images import jpeg_photo
from PIL import Image, ImageChops
from test_jpeg_scan import opened

from needfix.formats.jpeg_scan import overview
from needfix.formats.jpeg_strips import Stretch, Strips, bits


def luma(data):
    image = Image.open(io.BytesIO(data))
    if image.mode == "RGB":
        image.draft("YCbCr", image.size)
    return image.getchannel(0)


def stretch(view, scan, unit, count):
    """Some units of the original as they are."""
    kinds = view.layout.kinds
    first, last = unit * kinds, (unit + count) * kinds
    begin, end = view.positions[first], view.positions[last]
    before, after = view.colours(first), view.colours(last)
    return Stretch(tuple(before), bits(scan, begin, end), end - begin, tuple(after))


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
    picture = Strips(layout).decode([stretch(view, scan, row, 11) for row in rows], 11)
    assert_same(data, layout, picture, rows, 11)


@pytest.mark.parametrize("quality", [10, 60, 95])
def test_narrow_tables_reach_every_colour(quality):
    """Optimised tables lack the codes for big differences."""
    data = jpeg_photo(320, 240, optimize=True, quality=quality)
    layout, scan = opened(data)
    view = overview(layout, scan)
    rows = [5, layout.units // 2, 0, layout.units - 20]
    rows = [min(row, row // layout.across * layout.across + layout.across - 8) for row in rows]
    picture = Strips(layout).decode([stretch(view, scan, row, 7) for row in rows], 7)
    assert_same(data, layout, picture, rows, 7)


def test_impossible_colour_is_told():
    layout, scan = opened(jpeg_photo(optimize=True))
    view = overview(layout, scan)
    good = stretch(view, scan, 3, 5)
    far = Stretch((10**6, 0, 0), good.bits, good.count, good.after)
    assert Strips(layout).decode([good, far], 5) is None
