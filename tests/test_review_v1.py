"""What an independent review found before version 1.0.0.

Healthy files that are unusual have to stay as they are, a repair must not take longer than it
may, and one that worked before must not get worse.
"""

import random
import struct
import time

import pytest
from bitmaps import bmp, field
from gifs import Frame, animation, gif, picture
from images import jpeg_photo, photo
from PIL import Image
from test_bmp_repair import photo as bmp_photo

from needfix.cli import main
from needfix.edits import apply_edits
from needfix.formats import Outcome, bmp_repair, jpeg_header, repair
from needfix.formats.jpeg import segments, tables_in, write_segment
from needfix.identify import FileType, identify
from needfix.preview import preview


def repaired(file_type, data, seconds=20.0):
    return repair(file_type, data, time.monotonic() + seconds, 1)


def with_junk(data, *pieces):
    """Each piece is a place in the healthy file and a length."""
    rng = random.Random(len(data))
    for place, length in sorted(pieces, reverse=True):
        data = data[:place] + rng.randbytes(length) + data[place:]
    return data


# --- JPEG files that only look unusual ---------------------------------------


def _codes(table):
    """The bits for every symbol of a table."""
    code, found, symbols = 0, {}, iter(table.symbols)
    for length, count in enumerate(table.counts, 1):
        for _ in range(count):
            found[next(symbols)] = f"{code:0{length}b}"
            code += 1
        code <<= 1
    return found


