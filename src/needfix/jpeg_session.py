"""The repair of a JPEG file that a person and the engine do together.

Behind junk the picture goes on, but it has moved and its colours are off. So every place can
be repaired without the others, and the person tells where the picture goes wrong. There is
no checksum: after its first try the engine deletes nothing on its own, and the person has
the last word about whether the picture is right.
"""

import io
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import zip_longest

from needfix import messages
from needfix.deletions import Deletions, place_after, with_removed
from needfix.edits import EditKind
from needfix.formats.base import Outcome, RepairResult
from needfix.formats.jpeg import read_frame, segments
from needfix.formats.jpeg_painting import paint
from needfix.formats.jpeg_repair import JpegPuzzle, repair_with_puzzle, repaired_so_far
from needfix.formats.jpeg_scan import Overview
from needfix.formats.jpeg_search import (
    LENGTHS,
    Choice,
    LazyJudge,
    Spot,
    around,
    spot_at,
    spots,
    usual_differences,
)
from needfix.session import (
    DEFAULT_BUDGET,
    MAX_CHOICES,
    BadActionError,
    By,
    Cut,
    Phase,
    Session,
    StaleError,
    State,
    View,
    Zoom,
)
from needfix.workers import DEFAULT_JOBS, Check, Team

_SAVE_SECONDS = 2.0
_ALARMS = 8
"""So many places are looked at before the engine asks about the clearest one."""
_CLEAR_GAIN = 800.0
"""A choice stands out if the picture fits so much better with it."""
_SAME_PLACE = 100  # bytes
_NEAR = 200  # bytes
_HERE = 2
"""So many of the searches are just where the person has pointed."""
_ZOOM = 320, 128
"""The least size of what a choice shows, in pixels."""
_ZOOM_UNITS = 24, 8

type _Task = tuple[Spot, range]


@dataclass(frozen=True, slots=True, kw_only=True)
class _State(State):
    """All deletions are counted in the scan without its stuffing."""

    result: RepairResult | None = None
    """What the engine has made of the file, or None if it has not tried yet."""
    puzzle: JpegPuzzle | None = None
    deletions: Deletions = ()
    owners: tuple[By, ...] = ()
    """Who found each deletion."""
    unit: int | None = None
    """Where the picture goes wrong, according to the person or to the engine."""
    pointed: bool = False
    """Whether the person has said so."""
    choices: tuple[Choice, ...] = ()
    """They are counted in the scan without the deletions."""
    dismissed: tuple[int, ...] = ()
    """Bytes the engine has asked about, although the picture goes wrong somewhere else."""


def _choices_for(judge: LazyJudge, task: _Task) -> list[Choice]:
    return judge.judge.choices(*task)


