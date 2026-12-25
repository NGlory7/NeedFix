"""What can be seen of a picture that is not whole, for programs that refuse the file."""

import io
import json
import random

import pytest
from bitmaps import bmp
from gifs import Frame, animation, gif, picture
from images import KINDS, jpeg_photo, photo, png, png_of_kind
from PIL import Image

from needfix.cli import main
from needfix.identify import FileType
from needfix.preview import preview

NOISE = random.Random(5).randbytes(40)


def pixels(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGBA")


def broken(data: bytes, share: float = 0.5) -> bytes:
    """With bytes that nobody can bring back, at this share of the file."""
    place = int(len(data) * share)
    return data[:place] + NOISE + data[place + len(NOISE) :]


def equal_rows(shown: Image.Image, original: Image.Image) -> int:
    """How many rows from the top are the same."""
    assert shown.size == original.size
    width = shown.width * 4
    one, two = shown.tobytes(), original.tobytes()
    rows = range(0, len(one), width)
    differs = (n for n, i in enumerate(rows) if one[i : i + width] != two[i : i + width])
    return next(differs, len(rows))


@pytest.mark.parametrize(
    ("file_type", "original"),
    [
        (FileType.PNG, photo(200, 150)),
        (FileType.PNG, photo(60, 400)),
        (FileType.PNG, png(idat_size=500)),
        (FileType.PNG, png_of_kind("sixteen-bit")),
        (FileType.GIF, gif(Frame(picture(200, 150)))),
    ],
)
def test_the_part_in_front_of_the_damage_is_shown(file_type, original):
    data = broken(original)
    with pytest.raises(OSError):
        pixels(data)
    shown = pixels(preview(file_type, data))
    rows = equal_rows(shown, pixels(original))
    assert shown.height * 0.3 < rows < shown.height * 0.7


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_of_png(kind):
    shown = preview(FileType.PNG, broken(png_of_kind(kind)))
    assert shown and pixels(shown).size == pixels(png_of_kind(kind)).size


def test_what_does_not_open_is_transparent():
    data = gif(Frame(picture(200, 150)))
    shown = pixels(preview(FileType.GIF, data[: len(data) // 2]))
    assert shown.getpixel((0, 0))[3] == 255 and shown.getpixel((199, 149))[3] == 0


def test_an_animation_is_shown_by_other_programs_if_its_first_picture_is_right():
    original = animation(3)
    assert preview(FileType.GIF, broken(original, 0.9)) is None
    shown = pixels(preview(FileType.GIF, broken(original, 0.2)))
    assert 0 < equal_rows(shown, pixels(original)) < shown.height


@pytest.mark.parametrize(
    ("file_type", "data"),
    [
        (FileType.PNG, photo()),
        (FileType.GIF, animation(3)),
        (FileType.JPEG, broken(jpeg_photo(160, 120))),
        (FileType.BMP, broken(bmp())),
        (FileType.PNG, b"nothing"),
        (FileType.GIF, b"GIF89a"),
        (FileType.PNG, broken(photo(), 0.0)),
        (FileType.PNG, photo()[:60]),
    ],
)
def test_no_preview(file_type, data):
    """Either the file opens as it is, or there is nothing to see."""
    assert preview(file_type, data) is None


def test_colours_that_are_lost_do_not_stop_it():
    data = png_of_kind("palette").replace(b"PLTE", b"PLTX")
    preview(FileType.PNG, broken(data))  # only without an error


# --- the command -------------------------------------------------------------


def repair(path, *more):
    return main(["repair", str(path), "--budget", "1", "--jobs", "1", *more])


@pytest.mark.parametrize("original", [photo(200, 150), gif(Frame(picture(200, 150)))])
def test_repair_writes_it_next_to_the_result(original, tmp_path, capsys):
    path = tmp_path / "bozuk"
    path.write_bytes(broken(original))
    report = tmp_path / "r.json"
    assert repair(path, "--report", str(report)) == 1
    shown = tmp_path / "bozuk.preview.png"
    assert equal_rows(pixels(shown.read_bytes()), pixels(original)) > 40
    out = capsys.readouterr().out
    assert "Önizleme" in out and "bozuk.preview.png" in out
    assert out.index("Önizleme") < out.index("Çözülemeyen")
    assert json.loads(report.read_text("utf-8"))["preview"] == str(shown)


def test_nothing_was_repaired_but_something_can_be_seen(tmp_path, capsys):
    """Then there is no result, and the folder is not worked on again and again."""
    (tmp_path / "a.gif").write_bytes(broken(gif(Frame(picture(200, 150)))))
    assert repair(tmp_path) == 1
    assert {path.name for path in tmp_path.iterdir()} == {"a.gif", "a.gif.preview.png"}
    capsys.readouterr()
    assert repair(tmp_path) == 0
    assert "daha önce onarılmış" in capsys.readouterr().out


def test_a_whole_result_has_none(tmp_path, capsys):
    path, original = tmp_path / "bozuk", photo(200, 150)
    path.write_bytes(original[:9000] + NOISE[:7] + original[9000:])
    report = tmp_path / "r.json"
    assert repair(path, "--budget", "20", "--report", str(report)) == 0
    assert "Önizleme" not in capsys.readouterr().out
    assert json.loads(report.read_text("utf-8"))["preview"] is None
    assert not (tmp_path / "bozuk.preview.png").exists()


def test_another_file_with_that_name_stays(tmp_path, capsys):
    path, other = tmp_path / "bozuk", tmp_path / "bozuk.preview.png"
    path.write_bytes(broken(photo(200, 150)))
    other.write_bytes(b"something else")
    assert repair(path) == 1
    assert other.read_bytes() == b"something else" and str(other) in capsys.readouterr().out
    assert (tmp_path / "bozuk.fixed.png").exists()  # which does not depend on the preview
    assert repair(path, "--force") == 1 and other.read_bytes().startswith(b"\x89PNG")


def test_the_result_itself_may_have_that_name(tmp_path):
    path, output = tmp_path / "bozuk", tmp_path / "a.preview.png"
    path.write_bytes(broken(photo(200, 150)))
    for more in ((), ("--force",)):
        assert repair(path, "-o", str(output), *more) == 1
        with pytest.raises(OSError):  # it is the result, not the preview
            pixels(output.read_bytes())


def test_a_damaged_file_with_that_name_is_not_replaced(tmp_path):
    path = tmp_path / "a.preview.png"
    data = broken(photo(200, 150))
    path.write_bytes(data)
    assert repair(path, "-o", str(tmp_path / "a.png"), "--force") == 2
    assert path.read_bytes() == data


def test_a_folder(tmp_path, capsys):
    (tmp_path / "a.png").write_bytes(broken(photo(200, 150)))
    assert repair(tmp_path) == 1
    names = {path.name for path in tmp_path.iterdir()}
    assert names == {"a.png", "a.png.fixed.png", "a.png.preview.png"}
    assert "a.png.preview.png" in capsys.readouterr().out
    assert repair(tmp_path, "--force") == 1  # neither result is repaired again
    assert {path.name for path in tmp_path.iterdir()} == names
