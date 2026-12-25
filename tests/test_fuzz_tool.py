"""A few of the randomly damaged files that `tools/fuzz_repair.py` tries by the thousands."""

import sys
from pathlib import Path

import pytest

from needfix.identify import FileType

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

from fuzz_repair import one_case  # noqa: E402

ONCE_BAD = {
    # A picture was left out, but not the junk that had been found among its colours.
    FileType.GIF: (200020, 200209, 200490, 200506, 219495),
    # Of two pieces close to each other, one was moved behind the last pixel.
    FileType.BMP: (500011,),
}


@pytest.mark.parametrize("kind", FileType)
def test_random_damage(kind):
    seeds = (*range(1, 26), *ONCE_BAD.get(kind, ()))
    results = [one_case(kind, seed, 3.0) for seed in seeds]
    assert [text for outcome, text in results if text] == []
    assert len({outcome for outcome, _ in results}) > 1
