import io
import random
import time
import zipfile

import pytest
from bitmaps import HEALTHY as HEALTHY_BMP
from bitmaps import bmp
from gifs import Frame, gif, picture
from images import jpeg_photo, png

from needfix.edits import Edit, Evidence
from needfix.extra import find_extra
from needfix.formats import Outcome, repair
from needfix.identify import FileType

PICTURES = {
    FileType.PNG: png,
    FileType.JPEG: lambda: jpeg_photo(240, 160),
    FileType.GIF: lambda: gif(Frame(picture())),
    FileType.BMP: bmp,
}


def archive():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as file:
        file.writestr(zipfile.ZipInfo("flag.txt"), "NEEDFIX{arkada}" * 5)  # no time in it
    return buffer.getvalue()


def extra_of(kind, data):
    result = repair(kind, data, time.monotonic() + 20, 1)
    return find_extra(data, result.edits)


@pytest.mark.parametrize("kind", PICTURES)
def test_archive_behind_every_type_of_picture(kind):
    healthy = PICTURES[kind]()
    hidden = archive()
    extra = extra_of(kind, healthy + hidden)
    assert (extra.offset, extra.data, extra.suffix) == (len(healthy), hidden, "zip")
    with zipfile.ZipFile(io.BytesIO(extra.data)) as file:
        assert file.read("flag.txt").startswith(b"NEEDFIX")


@pytest.mark.parametrize("kind", HEALTHY_BMP)
def test_no_doubt_about_an_archive_behind_a_bmp(kind):
    """Its bytes could be rows of pixels as well, but not if they begin like an archive."""
    healthy = HEALTHY_BMP[kind]()
    result = repair(FileType.BMP, healthy + archive(), time.monotonic() + 20, 1)
    assert result.outcome is Outcome.OPENS
    assert find_extra(healthy + archive(), result.edits).data == archive()


@pytest.mark.parametrize("kind", PICTURES)
def test_nothing_behind_a_healthy_picture(kind):
    assert extra_of(kind, PICTURES[kind]()) is None


@pytest.mark.parametrize(
    ("content", "suffix"),
    [
        (b"Rar!\x1a\x07\x01\0" + bytes(9), "rar"),
        (b"7z\xbc\xaf\x27\x1c" + bytes(9), "7z"),
        (b"%PDF-1.7\n%\xe2\xe3", "pdf"),
        (b"\x1f\x8b\x08\0", "gz"),
        (b"flag{arkada}\n", "txt"),
        ("şifre: çiçek".encode(), "txt"),
        (random.Random(1).randbytes(65), "bin"),
        (random.Random(1).randbytes(64), None),
        (b"AAAAAAAAAAAAAAAA", None),
        (b"abc", None),
        (bytes(20), None),
    ],
)
def test_types_of_hidden_data(content, suffix):
    data = b"picture" + content
    edits = [
        Edit.delete(2, 1, "junk", Evidence.PROBABLE),
        Edit.delete(7, len(content), "trailing", Evidence.PROBABLE),
    ]
    extra = find_extra(data, edits)
    assert (extra and extra.suffix) == suffix
    assert extra is None or (extra.offset, extra.data) == (7, content)


def test_only_what_is_really_at_the_end():
    data = b"picture" + archive() + b"more"
    assert find_extra(data, [Edit.delete(7, 20, "trailing", Evidence.PROBABLE)]) is None
    assert find_extra(data, [Edit.delete(7, len(data) - 7, "junk", Evidence.PROBABLE)]) is None
