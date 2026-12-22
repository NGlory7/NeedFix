import random
import time
import zlib

import pytest

from needfix.crc import find_deletions, find_end, remove

PREFIX = zlib.crc32(b"IDAT")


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
    found = find_deletions(data, sum(lengths), PREFIX, crc)
    results = [remove(data, deletions) for deletions in found]
    assert good in results
    assert all(zlib.crc32(result, PREFIX) == crc for result in results)
    assert len(set(results)) == len(results)


def test_junk_at_both_ends():
    good = random.Random(5).randbytes(700)
    data = b"\x01\x02\x03" + good + b"\x04\x05"
    found = find_deletions(data, 5, PREFIX, zlib.crc32(good, PREFIX))
    assert good in [remove(data, deletions) for deletions in found]


def test_no_surplus_is_solved_only_when_the_crc_fits():
    crc = zlib.crc32(b"abc", PREFIX)
    assert find_deletions(b"abc", 0, PREFIX, crc) == [()]
    assert find_deletions(b"abd", 0, PREFIX, crc) == []


def test_everything_may_be_junk():
    assert find_deletions(b"junk", 4, PREFIX, PREFIX) == [((0, 4),)]


@pytest.mark.parametrize("surplus", [-1, 5])
def test_impossible_surplus_has_no_solution(surplus):
    assert find_deletions(b"abcd", surplus, PREFIX, 0) == []


def test_only_one_piece_when_asked():
    good, data = damaged(1, 1500, (4, 20))
    assert find_deletions(data, 24, PREFIX, zlib.crc32(good, PREFIX), max_pieces=1) == []


@pytest.mark.parametrize("unit", [b"\0", b"\x5a", b"ab", b"abc"])
def test_repeated_content_stays_small_and_fast(unit):
    good = (unit * 4000)[:4000]
    data = good[:1000] + b"\x07\x08\x09" + good[1000:3000] + b"\x07" + good[3000:]
    start = time.monotonic()
    found = find_deletions(data, 4, PREFIX, zlib.crc32(good, PREFIX), limit=50)
    assert good in [remove(data, deletions) for deletions in found]
    assert len(found) <= 50 and time.monotonic() - start < 5


def test_deadline_in_the_past_returns_quickly():
    good, data = damaged(3, 100_000, (400, 400))
    start = time.monotonic()
    find_deletions(data, 800, PREFIX, zlib.crc32(good, PREFIX), deadline=start)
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
        found = find_deletions(data, surplus, PREFIX, crc, window=(900, 1000))
        assert good in [remove(data, deletions) for deletions in found]
        assert all(900 <= deletions[0][0] <= 1000 for deletions in found)
        assert find_deletions(data, surplus, PREFIX, crc, window=(0, 990)) == []
        assert find_deletions(data, surplus, PREFIX, crc, window=(1010, 1100)) == []
