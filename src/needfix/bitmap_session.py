"""The repair of a GIF or BMP file that a person and the engine do together.

How many bytes are too many is known, and the engine always finds places for all of them. So
the picture has the right size, but a part of it may be shifted. The person points at such a
part and chooses among whole solutions that shift it differently. What the person deletes or
puts back by hand stays that way, and the engine finds places for the rest again.
"""

import io
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import zip_longest

from PIL import Image

from needfix import messages
from needfix.deletions import Deletions, joined
from needfix.edits import EditKind, apply_edits
from needfix.formats import bmp_repair, gif_repair
from needfix.formats.base import Outcome, RepairResult
from needfix.formats.bitmap_puzzle import MOST_CHOICES, Document, Puzzle
from needfix.session import (
    BadActionError,
    By,
    Cut,
    Phase,
    Session,
    StaleError,
    State,
    View,
    zoom_around,
)

_SAVE_SECONDS = 2.0
_MOST_SECONDS = 6.0
"""How long to look for choices. What was found until then has to do."""
_UNIT = 8, 8
"""The arrow keys move the mark on the page by so many pixels."""
_KEPT_PIXELS = 4_000_000
_KEPT_IMAGES = 3


@dataclass(frozen=True, slots=True)
class _Choice:
    """A whole solution for the picture that is shown."""

    deletions: Deletions
    places: tuple[int, ...]
    """Where the junk among the colours is."""


@dataclass(frozen=True, slots=True, kw_only=True)
class _State(State):
    """Everything that is counted once for each picture is in the order of the pictures."""

    result: RepairResult | None = None
    """What the engine has made of the file, or None if it has not tried yet."""
    document: Document | None = None
    page: int = 0
    """The picture that is shown."""
    solutions: tuple[Deletions, ...] = ()
    places: tuple[int, ...] = ()
    """Where the junk among the colours is."""
    fixed: tuple[Deletions, ...] = ()
    """What the person has deleted by hand."""
    banned: tuple[Deletions, ...] = ()
    """What the person has put back."""
    changed: bool = False
    """Whether the engine has to find new places for the rest."""
    returned: bool = False
    """Whether that is because the person has put something back."""
    chosen: bool = False
    """Whether the engine has to go on behind what the person has just chosen."""
    spot: tuple[int, int] | None = None
    """The row and the column where the picture is shifted, according to the person."""
    choices: tuple[_Choice, ...] = ()

    @property
    def puzzle(self) -> Puzzle | None:
        return self.document.pages[self.page] if self.document else None

    @property
    def deletions(self) -> Deletions:
        return self.solutions[self.page]


def _overlap(one: tuple[int, int], other: tuple[int, int]) -> bool:
    return one[0] < sum(other) and other[0] < sum(one)


def _with(values: tuple[Deletions, ...], page: int, value: Deletions) -> tuple[Deletions, ...]:
    return (*values[:page], value, *values[page + 1 :])


