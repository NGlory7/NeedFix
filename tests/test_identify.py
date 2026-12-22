import io
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import SAMPLES, jpeg, png
from PIL import Image

from needfix.corrupt import CorruptionOptions, corrupt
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


@pytest.mark.parametrize("start", [b"PK\x03\x04", b"%PDF-1.7\n", b"MZ\x90\x00"])
@pytest.mark.parametrize("kind", list(FileType))
def test_image_embedded_in_another_file_is_not_the_type_of_that_file(start, kind):
    container = start + random.Random(1).randbytes(3000) + SAMPLES[kind]() + b"end" * 100
    assert identify(container).best is None


@pytest.mark.parametrize("fake", [b"PK\x03\x04", b"%PDF-1.7\n", b"GIF89a"])
@pytest.mark.parametrize("make", [png, jpeg])
def test_header_disguised_as_another_type(fake, make):
    data = make()
    best = identify(fake + data[len(fake) :]).best
    assert best is not None and best.type is identify(data).best.type


def test_jpeg_without_jfif_header_survives_header_damage():
    data = jpeg()
    bare = data[:2] + data[20:]  # drop the APP0 segment
    assert bare.startswith(b"\xff\xd8\xff\xdb")
    hits = 0
    for seed in range(50):
        best = identify(corrupt(bare, CorruptionOptions(seed, 0, damage_header=True)).data).best
        hits += best is not None and best.type is FileType.JPEG
    assert hits == 50


def test_icon_with_two_sizes_is_not_a_bmp():
    # The second entry holds a 1 and a 32 exactly where a BMP has planes and depth.
    directory = bytes.fromhex(
        "00000100 0200 10100000 0100 2000 68040000 26000000 20200000 0100 2000 a8100000 8e040000"
    )
    assert identify(directory + bytes(4000)).best is None
