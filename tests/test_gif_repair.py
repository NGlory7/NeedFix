import io
import random
import time
from functools import cache

import pytest
from gifs import COMMENT, HEALTHY, LOOP, Frame, animation, gif, noise, picture
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image, ImageSequence

from needfix.bench import right_share
from needfix.edits import EditKind, apply_edits
from needfix.errors import NeedFixError
from needfix.formats import Outcome, gif_repair
from needfix.formats.gif import SCREEN, blocks
from needfix.formats.gif_grid import Cell, Grid
from needfix.formats.gif_repair import repair


def pictures(data):
    return [block.picture for block in blocks(data) if block.picture]


def with_junk(data, places, seed=0, length=None):
    rng = random.Random(seed)
    for place in sorted(places, reverse=True):
        data = data[:place] + rng.randbytes(length or rng.randrange(4, 21)) + data[place:]
    return data


def repaired(data, seconds=60, jobs=1):
    result = repair(data, time.monotonic() + seconds, jobs)
    assert apply_edits(data, result.edits) == result.data
    assert result.outcome is not Outcome.VERIFIED
    return result


def frames(data):
    with Image.open(io.BytesIO(data)) as image:
        return [frame.convert("RGB").tobytes() for frame in ImageSequence.Iterator(image)]


@cache
def photo(**options):
    return gif(Frame(picture(300, 220)), **options)


@pytest.mark.parametrize("seed", range(8))
def test_one_piece_comes_back(seed):
    original = photo()
    [part] = pictures(original)
    place = random.Random(seed).randrange(part.data, part.end)
    result = repaired(with_junk(original, [place], seed))
    assert result.outcome is Outcome.OPENS and not result.unsolved
    assert len(result.data) == len(original)
    assert right_share(original, result.data) > 0.98


