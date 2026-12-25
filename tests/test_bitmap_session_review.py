"""What the review of the screen for GIF and BMP files found."""

import random
import time

import pytest
from bitmaps import bmp
from gifs import Frame, animation, gif, picture
from test_bitmap_session import BOTH, damaged_file, session_of, settled  # noqa: F401
from test_bmp_puzzle import truth_of
from test_bmp_repair import photo as bmp_photo
from test_gif_repair import pictures

from needfix import messages
from needfix.bench import right_share
from needfix.formats import Outcome
from needfix.formats.bmp import read_info
from needfix.identify import FileType
from needfix.session import By, Phase


def cuts_of(view):
    return [(cut.offset, cut.length) for cut in view.cuts]


def names_of(view):
    return [(cut.offset, cut.length) for cut in view.choices]


def look(session, row, column):
    session.look_at(session.view().version, row, column)
    return settled(session)


@BOTH
def test_every_question_gets_the_same_answer(session_of, kind):  # noqa: F811
    _, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    settled(session)
    first = names_of(look(session, 100, 40))
    assert first
    for _ in range(2):
        assert names_of(look(session, 100, 40)) == first


@BOTH
def test_putting_back_twice_does_not_ruin_the_picture(session_of, kind):  # noqa: F811
    original, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    settled(session)
    for _ in range(2):
        session.put_back(session.view().version, 0)
        settled(session)
    assert right_share(original, session.output().data) > 0.9


def test_choices_never_overlap(session_of):  # noqa: F811
    """A choice may touch what the person has chosen before."""
    for seed in (3, 16, 21):
        rng = random.Random(seed)
        original = bmp_photo("RGB", 200, 150)
        data = original
        for _ in range(4):
            place = rng.randrange(read_info(original).start, len(data) - 300)
            data = data[:place] + rng.randbytes(rng.randint(1, 20)) + data[place:]
        session = session_of(FileType.BMP, data)
        settled(session)
        for _ in range(5):
            view = look(session, rng.randrange(150), rng.randrange(200))
            if view.choices:
                session.cut(view.version, *rng.choice(names_of(view)))
                view = settled(session)
            assert view.error is None or "bayt silinmiş oldu" not in view.error
            assert len(session.output().data) == len(original)


@BOTH
def test_a_part_of_the_junk_by_hand_can_be_put_back(session_of, kind):  # noqa: F811
    """The engine deletes the rest of it, and both are one piece on the page."""
    _, data, truth = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    offset, length = truth[0]
    session.cut(view.version, offset, 2)
    view = settled(session)
    [index] = [n for n, cut in enumerate(view.cuts) if cut.offset <= offset < cut.offset + 9]
    assert view.cuts[index].by is By.PERSON
    before = cuts_of(view)
    session.put_back(view.version, index)
    view = settled(session)
    assert session._state.fixed[0] == ()
    assert cuts_of(view) != before or view.error
    # The whole piece is not found again if the person has put it back.
    session.cut(session.view().version, offset, length)
    view = settled(session)
    index = cuts_of(view).index((offset, length))
    session.put_back(view.version, index)
    view = settled(session)
    assert (offset, length) not in cuts_of(view) or view.error == messages.NOTHING_ELSE


def test_another_picture_that_is_broken_is_named(session_of):  # noqa: F811
    original = animation(4, 200, 150)
    parts = pictures(original)
    data, truth = truth_of(original, [parts[1].data + 900, parts[3].data + 700], [9, 5])
    session = session_of(FileType.GIF, data)
    view = settled(session)
    assert view.marked == ((1, True), (3, True))  # those with junk, and whether they fit
    session.turn_to(view.version, 3)
    view = settled(session)
    session.cut(view.version, truth[1][0], 60)
    view = settled(session)
    assert view.phase is Phase.STUCK and "60 bayt" in view.error
    session.turn_to(view.version, 1)
    view = settled(session)
    assert view.marked == ((1, True), (3, False)) and view.outcome is Outcome.PARTIAL
    # The other picture still tells what is wrong with it.
    session.turn_to(view.version, 3)
    view = settled(session)
    assert view.phase is Phase.STUCK and "60 bayt" in view.error


