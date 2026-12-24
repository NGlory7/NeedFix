"""Find the junk in the scan of a JPEG file by looking at the picture.

Behind a piece of junk the scan is read correctly again, but the picture has moved
sideways and its colours are off. A row of units does not fit to the row above it then,
while the row after that one does. So every piece shows itself at one spot, and can be
looked for there without knowing the others.
"""

from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto
from functools import cached_property
from itertools import accumulate
from math import log2
from statistics import median

from PIL import Image, ImageChops, ImageMath

from needfix.formats.jpeg import Frame
from needfix.formats.jpeg_alarm import Alarm, alarms, alarms_for
from needfix.formats.jpeg_scan import LONGEST_BLOCK, SKIP, Blocks, Layout, Overview
from needfix.formats.jpeg_strips import Stretch, Strips, bits
from needfix.workers import Check, go_on

LENGTHS = range(1, 25)
LONG_LENGTHS = range(LENGTHS.stop, 73)
"""Several pieces close together look like one long piece."""
_LOOK_BACK, _LOOK_AHEAD = 300, 110
"""How many bytes around the first unit that does not fit may hold the junk."""
_LONGEST_LOOK = 800
_UNITS_BACK, _UNITS_AHEAD = 8, 3
_STEPS_BACK = 4
_FEW_UNITS = 16
_WIDEST = 400
"""So many units behind the first damaged one are enough to compare."""
_DOUBT = 100.0
"""What it costs a deletion if the scan has the wrong number of units after it."""
_LEAST_UNITS = 3
"""A comparison of fewer units behind the first damaged one means nothing."""
_MOST_PICTURES = 200
_SAME_WAY = 4
_SAME_SHIFT = 0.01
_CAP = 5.0
_IMPOSSIBLE = 12.0
_MARGIN = 700
"""Bytes behind the part that is compared. With a deletion, less is read of it."""
_FURTHEST = 1100  # no colour is further away from the middle
_DARKEST, _LIGHTEST = -1536, 1528
"""Limits for the mean of a block, in eighths of a shade from the middle. A decoder shows
colours beyond the possible ones as black or white, which looks smooth. Junk further in front
may have changed all colours a little, so there is some room."""
_PIXEL_CAP = 40
_CAPPED = [min(value, _PIXEL_CAP) for value in range(256)]
_NOTHING = 30
"""How badly a unit fits that cannot be read at all, for every column of pixels."""
_NEVER = array("f", [1e9]).tobytes()
"""Stands for a block that is missing."""
_FAR = 1e9
_LONGEST_WAY = 300
"""After so many blocks the right deletion has led back to the blocks behind the junk."""
_BATCH = 1000  # deletions that are rated at once
_MORE_BLOCKS = 200
"""How many blocks behind the compared part may move into it."""
_LEAST_GAIN, _CERTAIN_GAIN, _OBVIOUS_GAIN = 800.0, 1500.0, 4000.0
"""How much better the picture has to fit, if the file shows other damage too, if it does not,
and if the case is so clear that the number of units does not matter."""
_FEW_BREAKS, _CERTAIN_BREAKS = 100.0, 250.0
_MANY_BREAKS, _OBVIOUS_BREAKS = 1000.0, 1500.0
_NEAR_ROW_START = 6
_MOVED_ROW = 3
_AROUND = 8  # units behind a deletion that may be broken


@dataclass(frozen=True, slots=True)
class Scales:
    """How much neighbouring blocks usually differ, for every component."""

    values: tuple[float, ...]
    steps: tuple[float, ...]
    sizes: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Spot:
    """A place where the picture stops to fit, with all that is needed to look into it."""

    visible: int
    """The first unit that shows the damage."""
    first: int
    """The unit where the search starts. From here on, places are counted in `data`."""
    offset: int
    """Where `data` begins in the scan."""
    data: bytes
    position: int
    """The bit where the first unit starts."""
    colours: tuple[int, ...]
    window: tuple[int, int]
    """The bytes where the junk may start."""
    units: int
    """How many units are compared, up to a whole row behind the first damaged one."""
    surplus: float
    """How many units more than the picture has are in the whole scan."""
    scales: Scales
    values: array[float]
    sizes: array[float]
    """What is known about the blocks before the first unit, a row or more."""
    lead: int
    """How many of the first units have nothing known above them."""
    above: tuple[Stretch, ...]
    """What is above the units after those, up to one row, as far as it can be read."""


@dataclass(frozen=True, slots=True)
class Finding:
    """The best deletion at a spot, and how badly the picture fits without and with it."""

    offset: int
    length: int
    before: float
    after: float
    breaks_before: float
    breaks_after: float
    """How badly the units around the deletion fit to the ones on their left."""
    shift: float | None
    """How many units fewer the scan has then, or None if that is not certain."""
    first_row: bool
    """Whether the deletion is in the first row, which has nothing above it."""
    row_starts: bool
    """Whether a row starts close to the deletion."""

    @property
    def like_an_edge(self) -> bool:
        """Whether an edge in the picture from the left to the right may look like this."""
        return self.first_row or self.row_starts


@dataclass(frozen=True, slots=True)
class Choice:
    """A deletion that a person can choose."""

    offset: int
    length: int
    gain: float
    """How much better the picture fits then."""
    shift: float | None
    """How many units fewer the scan has then, or None if that is not certain."""
    change: tuple[int, ...] | None
    """How the colours behind it change then."""


