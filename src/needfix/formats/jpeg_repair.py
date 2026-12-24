"""Repair whole JPEG files.

JPEG files have no checksum, so no repair can be proven right. A repaired file opens when
its scan has exactly the blocks that the picture needs.
"""

import io
import math
import time
import warnings
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from PIL import Image

from needfix import messages
from needfix.deletions import Deletions, joined, place_after, with_removed
from needfix.edits import Edit, Evidence, apply_edits
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS, Outcome, Region, RepairResult
from needfix.formats.jpeg import END, START, Frame, end_of_image, read_frame, segments
from needfix.formats.jpeg_header import HeaderFix, repair_header
from needfix.formats.jpeg_scan import Layout, Overview, Unstuffed, overview, unstuffed
from needfix.formats.jpeg_search import (
    LENGTHS,
    LONG_LENGTHS,
    Case,
    Finding,
    LazyJudge,
    Spot,
    accepted,
    beside,
    spot_at,
    spots,
    usual_differences,
)
from needfix.search import never
from needfix.workers import Check, Team, go_on

_BATCH = 2  # spots for every process before the best findings are used
_FEW_SPOTS = 12
_BETTER = 300.0
"""How much better than an earlier deletion another one has to be to replace it."""
_DOUBTFUL_GAIN = 800.0
_SAME_PLACE = 200  # bytes
_FAR_APART = 1000  # bytes
_NEAR = 100  # bytes
_MOST_EDITS = 100_000
_MANY = 3
"""So many deletions show that a scan is damaged, even if some are still missing."""
_ANY_GAIN, _ANY_SHARE = 300.0, 0.9
"""What is enough for a deletion that gives the scan the right number of units."""


class _TimeUpError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class _Task:
    spot: Spot
    lengths: range = LENGTHS
    shift: float | None = None
    instead: tuple[int, int] | None = None
    exact: tuple[int, int] | None = None
    """Look for the exact place of this deletion only."""


def _look(judge: LazyJudge, task: _Task) -> Finding | None:
    if task.exact:
        return judge.judge.exact(task.spot, task.exact)
    return judge.judge(task.spot, task.lengths, task.shift, task.instead)


type _Looking = Team[LazyJudge, _Task, Finding | None]


@dataclass(frozen=True, slots=True)
class ScanRepair:
    """The deletions in a scan without its stuffing, and what is left to do."""

    deletions: Deletions
    view: Overview
    in_time: bool
    doubts: Deletions
    """What would be deleted from a damaged file, but not from one that looks healthy."""


