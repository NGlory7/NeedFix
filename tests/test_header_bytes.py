"""Numbers in the header that were written over.

Nothing was added there, so no deletion helps. But the other numbers and the length of the file
tell what has to be there.
"""

import io
import random
import struct
import time
from dataclasses import replace

import pytest
from bitmaps import bmp, compressed
from gifs import Frame, animation, gif, picture
from images import jpeg_photo
from PIL import Image
from test_bmp_repair import photo as bmp_photo

from needfix.edits import apply_edits
from needfix.formats import repair
from needfix.formats.base import Outcome
from needfix.formats.gif import blocks, palette_size
from needfix.formats.jpeg import read_frame, segments
from needfix.formats.jpeg_numbers import written_over as written_over_jpeg
from needfix.identify import FileType, identify
from needfix.preview import preview

VALUES = (0, 1, 7, 0x40, 0x80, 0xFF)


def shown(data: bytes) -> tuple[tuple[int, int], bytes]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size, image.convert("RGB").tobytes()


def repaired(file_type: FileType, data: bytes, seconds: float = 20):
    return repair(file_type, data, time.monotonic() + seconds, 1)


def written_over(data: bytes, places: range, rng: random.Random):
    """The file with each of these bytes changed, one after the other."""
    for place in places:
        for value in {*VALUES, data[place] ^ 0x10, data[place] ^ 1, rng.randrange(256)}:
            if value != data[place]:
                yield place, value, data[:place] + bytes((value,)) + data[place + 1 :]


def put(data: bytes, place: int, *numbers: int) -> bytes:
    new = struct.pack(f"<{len(numbers)}I", *numbers)
    return data[:place] + new + data[place + len(new) :]


# --- BMP ---------------------------------------------------------------------

BMPS = {
    "RGB": bmp_photo("RGB", 121, 90),
    "P": bmp_photo("P", 120, 90),
    "L": bmp_photo("L", 90, 121),
    "small": bmp("RGB", 40, 25),
}


@pytest.mark.parametrize("name", BMPS)
def test_any_byte_of_the_bmp_header(name):
    """All of them, up to the ones that do not matter for the picture."""
    original = BMPS[name]
    wrong = []
    for place, value, data in written_over(original, range(38), random.Random(1)):
        found = identify(data).best
        result = repaired(FileType.BMP, data)
        if not found or found.type is not FileType.BMP or shown(result.data) != shown(original):
            wrong.append((place, value))
        assert result.outcome is Outcome.OPENS or (place, value) in wrong
    # In a few cases another picture fits just as well.
    assert len(wrong) <= 2, wrong


