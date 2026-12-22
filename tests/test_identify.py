import io
import random
import zipfile

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import SAMPLES, bmp, gif, jpeg, png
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


def zip_with(data):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a", data)
    return buffer.getvalue()


@pytest.mark.parametrize("kind", list(FileType))
def test_archive_that_starts_with_an_image_is_an_archive(kind):
    result = identify(zip_with(SAMPLES[kind]()))
    assert result.best is None and result.container == "ZIP"


def test_scanned_page_is_a_pdf():
    buffer = io.BytesIO()
    with Image.open(io.BytesIO(jpeg())) as image:
        image.save(buffer, "PDF")
    result = identify(buffer.getvalue())
    assert result.best is None and result.container == "PDF"


@pytest.mark.parametrize("kind", ["png", "bmp"])
def test_icon_is_not_the_image_inside(kind):
    buffer = io.BytesIO()
    with Image.open(io.BytesIO(png())) as image:
        image.save(buffer, "ICO", sizes=[(32, 32)], bitmap_format=kind)
    assert identify(buffer.getvalue()).best is None


def test_music_file_with_cover_art_is_not_an_image():
    tag = b"ID3\x03\0\0\0\0\x20\0APIC\0\0\x20\0\0\0\0image/jpeg\0\x03\0"
    assert identify(tag + jpeg() + bytes(500)).best is None


def test_plain_image_has_no_container():
    assert identify(png()).container is None


@pytest.mark.parametrize("size", [8, 14, 16, 24, 33])
def test_png_with_wiped_header(size):
    for data in (bytes(size) + png()[size:], png()[size:]):
        best = identify(data).best
        assert best is not None and best.type is FileType.PNG


def test_png_with_wiped_header_and_late_image_data():
    data = png(extra=[(b"gAMA", b"\0\0\xb1\x8f"), (b"iCCP", b"x\0\0" + bytes(range(256)) * 8)])
    best = identify(bytes(24) + data[24:]).best
    assert best is not None and best.type is FileType.PNG


@pytest.mark.parametrize("junk", [b"\xc3", b"\xc3\x9d\x5a", b"\x11" * 20])
def test_junk_in_front_of_any_type(junk):
    for kind, make in SAMPLES.items():
        best = identify(junk + make()).best
        assert best is not None and best.type is kind, (kind, junk)


def test_junk_anywhere_in_a_bmp_header():
    inside_a_field = {15, 16, 17, 27, 29}
    for at in set(range(30)) - inside_a_field:
        best = identify(bmp()[:at] + b"\x9d\x5a\x11\x7e\xc3" + bmp()[at:]).best
        assert best is not None and best.type is FileType.BMP, at


@pytest.mark.parametrize("size", [4, 5, 6])
def test_gif_with_wiped_signature(size):
    best = identify(bytes(size) + gif()[size:]).best
    assert best is not None and best.type is FileType.GIF


def test_cabinet_file_is_not_a_bmp():
    # One folder and one file sit where a BMP has planes and depth, and the letters
    # "CF" read as a file size close to the real one.
    header = (
        b"MSCF" + bytes(4) + bytes.fromhex("be400000 00000000 2c000000 00000000 0301 0100 0100")
    )
    assert identify(header + bytes(16574 - len(header))).best is None