class BitmapSession(Session[_State]):
    """The repair of one GIF or BMP file."""

    _repair: Callable[..., tuple[RepairResult, Document | None]]

    def __init__(self, *args: object, **options: object) -> None:
        super().__init__(*args, **options)  # type: ignore[arg-type]
        self._painting = threading.Lock()
        self._images: dict[tuple[int, Deletions, bytes | None], Image.Image] = {}
        self._fitting: dict[tuple[int, Deletions], bool] = {}
        """What was worked out about every picture, because there may be hundreds of them."""

    def _first_state(self) -> _State:
        return _State()

    # What the person can do.

    def _with_cut(self, state: _State, offset: int, length: int) -> _State:
        puzzle, page = state.puzzle, state.page
        if puzzle is None:
            raise BadActionError(messages.NOTHING_TO_CUT)
        chosen = self._chosen(state, offset, length)
        if chosen is not None:
            deletions = chosen.deletions
            new = [cut for cut in deletions if cut not in state.deletions]
            # The person has seen that the picture is right up to there, so this has to stay.
            seen = puzzle.in_front(deletions, state.spot) if new and state.spot else ()
            # What was fixed before is in there as well, perhaps as a part of a longer piece.
            fixed = tuple(
                cut
                for cut in deletions
                if (cut in seen and cut in new)
                or any(_overlap(cut, old) for old in state.fixed[page])
            )
            return replace(
                self._again(state),
                solutions=_with(state.solutions, page, deletions),
                places=chosen.places,
                fixed=_with(state.fixed, page, fixed),
                chosen=True,
            )
        first, size = puzzle.region
        if not (first <= offset and offset + length <= first + size and length > 0):
            raise BadActionError(messages.OUTSIDE_OF_THE_PIXELS)
        if any(o <= offset and offset + length <= o + n for o, n in state.fixed[page]):
            raise BadActionError(messages.ALREADY_CUT)
        fixed = joined(state.fixed[page], offset, length)
        # Whoever deletes bytes that were put back before has changed their mind.
        banned = tuple(cut for cut in state.banned[page] if cut != (offset, length))
        return replace(
            self._again(state),
            fixed=_with(state.fixed, page, fixed),
            banned=_with(state.banned, page, banned),
            changed=True,
        )

    def _looking_at(self, state: _State, row: int, column: int | None) -> _State:
        if state.puzzle is None:
            raise BadActionError(messages.CANNOT_GUESS)
        width, height = state.puzzle.size
        column = width // 2 if column is None else column
        if not (0 <= row < height and 0 <= column < width):
            raise BadActionError(messages.OUTSIDE_OF_THE_PICTURE)
        return replace(self._again(state), spot=(row, column))

    def _without_cut(self, state: _State, cut: Cut) -> _State:
        """A piece on the page may consist of what the person and what the engine has deleted."""
        page, one = state.page, (cut.offset, cut.length)
        fixed = tuple(other for other in state.fixed[page] if not _overlap(one, other))
        return replace(
            self._again(state),
            fixed=_with(state.fixed, page, fixed),
            banned=_with(state.banned, page, (*state.banned[page], one)),
            changed=True,
            returned=True,
        )

    def _turned(self, state: _State, page: int) -> _State:
        if state.document is None or not 0 <= page < len(state.document.pages):
            raise BadActionError(messages.NO_SUCH_PICTURE)
        return replace(self._again(state), page=page)

    @staticmethod
    def _again(state: _State) -> _State:
        return replace(
            state,
            phase=Phase.WORKING,
            error=None,
            spot=None,
            choices=(),
            changed=False,
            returned=False,
            chosen=False,
        )

    # What the person sees.

    def _names(self, state: _State) -> list[tuple[int, int]]:
        """One deletion of every choice, by which the page and the program know it."""
        names: list[tuple[int, int]] = []
        for choice in state.choices:
            now = {*state.deletions, *self._among_colours(state, state.places), *names}
            cuts = *choice.deletions, *self._among_colours(state, choice.places)
            new = [cut for cut in cuts if cut not in now]
            new += [cut for cut in cuts if cut not in names]
            names.append(new[0] if new else self._other_name(state, names))
        return names

    @staticmethod
    def _other_name(state: _State, names: list[tuple[int, int]]) -> tuple[int, int]:
        assert state.puzzle
        first, length = state.puzzle.region
        return next((first, n) for n in range(1, length + 1) if (first, n) not in names)

    @staticmethod
    def _among_colours(state: _State, places: tuple[int, ...]) -> Deletions:
        if state.document is None:
            return ()
        return tuple(
            (colours.begin + place, colours.length)
            for colours, place in zip(state.document.colours, places, strict=True)
        )

    def _chosen(self, state: _State, offset: int, length: int) -> _Choice | None:
        names = self._names(state)
        cut = offset, length
        return state.choices[names.index(cut)] if cut in names else None

    def _describe(self, state: _State, version: int, undoable: bool) -> View:
        result, document, puzzle = state.result, state.document, state.puzzle
        rest = document.rest if document else result.edits if result else ()
        cuts = [
            Cut(edit.offset, edit.length, By.ENGINE, True)
            for edit in rest
            if edit.kind is EditKind.DELETE
        ]
        if document:
            known = self._among_colours(state, document.places)
            for cut in self._among_colours(state, state.places):
                by = By.ENGINE if cut in known else By.PERSON
                cuts.append(Cut(*cut, by, True))
        surplus = sum(cut.length for cut in cuts)
        view = View(
            version=version,
            phase=state.phase,
            size=puzzle.size if puzzle else self._size(state),
            cuts=tuple(cuts),
            choices=(),
            unsure=False,
            broken_row=None,
            broken_at=None,
            surplus=surplus,
            outcome=result.outcome if result else Outcome.FAILED,
            checks=(0, 0),
            place=None,
            can_undo=undoable,
            can_guess=False,
            error=state.error,
        )
        if document is None or puzzle is None:
            return view
        for page, deletions in enumerate(state.solutions):
            here = page == state.page
            for offset, length in deletions:
                mine = any(_overlap((offset, length), cut) for cut in state.fixed[page])
                by = By.PERSON if mine else By.ENGINE
                row = puzzle.row_of(offset, deletions) if here else None
                cuts.append(Cut(offset, length, by, not here, row))
        if state.spot:
            row, column = state.spot
            view = replace(
                view,
                broken_row=row,
                broken_column=column,
                broken_at=puzzle.offset_of(state.spot, state.deletions),
                zoom=zoom_around(row, column, puzzle.size, _UNIT),
            )
        return replace(
            view,
            cuts=tuple(sorted(cuts, key=lambda cut: cut.offset)),
            choices=tuple(Cut(*name, By.ENGINE) for name in self._names(state)),
            surplus=surplus + sum(page.surplus for page in document.pages),
            outcome=self._outcome(state),
            place=puzzle.region,
            can_guess=True,
            unit=_UNIT,
            page=(state.page, len(document.pages)) if len(document.pages) > 1 else None,
            marked=self._marked(state) if len(document.pages) > 1 else (),
        )

    def _fits(self, state: _State, page: int) -> bool:
        assert state.document
        key = page, state.solutions[page]
        if key not in self._fitting:
            self._fitting[key] = state.document.pages[page].fits(state.solutions[page])
        return self._fitting[key]

    def _marked(self, state: _State) -> tuple[tuple[int, bool], ...]:
        """The pictures that are worth a look."""
        assert state.document
        among = {page for colours in state.document.colours for page in colours.pages[:1]}
        fits = [(page, self._fits(state, page)) for page in range(len(state.solutions))]
        return tuple(
            (page, right)
            for page, right in fits
            if not right or state.solutions[page] or page in among
        )

    @staticmethod
    def _size(state: _State) -> tuple[int, int] | None:
        """For files whose pixels cannot be checked."""
        image = _opened(state.result)
        return image.size if image else None

    def _outcome(self, state: _State) -> Outcome:
        assert state.document and state.result
        right = all(self._fits(state, page) for page in range(len(state.solutions)))
        if state.result.unsolved and state.solutions == state.document.solutions:
            return state.result.outcome
        lost = any(edit.reason == "unreadable" for edit in state.document.rest)
        return Outcome.OPENS if right and not lost else Outcome.PARTIAL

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
        if state.result is None or (size := self.view().size) is None:
            raise BadActionError(messages.NO_PICTURE)
        with self._painting:  # one after the other, because each one takes much memory
            image = self._image(state, extra)
            right = size[0] if columns is None else min(size[0], left + max(1, columns))
            bottom = size[1] if rows is None else min(size[1], top + max(1, rows))
            box = min(left, right - 1), min(top, bottom - 1), right, bottom
            image = image.crop(box)
            if image.width > width:
                high = max(1, round(image.height * width / image.width))
                image = image.resize((max(1, width), high), Image.Resampling.BOX)
        buffer = io.BytesIO()
        image.save(buffer, "PNG", compress_level=1)
        return buffer.getvalue()

    def _image(self, state: _State, extra: tuple[int, int] | None) -> Image.Image:
        if state.puzzle is None:
            image = _opened(state.result)
            assert image  # or else there would be no size
            return image
        deletions, places = state.deletions, state.places
        if extra:
            chosen = self._chosen(state, *extra)
            if chosen is None:
                deletions = self._tried(state, *extra)
            else:
                deletions, places = chosen.deletions, chosen.places
        assert state.document
        palette = state.document.palette(state.page, places)
        key = state.page, deletions, palette
        if key not in self._images:
            painted = state.puzzle.image(deletions, palette)
            if painted.width * painted.height > _KEPT_PIXELS:
                return painted
            if len(self._images) >= _KEPT_IMAGES:
                del self._images[next(iter(self._images))]
            self._images[key] = painted
        return self._images[key]

    @staticmethod
    def _tried(state: _State, offset: int, length: int) -> Deletions:
        """What it could look like if the person deletes these bytes: the nearest deletions of
        the engine make room for them."""
        assert state.puzzle
        fixed = joined(state.fixed[state.page], offset, length)
        over = sum(size for _, size in fixed) - state.puzzle.surplus
        kept = []
        others = [cut for cut in state.deletions if cut not in fixed]
        over += sum(size for _, size in others)
        for place, size in sorted(others, key=lambda cut: abs(cut[0] - offset)):
            less = max(0, min(size, over))
            over -= less
            if size > less:
                kept.append((place, size - less))
        for place, size in kept:
            fixed = joined(fixed, place, size)
        return fixed

    def output(self) -> RepairResult:
        with self._changed:
            state = self._state
        if state.result is None:  # nothing was examined yet
            return type(self)._repair(self.data, time.monotonic() + _SAVE_SECONDS)[0]
        if state.document is None:
            return state.result
        edits = state.document.edits(state.solutions, state.places)
        data = apply_edits(self.data, edits)
        outcome = self._outcome(state)
        unsolved = () if outcome is Outcome.OPENS else state.result.unsolved
        return replace(state.result, outcome=outcome, data=data, edits=edits, unsolved=unsolved)

    # The thread.

    def _has_decided(self, before: _State, after: _State) -> bool:
        return False  # after its first try, the engine only asks

    def _failed(self, state: _State, error: str) -> _State:
        return replace(state, phase=Phase.STUCK, choices=(), error=error)

    def _end(self) -> None:
        self._images.clear()

    def _think(self, state: _State, current: Callable[[], bool]) -> _State:
        def stopped() -> bool:
            return not current()

        limit = time.monotonic() + self._budget

        def late() -> bool:
            return stopped() or time.monotonic() > limit

        if state.result is None:
            state = self._examine(state, stopped)
        page, puzzle, before = state.page, state.puzzle, state.solutions
        if puzzle and (gone := sum(n for _, n in state.fixed[page])) > puzzle.surplus:
            solutions = _with(before, page, state.fixed[page])
            error = messages.too_many_deleted(gone, puzzle.surplus)
            return replace(state, phase=Phase.STUCK, solutions=solutions, error=error)
        if puzzle and state.spot:
            choices, enough = self._choices(state, state.spot, stopped)
            if stopped():
                raise StaleError
            if choices:
                return replace(state, phase=Phase.ASKING, choices=choices)
            error = messages.NO_OTHER_WAY if enough else messages.NOT_YET
            return replace(state, phase=Phase.STUCK, error=error)
        if puzzle and (state.changed or state.chosen):
            fixed, banned = state.fixed[page], state.banned[page]
            if state.chosen:
                found = puzzle.finish(state.deletions, fixed, banned, late)
            else:
                found = puzzle.solve(fixed, banned, late)
            state = replace(state, solutions=_with(before, page, found))
        if stopped():
            raise StaleError
        if state.document is None:
            assert state.result
            phase = Phase.OPENS if state.result.outcome is Outcome.OPENS else Phase.STUCK
            return replace(state, phase=phase)
        assert puzzle
        if state.returned and state.solutions == before:
            return replace(state, phase=Phase.STUCK, error=messages.NOTHING_ELSE)
        if self._fits(state, page):
            return replace(state, phase=Phase.CHECK)
        # The search got stuck, so ask what it looks like there.
        spot = puzzle.trouble(state.deletions)
        choices = self._choices(state, spot, stopped)[0] if spot else ()
        if stopped():
            raise StaleError
        if choices:
            return replace(state, phase=Phase.ASKING, spot=spot, choices=choices)
        return replace(state, phase=Phase.STUCK)

    def _choices(
        self, state: _State, spot: tuple[int, int], stopped: Callable[[], bool]
    ) -> tuple[tuple[_Choice, ...], bool]:
        """Other shifts and other colours, and whether the time was enough to look for them. Both
        can look wrong, so the best of both come first."""
        assert state.puzzle and state.document
        page, deletions = state.page, state.deletions
        fixed, banned = state.fixed[page], state.banned[page]
        # For a large picture this may be too short. Then somebody has to wait longer.
        for seconds in (_MOST_SECONDS, self._budget):
            limit = time.monotonic() + seconds

            def late(limit: float = limit) -> bool:
                return stopped() or time.monotonic() > limit

            others = state.puzzle.others(deletions, fixed, banned, spot, late)
            enough = not late()
            if others or enough or stopped():
                break
        shifted = [_Choice(other, state.places) for other in others]
        coloured = []
        if state.puzzle.fits(deletions):
            places = state.document.other_places(page, state.places, deletions, spot)
            coloured = [_Choice(deletions, other) for other in places]
        both = [one for pair in zip_longest(coloured, shifted) for one in pair if one]
        return tuple(both[:MOST_CHOICES]), enough

    def _examine(self, state: _State, stopped: Callable[[], bool]) -> _State:
        """Let the engine try alone, as far as it gets."""
        deadline = time.monotonic() + self._budget
        result, document = type(self)._repair(self.data, deadline, self._jobs, stopped)
        if document is None:
            return replace(state, result=result)
        empty: Sequence[Deletions] = [()] * len(document.pages)
        return replace(
            state,
            result=result,
            document=document,
            page=_worst(document),
            solutions=document.solutions,
            places=document.places,
            fixed=tuple(empty),
            banned=tuple(empty),
        )


def _opened(result: RepairResult | None) -> Image.Image | None:
    """The picture of a file whose pixels cannot be checked, if it can be opened."""
    if result is None or result.outcome is Outcome.FAILED:
        return None
    try:
        with Image.open(io.BytesIO(result.data)) as image:
            return image.convert("RGBA")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None


def _worst(document: Document) -> int:
    """The first picture that is not complete, or else the first one with junk in it."""
    pages = list(zip(document.pages, document.solutions, strict=True))
    for number, (page, deletions) in enumerate(pages):
        if not page.fits(deletions):
            return number
    return next((n for n, (_, deletions) in enumerate(pages) if deletions), 0)


class GifSession(BitmapSession):
    kind = "GIF"
    _repair = staticmethod(gif_repair.repair_with_puzzle)


class BmpSession(BitmapSession):
    kind = "BMP"
    _repair = staticmethod(bmp_repair.repair_with_puzzle)
