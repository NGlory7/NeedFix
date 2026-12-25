"""Find junk that repeats itself: one byte, or two or three, again and again.

Compressed data looks like noise, so the same few bytes hardly ever follow each other several
times. Which bytes they are does not matter. Healthy data may repeat itself as well, above all
if it is hardly compressed. So a repeat is only taken for junk if all of them together are as
many bytes as there are too many, and if the checksum is right without them.
"""

import re
import zlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from needfix.deletions import Deletions, remove, with_removed
from needfix.edits import Edit, EditKind, Evidence
from needfix.formats.png import analyze

_REPEATS = (
    re.compile(rb"(.)\1\1\1", re.DOTALL),
    re.compile(rb"(.)(.)\1\2\1", re.DOTALL),
    re.compile(rb"(.)(.)(.)\1\2\3", re.DOTALL),
)
"""For units of one, two and three bytes. Each one has three bytes more than it needs, and in
noise that happens once in 16 million places."""
_MOST_RUNS = 80
_LARGEST_SURPLUS = 1500
_MOST_WORK = 2_000_000
_MOST_WAYS = 40
_PIECE, _SHORTER = 20.0, 9.0
"""What a piece costs, and what it costs that one of its bytes is no junk, in bits. By chance
the byte next to the junk goes on like it."""
_CLEAR = 4
_MOST_LEFT = 45
"""If not more bytes than that are left, a search for one or two other pieces can find them."""

type Stopped = Callable[[], bool]


@dataclass(frozen=True, slots=True)
class Run:
    """A stretch in which every byte is the same as the one a unit in front of it."""

    place: int
    length: int
    unit: int

    @property
    def end(self) -> int:
        return self.place + self.length

    @property
    def matches(self) -> int:
        """How many bytes are what the ones in front of them let expect."""
        return self.length - self.unit


def repeats(data: bytes, start: int, end: int) -> list[Run]:
    """The clearest repeats that do not overlap, in the order of their places."""
    found = []
    for unit, pattern in enumerate(_REPEATS, 1):
        place = start
        while match := pattern.search(data, place, end):
            last = match.end()
            while last < end and data[last] == data[last - unit]:
                last += 1
            found.append(Run(match.start(), last - match.start(), unit))
            place = last - unit + 1
    found.sort(key=lambda run: (-run.matches, run.unit))
    kept: list[Run] = []
    for run in found[: 4 * _MOST_RUNS]:
        if all(run.end <= other.place or other.end <= run.place for other in kept):
            kept.append(run)
    return sorted(kept[:_MOST_RUNS], key=lambda run: run.place)


def repeated_junk(data: bytes, stopped: Stopped) -> Deletions:
    """What can be left out of a file because it repeats itself, or nothing."""
    found: list[tuple[int, int]] = []
    for region in analyze(data).regions:
        if region.healthy or not region.surplus or region.surplus > _LARGEST_SURPLUS:
            continue
        raw = data[region.offset : region.offset + region.length]
        runs = repeats(raw, 0, len(raw))
        cuts = _right_ones(raw, runs, region.surplus, stopped) if runs else None
        if stopped():
            return ()
        if cuts is None:
            cuts = _clear_ones(runs, region.surplus)
        found += [(region.offset + place, length) for place, length in cuts]
    return tuple(found)


def _right_ones(
    raw: bytes, runs: Sequence[Run], surplus: int, stopped: Stopped
) -> Deletions | None:
    """The repeats without which the checksum of the chunk is right."""
    count = max(3, min(_MOST_WAYS, _MOST_WORK // (4 * len(runs) * surplus)))
    # For every number of bytes, the ways to leave out so many that are most likely junk.
    ways: dict[int, list[tuple[float, Deletions]]] = {0: [(0.0, ())]}
    for run in runs:
        if stopped():
            return None
        more: dict[int, list[tuple[float, Deletions]]] = {}
        for place, length, worth in _cuts_of(run):
            for gone, some in ways.items():
                if gone + length <= surplus:
                    new = [(value + worth, (*cuts, (place, length))) for value, cuts in some]
                    more.setdefault(gone + length, []).extend(new)
        for gone, some in more.items():
            both = sorted((*ways.get(gone, ()), *some), key=lambda way: -way[0])
            ways[gone] = both[:count]
    return next((cuts for _, cuts in ways.get(surplus, ()) if _is_right(raw, cuts)), None)


def _cuts_of(run: Run) -> Iterator[tuple[int, int, float]]:
    """What can be left out of a repeat, and how much speaks for it."""
    worth = 8.0 * run.matches - _PIECE
    yield run.place, run.length, worth
    yield run.place, run.length - 1, worth - _SHORTER
    if run.unit > 1:  # or else it does not matter which byte stays
        yield run.place + 1, run.length - 1, worth - _SHORTER
    yield run.place, run.length - 2, worth - 2 * _SHORTER


def _is_right(raw: bytes, cuts: Deletions) -> bool:
    chunk = remove(raw, cuts)
    length, name, crc = chunk[:4], chunk[4:-4], chunk[-4:]
    fits = len(chunk) >= 12 and int.from_bytes(length) == len(chunk) - 12
    return fits and zlib.crc32(name) == int.from_bytes(crc)


def _clear_ones(runs: Sequence[Run], surplus: int) -> Deletions:
    """Those that can hardly be anything but junk, if only a little more is left then.

    One or two pieces are found without that, and there the time is better spent."""
    if surplus <= _MOST_LEFT:
        return ()
    cuts = tuple((run.place, run.length) for run in runs if run.matches >= _CLEAR)
    left = surplus - sum(length for _, length in cuts)
    return cuts if 0 < left <= _MOST_LEFT else ()


def translated(edits: Iterable[Edit], left_out: Deletions) -> list[Edit]:
    """Edits of a file from which something was left out before, as edits of the whole file.
    What was left out is deleted there as well."""
    found: list[Edit] = []
    cuts: list[Edit] = []
    for edit in edits:
        place = with_removed(edit.offset, left_out)
        if edit.kind is EditKind.INSERT:
            found.append(replace(edit, offset=place))
        elif edit.kind is EditKind.DELETE:
            last = with_removed(edit.offset + edit.length - 1, left_out)
            cuts.append(replace(edit, offset=place, length=last + 1 - place))
        else:
            found += _by_bytes(edit, left_out)
    for offset, length in left_out:
        if not any(cut.offset <= offset < cut.offset + cut.length for cut in cuts):
            cuts.append(Edit.delete(offset, length, "junk", Evidence.CERTAIN))
    for cut in sorted(cuts, key=lambda cut: cut.offset):
        before = found[-1] if found else None
        touches = before and before.offset + before.length == cut.offset
        if before and touches and before.kind is cut.kind and before.reason == cut.reason:
            found[-1] = replace(before, length=before.length + cut.length)
        else:
            found.append(cut)
    return sorted(found, key=lambda edit: (edit.offset, edit.length))


def _by_bytes(edit: Edit, left_out: Deletions) -> list[Edit]:
    """A replacement, in parts if there was something between its bytes."""
    found: list[Edit] = []
    for number, value in enumerate(edit.data):
        place = with_removed(edit.offset + number, left_out)
        last = found[-1] if found else None
        if last and last.offset + last.length == place:
            found[-1] = replace(last, length=last.length + 1, data=last.data + bytes((value,)))
        else:
            found.append(replace(edit, offset=place, length=1, data=bytes((value,))))
    return found
