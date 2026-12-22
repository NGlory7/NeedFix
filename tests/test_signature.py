import pytest
from hypothesis import given
from hypothesis import strategies as st

from needfix.identify import SIGNATURES, FileType, SignatureMatch, match_signature

PNG = SIGNATURES[FileType.PNG][0]
RAW = bytes(PNG)


@pytest.mark.parametrize(
    ("data", "matched", "inserted", "changed", "end"),
    [
        (RAW + b"rest", 8, 0, 0, 8),
        (b"\xc3\x9d\x5a" + RAW, 8, 3, 0, 11),  # junk before the first byte
        (RAW[:3] + b"\x11\x22\x33\x44\x55" + RAW[3:], 8, 5, 0, 13),
        (RAW[:2] + b"XX" + RAW[4:], 6, 0, 2, 8),  # overwritten bytes
        (RAW[:1] + b"\x07\x08" + RAW[1:5] + b"\x09" + RAW[5:], 8, 3, 0, 11),
        (RAW[:3] + RAW[4:] + b"rest", 7, 0, 1, 7),  # a missing byte
        (b"", 0, 0, 8, 0),
    ],
)
def test_match(data, matched, inserted, changed, end):
    assert match_signature(data, PNG) == SignatureMatch(8, matched, inserted, changed, end)


def test_wildcards_match_anything():
    exif = SIGNATURES[FileType.JPEG][1]
    assert match_signature(bytes.fromhex("FFD8FFE1ABCD45786966"), exif).matched == 8


def test_only_the_window_is_searched():
    assert match_signature(b"\x55" * 64 + RAW, PNG).matched == 0


@given(st.binary(max_size=80))
def test_never_crashes(data):
    m = match_signature(data, PNG)
    assert m.matched + m.changed == m.expected
    assert 0 <= m.end <= len(data)
