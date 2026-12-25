import random
import time

import pytest
from bitmaps import HEALTHY, bmp
from PIL import ImageChops
from test_bmp_repair import photo, places, with_junk

from needfix.bench import right_share
from needfix.edits import apply_edits
from needfix.formats.bitmap_puzzle import MOST_CHOICES, in_file
from needfix.formats.bmp import read_info
from needfix.formats.bmp_repair import repair, repair_with_puzzle
from needfix.search import never


def opened(data):
    document = repair_with_puzzle(data, time.monotonic() + 30)[1]
    assert document
    return document.pages[0], document.solutions[0]


def truth_of(original, where, lengths, seed=0):
    """A damaged file, and where its junk is."""
    rng = random.Random(seed)
    data, moved, found = original, 0, []
    for place, length in zip(where, lengths, strict=True):
        at = place + moved
        data = data[:at] + rng.randbytes(length) + data[at:]
        found.append((at, length))
        moved += length
    return data, tuple(found)


def file_of(data, cuts):
    document = repair_with_puzzle(data, time.monotonic() + 30)[1]
    return apply_edits(data, document.edits((cuts,)))


@pytest.mark.parametrize("mode", ["L", "RGB", "P"])
def test_solution_is_that_of_the_repair(mode):
    original = photo(mode, 300, 200)
    damaged = with_junk(original, places(original, 3, 4), 4)
    puzzle, cuts = opened(damaged)
    assert puzzle.size == (300, 200)
    assert puzzle.surplus == len(damaged) - len(original)
    assert puzzle.fits(cuts) and not puzzle.fits(cuts[1:])
    assert file_of(damaged, cuts) == repair(damaged, time.monotonic() + 30).data
    solved = puzzle.solve((), (), never)
    assert puzzle.fits(solved)
    assert right_share(original, file_of(damaged, solved)) > 0.95


def test_healthy_files():
    for kind in HEALTHY:
        puzzle, cuts = opened(HEALTHY[kind]())
        assert cuts == () and puzzle.fits(())
        assert puzzle.solve((), (), never) == ()


def test_others_hold_the_right_solution():
    """Two pieces of junk are left out at wrong places that make up for each other."""
    original = photo("RGB", 300, 200)
    info = read_info(original)
    for seed in range(6):
        rng = random.Random(seed)
        where = [info.start + rng.randrange(20, 80) * 900 + 77 for _ in range(1)]
        where.append(info.start + rng.randrange(120, 180) * 900 + 500)
        damaged, truth = truth_of(original, where, [9, 14], seed)
        puzzle, _ = opened(damaged)
        wrong = (truth[0][0], 12), (truth[1][0] + 3, 11)
        assert puzzle.fits(wrong)
        row = 199 - 100  # stored from the bottom to the top
        choices = puzzle.others(wrong, (), (), (row, 150), never)
        assert 2 <= len(choices) <= MOST_CHOICES
        shares = [right_share(original, file_of(damaged, cuts)) for cuts in choices]
        assert max(shares[:4]) > 0.97, seed
        assert all(puzzle.fits(cuts) for cuts in choices)
        assert len({cuts for cuts in choices}) == len(choices) and wrong not in choices


def test_fixed_cuts_stay():
    original = photo("RGB", 300, 200)
    damaged, truth = truth_of(original, places(original, 3, 1), [9, 14, 5])
    puzzle, _ = opened(damaged)
    fixed = (truth[1],)
    assert truth[1] in puzzle.solve(fixed, (), never)
    for cuts in puzzle.others(truth, fixed, (), (100, 100), never):
        assert truth[1] in cuts and puzzle.fits(cuts)


def test_banned_places_are_not_offered():
    original = photo("RGB", 300, 200)
    damaged, _ = truth_of(original, places(original, 2, 8), [9, 14])
    puzzle, cuts = opened(damaged)
    banned = cuts[:1]
    for found in (
        puzzle.solve((), banned, never),
        *puzzle.others(cuts, (), banned, (100, 100), never),
    ):
        assert not any(
            length == banned[0][1] and abs(place - banned[0][0]) <= 2 for place, length in found
        )


@pytest.mark.parametrize("kind", ["24 bit", "top down"])
def test_rows_of_both_directions(kind):
    data = HEALTHY[kind]()
    puzzle, _ = opened(data)
    info = read_info(data)
    assert puzzle.row_of(info.start + 3 * info.stride + 5, ()) == (
        3 if kind == "top down" else info.height - 4
    )
    assert puzzle.row_of(info.start, ()) in (0, info.height - 1)
    assert 0 <= puzzle.row_of(len(data) - 1, ()) < info.height


def test_image_with_too_many_and_too_few_bytes():
    original = photo("RGB", 300, 200)
    damaged, truth = truth_of(original, places(original, 2, 3), [9, 14])
    puzzle, _ = opened(damaged)
    right = puzzle.image(truth)
    assert right.size == (300, 200) and right.mode == "RGB"
    assert ImageChops.difference(right, puzzle.image(())).getbbox()
    first, _ = puzzle.region
    much = in_file([(first + 50_000, 5000)], truth)
    assert puzzle.image(much).size == (300, 200) and not puzzle.fits(much)


def test_hidden_data_is_part_of_the_solution():
    original = photo("RGB", 300, 200)
    hidden = random.Random(1).randbytes(700)
    puzzle, cuts = opened(original + hidden)
    assert cuts == ((len(original), 700),) and puzzle.surplus == 700
    assert puzzle.reason(*cuts[0]) == "trailing"
    # A person deletes something of it by hand.
    fixed = ((len(original) + 100, 50),)
    found = puzzle.solve(fixed, (), never)
    assert puzzle.fits(found)


def test_no_puzzle_without_a_picture():
    assert repair_with_puzzle(b"BM" + bytes(40), time.monotonic() + 5)[1] is None
    assert repair_with_puzzle(bmp()[:-500], time.monotonic() + 5)[1] is None
