"""A JPEG repair that a person can continue."""

import random
import time

import pytest
from images import jpeg_photo

from needfix.bench import right_share
from needfix.deletions import joined, remove
from needfix.edits import apply_edits
from needfix.formats import Outcome
from needfix.formats.jpeg import segments
from needfix.formats.jpeg_repair import (
    rate,
    repair,
    repair_with_puzzle,
    repaired_so_far,
)


def damaged(original, count, seed):
    rng = random.Random(seed)
    start = segments(original)[1]
    places = sorted(rng.sample(range(start + 400, len(original) - 400), count), reverse=True)
    data = original
    for place in places:
        data = data[:place] + rng.randbytes(rng.randrange(4, 21)) + data[place:]
    return data


def puzzle_of(data, seconds=0.2):
    result, puzzle = repair_with_puzzle(data, time.monotonic() + seconds, 1)
    assert puzzle is not None
    return result, puzzle


@pytest.mark.parametrize("seed", range(6))
def test_repair_gives_the_same_result_with_and_without_a_puzzle(seed):
    options = [{}, {"restart_marker_rows": 2}][seed % 2]
    original = jpeg_photo(240, 180, seed % 3, **options)
    data = damaged(original, 1 + seed // 2, seed)
    one = repair(data, time.monotonic() + 60, 1)
    other, puzzle = repair_with_puzzle(data, time.monotonic() + 60, 1)
    assert one == other
    so_far = repaired_so_far(puzzle, puzzle.deletions)
    assert so_far.data == one.data and so_far.edits == one.edits


@pytest.mark.parametrize("change", ["header", "no end", "trailing"])
def test_other_damage_is_repaired_as_well(change):
    original = jpeg_photo(400, 300)
    data = damaged(original, 1, 3)
    data = {
        "header": b"\x11\x22" + data[2:],
        "no end": data[:-2],
        "trailing": data + b"hidden",
    }[change]
    result, puzzle = repair_with_puzzle(data, time.monotonic() + 60, 1)
    so_far = repaired_so_far(puzzle, puzzle.deletions)
    assert so_far.data == result.data and right_share(original, so_far.data) > 0.97
    assert apply_edits(data, so_far.edits) == so_far.data
    assert so_far.outcome is Outcome.OPENS


@pytest.mark.parametrize("options", [{}, {"restart_marker_rows": 1}])
def test_places_in_the_file_and_in_the_scan_agree(options):
    data = damaged(jpeg_photo(400, 300, **options), 2, 5)
    _, puzzle = puzzle_of(data)
    raw, clean = data, puzzle.clean.data
    rng = random.Random(1)
    several = 0
    for _ in range(300):
        offset, length = rng.randrange(len(clean) - 30), rng.randrange(1, 25)
        if any(offset < start < offset + length for start in puzzle.clean.starts):
            continue
        first, size = puzzle.in_file(offset, length)
        assert raw[first] == clean[offset]
        several += size > length
        if raw[first - 1] != 0xFF:
            assert puzzle.in_scan(first, size) == (offset, length)
    assert several > 3  # some of them contain an FF with its 00


def test_places_that_cannot_be_cut():
    data = damaged(jpeg_photo(400, 300, restart_marker_rows=1), 1, 5)
    _, puzzle = puzzle_of(data)
    marker = puzzle.region.offset + min(puzzle.clean.markers)
    assert puzzle.in_scan(marker - 3, 3) is not None
    for piece in [(marker - 3, 4), (marker, 2), (marker + 1, 5), (marker - 9, 40)]:
        assert puzzle.in_scan(*piece) is None
    assert puzzle.in_scan(puzzle.region.offset - 1, 5) is None
    assert puzzle.in_scan(len(data) - 3, 3) is None
    assert puzzle.in_scan(puzzle.region.offset, 0) is None


def test_view_belongs_to_the_deletions():
    data = damaged(jpeg_photo(400, 300), 2, 7)
    _, puzzle = puzzle_of(data)
    deletions = joined(joined((), 900, 5), 5000, 12)
    view = puzzle.view(deletions)
    assert view.data == remove(puzzle.clean.data, deletions)
    assert puzzle.view(()).values == puzzle.first.values


def test_scan_is_read_even_if_the_time_is_up():
    data = damaged(jpeg_photo(400, 300), 2, 7)
    result, puzzle = repair_with_puzzle(data, time.monotonic() - 1, 1)
    assert puzzle is None and not result.in_time
    result, puzzle = repair_with_puzzle(data, time.monotonic() - 1, 1, read_anyway=True)
    assert puzzle and puzzle.deletions == () and not result.in_time


def test_stopped_repair_ends_soon():
    data = damaged(jpeg_photo(900, 700), 8, 1)
    begin = time.monotonic()
    stopped = lambda: time.monotonic() > begin + 1  # noqa: E731
    result, _ = repair_with_puzzle(data, begin + 60, 2, stopped)
    assert time.monotonic() - begin < 6 and not result.in_time


@pytest.mark.parametrize("kind", ["progressive", "no header", "only a header"])
def test_files_without_a_puzzle(kind):
    data = {
        "progressive": jpeg_photo(200, 150, progressive=True),
        "no header": b"\xff\xd8" + random.Random(1).randbytes(3000),
        "only a header": jpeg_photo(200, 150)[:30],
    }[kind]
    result, puzzle = repair_with_puzzle(data, time.monotonic() + 5, 1)
    assert puzzle is None
    assert result.outcome is (Outcome.OPENS if kind == "progressive" else Outcome.FAILED)


@pytest.mark.parametrize("options", [{}, {"restart_marker_rows": 1}])
def test_any_deletions_give_a_result_that_is_judged_rightly(options):
    original = jpeg_photo(240, 160, **options)
    _, puzzle = puzzle_of(damaged(original, 2, 9))
    rng = random.Random(4)
    clean, starts = puzzle.clean.data, puzzle.clean.starts
    for _ in range(60):
        deletions = ()
        for _ in range(rng.randrange(1, 5)):
            offset, length = rng.randrange(len(clean) - 40), rng.randrange(1, 40)
            if not any(offset < start < offset + length for start in starts):
                deletions = joined(deletions, offset, length)
        result = repaired_so_far(puzzle, deletions)
        assert apply_edits(puzzle.data, result.edits) == result.data
        assert result.outcome is rate(result.data) or result.outcome is Outcome.PARTIAL
        if result.outcome is Outcome.OPENS:
            assert puzzle.view(deletions).healthy
        assert result.outcome is not Outcome.VERIFIED
