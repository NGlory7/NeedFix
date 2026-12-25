"""A repair that a person and the engine do together.

The engine first repairs what it can. Where it gets stuck, it offers a few deletions and
asks. All of this happens in a thread, so that the person can look around, decide or take
back at any time. A decision always belongs to a version of the view, and the result of a
search is dropped when the person has decided something else in the meantime.

What is searched and how a picture is shown depends on the type of the file. This module
only knows about versions, decisions and taking them back.
"""

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar

from needfix import messages
from needfix.deletions import Deletions
from needfix.errors import NeedFixError
from needfix.formats.base import Outcome, RepairResult
from needfix.workers import DEFAULT_JOBS

DEFAULT_BUDGET = 20.0
MAX_CHOICES = 12
_ZOOM = 320, 128
"""The least size of what a choice shows, in pixels."""
_ZOOM_UNITS = 24, 8
_LONGEST_END = 5.0
"""How long to wait for a calculation that cannot be interrupted. Without its processes, the
thread ends together with the program."""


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
    CHECK = "check"
    """Everything that can be counted is right, and only a person can tell whether that is all."""


COMPLETE = (Phase.OPENS, Phase.SOLVED)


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


type Zoom = tuple[int, int, int, int]
"""Left, top, width and height of a part of the picture."""