@pytest.mark.parametrize("seed", range(4))
def test_three_pieces_in_different_blocks(seed):
    original = photo()
    [part] = pictures(original)
    rng = random.Random(seed)
    places = [
        part.data + 256 * block + rng.randrange(1, 256)
        for block in rng.sample(range((part.end - part.data) // 256), 3)
    ]
    result = repaired(with_junk(original, places, seed))
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.95


@pytest.mark.parametrize("seed", range(4))
def test_two_pieces_in_one_block(seed):
    original = photo()
    [part] = pictures(original)
    start = part.data + 256 * (5 + 9 * seed)
    result = repaired(with_junk(original, [start + 40, start + 190], seed))
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.95


def test_two_pieces_in_one_block_do_not_spoil_the_others():
    original = photo()
    [part] = pictures(original)
    start = part.data + 256 * 20
    others = [part.data + 256 * 3 + 100, part.data + 256 * 40 + 30]
    damaged = with_junk(original, [*others, start + 40, start + 190], 1, 9)
    result = repaired(damaged)
    assert len(result.data) == len(original)
    deleted = [edit for edit in result.edits if edit.kind is EditKind.DELETE]
    # Where the picture is alike, a few bytes more or less give the same.
    for place in (others[0], others[1] + 27):
        assert any(abs(edit.offset - place) < 12 and edit.length == 9 for edit in deleted)


KINDS = {
    "interlaced": lambda: gif(Frame(picture(300, 220), interlaced=True)),
    "grey": lambda: gif(Frame(picture(300, 220).convert("L").convert("P"))),
    "sixteen colours": lambda: gif(Frame(picture(300, 220, 16))),
    "two colours": lambda: gif(Frame(picture(300, 220, 2))),
    "local palette": lambda: gif(Frame(picture(300, 220), local=True)),
    "gif87": lambda: photo(version=b"GIF87a"),
    "short blocks": lambda: photo(block=120),
    "dictionary stays full": lambda: photo(clear_when_full=False),
    "comment": lambda: photo(extras=COMMENT + LOOP),
}


@pytest.mark.parametrize("kind", KINDS)
def test_other_kinds(kind):
    original = KINDS[kind]()
    [part] = pictures(original)
    good = 0
    for seed in range(4):
        place = random.Random(seed).randrange(part.data, part.end)
        result = repaired(with_junk(original, [place], seed))
        assert result.outcome is Outcome.OPENS
        assert len(result.data) == len(original)
        good += right_share(original, result.data) > 0.95
    assert good >= 3


def test_every_picture_of_an_animation():
    original = animation(4, 200, 150)
    places = [part.data + 700 + 100 * i for i, part in enumerate(pictures(original))]
    result = repaired(with_junk(original, places, 2))
    assert result.outcome is Outcome.OPENS
    assert len(result.data) == len(original)
    found, wanted = frames(result.data), frames(original)
    assert len(found) == 4
    assert sum(a == b for a, b in zip(found, wanted, strict=True)) >= 3


def test_an_animation_keeps_what_was_healthy():
    """A picture that was overwritten cannot be repaired, but the others can."""
    original = animation(4, 200, 150)
    part = pictures(original)[1]
    lost = random.Random(3).randbytes(200)
    damaged = original[: part.data + 300] + lost + original[part.data + 500 :]
    damaged = with_junk(damaged, [pictures(original)[2].data + 400], 1)
    result = repaired(damaged, 20)
    assert result.outcome is Outcome.PARTIAL
    assert [region.label for region in result.unsolved] == ["picture"]
    assert result.unsolved[0].offset <= part.data + 300
    parts = [block for block in blocks(result.data) if block.picture]
    assert [block.healthy for block in parts] == [True, False, True, True]


def test_a_lost_picture_with_junk_in_its_size():
    """The junk is found, but then nothing can be done with the data behind it."""
    original = animation(4, 200, 150)
    part = pictures(original)[1]
    noise_ = random.Random(3).randbytes(part.end - part.data - 1)
    damaged = original[: part.data] + noise_ + original[part.end - 1 :]
    result = repaired(with_junk(damaged, [part.offset + 4], 5, 11), 10)
    assert result.outcome is Outcome.PARTIAL and result.unsolved
    assert len(frames(result.data)) >= 3


@pytest.mark.parametrize("place", range(14))
def test_junk_in_the_first_bytes(place):
    original = photo()
    result = repaired(with_junk(original, [place], place, 11))
    assert result.outcome is Outcome.OPENS
    assert Image.open(io.BytesIO(result.data)).size == (300, 220)
    assert len(result.data) == len(original)
    assert right_share(original, result.data) > 0.95


@pytest.mark.parametrize(
    "junk", [b"XX\x00\x17\x99\x08\xaa\x0f\x03\x30", b"GIF8\x00a\xff\x01\x20\x10"]
)
def test_overwritten_first_bytes(junk):
    original = photo()
    result = repaired(junk + original[10:])
    assert result.data == original and result.outcome is Outcome.OPENS
    assert all(edit.kind is EditKind.REPLACE for edit in result.edits)


@pytest.mark.parametrize("seed", range(6))
def test_junk_among_the_colours(seed):
    original = photo()
    place = random.Random(seed).randrange(13, 13 + 768)
    result = repaired(with_junk(original, [place], seed))
    assert result.outcome is Outcome.OPENS and len(result.data) == len(original)
    assert right_share(original, result.data) > 0.9


def test_junk_in_front_of_a_picture():
    """Everywhere between the colours and the data, also in front of the second picture."""
    original = animation(2, 200, 150)
    first, second = pictures(original)
    for part, begin in ((first, 13 + 192), (second, first.end)):
        for place in range(begin, part.offset + 11):
            result = repaired(with_junk(original, [place], place, 7))
            assert result.outcome is Outcome.OPENS, place
            assert len(frames(result.data)) == 2


@pytest.mark.parametrize("seed", range(4))
def test_junk_among_the_colours_of_one_picture(seed):
    original = gif(Frame(picture(300, 220)), Frame(picture(300, 220, 200, 1), local=True))
    part = pictures(original)[1]
    begin = part.offset + 10
    place = random.Random(seed).randrange(begin + 60, part.data - 60)
    result = repaired(with_junk(original, [place], seed, 11))
    before, after = (pictures(data)[1].palette for data in (original, result.data))
    wrong = sum(before[i : i + 3] != after[i : i + 3] for i in range(0, 600, 3))
    assert wrong < 40


def test_no_picture_is_lost_with_junk_among_its_own_colours():
    """A shorter deletion can turn the parts in front of the picture into one long one."""
    images = [Frame(picture(120, 90, 64, seed), local=True) for seed in range(3)]
    original = gif(*images, extras=LOOP + COMMENT + COMMENT)
    for part in pictures(original):
        for place in range(part.offset + 10, part.data - 1, 13):
            result = repaired(with_junk(original, [place], place, 17))
            assert len(frames(result.data)) == 3, place
            assert result.outcome is Outcome.OPENS


def test_missing_end_and_hidden_data():
    original = photo()
    result = repaired(original[:-1])
    assert result.data == original
    hidden = random.Random(1).randbytes(4000)
    result = repaired(original + hidden)
    assert result.data == original and result.outcome is Outcome.OPENS
    assert [edit.reason for edit in result.edits] == ["trailing"]


def test_cut_file():
    original = photo()
    result = repaired(original[: len(original) // 2])
    assert result.outcome is Outcome.PARTIAL and result.unsolved
    assert result.data.endswith(b"\0\x3b")
    [block] = [block for block in blocks(result.data) if block.picture]
    assert block.picture.end is not None


@pytest.mark.parametrize("kind", HEALTHY)
def test_healthy_files_are_left_alone(kind):
    data = HEALTHY[kind]()
    result = repaired(data)
    assert result.edits == () and result.data == data
    assert result.outcome is Outcome.OPENS and result.unsolved == ()


def test_opens_only_if_every_picture_is_complete():
    data = gif(Frame(noise(200, 150)))
    [part] = pictures(data)
    # Something was overwritten, so there is nothing to delete.
    damaged = data[: part.data + 5000] + bytes(40) + data[part.data + 5040 :]
    assert repaired(damaged, 5).outcome is not Outcome.OPENS


def test_jobs_give_the_same_result():
    original = photo()
    [part] = pictures(original)
    damaged = with_junk(original, [part.data + 900, part.data + 7000, part.data + 7100], 3)
    one, other = repaired(damaged), repaired(damaged, jobs=2)
    assert one.data == other.data and one.edits == other.edits


def test_huge_sizes_are_refused():
    data = b"GIF89a\xff\xff\xff\xff\0\0\0\x2c\0\0\0\0\xff\xff\xff\xff\0\x08\x02\x01\x02\0\x3b"
    with pytest.raises(NeedFixError, match="piksel"):
        repair(data, time.monotonic() + 5)


def test_junk_that_looks_like_the_end_of_the_picture():
    """It is cheaper to believe it than to find all the junk behind it."""
    original = gif(Frame(picture(300, 220)))
    [part] = pictures(original)
    rng = random.Random(5)
    data = original
    # Behind it, a picture seems to begin that is far too large.
    false_end = b"\x05\x81\x27\x9a\x33\x64\x00\x2c" + bytes((9, 1, 7, 0, 80, 200, 99, 1, 0, 8))
    junk = [(block, 77, rng.randbytes(9)) for block in (60, 50, 40, 30)]
    for block, place, piece in (*junk, (12, 0, false_end)):
        place += part.data + 256 * block
        data = data[:place] + piece + data[place:]
    result = repaired(data)
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.95


def test_time_limit_is_kept():
    original = gif(Frame(noise(400, 300)))
    [part] = pictures(original)
    rng = random.Random(7)
    places = [rng.randrange(part.data, part.end) for _ in range(60)]
    begin = time.monotonic()
    result = repaired(with_junk(original, places, 7), 2)
    assert time.monotonic() - begin < 5
    if result.outcome is not Outcome.OPENS:
        assert result.unsolved


def out_of_time(monkeypatch):
    """Looking for junk in the first damaged picture takes too long."""

    def grids(*_):
        raise gif_repair._TimeIsUpError

    monkeypatch.setattr(gif_repair, "grids", grids)


@pytest.mark.parametrize("letters", [b"GIF87a", b"\x8fIF87a"])
def test_a_wrong_screen_is_set_right_even_if_the_time_is_up(monkeypatch, letters):
    original = photo(version=b"GIF87a")
    [part] = pictures(original)
    damaged = with_junk(original, [part.data + 4000])
    damaged = letters + damaged[6:7] + b"\xaa" + damaged[8:]
    out_of_time(monkeypatch)
    result = repaired(damaged)
    assert not result.in_time and result.outcome is Outcome.PARTIAL
    assert result.data[:SCREEN] == original[:SCREEN]


@pytest.mark.parametrize("size", [(120, 90), (120, 170), (43_684, 90)])
def test_pictures_that_were_not_looked_at_keep_their_place_on_the_screen(monkeypatch, size):
    small, large = picture(120, 60, 64), picture(120, 90, 64)
    original = gif(Frame(small), Frame(small), Frame(large))
    head = b"".join(side.to_bytes(2, "little") for side in size)
    data = original[:6] + head + original[10:]
    first = pictures(data)[0]
    out_of_time(monkeypatch)
    result = repaired(with_junk(data, [first.data + 700]))
    assert not result.in_time
    assert result.data[6:10] == b"\x78\0\x5a\0"


def test_a_damaged_size_that_was_not_looked_at_does_not_change_the_screen(monkeypatch):
    original = gif(Frame(picture(120, 90, 64)), Frame(picture(120, 90, 64, 1)))
    one, other = pictures(original)
    data = bytearray(original)
    data[other.offset + 6] = 0xAA  # the width of the second picture
    out_of_time(monkeypatch)
    result = repaired(with_junk(bytes(data), [one.data + 700]))
    assert not result.in_time and result.data[:SCREEN] == original[:SCREEN]


def test_a_wrong_screen_is_set_right_even_if_no_block_can_be_found(monkeypatch):
    original = photo()
    [part] = pictures(original)
    damaged = with_junk(original, [part.data + 4000])
    damaged = b"\x8f" + damaged[1:7] + b"\xaa" + damaged[8:]
    monkeypatch.setattr(gif_repair, "grids", lambda *_: [])
    result = repaired(damaged)
    assert result.in_time and [place.label for place in result.unsolved] == ["unknown"]
    assert result.data[:SCREEN] == original[:SCREEN]


def test_looking_for_another_end_never_swallows_a_picture(monkeypatch):
    original = animation(2)
    one, other = pictures(original)
    damaged = with_junk(original, [one.data + 700])
    after = len(damaged) - len(original) + other.end

    def grids(data, start, endings, stopped, wrong=()):
        """Every end but the one behind both pictures is unlikely."""
        cell = Cell(start + 1, 255, 0)
        if wrong:
            return [Grid(0, (cell,) * 50, after, 0, True, 1.0)]
        return [Grid(0, (cell,), start + 257, 0, True, 9.0)]

    monkeypatch.setattr(gif_repair, "grids", grids)
    result = repaired(damaged)
    [lost] = result.unsolved
    assert lost.label == "unknown" and lost.offset + lost.length < after - (other.end - other.data)
    [left] = pictures(result.data)
    assert result.data[left.data : left.end] == original[other.data : other.end]


def test_an_early_end_does_not_hide_the_rest_of_the_picture():
    original = photo()
    [part] = pictures(original)
    first = part.data
    # This looks like the end and one more picture, which is far too large.
    fake = b"\0\x2c\0\0\0\0\xff\x7f\xff\x7f\0\x08\x05"
    behind = [first + 256 * number + 90 for number in range(5, 45, 5)]
    assert behind[-1] < part.end
    damaged = with_junk(original, behind, 4)
    damaged = damaged[: first + 700] + fake + damaged[first + 700 :]
    result = repaired(damaged)
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.95


@pytest.mark.parametrize("data", [b"", b"G", b"GIF89a", b"GIF89a" + bytes(30), b"\x2c" * 500])
def test_nothing_to_repair(data):
    result = repaired(data, 3)
    assert result.outcome is Outcome.FAILED


@settings(max_examples=60)
@given(st.data())
def test_any_damage_ends_quietly(data):
    healthy = HEALTHY[data.draw(st.sampled_from(["animation", "comment", "smallest", "gif87"]))]()
    place = data.draw(st.integers(0, len(healthy)))
    new = data.draw(st.binary(max_size=30))
    gone = data.draw(st.integers(0, 20))
    damaged = healthy[:place] + new + healthy[place + gone :]
    result = repaired(damaged, 1)
    if result.outcome is Outcome.OPENS:
        assert frames(result.data)