@pytest.mark.parametrize("name", BMPS)
@pytest.mark.parametrize("stated", [True, False])
def test_a_wrong_height_hides_rows(name, stated):
    """A well-known trick: the file still opens, but a part of the picture is not shown."""
    original = BMPS[name]
    if not stated:  # many programs leave the size of the picture out
        original = put(original, 34, 0)
    height = struct.unpack_from("<i", original, 22)[0]
    for other in (height // 2, height - 1, height + 60, 2 * height, 5):
        result = repaired(FileType.BMP, put(original, 22, other))
        assert shown(result.data) == shown(original), other


def test_three_numbers_at_once():
    """The size of the header, the place of the pixels and the height."""
    original = BMPS["RGB"]
    data = put(put(put(original, 10, 0xD0BA), 14, 0xD0BA), 22, 30)
    assert identify(data).best.type is FileType.BMP
    assert repaired(FileType.BMP, data).data == original


@pytest.mark.parametrize("place", [18, 22, 28])
def test_a_wrong_number_and_junk_in_the_picture(place):
    original = BMPS["P"]
    data = original[:place] + b"\x35" + original[place + 1 :]
    at = 1078 + 5000
    data = data[:at] + random.Random(2).randbytes(9) + data[at:]
    assert repaired(FileType.BMP, data).data == original


def test_compressed_pixels_stay():
    """Their size does not follow from the width and the height."""
    data = compressed()
    assert repaired(FileType.BMP, data).data == data
    for place in (2, 10, 14):  # numbers that can be known all the same
        damaged = put(data, place, 0x4D2)
        assert repaired(FileType.BMP, damaged).data == data, place


@pytest.mark.parametrize("name", BMPS)
def test_a_file_that_is_cut_off_keeps_its_size(name):
    original = BMPS[name]
    for gone in (4, 500, len(original) // 3):
        result = repaired(FileType.BMP, original[:-gone])
        assert result.outcome is Outcome.PARTIAL and result.data == original[:-gone]
        part = Image.open(io.BytesIO(preview(FileType.BMP, result.data)))
        assert part.size == shown(original)[0]
        # The lowest rows come first, so the upper ones are missing.
        assert part.getpixel((3, part.height - 1))[3] == 255 and part.getpixel((3, 0))[3] == 0


def test_no_huge_picture_is_seen_in_a_small_file():
    data = bmp("L", 40, 25)
    result = repaired(FileType.BMP, data[:18] + b"\xff\xff\xff\x00\xff\xff\xff\x00" + data[26:])
    assert result.outcome in (Outcome.FAILED, Outcome.PARTIAL)


@pytest.mark.parametrize("name", BMPS)
def test_unusual_numbers_that_contradict_nothing_stay(name):
    original = BMPS[name]
    size = struct.unpack_from("<I", original, 2)[0]
    start = struct.unpack_from("<I", original, 10)[0]
    stride = 4 * ((struct.unpack_from("<i", original, 18)[0] * original[28] + 31) // 32)
    for data in (
        put(original, 34, 0),
        put(original, 2, 0),
        original + bytes(5000),
        put(original + b"PK\x03\x04" + bytes(300), 2, size + 304),
        put(original + bytes(range(100)), 2, size + 100),
        put(original, 46, 0),
    ):
        edits = repaired(FileType.BMP, data).edits
        assert all(edit.offset >= start + stride for edit in edits), edits


# --- GIF ---------------------------------------------------------------------


GIFS = {
    "one": gif(Frame(picture(160, 120))),
    "local": gif(Frame(picture(160, 120), local=True)),
    "interlaced": gif(Frame(picture(160, 120), interlaced=True)),
    "animation": animation(3),
}


def frames(data: bytes) -> list[tuple[tuple[int, int], bytes]]:
    with Image.open(io.BytesIO(data)) as image:
        found = []
        for number in range(getattr(image, "n_frames", 1)):
            image.seek(number)
            found.append((image.size, image.convert("RGB").tobytes()))
        return found


def descriptor(data: bytes) -> int:
    """Where the first picture begins."""
    parts = blocks(data)
    return next(part.picture.offset for part in parts if part.picture)


@pytest.mark.parametrize("name", GIFS)
def test_any_byte_that_describes_a_gif_picture(name):
    original = GIFS[name]
    place = descriptor(original)
    size = 0 if name != "local" else palette_size(original[place + 9])
    wrong = []
    places = [*range(place, place + 10), place + 10 + size]
    for at in places:
        for _, value, data in written_over(original, range(at, at + 1), random.Random(at)):
            result = repaired(FileType.GIF, data)
            if result.outcome is not Outcome.OPENS or frames(result.data) != frames(original):
                wrong.append((at - place, value))
    for number, value in wrong:
        at = place + number + (size if number == 10 else 0)
        damaged = original[:at] + bytes((value,)) + original[at + 1 :]
        # Nothing speaks against such a file: the picture may be interlaced, and in an animation
        # it may lie anywhere.
        assert number == 9 or (name == "animation" and number in range(1, 5))
        assert all(part.healthy for part in blocks(damaged)), (number, value)


@pytest.mark.parametrize("name", ["one", "animation"])
def test_the_number_of_colours_and_the_part_in_front(name):
    original = GIFS[name]
    first = 13 + palette_size(original[10])
    wrong = []
    for at in (10, *range(first, descriptor(original))):
        for place, value, data in written_over(original, range(at, at + 1), random.Random(at)):
            result = repaired(FileType.GIF, data)
            if result.outcome is not Outcome.OPENS or len(frames(result.data)) != len(
                frames(original)
            ):
                wrong.append((place, value))
    assert not wrong


def test_a_gif_picture_that_is_not_on_the_screen():
    original = GIFS["one"]
    place = descriptor(original)
    for number, value in ((1, 90), (3, 1000), (5, 700), (7, 3)):
        data = (
            original[: place + number] + struct.pack("<H", value) + original[place + number + 2 :]
        )
        assert repaired(FileType.GIF, data).data == original, number


@pytest.mark.parametrize("name", ["one", "interlaced"])
def test_bits_without_a_meaning_stay_in_a_healthy_gif(name):
    """Some programs write the number of colours there."""
    original = GIFS[name]
    place = descriptor(original) + 9
    data = original[:place] + bytes((original[place] | 7,)) + original[place + 1 :]
    result = repaired(FileType.GIF, data)
    assert result.outcome is Outcome.OPENS and not result.edits


def test_a_wrong_number_in_a_gif_does_not_hide_other_junk():
    original = GIFS["animation"]
    second = [part.picture.offset for part in blocks(original) if part.picture][1]
    data = original[:second] + b"\x99" + original[second + 1 :]
    at = descriptor(original) + 400
    data = data[:at] + random.Random(4).randbytes(9) + data[at:]
    result = repaired(FileType.GIF, data)
    assert result.outcome is Outcome.OPENS and len(frames(result.data)) == 3


# --- JPEG --------------------------------------------------------------------

JPEGS = {
    "4:4:4": jpeg_photo(320, 240),
    "4:2:0": jpeg_photo(320, 240, 2),
    "4:2:2": jpeg_photo(320, 240, 1),
    "grey": jpeg_photo(320, 240, mode="L"),
}


def segment(data: bytes, marker: int, number: int = 0) -> tuple[int, int]:
    """Where such a segment begins and ends."""
    found = [s for s in segments(data)[0] if s.marker == marker][number]
    return found.begin, found.end


def frame_of(data: bytes):
    return read_frame(segments(data)[0])


def without_quantisers(frame):
    """Which quantiser belongs to which colour does not show in the scan, so it may be wrong."""
    parts = tuple(replace(part, quantiser=0) for part in frame.components)
    return replace(frame, components=parts, quantisers={}, marker=0)


def looks_like(data: bytes, original: bytes) -> bool:
    """A wrong code that the scan does not use changes nothing."""
    try:
        return shown(data) == shown(original)
    except OSError:
        return False


def wrong_jpegs(original: bytes, places) -> list[tuple[int, int]]:
    """Which wrong bytes are not set right, and how."""
    wrong, rng, right = [], random.Random(places[0]), without_quantisers(frame_of(original))
    for place in places:
        old = original[place]
        for value in {old ^ 0x10, 0xFF, rng.choice((0, 1)), rng.randrange(256)} - {old}:
            data = original[:place] + bytes((value,)) + original[place + 1 :]
            found = frame_of(apply_edits(data, written_over_jpeg(data)))
            same = found is not None and without_quantisers(found) == right
            if not (same or looks_like(data, original)):
                wrong.append((place - places[0], value))
    return wrong


@pytest.mark.parametrize("name", JPEGS)
@pytest.mark.parametrize("part", range(3))
def test_any_byte_of_the_frame_of_a_jpeg(name, part):
    original = JPEGS[name]
    begin, end = segment(original, 0xC0)
    size = begin + 5
    # What the only colour is called does not matter, and neither does whether there are 12 bits.
    places = [place for place in range(begin, end) if name != "grey" or place != size + 5]
    right, scan = frame_of(original), len(original) - segments(original)[1]
    first = places[part]
    for number, value in wrong_jpegs(original, places[part::3]):
        place = first + number
        if (number, value) == (4 - part, 12):
            continue
        # Where the picture ends within the last units cannot be known. A few units more or less
        # can as well come from junk.
        assert place in range(size, size + 4), (number, value)
        data = original[:place] + bytes((value,)) + original[place + 1 :]
        found = frame_of(apply_edits(data, written_over_jpeg(data)))
        units = right.across * right.down
        assert abs(found.across * found.down - units) * scan / units < 1100, (number, value)


@pytest.mark.parametrize("name", JPEGS)
def test_any_byte_in_front_of_the_scan_of_a_jpeg(name):
    original = JPEGS[name]
    assert not wrong_jpegs(original, range(*segment(original, 0xDA)))


@pytest.mark.parametrize(("marker", "number"), [(0xDB, 0), (0xDB, 1), (0xC4, 0), (0xC4, 1)])
def test_the_tables_of_a_jpeg(marker, number):
    """Nearly all programs use the ones that the standard suggests for the codes. In the
    quantisers, any number can be meant."""
    original = JPEGS["4:2:0"]
    begin, end = segment(original, marker, number)
    more = range(begin + 5, end, 9) if marker == 0xC4 else ()
    assert not wrong_jpegs(original, [*range(begin, begin + 4), *more])


@pytest.mark.parametrize("name", JPEGS)
def test_a_wrong_size_of_a_jpeg(name):
    original = JPEGS[name]
    begin = segment(original, 0xC0)[0] + 5
    for height, width in ((40, 320), (900, 320), (0, 320), (240, 48), (240, 1200), (240, 640)):
        new = height.to_bytes(2) + width.to_bytes(2)
        data = original[:begin] + new + original[begin + 4 :]
        assert apply_edits(data, written_over_jpeg(data)) == original, (height, width)


@pytest.mark.parametrize("marker", [0xC0, 0xDA, 0xC4, 0xDB])
def test_a_jpeg_with_a_wrong_byte_is_repaired(marker):
    original = JPEGS["4:2:0"]
    place = segment(original, marker)[0] + 1
    data = original[:place] + b"\x37" + original[place + 1 :]
    result = repaired(FileType.JPEG, data)
    assert result.outcome is Outcome.OPENS and result.data == original
    junk = random.Random(3).randbytes(9)
    result = repaired(FileType.JPEG, data[:9000] + junk + data[9000:])
    assert result.outcome is Outcome.OPENS and frame_of(result.data) == frame_of(original)


def test_unusual_jpegs_stay():
    swapped = bytearray(JPEGS["4:2:0"])
    begin = segment(bytes(swapped), 0xC4)[0] + 21  # the first codes of a table, in another order
    swapped[begin : begin + 2] = swapped[begin + 1], swapped[begin]
    cut_off = JPEGS["4:2:0"][:-9000]
    for data in (
        jpeg_photo(320, 240, optimize=True),
        jpeg_photo(320, 240, progressive=True),
        jpeg_photo(321, 243, 2),
        jpeg_photo(320, 240, restart_marker_blocks=20),
        bytes(swapped),
        cut_off,
    ):
        assert written_over_jpeg(data) == ()


def test_junk_in_front_of_the_scan_is_left_to_the_other_search():
    original = JPEGS["4:2:0"]
    begin, end = segment(original, 0xDB)[0], segment(original, 0xDA)[1]
    rng = random.Random(8)
    for _ in range(40):
        place = rng.randrange(begin, end)
        data = original[:place] + rng.randbytes(rng.randint(1, 20)) + original[place:]
        assert written_over_jpeg(data) == ()
