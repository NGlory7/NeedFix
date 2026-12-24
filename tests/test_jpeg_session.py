import io
import multiprocessing
import random
import time
from unittest.mock import patch

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from images import jpeg_photo
from person import Person, settled
from PIL import Image

from needfix.bench import right_share
from needfix.formats import Outcome
from needfix.formats.jpeg import read_frame, segments
from needfix.formats.jpeg_repair import rate
from needfix.identify import FileType
from needfix.screens import open_session
from needfix.session import BadActionError, By, Phase, StaleError


def with_junk(original, places, seed=0):
    """Junk behind so many bytes of the scan, and where it is in the new file."""
    rng = random.Random(seed)
    start = segments(original)[1]
    data, junk, position = b"", [], 0
    for place in sorted(places):
        data += original[position : start + place]
        piece = rng.randbytes(rng.randrange(4, 21))
        junk.append((len(data), len(piece)))
        data += piece
        position = start + place
    return data + original[position:], junk


def spread(original, count, seed):
    start = segments(original)[1]
    return random.Random(seed).sample(range(400, len(original) - start - 400), count)


@pytest.fixture
def session_of():
    sessions = []

    def make(data, budget=1.0, jobs=2):
        sessions.append(open_session(FileType.JPEG, data, budget, jobs))
        sessions[-1].start()
        return sessions[-1]

    yield make
    for session in sessions:
        session.close()


def share(original, session):
    return right_share(original, session.output().data)


def test_easy_file_needs_no_question(session_of):
    original = jpeg_photo(480, 360)
    data, junk = with_junk(original, [9000])
    session = session_of(data, budget=30)
    view = settled(session)
    assert view.phase is Phase.CHECK and view.units_over == 0
    assert view.outcome is Outcome.OPENS and view.choices == ()
    assert view.size == (480, 360) and view.can_guess
    assert [cut.by for cut in view.cuts] == [By.ENGINE] and not view.cuts[0].final
    assert abs(view.cuts[0].offset - junk[0][0]) < 150 and 0 < view.cuts[0].row < 360
    assert share(original, session) > 0.97 and not view.can_undo


@pytest.mark.parametrize("seed", [1, 3])
def test_person_finishes_a_file_with_many_pieces(session_of, seed):
    original = jpeg_photo(480, 360, 2 * (seed % 2))
    data, _ = with_junk(original, spread(original, 6, seed), seed)
    session = session_of(data, budget=0.5)
    person = Person(session, original, seed)
    before = settled(session)
    assert before.phase in (Phase.ASKING, Phase.STUCK, Phase.CHECK)
    view = person.finish()
    assert share(original, session) > 0.95
    assert view.units_over == 0
    assert session.output().outcome is Outcome.OPENS
    assert any(cut.by is By.PERSON for cut in view.cuts)


def wrong_file(seed=3):
    """The engine has no time to find anything here."""
    original = jpeg_photo(480, 360)
    data, junk = with_junk(original, [7000, 16000], seed)
    return original, data, junk


def test_place_that_the_person_points_at_is_searched(session_of):
    original, data, junk = wrong_file()
    session = session_of(data, budget=0.05)
    view = settled(session)
    person = Person(session, original, aim=0)
    view = person.point(view, person.first_wrong())
    assert view.phase is Phase.ASKING and 0 < len(view.choices) <= 12
    assert any(abs(choice.offset - junk[0][0]) < 150 for choice in view.choices)
    assert view.can_undo
    row, column = view.broken_row, view.broken_column
    assert row % person.unit[1] == 0 and column % person.unit[0] == 0
    left, top, columns, rows = view.zoom
    assert left <= column < left + columns <= 480 and top <= row < top + rows <= 360


def test_engine_asks_where_a_rule_is_broken(session_of):
    """The junk ends in an FF that no scan contains, and the picture hardly shows it."""
    original = jpeg_photo(480, 360)
    start = segments(original)[1]
    for place in range(9000, 9400, 7):
        data = original[: start + place] + b"\x5a\xff\x42" + original[start + place :]
        session = session_of(data, budget=0.05)
        view = settled(session)
        if view.units_over == 0:
            break
    assert view.phase is Phase.ASKING and view.outcome is Outcome.PARTIAL
    assert any(abs(choice.offset - start - place) < 60 for choice in view.choices)


def test_wrong_cut_shows_at_once_and_can_be_undone(session_of):
    original = jpeg_photo(480, 360)
    session = session_of(original, budget=30)
    before = settled(session)
    assert before.phase is Phase.CHECK and before.cuts == ()
    start = segments(original)[1]
    session.cut(before.version, start + 5000, 9)
    after = settled(session)
    assert after.phase in (Phase.ASKING, Phase.STUCK) and after.units_over != 0
    assert after.outcome is Outcome.PARTIAL and len(after.cuts) == 1
    session.undo(after.version)
    again = settled(session)
    assert (again.phase, again.cuts, again.units_over) == (Phase.CHECK, (), 0)
    assert session.output().data == original


