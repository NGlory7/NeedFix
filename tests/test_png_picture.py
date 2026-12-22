import random
import zlib

import pytest
from images import KINDS, png, png_of_kind
from PIL import Image

from needfix.formats.png_picture import CalmModel, Layout, judge, judge_all, roughness, unfilter
from needfix.formats.png_stream import Header


def header(data):
    result = Header.parse(data[16:29])
    assert result is not None
    return result


def paeth(a, b, c):
    p = a + b - c
    return min((a, b, c), key=lambda v: (abs(p - v), (a, b, c).index(v)))


def filtered(pixels, previous, stride, bpp, kind):
    """Filter rows the slow way, straight from the PNG specification."""
    out = b""
    for start in range(0, len(pixels), stride):
        row = pixels[start : start + stride]
        new = bytearray([kind])
        for i, value in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = previous[i]
            c = previous[i - bpp] if i >= bpp else 0
            guess = (0, a, b, (a + b) // 2, paeth(a, b, c))[kind]
            new.append((value - guess) % 256)
        out += new
        previous = row
    return out


@pytest.mark.parametrize("kind", range(5))
@pytest.mark.parametrize("colour", [0, 4, 2, 6])
def test_unfilter_gives_the_original_pixels(kind, colour):
    layout = Layout.of(Header(9, 5, 8, colour, False))
    stride = layout.stride - 1
    rng = random.Random(kind)
    pixels, previous = rng.randbytes(5 * stride), rng.randbytes(stride)
    matrix = unfilter(filtered(pixels, previous, stride, layout.bpp, kind), previous, layout)
    assert matrix.size == (stride, 6)
    assert matrix.tobytes() == previous + pixels


def test_layout_of_common_and_uncommon_pictures():
    assert Layout.of(header(png())) == Layout(stride=481, bpp=3, total=481 * 120)
    found = {kind: Layout.of(header(png_of_kind(kind))) for kind in KINDS}
    assert found["palette"] == Layout(91, 1, 91 * 70)
    assert found["one-bit"] == Layout(13, 1, 13 * 70)
    assert found["grey-alpha"] == Layout(181, 2, 181 * 70)
    assert found["interlaced"] is None and found["sixteen-bit"] is None


@pytest.mark.parametrize("width", [1, 5, 16, 17, 200])
def test_one_value_for_each_segment(width):
    layout = Layout.of(Header(width, 4, 8, 2, False))
    rows = bytes(4 * layout.stride)
    values = roughness(unfilter(rows, bytes(3 * width), layout))
    assert len(values) == 4 * layout.segments and set(values) == {0}


def test_noise_scores_below_a_calm_picture():
    data = zlib.decompress(png(idat_size=10**9)[41:-16])
    layout = Layout.of(header(png()))
    calm = roughness(unfilter(data, bytes(480), layout))
    noise_rows = b"".join(b"\0" + random.Random(y).randbytes(480) for y in range(120))
    noise = roughness(unfilter(noise_rows, bytes(480), layout))
    for model in (CalmModel.learn(), CalmModel.learn(calm[100:400])):
        total, best = model.score(calm[400:])
        assert best == pytest.approx(total, rel=0.05) and total > 100
        assert model.score(noise)[0] < -500
        assert model.score(calm[400:600] + noise)[1] == pytest.approx(
            model.score(calm[400:600])[1], rel=0.1
        )


def test_score_can_continue():
    model = CalmModel.learn()
    values = random.Random(1).randbytes(300)
    halfway = model.score(values[:120])
    assert model.score(values[120:], halfway) == pytest.approx(model.score(values))


def test_matrix_modes_are_known_to_pillow():
    assert {"L", "LA", "RGB", "RGBA"} <= set(Image.MODES)


def attempts(layout, count, seed):
    """Rows as they come out of an unpacker: any number, and the last one incomplete."""
    rng = random.Random(seed)
    result = []
    for _ in range(count):
        size = rng.randrange(0, 4 * layout.stride)
        rows = bytearray(rng.randbytes(size))
        for start in range(0, size, layout.stride):
            rows[start] = rng.randrange(5)
        result.append((bytes(rows), rng.randbytes(layout.stride - 1)))
    return result


@pytest.mark.parametrize("colour", [0, 4, 2, 6])
@pytest.mark.parametrize("width", [1, 90, 1500])
def test_judging_together_gives_the_same_values(colour, width):
    layout = Layout.of(Header(width, 50, 8, colour, False))
    given = attempts(layout, 150, width + colour)
    assert judge_all(given, layout) == [judge(rows, above, layout) for rows, above in given]


def test_nothing_to_judge():
    layout = Layout.of(Header(90, 50, 8, 2, False))
    assert judge_all([], layout) == []
    assert judge_all([(b"", bytes(270)), (b"\0" * 5, bytes(270))], layout) == [b"", b""]
