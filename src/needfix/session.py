"""A repair that a person and the engine do together.

The engine first repairs what it can prove. In a chunk that it cannot solve, it looks for
one piece of junk after the other. It deletes what is clear and asks otherwise. All of
this happens in a thread, so that the person can look around, decide or take back at any
time. A decision always belongs to a version of the view, and the result of a search is
dropped when the person has decided something else in the meantime.
"""

import io
import multiprocessing
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, replace
from enum import StrEnum

from needfix import messages
from needfix.crc import Deletions, remove
from needfix.edits import Edit, EditKind, Evidence
from needfix.files import NeedFixError
from needfix.formats.base import Outcome, RepairResult
from needfix.formats.png import analyze
from needfix.formats.png_many import TWIN_REACH, TWO_PIECES, ManyPieces, Task
from needfix.formats.png_repair import Puzzle, repair_with_puzzle, repaired_so_far
from needfix.formats.png_search import LENGTHS
from needfix.formats.png_stream import Header, StreamCheck
from needfix.identify import FileType
from needfix.painting import paint
from needfix.search import Step
from needfix.workers import CONTEXT, DEFAULT_JOBS, MAX_JOBS, ignore_interrupts

DEFAULT_BUDGET = 20.0
MAX_CHOICES = 12
_CLEAR_GAIN, _CLEAR_LEAD = 100.0, 4.0
"""The engine decides alone if the best guess gains so much, and so much more than others."""
_LOOK_BACK, _LOOK_AHEAD = 400, 200
"""How many bytes around the row that a person points at are searched."""
_LONGEST_LOOK = 3000
"""A row of a wide picture can be longer than what can be searched in a few seconds."""
_FIRST_WINDOWS, _MORE_WINDOWS = 2, 4
_TASK_SECONDS = 20.0
_SAVE_SECONDS = 2.0
_CHECK_INTERVAL = 0.2
_LONGEST_END = 5.0
"""How long to wait for a calculation that cannot be interrupted. Without its processes, the
thread ends together with the program."""
_STREAM_STEP = 4096


class StaleError(Exception):
    """The view has changed since the person decided."""


class BadActionError(NeedFixError):
    """This cannot be done now."""


class Phase(StrEnum):
    WORKING = "working"
    ASKING = "asking"
    STUCK = "stuck"
    OPENS = "opens"
    """The whole picture opens, but something else in the file cannot be proven."""
    SOLVED = "solved"


_COMPLETE = (Phase.OPENS, Phase.SOLVED)


class By(StrEnum):
    """Who found a piece of junk."""

    ENGINE = "engine"
    PERSON = "person"
    CHECKSUM = "checksum"


@dataclass(frozen=True, slots=True)
class Cut:
    """Deleted bytes, counted in the damaged file."""

    offset: int
    length: int
    by: By
    final: bool = False
    """Whether it lies in a part that is finished."""
    row: int | None = None
    """The picture row that it belongs to."""


@dataclass(frozen=True, slots=True)
class View:
    """Everything that is to be seen at one moment."""

    version: int
    phase: Phase
    size: tuple[int, int] | None
    """Width and height of the picture, if known."""
    cuts: tuple[Cut, ...]
    choices: tuple[Cut, ...]
    unsure: bool
    """Whether no choice stands out, for example because the last cut was wrong."""
    broken_row: int | None
    broken_at: int | None
    """The place in the file that belongs to this row."""
    surplus: int
    """How many bytes were too many at the beginning, as far as the file tells."""
    outcome: Outcome
    checks: tuple[int, int]
    place: tuple[int, int] | None
    """The part of the file where bytes can be deleted by hand."""
    can_undo: bool
    can_guess: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class _State:
    """What was decided so far. Never changes, so that undo only has to go back."""

    phase: Phase = Phase.WORKING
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
    error: str | None = None


# --- processes ---------------------------------------------------------------


_problem: ManyPieces


def _start(problem: ManyPieces) -> None:
    global _problem
    _problem = problem
    ignore_interrupts()


def _work(task: Task) -> Step[Task, Deletions]:
    _problem.deadline = time.monotonic() + _TASK_SECONDS
    return _problem.work(task)


class _Helpers:
    """Processes that know one damaged chunk."""

    def __init__(self, problem: ManyPieces, jobs: int) -> None:
        self.problem = problem
        problem.parts = min(jobs, MAX_JOBS)
        self._pool: ProcessPoolExecutor | None = None
        if jobs > 1:
            self._pool = ProcessPoolExecutor(problem.parts, CONTEXT, _start, (problem,))

    def work(
        self, tasks: Sequence[Task], current: Callable[[], bool]
    ) -> Iterator[Step[Task, Deletions]]:
        """Do all tasks, in any order, unless the person decides something else."""
        if self._pool is not None:
            try:
                yield from self._with_others(self._pool, tasks, current)
                return
            except BrokenProcessPool:  # perhaps too little memory, so go on alone
                self.close()
        for task in tasks:
            if not current():
                raise StaleError
            self.problem.deadline = time.monotonic() + _TASK_SECONDS
            yield self.problem.work(task)

    @staticmethod
    def _with_others(
        pool: ProcessPoolExecutor, tasks: Sequence[Task], current: Callable[[], bool]
    ) -> Iterator[Step[Task, Deletions]]:
        waiting = set()
        try:
            for task in tasks:
                if not current():
                    raise StaleError
                waiting.add(pool.submit(_work, task))
            while waiting:
                done, waiting = wait(waiting, _CHECK_INTERVAL, FIRST_COMPLETED)
                if not current():
                    raise StaleError
                for future in done:
                    yield future.result()
        finally:
            for future in waiting:
                future.cancel()

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


