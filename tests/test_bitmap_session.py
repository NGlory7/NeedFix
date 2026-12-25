import io
import random
import time
from dataclasses import replace

import pytest
from bitmaps import HEALTHY as HEALTHY_BMP
from bitmaps import field
from gifs import HEALTHY as HEALTHY_GIF
from gifs import Frame, animation, gif, picture
from PIL import Image
from test_bmp_puzzle import truth_of
from test_bmp_repair import photo as bmp_photo
from test_gif_repair import pictures

from needfix.bench import right_share
from needfix.bitmap_session import GifSession
from needfix.edits import apply_edits
from needfix.formats import Outcome, RepairResult
from needfix.formats.bmp import read_info
from needfix.identify import FileType
from needfix.screens import open_session
from needfix.session import BadActionError, By, Phase, StaleError


@pytest.fixture
def session_of():
    sessions = []

    def start(kind, data, budget=20.0):
        session = open_session(kind, data, budget, 1)
        sessions.append(session)
        session.start()
        return session

    yield start
    for session in sessions:
        session.close()


def settled(session, seconds=40):
    end = time.monotonic() + seconds
    view = session.view()
    while view.phase is Phase.WORKING and time.monotonic() < end:
        view = session.wait(view.version, 1)
    assert view.phase is not Phase.WORKING
    return view


