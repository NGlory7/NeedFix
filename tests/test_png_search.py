import random
import time
import zlib

import pytest
from images import png, png_of_kind

from needfix.formats import analyze
from needfix.formats.png_picture import Layout, judge
from needfix.formats.png_search import LENGTHS, Picture, find_alarms, guesses
from needfix.formats.png_stream import Header
from needfix.identify import FileType


def body_of(data):
    region = next(r for r in analyze(FileType.PNG, data).regions if r.label == "IDAT #1")
    layout = Layout.of(Header.parse(data[16:29]))
    assert layout is not None
    return data[region.offset + 8 : region.offset + region.length - 4], layout


BODY, LAYOUT = body_of(png(idat_size=10**9))


def damaged(body, seed, count=3):
    """Insert junk and return where the first piece is."""
    rng = random.Random(seed)
    places = sorted(rng.sample(range(100, len(body) - 100), count), reverse=True)
    for place in places:
        length = rng.randint(4, 20)
        body = body[:place] + rng.randbytes(length) + body[place:]
    return body, places[-1], length


def cut(data, offset, length):
    return data[:offset] + data[offset + length :]


def test_windows_cover_the_first_junk():
    hits = close = 0
    for seed in range(40):
        data, offset, _ = damaged(BODY, seed)
        alarms = find_alarms(Picture(LAYOUT), data)
        near, far = (
            any(low <= offset <= high for low, high in windows[:4])
            for windows in (alarms.windows, alarms.far_windows)
        )
        close += near
        hits += near or far
    assert hits >= 37 and close >= 28


def test_true_deletion_is_among_the_first_guesses():
    hits = 0
    for seed in range(24):
        data, offset, length = damaged(BODY, seed)
        alarms = find_alarms(Picture(LAYOUT), data)
        windows = alarms.windows + alarms.far_windows
        window = next((w for w in windows if w[0] <= offset <= w[1]), windows[0])
        found = guesses(Picture(LAYOUT), data, window, range(1, 21), time.monotonic() + 30)
        best = [cut(data, guess.offset, guess.length) for guess in found[:5]]
        hits += cut(data, offset, length) in best and found[0].gain > 0
    assert hits >= 16


def test_guesses_are_sorted_and_inside_the_window():
    data, _, _ = damaged(BODY, 1)
    found = guesses(Picture(LAYOUT), data, (500, 560), range(3, 6), time.monotonic() + 30)
    assert found and [g.gain for g in found] == sorted((g.gain for g in found), reverse=True)
    assert all(500 <= g.offset <= 560 and 3 <= g.length <= 5 for g in found)


def test_picture_is_the_same_in_one_or_several_steps():
    start = Picture(LAYOUT)
    before = (start.tail, start.previous, start.calm)
    whole = start.after(BODY[:9000])
    parts = start.after(BODY[:1234]).after(BODY[1234:5000]).after(BODY[5000:9000])
    assert (start.tail, start.previous, start.calm) == before
    assert (whole.tail, whole.previous) == (parts.tail, parts.previous)
    assert parts.calm.endswith(whole.calm[-500:]) and whole.calm


def test_healthy_picture_raises_no_alarm():
    assert find_alarms(Picture(LAYOUT), BODY).windows == ()


def test_sharp_edges_do_not_hide_the_junk():
    stride, rows = 901, []
    for y in range(160):
        shade = 250 if y // 40 % 2 else 5
        noise = random.Random(y)
        rows.append(b"\0" + bytes((shade + noise.randrange(6)) % 256 for _ in range(stride - 1)))
    body = zlib.compress(b"".join(rows))
    layout = Layout(stride, 3, stride * 160)
    assert find_alarms(Picture(layout), body).windows  # an edge looks like junk at first
    offset = len(body) * 2 // 3
    data = body[:offset] + random.Random(9).randbytes(12) + body[offset:]
    windows = find_alarms(Picture(layout), data).windows
    assert any(low <= offset <= high for low, high in windows[:5])


def test_deadline_is_respected():
    data, _, _ = damaged(BODY, 2)
    start = time.monotonic()
    guesses(Picture(LAYOUT), data, (1000, 1700), LENGTHS[1], start)
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("kind", ["palette", "one-bit", "grey-alpha"])
def test_other_kinds_of_pictures(kind):
    body, layout = body_of(png_of_kind(kind))
    data, offset, _ = damaged(body, 3, count=2)
    window = (max(0, offset - 30), offset + 30)
    assert guesses(Picture(layout), data, window, range(1, 21), time.monotonic() + 30)
    find_alarms(Picture(layout), data)


@pytest.mark.parametrize("data", [b"", b"x", b"\x78", bytes(300), b"\xff" * 300])
def test_hopeless_data(data):
    for window in find_alarms(Picture(LAYOUT), data).windows:
        guesses(Picture(LAYOUT), data, window, range(1, 5), time.monotonic() + 5)


def test_guesses_are_the_same_as_one_by_one(monkeypatch):
    data, _, _ = damaged(BODY, 6)
    window = find_alarms(Picture(LAYOUT), data).windows[0]
    window = (window[1] - 250, window[1])
    together = guesses(Picture(LAYOUT), data, window, range(1, 13), time.monotonic() + 60)

    def one_by_one(attempts, layout):
        return [judge(rows, previous, layout) for rows, previous in attempts]

    monkeypatch.setattr("needfix.formats.png_search.judge_all", one_by_one)
    single = guesses(Picture(LAYOUT), data, window, range(1, 13), time.monotonic() + 60)
    assert together == single and len(together) > 20


def test_noise_in_front_of_a_window_speaks_against_it():
    """Behind the first junk everything is noise, so calm in there proves little."""
    data, _, _ = damaged(BODY, 5)
    window = find_alarms(Picture(LAYOUT), data).windows[0]
    arguments = Picture(LAYOUT), data, window, range(1, 5), time.monotonic() + 30
    free, doubted = guesses(*arguments), guesses(*arguments, doubt=500.0)
    assert free[0].gain > 0.5 and doubted[0].gain < 0.01


def test_later_windows_are_doubted_more():
    data, offset, _ = damaged(BODY, 5, count=1)
    alarms = find_alarms(Picture(LAYOUT), data[:offset] + bytes(range(1, 200)) + data[offset:])
    doubts = [alarms.doubts[window] for window in sorted(alarms.windows)]
    assert doubts[0] < 30 and all(doubt >= 0 for doubt in doubts)


def test_an_edge_in_front_of_the_last_junk_raises_no_doubt():
    """Junk was found behind it, so the picture was all right there."""
    rows = [bytes([0]) + bytes([20 + y % 3] * 270) for y in range(30)]
    rows += [bytes([0]) + random.Random(y).randbytes(270) for y in range(12)]  # like an edge
    rows += [bytes([0]) + bytes([90 + y % 3] * 270) for y in range(30)]
    data = zlib.compress(b"".join(rows))
    data += bytes(200)
    layout = Layout.of(Header(90, 200, 8, 2, False))
    edge = find_alarms(Picture(layout), data)
    known = find_alarms(Picture(layout), data, checked=len(data) - 260)
    last = max(edge.windows)
    assert edge.doubts[last] > 100 and known.doubts[last] < 10
