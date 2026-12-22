"""Guess where junk is by looking at the picture that is unpacked so far."""

import math
import time
import zlib
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from heapq import nlargest
from itertools import accumulate

from needfix.formats.png_picture import (
    SEGMENT,
    CalmModel,
    Layout,
    judge,
    judge_all,
    roughness,
    unfilter,
)

LENGTHS = (range(1, 25), range(25, 65))
"""The lengths of junk that are looked for, the likely ones first."""

_MAX_FILTER = 4
_STEP = 64
"""Compressed data is unpacked in steps of this many bytes."""
_KEEP_CALM = 4000
_ENOUGH_CALM = 400
_MAX_EVIDENCE = 8.0

_LOOK_AHEAD = 8 * 1024 * 1024
"""How many unpacked bytes the search for an alarm covers at most."""
_ALARM_DROP = 30.0
_BEFORE, _BEHIND = 600, 150
"""How far around an alarm the junk is looked for."""
_FAR_BEFORE = (1500,)
"""How far in front of an alarm it may be, though that is rare."""

_FIRST_LOOK = 2500
_MOST_WAITING = 1024 * 1024
"""Unpacked rows are kept until there are so many bytes, and then judged together."""
_LOOKS = ((9_000, 120, 12), (100_000, 40, 40))
"""Horizon in bytes, and how many guesses stay: at least so many, at least one in so many."""
_NOISE_SAMPLES, _NOISE_LENGTH = 150, 10


@dataclass(frozen=True, slots=True)
class Guess:
    """Deleting `length` bytes at `offset` makes the picture calmer by `gain`."""

    offset: int
    length: int
    gain: float


def _extend(decoder: "zlib._Decompress", rows: bytearray, data: bytes, stride: int) -> bool:
    """Unpack more data; False if it is invalid or a row has an impossible filter."""
    try:
        new = decoder.decompress(data)
    except zlib.error:
        return False
    first = -len(rows) % stride
    if first < len(new) and max(new[first::stride]) > _MAX_FILTER:
        rows += new[:first]
        return False
    rows += new
    return True


class Picture:
    """The picture unpacked from data that is taken as right. Never changes."""

    __slots__ = ("_decoder", "calm", "layout", "previous", "tail")

    def __init__(self, layout: Layout) -> None:
        self.layout = layout
        self._decoder = zlib.decompressobj()
        self.tail = b""
        """The beginning of the row that is not complete yet."""
        self.previous = bytes(layout.stride - 1)
        """The last complete row, without its filter byte and unfiltered."""
        self.calm = b""
        """The roughness of all complete rows, or of the last ones."""

    def decoder(self) -> "zlib._Decompress":
        """A decoder that continues behind the picture."""
        return self._decoder.copy()

    def after(self, data: bytes) -> "Picture":
        """The picture with more data, which must be possible to unpack."""
        twin = Picture(self.layout)
        twin._decoder = self._decoder.copy()
        rows = self.tail + twin._decoder.decompress(data)
        stride = self.layout.stride
        count = len(rows) // stride
        twin.tail = rows[count * stride :]
        twin.previous, twin.calm = self.previous, self.calm
        if count:
            matrix = unfilter(rows[: count * stride], self.previous, self.layout)
            twin.previous = matrix.crop((0, count, stride - 1, count + 1)).tobytes()
            twin.calm = (self.calm + roughness(matrix))[-_KEEP_CALM:]
        return twin


# --- where noise begins ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Alarms:
    """Where the picture seems to turn into noise."""

    windows: tuple[tuple[int, int], ...]
    """Stretches of the data that may hold the junk, the most likely ones first."""
    far_windows: tuple[tuple[int, int], ...]
    """The stretches in front of them, in the same order. Junk is rarely there."""
    doubts: dict[tuple[int, int], float]
    """How much noise there seems to be in front of each window. Junk that is behind
    noise is hardly the first piece."""
    reach: int
    """How much of the data can be unpacked at most."""


