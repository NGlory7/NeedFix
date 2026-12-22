"""Repair a picture chunk that holds many pieces of junk.

The picture shows where junk is, one piece after the other and in any order. The CRC
finds the last pieces, and the checksum of the picture data proves the result.
"""

import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property

from needfix.crc import Deletions, LastDeletion, Window, combine, find_deletions, remove, shift
from needfix.formats.png_picture import Layout
from needfix.formats.png_search import LENGTHS, Picture, find_alarms, guesses
from needfix.formats.png_stream import Header, StreamCheck
from needfix.search import Search, Step

_NEAR = 8 * 1024
_FRONT_STEP = 16 * 1024
_MAX_WINDOWS = 24
_MAX_GUESSES = 12
_TWIN_REACH = 96
_MAX_COMBINATIONS = 10_000
_MAX_FINISHED_TWINS = 12
_MAX_FINISH_WINDOWS = 2

# A path is good when few deletions make much of the picture calm.
_COST_OF_DELETION = 5.0
_POINTS_PER_COST = 20.0
_COST_OF_LATER_WINDOW = 0.3
_COST_OF_LONG_JUNK = 8.0
_COST_OF_LATER_GUESS = 0.1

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
    layout: Layout
    front: bytes
    body: bytes
    surplus: int
    name: bytes
    crc: int
    deadline: float

    def __getstate__(self) -> dict[str, object]:
        # What is unpacked already stays in its process.
        return {k: v for k, v in self.__dict__.items() if k not in ("_picture", "_stream")}

    @cached_property
    def _picture(self) -> Picture:
        """The picture in front of the chunk."""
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
        if task.only_finish:
            return Step(self._results(self._last_two(task, data)), [])
        if task.window is None:
            return self._continue(task, data)
        tasks = []
        for rank, new in enumerate(self._guess(task, data, task.window)):
            tasks.append((new.cost + rank * _COST_OF_LATER_GUESS, new))
        return Step([], tasks)

    def _guess(self, task: Task, data: bytes, window: Window) -> Iterator[Task]:
        """The best deletions in the window, with their twins."""
        groups: list[tuple[int, float, list[int]]] = []
        for guess in guesses(self._picture, data, window, task.lengths, self.deadline):
            if guess.gain <= 0:
                break
            for length, _, offsets in groups:
                if guess.length == length and abs(guess.offset - offsets[0]) < _TWIN_REACH:
                    offsets.append(guess.offset)
                    break
            else:
                groups.append((guess.length, guess.gain, [guess.offset]))
        for length, gain, offsets in groups[:_MAX_GUESSES]:
            yield task.with_deletion(offsets, length, gain)
            for offset in offsets[1:_MAX_FINISHED_TWINS]:
                twin = task.with_deletion([offset], length, gain)
                yield replace(twin, only_finish=True)

    def _continue(self, task: Task, data: bytes) -> Step[Task, Deletions]:
        """Let the CRC find the last deletions, and prepare guesses if there are more."""
        left = len(data) - (len(self.body) - self.surplus)
        gone = sum(length for _, length in task.deletions)
        checked = sum(task.deletions[-1]) - gone if task.deletions else 0
        alarms = find_alarms(self._picture, data, checked)
        results = self._results(self._last_one(task, data, left))
        results += self._results(self._last_two(task, data))
        tasks = []
        for rank, window in enumerate(alarms.windows[:_MAX_WINDOWS]):
            for kind, lengths in enumerate(LENGTHS):
                lengths = range(lengths.start, min(lengths.stop, left + 1))
                if lengths:
                    extra = rank * _COST_OF_LATER_WINDOW + kind * _COST_OF_LONG_JUNK
                    guess = Task(task.deletions, task.twins, task.points, window, lengths)
                    tasks.append((task.cost + extra, guess))
        return Step(results, tasks)

    def _results(self, found: Iterator[Deletions]) -> list[Deletions]:
        """The deletions that leave a picture. The CRC alone may be right by accident."""
        return [
            deletions
            for deletions in dict.fromkeys(found)
            if self._stream.copy().feed(remove(self.body, deletions))
        ]

    def _last_one(self, task: Task, data: bytes, left: int) -> Iterator[Deletions]:
        """Finish with one more deletion, or none, whichever twins are right."""
        last = LastDeletion(data, left, self.crc)
        for low, high, beginnings in self._beginnings(task, left, len(data)):
            for prefix, more in last.find(beginnings.keys(), low, high):
                chosen = beginnings[prefix]
                yield combine(chosen, more) if more else chosen

    def _last_two(self, task: Task, data: bytes) -> Iterator[Deletions]:
        """Finish with two more deletions if all others are exactly right."""
        left = len(data) - (len(self.body) - self.surplus)
        _, reach = self._stream.along(data, _FRONT_STEP)
        windows = near_to_far(len(data) if reach is None else reach)[:_MAX_FINISH_WINDOWS]
        for more in find_deletions(
            data, left, zlib.crc32(self.name), self.crc, windows=windows, deadline=self.deadline
        ):
            yield combine(task.deletions, more)

    def _beginnings(
        self, task: Task, left: int, size: int
    ) -> Iterator[tuple[int, int, dict[int, Deletions]]]:
        """Which CRC in front of the data stands for which choice of twins.

        Choosing a twin changes the CRC as if the bytes in front of the data were others.
        By how much depends on whether the last deletion is behind it or in front of it,
        so there is one answer for each stretch between the deletions.
        """
        effects = self._effects(task)
        most = int(_MAX_COMBINATIONS ** (1 / max(1, len(effects))))
        places = [0]
        gone = 0
        for offset, length in task.deletions:
            places.append(offset - gone)
            gone += length
        places.append(size)
        for index, (low, high) in enumerate(zip(places, places[1:], strict=False)):
            beginnings: dict[int, Deletions] = {zlib.crc32(self.name): ()}
            for number, choices in enumerate(effects):
                in_front = number < index
                moved = [
                    (effect if in_front else shift(effect, left), deletion)
                    for effect, deletion in choices[:most]
                ]
                beginnings = {
                    crc ^ effect: (*before, deletion)
                    for crc, before in beginnings.items()
                    for effect, deletion in moved
                }
            yield low, high, beginnings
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

    def search(self, jobs: int) -> Search[Task, Deletions]:
        # Without a result, the path that calmed most of the picture is the best one.
        return Search(self, [(0.0, Task())], self.deadline, jobs, lambda task: task.points)
