"""Repair whole JPEG files.

JPEG files have no checksum, so no repair can be proven right. A repaired file opens when
its scan has exactly the blocks that the picture needs.
"""

import io
import time
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import cached_property

from PIL import Image

from needfix import messages
from needfix.deletions import Deletions, joined, place_after, with_removed
from needfix.edits import Edit, Evidence, apply_edits
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.jpeg import END, START, Frame, end_of_image, read_frame, segments
from needfix.formats.jpeg_header import repair_header
from needfix.formats.jpeg_scan import Layout, Overview, Unstuffed, overview, unstuffed
from needfix.formats.jpeg_search import (
    LENGTHS,
    Finding,
    Judge,
    Spot,
    accepted,
    beside,
    spot_at,
    spots,
    usual_differences,
)
from needfix.workers import Check, Team, go_on

_BATCH = 2  # spots for every process before the best findings are used
_LONG = range(LENGTHS.stop, 73)
"""Several pieces close together look like one long piece."""
_FEW_SPOTS = 12
_BETTER = 300.0
"""How much better than an earlier deletion another one has to be to replace it."""
_DOUBTFUL_GAIN = 800.0
_SAME_PLACE = 200  # bytes
_FAR_APART = 1000  # bytes
_MANY = 3
"""So many deletions show that a scan is damaged, even if some are still missing."""
_ANY_GAIN, _ANY_SHARE = 300.0, 0.9
"""What is enough for a deletion that gives the scan the right number of units."""


class _TimeUpError(Exception):
    pass


class _Judges:
    """What every process needs. It prepares its tables only when it starts to work."""

    def __init__(self, frame: Frame) -> None:
        self._frame = frame

    @cached_property
    def judge(self) -> Judge:
        return Judge(Layout(self._frame))


@dataclass(frozen=True, slots=True)
class _Task:
    spot: Spot
    lengths: range = LENGTHS
    shift: float | None = None
    instead: tuple[int, int] | None = None
    exact: tuple[int, int] | None = None
    """Look for the exact place of this deletion only."""


def _look(judges: _Judges, task: _Task) -> Finding | None:
    if task.exact:
        return judges.judge.exact(task.spot, task.exact)
    return judges.judge(task.spot, task.lengths, task.shift, task.instead)


type _Looking = Team[_Judges, _Task, Finding | None]


@dataclass(frozen=True, slots=True)
class ScanRepair:
    """The deletions in a scan without its stuffing, and what is left to do."""

    deletions: Deletions
    view: Overview
    in_time: bool
    doubts: Deletions
    """What would be deleted from a damaged file, but not from one that looks healthy."""


