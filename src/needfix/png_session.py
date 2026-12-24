"""The repair of a PNG file that a person and the engine do together.

The engine first repairs what it can prove. In a chunk that it cannot solve, it looks for
one piece of junk after the other. It deletes what is clear and asks otherwise. In the end,
the checksum of the chunk decides.
"""

import io
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from needfix import messages
from needfix.deletions import Deletions, joined, remove, with_removed
from needfix.edits import Edit, EditKind, Evidence
from needfix.formats.base import Outcome, RepairResult
from needfix.formats.png import analyze
from needfix.formats.png_many import TWIN_REACH, TWO_PIECES, ManyPieces, Task
from needfix.formats.png_repair import Puzzle, repair_with_puzzle, repaired_so_far
from needfix.formats.png_search import LENGTHS
from needfix.formats.png_stream import Header, StreamCheck
from needfix.painting import paint
from needfix.search import Step
from needfix.session import (
    COMPLETE,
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
    pairs,
)
from needfix.workers import DEFAULT_JOBS, MAX_JOBS, Team

_CLEAR_GAIN, _CLEAR_LEAD = 100.0, 4.0
"""The engine decides alone if the best guess gains so much, and so much more than others."""
_LOOK_BACK, _LOOK_AHEAD = 400, 200
"""How many bytes around the row that a person points at are searched."""
_LONGEST_LOOK = 3000
"""A row of a wide picture can be longer than what can be searched in a few seconds."""
_FIRST_WINDOWS, _MORE_WINDOWS = 2, 4
_TASK_SECONDS = 20.0
_SAVE_SECONDS = 2.0
_STREAM_STEP = 4096


@dataclass(frozen=True, slots=True, kw_only=True)
class _State(State):
    """What was decided so far. Never changes, so that undo only has to go back."""

    fixed: tuple[Cut, ...] = ()
    """The cuts in the finished chunks."""
    result: RepairResult | None = None
    """What the engine made of the file without them, or None if it has not tried yet."""
    puzzle: Puzzle | None = None
    base: int = 0
    """Where the content of the damaged chunk begins in the file."""
    task: Task = Task()
    owners: tuple[By, ...] = ()
    """Who found each deletion of the task."""
    choices: tuple[Task, ...] = ()
    late: tuple[Task, ...] = ()
    """What can be calculated while the person thinks."""
    row: int | None = None
    """Where the picture breaks according to the person."""
    place: int | None = None
    """Where in the chunk the picture breaks according to the engine."""
    clear: bool = True
    """Whether the engine may decide clear cases."""


# --- processes ---------------------------------------------------------------


def _work(problem: ManyPieces, task: Task) -> Step[Task, Deletions]:
    problem.deadline = time.monotonic() + _TASK_SECONDS
    return problem.work(task)


class _Helpers:
    """Processes that know one damaged chunk."""

    def __init__(self, problem: ManyPieces, jobs: int) -> None:
        self.problem = problem
        problem.parts = min(jobs, MAX_JOBS)
        self._team = Team(_work, problem, jobs)

    def work(
        self, tasks: Sequence[Task], current: Callable[[], bool]
    ) -> Iterator[Step[Task, Deletions]]:
        """Do all tasks, in any order, unless the person decides something else."""

        def check() -> None:
            if not current():
                raise StaleError

        for _, step in self._team.map(tasks, check):
            yield step

    def close(self) -> None:
        self._team.close()


# --- places ------------------------------------------------------------------


type _Solution = frozenset[tuple[int, int]]
"""All deletions in one chunk, counted in the damaged file."""


def _new_piece(before: Deletions, after: Deletions) -> tuple[int, int]:
    return next((piece for piece in after if piece not in before), after[-1])


