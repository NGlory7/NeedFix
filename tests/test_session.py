import io
import multiprocessing
import random
import time
import tracemalloc
import zlib

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from images import chunk, photo, png, png_of_kind
from PIL import Image

from needfix.deletions import remove
from needfix.errors import NeedFixError
from needfix.formats import analyze
from needfix.formats.base import Outcome
from needfix.identify import FileType
from needfix.screens import SCREENS, open_session
from needfix.session import BadActionError, By, Phase, StaleError

PHOTO = photo()
START = 41  # the content of the only IDAT


def with_junk(data, places, seed=1, longest=20):
    """The data with junk, and where the junk is in the new data."""
    rng = random.Random(seed)
    result, junk, position = b"", [], 0
    for place in sorted(places):
        result += data[position:place]
        junk.append((len(result), rng.randint(4, longest)))
        result += rng.randbytes(junk[-1][1])
        position = place
    return result + data[position:], junk


def places(count, seed, data=PHOTO):
    return random.Random(seed).sample(range(START + 500, len(data) - 100), count)


@pytest.fixture
def session_of():
    sessions = []

    def make(data, budget=1.0, jobs=1):
        sessions.append(open_session(FileType.PNG, data, budget, jobs))
        sessions[-1].start()
        return sessions[-1]

    yield make
    for session in sessions:
        session.close()


def settled(session, seconds=60):
    end = time.monotonic() + seconds
    view = session.view()
    while view.phase is Phase.WORKING and time.monotonic() < end:
        view = session.wait(view.version, 1)
    assert view.phase is not Phase.WORKING
    return view


def cut_by_hand(session, view, junk):
    session.cut(view.version, *junk)
    return settled(session)


def same(data, one, other):
    return remove(data, (one,)) == remove(data, (other,))


def test_every_screen_opens_its_session():
    kinds = {file_type: type(open_session(file_type, b"")) for file_type in SCREENS}
    assert FileType.PNG in kinds and len(set(kinds.values())) == len(SCREENS)
    with pytest.raises(NeedFixError):
        open_session(FileType.GIF, b"")


def test_easy_file_is_solved_without_a_question(session_of):
    original = png()
    data, junk = with_junk(original, [START + 100, START + 5000])
    session = session_of(data, budget=20)
    view = settled(session)
    assert view.phase is Phase.SOLVED and view.outcome is Outcome.VERIFIED
    assert session.output().data == original
    assert [cut.by for cut in view.cuts] == [By.ENGINE, By.ENGINE]
    assert all(
        same(data, (cut.offset, cut.length), j) for cut, j in zip(view.cuts, junk, strict=True)
    )
    assert view.checks[0] == view.checks[1] > 0 and view.choices == ()
    rows = [cut.row for cut in view.cuts]
    assert rows == sorted(rows) and rows[1] > rows[0]


@pytest.mark.parametrize("seed", [1, 2])
def test_person_and_engine_finish_together(session_of, seed):
    data, junk = with_junk(PHOTO, places(7, seed), seed)
    session = session_of(data, jobs=4)
    view = settled(session)
    for _ in range(12):
        if view.phase is Phase.SOLVED:
            break
        right = [c for c in view.choices if any(same(data, (c.offset, c.length), j) for j in junk)]
        done = [(cut.offset, cut.length) for cut in view.cuts]
        missing = [j for j in junk if not any(same(data, j, cut) for cut in done)]
        piece = (right[0].offset, right[0].length) if right else missing[0]
        view = cut_by_hand(session, view, piece)
    assert view.phase is Phase.SOLVED and session.output().data == PHOTO
    assert view.outcome is Outcome.VERIFIED and len(view.cuts) == 7
    assert view.surplus == sum(length for _, length in junk) == sum(c.length for c in view.cuts)


def test_checksum_finds_the_last_pieces(session_of):
    data, junk = with_junk(PHOTO, [9000, 22000, 34000, 47000, 60000], 4)
    session = session_of(data, budget=0.1)
    view = settled(session)
    for piece in junk[:4]:
        if view.phase is not Phase.SOLVED and piece not in [
            (c.offset, c.length) for c in view.cuts
        ]:
            view = cut_by_hand(session, view, piece)
    assert view.phase is Phase.SOLVED and session.output().data == PHOTO
    assert view.cuts[-1].by is By.CHECKSUM
    # Whoever takes back the last step wants to see it, not the same result again.
    session.undo(view.version)
    time.sleep(6)
    after = session.view()
    assert after.phase is not Phase.SOLVED and len(after.cuts) < len(view.cuts)


