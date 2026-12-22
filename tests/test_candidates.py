import tracemalloc

import pytest
from hypothesis import given
from hypothesis import strategies as st

from needfix.candidates import RepeatHint, find_repeats

NOISE = bytes(range(1, 100))


@pytest.mark.parametrize(
    "unit", [b"\x00", b"\xc3", b"\xef\xbf\xbd", b"\xf2\xf4", b"\xf1\xf2\xf3\xf4"]
)
def test_any_unit_is_found_the_same_way(unit):
    data = NOISE + unit * 6 + NOISE
    assert find_repeats(data) == (RepeatHint(99, 6 * len(unit), unit),)


def test_shortest_unit_wins():
    assert find_repeats(b"\xaa" * 12) == (RepeatHint(0, 12, b"\xaa"),)


def test_a_cut_off_last_repeat_is_included():
    assert find_repeats(NOISE + b"\xf1\xf2\xf3" * 3 + b"\xf1") == (
        RepeatHint(99, 10, b"\xf1\xf2\xf3"),
    )


def test_plain_data_has_no_hints():
    assert find_repeats(NOISE) == ()
    assert find_repeats(b"") == ()


def test_short_repeats_are_ignored():
    assert find_repeats(NOISE + b"\xc3" * 5 + NOISE) == ()
    assert find_repeats(NOISE + b"\xf1\xf2\xf3" * 2 + NOISE) == ()


def test_limit_keeps_the_longest_in_file_order():
    data = b"".join(NOISE + b"\x07" * n for n in (6, 15, 8, 14, 7))
    assert [h.length for h in find_repeats(data, limit=2)] == [15, 14]


def test_only_the_given_range_is_searched():
    data = b"\xc3" * 50
    assert find_repeats(data, start=10, end=20) == (RepeatHint(10, 10, b"\xc3"),)


@given(st.binary(max_size=300), st.integers(0, 300), st.integers(0, 300))
def test_hints_describe_the_data(data, start, end):
    for hint in find_repeats(data, start, end):
        assert start <= hint.offset and hint.offset + hint.length <= min(end, len(data))
        repeated = (hint.unit * hint.length)[: hint.length]
        assert data[hint.offset : hint.offset + hint.length] == repeated


def test_long_runs_do_not_fill_the_memory():
    data = bytes(3_000_000)
    tracemalloc.start()
    try:
        assert find_repeats(data) == (RepeatHint(0, len(data), b"\0"),)
        assert tracemalloc.get_traced_memory()[1] < 1_000_000
    finally:
        tracemalloc.stop()
