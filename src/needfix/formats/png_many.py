"""Repair a picture chunk that holds many pieces of junk.

The picture shows where junk is, one piece after the other and in any order. The CRC
finds the last pieces, and the checksum of the picture data proves the result.
"""

import zlib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import accumulate, islice

from needfix.crc import (
    Deletions,
    LastDeletion,
    Window,
    combine,
    find_deletions,
    find_two,
    remove,
    shift,
)
from needfix.formats.png_picture import Layout
from needfix.formats.png_search import LENGTHS, Picture, find_alarms, guesses
from needfix.formats.png_stream import Header, StreamCheck
from needfix.search import Search, Step, never

_NEAR = 8 * 1024
_FRONT_STEP = 16 * 1024
_ROW_STEP = 64
_MAX_WINDOWS = 24
_MAX_GUESSES = 12
TWIN_REACH = 96
_MAX_COMBINATIONS = 10_000
_MAX_BEGINNINGS_OF_TWO = 64
_LONGEST_FIRST_WINDOW = 3000
_REDO_BEFORE, _REDO_BEHIND = 600, 100
"""Where the first of two pieces may be, seen from the deletion in their place."""
_MOST_REDO_WORK = 16 * 1024
"""How many twins are tried, multiplied by the number of bytes that are too many."""
_NEARLY_NOTHING = 3
_MAX_FINISH_WINDOWS = 2

# A path is good when few deletions make much of the picture calm.
_COST_OF_DELETION = 2.0
_POINTS_PER_COST = 60.0
_COST_OF_LATER_WINDOW = 0.3
_COST_OF_LONG_JUNK = 8.0
_COST_OF_LATER_GUESS = 0.1
_COST_OF_FAR_WINDOW = 1.0
_SMALL = 64 * 1024
_COST_OF_LAST_TWO = 0.2, 2.0
"""What the exact search for the last two pieces costs in small and in larger chunks."""
_COST_OF_VAIN_SEARCH = 2.0
TWO_PIECES = 48
"""Two pieces of junk are rarely longer than this together."""

type Twins = tuple[tuple[int, ...], ...]


def near_to_far(reach: int) -> list[Window]:
    """Where the first junk may be when no more than `reach` bytes can be unpacked.

    It is mostly just in front of that place, so the windows get wider step by step.
    """
    windows = []
    high, size = reach, _NEAR
    while high >= 0:
        low = max(0, high - size + 1)
        windows.append((low, high))
        high, size = low - 1, size * 4
    return windows


def _most_ranks(sizes: list[int]) -> int:
    """How large the sum of the ranks may be if one of so many is chosen from each list."""
    most = 0
    ways = [1]  # item i is the number of choices with the sum i
    for size in sizes:
        ways = [
            sum(ways[max(0, total - size + 1) : total + 1]) for total in range(len(ways) + size - 1)
        ]
    choices = list(accumulate(ways))
    while most + 1 < len(choices) and choices[most + 1] <= _MAX_COMBINATIONS:
        most += 1
    return most


@dataclass(frozen=True, slots=True)
class Task:
    """Look at the picture without these deletions, or guess one more inside the window.

    The window counts from what the deletions leave.
    """

    deletions: Deletions = ()
    twins: Twins = field(default=(), compare=False)
    """For each deletion the offsets that look as good, beginning with its own.

    Deleting as many bytes a little earlier or later changes only a few pixels, so the
    picture cannot tell which one is right. In the end the CRC can.
    """
    points: float = field(default=0.0, compare=False)
    window: Window | None = None
    lengths: range = LENGTHS[0]
    doubt: float = 0.0
    part: Window | None = None
    """The part of the window that this task is about, if others do the rest."""
    redo: int | None = None
    """Only replace this deletion by two exact ones."""
    only_finish: bool = False
    """Only ask the CRC for the last deletions, without another guess."""

    @property
    def cost(self) -> float:
        return _COST_OF_DELETION * len(self.deletions) - self.points / _POINTS_PER_COST

    def with_deletion(self, offsets: list[int], length: int, gain: float) -> "Task":
        """The task with one more deletion. The offsets count from what is left so far."""
        known = dict(zip(self.deletions, self.twins, strict=True))
        moved = [combine(self.deletions, ((offset, length),)) for offset in offsets]
        deletions = moved[0]
        # A deletion that touches an earlier one becomes one with it and has no twins.
        new = tuple(
            next(iter(added))[0]
            for one in moved
            if len(added := set(one) - set(self.deletions)) == 1
            and len(one) == len(self.deletions) + 1
        )
        twins = tuple(
            known.get(deletion) or (new if len(new) and new[0] == deletion[0] else deletion[:1])
            for deletion in deletions
        )
        return Task(deletions, twins, self.points + gain)