class Case(Enum):
    """What is known about a scan. It tells how clear a deletion has to be."""

    HEALTHY = auto()
    """Nothing seems to be wrong."""
    SOLVED = auto()
    """Junk was found, and without it the scan has the right number of units."""
    DAMAGED = auto()
    MISLEADING = auto()
    """The scan is damaged, but less clear deletions have only made it worse."""


def accepted(finding: Finding, case: Case, surplus: float = 0.0) -> bool:
    """Whether the deletion makes the picture so much better that it has to be right.

    Where the picture changes from one row to the next, deleting something can hide that.
    But junk also leaves broken blocks that do not fit to each other, and they are gone
    without it. `surplus` is the number of units that the scan has too many.
    """
    gain = finding.before - finding.after
    left = finding.after / max(1.0, finding.before)
    broken = finding.breaks_after / max(1.0, finding.breaks_before)
    mended = finding.breaks_before - finding.breaks_after
    if case is Case.HEALTHY:
        return not finding.first_row and _is_certain(finding, gain, left, broken)
    if case is Case.SOLVED:
        unclear = finding.like_an_edge and (broken > 0.4 or mended < _CERTAIN_BREAKS)
        if finding.shift != 0 or unclear or left > 0.75:
            return False
    apart = float("inf") if finding.shift is None else abs(surplus - finding.shift)
    if mended < _FEW_BREAKS and apart > abs(surplus):
        return False
    if case is Case.MISLEADING and mended < _MANY_BREAKS and apart >= abs(surplus):
        return False
    if finding.first_row:
        # Little can be compared there, so it has to be very clear.
        return gain >= 2500 and left <= 0.5 and (broken <= 0.5 or gain >= 6000)
    if left <= 0.45:
        return gain >= _LEAST_GAIN and broken <= 1.2
    clear = gain >= 2500 or (gain >= 1500 and finding.breaks_before >= 250)
    return clear and left <= 0.77 and broken <= 0.85


def _is_certain(finding: Finding, gain: float, left: float, broken: float) -> bool:
    """Whether a deletion is right even if nothing else in the file seems to be wrong."""
    obvious = gain >= _OBVIOUS_GAIN and finding.breaks_before >= _OBVIOUS_BREAKS
    if obvious and left <= 0.5 and broken <= 0.5:
        return True
    # One deletion has to leave the right number of units. Many pictures have an edge from the
    # left to the right, which looks like a wrong colour from the start of a row on.
    return (
        finding.shift == 0
        and gain >= _CERTAIN_GAIN
        and finding.breaks_before >= _CERTAIN_BREAKS
        and left <= 0.6
        and broken <= (0.4 if finding.row_starts else 0.7)
    )


