"""Guess where junk is by looking at the picture that is unpacked so far."""

import math
import time
import zlib
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from heapq import nlargest
from itertools import accumulate

from needfix.formats.png_picture import SEGMENT, CalmModel, Layout, judge, roughness, unfilter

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

_FIRST_LOOK = 2500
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
    start = 0
    for place, weight in places:
        # The step that failed may still begin with valid data.
        low, high = max(start, place - _BEFORE), min(len(data), reach + _STEP, place + _BEHIND)
        if low <= min(high, reach):
            windows.append((weight, (low, high)))
            start = high + 1
    # The junk is mostly at the likeliest place or at one of the first ones.
    likely = sorted(windows, key=lambda window: -window[0])[:2]
    new = [window for window in windows if window[1][1] >= checked]
    order = [*likely[:1], *new[:3], *likely[1:], *new[3:], *windows]
    return Alarms(
        tuple(dict.fromkeys(window for _, window in order)), min(len(data), reach + _STEP)
    )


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
    ahead: _Rows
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

    def calm(self) -> bytes:
        """The roughness of the picture in front of the junk, as far as it is known."""
        if len(self._base.calm) >= _ENOUGH_CALM:
            return self._base.calm
        # Close to the start of the picture, the first half of the window helps.
        half = (self._high - self._low) / 2 / _STEP
        rows = sum(place <= half for place in accumulate(self._steps))
        end = self._front.ends[rows - 1] if rows else 0
        return self._base.calm + self._front.values[:end]

    def collect(self, lengths: range, deadline: float) -> list[_Try]:
        """Try every deletion and look a little ahead."""
        data, layout = self._data, self._layout
        decoder = self._base.decoder()
        rows, previous = bytearray(self._base.tail), self._base.previous
        values, last = b"", self._low
        ends: list[int] = []
        horizon = max(2 * layout.stride, _FIRST_LOOK)
        tries = []
        for offset in range(self._low, self._high + 1):
            if time.monotonic() > deadline:
                break
            tail = bytes(rows)
            for length in lengths:
                if offset + length > len(data):
                    break
                if offset > self._low and data[offset - 1] == data[offset + length - 1]:
                    continue  # the same as the deletion one place earlier
                ahead = self._unpack(decoder.copy(), tail, previous, offset + length, horizon)
                tries.append(_Try(offset, length, tail, previous, len(ends), ahead))
            if not _extend(decoder, rows, data[offset : offset + 1], layout.stride):
                break
            count = len(rows) // layout.stride
            if count:
                matrix = unfilter(bytes(rows[: count * layout.stride]), previous, layout)
                previous = matrix.crop((0, count, layout.stride - 1, count + 1)).tobytes()
                values += roughness(matrix)
                ends.append(len(values))
                self._steps.append((offset + 1 - last) / _STEP)
                last = offset + 1
                del rows[: count * layout.stride]
        self._front = _Rows(values, tuple(ends))
        return tries

    def _unpack(
        self, decoder: "zlib._Decompress", tail: bytes, previous: bytes, start: int, horizon: int
    ) -> _Rows:
        """Judge what can be unpacked from the start on, up to the horizon."""
        layout = self._layout
        rows = bytearray(tail)
        ends = []
        for place in range(start, len(self._data), _STEP):
            step = self._data[place : place + _STEP]
            fits = _extend(decoder, rows, step, layout.stride)
            ends.append(layout.judged(len(rows)))
            if not fits or len(rows) >= len(tail) + horizon:
                break
        return _Rows(judge(rows, previous, layout), tuple(ends))

    def look(self, attempt: _Try, horizon: int) -> None:
        """Look further ahead."""
        decoder = self._base.decoder()
        decoder.decompress(self._data[self._low : attempt.offset])
        start = attempt.offset + attempt.length
        attempt.ahead = self._unpack(decoder, attempt.tail, attempt.previous, start, horizon)

    def rate(self, tries: Iterable[_Try], model: CalmModel) -> None:
        """How likely it is that the picture is calm for a while and noise after that."""
        front = self._front.score(model, (0.0, 0.0), self._steps)
        for attempt in tries:
            attempt.points = attempt.ahead.score(model, front[attempt.front])[-1][1]

    def nothing(self) -> _Try:
        """The attempt that deletes nothing."""
        return _Try(self._low, 0, self._base.tail, self._base.previous, 0, _Rows())


def _noise(tries: list[_Try]) -> bytes:
    """What the picture looks like behind wrong deletions, which nearly all of them are."""
    chosen = tries[:: max(1, len(tries) // _NOISE_SAMPLES)]
    return b"".join(attempt.ahead.values[-_NOISE_LENGTH:] for attempt in chosen)


def guesses(
    picture: Picture,
    data: bytes,
    window: tuple[int, int],
    lengths: range,
    deadline: float,
) -> list[Guess]:
    """The deletions inside the window that make the picture calmest, best first."""
    stretch = _Window(picture, data, window)
    tries = stretch.collect(lengths, deadline)
    model = CalmModel.learn(stretch.calm(), _noise(tries))
    for horizon, least, share in _LOOKS:
        stretch.rate(tries, model)
        tries = nlargest(max(least, len(tries) // share), tries, key=lambda t: t.points)
        for attempt in tries:
            if time.monotonic() < deadline:
                stretch.look(attempt, horizon)
    nothing = stretch.nothing()
    stretch.look(nothing, _LOOKS[-1][0])
    stretch.rate([nothing, *tries], model)
    tries.sort(key=lambda t: -t.points)
    return [Guess(t.offset, t.length, t.points - nothing.points) for t in tries]