def grey_blocks(numbers, *, across=20, down=15):
    """A baseline JPEG whose blocks have one colour each. For every component, `numbers` gives
    the tables of the quantiser and of the codes."""
    usual = [s for s in segments(jpeg_photo(80, 60))[0] if s.marker in (0xDB, 0xC4)]
    tables = {}
    for part in usual:
        if part.marker == 0xC4:
            tables |= tables_in(part.content)
    codes = {number: _codes(table) for number, table in tables.items()}
    bits, before = [], [0] * len(numbers)
    for unit in range(across * down):
        for index, (_, number) in enumerate(numbers):
            value = 5 * (unit % across) - 3 * (unit // across) + 7 * index
            step, before[index] = value - before[index], value
            size = abs(step).bit_length()
            bits.append(codes[number][size])
            if size:
                bits.append(f"{step if step > 0 else step + (1 << size) - 1:0{size}b}")
            bits.append(codes[16 + number][0])  # nothing but the colour of the block
    packed = "".join(bits)
    packed += "1" * (-len(packed) % 8)
    scan = int(packed, 2).to_bytes(len(packed) // 8).replace(b"\xff", b"\xff\0")
    count = len(numbers)
    frame = b"\x08" + struct.pack(">HHB", 8 * down, 8 * across, count)
    frame += b"".join(bytes((i + 1, 0x11, q)) for i, (q, _) in enumerate(numbers))
    start = bytes((count, *(b for i, (_, t) in enumerate(numbers) for b in (i + 1, 17 * t))))
    data = b"\xff\xd8" + b"".join(write_segment(s.marker, s.content) for s in usual)
    data += write_segment(0xC0, frame) + write_segment(0xDA, start + b"\0\x3f\0")
    return data + scan + b"\xff\xd9"


def edited(data, marker, place, value):
    """With one byte of the content of such a segment changed."""
    begin = next(s.begin for s in segments(data)[0] if s.marker == marker) + 4 + place
    return data[:begin] + bytes((value,)) + data[begin + 1 :]


UNUSUAL_JPEGS = {
    "CMYK as Photoshop writes it": grey_blocks([(0, 0), (1, 1), (1, 1), (0, 0)]),
    "one colour with other codes": grey_blocks([(0, 0), (1, 1), (1, 0)]),
    "one colour with another quantiser": edited(jpeg_photo(160, 120), 0xC0, 14, 0),
    "a quantiser next to a usual one": edited(jpeg_photo(160, 120), 0xDB, 30, 77),
    "12 bits": edited(jpeg_photo(160, 120), 0xC0, 0, 12),
}


@pytest.mark.parametrize("name", UNUSUAL_JPEGS)
def test_unusual_jpegs_are_not_made_usual(name):
    data = UNUSUAL_JPEGS[name]
    if name != "12 bits":  # which this program cannot read
        assert repaired(FileType.JPEG, data).outcome is Outcome.OPENS
    assert repaired(FileType.JPEG, data).edits == ()


def test_thousands_of_segments_do_not_take_minutes():
    data = jpeg_photo(160, 120)
    data = data[:2] + b"\xff\xfe\0\2" * 20_000 + data[2:]
    begin = time.monotonic()
    result = repaired(FileType.JPEG, data, 2)
    assert time.monotonic() - begin < 8
    assert result.edits == ()


@pytest.mark.parametrize("seed", range(6))
def test_long_junk_in_a_scan_does_not_change_the_size(seed):
    """It adds whole rows now and then."""
    original = jpeg_photo(64, 48)
    frame = next(s.content for s in segments(original)[0] if s.marker == 0xC0)
    begin = segments(original)[1]
    rng = random.Random(seed)
    for _ in range(12):
        place = rng.randrange(begin, len(original) - 2)
        data = original[:place] + rng.randbytes(rng.randint(100, 400)) + original[place:]
        found, _ = segments(repaired(FileType.JPEG, data, 0.5).data)
        assert next(s.content for s in found if s.marker == 0xC0) == frame


def test_junk_at_the_end_of_the_header_is_deleted():
    """Two bytes of it look like two wrong numbers, but then two of the scan are too many."""
    original = jpeg_photo(160, 120, mode="L")
    begin = segments(original)[1]
    for place in range(begin - 9, begin):
        for length in (1, 2, 3):
            data = with_junk(original, (place, length))
            edits = jpeg_header.repair_header(data, time.monotonic() + 20).edits
            assert apply_edits(data, edits) == original, (place - begin, length)


# --- GIF ---------------------------------------------------------------------


def test_animations_may_move_and_have_pictures_of_any_size():
    full = picture(120, 90)
    slide = gif(Frame(full), Frame(full, left=60), Frame(full, left=30, top=20))
    larger = gif(Frame(picture(60, 45)), Frame(full))
    for data in (slide, larger):
        result = repaired(FileType.GIF, data)
        assert result.outcome is Outcome.OPENS and result.edits == ()


@pytest.mark.parametrize("period", [2, 8])
def test_stripes_are_not_taken_for_interlaced_rows(period):
    image = Image.new("P", (120, 90))
    image.putpalette([value for value in range(256) for _ in range(3)])
    image.putdata([255 // (period - 1) * (y % period) for y in range(90) for _ in range(120)])
    data = gif(Frame(image))
    flags = data.index(b"\x2c\0\0\0\0") + 9
    data = data[:flags] + b"\x07" + data[flags + 1 :]
    result = repaired(FileType.GIF, data)
    assert result.outcome is Outcome.OPENS and result.edits == ()


# --- the preview -------------------------------------------------------------


def test_the_preview_does_not_look_at_a_thousand_pictures():
    size = (9999).to_bytes(2, "little")
    one = b"\x21\xf9\x04\x04\x0a\0\0\0\x2c\0\0\0\0\1\0\1\0\0\x02\x02\x44\x01\0"
    broken = one[:13] + b"\x1e\0\x1e\0" + one[17:]
    data = b"GIF89a" + 2 * size + b"\x80\0\0" + bytes(3) + b"\xff" * 3 + one * 1000 + broken + b";"
    begin = time.monotonic()
    preview(FileType.GIF, data)
    assert time.monotonic() - begin < 5


def test_a_preview_of_another_file_does_not_stop_the_repair(tmp_path, capsys):
    """`a.gif` and `a.bmp` would have the same one."""
    path, other = tmp_path / "a.bmp", tmp_path / "a.preview.png"
    other.write_bytes(b"of another file")
    healthy = bmp_photo("RGB", 120, 90)
    path.write_bytes(with_junk(healthy, (4000, 9)))
    assert main(["repair", str(path)]) == 0
    assert (tmp_path / "a.fixed.bmp").exists() and other.read_bytes() == b"of another file"
    path.write_bytes(healthy[:9000])
    assert main(["repair", str(path), "-o", str(tmp_path / "b.bmp")]) == 1
    capsys.readouterr()
    (tmp_path / "a.fixed.bmp").unlink()
    assert main(["repair", str(path)]) == 1
    assert "zaten var" in capsys.readouterr().out and other.read_bytes() == b"of another file"
    assert main(["repair", str(path), "--force"]) == 1
    assert other.read_bytes().startswith(b"\x89PNG")


# --- BMP ---------------------------------------------------------------------


def test_junk_in_the_header_and_in_the_pixels():
    """One long deletion in the header would explain all of it, too. The right one is shorter."""
    wrong = []
    for seed in range(120):
        rng = random.Random(seed)
        original = bmp_photo(("RGB", "L")[seed % 2], 97, 75)
        start = int.from_bytes(original[10:14], "little")
        # Behind the number of colours, junk in the header cannot be told from other pixels.
        header = rng.randrange(14, 50), rng.randint(1, 30)
        data = with_junk(original, header, (rng.randrange(start + 900, len(original)), 22))
        fix = bmp_repair.repair_header(data, time.monotonic() + 20)
        if fix.start != start + header[1]:  # where the pixels begin in the damaged file
            wrong.append((seed, *header))
    assert len(wrong) <= 3, wrong


@pytest.mark.parametrize("share", [0.3, 0.49, 0.6])
def test_a_bmp_that_lost_its_end_keeps_its_healthy_header(share):
    original = bmp_photo("RGB", 320, 240)
    data = original[: int(len(original) * share)]
    result = repaired(FileType.BMP, data)
    assert result.outcome is Outcome.PARTIAL and result.data == data
    assert [place.label for place in result.unsolved] == ["pixels"]
    assert preview(FileType.BMP, data)


def test_a_colour_profile_is_no_row():
    data = bmp()
    stride = (len(data) - 54) // 40
    long = data[:14] + struct.pack("<I", 124) + data[18:54] + bytes(84) + data[54:]
    long = field(field(long, 10, 14 + 124), 34, 0) + bytes(3 * stride)
    long = field(field(field(long, 2, len(long)), 126, len(data) + 70), 130, 3 * stride)
    result = repaired(FileType.BMP, long)
    assert result.outcome is Outcome.OPENS and result.edits == ()


def test_a_header_of_another_system_stays():
    data = bmp("P")
    old = data[:14] + struct.pack("<I", 64) + data[18:54] + bytes(24) + data[54:]
    old = field(field(old, 10, len(old) - len(data) + 1078), 2, len(old))
    assert identify(old).best.type is FileType.BMP
    result = repaired(FileType.BMP, old)
    assert result.data == old


# --- all of them -------------------------------------------------------------


@pytest.mark.parametrize(
    ("file_type", "original"),
    [
        (FileType.PNG, photo(160, 120)),
        (FileType.JPEG, jpeg_photo(160, 120)),
        (FileType.GIF, animation(3)),
        (FileType.BMP, bmp_photo("P", 160, 120)),
    ],
)
def test_the_edits_give_exactly_the_output(file_type, original):
    """Whatever is combined, their places count from the damaged file."""
    for seed in range(25):
        rng = random.Random(seed)
        data = bytearray(original)
        for _ in range(rng.randint(1, 3)):
            data[rng.randrange(2, min(700, len(data)))] = rng.randrange(256)
        places = [
            (rng.randrange(8, len(data)), rng.randint(1, 20)) for _ in range(rng.randint(0, 2))
        ]
        damaged = with_junk(bytes(data), *places)
        result = repaired(file_type, damaged, 0.6)
        assert apply_edits(damaged, result.edits) == result.data
