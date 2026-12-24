"""The parts of the search for junk in the blocks of a GIF picture."""

import random
from itertools import islice

import pytest
from gifs import Frame, encode, gif, picture

from needfix.formats.gif import blocks
from needfix.formats.gif_colours import junk_place
from needfix.formats.gif_grid import Endings, grids
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_places import EFFORTS, search
from needfix.formats.gif_spans import settled
from needfix.formats.gif_tries import tries
from needfix.formats.gif_view import brightness, decoded, in_order, roughness
from needfix.search import never


def damaged(places, lengths, seed=0, **options):
    """A photo with junk at these places of its data, and what the grid says about it."""
    data = gif(Frame(picture(300, 220), **options))
    [part] = [block.picture for block in blocks(data) if block.picture]
    rng = random.Random(seed)
    truth = []
    moved = 0
    for place, length in zip(places, lengths, strict=True):
        at = part.data + place + moved
        data = data[:at] + rng.randbytes(length) + data[at:]
        truth.append((at, length))
        moved += length
    way = grids(data, part.data, Endings(data, (300, 220)))[0]
    return data, part, way.cells, tuple(truth)


def is_complete(data, part, cells, deletions):
    """Whether all pixels are there and the code for the end follows them."""
    return settled(data, part, cells, deletions, lambda: True)[1] > 0


def test_right_places_give_the_smoothest_picture():
    data, part, cells, truth = damaged([3000, 9000], [9, 14])
    found = search(data, part, cells)
    assert found.complete and found.finished and not found.unsolved
    light = decoded(data, part, cells, truth).translate(brightness(part.palette))
    assert found.roughness <= roughness(light, part) * 1.01


def complete_ways(data, part, cells):
    """All places for the junk in two blocks that give the right number of pixels."""

    def ways(cell, lzw):
        block = data[cell.start : cell.start + cell.size + cell.junk]
        for behind, cuts, _ in tries(lzw, block, cell.junk, pairs=False):
            yield behind, tuple((cell.start + place, length) for place, length in cuts)

    first, second = (number for number, cell in enumerate(cells) if cell.junk)
    lzw = Lzw(part.code_size, part.pixels)
    for cell in cells[:first]:
        lzw.feed(data[cell.start : cell.start + cell.size])
    for behind, cuts in ways(cells[first], lzw):
        for cell in cells[first + 1 : second]:
            behind.feed(data[cell.start : cell.start + cell.size])
        for _, others in ways(cells[second], behind):
            if is_complete(data, part, cells, cuts + others):
                yield cuts + others


@pytest.mark.parametrize("interlaced", [False, True])
def test_a_shifted_span_is_set_right(interlaced):
    data, part, cells, truth = damaged([2000, 9000], [9, 14], interlaced=interlaced)

    def rough(cuts):
        light = decoded(data, part, cells, cuts).translate(brightness(part.palette))
        return roughness(light, part)

    wrong = max(islice(complete_ways(data, part, cells), 60), key=rough)
    assert rough(wrong) > rough(truth)
    better, result = settled(data, part, cells, wrong, never)
    assert is_complete(data, part, cells, better) and result == rough(better)
    assert result <= rough(wrong) and result < rough(truth) * 1.005


def test_incomplete_pictures_are_not_settled():
    data, part, cells, _ = damaged([2000], [9])
    assert settled(data, part, cells, (), never) == ((), 0.0)


def test_all_places_of_two_pieces_hold_the_right_ones():
    data, _, cells, truth = damaged([5000, 5120], [9, 14])
    [cell] = [cell for cell in cells if cell.junk]
    assert cell.junk == 23
    part = next(block.picture for block in blocks(data) if block.picture)
    lzw = Lzw(part.code_size, 1 << 40)
    for other in cells:
        if other is cell:
            break
        lzw.feed(data[other.start : other.start + other.size])
    block = data[cell.start : cell.start + cell.size + cell.junk]
    found = {cuts for _, cuts, _ in tries(lzw, block, cell.junk, pairs=True) if len(cuts) == 2}
    wanted = tuple((place - cell.start, length) for place, length in truth)
    near = [
        cuts
        for cuts in found
        if all(abs(a[0] - b[0]) < 3 for a, b in zip(cuts, wanted, strict=True))
    ]
    assert near


@pytest.mark.parametrize("clear_when_full", [True, False])
def test_possible_codes(clear_when_full):
    """All codes of healthy data are possible, also where a new dictionary begins."""
    pixels = picture(300, 220).tobytes()
    data = encode(pixels, 8, clear_when_full=clear_when_full)
    lzw = Lzw(8, len(pixels))
    seen = []
    for start in range(0, len(data) - 600, 255):
        _, right = lzw.possible(data[start : start + 255], 0)
        if start > 9000 or start < 3000:  # by then it is known how long a dictionary lasts
            assert all(right[:-1])
        _, wrong = lzw.possible(data[start : start + 262], 7)
        seen.append(not all(wrong))
        lzw.feed(data[start : start + 255])
    # A dictionary that is full has all codes, so nothing is impossible any more.
    assert sum(seen) > 0.8 * len(seen) or not clear_when_full


@pytest.mark.parametrize("seed", range(5))
def test_junk_among_colours(seed):
    image = picture(300, 220)
    palette = bytes(image.getpalette("RGB"))
    rng = random.Random(seed)
    place, length = rng.randrange(len(palette)), rng.randrange(4, 21)
    mixed = palette[:place] + rng.randbytes(length) + palette[place:]
    found = junk_place(mixed, length, image.tobytes(), 300)
    rest = mixed[:found] + mixed[found + length :]
    counts = image.histogram()
    wrong = [i for i in range(256) if rest[3 * i : 3 * i + 3] != palette[3 * i : 3 * i + 3]]
    assert sum(counts[i] for i in wrong) < 0.1 * sum(counts)


def test_colours_without_a_picture():
    """The order of the colours is all there is to go by."""
    ramp = bytes(value for i in range(256) for value in (i, i, i))
    mixed = ramp[:300] + b"\xff\x00\x99\x05" + ramp[300:]
    assert abs(junk_place(mixed, 4, b"", 300) - 300) <= 3


def test_rows_of_interlaced_pictures():
    [part] = [b.picture for b in blocks(gif(Frame(picture(20, 21), interlaced=True))) if b.picture]
    stored = [*range(0, 21, 8), *range(4, 21, 8), *range(2, 21, 4), *range(1, 21, 2)]
    pixels = b"".join(bytes([row]) * 20 for row in stored)
    assert in_order(pixels, 20, 21, part) == b"".join(bytes([row]) * 20 for row in range(21))


def test_more_effort_never_gives_up_earlier():
    first, *_, last = EFFORTS
    assert not first.pairs and last.pairs
    assert last.places >= first.places and last.paths >= first.paths