class _ScanSearch:
    """Looks for junk again and again until nothing more is found."""

    def __init__(
        self,
        view: Overview,
        jobs: int,
        check: Check,
        damaged: bool,
    ) -> None:
        self._first_view = self._view = view
        self._suspicious = not view.healthy
        self._looked_healthy = not self._suspicious
        self._damaged = damaged
        self._jobs = jobs
        self._check = check
        self._deletions: Deletions = ()
        self._known: dict[object, Finding | None] = {}
        self._doubts: Deletions = ()

    def run(self) -> ScanRepair:
        in_time = True
        with Team(_look, _Judges(self._view.layout.frame), self._jobs) as team:
            try:
                while self._round(team):
                    self._check()
                self._find_exact_places(team)
            except _TimeUpError:
                in_time = False
        few = len(self._deletions) < _MANY
        if self._looked_healthy and few and not self._view.healthy:
            # Whatever seemed to be wrong was not. A healthy picture must not be harmed.
            return ScanRepair((), self._first_view, in_time, ())
        return ScanRepair(self._deletions, self._view, in_time, self._doubts)

    def _round(self, team: _Looking) -> bool:
        """Look into the clearest spots until something can be deleted."""
        places = spots(self._view, check=self._check)
        doubtful = []
        size = _BATCH * self._jobs
        for first in range(0, len(places), size):
            batch = places[first : first + size]
            found = self._findings(team, [_Task(spot) for spot in batch])
            if self._delete(found):
                return True
            if not self._suspicious:
                for finding in found:
                    if finding and accepted(finding, suspicious=True):
                        self._doubts = joined(self._doubts, finding.offset, finding.length)
            for spot, finding in zip(batch, found, strict=True):
                if finding and finding.before - finding.after >= _DOUBTFUL_GAIN:
                    doubtful.append(spot)

        if not self._suspicious:
            # The shifts of several pieces may add up to nothing by chance.
            self._suspicious = self._has_enough_doubts()
            return self._suspicious
        self._check()
        # Something does not fit there, but nothing in that part of the scan is to blame.
        around = [
            _Task(other)
            for spot in doubtful
            for forward in (False, True)
            if (other := beside(self._view, spot, forward))
        ]
        if self._delete(self._findings(team, around)):
            return True
        self._check()
        clearest = places[:_FEW_SPOTS]
        if self._delete(self._findings(team, [_Task(spot, _LONG) for spot in clearest])):
            return True
        if self._revise(team):
            return True
        # If only one piece is left, it is known how many units it has added. The same holds
        # for every part between two restart markers.
        single = len(self._view.starts) == 1
        surplus = self._view.surplus
        if single and surplus and surplus == int(surplus):
            places = [*spots(self._view, int(surplus)), *places]
        known = [_Task(spot, shift=spot.surplus) for spot in places if spot.surplus]
        good = [
            finding
            for finding in self._findings(team, known)
            if finding
            and finding.before - finding.after >= _ANY_GAIN
            and finding.after <= _ANY_SHARE * finding.before
        ]
        good.sort(key=_gain)
        return self._delete(good[-1:] if single else good, sure=True)

    def _has_enough_doubts(self) -> bool:
        """Whether doubtful places show that a scan is damaged that looks healthy.

        A few healthy pictures have such places, too. So something else has to be damaged.
        """
        if not self._damaged:
            return False
        apart = 0
        last = -_FAR_APART
        for offset, _ in self._doubts:
            if offset - last >= _FAR_APART:
                apart += 1
                last = offset
        return apart >= _MANY

    def _revise(self, team: _Looking) -> bool:
        """Put every piece back and look again, now that the junk around it is gone."""
        put_back = self._put_back()
        tasks = [_Task(spot, instead=place) for spot, place, _ in put_back]
        better = [
            (finding.before - finding.after, finding, piece)
            for finding, (_, _, piece) in zip(self._findings(team, tasks), put_back, strict=True)
            if finding and finding.before - finding.after >= _BETTER
        ]
        if not better:
            return False
        _, finding, piece = max(better, key=lambda item: item[0])
        self._deletions, self._view = self._without_deletion(piece)
        return self._delete([finding], sure=True)

    def _without_deletion(self, piece: tuple[int, int]) -> tuple[Deletions, Overview]:
        """All other deletions, and the scan with this piece in it again."""
        offset, length = piece
        others = tuple(other for other in self._deletions if other != piece)
        place = place_after(offset, others)
        junk = self._first_view.data[offset : offset + length]
        return others, self._view.changed(place, 0, junk)

    def _put_back(self) -> list[tuple[Spot, tuple[int, int], tuple[int, int]]]:
        """For every deletion the spot without it, its place there, and the deletion."""
        found = []
        scales = usual_differences(self._view) if self._deletions else None
        for offset, length in self._deletions:
            self._check()
            others, view = self._without_deletion((offset, length))
            place = place_after(offset, others)
            spot = spot_at(view, place, scales) if scales else None
            if spot:
                found.append((spot, (place - spot.offset, length), (offset, length)))
        return found

    def _find_exact_places(self, team: _Looking) -> None:
        """Move every deletion to the place where it breaks the fewest blocks."""
        put_back = self._put_back()
        tasks = [_Task(spot, exact=place) for spot, place, _ in put_back]
        found = [
            (piece, with_removed(f.offset, rest), with_removed(f.offset + f.length - 1, rest) + 1)
            for f, (_, _, piece) in zip(self._findings(team, tasks), put_back, strict=True)
            if f
            for rest in [tuple(other for other in self._deletions if other != piece)]
        ]
        for piece, start, end in found:
            if piece not in self._deletions:
                continue
            others, view = self._without_deletion(piece)
            first, last = place_after(start, others), place_after(end, others)
            view = view.changed(first, last - first)
            if view.surplus == self._view.surplus:
                self._deletions, self._view = joined(others, start, end - start), view

    def _findings(self, team: _Looking, tasks: list[_Task]) -> list[Finding | None]:
        """The best deletion for every task. Most spots were there in the last round, too."""
        keys = [_key(task) for task in tasks]
        new = [number for number, key in enumerate(keys) if key not in self._known]
        try:
            for number, finding in team.map([tasks[n] for n in new], self._check):
                if finding:
                    offset = finding.offset - tasks[new[number]].spot.offset
                    finding = replace(finding, offset=offset)
                self._known[keys[new[number]]] = finding
        except _TimeUpError:
            pass  # what has been found by now can still be used
        findings: list[Finding | None] = []
        for key, task in zip(keys, tasks, strict=True):
            finding = self._known.get(key)
            if finding:
                finding = replace(finding, offset=finding.offset + task.spot.offset)
            findings.append(finding)
        return findings

    def _delete(self, findings: Iterable[Finding | None], sure: bool = False) -> bool:
        """Delete the best findings that have nothing to do with each other, if any are good."""
        good = [f for f in findings if f and (sure or accepted(f, self._suspicious))]
        if not good:
            return False
        view = self._view
        row = len(view.data) * view.layout.across // max(1, view.layout.units)
        chosen: list[Finding] = []
        for finding in sorted(good, key=_gain, reverse=True):
            if all(abs(finding.offset - other.offset) > 2 * row + 1000 for other in chosen):
                chosen.append(finding)
        before = self._deletions
        # The last one comes first, so that the places of the others stay the same.
        for finding in sorted(chosen, key=lambda f: f.offset, reverse=True):
            start = with_removed(finding.offset, before)
            end = with_removed(finding.offset + finding.length - 1, before) + 1
            self._deletions = joined(self._deletions, start, end - start)
            self._view = self._view.changed(finding.offset, finding.length)
        self._suspicious = True
        self._doubts = ()
        return True


