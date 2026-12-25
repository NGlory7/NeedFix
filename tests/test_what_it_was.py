"""What a damaged file probably was, even without an extension and without its beginning."""

import random

import pytest
from bitmaps import bmp
from gifs import HEALTHY as HEALTHY_GIF
from gifs import Frame, animation, gif, picture
from images import jpeg_photo, photo, png
from test_extra import archive

from needfix.cli import main
from needfix.identify import FileType, identify

NOISE = random.Random(1).randbytes(6000)


def run(tmp_path, capsys, data, name="bozuk", *command):
    path = tmp_path / name
    path.write_bytes(data)
    code = main([*(command or ("identify",)), str(path)])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("make", [lambda: gif(Frame(picture(300, 220))), lambda: animation(3)])
def test_a_gif_without_its_first_bytes(make, tmp_path, capsys):
    """Its blocks have the same length, one behind the other, and that is enough."""
    original = make()
    data = NOISE[:10] + original[10:]
    found = identify(data)
    assert found.best and found.best.type is FileType.GIF
    code, out = run(tmp_path, capsys, data, "bozuk", "repair", "--jobs", "1")
    assert code == 0 and (tmp_path / "bozuk.fixed.gif").exists()


def test_blocks_in_the_middle_of_another_file_are_no_gif():
    inside = gif(Frame(picture(300, 220)))[20:]
    assert identify(NOISE[:3000] + inside + NOISE[3000:]).best is None


def test_a_few_equal_steps_alone_are_no_gif():
    """In some fonts the same byte comes back every 256 bytes a few times."""
    data = bytearray(b"\0\1\0\0" + NOISE)
    data[900 : 900 + 5 * 256 : 256] = b"\xff" * 5
    assert identify(bytes(data)).best is None
    assert identify(bytes(data) + b"\0\x3b").best.type is FileType.GIF


@pytest.mark.parametrize("name", HEALTHY_GIF)
def test_healthy_gifs_are_still_recognised(name):
    found = identify(HEALTHY_GIF[name]())
    assert found.best and found.best.type is FileType.GIF


def test_only_the_end_of_a_png_is_left(tmp_path, capsys):
    data = photo()[80:]
    found = identify(data)
    assert found.best is None and found.guess and found.guess.type is FileType.PNG
    code, out = run(tmp_path, capsys, data)
    assert code == 3
    assert "PNG" in out and "IEND" in out and "bozuk.png" in out
    # Nothing can be repaired without the size of the picture, and nothing is claimed.
    code, out = run(tmp_path, capsys, data, "bozuk", "repair", "--jobs", "1", "--budget", "5")
    assert code == 3 and [path.name for path in tmp_path.iterdir()] == ["bozuk"]


@pytest.mark.parametrize("marker", [0xDB, 0xE0, 0xE1, 0xEF])
def test_the_first_bytes_of_a_jpeg_come_up_by_chance(marker):
    """In packed data of some megabytes they do so now and then. No picture begins there."""
    data = bytearray(photo()[80:])
    data[5000:5004] = bytes([0xFF, 0xD8, 0xFF, marker])
    found = identify(bytes(data))
    assert found.guess and found.guess.type is FileType.PNG


@pytest.mark.parametrize("skip", [0, 18])
def test_a_whole_jpeg_in_another_file_is_no_guess(skip):
    """With and without the JFIF part, which the tables follow."""
    inside = jpeg_photo(80, 60)
    inside = inside[:2] + inside[2 + skip :]
    assert inside[2:4] == (b"\xff\xdb" if skip else b"\xff\xe0")
    found = identify(NOISE[:3000] + inside + NOISE[3000:])
    assert found.best is None and found.guess is None


def test_only_the_tables_of_a_jpeg_are_left():
    found = identify(NOISE[:3000] + jpeg_photo(320, 240)[20:])
    assert found.best is None and found.guess and found.guess.type is FileType.JPEG


def test_tables_far_away_from_each_other_are_no_jpeg():
    """In a JPEG file they stand right in front of the picture data; in a large font anywhere."""
    data = bytearray(random.Random(2).randbytes(60_000))
    for place, table in (
        (2000, b"\xff\xc4\0\x1f\0"),
        (30_000, b"\xff\xda\0\x0c\x03"),
        (50_000, b"\xff\xdb\0\x43"),
    ):
        data[place : place + len(table)] = table
    assert identify(bytes(data)).guess is None


def test_a_guess_is_repaired_if_it_opens(tmp_path, capsys):
    """The type is not certain at first, but the checksums prove it."""
    original = photo()
    place = original.index(b"IDAT") - 4
    data = original[:8] + bytes(range(100, 132)) * 20 + original[8:place] + original[place:]
    data = NOISE[:8] + data[8:]
    assert identify(data).best is None and identify(data).guess.type is FileType.PNG
    code, out = run(tmp_path, capsys, data, "bozuk", "repair", "--jobs", "1")
    assert code == 0 and "DOĞRULANDI" in out
    assert (tmp_path / "bozuk.fixed.png").read_bytes() == original


@pytest.mark.parametrize(
    ("data", "words"),
    [
        (archive(), "ZIP"),
        (b"%PDF-1.7\n" + NOISE, "PDF"),
        (b"Rar!\x1a\x07\x01\0" + NOISE, "RAR"),
        (b"Merhaba, bu bir not.\n" * 9, "düz metin"),
    ],
)
def test_other_files_are_named(data, words, tmp_path, capsys):
    code, out = run(tmp_path, capsys, data)
    assert code == 3 and words in out and "JPEG" not in out


def test_nothing_is_claimed_about_noise(tmp_path, capsys):
    code, out = run(tmp_path, capsys, NOISE)
    assert code == 3 and "Önerilen" not in out and "%" not in out
    found = identify(NOISE)
    assert found.best is None and found.guess is None and found.other is None


@pytest.mark.parametrize(
    ("data", "name", "suggested"),
    [
        (png(), "bozuk", "bozuk.png"),
        (png(), "resim.jpg", "resim.png"),
        (png(), "resim.png", None),
        (jpeg_photo(80, 60), "a.jpeg", None),
        (jpeg_photo(80, 60), "a.b", "a.b.jpg"),
        (bmp(), "x.dat", "x.dat.bmp"),
    ],
)
def test_a_name_is_suggested(data, name, suggested, tmp_path, capsys):
    code, out = run(tmp_path, capsys, data, name)
    assert code == 0 and ("Önerilen ad" in out) is (suggested is not None)
    if suggested:
        assert out.rstrip().endswith(suggested)


def test_how_sure_it_is(tmp_path, capsys):
    _, sure = run(tmp_path, capsys, png())
    _, less = run(tmp_path, capsys, NOISE[:8] + png()[8:])
    assert "çok güçlü" in sure and "çok güçlü" not in less
    for data in (jpeg_photo(80, 60), gif(Frame(picture())), bmp()):
        assert "çok güçlü" in run(tmp_path, capsys, data)[1]
