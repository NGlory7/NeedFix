import io
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import SAMPLES
from PIL import Image

from needfix.identify import FileType, identify


@pytest.mark.parametrize("kind", list(FileType))
def test_samples_are_valid_images(kind):
    with Image.open(io.BytesIO(SAMPLES[kind]())) as image:
        image.load()
        assert image.format == kind.name and image.size == (160, 120)


@pytest.mark.parametrize("kind", list(FileType))
def test_healthy_images(kind):
    best = identify(SAMPLES[kind]()).best
    assert best is not None and best.type is kind


@pytest.mark.parametrize("kind", [FileType.PNG, FileType.JPEG])
def test_structure_alone_is_enough(kind):
    data = b"\x55" * 10 + SAMPLES[kind]()[10:]
    best = identify(data).best
    assert best is not None and best.type is kind


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00",
        b"BM",
        b"Merhaba dunya\n" * 200,
        b"PK\x03\x04" + bytes(500),
        b"%PDF-1.7\n" * 100,
        bytes(5000),
        *(random.Random(s).randbytes(20_000) for s in range(20)),
    ],
)
def test_does_not_guess(data):
    result = identify(data)
    assert result.best is None
    assert len(result.candidates) == 4


def test_candidates_are_sorted_by_score():
    result = identify(SAMPLES[FileType.GIF]())
    scores = [candidate.score for candidate in result.candidates]
    assert scores == sorted(scores, reverse=True)
    assert all(0 <= score <= 1 for score in scores)
    assert result.candidates[0] == result.best


@given(st.binary(max_size=2000))
def test_never_crashes(data):
    identify(data)


@pytest.mark.parametrize(
    "text",
    [
        "A PNG file has IHDR, IDAT and IEND chunks.\n" * 20,
        "JPEG files carry a JFIF or Exif header.\n" * 20,
    ],
)
def test_text_about_a_format_is_not_that_format(text):
    assert identify(text.encode()).best is None
    assert identify(text.encode("utf-16")).best is None
