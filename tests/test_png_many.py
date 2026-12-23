import random
import time
import zlib

import pytest
from images import png

from needfix.crc import combine
from needfix.deletions import remove
from needfix.formats import analyze
from needfix.formats.png_many import ManyPieces, Task, near_to_far
from needfix.formats.png_picture import Layout
from needfix.formats.png_stream import Header
from needfix.identify import FileType

PNG = png(idat_size=10**9)
REGION = next(r for r in analyze(FileType.PNG, PNG).regions if r.label == "IDAT #1")
GOOD = PNG[REGION.offset + 8 : REGION.offset + REGION.length - 4]
CRC = zlib.crc32(b"IDAT" + GOOD)


def damage(seed, count):
    """The good data with junk, and where the junk is."""
    rng = random.Random(seed)
    data, junk, position = b"", [], 0
    for place in sorted(rng.sample(range(200, len(GOOD) - 200), count)):
        data += GOOD[position:place]
        junk.append((len(data), rng.randint(4, 20)))
        data += rng.randbytes(junk[-1][1])
        position = place
    return data + GOOD[position:], tuple(junk)


def problem(body, crc=CRC, seconds=40):
    header = Header.parse(PNG[16:29])
    layout = Layout.of(header)
    surplus, deadline = len(body) - len(GOOD), time.monotonic() + seconds
    return ManyPieces(header, layout, b"", body, surplus, b"IDAT", crc, deadline)


def test_windows_cover_everything_once():
    for reach in (0, 5, 8191, 8192, 100_000):
        windows = near_to_far(reach)
        covered = sorted(place for low, high in windows for place in range(low, high + 1))
        assert covered == list(range(reach + 1)) and windows[0][1] == reach


def test_three_pieces_are_found():
    body, _ = damage(1, 3)
    found = next(iter(problem(body).search(jobs=1)))
    assert remove(body, found) == GOOD


def test_same_result_with_several_processes():
    body, _ = damage(2, 3)
    assert remove(body, next(iter(problem(body).search(jobs=3)))) == GOOD


@pytest.mark.parametrize("known", [0, 1, 2])
def test_crc_chooses_between_twins_and_finds_the_last_piece(known):
    """Two of three deletions are known up to a few bytes. The third one lies anywhere."""
    body, junk = damage(3, 3)
    many = problem(body)
    guessed = [place for index, place in enumerate(junk) if index != known]
    task = Task()
    for offset, length in guessed:
        gone = sum(n for o, n in task.deletions if o < offset)
        near = [offset - gone + step for step in (3, -4, 0, 5, 1)]
        task = task.with_deletion(near, length, 1.0)
    assert remove(body, task.deletions) != remove(body, tuple(guessed))
    results = many.work(task).results
    assert GOOD in [remove(body, deletions) for deletions in results]


def test_all_twins_and_nothing_left():
    body, junk = damage(4, 2)
    task = Task()
    for offset, length in reversed(junk):
        task = task.with_deletion([offset + 2, offset, offset - 1], length, 1.0)
    assert GOOD in [remove(body, d) for d in problem(body).work(task).results]


def test_accidental_crc_is_not_a_result():
    """The CRC of the wrong data is right here, but it does not unpack to the picture."""
    body, junk = damage(5, 3)
    wrong = remove(body, ((0, sum(length for _, length in junk)),))
    many = problem(body, crc=zlib.crc32(b"IDAT" + wrong))
    assert many.work(Task()).results == []


def test_touching_deletions_become_one():
    task = Task().with_deletion([10, 11], 5, 1.0).with_deletion([8, 9], 4, 1.0)
    assert task.deletions == combine(((10, 5),), ((8, 4),)) == ((8, 9),)
    assert task.twins == ((8,),)


def test_cost_prefers_calm_pictures_with_few_deletions():
    assert Task(((1, 2),), ((1,),), 100.0).cost < Task(((1, 2),), ((1,),), 50.0).cost
    assert Task(((1, 2),), ((1,),), 50.0).cost < Task(((1, 2), (5, 1)), ((1,), (5,)), 50.0).cost


def test_exact_search_waits_when_much_is_left(monkeypatch):
    """With 80 bytes too many there are hardly just two pieces, so the picture comes first."""
    asked = []

    def spy(*args, **options):
        asked.append(args[1])
        return iter(())

    monkeypatch.setattr("needfix.formats.png_many.find_deletions", spy)
    junk = bytes(range(60, 100))
    long = problem(GOOD[:9000] + junk + GOOD[9000:15000] + junk + GOOD[15000:])
    step = long.work(Task())
    assert asked == [] and step.results == []
    later = [(cost, task) for cost, task in step.tasks if task.only_finish]
    assert len(later) == 1 and later[0][0] > min(cost for cost, _ in step.tasks)
    long.work(later[0][1])
    assert asked == [80]
    short = problem(damage(5, 2)[0])
    assert not any(task.only_finish for _, task in short.work(Task()).tasks)
    assert len(asked) == 2


