"""What the repair hands over when it needs help with a chunk."""

import random
import time

import pytest
from images import png, png_of_kind

from needfix.deletions import remove
from needfix.formats import analyze
from needfix.formats.base import Outcome
from needfix.formats.png_many import Task
from needfix.formats.png_repair import repair_with_puzzle
from needfix.identify import FileType


def content(data, number):
    region = next(r for r in analyze(FileType.PNG, data).regions if r.label == f"IDAT #{number}")
    return region.offset + 8, data[region.offset + 8 : region.offset + region.length - 4]


def with_junk(data, places, seed=1):
    rng = random.Random(seed)
    for place in sorted(places, reverse=True):
        data = data[:place] + rng.randbytes(15) + data[place:]
    return data


def solve(data, seconds=0.5):
    return repair_with_puzzle(data, time.monotonic() + seconds)


def test_first_unsolved_chunk_is_handed_over():
    original = png(idat_size=9000)
    start, right = content(original, 3)
    places = [start + offset for offset in (500, 2500, 4500, 6500)]
    # One piece in an earlier chunk is found without help.
    damaged = with_junk(original, [200, *places])
    result, puzzle = solve(damaged)
    assert result.outcome is not Outcome.VERIFIED and puzzle is not None
    problem = puzzle.problem
    assert puzzle.offset == start + 15 and problem.surplus == 60
    assert damaged[puzzle.offset : puzzle.offset + len(problem.body)] == problem.body
    pieces = tuple((offset + 15 * i, 15) for i, offset in enumerate((500, 2500, 4500, 6500)))
    assert remove(problem.body, pieces) == right
    assert problem.front == content(original, 1)[1] + content(original, 2)[1]
    assert puzzle.behind.startswith(content(original, 4)[1])


def test_solved_file_has_no_puzzle():
    result, puzzle = solve(with_junk(png(), [100]), seconds=10)
    assert result.outcome is Outcome.VERIFIED and puzzle is None


def test_overwritten_bytes_are_no_puzzle():
    """Nothing can be deleted when there is no byte too many."""
    damaged = bytearray(png(idat_size=10**9))
    damaged[5000:5040] = bytes(range(40))
    assert solve(bytes(damaged))[1] is None


def puzzle_of(original, offsets):
    start, _ = content(original, 1)
    puzzle = solve(with_junk(original, [start + offset for offset in offsets]))[1]
    assert puzzle is not None
    return puzzle.problem


def test_rows_and_offsets_belong_together():
    problem = puzzle_of(png(idat_size=10**9), (9000, 20000, 30000, 40000))
    right = ((9000, 15), (20015, 15), (30030, 15), (40045, 15))
    rows = problem.rows_at(right, [0, 9000, 20015, 50000])
    assert rows == sorted(rows) and rows[0] == 0 and rows[-1] < 120
    for row in (10, 60, 100):
        offset = problem.offset_of_row(right, row)
        assert abs(problem.rows_at(right, [offset])[0] - row) <= 1
    # Nothing can be read behind the first junk, so its row is the last one.
    assert problem.rows_at((), [50000])[0] < rows[2]
    assert problem.offset_of_row((), 119) <= len(problem.body)


@pytest.mark.parametrize("kind", ["interlaced", "sixteen-bit"])
def test_pictures_without_guesses_are_handed_over_too(kind):
    problem = puzzle_of(png_of_kind(kind), (500, 900, 1300, 1700))
    assert problem.layout is None
    right = ((500, 15), (915, 15), (1330, 15), (1745, 15))
    step = problem.work(Task(right[:3], tuple((offset,) for offset, _ in right[:3])))
    assert remove(problem.body, step.results[0]) == remove(problem.body, right)
    assert all(task.only_finish for _, task in problem.work(Task()).tasks)