class _ScanSearch:
    """Looks for junk again and again until nothing more is found or the check ends it.

    `damaged` tells that something else in the file is damaged, and `bare` where the scan has
    an FF that no healthy one has.
    """

    def __init__(
        self,
        view: Overview,
        jobs: int,
        check: Check,
        damaged: bool,
        bare: Sequence[int],
    ) -> None:
        self._first_view = self._view = view
        self._jobs = jobs
        self._check = check
        self._damaged = damaged
        self._bare = bare
        self._deletions: Deletions = ()
        self._known: dict[object, Finding | None] = {}
        self._doubts: Deletions = ()
        self._doubtful = False
        """Whether many places look damaged, although the number of units is right."""
        self._misled = False
        """Whether the first search has made the scan worse."""

    def run(self) -> ScanRepair:
        in_time = True
        looked_healthy = self._case is Case.HEALTHY
        with Team(_look, LazyJudge(self._view.layout.frame), self._jobs) as team:
            try:
                self._search(team)
                if self._is_worse():
                    self._start_again()
                    self._misled = True
                    self._search(team)
                self._find_exact_places(team)
            except _TimeUpError:
                in_time = False
        if self._is_worse():
            self._start_again()
        few = len(self._deletions) < _MANY or not self._damaged
        if looked_healthy and few and not self._view.healthy:
            # Whatever seemed to be wrong was not. A healthy picture must not be harmed.
            return ScanRepair((), self._first_view, in_time, self._deletions)
        return ScanRepair(self._deletions, self._view, in_time, self._doubts)

    def _search(self, team: _Looking) -> None:
        while self._round(team):
            self._check()

    def _is_worse(self) -> bool:
        """Whether the deletions have only led away from the right number of units."""
        first, now = self._first_view, self._view
        further = abs(now.surplus) > abs(first.surplus)
        return further and len(now.impossible) >= len(first.impossible)

    def _start_again(self) -> None:
        self._deletions, self._view = (), self._first_view
        self._doubts, self._doubtful = (), False

    @property
    def _case(self) -> Case:
        if self._doubtful or not self._view.healthy or self._bare_places():
            return Case.MISLEADING if self._misled else Case.DAMAGED
        if len(self._deletions) > 1:
            # Where several pieces were, more may be left whose shifts add up to nothing.
            return Case.DAMAGED
        return Case.SOLVED if self._deletions else Case.HEALTHY

    def _round(self, team: _Looking) -> bool:
        """Look into the clearest spots until something can be deleted."""
        case = self._case
        places = [*self._bare_spots(), *spots(self._view, check=self._check)]
        doubtful = []
        doubts = []
        size = _BATCH * self._jobs
        for first in range(0, len(places), size):
            batch = places[first : first + size]
            found = self._findings(team, [_Task(spot) for spot in batch])
            if self._delete(found):
                return True
            doubts += [f for f in found if f and accepted(f, Case.DAMAGED)]
            for spot, finding in zip(batch, found, strict=True):
                if finding and finding.before - finding.after >= _DOUBTFUL_GAIN:
                    doubtful.append(spot)

        if case in (Case.HEALTHY, Case.SOLVED):
            for finding in doubts:
                self._doubts = joined(self._doubts, finding.offset, finding.length)
            # The shifts of several pieces may add up to nothing by chance. But some healthy
            # pictures have doubtful places as well, so something else has to be damaged.
            clear = [finding.offset for finding in doubts if not finding.like_an_edge]
            known = self._damaged or case is Case.SOLVED
            self._doubtful = known and _far_apart(clear) >= _MANY
            return self._doubtful or (known and self._delete_together(doubts))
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
        if self._delete(self._findings(team, [_Task(spot, LONG_LENGTHS) for spot in clearest])):
            return True
        return self._revise(team) or self._delete_last(team, places)

    def _delete_together(self, doubts: list[Finding]) -> bool:
        """Delete what does no harm to the number of units only if all of it is deleted."""
        chosen = self._apart([finding for finding in doubts if not finding.like_an_edge])
        together = len(chosen) > 1 and self._without(chosen)[1].healthy
        return together and self._delete(chosen, sure=True)

    def _delete_last(self, team: _Looking, places: list[Spot]) -> bool:
        """If only one piece is left, it is known how many units it has added.

        The same holds for every part between two restart markers.
        """
        single = len(self._view.starts) == 1
        surplus = self._view.surplus
        if single and surplus and surplus == int(surplus):
            places = [*spots(self._view, int(surplus)), *places]
        known = [_Task(spot, shift=spot.surplus) for spot in places if spot.surplus]
        good = [
            finding
            for finding in self._findings(team, known)
            if finding
            and _gain(finding) >= _ANY_GAIN
            and finding.after <= _ANY_SHARE * finding.before
        ]
        good.sort(key=_gain, reverse=True)
        if not single:
            return self._delete(good, sure=True)
        # That proves little. So nothing else may be wrong in the scan then.
        best = next((f for f in good if self._without([f])[1].healthy), None)
        return self._delete([best], sure=True)

    def _bare_places(self) -> list[int]:
        """Where an FF without a 00 shows that there is still junk."""
        return [place for place in self._bare if not _is_near(place, self._deletions)]

    def _bare_spots(self) -> list[Spot]:
        left = self._bare_places()[:_FEW_SPOTS]
        scales = usual_differences(self._view) if left else None
        found = (
            spot_at(self._view, place_after(place, self._deletions), scales)
            for place in left
            if scales
        )
        return [spot for spot in found if spot]

    def _revise(self, team: _Looking) -> bool:
        """Put every piece back and look again, now that the junk around it is gone."""
        for piece in self._deletions if not self._view.healthy else ():
            others, view = self._without_deletion(piece)
            if view.healthy:  # this one was wrong
                self._deletions, self._view = others, view
                return True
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
                self._deletions = joined(others, start, end - start, self._first_view.starts)
                self._view = view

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
        view = self._view
        case = self._case
        good = [f for f in findings if f and (sure or accepted(f, case, view.surplus))]
        if not good:
            return False
        chosen = self._apart(good)
        best = self._without(chosen)
        if len(chosen) > 1 and not best[1].healthy:
            # If one of them is enough, the others only hide something that is in the picture.
            alone = (
                self._without([one])
                for one in chosen
                if one.shift == view.surplus
                and (len(chosen) == 2 or all(f.like_an_edge for f in chosen if f is not one))
            )
            best = next((one for one in alone if one[1].healthy), best)
        self._deletions, self._view = best
        self._doubts = ()
        return True

    def _apart(self, findings: list[Finding]) -> list[Finding]:
        """The best findings that are so far from each other that each is right on its own."""
        view = self._view
        row = len(view.data) * view.layout.across // max(1, view.layout.units)
        chosen: list[Finding] = []
        for finding in sorted(findings, key=_gain, reverse=True):
            if all(abs(finding.offset - other.offset) > 2 * row + 1000 for other in chosen):
                chosen.append(finding)
        return chosen

    def _without(self, findings: list[Finding]) -> tuple[Deletions, Overview]:
        """The deletions and the scan with these findings deleted, too."""
        deletions, view = self._deletions, self._view
        # The last one comes first, so that the places of the others stay the same.
        for finding in sorted(findings, key=lambda f: f.offset, reverse=True):
            start = with_removed(finding.offset, self._deletions)
            end = with_removed(finding.offset + finding.length - 1, self._deletions) + 1
            deletions = joined(deletions, start, end - start, view.starts)
            view = view.changed(finding.offset, finding.length)
        return deletions, view