def test_looking_at_a_row_finds_the_junk_there(session_of):
    data, junk = with_junk(PHOTO, [9000, 22000, 34000, 47000], 5)
    session = session_of(data, budget=0.1, jobs=4)
    view = settled(session)
    while view.can_undo:  # take back what the engine decided alone
        session.undo(view.version)
        view = settled(session)
    assert view.cuts == ()
    row = session_row(session, junk[0][0])
    session.look_at(view.version, row)
    view = settled(session)
    assert view.phase is Phase.ASKING and view.broken_row == row
    assert any(same(data, (c.offset, c.length), junk[0]) for c in view.choices[:3])


def session_row(session, offset):
    problem = session._state.puzzle.problem
    return problem.rows_at((), [offset - START])[0]


def test_undo_and_put_back_restore_the_view(session_of):
    data, junk = with_junk(png_of_kind("sixteen-bit"), [600, 1000, 1400, 1800, 2200], 2)
    session = session_of(data, budget=0.1)
    first = settled(session)
    second = cut_by_hand(session, first, junk[0])
    assert [(c.offset, c.length, c.by) for c in second.cuts] == [(*junk[0], By.PERSON)]
    third = cut_by_hand(session, second, junk[1])
    session.put_back(third.version, 0)
    back = settled(session)
    assert [(c.offset, c.length) for c in back.cuts] == [junk[1]]
    for expected in (third, second, first):
        session.undo(session.view().version)
        view = settled(session)
        assert (view.cuts, view.phase, view.choices) == (
            expected.cuts,
            expected.phase,
            expected.choices,
        )
    assert not view.can_undo
    with pytest.raises(BadActionError):
        session.undo(view.version)


def test_old_version_is_refused(session_of):
    data, junk = with_junk(png_of_kind("interlaced"), [600, 1000, 1400, 1800], 2)
    session = session_of(data, budget=0.1)
    view = settled(session)
    cut_by_hand(session, view, junk[0])
    for action in (
        lambda: session.cut(view.version, *junk[1]),
        lambda: session.put_back(view.version, 0),
        lambda: session.undo(view.version),
        lambda: session.look_at(view.version, 3),
    ):
        with pytest.raises(StaleError):
            action()


def test_undo_during_a_search_drops_its_result(session_of):
    data, junk = with_junk(PHOTO, [9000, 22000, 34000, 47000, 60000], 5)
    session = session_of(data, budget=0.1)
    before = settled(session)
    session.cut(before.version, 41_000, 9)
    session.undo(session.view().version)
    view = settled(session)
    time.sleep(1)
    after = session.view()
    assert after.version == view.version or after.phase is Phase.SOLVED
    assert view.cuts == before.cuts and view.choices == before.choices


def test_wrong_cut_is_never_verified(session_of):
    data, _ = with_junk(PHOTO, [9000, 22000, 34000, 47000], 5)
    session = session_of(data, budget=0.1)
    view = cut_by_hand(session, settled(session), (30_000, 11))
    if view.phase is Phase.SOLVED:
        assert session.output().data == PHOTO
    else:
        assert session.output().outcome is not Outcome.VERIFIED


@pytest.mark.parametrize("kind", ["interlaced", "sixteen-bit"])
def test_other_pictures_can_be_cut_by_hand(session_of, kind):
    original = png_of_kind(kind)
    data, junk = with_junk(original, [600, 1000, 1400, 1800], 2)
    session = session_of(data, budget=0.1)
    view = settled(session)
    assert view.phase is Phase.STUCK and not view.can_guess and view.place[0] == START
    # The search by hand begins where nothing can be unpacked any more.
    assert junk[0][0] <= view.broken_at <= junk[1][0] + 300
    assert (view.broken_row is None) == (kind == "interlaced")
    with pytest.raises(BadActionError):
        session.look_at(view.version, 3)
    for piece in junk:
        if view.phase is not Phase.SOLVED:
            view = cut_by_hand(session, view, piece)
    assert view.phase is Phase.SOLVED and session.output().data == original