def usual_differences(view: Overview) -> Scales:
    layout = view.layout
    kinds, count = layout.kinds, max(layout.component) + 1
    values: list[list[int]] = [[] for _ in range(count)]
    steps: list[list[int]] = [[] for _ in range(count)]
    sizes: list[list[float]] = [[] for _ in range(count)]
    # Not every unit of a large picture is needed to know what is usual.
    every = max(1, len(view.values) // kinds // 20_000)
    for first in range(layout.row, len(view.values) - kinds, kinds * every):
        for kind, component in enumerate(layout.component):
            index, back = first + kind, layout.above[kind]
            if back:
                values[component].append(abs(view.values[index] - view.values[index - back]))
                sizes[component].append(abs(view.sizes[index] - view.sizes[index - back]))
            if kind in layout.leading:
                before = view.values[index - layout.previous[kind]]
                steps[component].append(abs(view.values[index] - before))
    return Scales(
        tuple(max(1.5, 1.6 * median(x or [1])) for x in values),
        tuple(max(2.0, 1.6 * median(x or [1])) for x in steps),
        tuple(max(0.15, 1.6 * median(x or [1])) for x in sizes),
    )


type _Weights = list[tuple[int, float, float, float]]
"""For every kind of block: how far back the one above is, and what a difference to it in
the colour and in the size costs, and a difference to the one on the left."""


def _weights(layout: Layout, scales: Scales) -> _Weights:
    return [
        (
            layout.above[kind],
            1 / scales.values[component],
            0.4 / scales.sizes[component],
            0.3 / scales.steps[component] if kind in layout.leading else 0.0,
        )
        for kind, component in enumerate(layout.component)
    ]


def beside(view: Overview, spot: Spot, forward: bool) -> Spot | None:
    """The same damage, but the junk is looked for behind or in front of the last place."""
    place = 8 * (spot.offset + spot.window[forward])
    unit = min(bisect_left(view.positions, place) // view.layout.kinds, view.layout.units - 1)
    if not forward and not spot.first or unit * view.layout.kinds >= len(view.positions):
        return None
    alarm = Alarm(0.0, unit, unit, unit, max(unit, spot.visible))
    return _spot(view, spot.scales, alarm)


def spot_at(view: Overview, place: int, scales: Scales) -> Spot | None:
    """The spot around a byte of the scan."""
    unit = max(0, bisect_right(view.positions, 8 * place) - 1) // view.layout.kinds
    if unit >= view.layout.units or not view.values:
        return None
    # The row below has to be seen as well.
    return _spot(view, scales, Alarm(0.0, unit, unit, unit, unit + _AROUND))


def around(view: Overview, unit: int, scales: Scales) -> list[tuple[Spot, range]]:
    """Where to look for the junk if the picture goes wrong at a unit, and for which lengths.

    The likeliest places come first. In plain areas nothing is to be seen at first, so the junk
    may be much further in front.
    """
    last = min(len(view.positions) // view.layout.kinds, view.layout.units) - 1
    if last < 0:
        return []
    unit = max(0, min(unit, last))
    part_start, part_end = view.part_of(unit)[1:3]
    # Close to the end of a part, some units have to be left to compare.
    visible = min(unit + _UNITS_AHEAD + 1, last, part_end - 2 * _LEAST_UNITS)
    here = _spot(view, scales, Alarm(0.0, unit, unit, unit, max(part_start, visible)))
    in_front: list[tuple[Spot, range]] = []
    spot = here
    while len(in_front) < _STEPS_BACK and spot.first > part_start:
        before = beside(view, spot, False)
        if before is None or before.first >= spot.first:
            break
        in_front.append((before, LENGTHS))
        spot = before
    # With more junk close behind, only the next few units tell which deletion is right.
    short = min(here.units, here.visible - here.first + _FEW_UNITS)
    behind = beside(view, here, True)
    inside = behind is not None and here.first < behind.first < part_end
    return [
        (here, LENGTHS),
        (replace(here, units=short), LENGTHS),
        *in_front[:1],
        (here, LONG_LENGTHS),
        *([(behind, LENGTHS)] if behind and inside else []),
        *in_front[1:],
    ]


def spots(view: Overview, shift: int | None = None, check: Check = go_on) -> list[Spot]:
    """The places in a scan where junk may be, the clearest one first.

    If it is known how many units the last piece of junk has added, less is enough to
    suspect a place.
    """
    found = alarms(view, check) if shift is None else alarms_for(view, shift)
    scales = usual_differences(view) if found else None
    # Units behind the end of the picture move into it when others are taken away.
    inside = [alarm for alarm in found if alarm.unit < view.layout.units]
    return [_spot(view, scales, alarm) for alarm in inside if scales]


def _limits(layout: Layout) -> list[tuple[int, int]]:
    """The darkest and the lightest colour of every component."""
    frame = layout.frame
    steps = [frame.colour_step(part) for part in frame.components]
    return [(_DARKEST // step - 1, _LIGHTEST // step + 1) for step in steps]


def _spot(view: Overview, scales: Scales, alarm: Alarm) -> Spot:
    layout, positions = view.layout, view.positions
    kinds, across = layout.kinds, layout.across
    unit = alarm.unit
    middle = positions[unit * kinds]
    begin = positions[alarm.earliest * kinds] - 8 * _LOOK_BACK
    begin = min(begin, positions[max(0, alarm.earliest - _UNITS_BACK) * kinds])
    begin = max(begin, middle - 8 * (_LONGEST_LOOK - _LOOK_AHEAD))
    # Junk only has an effect up to the next restart marker.
    part, part_start, part_end, stop = view.part_of(unit)
    start = max(part_start, bisect_left(positions, begin) // kinds)
    first = start * kinds
    behind = positions[alarm.latest * kinds] + 8 * _LOOK_AHEAD
    behind = min(behind, max(begin + 8 * _LONGEST_LOOK, middle + 8 * _LOOK_AHEAD))
    # In a detailed picture the units are long, and which one is the first is never certain.
    last = max(bisect_left(positions, behind), (unit + _UNITS_AHEAD) * kinds)
    last = min(
        last, len(positions) - 1, part_end * kinds if part_end < layout.units else len(positions)
    )
    window_end = positions[last] >> 3 if last < part_end * kinds else stop
    end = min(max(last, alarm.visible * kinds) + layout.row, len(positions) - 1)
    offset = positions[first] >> 3
    known = max(0, first - layout.row - kinds)
    # What cannot be read cannot be shown either.
    unreadable = bisect_left(view.impossible, first)
    readable = view.impossible[unreadable - 1] // kinds + 1 if unreadable else 0
    top = min(max(0, start - across, readable), start)
    colours = view.colours(first)
    values = array("f", view.values[known:first])
    component = layout.component
    added = []
    for number, (low, high) in enumerate(_limits(layout)):
        seen: list[float] = [colours[number]]
        for kind in range(kinds):
            if component[kind] == number:
                seen += values[kind::kinds]
        too_light, too_dark = max(seen) - high, low - min(seen)
        added.append(round(-too_light if too_light > 0 else max(0, too_dark)))
    for index in range(len(values)):
        values[index] += added[component[index % kinds]]
    above = tuple(
        replace(piece, before=_sum(piece.before, added), after=_sum(piece.after, added))
        for piece in stretches(view, top, start - top)
    )
    return Spot(
        alarm.visible,
        start,
        offset,
        view.data[offset : min(stop, (positions[end] >> 3) + _MARGIN)],
        positions[first] - 8 * offset,
        _sum(colours, added),
        (-(-positions[first] >> 3) - offset, window_end - offset),
        min(alarm.visible - start + min(across, _WIDEST), part_end - start),
        view.surpluses[part],
        scales,
        values,
        view.sizes[known:first],
        top + across - start,
        above,
    )


def _sum(one: Iterable[int], other: Iterable[int]) -> tuple[int, ...]:
    return tuple(a + b for a, b in zip(one, other, strict=True))


def stretches(view: Overview, unit: int, count: int) -> list[Stretch]:
    """Some units of a scan as they are, one stretch for each part between restart markers."""
    kinds, found = view.layout.kinds, []
    end = unit + count
    while unit < end:
        behind = min(end, view.part_of(unit)[2])
        first, last = unit * kinds, behind * kinds - 1
        begin, stop = view.positions[first], view.end_of(last)
        number = bits(view.data, begin, stop)
        size = behind - unit
        before, after = view.colours(first), view.colours_behind(last)
        found.append(Stretch(size, before, number, stop - begin, after))
        unit = behind
    return found


class Judge:
    """Looks into spots of one picture."""

    def __init__(self, layout: Layout) -> None:
        self._layout = layout
        self._strips = Strips(layout)

    def __call__(
        self,
        spot: Spot,
        lengths: range = LENGTHS,
        shift: float | None = None,
        instead: tuple[int, int] | None = None,
    ) -> Finding | None:
        """The best deletion at a spot, or None if nothing can be compared there.

        With a shift, only deletions count that take so many units away. The picture is
        compared with the one without a deletion, or with the one that has another `instead`.
        """
        rated = self._rate(spot, lengths, shift, instead)
        if rated is None:
            return None
        search, marks, seams_before = rated
        best = max(marks, key=lambda mark: mark.before - mark.after)
        unit = best.guess.index // self._layout.kinds
        around = slice(max(0, unit - 1), unit + _AROUND)
        return Finding(
            spot.offset + best.guess.offset,
            best.guess.length,
            best.before,
            best.after,
            sum(seams_before[around]),
            sum(best.seams[around]),
            search.shift(best.guess),
            spot.first + unit < self._layout.across,
            self._is_row_start(spot.first + unit),
        )

    def choices(self, spot: Spot, lengths: range = LENGTHS, most: int = 6) -> list[Choice]:
        """The best deletions at a spot that lead to different pictures, the best one first."""
        rated = self._rate(spot, lengths, None, None)
        if rated is None:
            return []
        search, marks, _ = rated
        marks.sort(key=lambda mark: mark.after - mark.before)
        ways: dict[object, Choice] = {}
        for mark in marks:
            guess, gain = mark.guess, mark.before - mark.after
            moved, change = search.shift(guess), search.change(guess)
            choice = Choice(spot.offset + guess.offset, guess.length, gain, moved, change)
            ways.setdefault(search.way(guess), choice)
        return list(ways.values())[:most]

    def _rate(
        self,
        spot: Spot,
        lengths: range,
        shift: float | None,
        instead: tuple[int, int] | None,
    ) -> tuple["_Search", list["_Mark"], list[float]] | None:
        """Every deletion worth a look, and how broken the units are without any."""
        least = max(0, spot.visible - spot.first) + _LEAST_UNITS
        nothing_above = min(spot.lead, self._layout.across) >= spot.units
        if spot.units < least + _LEAST_UNITS or nothing_above:
            return None
        search = _Search(self._layout, spot)
        guesses, rows = [], []
        for guess in search.guesses(lengths, shift):
            row = search.row(guess)
            if row and row.units >= least:
                guesses.append(guess)
                rows.append(row)
        if not rows:
            return None
        plain = search.row(search.guess(*instead) if instead else None)
        if plain:
            rows.append(plain)
        rated = self._ratings(spot, rows)
        if rated is None:
            return None
        ratings, seams = rated
        # Not to be readable is only a fault where something is known.
        nothing = float(_NOTHING * self._layout.frame.unit[0])
        missing = [nothing if n >= spot.lead else nothing / 4 for n in range(spot.units)]
        before = missing
        seams_before = [nothing] * spot.units
        if plain:
            before = ratings.pop()[: plain.units] + before[plain.units :]
            seams_before = seams.pop()[: plain.units] + seams_before[plain.units :]
        # Other junk may follow within the row. So the best part of the row counts.
        limits = list(accumulate(before))
        marks = []
        for guess, row, rating, seam in zip(guesses, rows, ratings, seams, strict=False):
            sums = list(accumulate(rating[: row.units]))
            first = least - 1
            if instead:  # two deletions have to be compared as a whole
                sums = list(accumulate(rating[: row.units] + missing[row.units :]))
                first = spot.units - 1
            # In a smooth picture it is hard to see how far the units have to move. But if
            # this is the last piece of junk, it is known.
            moved = search.shift(guess)
            if moved is None or abs(moved - spot.surplus) >= _SAME_SHIFT:
                sums = [rating + _DOUBT for rating in sums]
            unit = max(range(first, len(sums)), key=lambda unit: limits[unit] - sums[unit])
            marks.append(_Mark(guess, limits[unit], sums[unit], seam))
        return search, marks, seams_before

    def _is_row_start(self, unit: int) -> bool:
        across = self._layout.across
        column = unit % across
        return column <= max(_NEAR_ROW_START, across // 20) or column >= across - 3

    def exact(self, spot: Spot, place: tuple[int, int]) -> Finding | None:
        """Where exactly the junk is, if a deletion near it is known.

        Many deletions lead to the same picture except for the few blocks around them. The
        right one leaves blocks there that fit to their neighbours, too.
        """
        search = _Search(self._layout, spot)
        known = search.guess(*place)
        if known is None:
            return None
        guesses, rows = [known], [search.row(known)]
        for guess in search.alike(known):
            row = search.row(guess)
            if row and rows[0] and row.units == rows[0].units:
                guesses.append(guess)
                rows.append(row)
        whole = [row for row in rows if row]
        rated = self._ratings(spot, whole) if rows[0] else None
        if rated is None:
            return None
        sums = [sum(rating[: whole[0].units]) for rating in rated[0]]
        best = min(range(len(sums)), key=sums.__getitem__)
        if sums[best] >= sums[0]:
            return None
        guess = guesses[best]
        shift = search.shift(guess)
        return Finding(
            spot.offset + guess.offset,
            guess.length,
            sums[0],
            sums[best],
            0.0,
            0.0,
            shift,
            False,
            False,
        )

    def _ratings(
        self, spot: Spot, rows: Sequence[Stretch]
    ) -> tuple[list[list[float]], list[list[float]]] | None:
        """How badly every unit of every row fits to the one above it and on the left.

        The second list is only about the ones on the left.
        """
        units, across = spot.units, self._layout.across
        pictures = self._strips.decode(rows, units)
        sizes = [part.units for part in spot.above]
        above = self._strips.decode(spot.above, max(sizes)) if sizes else None
        if not pictures or (spot.above and not above):
            return None
        ratings = [[0.0] * units for _ in rows]
        seams = [[0.0] * units for _ in rows]
        wide, high = self._layout.frame.unit

        def add(
            to: list[list[float]], first: int, factor: float, one: Image.Image, other: Image.Image
        ) -> None:
            """Rate the units from the first one on by the difference of two images."""
            count = one.width if one.height > len(rows) else one.width // wide
            means = _means(ImageChops.difference(one, other), count, len(rows))
            for row, rating in enumerate(to):
                for unit, mean in enumerate(means[row * count : (row + 1) * count], first):
                    rating[unit] += factor * mean

        width, shift = units * wide, across * wide
        for number, picture in enumerate(pictures):
            # Colours with fewer pixels are blurred across the edge of a unit.
            edge = int(self._layout.is_coarse(number))
            starts = _every(picture, wide, 1, edge, 0)
            ends = _every(picture, wide, 1, wide - 1 - edge, 0)
            add(seams, 1, 0.5 * high, _part(starts, 1, units), _part(ends, 0, units - 1))
            tops = _every(picture, 1, high, 0, edge)
            bottoms = _every(picture, 1, high, 0, high - 1 - edge)
            if above and spot.lead < units:
                lowest = _every(above[number], 1, high, 0, high - 1 - edge)
                line = b"".join(
                    lowest.crop((0, row, size * wide, row + 1)).tobytes()
                    for row, size in enumerate(sizes)
                )
                begin, end = spot.lead * wide, min(width, spot.lead * wide + len(line))
                lines = Image.frombytes("L", (len(line), len(rows)), line * len(rows))
                add(ratings, spot.lead, wide, _part(tops, begin, end), _part(lines, 0, end - begin))
            if units > across:
                add(
                    ratings,
                    across,
                    wide,
                    _part(tops, shift, width),
                    _part(bottoms, 0, width - shift),
                )
        # What is on the left of the first unit in a row is at the other end of the picture.
        # Junk further in front may have moved the start of the row.
        moved = max(-_MOVED_ROW, min(_MOVED_ROW, round(spot.surplus)))
        for start in range(min(0, moved), max(0, moved) + 1):
            for unit in range((start - spot.first) % across, units, across):
                for seam in seams:
                    seam[unit] = 0.0
        for rating, seam in zip(ratings, seams, strict=True):
            rating[:] = [a + b for a, b in zip(rating, seam, strict=True)]
        return ratings, seams


class LazyJudge:
    """What every process needs. It prepares its tables only when it starts to work."""

    def __init__(self, frame: Frame) -> None:
        self._frame = frame

    @cached_property
    def judge(self) -> Judge:
        return Judge(Layout(self._frame))


def _every(image: Image.Image, wide: int, high: int, x: int, y: int) -> Image.Image:
    """One pixel of every part of that size."""
    return image.transform(
        (image.width // wide, image.height // high),
        Image.Transform.AFFINE,
        (wide, 0, x + 0.5 - wide / 2, 0, high, y + 0.5 - high / 2),
        Image.Resampling.NEAREST,
    )


def _part(image: Image.Image, begin: int, end: int) -> Image.Image:
    """Some of the columns."""
    return image.crop((begin, 0, end, image.height))


def _means(image: Image.Image, across: int, down: int) -> array[float]:
    """The means of equal parts. A very different pixel counts no more than a different one."""
    small = image.point(_CAPPED).convert("F").resize((across, down), Image.Resampling.BOX)
    means = array("f")
    means.frombytes(small.tobytes())
    return means


def _costs_of(
    one: Image.Image, other: Image.Image, factor: Image.Image, cap: Image.Image
) -> list[float]:
    """For every row the sum of the differences, each with its factor and its limit."""
    costs = ImageMath.lambda_eval(
        lambda of: of["min"](abs(of["one"] - of["other"]) * of["factor"], of["cap"]),
        one=one,
        other=other,
        factor=factor,
        cap=cap,
    )
    means = array("f")
    means.frombytes(costs.resize((1, one.height), Image.Resampling.BOX).tobytes())
    return [one.width * mean for mean in means]


@dataclass(slots=True)
class _Path:
    """Blocks that follow each other. The colours are counted from the first one on."""

    kind: int
    """The kind of the first block."""
    positions: list[int]
    """Where every block starts, and where the last one ends."""
    colours: list[tuple[int, ...]]
    """The colours in front of every block and behind the last one."""
    costs: list[float]
    """What the blocks up to here cost without a look at what is above them."""
    impossible: list[int]
    values: bytes = b""
    sizes: bytes = b""
    joins: int = -1
    """The block of the main path that comes next, if this is not the main path."""

    @property
    def count(self) -> int:
        return len(self.costs) - 1


@dataclass(frozen=True, slots=True)
class _Guess:
    """A deletion and what follows it."""

    offset: int
    length: int
    index: int
    """The first block that starts behind the deletion."""
    colours: tuple[int, ...]
    """The colours in front of it."""
    path: _Path
    cost: float
    values: bytes
    sizes: bytes
    """The blocks around the deletion, up to the first one behind it."""


@dataclass(frozen=True, slots=True)
class _Mark:
    """How badly the picture fits without and with a deletion."""

    guess: _Guess
    before: float
    after: float
    seams: list[float]
    """How badly every unit fits to the one on its left with the deletion."""


class _Search:
    """All deletions at a spot, rated by the mean colours of the blocks."""

    def __init__(self, layout: Layout, spot: Spot) -> None:
        self._layout = layout
        self._spot = spot
        self._blocks = Blocks(layout, spot.data)
        self._weights = _weights(layout, spot.scales)
        self._width = spot.units * layout.kinds
        self._zero = (0,) * len(spot.colours)
        self._limits = _limits(layout)
        self._places: dict[int, int] = {}
        limit = 8 * len(spot.data)
        self._main = self._path(spot.position, 0, spot.colours, limit, self._width + _MORE_BLOCKS)
        for index, position in enumerate(self._main.positions[:-1]):
            self._places[position << 4 | index % layout.kinds] = index
        self._paths: dict[int, _Path] = {}
        self._wanted, self._factors = self._above()
        self._own = self._own_factors()
        caps = [_CAP] * self._width + [0.4 * _CAP] * self._width
        self._caps = array("f", caps).tobytes()

    def _above(self) -> tuple[bytes, bytes]:
        """What the blocks are compared with, and what a difference costs."""
        spot, kinds = self._spot, self._layout.kinds
        known = len(spot.values)
        wanted, factors = array("f"), array("f")
        for blocks, number in ((spot.values, 1), (spot.sizes, 2)):
            for index in range(self._width):
                weight = self._weights[index % kinds]
                place = known + index - int(weight[0])
                there = weight[0] and 0 <= place < len(blocks)
                wanted.append(blocks[place] if there else 0.0)
                factors.append(weight[number] if there else 0.0)
        return wanted.tobytes(), factors.tobytes()

    def _own_factors(self) -> list[tuple[int, tuple[bytes, bytes]]]:
        """What differences to blocks of the same guess cost, by the distance to them."""
        kinds, found = self._layout.kinds, []
        for back in sorted({weight[0] for weight in self._weights} - {0}):
            blocks = [self._weights[index % kinds] for index in range(back, self._width)]
            if blocks:
                factors = [weight if weight[0] == back else (0, 0.0, 0.0, 0.0) for weight in blocks]
                values = array("f", [factor[1] for factor in factors]).tobytes()
                sizes = array("f", [factor[2] for factor in factors]).tobytes()
                found.append((back, (values, sizes)))
        return found

    def _path(
        self, position: int, kind: int, colours: tuple[int, ...], end: int, most: int
    ) -> _Path:
        """Follow the blocks up to a bit, or until they join the main path."""
        layout, places = self._layout, self._places
        kinds, component = layout.kinds, layout.component
        path = _Path(kind, [position], [colours], [0.0], [])
        values, sizes = array("f"), array("f")
        now, cost = list(colours), 0.0
        while position < end and len(values) < most:
            joins = places.get(position << 4 | kind)
            if joins is not None:
                path.joins = joins
                break
            found = self._blocks.step(position, kind)
            if found is None:
                path.impossible.append(len(values))
                following, step = position + SKIP, 0
                cost += _IMPOSSIBLE
            else:
                following, step = found
            now[component[kind]] += step
            values.append(now[component[kind]])
            sizes.append(log2(following - position))
            by_step = self._weights[kind][3]
            if by_step:
                part = abs(step) * by_step
                cost += part if part < 0.3 * _CAP else 0.3 * _CAP
            position = following
            kind = kind + 1 if kind + 1 < kinds else 0
            path.positions.append(position)
            path.colours.append(tuple(now))
            path.costs.append(cost)
        path.values, path.sizes = values.tobytes(), sizes.tobytes()
        return path

    def guesses(self, lengths: range, shift: float | None = None) -> list[_Guess]:
        """A few deletions for every way to go on, the best one first."""
        return self._best([*self._all(lengths)], shift)

    def alike(self, known: _Guess) -> list[_Guess]:
        """Other deletions with the same picture behind them."""
        way = self.way(known)
        same = [guess for guess in self._all(LENGTHS) if self.way(guess) == way]
        same.sort(key=lambda guess: (guess.cost + guess.path.costs[-1], guess.offset))
        return same[:_MOST_PICTURES]

    def way(self, guess: _Guess) -> object:
        """What is equal if two deletions lead to the same blocks and colours."""
        path = guess.path
        if path.joins < 0:
            return path.positions[0], guess.index, guess.colours
        return guess.index + path.count - path.joins, self._change(guess)

    def _all(self, lengths: range) -> Iterator[_Guess]:
        spot = self._spot
        block, data, starts = 0, spot.data, self._main.positions
        # Behind the longest deletion there has to be something.
        stop = min(spot.window[1], len(data) - lengths[-1] - 2)
        for offset in range(spot.window[0], stop):
            while block + 1 < self._main.count and starts[block + 1] <= 8 * offset:
                block += 1
            for length in lengths:
                # Deleting as many bytes one place earlier may give the same data.
                if offset > spot.window[0] and data[offset - 1] == data[offset + length - 1]:
                    continue
                guess = self._guess(block, offset, length)
                if guess:
                    yield guess

    def guess(self, offset: int, length: int) -> _Guess | None:
        """One certain deletion."""
        block = bisect_right(self._main.positions, 8 * offset) - 1
        return self._guess(min(block, self._main.count - 1), offset, length)

    def _guess(self, block: int, offset: int, length: int) -> _Guess | None:
        """A deletion behind the start of a block."""
        # A block that cannot be read may hold the junk, and those behind it are made up.
        joined = None
        if self._main.impossible and self._main.impossible[0] < block:
            joined = self._join(self._main.impossible[0], offset, length)
        joined = joined or self._join(block, offset, length)
        if joined is None or joined[1] >= self._width:
            return None
        position, index, colours, cost, values, sizes = joined
        kind = index % self._layout.kinds
        key = position << 4 | kind
        path = self._paths.get(key)
        if path is None:
            limit = min(self._width, _LONGEST_WAY)
            path = self._path(position, kind, self._zero, 8 * len(self._spot.data), limit)
            self._paths[key] = path
        if path.joins < 0 and path.count >= _LONGEST_WAY:
            return None
        return _Guess(offset, length, index, colours, path, cost, values, sizes)

    def _best(self, found: list[_Guess], shift: float | None) -> list[_Guess]:
        """Compare only the most promising deletions of every way to go on."""
        ways: dict[object, list[tuple[float, int]]] = {}
        for number, guess in enumerate(found):
            if shift is not None and not self._moves_by(guess, shift):
                continue
            cost = guess.cost + guess.path.costs[-1]
            ways.setdefault(self.way(guess), []).append((cost, number))
        few = [found[n] for way in ways.values() for _, n in sorted(way)[:_SAME_WAY]]
        costs = self._costs(few)
        order = sorted(range(len(few)), key=lambda n: (costs[n], few[n].offset, few[n].length))
        return [few[number] for number in order[:_MOST_PICTURES]]

    def _moves_by(self, guess: _Guess, shift: float) -> bool:
        found = self.shift(guess)
        return found is not None and abs(found - shift) < _SAME_SHIFT

    def shift(self, guess: _Guess) -> float | None:
        """How many units fewer there are with a deletion."""
        path = guess.path
        if path.joins < 0:
            return None
        return (path.joins - guess.index - path.count) / self._layout.kinds

    def change(self, guess: _Guess) -> tuple[int, ...] | None:
        """The same, or None if its path joins nothing."""
        return self._change(guess) if guess.path.joins >= 0 else None

    def _change(self, guess: _Guess) -> tuple[int, ...]:
        """How the colours of the main path change where the path of a guess joins it."""
        there = self._main.colours[guess.path.joins]
        return tuple(a - b for a, b in zip(self._sum(guess, guess.path.count), there, strict=True))

    @staticmethod
    def _sum(guess: _Guess, index: int) -> tuple[int, ...]:
        """The colours in front of a block of the path behind a deletion."""
        return _sum(guess.colours, guess.path.colours[index])

    def _join(
        self, block: int, offset: int, length: int
    ) -> tuple[int, int, tuple[int, ...], float, bytes, bytes] | None:
        """Read the blocks around a deletion.

        Returns the place behind it, the number of the next block, the colours and the cost,
        and the values and sizes of the blocks around the deletion.
        """
        layout, path = self._layout, self._main
        position, colours, cost = path.positions[block], path.colours[block], path.costs[block]
        begin = position >> 3
        windows = self._windows_without(begin, offset, length)
        position -= 8 * begin
        end = 8 * (offset - begin)
        values, sizes = array("f"), array("f")
        while position < end:
            kind = block % layout.kinds
            found = layout.read(windows, position, kind)
            if found is None:
                return None
            following, step = found
            component = layout.component[kind]
            value = colours[component] + step
            colours = (*colours[:component], value, *colours[component + 1 :])
            values.append(value)
            sizes.append(log2(following - position))
            position = following
            by_step = self._weights[kind][3]
            if by_step:
                part = abs(step) * by_step
                cost += part if part < 0.3 * _CAP else 0.3 * _CAP
            block += 1
        position += 8 * (begin + length)
        return position, block, colours, cost, values.tobytes(), sizes.tobytes()

    def _windows_without(self, begin: int, offset: int, length: int) -> list[int]:
        """The windows of the data from `begin` on if some bytes are deleted."""
        windows, data = self._blocks.windows, self._spot.data
        behind = offset + length
        joined = data[max(begin, offset - 2) : offset] + data[behind : behind + 2]
        return [
            *windows[begin : max(begin, offset - 2)],
            *(int.from_bytes(joined[i : i + 3]) for i in range(len(joined) - 2)),
            *windows[behind : behind + LONGEST_BLOCK],
        ]

    def _costs(self, guesses: list[_Guess]) -> list[float]:
        """How badly the blocks behind every deletion fit to what is above them."""
        costs: list[float] = []
        width = self._width
        for first in range(0, len(guesses), _BATCH):
            batch = guesses[first : first + _BATCH]
            seen, shifts = [], []
            for guess in batch:
                blocks, shift, cost = self._blocks_of(guess)
                seen.append(blocks)
                shifts.append(shift)
                costs.append(cost)
            size = 2 * width, len(batch)
            blocks_seen = ImageMath.lambda_eval(
                lambda of: of["seen"] + of["shift"],
                seen=Image.frombytes("F", size, b"".join(seen)),
                shift=Image.frombytes("F", size, b"".join(shifts)),
            )
            for number, cost in enumerate(self._compared(blocks_seen), first):
                costs[number] += cost
        return costs

    def _compared(self, seen: Image.Image) -> list[float]:
        """What the blocks of every row cost that differ from the ones above them."""
        width, count = self._width, seen.height
        size = 2 * width, count
        total = _costs_of(
            seen,
            Image.frombytes("F", size, self._wanted * count),
            Image.frombytes("F", size, self._factors * count),
            Image.frombytes("F", size, self._caps * count),
        )
        # Behind the first row, the blocks above belong to the same guess.
        for back, factors in self._own:
            for part, (begin, cap) in enumerate(((0, _CAP), (width, 0.4 * _CAP))):
                size = width - back, count
                own = _costs_of(
                    _part(seen, begin + back, begin + width),
                    _part(seen, begin, begin + width - back),
                    Image.frombytes("F", size, factors[part] * count),
                    Image.new("F", size, cap),
                )
                total = [a + b for a, b in zip(total, own, strict=True)]
        return total

    def _blocks_of(self, guess: _Guess) -> tuple[bytes, bytes, float]:
        """The values and sizes of all blocks, what to add to them, and their other costs."""
        width, main, path, index = self._width, self._main, guess.path, guess.index
        count = min(path.count, width - index)
        rest = width - index - count
        cost = guess.cost + path.costs[count]
        front, joins = 4 * index - len(guess.values), path.joins
        values = main.values[:front] + guess.values + path.values[: 4 * count]
        sizes = main.sizes[:front] + guess.sizes + path.sizes[: 4 * count]
        shift = bytes(4 * index) + self._tiled(guess.colours, index, count)
        if rest:
            if joins >= 0:
                there = min(rest, main.count - joins)
                values += main.values[4 * joins : 4 * (joins + there)]
                sizes += main.sizes[4 * joins : 4 * (joins + there)]
                cost += main.costs[joins + there] - main.costs[joins]
                shift += self._tiled(self._change(guess), index + count, there)
                rest -= there
            values += _NEVER * rest
            sizes += _NEVER * rest
            shift += bytes(4 * rest)
        return values + sizes, shift + bytes(4 * width), cost

    def _tiled(self, colours: tuple[int, ...], index: int, count: int) -> bytes:
        """For so many blocks from `index` on, the number that belongs to the component."""
        layout = self._layout
        kind = index % layout.kinds
        unit = array("f", [colours[number] for number in layout.component]).tobytes()
        tiles = unit * (count // layout.kinds + 2)
        return tiles[4 * kind : 4 * (kind + count)]

    def _first_wrong(self, path: _Path, begin: int, added: tuple[int, ...], count: int) -> int:
        """How many blocks have a possible colour, if something is added to all of them.

        Junk further in front may have given them impossible ones before. That is no fault
        of the deletion, unless they are even further away now.
        """
        layout = self._layout
        values = array("f")
        values.frombytes(path.values[4 * begin : 4 * (begin + max(0, count))])
        first_kind = self._kind_of(path, begin)
        first = count
        for place in range(min(layout.kinds, len(values))):
            component = layout.component[(first_kind + place) % layout.kinds]
            more, limits = added[component], self._limits[component]
            low = limits[0] - more if more < 0 or path is not self._main else -_FAR
            high = limits[1] - more if more > 0 or path is not self._main else _FAR
            same = values[place :: layout.kinds]
            if min(same) < low or max(same) > high:
                bad = next(n for n, value in enumerate(same) if not low <= value <= high)
                first = min(first, place + bad * layout.kinds)
        return first

    def _kind_of(self, path: _Path, index: int) -> int:
        return (path.kind + index) % self._layout.kinds

    def row(self, guess: _Guess | None) -> Stretch | None:
        """The units that are compared, as far as they can be read, with a deletion or not."""
        spot, kinds, main = self._spot, self._layout.kinds, self._main
        index, start, joins, path = 0, 0, 0, main
        if guess:
            index, path = guess.index, guess.path
            front = index - len(guess.values) // 4
            if main.impossible and main.impossible[0] < front:
                return None  # what is in front of the deletion cannot be read
            start = index + path.count  # here the main path begins
            joins = path.joins
        end = spot.units * kinds
        for bad in path.impossible[:1]:
            end = min(end, index + bad)
        if guess and joins >= 0:
            later = bisect_left(main.impossible, joins)
            for bad in main.impossible[later : later + 1]:
                end = min(end, start + bad - joins)
            end = min(end, start + main.count - joins)
        else:
            end = min(end, index + path.count)
        if guess:
            end = min(end, index + self._first_wrong(path, 0, guess.colours, end - index))
            if start < end:
                changes = self._change(guess)
                end = min(end, start + self._first_wrong(main, joins, changes, end - start))
        end -= end % kinds
        if end <= index or not end:
            return None
        if not guess:
            position, colours = main.positions[end], main.colours[end]
        elif end <= start:
            position = path.positions[end - index]
            colours = self._sum(guess, end - index)
        else:
            place = joins + end - start
            position = main.positions[place]
            colours = _sum(main.colours[place], self._change(guess))

        if not guess:
            number, count = bits(spot.data, spot.position, position), position - spot.position
        else:
            cut, goes_on = 8 * guess.offset, 8 * (guess.offset + guess.length)
            number = bits(spot.data, spot.position, cut) << (position - goes_on)
            number |= bits(spot.data, goes_on, position)
            count = cut - spot.position + position - goes_on
        return Stretch(end // kinds, spot.colours, number, count, colours)