def _shifted_spot(session):
    """A place between the two pieces of junk."""
    puzzle, cuts = session._state.puzzle, session._state.deletions
    return puzzle.row_of((cuts[0][0] + cuts[1][0]) // 2, cuts), 100


def damaged_file(kind, seed=1):
    """A photo with two pieces of junk far from each other, and where they are."""
    if kind is FileType.BMP:
        original = bmp_photo("RGB", 300, 200)
        start = read_info(original).start
        where = [start + 40 * 900 + 100, start + 150 * 900 + 300]
    else:
        original = gif(Frame(picture(300, 220), interlaced=True))
        [part] = pictures(original)
        where = [part.data + 256 * 12 + 60, part.data + 256 * 50 + 90]
    return original, *truth_of(original, where, [9, 14], seed)


BOTH = pytest.mark.parametrize("kind", [FileType.GIF, FileType.BMP])


@BOTH
def test_auto_then_check(session_of, kind):
    original, data, truth = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    assert view.phase is Phase.CHECK and view.outcome is Outcome.OPENS
    assert view.surplus == 23 == sum(cut.length for cut in view.cuts)
    assert [cut.by for cut in view.cuts] == [By.ENGINE] * 2
    assert all(0 <= cut.row < view.size[1] for cut in view.cuts)
    assert view.can_guess and view.unit and view.page is None and view.error is None
    assert view.place[0] <= truth[0][0] < truth[1][0] < sum(view.place)
    assert right_share(original, session.output().data) > 0.95


@BOTH
def test_choices_shift_the_picture_differently(session_of, kind):
    original, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    before = session.output()
    session.look_at(view.version, 100, 40)
    view = settled(session)
    assert view.phase is Phase.ASKING and view.choices
    assert (view.broken_row, view.broken_column) == (100, 40)
    left, top, columns, rows = view.zoom
    assert left <= 40 < left + columns and top <= 100 < top + rows
    now = session.picture(top=top, rows=rows, left=left, columns=columns)
    names = [(cut.offset, cut.length) for cut in view.choices]
    assert len(set(names)) == len(names)
    shown = [
        session.picture(name, top=top, rows=rows, left=left, columns=columns) for name in names
    ]
    assert any(one != now for one in shown)
    whole = session.picture(names[0])
    session.cut(view.version, *names[0])
    view = settled(session)
    assert view.phase is Phase.CHECK and session.picture() == whole
    after = session.output()
    assert after.data != before.data and len(after.data) == len(before.data) == len(original)
    session.undo(view.version)
    view = settled(session)
    assert view.phase is Phase.ASKING
    session.undo(view.version)
    settled(session)
    assert session.output().data == before.data


@BOTH
def test_put_back_and_no_return(session_of, kind):
    _, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    gone = view.cuts[0]
    session.put_back(view.version, 0)
    view = settled(session)
    assert (gone.offset, gone.length) not in [(cut.offset, cut.length) for cut in view.cuts]
    assert view.phase in (Phase.CHECK, Phase.STUCK)


@BOTH
def test_by_hand(session_of, kind):
    original, data, truth = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    session.look_at(view.version, 100, 40)
    view = settled(session)
    tried = session.picture(truth[1])
    session.cut(view.version, *truth[1])
    view = settled(session)
    assert view.phase is Phase.CHECK
    mine = [cut for cut in view.cuts if (cut.offset, cut.length) == truth[1]]
    assert [cut.by for cut in mine] == [By.PERSON]
    assert right_share(original, session.output().data) > 0.95
    assert Image.open(io.BytesIO(tried)).size == view.size
    with pytest.raises(BadActionError):
        session.cut(view.version, *truth[1])
    with pytest.raises(BadActionError):
        session.cut(view.version, 2, 5)


@BOTH
def test_too_many_deleted(session_of, kind):
    _, data, truth = damaged_file(kind)
    session = session_of(kind, data)
    view = settled(session)
    session.cut(view.version, truth[0][0], 60)
    view = settled(session)
    assert view.phase is Phase.STUCK and "23 fazla bayt" in view.error and "60 bayt" in view.error
    assert view.outcome is Outcome.PARTIAL
    assert session.output().outcome is Outcome.PARTIAL and session.picture()
    session.undo(view.version)
    assert settled(session).phase is Phase.CHECK


@BOTH
def test_output_is_what_is_seen(session_of, kind):
    _, data, _ = damaged_file(kind)
    session = session_of(kind, data)
    settled(session)
    result = session.output()
    assert apply_edits(data, result.edits) == result.data
    with Image.open(io.BytesIO(result.data)) as image:
        there = image.convert("RGB").tobytes()
    with Image.open(io.BytesIO(session.picture())) as image:
        assert image.convert("RGB").tobytes() == there
    small = Image.open(io.BytesIO(session.picture(width=100)))
    assert small.width == 100


@pytest.mark.parametrize("kind", ["photo", "animation", "interlaced", "one colour", "smallest"])
def test_healthy_gif(session_of, kind):
    data = HEALTHY_GIF[kind]()
    session = session_of(FileType.GIF, data)
    view = settled(session)
    assert view.phase is Phase.CHECK and view.cuts == () and view.surplus == 0
    assert session.output().data == data
    session.look_at(view.version, 0, 0)
    view = settled(session)
    assert view.phase is Phase.STUCK and view.error


def test_healthy_bmp(session_of):
    for make in HEALTHY_BMP.values():
        data = make()
        session = session_of(FileType.BMP, data)
        assert settled(session).phase is Phase.CHECK
        assert session.output().data == data and session.picture()


def test_every_picture_of_an_animation(session_of):
    original = animation(4, 200, 150)
    parts = pictures(original)
    data, truth = truth_of(original, [parts[1].data + 900, parts[3].data + 700], [9, 5])
    session = session_of(FileType.GIF, data)
    view = settled(session)
    assert view.page == (1, 4)  # the first one with junk
    assert [cut.final for cut in view.cuts] == [False, True]
    seen = set()
    for page in range(4):
        session.turn_to(view.version, page)
        view = settled(session)
        assert view.page == (page, 4) and view.phase is Phase.CHECK
        seen.add(session.picture())
    assert len(seen) == 4
    assert [cut.final for cut in view.cuts] == [True, False] and view.can_undo is False
    for page in (-1, 4):
        with pytest.raises(BadActionError):
            session.turn_to(view.version, page)
    assert view.surplus == sum(length for _, length in truth)


def test_colours_that_are_wrong(session_of):
    """The engine puts the junk among the colours at a wrong place, and the person sees it."""
    original = gif(Frame(picture(200, 150)))
    at = 13 + 300
    data = original[:at] + random.Random(1).randbytes(8) + original[at:]
    session = session_of(FileType.GIF, data)
    settled(session)
    state = session._state
    wrong = 600
    session._state = replace(state, places=(wrong,))
    session._version += 1
    view = session.view()
    assert right_share(original, session.output().data) < 0.9
    assert [(cut.offset, cut.length, cut.final) for cut in view.cuts] == [(13 + wrong, 8, True)]
    with Image.open(io.BytesIO(session.picture())) as image:
        shown = image.convert("RGB").tobytes()
    with Image.open(io.BytesIO(session.output().data)) as image:
        assert image.convert("RGB").tobytes() == shown
    # Point at a pixel whose colour is wrong.
    with Image.open(io.BytesIO(original)) as image:
        truth = image.convert("RGB").tobytes()
    place = next(n for n in range(40 * 200, 150 * 200) if shown[3 * n :][:3] != truth[3 * n :][:3])
    session.look_at(view.version, *divmod(place, 200))
    view = settled(session)
    assert view.phase is Phase.ASKING and 2 <= len(view.choices) <= 12
    names = [(cut.offset, cut.length) for cut in view.choices]
    assert len(set(names)) == len(names)
    pictures_of = {session.picture(name) for name in names}
    assert len(pictures_of) == len(names)
    right = names.index((at, 8))
    session.cut(view.version, *names[right])
    view = settled(session)
    assert view.phase is Phase.CHECK and session.output().data == original
    assert [(cut.offset, cut.length) for cut in view.cuts] == [(at, 8)]
    session.undo(view.version)
    session.undo(settled(session).version)
    assert right_share(original, session.output().data) < 0.9


def test_the_engine_asks_where_it_got_stuck(session_of, monkeypatch):
    original, data, truth = damaged_file(FileType.GIF)
    session = session_of(FileType.GIF, data)
    settled(session)
    open_end = truth[0], (truth[1][0] + 80, 14)
    session._state = replace(session._state, solutions=(open_end,), phase=Phase.WORKING)
    with session._changed:
        session._version += 1
        session._changed.notify_all()
    view = settled(session)
    assert view.phase is Phase.ASKING and view.choices and view.zoom
    assert view.outcome is Outcome.PARTIAL
    first = view.choices[0]
    session.cut(view.version, first.offset, first.length)
    view = settled(session)
    assert view.phase is Phase.CHECK
    assert right_share(original, session.output().data) > 0.95


def test_what_was_chosen_stays_when_something_else_is_put_back(session_of):
    original, data, truth = damaged_file(FileType.GIF)
    session = session_of(FileType.GIF, data)
    view = settled(session)
    session.look_at(view.version, *_shifted_spot(session))
    view = settled(session)
    choice = view.choices[-1]
    session.cut(view.version, choice.offset, choice.length)
    view = settled(session)
    mine = [cut for cut in view.cuts if cut.by is By.PERSON]
    assert mine
    index = next((n for n, cut in enumerate(view.cuts) if cut.by is By.ENGINE), None)
    if index is not None:
        session.put_back(view.version, index)
        view = settled(session)
        assert set(mine) <= {cut for cut in view.cuts if cut.by is By.PERSON}


def test_nobody_waits_long_for_a_question(session_of, monkeypatch):
    """When the time is up, what was found so far has to do."""
    _, data, truth = damaged_file(FileType.GIF)
    session = session_of(FileType.GIF, data)
    view = settled(session)
    monkeypatch.setattr("needfix.bitmap_session._MOST_SECONDS", 0.5)

    def slow(self, deletions, fixed, banned, spot, stopped):
        while not stopped():
            time.sleep(0.02)
        return [((truth[0][0] + 1, truth[0][1]), truth[1])]

    monkeypatch.setattr("needfix.formats.gif_puzzle.GifPuzzle.others", slow)
    begin = time.monotonic()
    session.look_at(view.version, 100, 40)
    view = settled(session, 5)
    assert time.monotonic() - begin < 3
    assert view.phase is Phase.ASKING and len(view.choices) == 1


def test_a_picture_that_does_not_open(session_of, monkeypatch):
    """Nothing in it can be decided, and other programs cannot open it either."""
    healthy = gif(Frame(picture(60, 40)))
    [part] = pictures(healthy)
    broken = healthy[: part.data + 40] + bytes(3) + healthy[part.data + 200 :]
    result = RepairResult(Outcome.PARTIAL, broken, (), (), 0, 0)
    monkeypatch.setattr(GifSession, "_repair", staticmethod(lambda *_: (result, None)))
    session = session_of(FileType.GIF, broken)
    view = settled(session)
    assert view.phase is Phase.STUCK and view.size is None
    with pytest.raises(BadActionError):
        session.picture()


def test_files_without_pages(session_of):
    compressed = field(bmp_photo("P"), 30, 1)
    session = session_of(FileType.BMP, compressed)
    view = settled(session)
    assert view.phase in (Phase.OPENS, Phase.STUCK) and not view.can_guess and view.place is None
    session = session_of(FileType.GIF, b"GIF89a" + bytes(40))
    view = settled(session)
    assert view.phase is Phase.STUCK and view.size is None and view.place is None
    with pytest.raises(BadActionError):
        session.picture()
    with pytest.raises(BadActionError):
        session.look_at(view.version, 0, 0)
    with pytest.raises(BadActionError):
        session.turn_to(view.version, 0)
    assert session.output().outcome is Outcome.FAILED


def test_decisions_belong_to_a_version(session_of):
    _, data, truth = damaged_file(FileType.BMP)
    session = session_of(FileType.BMP, data)
    view = settled(session)
    with pytest.raises(StaleError):
        session.cut(view.version - 1, *truth[0])
    with pytest.raises(BadActionError):
        session.look_at(view.version, 5000, 0)


def test_closing_while_it_searches(session_of):
    noise = random.Random(1).randbytes(1500 * 1500 * 3)
    header = bmp_photo("RGB", 200, 150)[:54]
    data = field(field(header, 18, 1500), 22, 1500) + noise + bytes(300)
    session = session_of(FileType.BMP, data, 60)
    begin = time.monotonic()
    time.sleep(0.3)
    session.close()
    assert time.monotonic() - begin < 6
