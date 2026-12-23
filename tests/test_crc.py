import random
import time
import zlib
from itertools import pairwise

import pytest

from needfix.crc import LastDeletion, combine, find_deletions, find_end, find_two, shift
from needfix.deletions import remove

PREFIX = zlib.crc32(b"IDAT")


def solve(*args, **options):
    return list(find_deletions(*args, **options))


def damaged(seed, size, lengths):
    rng = random.Random(seed)
    good = rng.randbytes(size)
    data = good
    offsets = sorted(rng.sample(range(size + 1), len(lengths)), reverse=True)
    for offset, length in zip(offsets, lengths, strict=True):
        data = data[:offset] + rng.randbytes(length) + data[offset:]
    return good, data


@pytest.mark.parametrize("seed", range(20))
@pytest.mark.parametrize("lengths", [(1,), (300,), (4, 20), (1, 1), (60, 3)])
def test_original_is_among_the_solutions(seed, lengths):
    good, data = damaged(seed, 1500, lengths)
    crc = zlib.crc32(good, PREFIX)
    found = solve(data, sum(lengths), PREFIX, crc)
    results = [remove(data, deletions) for deletions in found]
    assert good in results
    assert all(zlib.crc32(result, PREFIX) == crc for result in results)
    assert len(set(results)) == len(results)


def test_junk_at_both_ends():
    good = random.Random(5).randbytes(700)
    data = b"\x01\x02\x03" + good + b"\x04\x05"
    found = solve(data, 5, PREFIX, zlib.crc32(good, PREFIX))
    assert good in [remove(data, deletions) for deletions in found]


def test_no_surplus_is_solved_only_when_the_crc_fits():
    crc = zlib.crc32(b"abc", PREFIX)
    assert solve(b"abc", 0, PREFIX, crc) == [()]
    assert solve(b"abd", 0, PREFIX, crc) == []


def test_everything_may_be_junk():
    assert solve(b"junk", 4, PREFIX, PREFIX) == [((0, 4),)]


@pytest.mark.parametrize("surplus", [-1, 5])
def test_impossible_surplus_has_no_solution(surplus):
    assert solve(b"abcd", surplus, PREFIX, 0) == []


def test_only_one_piece_when_asked():
    good, data = damaged(1, 1500, (4, 20))
    assert solve(data, 24, PREFIX, zlib.crc32(good, PREFIX), max_pieces=1) == []


@pytest.mark.parametrize("unit", [b"\0", b"\x5a", b"ab", b"abc"])
def test_repeated_content_stays_small_and_fast(unit):
    good = (unit * 4000)[:4000]
    data = good[:1000] + b"\x07\x08\x09" + good[1000:3000] + b"\x07" + good[3000:]
    start = time.monotonic()
    found = solve(data, 4, PREFIX, zlib.crc32(good, PREFIX))
    assert good in [remove(data, deletions) for deletions in found]
    assert len(found) <= 50 and time.monotonic() - start < 5


def test_deadline_in_the_past_returns_quickly():
    good, data = damaged(3, 100_000, (400, 400))
    start = time.monotonic()
    solve(data, 800, PREFIX, zlib.crc32(good, PREFIX), deadline=start)
    assert time.monotonic() - start < 2


def test_end_of_data_is_found_by_its_crc():
    good = random.Random(7).randbytes(900)
    stored = zlib.crc32(good, PREFIX).to_bytes(4)
    assert find_end(good + stored + b"junk", PREFIX) == 900
    assert find_end(good + stored, PREFIX) == 900
    assert find_end(good, PREFIX) is None
    assert find_end(b"", PREFIX) is None
    assert find_end(PREFIX.to_bytes(4), PREFIX) == 0


def test_window_limits_where_the_first_piece_starts():
    good = random.Random(8).randbytes(3000)
    crc = zlib.crc32(good, PREFIX)
    one = good[:1000] + b"\x01\x02\x03" + good[1000:]
    two = one[:2000] + b"\x07\x08" + one[2000:]
    for data, surplus in ((one, 3), (two, 5)):
        found = solve(data, surplus, PREFIX, crc, windows=[(950, 1000), (900, 949)])
        assert good in [remove(data, deletions) for deletions in found]
        assert all(900 <= deletions[0][0] <= 1000 for deletions in found)
        assert solve(data, surplus, PREFIX, crc, windows=[(0, 990)]) == []
        assert solve(data, surplus, PREFIX, crc, windows=[(1010, 1100)]) == []


@pytest.mark.parametrize("surplus", [0, 7])
def test_last_deletion_behind_one_of_many_beginnings(surplus):
    rng = random.Random(4)
    good = rng.randbytes(2000)
    data = good[:1200] + rng.randbytes(surplus) + good[1200:]
    beginnings = {zlib.crc32(bytes([i])) for i in range(200)}
    right = zlib.crc32(bytes([77]))
    last = LastDeletion(data, surplus, zlib.crc32(good, right))
    found = list(last.find(beginnings))
    results = {(prefix, remove(data, deletions)) for prefix, deletions in found}
    assert (right, good) in results
    assert all(zlib.crc32(rest, prefix) == zlib.crc32(good, right) for prefix, rest in results)
    assert list(last.find(beginnings - {right})) == []
    assert surplus == 0 or list(last.find(beginnings, 0, 1000)) == []
    assert list(LastDeletion(b"ab", 3, 0).find(beginnings)) == []


@pytest.mark.parametrize("count", [0, 1, 5, 1000, 123_456])
def test_shift_moves_a_difference_over_other_bytes(count):
    same = random.Random(count).randbytes(count)
    one, other = zlib.crc32(b"one"), zlib.crc32(b"other")
    behind = zlib.crc32(same, one) ^ zlib.crc32(same, other)
    assert shift(one ^ other, count) == behind
    assert shift(behind, -count) == one ^ other


def test_combined_deletions_give_the_same_bytes():
    data = bytes(range(100))
    for seed in range(300):
        rng = random.Random(seed)
        deletions, rest = (), data
        for _ in range(4):
            offset = rng.randrange(len(rest))
            new = (offset, rng.randint(1, min(9, len(rest) - offset)))
            deletions, rest = combine(deletions, (new,)), remove(rest, (new,))
            assert remove(data, deletions) == rest
            assert all(a + n < b for (a, n), (b, _) in pairwise(deletions))


def test_two_pieces_behind_one_of_many_beginnings():
    """The CRC tells at once which beginning is right and where both pieces are."""
    rng = random.Random(8)
    good = rng.randbytes(6000)
    data = good[:2000] + b"\x07" * 5 + good[2000:4500] + rng.randbytes(9) + good[4500:]
    crc = zlib.crc32(good, zlib.crc32(b"right"))
    beginnings = [zlib.crc32(b"wrong %d" % number) for number in range(40)]
    beginnings.insert(23, zlib.crc32(b"right"))
    found = list(find_two(data, 14, beginnings, crc, [(1500, 2500)]))
    assert [beginning for beginning, _ in found] == [beginnings[23]] * len(found)
    assert good in [remove(data, deletions) for _, deletions in found]
    assert list(find_two(data, 14, beginnings[:20], crc, [(1500, 2500)])) == []
    assert list(find_two(data, 14, beginnings, crc, [(2600, 3500)])) == []
