import io
import random
import struct
import time
import tracemalloc

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from images import jpeg, jpeg_photo
from PIL import Image
from test_jpeg_scan import junk_in_scan

from needfix.bench import right_share
from needfix.cli import main
from needfix.edits import apply_edits
from needfix.errors import NeedFixError
from needfix.formats import Outcome
from needfix.formats.jpeg import Table, segments, write_segment
from needfix.formats.jpeg_repair import _scan_of, rate, repair


def repaired(data, seconds=120, jobs=2):
    result = repair(data, time.monotonic() + seconds, jobs)
    assert apply_edits(data, result.edits) == result.data
    return result


@pytest.mark.parametrize("subsampling", [0, 2])
@pytest.mark.parametrize("quality", [60, 92])
def test_healthy_files_are_not_changed(subsampling, quality):
    data = jpeg_photo(240, 160, subsampling, quality=quality)
    result = repaired(data)
    assert result.outcome is Outcome.OPENS and result.checked
    assert result.edits == () and result.unsolved == () and result.data == data


@pytest.mark.parametrize(("count", "seed"), [(1, 1), (1, 2), (3, 3), (3, 4)])
def test_scattered_junk_is_removed(count, seed):
    original = jpeg_photo(400, 300, 2 * (seed % 2))
    damaged = junk_in_scan(original, count, seed)
    result = repaired(damaged)
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.95
    assert {edit.reason for edit in result.edits} <= {"junk", "stuffing"}


def test_result_does_not_depend_on_jobs():
    damaged = junk_in_scan(jpeg_photo(160, 200), 1, 5)
    one, more = repaired(damaged, 60, 1), repaired(damaged, 60, 3)
    assert one.data == more.data and one.edits == more.edits


def test_shifted_picture_is_only_partial():
    original = jpeg_photo()
    assert rate(original) is Outcome.OPENS
    start = segments(original)[1]
    shifted = original[: start + 5000] + original[start + 4000 :]
    assert rate(shifted) is Outcome.PARTIAL
    assert rate(original[:start]) is Outcome.FAILED
    assert rate(b"nothing") is Outcome.FAILED


@settings(max_examples=40)
@given(st.integers(0, 10**9))
def test_jpeg_is_never_verified(seed):
    rng = random.Random(seed)
    data = bytearray(jpeg(48, 40))
    for _ in range(rng.randrange(5)):
        place = rng.randrange(len(data))
        if rng.random() < 0.5:
            data[place:place] = rng.randbytes(rng.randrange(1, 20))
        else:
            data[place] = rng.randrange(256)
    result = repaired(bytes(data), 0.3, 1)
    assert result.outcome is not Outcome.VERIFIED


def test_junk_between_ff_and_00():
    original = jpeg_photo(400, 300)
    start = segments(original)[1]
    place = original.index(b"\xff\x00", start + 5000) + 1
    damaged = original[:place] + b"\x51\x07\x3c\xa8\x11" + original[place:]
    result = repaired(damaged)
    assert result.data.count(b"\xff\x00", start) >= original.count(b"\xff\x00", start) - 1
    assert right_share(original, result.data) > 0.95


def test_trailing_data_is_reported():
    data = jpeg_photo(160, 120)
    result = repaired(data + b"PK\x03\x04 hidden")
    assert result.data == data and result.outcome is Outcome.OPENS
    (edit,) = result.edits
    assert (edit.reason, edit.offset, edit.length) == ("trailing", len(data), 11)


def test_missing_end_is_added():
    data = jpeg_photo(160, 120)
    result = repaired(data[:-2])
    assert result.data == data and [edit.reason for edit in result.edits] == ["eoi"]


def test_progressive_scan_is_left_alone_and_said(tmp_path, capsys):
    data = jpeg_photo(progressive=True)
    result = repaired(data)
    assert result.edits == () and not result.checked
    path = tmp_path / "a"
    path.write_bytes(data)
    main(["repair", str(path)])
    assert "denetlenemiyor" in capsys.readouterr().out