def test_a_cut_can_be_put_back(session_of):
    original = jpeg_photo(480, 360)
    session = session_of(original, budget=30)
    view = settled(session)
    start = segments(original)[1]
    for place in (4000, 12000):
        session.cut(view.version, start + place, 6)
        view = settled(session)
    assert [cut.offset for cut in view.cuts] == [start + 4000, start + 12000]
    session.put_back(view.version, 0)
    view = settled(session)
    assert [cut.offset for cut in view.cuts] == [start + 12000]


def test_pointing_at_a_plain_area_does_no_harm(session_of):
    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), (90, 120, 200)).save(buffer, "JPEG")
    session = session_of(buffer.getvalue(), budget=5)
    view = settled(session)
    for row, column in ((0, 0), (150, 200), (299, 399)):
        session.look_at(view.version, row, column)
        view = settled(session)
        assert view.phase in (Phase.STUCK, Phase.ASKING) and view.place and not view.error
    for row, column in ((300, 0), (0, 400)):
        with pytest.raises(BadActionError):
            session.look_at(view.version, row, column)


@pytest.mark.parametrize("scan", [b"", b"\x12", b"\xff", b"\xff" * 50, b"\xff\xd9"])
def test_hardly_any_scan(session_of, scan):
    original = jpeg_photo(64, 48)
    start = segments(original)[1]
    session = session_of(original[:start] + scan, budget=1, jobs=1)
    view = settled(session)
    assert view.phase is Phase.STUCK and view.units_over < 0
    session.look_at(view.version, 20, 20)
    view = settled(session)
    assert view.phase is Phase.STUCK and not view.error
    assert session.picture() and session.output().outcome is not Outcome.OPENS
    with pytest.raises(BadActionError):
        session.cut(view.version, start + len(scan), 3)


def test_cuts_outside_and_over_a_restart_marker_are_refused(session_of):
    original = jpeg_photo(480, 240, restart_marker_rows=2)
    session = session_of(original, budget=10)
    view = settled(session)
    start = segments(original)[1]
    marker = original.index(b"\xff\xd0", start)
    first, length = view.place
    assert (first, length) == (start, len(original) - start - 2)
    for piece in ((marker - 3, 8), (start - 1, 3), (len(original) - 3, 3), (start, 0)):
        with pytest.raises(BadActionError):
            session.cut(view.version, *piece)
        with pytest.raises(BadActionError):
            session.picture(piece)
    session.cut(view.version, marker - 9, 4)
    assert len(settled(session).cuts) == 1


def test_restart_markers_do_not_stop_a_person(session_of):
    original = jpeg_photo(480, 360, 2, restart_marker_rows=3)
    data, _ = with_junk(original, spread(original, 4, 2), 2)
    session = session_of(data, budget=0.5)
    Person(session, original).finish()
    assert share(original, session) > 0.95


@pytest.mark.parametrize("change", ["header", "no end", "trailing"])
def test_other_damage_is_shown_as_finished(session_of, change):
    original = jpeg_photo(480, 360)
    data = {
        "header": original[:2] + b"\x31\x32\x33" + original[2:],
        "no end": original[:-2],
        "trailing": original + b"hidden",
    }[change]
    session = session_of(data, budget=30)
    view = settled(session)
    assert view.phase is Phase.CHECK and all(cut.final for cut in view.cuts)
    assert len(view.cuts) == (change != "no end")
    assert session.output().data == original


@pytest.mark.parametrize("kind", ["progressive", "no picture"])
def test_files_that_cannot_be_asked_about(session_of, kind):
    data = {
        "progressive": jpeg_photo(200, 150, progressive=True),
        "no picture": b"\xff\xd8\xff" + random.Random(1).randbytes(500),
    }[kind]
    session = session_of(data, budget=5)
    view = settled(session)
    assert not view.can_guess and view.place is None and view.units_over is None
    assert view.phase is (Phase.OPENS if kind == "progressive" else Phase.STUCK)
    if kind == "progressive":
        assert view.size == (200, 150) and session.picture()
    else:
        with pytest.raises(BadActionError):
            session.picture()
    with pytest.raises(BadActionError):
        session.cut(view.version, 30, 3)
    with pytest.raises(BadActionError):
        session.look_at(view.version, 0, 0)


def test_pictures(session_of):
    original, data, junk = wrong_file()
    session = session_of(data, budget=0.05)
    settled(session)

    def opened(*args, **options):
        return Image.open(io.BytesIO(session.picture(*args, **options)))

    assert opened().size == (480, 360) and opened(width=120).size == (120, 90)
    part = opened(top=40, rows=80, left=100, columns=200)
    assert part.size == (200, 80)
    assert part.tobytes() == opened().crop((100, 40, 300, 120)).tobytes()
    trial = opened(junk[0], top=0, rows=100, width=240)
    right = Image.open(io.BytesIO(original)).convert("RGB")
    assert trial.size == (240, 50) and trial.convert("RGB").getpixel((5, 5)) is not None
    whole = opened(junk[0]).convert("RGB")
    unit = read_frame(segments(original)[0]).unit[1]
    assert whole.crop((0, 0, 480, unit)).tobytes() == right.crop((0, 0, 480, unit)).tobytes()


