import io
import time

import pytest
from gifs import HEALTHY, Frame, animation, gif, picture
from PIL import Image
from test_bmp_puzzle import truth_of
from test_gif_repair import pictures, with_junk

from needfix.bench import right_share
from needfix.edits import apply_edits
from needfix.formats.gif_repair import repair, repair_with_puzzle
from needfix.search import never


def opened(data):
    result, document = repair_with_puzzle(data, time.monotonic() + 30)
    assert document and apply_edits(data, document.edits(document.solutions)) == result.data
    return document


def photo(interlaced=False):
    return gif(Frame(picture(300, 220), interlaced=interlaced))


def places(data, *blocks):
    [part] = pictures(data)
    return [part.data + 256 * block + 100 + block % 50 for block in blocks]


@pytest.mark.parametrize("interlaced", [False, True])
def test_solution_is_that_of_the_repair(interlaced):
    original = photo(interlaced)
    damaged, truth = truth_of(original, places(original, 9, 30, 55), [9, 14, 5])
    document = opened(damaged)
    [puzzle], [cuts] = document.pages, document.solutions
    assert puzzle.size == (300, 220) and puzzle.surplus == 28
    assert puzzle.fits(cuts) and puzzle.fits(truth) and not puzzle.fits(cuts[1:])
    assert puzzle.fits(puzzle.solve((), (), never))
    right = Image.open(io.BytesIO(original)).convert("RGBA")
    assert puzzle.image(truth).tobytes() == right.tobytes()


def test_others_hold_the_right_solution():
    original = photo()
    tried = good = 0
    for seed in range(8):
        where = places(original, 12 + seed, 45 + seed)
        damaged, truth = truth_of(original, where, [9, 14], seed)
        document = opened(damaged)
        [puzzle] = document.pages
        # Start from another complete solution that shifts what is between the two places.
        middle = puzzle.row_of((truth[0][0] + truth[1][0]) // 2, truth)
        wrong = puzzle.others(truth, (), (), (middle, 150), never)
        if not wrong:  # the codes allow no other places, so nothing could go wrong either
            continue
        tried += 1
        assert all(puzzle.fits(cuts) for cuts in wrong)
        choices = puzzle.others(wrong[-1], (), (), (middle, 150), never)
        shares = [
            right_share(original, apply_edits(damaged, document.edits((cuts,)))) for cuts in choices
        ]
        good += max(shares, default=0) > 0.97
    assert tried >= 4 and good >= tried - 1


def test_fixed_and_banned_cuts():
    original = photo()
    damaged, truth = truth_of(original, places(original, 9, 30, 55), [9, 14, 5])
    document = opened(damaged)
    [puzzle], [cuts] = document.pages, document.solutions
    found = puzzle.solve((truth[1],), (), never)
    assert truth[1] in found and puzzle.fits(found)
    for solution in puzzle.others(truth, (truth[1],), (), (80, 100), never):
        assert truth[1] in solution
    found = puzzle.solve((), (cuts[0],), never)
    assert cuts[0] not in found
    assert all(cuts[0] not in one for one in puzzle.others(cuts, (), (cuts[0],), (60, 9), never))


def test_broken_picture_is_painted_as_far_as_it_goes():
    original = photo()
    damaged, _ = truth_of(original, places(original, 30), [9])
    [puzzle] = opened(damaged).pages
    image = puzzle.image(())
    assert image.size == (300, 220) and image.mode == "RGBA"
    alpha = image.getchannel("A")
    assert alpha.getpixel((5, 5)) == 255 and alpha.getextrema()[0] == 0
    first, length = puzzle.region
    assert puzzle.image(((first, length),)).getchannel("A").getextrema() == (0, 0)


def test_other_places_for_a_picture_that_is_not_complete():
    original = photo()
    damaged, truth = truth_of(original, places(original, 12, 40), [9, 14])
    document = opened(damaged)
    [puzzle] = document.pages
    broken = (truth[0], (truth[1][0] + 90, 14))
    assert not puzzle.fits(broken)
    row = puzzle.row_of(truth[1][0], broken)
    choices = puzzle.others(broken, (), (), (min(219, row + 2), 10), never)
    assert choices and puzzle.fits(choices[0])


def test_a_wrong_place_further_back_is_found():
    """The picture often goes wrong only at the block behind the one with the wrong place."""
    original = photo()
    damaged, truth = truth_of(original, places(original, 20, 34, 60), [9, 14, 7])
    document = opened(damaged)
    [puzzle] = document.pages
    wrong = (truth[0][0] + 80, 9)
    broken = (wrong, *truth[1:])
    assert not puzzle.fits(broken)
    row = puzzle.row_of(truth[1][0], truth) + 3
    choices = puzzle.others(broken, (), (), (row, 10), never)
    assert any(wrong not in cuts for cuts in choices)
    finished = [puzzle.finish(cuts, (), (), never) for cuts in choices]
    shares = [
        right_share(original, apply_edits(damaged, document.edits((cuts,)))) for cuts in finished
    ]
    assert max(shares) > 0.97


def test_what_is_chosen_stays_and_the_rest_is_found():
    original = photo()
    damaged, truth = truth_of(original, places(original, 20, 34, 60), [9, 14, 7])
    [puzzle] = opened(damaged).pages
    open_end = (truth[0], (truth[1][0] + 90, 14), (truth[2][0] + 90, 7))
    found = puzzle.finish(open_end, (), (), never)
    assert found[0] == truth[0] and puzzle.fits(found)
    assert puzzle.finish(truth, (), (), never) == truth
    spot = puzzle.trouble(open_end)
    assert spot and abs(spot[0] - puzzle.row_of(truth[1][0], truth)) <= 2
    assert puzzle.trouble(truth) is None


def test_confirmed_by_the_picture_at_a_place():
    original = photo()
    damaged, truth = truth_of(original, places(original, 20, 34, 60), [9, 14, 7])
    [puzzle] = opened(damaged).pages
    row = puzzle.row_of(truth[1][0], truth) + 4
    assert puzzle.in_front(truth, (row, 0)) == truth[:2]
    assert puzzle.in_front(truth, (219, 299)) == truth
    assert puzzle.in_front(truth, (0, 0)) == ()


def test_every_picture_of_an_animation():
    original = animation(4, 200, 150)
    parts = pictures(original)
    damaged = with_junk(original, [parts[1].data + 900, parts[3].data + 700], 1, 9)
    document = opened(damaged)
    assert len(document.pages) == 4
    assert [page.surplus for page in document.pages] == [0, 9, 0, 9]
    assert [len(cuts) for cuts in document.solutions] == [0, 1, 0, 1]
    for page, cuts in zip(document.pages, document.solutions, strict=True):
        assert page.fits(cuts) and page.size == (200, 150)
        first, length = page.region
        assert 0 < first < first + length < len(damaged)


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files(kind):
    data = HEALTHY[kind]()
    document = opened(data)
    assert all(cuts == () for cuts in document.solutions)
    for page in document.pages:
        assert page.fits(()) and page.solve((), (), never) == ()
        assert page.others((), (), (), (0, 0), never) == []
        assert page.row_of(page.region[0], ()) in range(page.size[1])


def test_the_repair_stays_the_same():
    original = photo()
    damaged = with_junk(original, places(original, 5, 20), 3)
    result = repair(damaged, time.monotonic() + 30)
    document = opened(damaged)
    assert document.edits(document.solutions) == result.edits