def _gain(finding: Finding) -> float:
    return finding.before - finding.after


def _key(task: _Task) -> object:
    """Equal for tasks that lead to the same finding, wherever the spot is."""
    spot = task.spot
    return (
        task.lengths,
        task.shift,
        task.instead,
        task.exact,
        spot.data,
        spot.position,
        spot.window,
        spot.units,
        spot.visible - spot.first,
        spot.lead,
        tuple(
            (part.bits, *(a - b for a, b in zip(part.before, spot.colours, strict=True)))
            for part in spot.above
        ),
    )


def _until(deadline: float) -> Check:
    def check() -> None:
        if time.monotonic() > deadline:
            raise _TimeUpError

    return check


def repair_scan(view: Overview, deadline: float, jobs: int, damaged: bool = False) -> ScanRepair:
    """Delete the junk in a scan as far as it is found until the deadline.

    `damaged` tells that something else in the file is damaged.
    """
    check = _until(deadline)
    return _ScanSearch(view, jobs, check, damaged).run()


# --- the whole file ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Scan:
    """A scan as it is in the file."""

    frame: Frame
    start: int
    end: int
    has_end: bool

    @property
    def clean(self) -> bool:
        return self.frame.readable

    def read(self, data: bytes, check: Check = go_on) -> tuple[Unstuffed, Overview]:
        layout = Layout(self.frame)
        clean = unstuffed(data[self.start : self.end], self.frame.interval, layout.units)
        return clean, overview(layout, clean.data, clean.starts, check)


def _scan_at(data: bytes, frame: Frame, start: int) -> _Scan:
    end = end_of_image(data, start)
    has_end = end - start >= len(END) and data.endswith(END, start, end)
    return _Scan(frame, start, end - len(END) if has_end else end, has_end)


def _scan_of(data: bytes) -> _Scan | None:
    found, start = segments(data)
    frame = read_frame(found)
    return _scan_at(data, frame, start) if frame and data.startswith(START) else None


def _opens(data: bytes) -> bool:
    try:
        with warnings.catch_warnings():  # the caller has checked the size
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                image.load()
    except Exception:  # Pillow raises many kinds of errors on damaged files
        return False
    return True


