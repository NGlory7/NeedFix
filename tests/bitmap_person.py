"""Somebody who knows how the pictures of a GIF or BMP file should look.

They only use what the screen offers: they turn the pages, point roughly at the first place
that looks wrong, and compare the parts of the picture that the choices show. A real person
does not see the original and may do worse.
"""

import io
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import accumulate

from person import settled
from PIL import Image, ImageChops

from needfix.formats import bmp_repair, gif_repair
from needfix.identify import FileType

_SQUARE = 8
_VISIBLE = 7
"""A square whose mean differs by more shades than this looks wrong."""
_NEXT, _WRONG_OF_THEM = 12, 7


class Pages:
    """The pictures of a healthy file, each one alone. They are only painted when they are
    needed, because an animation may have hundreds of them."""

    def __init__(self, kind, data):
        repair: Callable = (gif_repair if kind is FileType.GIF else bmp_repair).repair_with_puzzle
        self._pages = repair(data, time.monotonic() + 60, 1)[1].pages
        self._latest = -1, None

    def __len__(self):
        return len(self._pages)

    def __getitem__(self, number):
        if self._latest[0] != number:
            self._latest = number, self._pages[number].image(()).convert("RGB")
        return self._latest[1]


def _wrong_squares(right, seen):
    """For every square, row by row, whether it looks wrong, and how many there are in a row."""
    size = tuple(-(-side // _SQUARE) for side in right.size)
    whole = 0, 0, size[0] * _SQUARE, size[1] * _SQUARE
    small = [image.crop(whole).resize(size, Image.Resampling.BOX) for image in (right, seen)]
    bands = [band.tobytes() for band in ImageChops.difference(*small).split()]
    return [max(values) > _VISIBLE for values in zip(*bands, strict=True)], size[0]


@dataclass
class BitmapPerson:
    session: object
    right: Pages
    where: tuple
    """In which of the pictures there is junk. The others are not looked at."""
    seed: int = 0
    aim: float = 1 / 12
    """How far beside the place the person points, as a share of the width."""
    tries: int = 3
    questions: int = 0
    waits: list = field(default_factory=list)
    ranks: list = field(default_factory=list)

    def __post_init__(self):
        self.random = random.Random(self.seed)

    def seen(self, extra=None, zoom=None):
        left, top, columns, rows = zoom or (0, 0, None, None)
        data = self.session.picture(extra, top, rows, 10**6, left, columns)
        return Image.open(io.BytesIO(data)).convert("RGB")

    def turned_to(self, number):
        """The view of this picture, or None if the repair has lost it."""
        view = settled(self.session)
        if view.page is None:
            return view if number == 0 else None
        if number >= view.page[1]:
            return None
        if view.page[0] != number:
            self.session.turn_to(view.version, number)
            view = settled(self.session)
        return view

    def share(self):
        """How much of the pictures with junk looks right."""
        shares = []
        for number in self.where:
            view, right = self.turned_to(number), self.right[number]
            shares.append(0.0)
            if view and view.size == right.size:
                wrong, _ = _wrong_squares(right, self.seen())
                shares[-1] = 1 - sum(wrong) / len(wrong)
        return sum(shares) / len(shares) if shares else 1.0

    def first_wrong(self, right, below=0):
        """The first square, row by row, where the picture looks wrong."""
        wrong, across = _wrong_squares(right, self.seen())
        wrong[: below * across] = [False] * min(len(wrong), below * across)
        sums = [0, *accumulate(wrong)]
        for place, is_wrong in enumerate(wrong):
            behind = min(len(wrong), place + _NEXT)
            if is_wrong and sums[behind] - sums[place] >= min(_WRONG_OF_THEM, across):
                return divmod(place, across)
        return None

    def point(self, view, place):
        width, height = view.size
        far = round(self.aim * width)
        row = place[0] * _SQUARE + _SQUARE // 2 + self.random.randint(0, _SQUARE)
        column = place[1] * _SQUARE + _SQUARE // 2 + self.random.randint(-far, far)
        begin = time.monotonic()
        row, column = max(0, min(row, height - 1)), max(0, min(column, width - 1))
        self.session.look_at(view.version, row, column)
        view = settled(self.session)
        self.waits.append(time.monotonic() - begin)
        return view

    def choose(self, view, right):
        """Take the choice that looks best where the page shows it, if it is better than now."""
        if not view.choices or view.zoom is None:
            return None
        left, top, columns, rows = view.zoom
        part = right.crop((left, top, left + columns, top + rows))

        def errors(extra=None):
            return sum(_wrong_squares(part, self.seen(extra, view.zoom))[0])

        found = [errors((choice.offset, choice.length)) for choice in view.choices]
        best = min(found)
        if best >= errors():
            return None
        rank = found.index(best)
        self.ranks.append(rank + 1)
        begin = time.monotonic()
        self.session.cut(view.version, view.choices[rank].offset, view.choices[rank].length)
        view = settled(self.session)
        self.waits.append(time.monotonic() - begin)
        return view

    def finish(self, most=20, seconds=120):
        """Go through all pictures, and point at what looks wrong until nothing helps."""
        end = time.monotonic() + seconds
        for number in self.where:
            view, right, failed = self.turned_to(number), self.right[number], 0
            if view is None:
                break
            below = 0
            while view.can_guess and view.size == right.size and failed < self.tries:
                if self.questions >= most or time.monotonic() > end:
                    return settled(self.session)
                place = self.first_wrong(right, below)
                if place is None:
                    break
                self.questions += 1
                better = self.choose(view, right) if view.choices else None
                if better is None:
                    view = self.point(view, place)
                    better = self.choose(view, right)
                # Nobody points at the same place again if it did not help.
                failed, below = (0, 0) if better else (failed + 1, place[0] + 3)
                view = better or view
        return settled(self.session)
