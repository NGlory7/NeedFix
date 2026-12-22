import random
import time
import zlib

import pytest
from images import png

from needfix.crc import combine, remove
from needfix.formats import analyze
from needfix.formats.png_many import ManyPieces, Task, near_to_far
from needfix.formats.png_picture import Layout
from needfix.formats.png_stream import Header
from needfix.identify import FileType

PNG = png(idat_size=10**9)
REGION = next(r for r in analyze(FileType.PNG, PNG).regions if r.label == "IDAT #1")
GOOD = PNG[REGION.offset + 8 : REGION.offset + REGION.length - 4]
CRC = zlib.crc32(b"IDAT" + GOOD)


def damage(seed, count):
    """The good data with junk, and where the junk is."""
    rng = random.Random(seed)
    data, junk, position = b"", [], 0
    for place in sorted(rng.sample(range(200, len(GOOD) - 200), count)):
        data += GOOD[position:place]
        junk.append((len(data), rng.randint(4, 20)))
        data += rng.randbytes(junk[-1][1])
        position = place
    return data + GOOD[position:], tuple(junk)


def problem(body, crc=CRC, seconds=40):
    header = Header.parse(PNG[16:29])
    layout = Layout.of(header)
    surplus, deadline = len(body) - len(GOOD), time.monotonic() + seconds
    return ManyPieces(header, layout, b"", body, surplus, b"IDAT", crc, deadline)


def test_windows_cover_everything_once():
    for reach in (0, 5, 8191, 8192, 100_000):
        windows = near_to_far(reach)
        covered = sorted(place for low, high in windows for place in range(low, high + 1))
        assert covered == list(range(reach + 1)) and windows[0][1] == reach


def test_three_pieces_are_found():
    body, _ = damage(1, 3)
    found = next(iter(problem(body).search(jobs=1)))
    assert remove(body, found) == GOOD


def test_same_result_with_several_processes():
    body, _ = damage(2, 3)
    assert remove(body, next(iter(problem(body).search(jobs=3)))) == GOOD


@pytest.mark.parametrize("known", [0, 1, 2])
def test_crc_chooses_between_twins_and_finds_the_last_piece(known):
    """Two of three deletions are known up to a few bytes. The third one lies anywhere."""
    body, junk = damage(3, 3)
    many = problem(body)
    guessed = [place for index, place in enumerate(junk) if index != known]
    task = Task()
    for offset, length in guessed:
        gone = sum(n for o, n in task.deletions if o < offset)
        near = [offset - gone + step for step in (3, -4, 0, 5, 1)]
        task = task.with_deletion(near, length, 1.0)
    assert remove(body, task.deletions) != remove(body, tuple(guessed))
    results = many.work(task).results
    assert GOOD in [remove(body, deletions) for deletions in results]


def test_all_twins_and_nothing_left():
    body, junk = damage(4, 2)
    task = Task()
    for offset, length in reversed(junk):
        task = task.with_deletion([offset + 2, offset, offset - 1], length, 1.0)
    assert GOOD in [remove(body, d) for d in problem(body).work(task).results]


def test_accidental_crc_is_not_a_result():
    """The CRC of the wrong data is right here, but it does not unpack to the picture."""
    body, junk = damage(5, 3)
    wrong = remove(body, ((0, sum(length for _, length in junk)),))
    many = problem(body, crc=zlib.crc32(b"IDAT" + wrong))
    assert many.work(Task()).results == []


def test_touching_deletions_become_one():
    task = Task().with_deletion([10, 11], 5, 1.0).with_deletion([8, 9], 4, 1.0)
    assert task.deletions == combine(((10, 5),), ((8, 4),)) == ((8, 9),)
    assert task.twins == ((8,),)


def test_cost_prefers_calm_pictures_with_few_deletions():
    assert Task(((1, 2),), ((1,),), 100.0).cost < Task(((1, 2),), ((1,),), 50.0).cost
    assert Task(((1, 2),), ((1,),), 50.0).cost < Task(((1, 2), (5, 1)), ((1,), (5,)), 50.0).cost