def test_parts_of_a_window_give_the_guesses_of_the_whole():
    body, _ = damage(7, 4)
    whole, split = problem(body), problem(body)
    split.parts = 4
    first = min(whole.work(Task()).tasks, key=lambda item: item[0])[1]
    pieces = [task for _, task in split.work(Task()).tasks if task.window == first.window]
    pieces = [task for task in pieces if task.lengths == first.lengths]
    assert len(pieces) == 4 and len({task.part for task in pieces}) == 4
    alone = {task.deletions: task.points for _, task in whole.work(first).tasks}
    together = {t.deletions: t.points for piece in pieces for _, t in split.work(piece).tasks}
    best = sorted(alone, key=lambda deletions: -alone[deletions])[:6]
    assert all(together[deletions] == pytest.approx(alone[deletions]) for deletions in best)


def test_crc_finds_a_twin_that_is_not_the_likeliest_one():
    """Nine deletions with twelve twins each cannot all be combined, the likely ones must be."""
    body, junk = damage(5, 10)
    twins = [tuple(dict.fromkeys((offset + k) for k in range(12))) for offset, _ in junk[:9]]
    twins[3] = (junk[3][0] + 5, junk[3][0] + 9, *(o for o in twins[3] if o < junk[3][0] + 5))
    deletions = tuple(
        (choices[0], length) for choices, (_, length) in zip(twins, junk, strict=False)
    )
    step = problem(body).work(Task(deletions, tuple(twins)))
    assert remove(body, step.results[0]) == GOOD


@pytest.mark.parametrize("left", [1, 2])
def test_crc_corrects_a_twin_and_finds_the_last_pieces(left):
    """A person or the engine chose a place that looks right but is a few bytes off."""
    body, junk = damage(3, 6)
    known = junk[: 6 - left]
    twins = [(offset, offset + 1, offset + 2) for offset, _ in known]
    twins[1] = (junk[1][0] + 1, junk[1][0], junk[1][0] + 2)
    twins[2] = (junk[2][0] - 3, junk[2][0] + 4, junk[2][0])
    deletions = tuple((twin[0], length) for twin, (_, length) in zip(twins, known, strict=True))
    task = Task(deletions, tuple(twins))
    step = problem(body).work(task)
    results = step.results
    for _, later in step.tasks:
        if later.only_finish and not results:
            results = problem(body).work(later).results
    assert remove(body, results[0]) == GOOD


def test_one_long_piece_in_a_large_chunk_waits_for_its_turn(monkeypatch):
    """The CRC of a large chunk takes long, and one piece is rarely longer than 64 bytes."""
    monkeypatch.setattr("needfix.formats.png_many._SMALL", 1000)
    body = GOOD[:9000] + bytes(range(100, 200)) + GOOD[9000:]
    step = problem(body).work(Task())
    assert step.results == []
    (later,) = [task for _, task in step.tasks if task.only_finish]
    assert remove(body, problem(body).work(later).results[0]) == GOOD
    short = GOOD[:9000] + bytes(range(100, 130)) + GOOD[9000:]
    assert remove(short, problem(short).work(Task()).results[0]) == GOOD


@pytest.mark.parametrize("spare", [0, 1])
def test_one_rough_deletion_is_replaced_by_two_exact_ones(spare):
    """Two pieces close to each other look like one. In the end the CRC tells them apart."""
    rng = random.Random(6)
    places, lengths = (7000, 16000, 16240, 30000, 41000), (9, 8, 7, 12, 5)
    body, junk, position = b"", [], 0
    for place, length in zip(places, lengths, strict=True):
        body += GOOD[position:place]
        junk.append((len(body), length))
        body += rng.randbytes(length)
        position = place
    body += GOOD[position:]
    rough = junk[1][0] + 100, junk[1][1] + junk[2][1] - spare
    deletions = (junk[0], rough, *junk[3:])
    twins = tuple((offset, offset + 2) for offset, _ in deletions)
    off = junk[3][0]
    twins = (
        (junk[0][0] + 3, junk[0][0] + 4, junk[0][0]),
        twins[1],
        tuple(range(off + 5, off - 1, -1)),
        twins[3],
    )
    chosen = tuple((twin[0], length) for twin, (_, length) in zip(twins, deletions, strict=True))
    whole = problem(body)
    step = whole.work(Task(chosen, twins))
    assert step.results == []
    results = [r for _, t in step.tasks if t.redo is not None for r in whole.work(t).results]
    assert GOOD in [remove(body, result) for result in results]


def test_rough_deletions_are_only_replaced_in_the_end():
    body, junk = damage(5, 6)
    task = Task(junk[:2], tuple((offset,) for offset, _ in junk[:2]))
    assert all(task.redo is None for _, task in problem(body).work(task).tasks)
