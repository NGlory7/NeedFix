import io
import time
import tracemalloc

import pytest
from gifs import HEALTHY, Frame, gif, picture
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from needfix.cli import main
from needfix.formats import analyze
from needfix.formats.gif import blocks
from needfix.identify import FileType


def labels(data):
    return [region.label for region in analyze(FileType.GIF, data).regions]


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files(kind):
    data = HEALTHY[kind]()
    image = Image.open(io.BytesIO(data))
    image.load()
    structure = analyze(FileType.GIF, data)
    assert structure.healthy and structure.checked
    pictures = [block for block in blocks(data) if block.picture]
    assert len(pictures) == getattr(image, "n_frames", 1)


def test_the_parts_have_names():
    assert labels(HEALTHY["comment"]()) == [
        "header",
        "palette",
        "extension",
        "extension",
        "picture",
        "end",
    ]
    assert labels(HEALTHY["animation"]())[2:6] == ["extension", "control", "picture", "control"]


@pytest.mark.parametrize("kind", HEALTHY)
def test_regions_cover_the_file(kind):
    healthy = HEALTHY[kind]()
    for data in (
        healthy,
        healthy[:-9],
        healthy + bytes(50),
        healthy[:60],
        healthy[:10],
        b"x" + healthy,
        healthy[: len(healthy) // 2] + b"junk" + healthy[len(healthy) // 2 :],
    ):
        regions = analyze(FileType.GIF, data).regions
        assert regions[0].offset == 0
        assert sum(region.length for region in regions) == len(data)
        ends = [region.offset + region.length for region in regions]
        assert ends[:-1] == [region.offset for region in regions[1:]]


def test_junk_in_a_picture_is_seen():
    data = gif(Frame(picture()))
    damaged = data[:3000] + b"some junk" + data[3000:]
    structure = analyze(FileType.GIF, damaged)
    assert not structure.healthy
    assert [region.label for region in structure.regions if not region.healthy] == ["picture"]


def test_the_picture_may_have_one_byte_more():
    data = gif(Frame(picture(20, 20, 4)))
    place = data.rindex(b"\0\x3b")
    longer = data[:place] + b"\x01\0" + data[place:]
    assert analyze(FileType.GIF, longer).healthy
    longer = data[:place] + b"\x05\0\0\0\0\0" + data[place:]
    assert not analyze(FileType.GIF, longer).healthy


def test_missing_end_and_hidden_data():
    data = gif(Frame(picture(50, 40)))
    structure = analyze(FileType.GIF, data[:-1])
    assert not structure.complete and not structure.healthy
    structure = analyze(FileType.GIF, data + b"hidden")
    assert structure.complete and not structure.healthy
    last = structure.regions[-1]
    assert (last.label, last.surplus) == ("trailing", 6)


def test_scan_command(tmp_path, capsys):
    path = tmp_path / "picture.gif"
    path.write_bytes(HEALTHY["photo"]())
    assert main(["scan", str(path)]) == 0
    assert "GIF'te sağlama" in capsys.readouterr().out
    data = path.read_bytes()
    path.write_bytes(data[:3000] + b"some junk" + data[3000:])
    assert main(["scan", str(path)]) == 1
    assert "resim" in capsys.readouterr().out


@settings(max_examples=100)
@given(st.data())
def test_every_damage_ends_quietly(data):
    healthy = HEALTHY[data.draw(st.sampled_from(["animation", "comment", "interlaced"]))]()
    place = data.draw(st.integers(0, len(healthy)))
    gone = data.draw(st.integers(0, 30))
    new = data.draw(st.binary(max_size=30))
    structure = analyze(FileType.GIF, healthy[:place] + new + healthy[place + gone :])
    assert structure.type is FileType.GIF


def hostile(kind):
    start = b"GIF89a\xff\xff\xff\xff\x00\x00\x00"
    descriptor = b"\x2c\0\0\0\0\xff\xff\xff\xff\x00"
    if kind == "size":
        return start + descriptor + b"\x08" + (b"\xff" + bytes(255)) * 4000 + b"\0\x3b"
    if kind == "pictures":
        one = b"\x2c\0\0\0\0\x01\0\x01\0\x00\x02\x02\x44\x01\0"
        return start + one * 10_000 + b"\x3b"
    if kind == "endless":
        return start + descriptor + b"\x08" + b"\x01" * 2_000_000
    # Every code is one pixel longer than the one before.
    return start + b"\x2c\0\0\0\0\x10\x27\x10\x27\x00\x02" + (b"\xfe" + bytes(254)) * 4000


@pytest.mark.parametrize("kind", ["size", "pictures", "endless", "bomb"])
def test_hostile_files(kind):
    data = hostile(kind)
    tracemalloc.start()
    begin = time.monotonic()
    analyze(FileType.GIF, data)
    seconds = time.monotonic() - begin
    most = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert seconds < 20  # tracing makes it several times slower
    assert most < 200_000_000
