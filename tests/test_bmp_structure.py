import io

import pytest
from bitmaps import HEALTHY, bmp, field
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from needfix.cli import main
from needfix.formats import analyze
from needfix.formats.bmp import read_info
from needfix.identify import FileType


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files(kind):
    data = HEALTHY[kind]()
    if kind != "padding that nobody counts":
        assert Image.open(io.BytesIO(data)).size
    structure = analyze(FileType.BMP, data)
    assert structure.healthy and structure.checked
    info = read_info(data)
    assert info.start + info.size + info.extra <= len(data)
    assert info.stride % 4 == 0 and info.top_down is (kind == "top down")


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
    ):
        regions = analyze(FileType.BMP, data).regions
        assert regions[0].offset == 0
        assert sum(region.length for region in regions) == len(data)
        ends = [region.offset + region.length for region in regions]
        assert ends[:-1] == [region.offset for region in regions[1:]]


def test_surplus_is_told():
    data = bmp()
    damaged = data[:3000] + b"some junk" + data[3000:]
    structure = analyze(FileType.BMP, damaged)
    assert not structure.healthy and structure.complete
    assert [(r.label, r.surplus) for r in structure.regions if not r.healthy] == [("pixels", 9)]


def test_cut_file_is_not_complete():
    structure = analyze(FileType.BMP, bmp()[:-50])
    assert not structure.complete and not structure.healthy


def test_compressed_files_are_only_recognised():
    data = field(bmp("P"), 30, 1)
    structure = analyze(FileType.BMP, data)
    assert not structure.checked and not read_info(data).readable


@pytest.mark.parametrize("offset", [0, 1, 10, 12, 14, 18, 21, 25, 26, 28, 33])
def test_damaged_fields(offset):
    for mode in ("RGB", "P"):
        data = bytearray(bmp(mode))
        data[offset] ^= 0x55
        structure = analyze(FileType.BMP, bytes(data))
        assert not (structure.healthy and structure.checked)


@settings(max_examples=300)
@given(st.integers(0, 60), st.binary(max_size=6), st.integers(0, 80))
def test_every_damaged_header_ends_quietly(offset, new, cut):
    data = bmp("P", 9, 5)
    damaged = data[:offset] + new + data[offset + len(new) :]
    for file in (damaged, damaged[:cut], damaged[cut:]):
        assert sum(region.length for region in analyze(FileType.BMP, file).regions) == len(file)


def test_scan_command(tmp_path, capsys):
    path = tmp_path / "a"
    path.write_bytes(bmp())
    assert main(["scan", str(path)]) == 0
    text = capsys.readouterr().out
    assert "BMP" in text and "BMP'de" in text and "JPEG" not in text
    path.write_bytes(bmp()[:4000] + b"junk!" + bmp()[4000:])
    assert main(["scan", str(path)]) == 1
    text = capsys.readouterr().out
    assert "resim" in text and "5 fazla bayt" in text
    path.write_bytes(field(bmp("P"), 30, 1))
    assert main(["scan", str(path)]) == 1
    assert "BMP'nin" in capsys.readouterr().out
