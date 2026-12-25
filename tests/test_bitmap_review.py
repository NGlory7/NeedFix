"""What an independent review of the repair of GIF and BMP files has found."""

import io
import random
import time

import pytest
from gifs import LOOP, Frame, animation, chain, gif, picture
from images import _shapes
from PIL import Image, ImageDraw, ImageSequence

from needfix.bench import right_share
from needfix.edits import apply_edits
from needfix.formats import Outcome, analyze, repair
from needfix.formats.bmp import read_info
from needfix.formats.gif import blocks
from needfix.identify import FileType

GIF, BMP = FileType.GIF, FileType.BMP


def repaired(kind, data, seconds=20):
    result = repair(kind, data, time.monotonic() + seconds)
    assert apply_edits(data, result.edits) == result.data
    return result


def pictures(data):
    return [block.picture for block in blocks(data) if block.picture]


def frames(data):
    with Image.open(io.BytesIO(data)) as image:
        return [frame.convert("RGB").tobytes() for frame in ImageSequence.Iterator(image)]


def insert(data, place, junk):
    return data[:place] + junk + data[place:]


def small(width, height, seed=3):
    return picture(width, height, 64, seed)


def canvas(data, width, height):
    return data[:6] + width.to_bytes(2, "little") + height.to_bytes(2, "little") + data[10:]


def bmp_of(image, mode="RGB"):
    buffer = io.BytesIO()
    image.convert(mode).save(buffer, "BMP")
    return buffer.getvalue()


# Hidden data behind a healthy BMP.


