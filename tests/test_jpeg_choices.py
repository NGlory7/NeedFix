"""Several deletions to choose from, for a place that a person points at."""

import random

import pytest
from images import jpeg_photo
from test_jpeg_scan import opened
from test_jpeg_search import right_share, with_junk, without

from needfix.formats.jpeg import read_frame, segments
from needfix.formats.jpeg_scan import Layout, overview, unstuffed
from needfix.formats.jpeg_search import Judge, _Search, around, spots, usual_differences


def unit_at(view, place):
    """The unit whose data is at a byte."""
    return max(0, sum(p <= 8 * place for p in view.positions) - 1) // view.layout.kinds


def pointed(layout, data, place, beside=0):
    view = overview(layout, data)
    unit = max(0, unit_at(view, place) + beside)
    judge = Judge(layout)
    return [
        choice
        for spot, lengths in around(view, unit, usual_differences(view))
        for choice in judge.choices(spot, lengths)
    ]


@pytest.mark.parametrize("seed", range(6))
def test_right_deletion_is_among_the_choices(seed):
    layout, scan = opened(jpeg_photo(480, 360, seed % 3))
    place = random.Random(seed).randrange(len(scan) // 5, len(scan) * 3 // 4)
    data = with_junk(layout, scan, place, seed=seed)
    view = overview(layout, data)
    spot, lengths = around(view, unit_at(view, place), usual_differences(view))[0]
    choices = Judge(layout).choices(spot, lengths)
    assert 0 < len(choices) <= 6
    assert max(right_share(layout, scan, without(data, choice)) for choice in choices) > 0.97


def test_choices_lead_to_different_pictures():
    layout, scan = opened(jpeg_photo(480, 360))
    data = with_junk(layout, scan, 9000)
    view = overview(layout, data)
    spot = around(view, unit_at(view, 9000), usual_differences(view))[0][0]
    choices = Judge(layout).choices(spot, most=12)
    search = _Search(layout, spot)
    ways = {search.way(search.guess(c.offset - spot.offset, c.length)) for c in choices}
    assert len(ways) == len(choices) > 3
    gains = [choice.gain for choice in choices]
    assert gains == sorted(gains, reverse=True)


def test_judge_still_finds_the_same():
    layout, scan = opened(jpeg_photo(480, 360))
    data = with_junk(layout, scan, 6000, 14000, 20000)
    judge = Judge(layout)
    compared = 0
    for spot in spots(overview(layout, data))[:12]:
        best, choices = judge(spot), judge.choices(spot)
        assert bool(best) == bool(choices)
        if best:
            assert (best.offset, best.length) == (choices[0].offset, choices[0].length)
            assert best.shift == choices[0].shift
            compared += 1
    assert compared >= 6


@pytest.mark.parametrize("gap", [200, 450])
def test_first_of_two_pieces_in_one_row(gap):
    layout, scan = opened(jpeg_photo(640, 360))
    data = with_junk(layout, scan, 12000, 12000 + gap, seed=1)
    choices = pointed(layout, data, 12000)
    assert any(abs(choice.offset - 12000) <= 40 for choice in choices)


def test_junk_far_in_front_of_the_place():
    """In plain areas the damage shows a row or two behind the junk."""
    layout, scan = opened(jpeg_photo(480, 360, quality=30))
    data = with_junk(layout, scan, 4000)
    view = overview(layout, data)
    unit = unit_at(view, 4000) + 2 * layout.across
    places = [
        (spot.offset + spot.window[0], spot.offset + spot.window[1])
        for spot, _ in around(view, unit, usual_differences(view))
    ]
    assert any(first <= 4000 <= last for first, last in places)
    assert len(places) == len(set(places)) + 1  # one of them is searched for long pieces, too


@pytest.mark.parametrize("part", [0, 1, 10, 0.5, 0.99, 1.0, 2.0])
@pytest.mark.parametrize("size", [(480, 360), (24, 360), (480, 8), (8, 8)])
def test_every_place_can_be_pointed_at(part, size):
    layout, scan = opened(jpeg_photo(*size))
    data = scan[: len(scan) // 3] + b"\x12\x34\x56" + scan[len(scan) // 3 :]
    view = overview(layout, data)
    unit = round(part * layout.units) if part < 1 or part == 2.0 else int(part)
    judge = Judge(layout)
    for spot, lengths in around(view, unit, usual_differences(view)):
        for choice in judge.choices(spot, lengths):
            assert 0 <= choice.offset < choice.offset + choice.length <= len(data)


def test_empty_scan():
    layout, _ = opened(jpeg_photo(64, 48))
    view = overview(layout, b"")
    assert around(view, 3, usual_differences(view)) == []


def test_search_stays_inside_the_part():
    original = jpeg_photo(480, 240, restart_marker_rows=2)
    found, start = segments(original)
    layout = Layout(read_frame(found))
    clean = unstuffed(original[start:-2], layout.frame.interval, layout.units)
    view = overview(layout, clean.data, clean.starts)
    ends = (*clean.starts[1:], len(clean.data))
    for unit in range(0, layout.units, 7):
        number = view.part_of(unit)[0]
        for spot, _ in around(view, unit, usual_differences(view)):
            first, last = (spot.offset + edge for edge in spot.window)
            assert clean.starts[number] <= first <= last <= ends[number]
