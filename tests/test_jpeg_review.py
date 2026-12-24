"""What the independent review of the JPEG repair found."""

import io
import struct
import time

import pytest
from images import jpeg_photo
from PIL import Image

from needfix.edits import apply_edits
from needfix.formats import Outcome
from needfix.formats.jpeg_repair import repair


def repaired(data, seconds=30, jobs=2):
    result = repair(data, time.monotonic() + seconds, jobs)
    assert apply_edits(data, result.edits) == result.data
    return result


@pytest.mark.parametrize("tables", [[[60] + [300] * 63] * 2, [[600] + [300] * 63] * 2])
def test_quantisers_of_two_bytes(tables):
    image = Image.open(io.BytesIO(jpeg_photo(240, 160)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", qtables=tables)
    data = buffer.getvalue()
    assert struct.unpack(">H", data[data.index(b"\xff\xdb") + 5 :][:2]) == (tables[0][0],)
    result = repaired(data)
    assert result.data == data and result.outcome is Outcome.OPENS


def test_quantiser_that_starts_with_zero():
    data = bytearray(jpeg_photo(240, 160))
    data[data.index(b"\xff\xdb") + 5] = 0
    assert repaired(bytes(data), 5, 1).outcome is not Outcome.VERIFIED


@pytest.mark.parametrize("gap", [b"\0", b"\n", bytes(range(1, 17)), b"\0" * 2000])
def test_hidden_jpeg_behind_a_gap(gap):
    data = jpeg_photo(160, 120)
    behind = gap + jpeg_photo(320, 240)
    result = repaired(data + behind)
    assert result.data == data and result.outcome is Outcome.OPENS
    assert [(e.reason, e.length) for e in result.edits] == [("trailing", len(behind))]


def test_many_segments_in_front_of_a_run_of_fill_bytes():
    data = jpeg_photo(64, 48)
    count, run = 4000, 1_500_000
    segment = struct.pack(">BBH", 0xFF, 0xFE, 60_000)
    hostile = data[:2] + segment * count + b"\xff" * run + data[2:]
    begin = time.monotonic()
    repaired(hostile, 1, 1)
    assert time.monotonic() - begin < 6
