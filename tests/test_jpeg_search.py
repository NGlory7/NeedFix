import io
import pickle
import random

import pytest
from images import jpeg_photo
from PIL import Image, ImageDraw
from test_jpeg_scan import opened

from needfix.formats.jpeg_scan import overview
from needfix.formats.jpeg_search import (
    LENGTHS,
    Case,
    Judge,
    _Search,
    accepted,
    spot_at,
    spots,
    usual_differences,
)


def with_junk(layout, scan, *places, seed=0):
    """Junk that does harm. Some pieces only change the colours a little."""
    for attempt in range(100):
        rng = random.Random(1000 * seed + attempt)
        data = scan
        for place in sorted(places, reverse=True):
            data = data[:place] + rng.randbytes(rng.randint(3, 20)) + data[place:]
        if right_share(layout, scan, data) < 0.9:
            return data
    raise AssertionError


def best_finding(layout, data, most=10):
    judge, view = Judge(layout), overview(layout, data)
    found = [judge(spot) for spot in spots(view)[:most]]
    found = [f for f in found if f and accepted(f, Case.DAMAGED, view.surplus)]
    return max(found, key=lambda f: f.before - f.after, default=None)


def right_share(layout, scan, data):
    """How many blocks of the picture have the right colour. Eight steps are five shades."""
    right, seen = overview(layout, scan).values, overview(layout, data).values
    pairs = zip(right, seen[: len(right)], strict=False)
    return sum(abs(a - b) <= 8 for a, b in pairs) / len(right)


def without(data, finding):
    return data[: finding.offset] + data[finding.offset + finding.length :]


@pytest.mark.parametrize("seed", range(6))
def test_one_piece_puts_the_picture_back_in_place(seed):
    layout, scan = opened(jpeg_photo(480, 360, seed % 3))
    rng = random.Random(seed)
    place = rng.randrange(len(scan) // 5, len(scan) * 3 // 4)
    data = with_junk(layout, scan, place, seed=seed)
    finding = best_finding(layout, data)
    assert finding and abs(finding.offset - place) < 150
    assert right_share(layout, scan, without(data, finding)) > 0.97


@pytest.mark.parametrize("seed", range(3))
def test_piece_in_the_first_row(seed):
    layout, scan = opened(jpeg_photo(480, 360))
    data = with_junk(layout, scan, 120 + 90 * seed, seed=seed)
    finding = best_finding(layout, data)
    assert finding and right_share(layout, scan, without(data, finding)) > 0.95


@pytest.mark.parametrize("seed", range(3))
def test_two_pieces_within_one_row(seed):
    layout, scan = opened(jpeg_photo(480, 360))
    data = with_junk(layout, scan, 12000, 12400, seed=seed)
    for _ in range(2):
        finding = best_finding(layout, data)
        data = without(data, finding) if finding else data
    assert right_share(layout, scan, data) > 0.95


def picture(kind):
    if kind == "photo":
        return jpeg_photo(400, 300)
    image = Image.new("RGB", (400, 300), "white")
    draw = ImageDraw.Draw(image)
    if kind == "drawing":
        for i in range(12):
            draw.line((i * 40, 0, 390 - i * 17, 299), fill=(i * 20, 30, 200 - i * 9), width=5)
            draw.rectangle((i * 31, i * 22, i * 31 + 60, i * 22 + 25), fill=(200, i * 20, 60))
    elif kind == "stripes":
        for i in range(-300, 400, 24):
            draw.line((i, 0, i + 300, 299), fill="black", width=9)
    elif kind == "horizon":
        image = Image.blend(image, Image.effect_noise((400, 300), 60).convert("RGB"), 0.4)
        ImageDraw.Draw(image).rectangle((0, 200, 400, 300), fill=(9, 9, 12))
    elif kind == "rows":
        for i in range(0, 300, 24):
            draw.rectangle((0, i, 400, i + 11), fill=(i % 256, 0, 90))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


@pytest.mark.parametrize("kind", ["photo", "drawing", "stripes", "rows", "horizon", "flat"])
def test_nothing_is_accepted_in_a_healthy_file(kind):
    layout, scan = opened(picture(kind))
    judge = Judge(layout)
    found = [judge(spot) for spot in spots(overview(layout, scan))[:12]]
    assert not [f for f in found if f and accepted(f, Case.HEALTHY)]


def test_every_spot_stands_alone():
    layout, scan = opened(jpeg_photo(480, 360))
    data = with_junk(layout, scan, 12000)
    found = spots(overview(layout, data))
    sent = pickle.loads(pickle.dumps(found[0]))
    assert len(sent.data) < 4000
    assert Judge(layout)(sent) == Judge(layout)(found[0]) is not None


@pytest.mark.parametrize("seed", range(4))
def test_a_picture_is_rated_alike_whatever_it_is_compared_with(seed):
    """All pictures are decoded together. One that cannot be read would spoil the others."""
    layout, scan = opened(jpeg_photo(480, 360, 2 * (seed % 2)))
    data = with_junk(layout, scan, 5000, 5150, 5300, seed=seed)
    judge = Judge(layout)
    for spot in spots(overview(layout, data))[:3]:
        search = _Search(layout, spot)
        found = [search.row(guess) for guess in search.guesses(LENGTHS)]
        rows = [row for row in found if row]
        together, _ = judge._ratings(spot, rows)
        for row, rating in list(zip(rows, together, strict=True))[::20]:
            alone = judge._ratings(spot, [row])[0][0]
            assert abs(sum(alone[: row.units]) - sum(rating[: row.units])) < 100


def test_the_exact_bytes_are_preferred():
    """Not every piece can be found exactly, but the second look finds more of them."""
    first, second = 0, 0
    for seed in range(10):
        layout, scan = opened(jpeg_photo(480, 360, 2 * (seed % 2)))
        place = 3000 + 700 * seed
        data = scan[:place] + random.Random(seed).randbytes(9) + scan[place:]
        judge = Judge(layout)
        view = overview(layout, data)
        spot = spot_at(view, place, usual_differences(view))
        finding = judge(spot)
        exact = judge.exact(spot, (finding.offset - spot.offset, finding.length)) or finding
        first += without(data, finding) == scan
        second += without(data, exact) == scan
    assert second >= 6 and second > first