def hostile(kind):
    data = jpeg_photo(64, 48)
    start = segments(data)[1]
    size = data.index(b"\xff\xc0") + 5
    if kind == "too-large":
        return data[:size] + struct.pack(">HH", 65535, 65535) + data[size + 4 :]
    if kind == "endless":
        large = data[:size] + struct.pack(">HH", 9000, 9000) + data[size + 4 : start]
        return large + random.Random(1).randbytes(4_000_000).replace(b"\xff", b"\xfe") + b"\xff\xd9"
    if kind == "zeros":
        return data[:start] + bytes(6_000_000) + b"\xff\xd9"
    return data[:2] + write_segment(0xC4, b"\0" * 17) * 50_000 + data[2:]


@pytest.mark.parametrize("kind", ["endless", "zeros", "tables"])
def test_hostile_files_respect_the_time_limit(kind):
    data = hostile(kind)
    begin = time.monotonic()
    repaired(data, 3, 2)
    assert time.monotonic() - begin < 20


def test_too_large_pictures_are_refused():
    with pytest.raises(NeedFixError):
        repair(hostile("too-large"), time.monotonic() + 1)


def test_command_writes_a_jpg(tmp_path, capsys):
    original = jpeg_photo(400, 300)
    path = tmp_path / "bozuk"
    path.write_bytes(junk_in_scan(original, 1, 1))
    assert main(["repair", str(path), "--jobs", "2"]) == 0
    assert "AÇILIYOR" in capsys.readouterr().out
    assert right_share(original, (tmp_path / "bozuk.fixed.jpg").read_bytes()) > 0.95


def test_healthy_file_is_said_to_be_unproven(tmp_path, capsys):
    path = tmp_path / "a"
    path.write_bytes(jpeg_photo(160, 120))
    assert main(["repair", str(path), "--jobs", "2"]) == 0
    assert "kanıtlanamaz" in capsys.readouterr().out
    assert [file.name for file in tmp_path.iterdir()] == ["a"]


def test_only_a_damaged_header_makes_a_healthy_looking_scan_suspicious():
    """The shifts of several pieces may add up to nothing. Then only colours tell of them."""
    original = jpeg_photo(480, 360)
    start = segments(original)[1]
    for seed in range(400):
        rng = random.Random(seed)
        damaged = original
        for place in (19000, 15000, 11000, 7000, 3000):
            damaged = damaged[: start + place] + rng.randbytes(6) + damaged[start + place :]
        if rate(damaged) is Outcome.OPENS and right_share(original, damaged) < 0.6:
            break
    else:
        raise AssertionError("no such damage")
    result = repaired(b"\xff\xd9" + damaged[2:])
    assert right_share(original, result.data) > 0.9


def test_tables_that_no_decoder_accepts():
    """A code of ones only is forbidden, and so are differences of more than 15 bits."""
    counts = bytes([2]) + bytes(15)
    assert not Table(counts, b"\x00\x01").valid
    assert Table(bytes([1, 1]) + bytes(14), b"\x00\x01").valid


def test_damage_near_the_end_of_a_scan_that_is_too_long():
    """With many units too many, the last ones are behind the end of the picture."""
    original = jpeg_photo(90, 60, 2)
    start = segments(original)[1]
    end = len(original) - 60
    middle = original[start:end]
    damaged = original[:start] + middle + middle[::-1] + middle + original[end:]
    assert repaired(damaged, 3, 1).outcome is not Outcome.VERIFIED


def test_small_file_that_claims_to_be_huge_needs_little_memory():
    """With restart markers, all missing parts of a picture are known. They are not stored."""
    data = jpeg_photo(64, 48, restart_marker_blocks=2)
    size = data.index(b"\xff\xc0") + 5
    data = data[:size] + struct.pack(">HH", 9000, 9000) + data[size + 4 :]
    tracemalloc.start()
    view = _scan_of(data).read(data)[1]
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 20_000_000 and not view.healthy and view.surplus < -1_000_000
    begin = time.monotonic()
    assert repaired(data, 3, 1).outcome is Outcome.PARTIAL
    assert time.monotonic() - begin < 15


@pytest.mark.parametrize("size", [(65500, 16), (65500, 160), (30000, 200)])
def test_very_wide_pictures(size):
    """A picture of the size of a JPEG file cannot hold many such rows below each other."""
    buffer = io.BytesIO()
    Image.effect_noise(size, 30).save(buffer, "JPEG", quality=60)
    data = buffer.getvalue()
    begin = time.monotonic()
    result = repaired(junk_in_scan(data, 3, 2), 6, 2)
    assert time.monotonic() - begin < 30
    assert result.outcome is not Outcome.VERIFIED