def test_several_damaged_chunks_come_one_after_the_other(session_of):
    original = png_of_kind("sixteen-bit", 200, 90, idat_size=9000)
    regions = [r for r in analyze(FileType.PNG, original).regions if "IDAT" in r.label]
    spots = [r.offset + 8 + 1500 * k for r in regions[1:3] for k in (1, 2, 3, 4)]
    data, junk = with_junk(original, spots, 3)
    session = session_of(data, budget=0.2)
    view = settled(session)
    seen = {view.place}
    for piece in junk:
        done = [(cut.offset, cut.length) for cut in view.cuts]
        if view.phase is not Phase.SOLVED and piece not in done:
            inside = view.place[0] <= piece[0] < sum(view.place)
            if inside:
                view = cut_by_hand(session, view, piece)
                seen.add(view.place)
    assert view.phase is Phase.SOLVED and session.output().data == original
    assert len(seen - {None}) == 2 and len(view.cuts) == 8


def test_cuts_outside_and_twice_are_refused(session_of):
    data, junk = with_junk(png_of_kind("interlaced"), [600, 1000, 1400, 1800], 2)
    session = session_of(data, budget=0.1)
    view = settled(session)
    for piece in ((0, 5), (START, 0), (len(data) - 8, 20), (START - 1, 3), (10**9, 1), (-4, 2)):
        with pytest.raises(BadActionError):
            session.cut(view.version, *piece)
    view = cut_by_hand(session, view, junk[0])
    with pytest.raises(BadActionError):
        session.cut(view.version, *junk[0])
    with pytest.raises(BadActionError):
        session.put_back(view.version, 7)


@pytest.mark.parametrize(
    "data",
    [b"no picture at all", png()[:20], png()[:8] + bytes(100)],
    ids=["text", "head", "zeros"],
)
def test_hopeless_files_end_quietly(session_of, data):
    session = session_of(data, budget=0.5)
    view = settled(session)
    assert view.phase is Phase.STUCK and view.place is None and not view.can_guess
    with pytest.raises(BadActionError):
        session.picture()
    with pytest.raises(BadActionError):
        session.cut(view.version, 5, 2)


def test_picture_shows_only_rows_that_open(session_of):
    data, junk = with_junk(PHOTO, [30_000, 45_000, 50_000, 60_000], 5)
    session = session_of(data, budget=0.1)
    settled(session)
    with Image.open(io.BytesIO(session.picture())) as image:
        assert image.size == (320, 240) and image.mode == "RGBA"
        assert image.getpixel((5, 5))[3] == 255
        with Image.open(io.BytesIO(PHOTO)) as original:
            top = (0, 0, 320, 50)
            assert image.convert("RGB").crop(top).tobytes() == original.crop(top).tobytes()
        assert image.getpixel((5, 239))[3] == 0
    with Image.open(io.BytesIO(session.picture(junk[0], 100, 40, 160))) as part:
        assert part.size == (160, 20)


@pytest.mark.parametrize("kind", ["palette", "one-bit", "sixteen-bit", "grey-alpha", "interlaced"])
def test_pictures_of_every_kind(session_of, kind):
    original = png_of_kind(kind)
    session = session_of(original)
    assert settled(session).phase is Phase.SOLVED
    with (
        Image.open(io.BytesIO(session.picture())) as shown,
        Image.open(io.BytesIO(original)) as real,
    ):
        assert shown.tobytes() == real.convert("RGBA").tobytes()


@pytest.mark.parametrize("moment", [0.1, 0.7, 1.4, 3])
def test_close_leaves_no_process(moment):
    before = set(multiprocessing.active_children())
    data, _ = with_junk(PHOTO, places(8, 3), 3)
    session = open_session(FileType.PNG, data, 1.0, 3)
    session.start()
    time.sleep(moment)
    start = time.monotonic()
    session.close()
    assert time.monotonic() - start < 15
    assert set(multiprocessing.active_children()) <= before


