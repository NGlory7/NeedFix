"""Notice where the picture of a JPEG file stops to fit.

Behind a piece of junk every block stands a few places too far on and has a colour that is
off by the same amount. So from there on, a row fits better to the row above if it is moved
or if its colour is changed. How well it fits by itself says little, because some pictures
are smooth and others are not.
"""

from array import array
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import accumulate
from statistics import median

from PIL import Image, ImageMath

from needfix.formats.jpeg_scan import Overview
from needfix.workers import Check, go_on

_SHIFTS = range(-8, 17)
"""How many units one piece of junk may add to a row or take away from it."""
_CAP = 5.0
_LEAST = 8.0
_MOST = 40
_FEW = 10
_WIDEST_FIRST_ROW = 1000  # units
_UNREADABLE = 50.0
_LOOK = 600  # bytes of a wrong part that are looked at together
_TOLERANCE = 4.0
_LEAST_BLOCKS = 4
_LEAST_CHANGE = 0.3
_FAR = 1e6
"""Stands for a block that is not there. It fits to nothing."""


@dataclass(frozen=True, slots=True)
class Alarm:
    points: float
    """How much better the row fits if it is moved or recoloured."""
    unit: int
    """Where the junk seems to be."""
    earliest: int
    latest: int
    """The junk may as well be at any unit from here to there."""
    visible: int
    """The first unit that shows the damage. Nothing is above the first row, so junk in it
    only becomes visible in the second one."""


@dataclass(frozen=True, slots=True)
class _Part:
    """The blocks of one component that touch the row above or the row below."""

    width: int
    """Blocks of a unit, side by side."""
    top: array[float]
    bottom: array[float]
    usual: float
    """What a difference to the row above usually is."""
    top_steps: array[float]
    bottom_steps: array[float]
    usual_step: float
    """The same for the differences between neighbours, which no change of colour alters."""