def _far_apart(offsets: Iterable[int]) -> int:
    """How many of some places are not close to each other."""
    count, last = 0, -_FAR_APART
    for offset in sorted(offsets):
        if offset - last >= _FAR_APART:
            count += 1
            last = offset
    return count


def _is_near(place: int, deletions: Deletions) -> bool:
    """Whether a deletion has most likely removed the junk at this place."""
    return any(offset - _NEAR <= place < offset + length + _NEAR for offset, length in deletions)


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


def _until(deadline: float, stopped: Callable[[], bool] = never) -> Check:
    def check() -> None:
        if time.monotonic() > deadline or stopped():
            raise _TimeUpError

    return check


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


def _stretch(raw: bytes, clean: Unstuffed, offset: int, length: int) -> tuple[int, int]:
    """Where bytes of the scan without its stuffing begin and end in the file."""
    begin, end = clean.place(offset), clean.place(offset + length - 1) + 1
    if raw[end - 1] == 0xFF and raw[end : end + 1] == b"\0":
        end += 1
    if begin and raw[begin - 1] == 0xFF and raw[end - 1] == 0:
        end -= 1  # the junk stood between FF and its 00
    return begin, end


def _scan_edits(raw: bytes, clean: Unstuffed, deletions: Deletions) -> list[Edit]:
    """The edits in the scan as it is in the file, where 00 follows every FF."""
    edits: list[Edit] = []
    gone = bytearray(len(raw) + 1)
    for offset, length in deletions:
        begin, end = _stretch(raw, clean, offset, length)
        if begin < end:
            edits.append(Edit.delete(begin, end - begin, "junk", Evidence.PROBABLE))
            gone[begin:end] = b"\1" * (end - begin)
    place = raw.find(b"\xff")
    while place >= 0 and len(edits) < _MOST_EDITS:
        if place in clean.fill:
            place = raw.find(b"\xff", clean.fill[place])
            if place < 0:
                break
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