@dataclass
class ManyPieces:
    """The content of one chunk, `surplus` bytes too long, behind the picture data `front`."""

    header: Header
    layout: Layout | None
    """Without it, the picture cannot be looked at and only the CRC helps."""
    front: bytes
    body: bytes
    surplus: int
    name: bytes
    crc: int
    deadline: float
    behind: bytes = b""
    """The healthy picture data behind the chunk. It must go on unpacking there."""
    final: bool = False
    """Whether that is all, so that the picture must be complete then."""
    parts: int = 1
    """In how many tasks the guesses for one window are split."""

    def __getstate__(self) -> dict[str, object]:
        # What is unpacked already stays in its process.
        return {k: v for k, v in self.__dict__.items() if k not in ("_picture", "_stream")}

    @cached_property
    def _picture(self) -> Picture:
        """The picture in front of the chunk."""
        assert self.layout is not None
        picture = Picture(self.layout)
        for start in range(0, len(self.front), _FRONT_STEP):
            picture = picture.after(self.front[start : start + _FRONT_STEP])
        return picture

    @cached_property
    def _stream(self) -> StreamCheck:
        stream = StreamCheck(self.header)
        stream.feed(self.front)
        return stream

    def work(self, task: Task) -> Step[Task, Deletions]:
        data = remove(self.body, task.deletions)
        if task.redo is not None:
            return Step(self._results(self._two_instead(task, task.redo)), [])
        if task.only_finish:
            results = self._results(self._last_two(task, data))
            if not results and not self._may_be_one(task):
                results = self._results(self._last_one(task, data, self._left(task)))
            return Step(results, [])
        if task.window is None:
            return self._continue(task, data)
        tasks = []
        for rank, new in enumerate(self._guess(task, data, task.window)):
            tasks.append((new.cost + rank * _COST_OF_LATER_GUESS, new))
        return Step([], tasks)

    def _guess(self, task: Task, data: bytes, window: Window) -> Iterator[Task]:
        """The best deletions in the window, with their twins."""
        groups: list[tuple[int, float, list[int]]] = []
        for guess in guesses(
            self._picture, data, window, task.lengths, self.deadline, task.part, task.doubt
        ):
            if guess.gain <= 0:
                break
            for length, _, offsets in groups:
                if guess.length == length and abs(guess.offset - offsets[0]) < TWIN_REACH:
                    offsets.append(guess.offset)
                    break
            else:
                groups.append((guess.length, guess.gain, [guess.offset]))
        for length, gain, offsets in groups[:_MAX_GUESSES]:
            yield task.with_deletion(offsets, length, gain)

    def _continue(self, task: Task, data: bytes) -> Step[Task, Deletions]:
        """Prepare more guesses, and let the CRC find the last pieces if few bytes are left."""
        left = self._left(task)
        results = self._nothing_more(task)
        if not results and self._may_be_one(task):
            results = self._results(self._last_one(task, data, left))
        tasks = []
        if left <= TWO_PIECES and len(self.body) <= _SMALL:
            results += self._results(self._last_two(task, data))
        else:  # it takes long, and it is in vain when there are more than two
            too_many = -(-max(0, left - TWO_PIECES) // LENGTHS[0].stop)
            late = self._cost_of_last_two() + too_many * _COST_OF_VAIN_SEARCH
            tasks.append((task.cost + late, replace(task, only_finish=True)))
        windows = list(self._windows(task, data)) if self.layout else []
        if left < _NEARLY_NOTHING or (self.layout and not windows):
            # All is deleted, but the CRC is wrong. Two pieces that are close to each other
            # look right as soon as one deletion in between is as long as both of them.
            tasks += [
                (task.cost + index * _COST_OF_LATER_GUESS, replace(task, redo=index))
                for index in range(len(task.deletions))
            ]
        return Step(results, tasks + windows)

    def _windows(self, task: Task, data: bytes) -> Iterator[tuple[float, Task]]:
        """Where to guess next."""
        left = self._left(task)
        alarms = find_alarms(self._picture, data, self._checked(task))
        for windows, far in ((alarms.windows, 0.0), (alarms.far_windows, _COST_OF_FAR_WINDOW)):
            for rank, window in enumerate(windows[:_MAX_WINDOWS]):
                for kind, lengths in enumerate(LENGTHS):
                    lengths = range(lengths.start, min(lengths.stop, left + 1))
                    if not lengths:
                        continue
                    extra = far + rank * _COST_OF_LATER_WINDOW + kind * _COST_OF_LONG_JUNK
                    doubt = alarms.doubts[window]
                    extra += doubt / _POINTS_PER_COST
                    guess = Task(task.deletions, task.twins, task.points, window, lengths, doubt)
                    for part in self.split(window):
                        yield task.cost + extra, replace(guess, part=part)

    def split(self, window: Window) -> list[Window | None]:
        low, high = window
        if self.parts == 1:
            return [None]
        size = -(-(high + 1 - low) // self.parts)
        return [(start, min(high, start + size - 1)) for start in range(low, high + 1, size)]

    def _may_be_one(self, task: Task) -> bool:
        """Whether to look for a single last piece at once, which takes long in large chunks."""
        return self._left(task) < LENGTHS[-1].stop or len(self.body) <= _SMALL

    def _checked(self, task: Task) -> int:
        """Where the last deletion was, counted from what is left."""
        if not task.deletions:
            return 0
        return sum(task.deletions[-1]) - (self.surplus - self._left(task))

    def _cost_of_last_two(self) -> float:
        """In a large chunk it takes as long as several guesses, which are better there."""
        return _COST_OF_LAST_TWO[len(self.body) > _SMALL]

    def _left(self, task: Task) -> int:
        """How many bytes are still too many."""
        return self.surplus - sum(length for _, length in task.deletions)

    def rows_at(self, deletions: Deletions, offsets: Sequence[int]) -> list[int]:
        """The picture row that is being unpacked at each of the ascending offsets.

        The offsets count from the content of the chunk. Behind data that cannot be
        unpacked, the row stays the same.
        """
        data = remove(self.body, deletions)
        rows = []
        place, stream = 0, self._stream.copy()
        fits = True
        for offset in offsets:
            kept = offset - sum(min(n, offset - start) for start, n in deletions if start < offset)
            while fits and place < kept:
                step = min(_ROW_STEP, kept - place)
                fits = stream.feed(data[place : place + step])
                place += step
            rows.append(min(stream.size, self.header.total - 1) // self.header.passes[0][1])
        return rows

    def offset_of_row(self, deletions: Deletions, row: int) -> int:
        """Where in the chunk the row begins, or where nothing can be unpacked any more."""
        return self._unpacked_until(deletions, row * self.header.passes[0][1])

    def end_of_unpacking(self, deletions: Deletions) -> int:
        """The place in the chunk where the data becomes impossible, or its end."""
        return self._unpacked_until(deletions, self.header.total + 1)

    def _unpacked_until(self, deletions: Deletions, size: int) -> int:
        data = remove(self.body, deletions)
        place, stream = 0, self._stream.copy()
        fits = True
        while fits and place < len(data) and stream.size < size:
            fits = stream.feed(data[place : place + _ROW_STEP])
            place += _ROW_STEP
        offset = min(place, len(data))
        for start, length in deletions:
            if start <= offset:
                offset += length
        return offset

    def _results(self, found: Iterator[Deletions]) -> list[Deletions]:
        """The deletions that leave a picture. The CRC alone may be right by accident."""
        results = []
        for deletions in dict.fromkeys(found):
            stream = self._stream.copy()
            if stream.feed(remove(self.body, deletions) + self.behind) and (
                stream.finished or not self.final
            ):
                results.append(deletions)
        return results

    def _nothing_more(self, task: Task) -> list[Deletions]:
        """The deletions of the task alone, if they make the CRC right.

        It need not be proven by the data behind the chunk, because that can be damaged
        in ways that its own checksums do not show.
        """
        if self._left(task) or not task.deletions:
            return []
        data = remove(self.body, task.deletions)
        fits = zlib.crc32(data, zlib.crc32(self.name)) == self.crc
        return [task.deletions] if fits and self._stream.copy().feed(data) else []

    def _last_one(self, task: Task, data: bytes, left: int) -> Iterator[Deletions]:
        """Finish with one more deletion, or none, whichever twins are right."""
        last = LastDeletion(data, left, self.crc)
        for low, high, beginnings in self._beginnings(task, left, len(data)):
            for prefix, more in last.find(beginnings.keys(), low, high):
                chosen = beginnings[prefix]
                yield combine(chosen, more) if more else chosen

    def _last_two(self, task: Task, data: bytes) -> Iterator[Deletions]:
        """Finish with two more deletions."""
        left = self._left(task)
        window = self._first_window(task, data)
        if window:
            # The picture tells roughly where the first one is, so many twins can be tried.
            *_, (low, high, beginnings) = self._beginnings(task, left, len(data))
            window = max(low, window[0]), min(high, window[1])
            likely = list(beginnings)[:_MAX_BEGINNINGS_OF_TWO]
            for prefix, more in find_two(data, left, likely, self.crc, [window], self.deadline):
                yield combine(beginnings[prefix], more)
        _, reach = self._stream.along(data, _FRONT_STEP)
        windows = near_to_far(len(data) if reach is None else reach)[:_MAX_FINISH_WINDOWS]
        for more in find_deletions(
            data, left, zlib.crc32(self.name), self.crc, windows=windows, deadline=self.deadline
        ):
            yield combine(task.deletions, more)

    def _two_instead(self, task: Task, index: int) -> Iterator[Deletions]:
        """Replace one deletion by two that are close to it if all others are right.

        Only the bytes around it are looked at, because the CRC can be calculated forwards
        and backwards to there. So the size of the chunk does not matter.
        """
        others = task.deletions[:index] + task.deletions[index + 1 :]
        rest = Task(others, task.twins[:index] + task.twins[index + 1 :])
        data, left = remove(self.body, others), self._left(rest)
        if left < 2:
            return
        place = task.deletions[index][0] - sum(length for _, length in others[:index])
        low, high, beginnings = list(self._beginnings(rest, left, len(data)))[index]
        low, high = max(low, place - _REDO_BEFORE), min(high, place + _REDO_BEHIND)
        end = min(len(data), high + _REDO_BEFORE)
        needed = shift(self.crc ^ zlib.crc32(data[end:]), end - len(data))
        front = zlib.crc32(data[:low])
        here = {
            shift(prefix, low) ^ front: deletions
            for prefix, deletions in islice(beginnings.items(), _MOST_REDO_WORK // left)
        }
        near = data[low:end]
        window = 0, high - low
        for prefix, two in find_two(near, left, list(here), needed, [window], self.deadline):
            yield combine(here[prefix], tuple((low + offset, length) for offset, length in two))

    def _first_window(self, task: Task, data: bytes) -> Window | None:
        """Where the first of the missing pieces is according to the picture."""
        if self.layout is None:
            return None
        alarms = find_alarms(self._picture, data, self._checked(task))
        near = [*alarms.windows[:2], *alarms.far_windows[:1]]
        if not near:
            return None
        low, high = min(low for low, _ in near), max(high for _, high in near)
        return (low, high) if high - low <= _LONGEST_FIRST_WINDOW else near[0]

    def _beginnings(
        self, task: Task, left: int, size: int
    ) -> Iterator[tuple[int, int, dict[int, Deletions]]]:
        """Which CRC in front of the data stands for which choice of twins.

        Choosing a twin changes the CRC as if the bytes in front of the data were others.
        By how much depends on whether the last deletion is behind it or in front of it,
        so there is one answer for each stretch between the deletions.
        """
        effects = self._effects(task)
        most = _most_ranks([len(choices) for choices in effects])
        places = [0]
        gone = 0
        for offset, length in task.deletions:
            places.append(offset - gone)
            gone += length
        places.append(size)
        for index, (low, high) in enumerate(zip(places, places[1:], strict=False)):
            # The likely twins come first, so the sum of their ranks is limited.
            known: dict[int, tuple[int, Deletions]] = {zlib.crc32(self.name): (0, ())}
            for number, choices in enumerate(effects):
                in_front = number < index
                moved = [
                    (effect if in_front else shift(effect, left), deletion)
                    for effect, deletion in choices[: most + 1]
                ]
                known = {
                    crc ^ effect: (ranks + rank, (*before, deletion))
                    for crc, (ranks, before) in known.items()
                    for rank, (effect, deletion) in enumerate(moved[: most + 1 - ranks])
                }
            ordered = sorted(known.items(), key=lambda item: item[1][0])
            yield low, high, {crc: deletions for crc, (_, deletions) in ordered}
            if not left:
                return  # nothing more to delete, so all stretches are the same

    def _effects(self, task: Task) -> list[list[tuple[int, tuple[int, int]]]]:
        """What each twin changes in the CRC, seen from the start of the data."""
        result = []
        gone = 0
        for index, ((own, length), twins) in enumerate(
            zip(task.deletions, task.twins, strict=True)
        ):
            start = sum(task.deletions[index - 1]) if index else 0
            stop = len(self.body)
            if index + 1 < len(task.deletions):
                stop = task.deletions[index + 1][0]
            offsets = [offset for offset in twins if start <= offset <= stop - length]
            low, high = min(offsets), max(offsets) + length
            gone += length

            def crc_with(offset: int, low: int = low, high: int = high, cut: int = length) -> int:
                return zlib.crc32(self.body[low:offset] + self.body[offset + cut : high])

            normal = crc_with(own)
            result.append(
                [
                    (shift(crc_with(offset) ^ normal, gone - high), (offset, length))
                    for offset in offsets
                ]
            )
        return result

    def search(self, jobs: int, stopped: Callable[[], bool] = never) -> Search[Task, Deletions]:
        # Without a result, the path that calmed most of the picture is the best one.
        self.parts = jobs
        first = [(0.0, Task())]
        return Search(self, first, self.deadline, jobs, lambda task: task.points, stopped)