def find_alarms(picture: Picture, data: bytes, checked: int = 0) -> Alarms:
    """Look for noise in everything that can be unpacked.

    Sharp edges raise alarms too. The ones in front of `checked` are probably edges,
    because junk behind them was found already, so they come last.
    """
    layout = picture.layout
    decoder = picture.decoder()
    rows = bytearray(picture.tail)
    sizes: list[int] = []
    clean = True
    for start in range(0, len(data), _STEP):
        if not _extend(decoder, rows, data[start : start + _STEP], layout.stride):
            clean = False
            break
        sizes.append(len(rows))
        if len(rows) >= _LOOK_AHEAD:
            break
    values = judge(rows, picture.previous, layout)
    model = CalmModel.learn(picture.calm or values[: 4 * layout.segments])

    # The sum of the points up to a place tells how likely it is that everything in
    # front of it is calm and everything behind it is noise.
    turns: list[tuple[int, float]] = []
    best, turn = 0.0, 0
    sums = model.running(values)
    for index, total in enumerate(sums):
        if total > best:
            best, turn = total, index
        elif best - total > _ALARM_DROP:
            turns.append((turn, best))
            best, turn = total, index

    reach = min(len(sizes) * _STEP, len(data))
    places = []
    for turn, weight in turns:
        row, segment = divmod(turn, layout.segments)
        size = row * layout.stride + min(layout.stride, 1 + segment * SEGMENT)
        places.append((min(len(sizes), bisect_left(sizes, size) + 1) * _STEP, weight))
    if not clean:
        places.append((reach + _STEP, sums[-1]))
    windows = []
    far: dict[tuple[int, int], list[tuple[int, int]]] = {}
    start = 0
    for place, weight in places:
        # The step that failed may still begin with valid data.
        low, high = max(start, place - _BEFORE), min(len(data), reach + _STEP, place + _BEHIND)
        if low <= min(high, reach):
            window = low, high
            windows.append((weight, window))
            for before in _FAR_BEFORE:
                if (further := max(start, place - before)) < low:
                    far.setdefault(window, []).append((further, low - 1))
                    low = further
            start = high + 1
    # The junk is mostly at the likeliest place or at one of the first ones.
    likely = sorted(windows, key=lambda window: -window[0])[:2]
    new = [window for window in windows if window[1][1] >= checked]
    order = [*likely[:1], *new[:3], *likely[1:], *new[3:], *windows]
    near_ones = tuple(dict.fromkeys(window for _, window in order))
    far_ones = tuple(window for near in near_ones for window in far.get(near, ()))
    ends = tuple(layout.judged(size) for size in sizes)
    totals = [total for total, _ in _Rows(values, ends).score(model, (0.0, 0.0))]
    start = min(checked // _STEP, len(sizes))
    evidence = [*totals[:start], *accumulate(totals[start:], _log_of_sum)]
    doubts = {
        window: evidence[step] - totals[step]
        for window in (*near_ones, *far_ones)
        for step in [min(window[0] // _STEP, len(sizes))]
    }
    return Alarms(near_ones, far_ones, doubts, min(len(data), reach + _STEP))


# --- which deletion calms the picture ----------------------------------------


def _log_of_sum(a: float, b: float) -> float:
    """The logarithm of the sum of two numbers that are given as logarithms."""
    return max(a, b) + math.log1p(math.exp(-abs(a - b)))


@dataclass(frozen=True, slots=True)
class _Rows:
    """The roughness of unpacked rows, and how many segments there were after each step."""

    values: bytes = b""
    ends: tuple[int, ...] = ()

    def score(
        self, model: CalmModel, start: tuple[float, float], steps: Sequence[float] | None = None
    ) -> list[tuple[float, float]]:
        """The sum of the points and the evidence, at the start and after each step.

        The evidence tells how likely it is that the picture is calm up to some place and
        noise behind it. All places so far are considered, not only the best one.

        A few compressed bytes can unpack to thousands of equal bytes. They are not
        better evidence than other compressed bytes, so a step counts at most as much
        as a few segments. `steps` tells how large the steps were, if not all equal.
        """
        sums = model.running(self.values)
        total, evidence = start
        result = [start]
        before = 0
        for index, end in enumerate(self.ends):
            if end > before:
                limit = _MAX_EVIDENCE * (steps[index] if steps else 1.0)
                total += (sums[end] - sums[before]) * min(1.0, limit / (end - before))
                evidence = _log_of_sum(evidence, total)
                before = end
            result.append((total, evidence))
        return result


@dataclass(slots=True)
class _Try:
    """A deletion that is being looked at."""

    offset: int
    length: int
    tail: bytes
    """The incomplete row in front of the deletion."""
    previous: bytes
    front: int
    """How many steps the window has in front of that row."""
    ahead: _Rows = _Rows()
    """What follows, from that row on."""
    points: float = 0.0


class _Window:
    """All deletions that start in one stretch of the data."""

    def __init__(self, picture: Picture, data: bytes, window: tuple[int, int]) -> None:
        self._data = data
        self._low, self._high = window
        self._base = picture.after(data[: self._low])
        self._layout = picture.layout
        self._front = _Rows()
        self._steps: list[float] = []
        self._waiting: list[tuple[_Try, bytes, tuple[int, ...]]] = []
        self._size = 0

    def calm(self) -> bytes:
        """The roughness of the picture in front of the junk, as far as it is known."""
        if len(self._base.calm) >= _ENOUGH_CALM:
            return self._base.calm
        # Close to the start of the picture, the first half of the window helps.
        half = (self._high - self._low) / 2 / _STEP
        rows = sum(place <= half for place in accumulate(self._steps))
        end = self._front.ends[rows - 1] if rows else 0
        return self._base.calm + self._front.values[:end]

    def collect(
        self, offsets: range, lengths: range, deadline: float, every: int = 1
    ) -> list[_Try]:
        """Try all deletions that start there, or every so many, and look a little ahead."""
        data, layout = self._data, self._layout
        decoder = self._base.decoder()
        rows, previous = bytearray(self._base.tail), self._base.previous
        values, last = b"", self._low
        ends: list[int] = []
        steps: list[float] = []
        horizon = max(2 * layout.stride, _FIRST_LOOK)
        tries = []
        number = 0
        for offset in range(self._low, offsets.stop):
            if time.monotonic() > deadline:
                break
            tail = bytes(rows)
            for length in lengths if offset >= offsets.start else ():
                if offset + length > len(data):
                    break
                number += 1
                if number % every:
                    continue
                if offset > self._low and data[offset - 1] == data[offset + length - 1]:
                    continue  # the same as the deletion one place earlier
                attempt = _Try(offset, length, tail, previous, len(ends))
                self._unpack(attempt, decoder.copy(), horizon)
                tries.append(attempt)
            if not _extend(decoder, rows, data[offset : offset + 1], layout.stride):
                break
            count = len(rows) // layout.stride
            if count:
                matrix = unfilter(bytes(rows[: count * layout.stride]), previous, layout)
                previous = matrix.crop((0, count, layout.stride - 1, count + 1)).tobytes()
                values += roughness(matrix)
                ends.append(len(values))
                steps.append((offset + 1 - last) / _STEP)
                last = offset + 1
                del rows[: count * layout.stride]
        self._judge()
        if len(ends) > len(self._front.ends):
            self._front, self._steps = _Rows(values, tuple(ends)), steps
        return tries

    def _unpack(self, attempt: _Try, decoder: "zlib._Decompress", horizon: int) -> None:
        """Unpack what follows the deletion, up to the horizon. It is judged later."""
        layout = self._layout
        rows = bytearray(attempt.tail)
        ends = []
        for place in range(attempt.offset + attempt.length, len(self._data), _STEP):
            step = self._data[place : place + _STEP]
            fits = _extend(decoder, rows, step, layout.stride)
            ends.append(layout.judged(len(rows)))
            if not fits or len(rows) >= len(attempt.tail) + horizon:
                break
        self._waiting.append((attempt, bytes(rows), tuple(ends)))
        self._size += len(rows)
        if self._size >= _MOST_WAITING:
            self._judge()

    def _judge(self) -> None:
        """Judge everything that was unpacked since the last time."""
        rows = [(rows, attempt.previous) for attempt, rows, _ in self._waiting]
        judged = judge_all(rows, self._layout)
        for (attempt, _, ends), values in zip(self._waiting, judged, strict=True):
            attempt.ahead = _Rows(values, ends)
        self._waiting, self._size = [], 0

    def look(self, attempts: Iterable[_Try], horizon: int, deadline: float) -> None:
        """Look further ahead."""
        for attempt in attempts:
            if time.monotonic() > deadline:
                break
            decoder = self._base.decoder()
            decoder.decompress(self._data[self._low : attempt.offset])
            self._unpack(attempt, decoder, horizon)
        self._judge()

    def rate(self, tries: Iterable[_Try], model: CalmModel, doubt: float) -> None:
        """How likely it is that the picture is calm for a while and noise after that."""
        front = self._front.score(model, (0.0, doubt), self._steps)
        for attempt in tries:
            attempt.points = attempt.ahead.score(model, front[attempt.front])[-1][1]

    def nothing(self) -> _Try:
        """The attempt that deletes nothing."""
        return _Try(self._low, 0, self._base.tail, self._base.previous, 0)


def guesses(
    picture: Picture,
    data: bytes,
    window: tuple[int, int],
    lengths: range,
    deadline: float,
    part: tuple[int, int] | None = None,
    doubt: float = 0.0,
) -> list[Guess]:
    """The deletions inside the window that make the picture calmest, best first.

    With noise in front of the window, which the doubt tells, a deletion gains little
    unless it calms more of the picture than that noise covers.

    With a part of the window, only deletions that start there are tried. They get the
    same gain as with the whole window, so that several processes can share the work.
    """
    stretch = _Window(picture, data, window)
    whole = range(window[0], window[1] + 1)
    # A few attempts from everywhere show what the picture looks like behind wrong
    # deletions, because nearly all of them are wrong.
    some = stretch.collect(
        whole, lengths, deadline, len(whole) * len(lengths) // _NOISE_SAMPLES + 1
    )
    noise = b"".join(attempt.ahead.values[-_NOISE_LENGTH:] for attempt in some)
    model = CalmModel.learn(stretch.calm(), noise)
    tries = stretch.collect(range(part[0], part[1] + 1) if part else whole, lengths, deadline)
    for horizon, least, share in _LOOKS:
        stretch.rate(tries, model, doubt)
        tries = nlargest(max(least, len(tries) // share), tries, key=lambda t: t.points)
        stretch.look(tries, horizon, deadline)
    nothing = stretch.nothing()
    stretch.look([nothing], _LOOKS[-1][0], math.inf)
    stretch.rate([nothing, *tries], model, doubt)
    tries.sort(key=lambda t: -t.points)
    return [Guess(t.offset, t.length, t.points - nothing.points) for t in tries]