@dataclass(frozen=True, slots=True)
class JpegPuzzle:
    """What is known about a file whose scan can be read, so that a person can go on.

    All deletions are counted in the scan without its stuffing.
    """

    data: bytes
    """The damaged file."""
    header: HeaderFix
    scan: _Scan
    clean: Unstuffed
    first: Overview
    """The scan without any deletion."""
    deletions: Deletions
    """What the engine has found."""
    doubts: Deletions = ()
    """Places that look wrong to the engine, counted in the scan with its deletions."""

    @property
    def region(self) -> Region:
        """The scan in the file."""
        return Region("scan", self.scan.start, self.scan.end - self.scan.start, False, None)

    @property
    def raw(self) -> bytes:
        return self.data[self.scan.start : self.scan.end]

    def view(self, deletions: Deletions) -> Overview:
        view = self.first
        for offset, length in reversed(deletions):
            view = view.changed(offset, length)
        return view

    def fits(self, deletions: Deletions, view: Overview) -> bool:
        """Whether nothing that can be counted is wrong with these deletions."""
        return view.healthy and not self.bare_left(deletions)

    def bare_left(self, deletions: Deletions) -> list[int]:
        """Where an FF without a 00 shows that there is still junk."""
        bare = self.clean.bare_in_data()
        return [place for place in bare if not _is_near(place, deletions)]

    def file(self, deletions: Deletions) -> bytes:
        """The repaired file with these deletions."""
        edits = _edits(self.data, self.header, self.scan, self.clean, deletions)
        return apply_edits(self.data, edits)

    def in_file(self, offset: int, length: int) -> tuple[int, int]:
        """The place and length of some bytes of the scan in the damaged file."""
        begin, end = _stretch(self.raw, self.clean, offset, length)
        return self.scan.start + begin, end - begin

    def in_scan(self, offset: int, length: int) -> tuple[int, int] | None:
        """The same the other way round, or None if this cannot be deleted.

        That is so outside of the scan, and where a restart marker is.
        """
        begin = offset - self.scan.start
        end = begin + length
        if begin < 0 or length < 1 or end > self.scan.end - self.scan.start:
            return None
        if any(begin < marker + 2 and marker < end for marker in self.clean.markers):
            return None
        places, raw = range(len(self.clean.data)), self.raw
        first, last = (bisect_left(places, at, key=self.clean.place) for at in (begin, end))
        if first == last:
            return None
        # If the junk stood between FF and its 00, the scan has read this 00 as a byte.
        parted = begin > 0 and raw[begin - 1] == 0xFF != raw[end - 1] and raw[begin] != 0
        if parted and raw[end : end + 1] == b"\0":
            last += 1
        return first, last - first

    def joined(self, deletions: Deletions, offset: int, length: int) -> Deletions | None:
        """The deletions with one more, or None if it cannot be deleted.

        Some different deletions take the same bytes out of the file, so it is counted there.
        """
        piece = self.in_scan(*self.in_file(offset, length))
        return joined(deletions, *piece, self.clean.starts) if piece else None


def repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a JPEG file. The deadline is a value of `time.monotonic()`."""
    return repair_with_puzzle(data, deadline, jobs)[0]


def repair_with_puzzle(
    data: bytes,
    deadline: float,
    jobs: int = 1,
    stopped: Callable[[], bool] = never,
    read_anyway: bool = False,
) -> tuple[RepairResult, JpegPuzzle | None]:
    """The same, and what a person needs to go on if the scan can be read.

    `stopped` is asked again and again whether to end before the deadline. With `read_anyway`
    the scan is read once even if the time is up, for otherwise a person can do nothing.
    """
    now = time.monotonic()
    header = repair_header(data, now + max(0.0, deadline - now) / 4)
    if header.frame is None:
        return RepairResult(Outcome.FAILED, data, (), header.unsolved, 0, 0), None
    scan = _scan_at(data, header.frame, header.start)
    if scan.frame.too_large:
        size = scan.frame.width, scan.frame.height
        raise NeedFixError(messages.too_many_pixels(*size, MAX_PIXELS))
    check = _until(deadline, stopped)
    if not scan.clean:
        return _finished(data, header, scan, check), None
    try:
        reading = _until(math.inf, stopped) if read_anyway else check
        clean, view = scan.read(data, reading)
    except _TimeUpError:  # not even enough time to read everything once
        return _finished(data, header, scan, check, in_time=False), None
    damaged = bool(header.edits) or not scan.has_end
    done = _ScanSearch(view, jobs, check, damaged, clean.bare_in_data()).run()
    puzzle = JpegPuzzle(data, header, scan, clean, view, done.deletions, done.doubts)
    return _finished(data, header, scan, check, clean, done, done.in_time), puzzle


def repaired_so_far(puzzle: JpegPuzzle, deletions: Deletions) -> RepairResult:
    """The result with other deletions in the scan, without any search."""
    done = ScanRepair(deletions, puzzle.view(deletions), True, ())
    return _finished(puzzle.data, puzzle.header, puzzle.scan, go_on, puzzle.clean, done)


def _edits(
    data: bytes, header: HeaderFix, scan: _Scan, clean: Unstuffed | None, deletions: Deletions
) -> list[Edit]:
    """All edits in the file, in order."""
    edits = [*header.edits]
    if clean and (deletions or clean.bare):
        raw = data[scan.start : scan.end]
        edits += _moved(_scan_edits(raw, clean, deletions), scan.start)
    if not scan.has_end:
        # A single FF at the end belongs to the marker that is lost.
        cut = data.endswith(END[:1], scan.start, scan.end)
        edits.append(Edit.insert(scan.end, END[cut:], "eoi", Evidence.CERTAIN))
    behind = scan.end + (len(END) if scan.has_end else 0)
    if behind < len(data):
        edits.append(Edit.delete(behind, len(data) - behind, "trailing", Evidence.CERTAIN))
    return sorted(edits, key=lambda edit: (edit.offset, edit.length))


def _finished(
    data: bytes,
    header: HeaderFix,
    scan: _Scan,
    check: Check,
    clean: Unstuffed | None = None,
    done: ScanRepair | None = None,
    in_time: bool = True,
) -> RepairResult:
    """Judge the result and tell what is left."""
    unsolved = [*header.unsolved]
    # What cannot be read block by block can only be known to be incomplete.
    doubtful = not scan.clean and not scan.has_end
    if clean and done:
        left = _unsolved(done, clean, scan.start, scan.end)
        damaged = header.edits or not scan.has_end or clean.bare or done.deletions
        doubtful = bool(left and damaged)
        unsolved += left
    elif scan.clean:
        unsolved.append(Region("scan", scan.start, scan.end - scan.start, False, None))
    edits = _edits(data, header, scan, clean, done.deletions if done else ())
    repaired = apply_edits(data, edits)
    try:
        outcome = rate(repaired, check)
    except _TimeUpError:  # the search has already read the result
        outcome = Outcome.OPENS if not done or done.view.healthy else Outcome.PARTIAL
    if outcome is Outcome.OPENS and (doubtful or not in_time):
        outcome = Outcome.PARTIAL
    return RepairResult(outcome, repaired, tuple(edits), tuple(unsolved), 0, 0, scan.clean, in_time)


def _unsolved(done: ScanRepair, clean: Unstuffed, start: int, end: int) -> list[Region]:
    """The places that cannot be read after the repair either."""
    places = {done.view.positions[index] // 8 for index in done.view.impossible}
    places |= {offset for offset, _ in done.doubts}
    seen = {with_removed(place, done.deletions) for place in places}
    seen |= {place for place in clean.bare_in_data() if not _is_near(place, done.deletions)}
    offsets = [clean.place(place) for place in sorted(seen)]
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