def _usual(one: Sequence[float], other: Sequence[float]) -> float:
    every = max(1, len(one) // 10_000)
    seen = [abs(a - b) for a, b in zip(one[::every], other[::every], strict=False)]
    return max(1.5, 1.6 * median(seen or [1.0]))


def _steps(values: array[float]) -> array[float]:
    return array("f", [0.0, *(b - a for a, b in zip(values, values[1:], strict=False))])


def _parts(view: Overview, count: int) -> list[_Part]:
    layout = view.layout
    end = count * layout.kinds
    parts = []
    for number, (across, down) in enumerate(layout.factors):
        first = layout.component.index(number)
        top = array("f", bytes(4 * count * across))
        bottom = array("f", bytes(4 * count * across))
        for x in range(across):
            top[x::across] = array("f", view.values[first + x : end : layout.kinds])
            lowest = first + (down - 1) * across + x
            bottom[x::across] = array("f", view.values[lowest : end : layout.kinds])
        row = layout.across * across
        one, other = _steps(top), _steps(bottom)
        usual, usual_step = _usual(top[row:], bottom), _usual(one[row:], other)
        parts.append(_Part(across, top, bottom, usual, one, other, usual_step))
    return parts


def _moved(values: array[float], distance: int) -> bytes:
    """The values so many places further on."""
    gap = array("f", [_FAR]) * abs(distance)
    if distance < 0:
        return (values[-distance:] + gap).tobytes()
    return (gap + values[: len(values) - distance]).tobytes()


def _costs(parts: list[_Part], count: int, distance: int) -> list[float]:
    """How badly every unit fits to the one so many units before it, whatever the colours."""
    total = None
    for part in parts:
        size = count * part.width, 1
        one = Image.frombytes("F", size, part.top_steps.tobytes())
        other = Image.frombytes("F", size, _moved(part.bottom_steps, distance * part.width))
        cost = ImageMath.lambda_eval(
            lambda of: of["min"](abs(of["one"] - of["other"]) / of["usual"], _CAP),
            usual=part.usual_step,
            one=one,
            other=other,
        )
        cost = cost.resize((count, 1), Image.Resampling.BOX)
        if total is not None:
            cost = ImageMath.lambda_eval(lambda of: of["a"] + of["b"], a=total, b=cost)
        total = cost
    costs = array("f")
    if total is not None:
        costs.frombytes(total.tobytes())
    return costs.tolist()


def _sums_of_rows(costs: list[float], across: int) -> list[float]:
    """For every unit the costs of the row that begins there."""
    sums = [0.0, *accumulate(costs)]
    ends = sums[across:] + [sums[-1]] * (across - 1)
    return [end - begin for begin, end in zip(sums, ends, strict=False)][: len(costs)]


def misfit_of_rows(view: Overview) -> float:
    """How badly rows usually fit to the one above. With a wrong width they hardly fit."""
    across, count = view.layout.across, len(view.values) // view.layout.kinds
    if count < across + _LEAST_BLOCKS:
        return 0.0
    costs = _costs(_parts(view, count), count, across)[across:]
    return sum(costs) / len(costs)


def alarms(view: Overview, check: Check = go_on) -> list[Alarm]:
    """The places where junk seems to be, the clearest one first."""
    across, count = view.layout.across, len(view.values) // view.layout.kinds
    if count < across + _LEAST_BLOCKS:
        return _unreadable(view)
    parts = _parts(view, count)
    found = [*_unreadable(view), *_wrong_parts(view), *_first_row(parts, count, across)]
    for unit, shift in _shifted_rows(parts, count, across, check):
        found.append(_first_unit(parts, count, across, unit, shift))
    for unit in range(across, count - _LEAST_BLOCKS, max(_LEAST_BLOCKS, across // 4)):
        check()
        found.append(_first_unit(parts, count, across, unit, 0))
    chosen: list[Alarm] = []
    for alarm in sorted(found, key=lambda alarm: (-alarm.points, alarm.unit)):
        if alarm.points < _LEAST:
            break
        for number, other in enumerate(chosen):
            if abs(alarm.unit - other.unit) <= max(3, across // 12):
                # The same damage. If the alarms do not agree on its place, look at both.
                if alarm.points > other.points / 2:
                    chosen[number] = replace(
                        other,
                        earliest=min(alarm.earliest, other.earliest),
                        latest=max(alarm.latest, other.latest),
                    )
                break
        else:
            if len(chosen) < _MOST:
                chosen.append(alarm)
    return chosen


def alarms_for(view: Overview, shift: int) -> list[Alarm]:
    """The few places from which on a row fits best if it is moved by just so many units."""
    across, count = view.layout.across, len(view.values) // view.layout.kinds
    if not shift or abs(shift) >= across or count < 2 * across + _LEAST_BLOCKS:
        return []
    parts = _parts(view, count)
    in_place = _sums_of_rows(_costs(parts, count, across), across)
    moved = _sums_of_rows(_costs(parts, count, across + shift), across)
    gains = [cost - other for cost, other in zip(in_place, moved, strict=True)]
    units: list[int] = []
    for unit in sorted(range(across, count), key=gains.__getitem__, reverse=True):
        if len(units) == _FEW:
            break
        if all(abs(unit - other) > across // 2 for other in units):
            units.append(unit)
    return [_first_unit(parts, count, across, unit, shift) for unit in units]


def _wrong_parts(view: Overview) -> list[Alarm]:
    """With restart markers it is known which parts have too many or too few units."""
    found: list[Alarm] = []
    ends = (*view.starts[1:], len(view.data))
    for number, surplus in enumerate(view.surpluses if len(view.starts) > 1 else ()):
        if not surplus or len(found) >= _MOST:
            continue
        first = number * view.layout.part
        _, _, last, _ = view.part_of(first)
        pieces = max(1, -(-(ends[number] - view.starts[number]) // _LOOK))
        for piece in range(pieces):
            one, other = (first + (last - first) * n // pieces for n in (piece, piece + 1))
            unit = (one + other) // 2
            found.append(Alarm(_UNREADABLE, unit, one, max(one, other - 1), one))
    return found


def _unreadable(view: Overview) -> list[Alarm]:
    units = sorted({index // view.layout.kinds for index in view.impossible})
    return [Alarm(_UNREADABLE, unit, unit, unit, unit) for unit in units[: 10 * _MOST]]


def _shifted_rows(
    parts: list[_Part], count: int, across: int, check: Check
) -> Iterator[tuple[int, int]]:
    """The units whose row fits better if it is moved, and by how much, best first."""
    in_place = _sums_of_rows(_costs(parts, count, across), across)
    best, shifts = [float("inf")] * count, [0] * count
    for shift in _shifts(across):
        check()
        if shift:
            for unit, cost in enumerate(
                _sums_of_rows(_costs(parts, count, across + shift), across)
            ):
                if cost < best[unit]:
                    best[unit], shifts[unit] = cost, shift
    gains = [cost - other for cost, other in zip(in_place, best, strict=True)]
    free = bytearray(b"\1") * count
    half = across // 2
    found = 0
    for unit in sorted(range(across, count), key=gains.__getitem__, reverse=True):
        if gains[unit] < _LEAST or found == _MOST:
            return
        if free[unit]:
            free[unit - half : unit + half] = bytes(len(free[unit - half : unit + half]))
            found += 1
            yield unit, shifts[unit]


def _shifts(across: int) -> list[int]:
    """In a narrow picture, a row cannot be moved by many units."""
    return [shift for shift in _SHIFTS if abs(shift) < across]


def _tolerance(points: float) -> float:
    """Units are as good as the best one if they reach so many points less."""
    return _TOLERANCE + 0.05 * points


def _capped(cost: float) -> float:
    return cost if cost < _CAP else _CAP


def _change(part: _Part, distance: int, units: range) -> float | None:
    """How much brighter some units usually are than the ones so many units before them."""
    moved = distance * part.width
    first, last = max(units.start * part.width, moved), units.stop * part.width
    below, above = part.top[first:last], part.bottom[max(0, first - moved) : max(0, last - moved)]
    changes = [a - b for a, b in zip(below, above, strict=False)]
    return median(changes) if len(changes) >= _LEAST_BLOCKS else None


def _gains(parts: list[_Part], across: int, shift: int, sample: range, units: range) -> list[float]:
    """How much better units fit if they are moved and get the colours that suit the sample."""
    gains = [0.0] * len(units)
    # From one row to the next, most pictures get a little brighter or darker anyway.
    row_before = range(max(across, sample.start - across), sample.start)
    for part in parts:
        change = _change(part, across + shift, sample)
        usual_change = _change(part, across, row_before) or 0.0
        if change is None:
            continue
        if not shift and abs(change - usual_change) < _LEAST_CHANGE * part.usual:
            continue
        wide = part.width
        row, moved = across * wide, (across + shift) * wide
        for index in range(max(row, moved, units.start * wide), units.stop * wide):
            value, near, other = part.top[index], index - row, index - moved
            gain = _capped(abs(value - part.bottom[near] - usual_change) / part.usual)
            gain -= _capped(abs(value - part.bottom[other] - change) / part.usual)
            if shift:
                step = part.top_steps[index]
                gain += _capped(abs(step - part.bottom_steps[near]) / part.usual_step)
                gain -= _capped(abs(step - part.bottom_steps[other]) / part.usual_step)
            gains[index // wide - units.start] += gain / wide
    return gains


def _first_unit(parts: list[_Part], count: int, across: int, unit: int, shift: int) -> Alarm:
    """From where on the picture fits better if it is moved."""
    units = range(max(across, unit - across // 2), min(count, unit + across))
    gains = _gains(parts, across, shift, range(unit, units.stop), units)
    behind = [*accumulate(reversed(gains))][::-1]
    points = max(behind)
    good = [
        unit
        for unit, gain in zip(units, behind, strict=True)
        if gain >= points - _tolerance(points)
    ]
    first = units[behind.index(points)]
    return Alarm(points, first, good[0], good[-1], first)


def _first_row(parts: list[_Part], count: int, across: int) -> list[Alarm]:
    """Junk in the first row: only the units before it have the right ones below them."""
    if across > _WIDEST_FIRST_ROW:
        return []
    units = range(across, min(count, 2 * across))
    best = 0.0, 0, 0, 0
    for shift in _shifts(across):
        for share in range(1, 9):
            sample = range(
                across, min(units.stop, across + max(_LEAST_BLOCKS, across * share // 8))
            )
            sums = [*accumulate(_gains(parts, across, shift, sample, units))]
            points = max(sums)
            if points > best[0]:
                good = [
                    unit for unit, gain in enumerate(sums, 1) if gain >= points - _tolerance(points)
                ]
                best = points, sums.index(points) + 1, good[0], good[-1]
    points, unit, earliest, latest = best
    return [Alarm(points, unit, earliest, latest, across)] if points else []