def _rows_in_file(data: bytes, header: Header, places: Sequence[int]) -> list[int]:
    """The picture row that belongs to each of the ascending places in a repaired file."""
    structure = analyze(data)
    stream, rows, done = StreamCheck(header), [], 0
    parts = [r for r in structure.regions if r.label.startswith("IDAT")]
    content = b"".join(data[r.offset + 8 : r.offset + r.length - 4] for r in parts)
    for place in places:
        known = 0
        for part in parts:
            known += min(part.length - 12, max(0, place - part.offset - 8))
        while done < known and stream.feed(content[done : min(known, done + _STREAM_STEP)]):
            done = min(known, done + _STREAM_STEP)
        rows.append(min(stream.size, header.total - 1) // header.passes[0][1])
    return rows


# --- the session -------------------------------------------------------------


class PngSession(Session[_State]):
    """The repair of one PNG file."""

    kind = "PNG"

    def __init__(
        self, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
    ) -> None:
        super().__init__(data, budget, jobs)
        self._painting = threading.Lock()
        self._rejected: frozenset[_Solution] = frozenset()
        """Solutions that the checksum of a chunk allows and the person has taken back."""
        self._helpers: _Helpers | None = None

    def _first_state(self) -> _State:
        return _State()

    # What the person can do.

    def _with_cut(self, state: _State, offset: int, length: int) -> _State:
        if state.puzzle is None:
            raise BadActionError(messages.NOTHING_TO_CUT)
        start, size = offset - state.base, len(state.puzzle.problem.body)
        if length < 1 or start < 0 or start + length > size:
            raise BadActionError(messages.OUTSIDE_OF_THE_CHUNK)
        for choice in state.choices:
            if _new_piece(state.task.deletions, choice.deletions) == (start, length):
                return self._accepted(state, choice)
        deletions = joined(state.task.deletions, start, length)
        if deletions == state.task.deletions:
            raise BadActionError(messages.ALREADY_CUT)
        known = dict(zip(state.task.deletions, state.task.twins, strict=True))
        twins = tuple(known.get(piece, (piece[0],)) for piece in deletions)
        return self._accepted(state, Task(deletions, twins, state.task.points))

    def _looking_at(self, state: _State, row: int, column: int | None) -> _State:
        problem = state.puzzle.problem if state.puzzle else None
        if problem is None or problem.layout is None:
            raise BadActionError(messages.CANNOT_GUESS)
        if not 0 <= row < problem.header.height:
            raise BadActionError(messages.OUTSIDE_OF_THE_PICTURE)
        return self._again(state, row=row)

    def _without_cut(self, state: _State, cut: Cut) -> _State:
        piece = cut.offset - state.base, cut.length
        task = state.task
        kept = [i for i, deletion in enumerate(task.deletions) if deletion != piece]
        deletions = tuple(task.deletions[i] for i in kept)
        twins = tuple(task.twins[i] for i in kept)
        state = replace(state, owners=tuple(state.owners[i] for i in kept))
        return self._again(replace(state, task=Task(deletions, twins, task.points)))

    def _restored(self, state: _State) -> _State:
        """A chunk that was finished before is open again, and the engine does not finish it
        in the same way."""
        if self._state.phase in COMPLETE:
            state = replace(state, late=())
        elif solution := frozenset(pairs(self._state.fixed)) - {*pairs(state.fixed)}:
            self._rejected |= {solution}
        return replace(state, clear=False) if state.phase is Phase.WORKING else state

    # What the person sees.

    def _describe(self, state: _State, version: int, undoable: bool) -> View:
        result, puzzle = state.result, state.puzzle
        header = puzzle.problem.header if puzzle else self._header(result)
        cuts = self._finished_cuts(state, header)
        surplus = sum(cut.length for cut in cuts)
        place = broken = broken_at = None
        gain = state.choices[0].points - state.task.points if state.choices else 0.0
        choices: tuple[Cut, ...] = ()
        if puzzle:
            problem, task = puzzle.problem, state.task
            surplus += problem.surplus
            place = state.base, len(problem.body)
            offsets = [offset for offset, _ in task.deletions]
            rows: Sequence[int | None] = [None] * len(offsets)
            broken, spot = state.row, state.place
            if broken is not None:
                spot = problem.offset_of_row(task.deletions, broken)
            if not problem.header.interlaced:
                rows = problem.rows_at(task.deletions, offsets)
                if broken is None and spot is not None:
                    broken = problem.rows_at(task.deletions, [spot])[0]
            if spot is not None:
                broken_at = state.base + min(spot, len(problem.body) - 1)
            current = zip(task.deletions, state.owners, rows, strict=True)
            cuts += [
                Cut(state.base + offset, length, by, False, row)
                for (offset, length), by, row in current
            ]
            pieces = (_new_piece(task.deletions, choice.deletions) for choice in state.choices)
            choices = tuple(Cut(state.base + o, length, By.ENGINE) for o, length in pieces)
        return View(
            version,
            state.phase,
            (header.width, header.height) if header else None,
            tuple(sorted(cuts, key=lambda cut: cut.offset)),
            choices,
            bool(choices) and gain < _CLEAR_GAIN,
            broken,
            broken_at,
            surplus,
            result.outcome if result else Outcome.FAILED,
            (result.checks_passed, result.checks_total) if result else (0, 0),
            place,
            undoable,
            bool(puzzle and puzzle.problem.layout),
            state.error,
        )

    def picture(
        self,
        extra: tuple[int, int] | None = None,
        top: int = 0,
        rows: int | None = None,
        width: int = 1600,
        left: int = 0,
        columns: int | None = None,
    ) -> bytes:
        """Only whole rows, because a PNG picture breaks from one row on.

        The extra bytes, counted in the damaged file, are left out too. Rows that cannot
        be unpacked are transparent.
        """
        with self._changed:
            state = self._state
        puzzle, result = state.puzzle, state.result
        header = puzzle.problem.header if puzzle else self._header(result)
        if header is None or result is None:
            raise BadActionError(messages.NO_PICTURE)
        content, others = self._content(result.data)
        if puzzle:
            deletions = state.task.deletions
            if extra:
                start, size = extra[0] - state.base, len(puzzle.problem.body)
                if extra[1] < 1 or start < 0 or start + extra[1] > size:
                    raise BadActionError(messages.OUTSIDE_OF_THE_CHUNK)
                deletions = joined(deletions, start, extra[1])
            body = remove(puzzle.problem.body, deletions)
            content = puzzle.problem.front + body + puzzle.behind
        top = max(0, min(top, header.height - 1))
        bottom = header.height if rows is None else min(header.height, top + max(1, rows))
        with self._painting:  # one after the other, because each one takes much memory
            image = paint(header, others, content, top, bottom, max(1, width))
        buffer = io.BytesIO()
        image.save(buffer, "PNG", compress_level=1)
        return buffer.getvalue()

    def output(self) -> RepairResult:
        """The file as it is now. Its edits count from the file without the cuts."""
        with self._changed:
            state = self._state
        data = remove(self.data, pairs(state.fixed))
        if state.result is None:  # the rest was not examined yet
            return repair_with_puzzle(data, time.monotonic() + _SAVE_SECONDS)[0]
        if state.puzzle is None:
            return state.result
        return repaired_so_far(data, state.result, state.puzzle, state.task.deletions)

    @staticmethod
    def _content(data: bytes) -> tuple[bytes, bytes]:
        """The picture data of a file, and the chunks that change its colours."""
        packed, others = [], []
        for region in analyze(data).regions:
            raw = data[region.offset : region.offset + region.length]
            if region.label.startswith("IDAT"):
                packed.append(raw[8:-4])
            elif region.label in ("PLTE", "tRNS") and region.healthy:
                others.append(raw)
        return b"".join(packed), b"".join(others)

    @staticmethod
    def _header(result: RepairResult | None) -> Header | None:
        if result is None:
            return None
        regions = analyze(result.data).regions
        found = next((r for r in regions if r.label == "IHDR"), None)
        return Header.parse(result.data[found.offset + 8 : found.offset + 21]) if found else None

    def _finished_cuts(self, state: _State, header: Header | None) -> list[Cut]:
        """What was deleted outside of the chunk that is being worked on."""
        fixed, result = state.fixed, state.result
        edits: list[Edit] = []
        if result:
            edits = [e for e in result.edits if e.kind is EditKind.DELETE]
        if state.puzzle:
            # In front of the chunk everything is decided, because the picture that is to be
            # seen depends on it. Behind it, only what is certain.
            region, unsolved = state.puzzle.region, result.unsolved if result else ()
            edits = [
                e
                for e in edits
                if (e.offset < region.offset or e.evidence is Evidence.CERTAIN)
                and not any(r.offset <= e.offset < r.offset + r.length for r in (region, *unsolved))
            ]
        gone_before = pairs(fixed)
        cuts = [replace(cut, final=True) for cut in fixed]
        cuts += [Cut(with_removed(e.offset, gone_before), e.length, By.ENGINE, True) for e in edits]
        cuts.sort(key=lambda cut: cut.offset)
        if result is None or header is None or header.interlaced:
            return cuts
        places, gone = [], 0
        for cut in cuts:
            places.append(cut.offset - gone)
            gone += cut.length
        rows = _rows_in_file(result.data, header, places)
        return [replace(cut, row=row) for cut, row in zip(cuts, rows, strict=True)]

    # Changes. The lock must be held.
    @staticmethod
    def _again(state: _State, row: int | None = None) -> _State:
        """Search again, but leave the decision to the person."""
        return replace(
            state,
            phase=Phase.WORKING,
            choices=(),
            late=(),
            row=row,
            place=None,
            clear=False,
            error=None,
        )

    def _accepted(self, state: _State, task: Task) -> _State:
        """The person has chosen these deletions."""
        offset, length = _new_piece(state.task.deletions, task.deletions)
        # Whoever makes a cut agrees with the solutions that contain it.
        self._rejected = frozenset(
            solution
            for solution in self._rejected
            if not any(
                size == length and abs(place - state.base - offset) < TWIN_REACH
                for place, size in solution
            )
        )
        known = dict(zip(state.task.deletions, state.owners, strict=True))
        owners = tuple(known.get(piece, By.PERSON) for piece in task.deletions)
        return replace(self._again(state), task=task, owners=owners, clear=True)

    # The thread.

    def _has_work(self, state: _State) -> bool:
        return state.phase is Phase.WORKING or bool(state.late)

    def _is_the_same_to_see(self, before: _State, after: _State) -> bool:
        return before.phase is not Phase.WORKING and after.phase is before.phase

    def _has_decided(self, before: _State, after: _State) -> bool:
        return after.task.deletions != before.task.deletions or after.fixed != before.fixed

    def _failed(self, state: _State, error: str) -> _State:
        return replace(state, phase=Phase.STUCK, late=(), error=error)

    def _end(self) -> None:
        self._forget_helpers()

    def _think(self, state: _State, current: Callable[[], bool]) -> _State:
        if state.result is None:
            return self._examine(state, current)
        assert state.puzzle is not None
        helpers = self._helpers_for(state.puzzle.problem)
        if state.phase is not Phase.WORKING:
            first, *rest = state.late
            step = next(helpers.work([first], current))
            return self._finished(state, step.results) or replace(state, late=tuple(rest))
        if state.row is not None:
            return self._asking(state, self._search_row(state, helpers, current))
        step = next(helpers.work([state.task], current))
        solved = self._finished(state, step.results)
        if solved:
            return solved
        rough = [task for _, task in step.tasks if task.redo is not None]
        for step_of_one in helpers.work(rough, current):
            if solved := self._finished(state, step_of_one.results):
                return solved
        # Looking for the last two while the person thinks is in vain if more are left.
        few = helpers.problem.surplus - sum(n for _, n in state.task.deletions) <= TWO_PIECES
        late = tuple(task for _, task in step.tasks if task.only_finish and few)
        windows: dict[tuple[object, range], list[Task]] = {}
        for _, task in sorted(step.tasks, key=lambda item: item[0]):
            if task.window:
                windows.setdefault((task.window, task.lengths), []).append(task)
        groups = list(windows.values())
        if groups and groups[0][0].window:
            state = replace(state, place=self._place(state, groups[0][0].window))
        else:
            end = helpers.problem.end_of_unpacking(state.task.deletions)
            state = replace(state, place=end)
        guesses: list[Task] = []
        for first_group, last_group in ((0, _FIRST_WINDOWS), (_FIRST_WINDOWS, _MORE_WINDOWS)):
            tasks = [task for group in groups[first_group:last_group] for task in group]
            guesses += self._guess(tasks, helpers, current)
            choices = self._choices(state, guesses)
            if choices and choices[0].points - state.task.points >= _CLEAR_GAIN:
                break
        return self._asking(replace(state, late=late), choices)

    @staticmethod
    def _place(state: _State, window: tuple[int, int]) -> int:
        """The alarm that led to the window, counted from the start of the chunk."""
        return with_removed(max(window[0], window[1] - 150), state.task.deletions)

    def _helpers_for(self, problem: ManyPieces) -> _Helpers:
        if self._helpers is None or self._helpers.problem is not problem:
            self._forget_helpers()
            self._helpers = _Helpers(problem, self._jobs)
        return self._helpers

    def _forget_helpers(self) -> None:
        if self._helpers:
            self._helpers.close()
            self._helpers = None

    def _examine(self, state: _State, current: Callable[[], bool]) -> _State:
        """Let the engine try alone, as far as it gets."""
        self._forget_helpers()  # they only know the last chunk
        fixed = pairs(state.fixed)
        deadline = time.monotonic() + self._budget
        result, puzzle = repair_with_puzzle(
            remove(self.data, fixed), deadline, self._jobs, lambda: not current()
        )
        if not current():
            raise StaleError
        if result.outcome is Outcome.VERIFIED:
            return _State(phase=Phase.SOLVED, fixed=state.fixed, result=result)
        if puzzle is None:
            phase = Phase.OPENS if result.outcome is Outcome.OPENS else Phase.STUCK
            return _State(phase=phase, fixed=state.fixed, result=result)
        base = with_removed(puzzle.offset, fixed)
        return _State(fixed=state.fixed, result=result, puzzle=puzzle, base=base)

    def _finished(self, state: _State, results: Sequence[Deletions]) -> _State | None:
        """Go on with the rest of the file if the checksum of the chunk is right."""
        solution = next(
            (
                result
                for result in results
                if frozenset((state.base + o, n) for o, n in result) not in self._rejected
            ),
            None,
        )
        if solution is None:
            return None
        task = state.task
        known = [
            (length, twins, by)
            for (_, length), twins, by in zip(task.deletions, task.twins, state.owners, strict=True)
        ]

        def owner(offset: int, length: int) -> By:
            for size, twins, by in known:
                if size == length and offset in twins:
                    return by
            return By.CHECKSUM

        cuts = [Cut(state.base + o, length, owner(o, length)) for o, length in solution]
        fixed = sorted((*state.fixed, *cuts), key=lambda cut: cut.offset)
        return _State(fixed=tuple(fixed))

    def _guess(
        self, tasks: Sequence[Task], helpers: _Helpers, current: Callable[[], bool]
    ) -> list[Task]:
        return [
            task
            for step in helpers.work(tasks, current)
            for _, task in step.tasks
            if not task.only_finish
        ]

    def _search_row(
        self, state: _State, helpers: _Helpers, current: Callable[[], bool]
    ) -> list[Task]:
        assert state.row is not None
        problem, task = helpers.problem, state.task
        size = len(problem.body) - sum(length for _, length in task.deletions)
        first, last = (
            place - sum(length for offset, length in task.deletions if offset < place)
            for row in (state.row, state.row + 1)
            for place in [problem.offset_of_row(task.deletions, row)]
        )
        low = max(0, min(first, size) - _LOOK_BACK)
        window = low, min(size, last + _LOOK_AHEAD, low + _LONGEST_LOOK)
        tasks = [
            Task(task.deletions, task.twins, task.points, window, lengths, part=part)
            for lengths in LENGTHS
            for part in problem.split(window)
        ]
        return self._choices(state, self._guess(tasks, helpers, current))

    @staticmethod
    def _choices(state: _State, guesses: Iterable[Task]) -> list[Task]:
        """The best guesses, with the ones that look the same joined to one."""
        before = state.task.deletions
        chosen: list[tuple[tuple[int, int], Task]] = []
        for guess in sorted(guesses, key=lambda task: (-task.points, task.deletions)):
            offset, length = _new_piece(before, guess.deletions)
            for index, ((other, size), task) in enumerate(chosen):
                if size == length and abs(other - offset) < TWIN_REACH:
                    if len(task.deletions) == len(guess.deletions):
                        pairs = zip(task.twins, guess.twins, strict=True)
                        twins = tuple(tuple(dict.fromkeys(a + b)) for a, b in pairs)
                        chosen[index] = (other, size), replace(task, twins=twins)
                    break
            else:
                if len(chosen) < MAX_CHOICES:
                    chosen.append(((offset, length), guess))
        return [task for _, task in chosen]

    @staticmethod
    def _asking(state: _State, choices: list[Task]) -> _State:
        """Take the best guess if it is clear, and ask otherwise."""
        if not choices:
            return replace(state, phase=Phase.STUCK, choices=())
        gains = [choice.points - state.task.points for choice in choices[:2]]
        lead = gains[1] if len(gains) > 1 else 0.0
        if state.clear and gains[0] >= max(_CLEAR_GAIN, _CLEAR_LEAD * lead):
            known = dict(zip(state.task.deletions, state.owners, strict=True))
            owners = tuple(known.get(piece, By.ENGINE) for piece in choices[0].deletions)
            return replace(state, task=choices[0], owners=owners, late=(), place=None)
        return replace(state, phase=Phase.ASKING, choices=tuple(choices))
