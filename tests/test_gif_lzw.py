import io
import random

import pytest
from gifs import HEALTHY, encode, gif, picture
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from needfix.formats.gif import blocks, content
from needfix.formats.gif_lzw import Lzw


def pictures(data):
    return [block.picture for block in blocks(data) if block.picture]


@pytest.mark.parametrize("kind", [kind for kind in HEALTHY if kind != "animation"])
def test_decoder_agrees_with_pillow(kind):
    data = HEALTHY[kind]()
    [part] = pictures(data)
    lzw = Lzw(part.code_size, part.pixels)
    pixels = lzw.feed(content(data, part))
    assert lzw.complete and lzw.ended and not lzw.rest
    image = Image.open(io.BytesIO(data))
    if part.interlaced:
        passes = ((0, 8), (4, 8), (2, 4), (1, 2))
        order = [row for first, step in passes for row in range(first, part.height, step)]
        rows = {row: pixels[i * part.width :][: part.width] for i, row in enumerate(order)}
        pixels = b"".join(rows[row] for row in sorted(rows))
    assert pixels == image.tobytes()


def test_files_of_pillow():
    buffer = io.BytesIO()
    picture(320, 240).save(buffer, "GIF")
    data = buffer.getvalue()
    [part] = pictures(data)
    lzw = Lzw(part.code_size, part.pixels)
    lzw.feed(content(data, part))
    assert lzw.complete and lzw.ended


@given(st.binary(min_size=1, max_size=3000), st.lists(st.integers(0, 3000), max_size=5))
def test_any_pixels_in_any_pieces(pixels, cuts):
    data = encode(pixels, 8)
    lzw = Lzw(8, len(pixels))
    places = [0, *sorted(min(cut, len(data)) for cut in cuts), len(data)]
    found = [lzw.feed(data[a:b]) for a, b in zip(places, places[1:], strict=False)]
    assert b"".join(found) == pixels
    assert lzw.complete and lzw.ended


def test_copy_goes_on_alone():
    pixels = bytes(random.Random(1).choices(range(6), k=9000))
    data = encode(pixels, 3)
    first = Lzw(3, len(pixels))
    begin = first.feed(data[:700])
    second = first.copy()
    second.feed(b"\xff" * 50)
    assert begin + first.feed(data[700:]) == pixels
    assert first.complete and not second.complete


def test_impossible_codes_stop_it():
    data = encode(bytes(range(200)), 8)
    lzw = Lzw(8, 200)
    # Behind the code for a new beginning only a colour is possible.
    pixels = lzw.feed(data[:20] + b"\xff\xff\xff\xff" + data[20:])
    assert lzw.broken and not lzw.complete
    assert pixels == bytes(range(len(pixels))) and len(pixels) < 200
    assert lzw.feed(data) == b""


def test_too_many_pixels_stop_it():
    data = encode(bytes(1000), 2)
    lzw = Lzw(2, 999)
    assert len(lzw.feed(data)) < 1000
    assert lzw.broken


def test_bytes_behind_the_end_are_counted():
    data = encode(bytes(1000), 2)
    lzw = Lzw(2, 1000)
    lzw.feed(data + b"12345")
    lzw.feed(b"678")
    assert lzw.complete and lzw.ended and lzw.rest == 8


def test_dictionary_that_stays_full():
    pixels = bytes(random.Random(2).choices(range(16), k=60_000))
    data = encode(pixels, 4, clear_when_full=False)
    lzw = Lzw(4, len(pixels))
    assert lzw.feed(data) == pixels and lzw.complete


def test_other_block_sizes_have_the_same_content():
    from gifs import Frame

    one, other = (gif(Frame(picture()), block=size) for size in (255, 77))
    assert content(one, *pictures(one)) == content(other, *pictures(other))
