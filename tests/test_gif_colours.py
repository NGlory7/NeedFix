import random
import time

import pytest
from gifs import Frame, gif, picture
from test_gif_repair import pictures

from needfix.edits import apply_edits
from needfix.formats.gif import SCREEN
from needfix.formats.gif_colours import Colours
from needfix.formats.gif_repair import repair_with_puzzle


def opened(data):
    result, document = repair_with_puzzle(data, time.monotonic() + 30)
    assert document
    assert apply_edits(data, document.edits(document.solutions, document.places)) == result.data
    return document


def with_junk_in_colours(original, place, length=8, seed=1):
    at = SCREEN + place
    return original[:at] + random.Random(seed).randbytes(length) + original[at:]


@pytest.mark.parametrize("count", [1, 3])
def test_the_document_knows_where_the_junk_is(count):
    original = gif(*[Frame(picture())] * count)
    document = opened(with_junk_in_colours(original, 100))
    [colours] = document.colours
    assert (colours.begin, colours.length) == (SCREEN, 8)
    assert colours.pages == tuple(range(len(document.pages)))
    assert document.places == (colours.place,)
    assert not any(edit.offset == SCREEN + colours.place for edit in document.rest)
    # Another place gives other colours, and nothing else changes.
    damaged = document.data
    other = apply_edits(damaged, document.edits(document.solutions, (100,)))
    assert other == original


def test_colours_of_one_picture():
    original = gif(Frame(picture(200, 150)), Frame(picture(200, 150, 64), local=True))
    part = pictures(original)[1]
    at = part.offset + 10 + 90
    document = opened(original[:at] + random.Random(2).randbytes(7) + original[at:])
    [colours] = document.colours
    assert colours.pages == (1,)
    assert colours.begin == part.offset + 10


def test_other_places_change_the_colour_that_is_wrong():
    palette = bytes(value for i in range(64) for value in (4 * i, 255 - 4 * i, 7 * i % 256))
    damaged = palette[:90] + b"\x91\x02\x5b\x77\x31" + palette[90:]
    colours = Colours(0, damaged, 5, 150, (0,))
    pixels = bytes(random.Random(1).randrange(64) for _ in range(4000))
    assert colours.palette(90) == palette
    wrong = 40  # its colour is only right if the junk is in front of it
    assert colours.palette(150)[3 * wrong : 3 * wrong + 3] != palette[3 * wrong : 3 * wrong + 3]
    places = colours.others(150, pixels, 80, wrong)
    now = colours.palette(150)[3 * wrong : 3 * wrong + 3]
    assert places and 150 not in places
    assert colours.palette(places[0])[3 * wrong : 3 * wrong + 3] != now
    # No two of them look the same.
    looks = {colours.palette(place) for place in places}
    assert len(looks) == len(places)