class JpegSession(Session[_State]):
    """The repair of one JPEG file."""

    kind = "JPEG"

    def __init__(
        self, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
    ) -> None:
        super().__init__(data, budget, jobs)
        self._painting = threading.Lock()
        self._team: Team[LazyJudge, _Task, list[Choice]] | None = None
        self._latest: tuple[Deletions, Overview] | None = None
        """The scan with the deletions that were asked for last."""

    def _first_state(self) -> _State:
        return _State()

    def _overview(self, puzzle: JpegPuzzle, deletions: Deletions) -> Overview:
        latest = self._latest
        if latest is None or latest[0] != deletions:
            latest = self._latest = deletions, puzzle.view(deletions)
        return latest[1]

    # What the person can do.

    def _with_cut(self, state: _State, offset: int, length: int) -> _State:
        puzzle = state.puzzle
        if puzzle is None:
            raise BadActionError(messages.NOTHING_TO_CUT)
        chosen = (self._piece(state.deletions, choice) for choice in state.choices)
        piece = next((p for p in chosen if puzzle.in_file(*p) == (offset, length)), None)
        piece = piece or puzzle.in_scan(offset, length)
        deletions = puzzle.joined(state.deletions, *piece) if piece else None
        if deletions is None:
            raise BadActionError(messages.OUTSIDE_OF_THE_SCAN)
        if deletions == state.deletions:
            raise BadActionError(messages.ALREADY_CUT)
        known = dict(zip(state.deletions, state.owners, strict=True))
        owners = tuple(known.get(deletion, By.PERSON) for deletion in deletions)
        return self._again(replace(state, deletions=deletions, owners=owners))

    def _looking_at(self, state: _State, row: int, column: int | None) -> _State:
        puzzle = state.puzzle
        if puzzle is None:
            raise BadActionError(messages.CANNOT_GUESS)
        frame = puzzle.scan.frame
        column = frame.width // 2 if column is None else column
        if not (0 <= row < frame.height and 0 <= column < frame.width):
            raise BadActionError(messages.OUTSIDE_OF_THE_PICTURE)
        wide, high = frame.unit
        dismissed = state.dismissed
        if state.phase is Phase.ASKING and state.unit is not None and not state.pointed:
            dismissed = (*dismissed, self._byte_of(state, puzzle, state.unit))
        unit = row // high * frame.across + column // wide
        state = replace(self._again(state), dismissed=dismissed)
        return replace(state, unit=unit, pointed=True)

    def _without_cut(self, state: _State, cut: Cut) -> _State:
        assert state.puzzle is not None
        in_file = state.puzzle.in_file
        kept = [
            (deletion, owner)
            for deletion, owner in zip(state.deletions, state.owners, strict=True)
            if in_file(*deletion) != (cut.offset, cut.length)
        ]
        deletions, owners = tuple(d for d, _ in kept), tuple(owner for _, owner in kept)
        return self._again(replace(state, deletions=deletions, owners=owners))

    @staticmethod
    def _again(state: _State) -> _State:
        return replace(state, phase=Phase.WORKING, error=None, unit=None, pointed=False, choices=())

    # What the person sees.

    @staticmethod
    def _piece(deletions: Deletions, choice: Choice) -> tuple[int, int]:
        """A choice, counted in the scan with nothing deleted."""
        first = with_removed(choice.offset, deletions)
        last = with_removed(choice.offset + choice.length - 1, deletions)
        return first, last + 1 - first

    def _byte_of(self, state: _State, puzzle: JpegPuzzle, unit: int) -> int:
        """Where a unit of the picture begins in the scan with nothing deleted."""
        view = self._overview(puzzle, state.deletions)
        if not view.positions:
            return 0
        index = min(unit * view.layout.kinds, len(view.positions) - 1)
        return with_removed(view.positions[index] >> 3, state.deletions)

    def _describe(self, state: _State, version: int, undoable: bool) -> View:
        puzzle, result = state.puzzle, state.result
        view = View(
            version=version,
            phase=state.phase,
            size=self._size(state),
            cuts=tuple(self._finished_cuts(state)),
            choices=(),
            unsure=False,
            broken_row=None,
            broken_at=None,
            surplus=0,
            outcome=result.outcome if result else Outcome.FAILED,
            checks=(0, 0),
            place=None,
            can_undo=undoable,
            can_guess=False,
            error=state.error,
        )
        if puzzle is None:
            return view
        frame, seen = puzzle.scan.frame, self._overview(puzzle, state.deletions)
        wide, high = frame.unit
        cuts = [*view.cuts]
        for deletion, owner in zip(state.deletions, state.owners, strict=True):
            unit = _unit_at(seen, place_after(deletion[0], state.deletions))
            row = min(frame.height - 1, unit // frame.across * high)
            cuts.append(Cut(*puzzle.in_file(*deletion), owner, False, row))
        if state.unit is not None:
            row, column = state.unit // frame.across * high, state.unit % frame.across * wide
            last = len(puzzle.clean.data) - 1
            byte = min(self._byte_of(state, puzzle, state.unit), last)
            # An empty scan has no bytes at all.
            at = puzzle.in_file(byte, 1)[0] if last >= 0 else puzzle.region.offset
            view = replace(
                view,
                broken_row=row,
                broken_column=column,
                broken_at=at,
                zoom=self._zoom(row, column, (frame.width, frame.height), frame.unit),
            )
        pieces = [self._piece(state.deletions, choice) for choice in state.choices]
        return replace(
            view,
            cuts=tuple(sorted(cuts, key=lambda cut: cut.offset)),
            choices=tuple(Cut(*puzzle.in_file(*piece), By.ENGINE) for piece in pieces),
            unsure=bool(state.choices) and state.choices[0].gain < _CLEAR_GAIN,
            outcome=Outcome.OPENS if puzzle.fits(state.deletions, seen) else Outcome.PARTIAL,
            place=(puzzle.region.offset, puzzle.region.length),
            can_guess=True,
            unit=frame.unit,
            units_over=round(seen.surplus, 2),
        )

    @staticmethod
    def _size(state: _State) -> tuple[int, int] | None:
        frame = state.puzzle.scan.frame if state.puzzle else None
        if frame is None and state.result and state.result.outcome is not Outcome.FAILED:
            frame = read_frame(segments(state.result.data)[0])
        return (frame.width, frame.height) if frame else None

    @staticmethod
    def _finished_cuts(state: _State) -> list[Cut]:
        """What was deleted outside of the scan."""
        scan = state.puzzle.region if state.puzzle else None
        return [
            Cut(edit.offset, edit.length, By.ENGINE, True)
            for edit in (state.result.edits if state.result else ())
            if edit.kind is EditKind.DELETE
            and not (scan and scan.offset <= edit.offset < scan.offset + scan.length)
        ]

    @staticmethod
    def _zoom(row: int, column: int, size: tuple[int, int], unit: tuple[int, int]) -> Zoom:
        """The part of the picture around a place, where the choices differ."""
        columns, rows = (
            min(whole, max(least, count * one))
            for whole, least, count, one in zip(size, _ZOOM, _ZOOM_UNITS, unit, strict=True)
        )
        left = max(0, min(column - columns // 2, size[0] - columns))
        top = max(0, min(row - rows // 3, size[1] - rows))
        return left, top, columns, rows

    def picture(
        self,
        extra: tuple[int, int] | None = None,
        top: int = 0,
        rows: int | None = None,
        width: int = 1600,
        left: int = 0,
        columns: int | None = None,
    ) -> bytes:
        with self._changed:
            state = self._state
        size, puzzle = self._size(state), state.puzzle
        if size is None or state.result is None:
            raise BadActionError(messages.NO_PICTURE)
        data = state.result.data
        if puzzle:
            deletions = state.deletions
            if extra:
                deletions = self._with_cut(state, *extra).deletions
            data = puzzle.file(deletions)
        right = size[0] if columns is None else left + max(1, columns)
        bottom = size[1] if rows is None else top + max(1, rows)
        with self._painting:  # one after the other, because each one takes much memory
            image = paint(data, (left, top, right, bottom), max(1, width))
        buffer = io.BytesIO()
        image.save(buffer, "PNG", compress_level=1)
        return buffer.getvalue()

    def output(self) -> RepairResult:
        with self._changed:
            state = self._state
        if state.result is None:  # nothing was examined yet
            return repair_with_puzzle(self.data, time.monotonic() + _SAVE_SECONDS)[0]
        if state.puzzle is None:
            return state.result
        return repaired_so_far(state.puzzle, state.deletions)

    # The thread.

    def _has_decided(self, before: _State, after: _State) -> bool:
        return False  # after its first try, the engine only asks

    def _failed(self, state: _State, error: str) -> _State:
        return replace(state, phase=Phase.STUCK, choices=(), error=error)

    def _end(self) -> None:
        if self._team:
            self._team.close()
            self._team = None

    def _think(self, state: _State, current: Callable[[], bool]) -> _State:
        if state.result is None:
            return self._examine(state, current)
        assert state.puzzle is not None
        view = self._overview(state.puzzle, state.deletions)

        def check() -> None:
            if not current():
                raise StaleError

        if state.unit is not None:
            tasks = around(view, state.unit, usual_differences(view))
            found = _in_turn(self._look(state, tasks, check))
        elif state.puzzle.fits(state.deletions, view):
            return replace(state, phase=Phase.CHECK, unit=self._doubtful_unit(state, view))
        else:
            tasks = self._alarms(state, view, check)
            answers = [some for some in self._look(state, tasks, check) if some]
            found = max(answers, key=lambda some: some[0].gain, default=[])
            if found:
                state = replace(state, unit=_unit_at(view, found[0].offset))
        choices = _distinct(found)
        phase = Phase.ASKING if choices else Phase.STUCK
        return replace(state, phase=phase, choices=tuple(choices[:MAX_CHOICES]))

    def _examine(self, state: _State, current: Callable[[], bool]) -> _State:
        """Let the engine try alone, as far as it gets."""
        deadline = time.monotonic() + self._budget
        result, puzzle = repair_with_puzzle(
            self.data, deadline, self._jobs, lambda: not current(), read_anyway=True
        )
        if not current():
            raise StaleError
        if puzzle is None:
            phase = Phase.OPENS if result.outcome is Outcome.OPENS else Phase.STUCK
            return replace(state, phase=phase, result=result)
        owners = (By.ENGINE,) * len(puzzle.deletions)
        return replace(
            state, result=result, puzzle=puzzle, deletions=puzzle.deletions, owners=owners
        )

    def _look(self, state: _State, tasks: Sequence[_Task], check: Check) -> list[list[Choice]]:
        """The choices for every task, unless the person decides something else."""
        assert state.puzzle is not None
        if self._team is None:
            judge = LazyJudge(state.puzzle.scan.frame)
            self._team = Team(_choices_for, judge, self._jobs)
        answers = sorted(self._team.map(tasks, check), key=lambda answer: answer[0])
        return [choices for _, choices in answers]

    @staticmethod
    def _alarms(state: _State, view: Overview, check: Check) -> list[_Task]:
        """Where a rule of the format is broken, and the clearest other places.

        A person may pass over a place that only looks wrong, but not over a broken rule.
        """
        assert state.puzzle is not None
        bare = state.puzzle.bare_left(state.deletions)[:_ALARMS]
        scales = usual_differences(view) if bare else None
        here = (spot_at(view, place_after(p, state.deletions), scales) for p in bare if scales)
        places = [spot for spot in here if spot]
        if view.healthy:
            return [(spot, LENGTHS) for spot in places]
        old = [place_after(place, state.deletions) for place in state.dismissed]
        for spot in spots(view, check=check):
            first, last = (spot.offset + edge for edge in spot.window)
            if len(places) < _ALARMS and not any(first - _NEAR < o < last + _NEAR for o in old):
                places.append(spot)
        return [(spot, LENGTHS) for spot in places]

    @staticmethod
    def _doubtful_unit(state: _State, view: Overview) -> int | None:
        """A place that looks wrong to the engine although the number of units is right."""
        puzzle = state.puzzle
        if puzzle is None or not puzzle.doubts or state.deletions != puzzle.deletions:
            return None
        return _unit_at(view, puzzle.doubts[0][0])


def _unit_at(view: Overview, place: int) -> int:
    """The unit whose data is at a byte of the scan."""
    unit = max(0, bisect_right(view.positions, 8 * place) - 1) // view.layout.kinds
    return min(unit, view.layout.units - 1)


def _in_turn(answers: Sequence[Sequence[Choice]]) -> list[Choice]:
    """The best choice of every search, then the second one of every search, and so on.

    The gains of different searches cannot be compared. Where the person has pointed, any
    choice may be right, but somewhere else it has to make the picture better.
    """
    useful = [
        [choice for choice in choices if number < _HERE or choice.gain > 0]
        for number, choices in enumerate(answers)
    ]
    ranks = zip_longest(*useful)
    return [choice for same_rank in ranks for choice in same_rank if choice]


def _distinct(choices: Iterable[Choice]) -> list[Choice]:
    """Without those that lead to the same picture as one before them."""
    chosen: list[Choice] = []
    for choice in choices:
        for other in chosen:
            near = abs(choice.offset - other.offset) <= _SAME_PLACE
            if near and (choice.shift, choice.change) == (other.shift, other.change):
                break
        else:
            chosen.append(choice)
    return chosen
