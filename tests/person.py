"""Somebody who knows how the picture should look, and only uses what the screen offers.

A real person does not see the original and may do worse.
"""

import io
import random
import time
from dataclasses import dataclass, field
from itertools import accumulate

from PIL import Image, ImageChops

from needfix.formats.jpeg import read_frame, segments
from needfix.session import Phase

_VISIBLE = 7
"""A square whose mean differs by more shades than this looks wrong."""
_NEXT, _WRONG_OF_THEM = 12, 7
_MOST_EXTRAS = 3


def settled(session, seconds=60):
    """The view as soon as the engine has nothing more to do."""
    end = time.monotonic() + seconds
    view = session.view()
    while view.phase is Phase.WORKING and time.monotonic() < end:
        view = session.wait(view.version, 1)
    assert view.phase is not Phase.WORKING
    return view


@dataclass
class Person:
    session: object
    original: bytes
    seed: int = 0
    aim: float = 1 / 12
    """How far beside the place the person points, as a share of the width."""
    tries: int = 3
    questions: int = 0
    extras: int = 0
    waits: list[float] = field(default_factory=list)
    ranks: list[int] = field(default_factory=list)
    asked_well: list[bool] = field(default_factory=list)
    """Whether one of the choices is right when the engine asks on its own."""
    junk: tuple = ()
    """Where the junk really is. The person does not use it."""
    regretted: set = field(default_factory=set)
    """Cuts that were taken back, so they must have been wrong."""

    def __post_init__(self):
        frame = read_frame(segments(self.original)[0])
        self.unit, self.across = frame.unit, frame.across
        with Image.open(io.BytesIO(self.original)) as image:
            self.right = image.convert("RGB")
        self.random = random.Random(self.seed)

    def first_wrong(self, extra=None):
        """The first square, row by row, from which on the picture looks wrong."""
        seen = Image.open(io.BytesIO(self.session.picture(extra, width=10**6))).convert("RGB")
        assert seen.size == self.right.size
        size = -(-seen.width // self.unit[0]), -(-seen.height // self.unit[1])
        whole = size[0] * self.unit[0], size[1] * self.unit[1]
        squares = [
            image.crop((0, 0, *whole)).resize(size, Image.Resampling.BOX)
            for image in (self.right, seen)
        ]
        bands = [band.tobytes() for band in ImageChops.difference(*squares).split()]
        wrong = [max(values) > _VISIBLE for values in zip(*bands, strict=True)]
        sums = [0, *accumulate(wrong)]
        for place, is_wrong in enumerate(wrong):
            behind = min(len(wrong), place + _NEXT)
            if is_wrong and sums[behind] - sums[place] >= _WRONG_OF_THEM:
                return place
        return None

    def is_wrong(self, extra=None):
        return self.first_wrong(extra) is not None

    def point(self, view, place):
        """Click at a square, more or less."""
        far = round(self.aim * self.across)
        place += self.random.randint(-far, far) if far else 0
        place = max(0, min(place, self.across * -(-self.right.height // self.unit[1]) - 1))
        row, column = divmod(place, self.across)
        x = min(self.right.width - 1, column * self.unit[0] + self.unit[0] // 2)
        y = min(self.right.height - 1, row * self.unit[1] + self.unit[1] // 2)
        begin = time.monotonic()
        self.session.look_at(view.version, y, x)
        view = settled(self.session)
        self.waits.append(time.monotonic() - begin)
        return view

    def choose(self, view, place):
        """Take the choice with which the picture is right for the longest stretch."""
        best = None
        for rank, choice in enumerate(view.choices, 1):
            if (choice.offset, choice.length) in self.regretted:
                continue
            wrong = self.first_wrong((choice.offset, choice.length))
            until = float("inf") if wrong is None else wrong
            if until >= place + 4 and (best is None or until > best[0]):
                best = until, rank, choice
        if best is None:
            return None
        _, rank, choice = best
        self.ranks.append(rank)
        begin = time.monotonic()
        self.session.cut(view.version, choice.offset, choice.length)
        view = settled(self.session)
        self.waits.append(time.monotonic() - begin)
        return view

    def finish(self, seconds=120):
        """Repair until nothing looks wrong any more or nothing helps."""
        end = time.monotonic() + seconds
        view = settled(self.session)
        taken_back = False
        while time.monotonic() < end and view.can_guess:
            place = self.first_wrong()
            if place is None:
                # The engine may still know of something that is not to be seen.
                harmless = [c for c in view.choices if not self.is_wrong((c.offset, c.length))]
                if not harmless or self.extras == _MOST_EXTRAS:
                    break
                self.extras += 1
                self.session.cut(view.version, harmless[0].offset, harmless[0].length)
                view = settled(self.session)
                continue
            if view.choices:
                near = (abs(c.offset - j.offset) <= 40 for c in view.choices for j in self.junk)
                self.asked_well.append(any(near))
            better = self.choose(view, place) if view.choices else None
            for _ in range(self.tries):
                if better:
                    break
                self.questions += 1
                view = self.point(view, place)
                better = self.choose(view, place)
            if better:
                view, taken_back = better, False
                continue
            row = place // self.across * self.unit[1]
            near = [
                (abs(cut.row - row), index)
                for index, cut in enumerate(view.cuts)
                if not cut.final and cut.row is not None and -80 <= cut.row - row <= 32
            ]
            if not near or taken_back:
                break
            taken_back = True
            cut = view.cuts[min(near)[1]]
            self.regretted.add((cut.offset, cut.length))
            self.session.put_back(view.version, min(near)[1])
            view = settled(self.session)
        return view