def test_pages_of_a_long_animation_turn_quickly(session_of):  # noqa: F811
    original = gif(*[Frame(picture(200, 150, 64))] * 120)
    session = session_of(FileType.GIF, original)
    view = settled(session)
    assert view.page == (0, 120)
    begin = time.process_time()
    for page in range(1, 6):
        session.turn_to(view.version, page)
        view = settled(session)
        session.output()
    assert time.process_time() - begin < 5 * 0.6


@BOTH
def test_no_more_is_deleted_than_there_is_too_much(session_of, kind):  # noqa: F811
    """After a wrong cut by hand, no other way to read the file may be believed."""
    rng = random.Random(4)
    for seed in range(12):
        if kind is FileType.GIF:
            original = gif(Frame(picture(160, 120, 4)))
            start = pictures(original)[0].data
        else:
            original = bmp("L", 121, 80)
            start = read_info(original).start
        place = rng.randrange(start + 20, len(original) - 40)
        data = original[:place] + rng.randbytes(5) + original[place:]
        session = session_of(kind, data)
        view = settled(session)
        if view.place is None or view.surplus != 5:
            continue
        first, length = view.place
        session.cut(view.version, rng.randrange(first, first + length - 2), 2)
        view = settled(session)
        gone = sum(length for _, length in cuts_of(view))
        assert gone <= 5, seed
        assert gone == 5 or view.phase in (Phase.STUCK, Phase.ASKING)
        session.close()


@BOTH
def test_choosing_by_hand_starts_near_the_spot(session_of, kind):  # noqa: F811
    _, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    settled(session)
    puzzle = session._state.puzzle
    places = []
    for row in (20, 100, 180):
        view = look(session, row, 40)
        places.append(view.broken_at)
        assert abs(puzzle.row_of(view.broken_at, session._state.deletions) - row) <= 6
    assert len(set(places)) == 3


@BOTH
def test_a_click_after_deleting_far_too_much(session_of, kind):  # noqa: F811
    _, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    session.cut(view.version, *view.place)
    view = settled(session)
    assert view.phase is Phase.STUCK and "bayt silinmiş oldu" in view.error
    view = look(session, 50, 50)
    assert view.phase is Phase.STUCK and "bayt silinmiş oldu" in view.error
    session.undo(view.version)
    session.undo(settled(session).version)
    assert settled(session).phase is Phase.CHECK


def test_bytes_behind_the_picture_cannot_stay(session_of):  # noqa: F811
    session = session_of(FileType.BMP, bmp_photo("RGB", 200, 150) + bytes(range(200)))
    view = settled(session)
    before = cuts_of(view)
    session.put_back(view.version, 0)
    view = settled(session)
    assert cuts_of(view) == before and view.error == messages.NOTHING_ELSE
    assert view.phase is Phase.STUCK


@BOTH
def test_names_of_choices_are_places_in_the_picture(session_of, kind):  # noqa: F811
    for seed in range(4):
        _, data, _ = damaged_file(kind, seed)
        session = session_of(kind, data)
        settled(session)
        for row in (30, 120):
            view = look(session, row, 100)
            first, length = view.place
            names = names_of(view)
            assert len(set(names)) == len(names)
            assert all(first <= offset < first + length for offset, _ in names)
        session.close()


def test_more_time_for_a_large_picture(session_of, monkeypatch):  # noqa: F811
    """What was looked at once is not looked at again, and nothing found is no answer yet."""
    _, data, _ = damaged_file(FileType.BMP)
    session = session_of(FileType.BMP, data)
    settled(session)
    monkeypatch.setattr("needfix.bitmap_session._MOST_SECONDS", 0.0)
    view = look(session, 100, 40)
    assert view.phase is Phase.ASKING and view.choices
    session._budget = 0.0
    session._state.puzzle._latest = None
    view = look(session, 100, 40)
    tries = 0
    while view.phase is Phase.STUCK and tries < 200:
        assert view.error == messages.NOT_YET
        view = look(session, 100, 40)
        tries += 1
    assert view.choices


@pytest.mark.parametrize("gone", [0, 2])
def test_solutions_of_the_puzzle_have_no_more_than_the_surplus(gone):
    from test_gif_puzzle import opened, photo, places

    original = photo()
    damaged, truth = truth_of(original, places(original, 20), [9])
    [puzzle] = opened(damaged).pages
    fixed = ((truth[0][0] + 700, gone),) if gone else ()
    found = puzzle.solve(fixed, (), lambda: False)
    assert sum(length for _, length in found) in (9, gone)