def test_a_place_that_is_right_is_not_asked_about_again(session_of):
    original, data, _ = wrong_file()
    session = session_of(data, budget=0.05)
    view = settled(session)
    asked = []
    for _ in range(3):
        if view.phase is not Phase.ASKING:
            break
        asked.append((view.broken_row, view.broken_column))
        session.look_at(view.version, 0, 0)  # the picture goes wrong somewhere else
        view = settled(session)
        session.cut(view.version, segments(data)[1] + 30, 1)
        view = settled(session)
        session.put_back(view.version, 0)
        view = settled(session)
    assert len(asked) == len(set(asked)) > 1
    assert original


def test_old_version_is_refused(session_of):
    original = jpeg_photo(240, 160)
    session = session_of(original, budget=10)
    view = settled(session)
    start = segments(original)[1]
    session.cut(view.version, start + 1000, 3)
    actions = [
        lambda: session.cut(view.version, start + 2000, 3),
        lambda: session.look_at(view.version, 10, 10),
        lambda: session.put_back(view.version, 0),
        lambda: session.undo(view.version),
    ]
    for action in actions:  # as a second tab would do
        with pytest.raises(StaleError):
            action()
    assert len(settled(session).cuts) == 1


def test_undo_during_a_search_drops_its_result(session_of):
    original, data, _ = wrong_file()
    session = session_of(data, budget=0.05)
    before = settled(session)
    session.look_at(before.version, 100, 100)
    working = session.view()
    session.undo(working.version)
    after = settled(session)
    time.sleep(1.5)  # the search would have ended by now
    assert session.view() == after
    assert (after.phase, after.choices, after.cuts) == (before.phase, before.choices, before.cuts)
    assert original


@pytest.mark.parametrize("moment", [0.1, 0.7, 1.4, 3])
def test_close_leaves_no_process(moment):
    before = set(multiprocessing.active_children())
    original = jpeg_photo(640, 480)
    data, _ = with_junk(original, spread(original, 8, 3), 3)
    session = open_session(FileType.JPEG, data, 1.0, 3)
    session.start()
    time.sleep(moment)
    begin = time.monotonic()
    session.close()
    assert time.monotonic() - begin < 15
    assert set(multiprocessing.active_children()) <= before


def test_an_error_is_told_and_forgotten(session_of, monkeypatch):
    original = jpeg_photo(240, 160)
    session = session_of(original, budget=10)
    view = settled(session)
    real = session._think
    monkeypatch.setattr(session, "_think", lambda state, current: 1 / 0)
    session.look_at(view.version, 50, 50)
    view = settled(session)
    assert view.phase is Phase.STUCK and view.error and "division" not in view.error
    monkeypatch.setattr(session, "_think", real)
    session.undo(view.version)
    assert settled(session).phase is Phase.CHECK and session.view().error is None


ACTIONS = st.lists(
    st.tuples(
        st.sampled_from(["cut", "right", "look", "choose", "undo", "back", "output", "picture"]),
        st.integers(0, 10**6),
    ),
    max_size=8,
)


# Fewer lengths make every search much faster, and here it does not matter what is found.
@patch("needfix.formats.jpeg_search.LENGTHS", range(5, 7))
@patch("needfix.formats.jpeg_search.LONG_LENGTHS", range(25, 26))
@patch("needfix.jpeg_session.LENGTHS", range(5, 7))
@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(ACTIONS)
def test_any_order_of_actions_keeps_the_rules(actions):
    original = jpeg_photo(160, 120, restart_marker_rows=4)
    data, junk = with_junk(original, [600, 1500, 2600, 3500], 2)
    session = open_session(FileType.JPEG, data, 0.05, 1)
    session.start()
    start = segments(data)[1]
    try:
        for name, number in actions:
            view = settled(session)
            try:
                if name == "cut":
                    session.cut(view.version, start + number % 5000, 1 + number % 30)
                elif name == "right":
                    session.cut(view.version, *junk[number % 4])
                elif name == "look":
                    session.look_at(view.version, number % 130, number // 130 % 170)
                elif name == "choose" and view.choices:
                    choice = view.choices[number % len(view.choices)]
                    session.cut(view.version, choice.offset, choice.length)
                elif name == "undo":
                    session.undo(view.version)
                elif name == "back":
                    session.put_back(view.version, number % 5)
                elif name == "picture":
                    assert session.picture((start + number % 5000, 3), width=50)
                else:
                    assert session.output().outcome is not Outcome.VERIFIED
            except BadActionError:
                pass
        view = settled(session)
        ends = [cut.offset + cut.length for cut in view.cuts]
        assert all(a <= b.offset for a, b in zip(ends, view.cuts[1:], strict=False))
        assert not view.error and session.data == data
        result = session.output()
        assert (result.outcome is Outcome.OPENS) == (view.phase is Phase.CHECK) or view.choices
        if view.units_over == 0 and view.outcome is Outcome.OPENS:
            assert rate(result.data) is Outcome.OPENS
    finally:
        session.close()
