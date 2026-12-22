import struct
import zlib
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import SAMPLES, png

from needfix.corrupt import CorruptionOptions, corrupt
from needfix.formats import analyze
from needfix.identify import FileType


def analyze_png(data):
    structure = analyze(FileType.PNG, data)
    assert structure is not None
    return structure


def broken(data):
    return {r.label: r.surplus for r in analyze_png(data).regions if not r.healthy}


def insert_into(data, label, junk):
    """Put junk in the middle of the data of one chunk."""
    region = next(r for r in analyze_png(data).regions if r.label == label)
    at = region.offset + 8 + (region.length - 12) // 2
    return data[:at] + junk + data[at:]


def test_healthy_png():
    structure = analyze_png(png())
    assert structure.type is FileType.PNG and structure.complete
    assert all(r.healthy and r.surplus == 0 for r in structure.regions)
    assert sum(r.length for r in structure.regions) == len(png())
    labels = [r.label for r in structure.regions]
    assert labels[:4] == ["signature", "IHDR", "IDAT #1", "IDAT #2"] and labels[-1] == "IEND"


def test_surplus_is_located_and_counted():
    assert broken(insert_into(png(), "IDAT #2", b"\xc3\x9d\x5a\x11\x7e")) == {"IDAT #2": 5}


def test_damage_in_several_chunks():
    data = insert_into(insert_into(png(), "IDAT #3", b"abcdefg"), "IHDR", b"\x01\x02\x03\x04")
    assert broken(data) == {"IHDR": 4, "IDAT #3": 7}


def test_changed_bytes_have_no_surplus():
    data = bytearray(png())
    data[200] ^= 0xFF
    assert broken(bytes(data)) == {"IDAT #1": 0}


def test_junk_before_and_inside_the_signature():
    assert broken(b"\xc3\x9d\x5a" + png()) == {"signature": 3}
    assert broken(png()[:4] + b"\x11\x12" + png()[4:]) == {"signature": 2}
    assert broken(b"XX" + png()[2:]) == {"signature": None}


def test_data_after_iend_is_reported():
    assert broken(png() + b"gizli mesaj") == {"trailing": 11}


def test_chunk_name_inside_healthy_text_is_not_a_boundary():
    structure = analyze_png(png(extra=[(b"tEXt", b"Comment\x00xxxxIDATyyyyIENDzzzz")]))
    assert all(r.healthy for r in structure.regions)
    assert [r.label for r in structure.regions].count("IEND") == 1


def test_chunk_name_inside_damaged_text_is_not_a_boundary():
    data = png(extra=[(b"tEXt", b"Comment\x00xxxxIDATyyyyyyyyyyyy")])
    at = data.index(b"Comment")
    assert broken(data[:at] + b"\x9d\x9d" + data[at:]) == {"tEXt": 2}


def test_missing_iend_is_incomplete():
    assert not analyze_png(png()[:-12]).complete


def test_file_cut_inside_a_chunk():
    structure = analyze_png(png()[:3000])
    assert not structure.complete
    assert structure.regions[-1].surplus is None and not structure.regions[-1].healthy


@pytest.mark.parametrize("data", [b"", b"x", b"no chunks here " * 50])
def test_nothing_recognisable(data):
    structure = analyze_png(data)
    assert not structure.complete
    assert [r.label for r in structure.regions] == ["signature"]
    assert not structure.regions[0].healthy and structure.regions[0].length == len(data)


@pytest.mark.parametrize("kind", [FileType.JPEG, FileType.GIF, FileType.BMP])
def test_other_types_are_not_supported_yet(kind):
    assert analyze(kind, SAMPLES[kind]()) is None


def assert_covers(data):
    regions = analyze_png(data).regions
    assert sum(r.length for r in regions) == len(data)
    assert regions[0].offset == 0
    assert all(a.offset + a.length == b.offset for a, b in pairwise(regions))


@given(st.integers(0, 10_000))
def test_regions_always_cover_a_damaged_file(seed):
    assert_covers(corrupt(png(), CorruptionOptions(seed=seed, damage_header=True)).data)


@given(st.lists(st.sampled_from([b"IHDR", b"IDAT", b"IEND", b"\0\0\0\0", b"\0\0\0\x04", b"xyz"])))
def test_regions_always_cover_nonsense(parts):
    assert_covers(b"".join(parts))


def change(data, label, position, value):
    """Overwrite bytes at a position inside one region."""
    at = next(r for r in analyze_png(data).regions if r.label == label).offset + position
    return data[:at] + value + data[at + len(value) :]


@pytest.mark.parametrize(
    ("label", "length"),
    [("IHDR", b"\0\0\0\x05"), ("IDAT #2", b"\0\0\x01\0"), ("IDAT #2", b"\0\0\x10\0")],
)
def test_changed_length_is_not_a_surplus(label, length):
    assert broken(change(png(), label, 0, length)) == {label: 0}


@pytest.mark.parametrize("label", ["IHDR", "IDAT #1", "IDAT #3"])
def test_changed_name_is_not_a_surplus(label):
    assert broken(change(png(), label, 6, b"x")) == {label: 0}


def test_changed_name_behind_a_changed_chunk():
    data = change(change(png(), "IDAT #3", 6, b"x"), "IDAT #2", 100, b"changed")
    assert broken(data) == {"IDAT #2": 0, "IDAT #3": 0}


def test_split_name_has_no_made_up_surplus():
    at = next(r for r in analyze_png(png()).regions if r.label == "IDAT #2").offset + 6
    assert broken(png()[:at] + b"\x9d" * 5 + png()[at:]) == {"unknown": None}


def test_header_chunk_in_the_wrong_place_is_not_complete():
    data = png()
    assert not analyze_png(data[:8] + data[33:-12] + data[8:33] + data[-12:]).complete


def test_name_with_control_characters_is_not_a_chunk():
    name = b"\x1b[2J"
    evil = struct.pack(">I", 0) + name + struct.pack(">I", zlib.crc32(name))
    for data in (png()[:-12] + evil, png()[:-12] + evil + b"junk", png()[:33] + evil + png()[33:]):
        assert all("\x1b" not in r.label for r in analyze_png(data).regions)