ACTIONS = st.lists(
    st.tuples(st.sampled_from(["cut", "right", "undo", "back", "output"]), st.integers(0, 10**6)),
    max_size=8,
)


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(ACTIONS)
def test_any_order_of_actions_keeps_the_rules(actions):
    original = png_of_kind("sixteen-bit", 60, 40)
    data, junk = with_junk(original, [200, 500, 800, 1100], 2)
    session = open_session(FileType.PNG, data, 0.05, 1)
    session.start()
    try:
        for name, number in actions:
            view = settled(session)
            try:
                if name == "cut":
                    session.cut(view.version, START + number % 1500, 1 + number % 9)
                elif name == "right":
                    session.cut(view.version, *junk[number % 4])
                elif name == "undo":
                    session.undo(view.version)
                elif name == "back":
                    session.put_back(view.version, number % 5)
                else:
                    result = session.output()
                    assert result.outcome is not Outcome.VERIFIED or result.data == original
            except BadActionError:
                pass
        view = settled(session)
        ends = [cut.offset + cut.length for cut in view.cuts]
        assert all(a <= b.offset for a, b in zip(ends, view.cuts[1:], strict=False))
        if view.phase is Phase.SOLVED:
            assert session.output().data == original
        assert session.data == data
    finally:
        session.close()


@pytest.mark.parametrize(("least", "unsure"), [(1e9, True), (0.0, False)])
def test_guesses_that_do_not_stand_out_are_marked(session_of, monkeypatch, least, unsure):
    monkeypatch.setattr("needfix.png_session._CLEAR_LEAD", 1e9)  # always ask
    monkeypatch.setattr("needfix.png_session._CLEAR_GAIN", least)
    data, _ = with_junk(PHOTO, [9000, 22000, 34000, 47000], 5)
    view = settled(session_of(data, budget=0.1))
    assert view.phase is Phase.ASKING and view.unsure is unsure


def test_a_rough_cut_is_corrected_in_the_end(session_of):
    """Two pieces 240 bytes apart, deleted by one cut in between that is as long as both."""
    data, junk = with_junk(PHOTO, [9000, 22000, 22240, 47000], 5)
    session = session_of(data, budget=0.1)
    view = settled(session)
    while view.can_undo:  # what the engine decided alone
        session.undo(view.version)
        view = settled(session)
    rough = junk[1][0] + 100, junk[1][1] + junk[2][1]
    session._history.clear()
    for piece in (junk[0], rough, junk[3]):
        if view.phase is not Phase.SOLVED and (piece[0], piece[1]) not in [
            (cut.offset, cut.length) for cut in view.cuts
        ]:
            view = cut_by_hand(session, view, piece)
    assert view.phase is Phase.SOLVED and session.output().data == PHOTO
    assert len(view.cuts) == 4


# --- found by the independent review ----------------------------------------


def two_damaged_chunks(first=2, second=5):
    original = png_of_kind("sixteen-bit", 200, 90, idat_size=9000)
    regions = [r for r in analyze(FileType.PNG, original).regions if "IDAT" in r.label]
    spots = [regions[1].offset + 8 + 1300 * k for k in range(1, first + 1)]
    spots += [regions[3].offset + 8 + 1300 * k for k in range(1, second + 1)]
    data, junk = with_junk(original, spots, 3)
    return original, regions, data, junk


@pytest.mark.parametrize("seed", [18, 41])
def test_an_accidental_crc_is_no_dead_end(session_of, seed):
    """In a small chunk with several pieces, wrong deletions can have the right CRC too."""
    original = photo(4000, 150, 8192)
    regions = [r for r in analyze(FileType.PNG, original).regions if "IDAT" in r.label]
    rng = random.Random(seed)
    region = regions[rng.randrange(1, len(regions) - 1)]
    inside = range(region.offset + 108, region.offset + region.length - 54)
    data, junk = with_junk(original, rng.sample(inside, 5), seed)
    session = session_of(data, budget=0.5, jobs=4)
    view = settled(session)
    for piece in junk:
        if view.phase is not Phase.SOLVED and piece not in pairs(view):
            view = cut_by_hand(session, view, piece)
    assert view.phase is Phase.SOLVED and session.output().data == original


def pairs(view):
    return [(cut.offset, cut.length) for cut in view.cuts]


def test_undo_takes_a_finished_chunk_back(session_of):
    original, regions, data, junk = two_damaged_chunks(first=4, second=4)
    session = session_of(data, budget=0.1)
    view = settled(session)
    first = view.place
    for piece in junk[:2]:
        view = cut_by_hand(session, view, piece)
    assert view.place != first  # the CRC found the other two, and the next chunk is asked about
    session.undo(view.version)
    view = settled(session)
    time.sleep(1)
    assert session.view().place == first and pairs(session.view()) == junk[:2]
    # The same solution is found again as soon as the person agrees with a part of it.
    view = cut_by_hand(session, session.view(), junk[2])
    assert view.place != first and set(junk[:4]) <= set(pairs(view))


