import random
import time

import pytest
from gifs import HEALTHY, Frame, animation, gif, noise, picture

from needfix.formats.gif import blocks
from needfix.formats.gif_grid import Cell, Endings, Grid, grids


def endings(data):
    return Endings(data, tuple(int.from_bytes(data[i : i + 2], "little") for i in (6, 8)))


def start_of(data, number=0):
    return [block.picture for block in blocks(data) if block.picture][number].data


def best(data, start):
    return grids(data, start, endings(data))[0]


def cell_places(data, start):
    """Where the content of each block begins in a healthy file, and its size."""
    found = []
    while data[start]:
        found.append((start + 1, data[start]))
        start += data[start] + 1
    return found


def damage(data, pieces):
    """Insert these pieces, given as places and lengths, into the file."""
    rng = random.Random(1)
    for place, length in sorted(pieces, reverse=True):
        data = data[:place] + rng.randbytes(length) + data[place:]
    return data


@pytest.mark.parametrize("kind", [kind for kind in HEALTHY if kind != "animation"])
def test_healthy_files(kind):
    data = HEALTHY[kind]()
    start = start_of(data)
    way = best(data, start)
    assert way == Grid(
        0,
        tuple(Cell(place, size, 0) for place, size in cell_places(data, start)),
        len(data) - 1,
        0,
        True,
        0,
    )


@pytest.mark.parametrize("size", [255, 254, 200, 100])
def test_junk_is_put_into_the_right_block(size):
    data = gif(Frame(noise(200, 150)), block=size)
    start = start_of(data)
    cells = cell_places(data, start)
    numbers = [0, 1, 40, 41, len(cells) - 1]
    lengths = [7, 20, 4, 13, 9]
    pieces = [
        (cells[n][0] + 50 + n % 7, length) for n, length in zip(numbers, lengths, strict=True)
    ]
    way = best(damage(data, pieces), start)
    assert {n: cell.junk for n, cell in enumerate(way.cells) if cell.junk} == dict(
        zip(numbers, lengths, strict=True)
    )
    assert [cell.size for cell in way.cells] == [size for _, size in cells]


def test_junk_between_blocks():
    data = gif(Frame(picture()))
    start = start_of(data)
    cells = cell_places(data, start)
    way = best(damage(data, [(cells[5][0] - 1, 11)]), start)
    assert [(n, cell.junk) for n, cell in enumerate(way.cells) if cell.junk] == [(4, 11)]
    way = best(damage(data, [(start, 6)]), start)
    assert way.lead == 6 and not any(cell.junk for cell in way.cells)


def test_junk_around_the_end_of_the_blocks():
    data = gif(Frame(picture()))
    start = start_of(data)
    way = best(damage(data, [(len(data) - 2, 8)]), start)
    assert way.cells[-1].junk == 8 and not way.behind
    way = best(damage(data, [(len(data) - 1, 8)]), start)
    assert way.behind == 8 or way.cells[-1].junk
    assert way.cost < 1.1


def test_the_next_picture_is_the_end():
    data = animation()
    parts = [block.picture for block in blocks(data) if block.picture]
    damaged = damage(data, [(parts[1].data + 300, 12), (parts[2].data + 40, 5)])
    ways = [best(damaged, parts[0].data), best(damaged, parts[1].data)]
    ways.append(best(damaged, parts[2].data + 12))
    assert [way.end for way in ways] == [parts[0].end, parts[1].end + 12, parts[2].end + 17]
    assert [sum(cell.junk for cell in way.cells) for way in ways] == [0, 12, 5]


def test_an_accidental_end_is_not_taken():
    """Zero and the last byte of a file also stand next to each other by chance."""
    data = gif(Frame(noise(200, 150)))
    start = start_of(data)
    cells = cell_places(data, start)
    pieces = [(cells[n][0] + 9, 10) for n in range(10, 90, 10)]
    place = cells[25][0] + 100
    data = data[:place] + b"\x00\x3b" + data[place + 2 :]
    way = best(damage(data, pieces), start)
    assert [n for n, cell in enumerate(way.cells) if cell.junk] == [*range(10, 90, 10)]


def test_hidden_data_behind_the_end():
    data = gif(Frame(picture()))
    start = start_of(data)
    way = best(data + random.Random(3).randbytes(5000), start)
    assert way.end == len(data) - 1 and not any(cell.junk for cell in way.cells)


def test_missing_end():
    data = gif(Frame(picture()))
    start = start_of(data)
    way = best(data[:-1], start)
    assert way.closed and way.end == len(data) - 1
    way = best(data[:-700], start)
    assert not way.closed and way.end == len(data) - 700
    assert not any(cell.junk for cell in way.cells)


def test_uneven_blocks_are_not_explained_by_junk():
    data = gif(Frame(noise(200, 150)))
    start = start_of(data)
    rng = random.Random(1)
    parts, content = (
        [],
        b"".join(data[place : place + size] for place, size in cell_places(data, start)),
    )
    while content:
        size = rng.randrange(30, 256)
        parts.append(bytes((len(content[:size]),)) + content[:size])
        content = content[size:]
    ways = grids(data[:start] + b"".join(parts) + b"\0\x3b", start, endings(data))
    assert not ways or ways[0].cost > 5


def test_long_chains_end_in_time():
    data = gif(Frame(noise()))
    start = start_of(data)
    for tail in (b"\x01" * 1_000_000, b"\xff" * 1_000_000, random.Random(1).randbytes(1_000_000)):
        hostile = data[:start] + tail
        begin = time.monotonic()
        limit = begin + 1
        grids(hostile, start, endings(hostile), lambda limit=limit: time.monotonic() > limit)
        assert time.monotonic() - begin < 5