@pytest.mark.parametrize("mode", ["L", "RGB"])
@pytest.mark.parametrize("size", [32, 64, 128])
def test_hidden_data_of_any_length_stays_behind_the_picture(mode, size):
    for seed in range(40):
        rng = random.Random(seed)
        width, height = rng.randint(size * 3 // 4, size), rng.randint(size // 2, size)
        original = bmp_of(_shapes(width, height), mode)
        length = rng.randint(65, 2048)
        hidden = rng.choice(
            (rng.randbytes(length), (b"the flag is hidden here, well done. " * 60)[:length])
        )
        result = repaired(BMP, original + hidden)
        assert result.data == original, seed


def test_hidden_text_is_not_a_part_of_the_picture():
    original = bmp_of(_shapes(119, 124))
    result = repaired(BMP, original + (b"the flag is hidden here, well done. " * 60)[:1049])
    assert result.data == original


def test_a_piece_never_begins_behind_the_last_pixel():
    for seed in range(300):
        rng = random.Random(seed)
        original = bmp_of(
            _shapes(rng.randint(8, 70), rng.randint(8, 40)), rng.choice(("RGBA", "RGB", "L"))
        )
        length = rng.randint(100, 700)
        hidden = rng.randbytes(length)
        if rng.random() < 0.5:
            hidden = (rng.randbytes(rng.randint(2, 40)) * length)[:length]
        assert repaired(BMP, original + hidden).data == original, seed


# Drawn pictures and long pieces in a BMP.


def window(rng, width=320, height=200):
    """A window with text, as it looks on a screen."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 14), fill=(20, 60, 160))
    for y in range(20, height - 12, 14):
        words = ("".join(rng.choices("abcdefghijklmno", k=rng.randrange(2, 9))) for _ in range(8))
        draw.text((6, y), " ".join(words), fill="black")
    box = (width // 2, height // 2, width * 3 // 4, height * 3 // 4)
    draw.rectangle(box, outline=(200, 0, 0), fill=(240, 240, 200))
    return image


@pytest.mark.parametrize("mode", ["L", "RGB"])
def test_one_piece_in_a_window_with_text(mode):
    good = wrong = 0
    for seed in range(10):
        rng = random.Random(seed)
        original = bmp_of(window(rng), mode)
        place = rng.randrange(read_info(original).start, len(original))
        damaged = insert(original, place, rng.randbytes(rng.randrange(4, 21)))
        result = repaired(BMP, damaged)
        right = right_share(original, result.data) > 0.95
        good += right
        wrong += not right and result.outcome is Outcome.OPENS
    # In a plain area, a few bytes more or less do not show.
    assert good >= 5 and wrong <= 2


def test_bytes_that_nothing_explains_are_no_success():
    original = bmp_of(_shapes(300, 200))
    rng = random.Random(1)
    for pieces in ([(45_100, 70), (108_500, 80)], [(45_100, 3000)]):
        damaged = original
        for place, length in reversed(pieces):
            damaged = insert(damaged, place, rng.randbytes(length))
        result = repaired(BMP, damaged)
        right = right_share(original, result.data) > 0.95
        assert right or (result.outcome is Outcome.PARTIAL and result.unsolved)


# Healthy GIF files.


def healthy_gifs():
    whole = Frame(small(200, 150))
    parts = Frame(small(60, 40, 1), left=30, top=20), Frame(small(50, 70, 2), left=100, top=60)
    yield "small pictures with a place", gif(whole, *parts, extras=LOOP)
    first_small = gif(Frame(small(60, 40), left=20, top=10), Frame(small(150, 120, 2)))
    yield "a larger canvas", canvas(first_small, 200, 150)
    over = Frame(small(60, 40, 1), left=60, top=20)
    yield "over the side", gif(Frame(small(100, 80)), over, Frame(small(100, 80, 2)))
    yield "no canvas", canvas(gif(Frame(small(100, 80)), Frame(small(100, 80, 1))), 0, 0)
    two = gif(Frame(small(100, 80)), Frame(small(100, 80, 1)))
    behind = pictures(two)[0].end
    for name, label, content in (
        ("short", 0xCE, b"name.gif"),
        ("zero", 0, b"abc"),
        ("long", 0xF0, b"private data" * 40),
        ("another program", 0xFF, b"hello"),
    ):
        part = bytes((0x21, label)) + chain(content)
        yield f"{name} part in front", gif(Frame(small(100, 80)), extras=part)
        yield f"{name} part between", insert(two, behind, part)


HEALTHY = dict(healthy_gifs())


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files_stay_as_they_are(kind):
    data = HEALTHY[kind]
    assert analyze(GIF, data).healthy
    result = repaired(GIF, data)
    assert result.edits == () and result.outcome is Outcome.OPENS and not result.unsolved
    behind = repaired(GIF, data + b"hidden data")
    assert behind.data == data and behind.outcome is Outcome.OPENS


def test_a_second_file_behind_the_first():
    one, two = gif(Frame(picture(200, 150))), gif(Frame(picture(200, 150, 256, 1)))
    assert repaired(GIF, one + two).data == one
    [part] = pictures(one)
    rng = random.Random(5)
    for place in (part.data + 300, part.data + 9000, part.end - 20):
        damaged = insert(one, place, rng.randbytes(9))
        result = repaired(GIF, damaged + two)
        assert len(result.data) == len(one) and len(frames(result.data)) == 1
        assert right_share(one, result.data) > 0.95


# Junk between the pictures of an animation.


def test_junk_that_looks_like_the_end():
    original = animation(4, 200, 150)
    parts = pictures(original)
    for seed in range(5):
        rng = random.Random(seed)
        damaged = insert(original, parts[1].offset + 4, rng.randbytes(9))
        damaged = insert(damaged, parts[0].end, b"\x3b" + rng.randbytes(9))
        result = repaired(GIF, damaged)
        assert len(frames(result.data)) >= 3, seed
        assert len(frames(result.data)) == 4 or result.outcome is Outcome.PARTIAL
    damaged = insert(original, parts[0].end, b"\x3b" + random.Random(1).randbytes(70))
    result = repaired(GIF, damaged)
    assert len(frames(result.data)) == 4


@pytest.mark.parametrize("longest", [4, 12, 40])
def test_small_pictures_do_not_disappear(longest):
    lost = 0
    for seed in range(60):
        rng = random.Random(seed)
        parts = [Frame(picture(160, 120, 64, 3))]
        for _ in range(10):
            width, height = rng.randint(1, longest), rng.randint(1, longest)
            left, top = rng.randint(0, 160 - width), rng.randint(0, 120 - height)
            parts.append(Frame(picture(width, height, 4, rng.randrange(6)), left=left, top=top))
        original = gif(*parts, extras=LOOP)
        place = rng.randint(pictures(original)[0].end, len(original) - 1)
        result = repaired(GIF, insert(original, place, rng.randbytes(rng.randint(4, 20))))
        if result.outcome is Outcome.OPENS:
            lost += len(pictures(result.data)) != 11
    assert lost <= 1


def test_the_canvas_only_changes_if_it_is_damaged():
    first = Frame(small(60, 40), left=20, top=10)
    second = Frame(small(100, 90, 1), left=30, top=20, local=True)
    original = canvas(gif(first, second, Frame(small(150, 120, 2), local=True)), 200, 150)
    wrong_letter = repaired(GIF, b"GIX" + original[3:])
    assert len(frames(wrong_letter.data)) == 3
    assert len(wrong_letter.data) == len(original)
    assert Image.open(io.BytesIO(wrong_letter.data)).size in ((200, 150), (150, 120))


@pytest.mark.parametrize("size", [(144, 90), (280, 48), (20, 10)])
def test_a_canvas_that_is_too_small_and_junk_in_the_picture(size):
    """Only the size in the first bytes was overwritten, not the signature."""
    original = gif(Frame(picture(280, 90)))
    place = pictures(original)[0].data + 3000
    damaged = insert(canvas(original, *size), place, b"\x91\x02\x5b\x77\x31\xe0")
    result = repaired(GIF, damaged)
    assert result.outcome is Outcome.OPENS and right_share(original, result.data) > 0.95


def test_a_canvas_that_is_a_little_too_large_for_one_picture():
    original = gif(Frame(picture(280, 90)))
    place = pictures(original)[0].data + 3000
    damaged = insert(canvas(original, 311, 97), place, b"\x91\x02\x5b\x77\x31\xe0")
    result = repaired(GIF, damaged)
    assert result.outcome is Outcome.OPENS and right_share(original, result.data) > 0.95
    # Without any junk, the canvas can just as well be meant like that.
    assert repaired(GIF, canvas(original, 311, 97)).edits == ()


def test_impossible_sizes_are_damage_and_no_reason_to_stop():
    original = animation(3, 200, 150)
    part = pictures(original)[1]
    damaged = original[: part.offset + 5] + b"\x30\x80\x29\x92" + original[part.offset + 9 :]
    result = repaired(GIF, damaged)
    assert len(pictures(result.data)) >= 2
    assert result.outcome is Outcome.PARTIAL


def test_a_picture_far_outside_of_the_canvas():
    """The canvas cannot be so large that this picture fits on it."""
    first, far = Frame(small(100, 80)), Frame(small(60, 40, 1), left=65_500, top=65_510)
    original = gif(first, far, first)
    place = pictures(original)[0].data + 200
    result = repaired(GIF, insert(b"GIX" + original[3:], place, b"\x91\x02\x5b\x77\x31"))
    assert len(pictures(result.data)) == 3


# The time.


def timed(data, budget, most):
    begin = time.monotonic()
    result = repaired(GIF, data, budget)
    assert time.monotonic() - begin < most
    return result


START = b"GIF89a\x64\x00\x50\x00\x80\0\0" + bytes(6)


@pytest.mark.parametrize(
    "tail",
    [
        b"\x21\xfe\x01A\0" * 1000 + b"\x99" * 20,
        b"\x21\xf9\x04\0\0\0\0\0" * 1000 + b"\x99" * 9,
        b"\x21\xfe" * 80_000,
        b"\x21\xff\x0bABCDEFGHIJK\0" * 500 + b"\x99" * 20,
        b"\x2c\x63\0\0\0\x02\0\x02\0\0\x02\x02\x4c\x01\0" * 1000,
    ],
    ids=["comments", "controls", "open comment", "programs", "over the side"],
)
def test_hostile_parts_end_in_time(tail):
    timed(START + tail, 1, 4)


def test_many_damaged_pictures_end_in_time():
    parts = [Frame(picture(40, 30, 32, s), local=True, left=s, top=s) for s in range(4)]
    original = gif(Frame(picture(100, 80, 64)), *parts)
    places = [part.offset - 8 for part in pictures(original)[1:]]
    pieces = [original[a:b] for a, b in zip(places, [*places[1:], len(original) - 1], strict=True)]
    rng = random.Random(2)
    data = original[: places[0]]
    for number in range(300):
        piece = pieces[number % len(pieces)]
        data += insert(piece, rng.randrange(150, len(piece)), rng.randbytes(9))
    result = timed(data + b"\x3b", 2, 5)
    assert result.outcome is Outcome.PARTIAL and not result.in_time


def test_huge_healthy_pictures_end_in_time():
    buffer = io.BytesIO()
    Image.new("P", (9900, 9900)).save(buffer, "GIF")
    data = buffer.getvalue()
    [part] = pictures(data)
    data = data[: part.offset] + data[part.offset : part.end] * 30 + b"\x3b"
    result = timed(data, 1, 4)
    assert not result.in_time and result.edits == ()


def test_a_picture_is_not_dropped_because_the_time_is_up():
    noisy = Image.effect_noise((1500, 1000), 60).convert("P")
    original = gif(Frame(noisy), Frame(noisy.transpose(Image.Transpose.FLIP_LEFT_RIGHT)))
    place = pictures(original)[0].data + 400_000
    result = timed(insert(original, place, random.Random(1).randbytes(9)), 0.7, 6)
    assert not result.in_time or len(frames(result.data)) == 2
    assert not any(edit.reason == "unreadable" for edit in result.edits)