def zoom_around(row: int, column: int, size: tuple[int, int], unit: tuple[int, int]) -> Zoom:
    """The part of the picture around a place, where the choices differ."""
    columns, rows = (
        min(whole, max(least, count * one))
        for whole, least, count, one in zip(size, _ZOOM, _ZOOM_UNITS, unit, strict=True)
    )
    left = max(0, min(column - columns // 2, size[0] - columns))
    top = max(0, min(row - rows // 3, size[1] - rows))
    return left, top, columns, rows


def pairs(cuts: Iterable[Cut]) -> Deletions:
    return tuple((cut.offset, cut.length) for cut in cuts)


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
    broken_column: int | None = None
    """Where in the row the picture breaks, if that matters."""
    unit: tuple[int, int] | None = None
    """Width and height of the squares that the picture consists of, if that matters."""
    units_over: float | None = None
    """How many squares more than it needs the picture has, if bytes cannot be counted."""
    zoom: Zoom | None = None
    """The part of the picture where the choices differ, if that is not the whole row."""
    page: tuple[int, int] | None = None
    """Which picture is shown, and how many the file has, if there are more than one."""
    marked: tuple[tuple[int, bool], ...] = ()
    """The numbers of the pictures with junk or other damage, and whether each one fits now."""


@dataclass(frozen=True, slots=True, kw_only=True)
class State:
    """What was decided so far. Never changes, so that undo only has to go back."""

    phase: Phase = Phase.WORKING
    error: str | None = None


class Session[S: State](ABC):
    """The repair of one file. Every method may be called from any thread."""

    kind: ClassVar[str]
    """The name of the type of file."""

    def __init__(
        self, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
    ) -> None:
        self.data = data
        self._budget = budget
        self._jobs = jobs
        self._state = self._first_state()
        self._history: list[S] = []
        self._version = 1
        self._closed = False
        self._changed = threading.Condition()
        self._seen: View | None = None
        """The latest view, because it takes a while to unpack a large picture."""
        self._thread = threading.Thread(target=self._run, name="needfix-session", daemon=True)

    # What the person can do.

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        """Stop everything. No process stays behind."""
        with self._changed:
            self._closed = True
            self._version += 1
            self._changed.notify_all()
        if self._thread.is_alive():
            self._thread.join(_LONGEST_END)  # it ends its own processes

    def wait(self, version: int, seconds: float) -> View:
        """The view as soon as it is newer than the version, or when the time is up."""
        with self._changed:
            self._changed.wait_for(lambda: self._version > version or self._closed, seconds)
        return self.view()

    def cut(self, version: int, offset: int, length: int) -> None:
        """Delete bytes, counted in the damaged file."""
        with self._changed:
            state = self._decided(version)
            self._go_on(state, self._with_cut(state, offset, length))

    def look_at(self, version: int, row: int, column: int | None = None) -> None:
        """Search around the place where the picture breaks according to the person."""
        with self._changed:
            state = self._decided(version)
            self._go_on(state, self._looking_at(state, row, column))

    def put_back(self, version: int, index: int) -> None:
        """Take back one of the cuts in the view, whenever it was made."""
        cuts = self.view().cuts
        with self._changed:
            state = self._decided(version)
            if not 0 <= index < len(cuts) or cuts[index].final:
                raise BadActionError(messages.CANNOT_PUT_BACK)
            self._go_on(state, self._without_cut(state, cuts[index]))

    def turn_to(self, version: int, page: int) -> None:
        """Show another picture of the file. This is no decision, so it cannot be undone."""
        with self._changed:
            self._set(self._turned(self._decided(version), page))

    def undo(self, version: int) -> None:
        """Go back to before the last decision, no matter who made it.

        When the picture is complete, that is the last decision of the person, because the
        engine would only find the same end again.
        """
        with self._changed:
            if version != self._version:
                raise StaleError
            steps = self._steps_back()
            if not steps:
                raise BadActionError(messages.NOTHING_TO_UNDO)
            state = self._history[-steps]
            del self._history[-steps:]
            self._set(self._restored(state))

    # What the person sees.

    def view(self) -> View:
        with self._changed:
            state, version, undoable = self._state, self._version, self._steps_back() > 0
            if self._seen and self._seen.version == version:
                return self._seen
        self._seen = view = self._describe(state, version, undoable)
        return view

    @abstractmethod
    def picture(
        self,
        extra: tuple[int, int] | None = None,
        top: int = 0,
        rows: int | None = None,
        width: int = 1600,
        left: int = 0,
        columns: int | None = None,
    ) -> bytes:
        """The picture as a PNG file, or a part of it, made smaller if it is wider.

        The extra bytes, counted in the damaged file, are left out too.
        """

    @abstractmethod
    def output(self) -> RepairResult:
        """The file as it is now."""

    # What depends on the type of the file. The lock is held, except in _describe and _think.

    @abstractmethod
    def _first_state(self) -> S: ...

    @abstractmethod
    def _describe(self, state: S, version: int, undoable: bool) -> View: ...

    @abstractmethod
    def _with_cut(self, state: S, offset: int, length: int) -> S: ...

    @abstractmethod
    def _looking_at(self, state: S, row: int, column: int | None) -> S: ...

    @abstractmethod
    def _without_cut(self, state: S, cut: Cut) -> S: ...

    @abstractmethod
    def _think(self, state: S, current: Callable[[], bool]) -> S:
        """What comes next. Raises StaleError when `current` tells that nobody waits for it."""

    @abstractmethod
    def _failed(self, state: S, error: str) -> S: ...

    @abstractmethod
    def _has_decided(self, before: S, after: S) -> bool:
        """Whether the engine has deleted something, which can be taken back then."""

    def _turned(self, state: S, page: int) -> S:
        raise BadActionError(messages.NO_SUCH_PICTURE)

    def _restored(self, state: S) -> S:
        """An old state, as it has to be when the person goes back to it."""
        return state

    def _has_work(self, state: S) -> bool:
        return state.phase is Phase.WORKING

    def _is_the_same_to_see(self, before: S, after: S) -> bool:
        return False

    @abstractmethod
    def _end(self) -> None:
        """The thread ends, and with it all processes."""

    # Changes. The lock must be held.

    def _decided(self, version: int) -> S:
        if version != self._version:
            raise StaleError
        if self._state.phase not in (Phase.ASKING, Phase.STUCK, Phase.CHECK):
            raise BadActionError(messages.NOT_NOW)
        return self._state

    def _steps_back(self) -> int:
        """How many states an undo takes back, or 0 if there is nothing to go back to."""
        if self._state.phase not in COMPLETE:
            return min(1, len(self._history))
        for steps, state in enumerate(reversed(self._history), 1):
            if state.phase is not Phase.WORKING:
                return steps
        return 0

    def _go_on(self, before: S, after: S) -> None:
        self._history.append(before)
        self._set(after)

    def _set(self, state: S) -> None:
        self._state = state
        self._version += 1
        self._changed.notify_all()

    # The thread.

    def _run(self) -> None:
        try:
            self._loop()
        finally:
            self._end()

    def _loop(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closed or self._has_work(self._state))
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
                new = self._failed(state, text)
            with self._changed:
                if not current():
                    continue
                if self._is_the_same_to_see(state, new):
                    self._state = new
                    continue
                if self._has_decided(state, new):
                    self._history.append(state)
                self._set(new)


type AnySession = Session[Any]