def test_saving_early_keeps_everything_that_is_known(session_of, monkeypatch):
    original, regions, data, junk = two_damaged_chunks()
    session = session_of(data, budget=5)
    view = cut_by_hand(session, settled(session), junk[2])

    def no_search(*args, **options):
        raise AssertionError("everything is known already")

    monkeypatch.setattr("needfix.png_session.repair_with_puzzle", no_search)
    result = session.output()
    known = regions[3].offset + 8 + 2500  # the next junk is behind it
    assert result.data[:33] == original[:33]
    parts = [r for r in analyze(FileType.PNG, result.data).regions if "IDAT" in r.label]
    saved, right = (
        b"".join(file[r.offset + 8 : r.offset + r.length - 4] for r in found)
        for file, found in ((result.data, parts), (original, regions))
    )
    assert saved[: 3 * 9000 + 2500] == right[: 3 * 9000 + 2500] and known
    assert all(part.healthy for part in parts) and result.outcome is Outcome.PARTIAL
    assert len(view.cuts) == 3  # also the two in the chunk that the engine solved


def test_a_complete_picture_is_not_called_hopeless(session_of):
    original = png(80, 60, extra=[(b"tEXt", b"Comment\0some text that got damaged")])
    place = original.index(b"tEXt")
    data = bytearray(original)
    data[place + 10] ^= 0x55
    data[place + 15] ^= 0x11
    session = session_of(bytes(data), budget=5)
    view = settled(session)
    assert view.phase is Phase.OPENS and view.outcome is Outcome.OPENS
    assert session.output().outcome is Outcome.OPENS


def test_deleting_more_than_is_left_is_no_error(session_of):
    data, junk = with_junk(png_of_kind("sixteen-bit"), [600, 1000, 1400, 1800], 2)
    session = session_of(data, budget=0.1)
    view = cut_by_hand(session, settled(session), junk[0])
    for length in (view.surplus - junk[0][1], view.surplus):
        view = cut_by_hand(session, view, (3000, length))
        assert view.error is None and view.phase is Phase.STUCK
        session.undo(view.version)
        view = settled(session)


def test_an_error_is_forgotten_after_the_next_decision(session_of, monkeypatch):
    data, junk = with_junk(png_of_kind("sixteen-bit"), [600, 1000, 1400, 1800, 2200], 2)
    session = session_of(data, budget=0.1)
    view = settled(session)
    real = session._think
    monkeypatch.setattr(session, "_think", lambda state, current: 1 / 0)
    view = cut_by_hand(session, view, junk[0])
    assert view.error and view.phase is Phase.STUCK
    monkeypatch.setattr(session, "_think", real)
    assert cut_by_hand(session, view, junk[1]).error is None


@pytest.mark.parametrize("kind", ["palette", "grey-alpha", "rgb"])
def test_pictures_are_painted_strip_by_strip(session_of, monkeypatch, kind):
    monkeypatch.setattr("needfix.painting._STRIP_BYTES", 700)
    original = png(90, 70) if kind == "rgb" else png_of_kind(kind)
    session = session_of(original)
    settled(session)
    with Image.open(io.BytesIO(original)) as image:
        real = image.convert("RGBA")
    with Image.open(io.BytesIO(session.picture())) as shown:
        assert shown.tobytes() == real.tobytes()
    with Image.open(io.BytesIO(session.picture(top=33, rows=20))) as shown:
        assert shown.tobytes() == real.crop((0, 33, 90, 53)).tobytes()
    with Image.open(io.BytesIO(session.picture(width=30))) as shown:
        assert shown.size == (30, 24)


def test_a_huge_picture_does_not_fill_the_memory(session_of):
    """A small file can hold a picture of many megapixels."""
    size = 7000
    packed = zlib.compress(bytes((3 * size + 1) * size), 9)
    head = size.to_bytes(4) + size.to_bytes(4) + b"\x08\x02\x00\x00\x00"
    data = png()[:8] + chunk(b"IHDR", head) + chunk(b"IDAT", packed) + chunk(b"IEND", b"")
    session = session_of(data, budget=20)
    assert settled(session).phase is Phase.SOLVED
    tracemalloc.start()
    try:
        with Image.open(io.BytesIO(session.picture())) as shown:
            assert shown.width == 1400
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 60_000_000  # unpacked, the picture has 147 million bytes