def rate(data: bytes, check: Check = go_on) -> Outcome:
    """Judge a file by itself. A JPEG file can never be verified, for it has no checksum.

    Most damaged files open, too. So the scan must have the right number of blocks.
    """
    scan = _scan_of(data)
    if scan is None or scan.frame.too_large or not _opens(data):
        return Outcome.FAILED
    if scan.clean and not scan.read(data, check)[1].healthy:
        return Outcome.PARTIAL
    return Outcome.OPENS if scan.has_end and scan.end + len(END) == len(data) else Outcome.PARTIAL


def _scan_edits(raw: bytes, clean: Unstuffed, deletions: Deletions) -> list[Edit]:
    """The edits in the scan as it is in the file, where 00 follows every FF."""
    edits, gone = [], bytearray(len(raw) + 1)
    for offset, length in deletions:
        begin, end = clean.place(offset), clean.place(offset + length)
        if begin and raw[begin - 1] == 0xFF and raw[end - 1] == 0:
            end -= 1  # the junk stood between FF and its 00
        if begin < end:
            edits.append(Edit.delete(begin, end - begin, "junk", Evidence.PROBABLE))
            gone[begin:end] = b"\1" * (end - begin)
    place = raw.find(b"\xff")
    while place >= 0:
        behind = place + 1
        while gone[behind]:
            behind += 1
        is_restart = place in clean.markers
        if not gone[place] and not is_restart and raw[behind : behind + 1] != b"\0":
            edits.append(Edit.insert(place + 1, b"\0", "stuffing", Evidence.PROBABLE))
        place = raw.find(b"\xff", place + 1)
    return edits


def _moved(edits: Iterable[Edit], distance: int) -> list[Edit]:
    return [replace(edit, offset=edit.offset + distance) for edit in edits]


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a JPEG file. The deadline is a value of `time.monotonic()`."""
    now = time.monotonic()
    header = repair_header(data, now + max(0.0, deadline - now) / 4)
    if header.frame is None:
        return RepairResult(Outcome.FAILED, data, (), header.unsolved, 0, 0)
    scan = _scan_at(data, header.frame, header.start)
    if scan.frame.too_large:
        size = scan.frame.width, scan.frame.height
        raise NeedFixError(messages.too_many_pixels(*size, MAX_PIXELS))
    edits, unsolved = [*header.edits], [*header.unsolved]
    check = _until(deadline)
    healthy = not scan.clean
    try:
        if scan.clean:
            clean, view = scan.read(data, check)
            damaged = bool(header.edits) or not scan.has_end
            done = repair_scan(view, deadline, jobs, damaged)
            healthy = done.view.healthy
            if done.deletions or not healthy:
                raw = data[scan.start : scan.end]
                edits += _moved(_scan_edits(raw, clean, done.deletions), scan.start)
            unsolved += _unsolved(done, clean, scan.start, scan.end)
    except _TimeUpError:  # not even enough time to read everything once
        unsolved.append(Region("scan", scan.start, scan.end - scan.start, False, None))
    if not scan.has_end:
        edits.append(Edit.insert(scan.end, END, "eoi", Evidence.CERTAIN))
    end = scan.end + (len(END) if scan.has_end else 0)
    if end < len(data):
        edits.append(Edit.delete(end, len(data) - end, "trailing", Evidence.CERTAIN))
    edits.sort(key=lambda edit: (edit.offset, edit.length))
    repaired = apply_edits(data, edits)
    try:
        outcome = rate(repaired, check)
    except _TimeUpError:  # the search has already read the result
        outcome = Outcome.OPENS if healthy else Outcome.PARTIAL

    return RepairResult(outcome, repaired, tuple(edits), tuple(unsolved), 0, 0, checked=scan.clean)


def _unsolved(done: ScanRepair, clean: Unstuffed, start: int, end: int) -> list[Region]:
    """The places that cannot be read after the repair either."""
    places = {done.view.positions[index] // 8 for index in done.view.impossible}
    places |= {offset for offset, _ in done.doubts}
    offsets = sorted(clean.place(with_removed(place, done.deletions)) for place in places)
    regions: list[Region] = []
    for offset in offsets:
        first = start + offset
        if regions and first - regions[-1].offset - regions[-1].length < _SAME_PLACE:
            first = regions.pop().offset
        regions.append(Region("scan", first, start + offset + 1 - first, False, None))
    if not regions and not done.view.healthy:
        # The picture has moved somewhere, but nothing tells where.
        regions.append(Region("scan", start, end - start, False, None))
    return regions