# --- places ------------------------------------------------------------------


type _Solution = frozenset[tuple[int, int]]
"""All deletions in one chunk, counted in the damaged file."""


def _pairs(cuts: Iterable[Cut]) -> Deletions:
    return tuple((cut.offset, cut.length) for cut in cuts)


def _with_removed(offset: int, deletions: Deletions) -> int:
    """Where a byte was before the deletions, which are in order."""
    for start, length in deletions:
        if start <= offset:
            offset += length
    return offset


def _new_piece(before: Deletions, after: Deletions) -> tuple[int, int]:
    return next((piece for piece in after if piece not in before), after[-1])


def _joined(deletions: Deletions, offset: int, length: int) -> Deletions:
    """The deletions with one more, all counted from the start of the same data."""
    result: list[tuple[int, int]] = []
    for start, size in sorted((*deletions, (offset, length))):
        if result and start <= sum(result[-1]):
            first = result[-1][0]
            result[-1] = first, max(sum(result[-1]), start + size) - first
        else:
            result.append((start, size))
    return tuple(result)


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


class Session:
    """The repair of one PNG file. Every method may be called from any thread."""

    def __init__(
        self, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
    ) -> None:
        self.data = data
        self._budget = budget
        self._jobs = jobs
        self._state = _State()
        self._history: list[_State] = []
        self._version = 1
        self._closed = False
        self._changed = threading.Condition()
        self._painting = threading.Lock()
        self._rejected: frozenset[_Solution] = frozenset()
        """Solutions that the checksum of a chunk allows and the person has taken back."""
        self._seen: View | None = None
        """The latest view, because it takes a while to unpack a large picture."""
        self._helpers: _Helpers | None = None
        self._thread = threading.Thread(target=self._run, name="needfix-session", daemon=True)
        self._others = set(multiprocessing.active_children())

    # What the person can do.

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        """Stop everything. No process stays behind."""
        with self._changed:
            self._closed = True
            self._version += 1
            self._changed.notify_all()
        self._stop_workers()
        if self._thread.is_alive():
            self._thread.join(_LONGEST_END)
            self._stop_workers()  # it may just have started new ones

    def _stop_workers(self) -> None:
        if self._helpers:
            self._helpers.close()
        workers = set(multiprocessing.active_children()) - self._others
        for worker in workers:
            worker.terminate()
        for worker in workers:
            worker.join()

    def wait(self, version: int, seconds: float) -> View:
        """The view as soon as it is newer than the version, or when the time is up."""
        with self._changed:
            self._changed.wait_for(lambda: self._version > version or self._closed, seconds)
        return self.view()

    def cut(self, version: int, offset: int, length: int) -> None:
        """Delete bytes, counted in the damaged file."""
        with self._changed:
            state = self._decided(version)
            if state.puzzle is None:
                raise BadActionError(messages.NOTHING_TO_CUT)
            start, size = offset - state.base, len(state.puzzle.problem.body)
            if length < 1 or start < 0 or start + length > size:
                raise BadActionError(messages.OUTSIDE_OF_THE_CHUNK)
            for choice in state.choices:
                if _new_piece(state.task.deletions, choice.deletions) == (start, length):
                    self._accept(state, choice, By.PERSON)
                    return
            deletions = _joined(state.task.deletions, start, length)
            if deletions == state.task.deletions:
                raise BadActionError(messages.ALREADY_CUT)
            known = dict(zip(state.task.deletions, state.task.twins, strict=True))
            twins = tuple(known.get(piece, (piece[0],)) for piece in deletions)
            self._accept(state, Task(deletions, twins, state.task.points), By.PERSON)

    def look_at(self, version: int, row: int) -> None:
        """Search around the row where the picture breaks according to the person."""
        with self._changed:
            state = self._decided(version)
            problem = state.puzzle.problem if state.puzzle else None
            if problem is None or problem.layout is None:
                raise BadActionError(messages.CANNOT_GUESS)
            if not 0 <= row < problem.header.height:
                raise BadActionError(messages.OUTSIDE_OF_THE_PICTURE)
            self._history.append(state)
            self._set(self._again(state, row=row))

    def put_back(self, version: int, index: int) -> None:
        """Take back one of the cuts in the view, whenever it was made."""
        cuts = self.view().cuts
        with self._changed:
            state = self._decided(version)
            if not 0 <= index < len(cuts) or cuts[index].final:
                raise BadActionError(messages.CANNOT_PUT_BACK)
            piece = cuts[index].offset - state.base, cuts[index].length
            task = state.task
            kept = [i for i, deletion in enumerate(task.deletions) if deletion != piece]
            deletions = tuple(task.deletions[i] for i in kept)
            twins = tuple(task.twins[i] for i in kept)
            self._history.append(state)
            state = replace(state, owners=tuple(state.owners[i] for i in kept))
            self._set(self._again(replace(state, task=Task(deletions, twins, task.points))))

    def undo(self, version: int) -> None:
        """Go back to before the last decision, no matter who made it.

        When the picture is complete, that is the last decision of the person, because the
        engine would only find the same end again. A chunk that was finished before is
        open again, and the engine does not finish it in the same way.
        """
        with self._changed:
            if version != self._version:
                raise StaleError
            steps = self._steps_back()
            if not steps:
                raise BadActionError(messages.NOTHING_TO_UNDO)
            state = self._history[-steps]
            del self._history[-steps:]
            if self._state.phase in _COMPLETE:
                state = replace(state, late=())
            elif solution := frozenset(_pairs(self._state.fixed)) - {*_pairs(state.fixed)}:
                self._rejected |= {solution}
            self._set(replace(state, clear=False) if state.phase is Phase.WORKING else state)

    # What the person sees.

    def view(self) -> View:
        with self._changed:
            state, version, undoable = self._state, self._version, self._steps_back() > 0
            if self._seen and self._seen.version == version:
                return self._seen
        self._seen = view = self._describe(state, version, undoable)
        return view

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
    ) -> bytes:
        """The picture as a PNG file, or some rows of it, made smaller if it is wider.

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
                deletions = _joined(deletions, start, extra[1])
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
        data = remove(self.data, _pairs(state.fixed))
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
        pairs = _pairs(fixed)
        cuts = [replace(cut, final=True) for cut in fixed]
        cuts += [Cut(_with_removed(e.offset, pairs), e.length, By.ENGINE, True) for e in edits]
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

    def _decided(self, version: int) -> _State:
        if version != self._version:
            raise StaleError
        if self._state.phase not in (Phase.ASKING, Phase.STUCK):
            raise BadActionError(messages.NOT_NOW)
        return self._state

    def _steps_back(self) -> int:
        """How many states an undo takes back, or 0 if there is nothing to go back to."""
        if self._state.phase not in _COMPLETE:
            return min(1, len(self._history))
        for steps, state in enumerate(reversed(self._history), 1):
            if state.phase is not Phase.WORKING:
                return steps
        return 0

    def _set(self, state: _State) -> None:
        self._state = state
        self._version += 1
        self._changed.notify_all()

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

    def _accept(self, state: _State, task: Task, by: By) -> None:
        self._history.append(state)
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
        owners = tuple(known.get(piece, by) for piece in task.deletions)
        state = replace(self._again(state), task=task, owners=owners, clear=True)
        self._set(state)

    # The thread.

    def _run(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(
                    lambda: self._closed or self._state.phase is Phase.WORKING or self._state.late
                )
                if self._closed:
                    return
                version, state = self._version, self._state

            def current(version: int = version) -> bool:
                return version == self._version

            try:
                new = self._think(state, current)
            except StaleError:
                continue
            except Exception as error:  # the person must not wait forever
                if self._closed:
                    return
                text = str(error) if isinstance(error, NeedFixError) else messages.UNEXPECTED
                new = replace(state, phase=Phase.STUCK, late=(), error=text)
            with self._changed:
                if not current():
                    continue
                if state.phase is not Phase.WORKING and new.phase is state.phase:
                    self._state = new  # nothing that is to be seen has changed
                    continue
                if new.task.deletions != state.task.deletions or new.fixed != state.fixed:
                    self._history.append(state)
                self._set(new)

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
        return _with_removed(max(window[0], window[1] - 150), state.task.deletions)

    def _helpers_for(self, problem: ManyPieces) -> _Helpers:
        if self._helpers is None or self._helpers.problem is not problem:
            if self._helpers:
                self._helpers.close()
            self._helpers = _Helpers(problem, self._jobs)
        return self._helpers

    def _examine(self, state: _State, current: Callable[[], bool]) -> _State:
        """Let the engine try alone, as far as it gets."""
        pairs = _pairs(state.fixed)
        deadline = time.monotonic() + self._budget
        result, puzzle = repair_with_puzzle(
            remove(self.data, pairs), deadline, self._jobs, lambda: not current()
        )
        if not current():
            raise StaleError
        if result.outcome is Outcome.VERIFIED:
            return _State(Phase.SOLVED, state.fixed, result)
        if puzzle is None:
            phase = Phase.OPENS if result.outcome is Outcome.OPENS else Phase.STUCK
            return _State(phase, state.fixed, result)
        base = _with_removed(puzzle.offset, pairs)
        return _State(Phase.WORKING, state.fixed, result, puzzle, base)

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


def is_supported(file_type: FileType) -> bool:
    """Whether there is a session for this type of file."""
    return file_type is FileType.PNG
