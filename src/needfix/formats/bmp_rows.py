"""Find junk between the rows of a picture that is not compressed.

Behind a piece of junk all bytes stand a few places too far on. But the rows there are shifted
like the ones above them, so they fit to each other again. Only one row length behind the piece
shows it: there every byte fits to the row above if the piece is left out, and does not if it
stays. So for every place and every length it can be said how much the picture gains, and that
does not depend on the other pieces. How many bytes there are too many is known. The pieces
that gain most and together have as many bytes are the junk.
"""

import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import accumulate
from operator import sub
from statistics import median

from PIL import Image, ImageChops, ImageMath

from needfix.deletions import Deletions
from needfix.formats.bmp import Info
from needfix.search import never

LONGEST_JUNK = 64
"""Longer pieces are only found if there is no other one."""
_MOST_GONE = 2048
"""If there are more bytes too many, something was hidden behind the picture."""
_SCALE = 6
_SCALED = bytes(min(255, _SCALE * value) for value in range(256))
"""Weights are bytes, so small differences are made larger first."""
_CAPPED = bytes(min(value, 24) for value in range(256))
"""An edge in the picture may be of any height, so it counts no more than that."""
_CALM = 0.5
"""Added to what is usual, for otherwise nothing could differ in a plain area."""
_AREAS, _ROWS_OF_AN_AREA = 32, 8
_PARTS = 32
"""The gain is worked out for so many places in a row at first, and then exactly near them."""
_BLOCK = 1 << 21
"""So many bytes are looked at in one go."""
_PIECE, _PIECE_AND_MORE = 160.0, 0.1
"""What a piece of junk costs, also as a share of what a row usually costs."""
_SHORT = 2.0
"""Slanted lines also fit better after a small shift, so short pieces need more evidence."""
_LONG = 1.5
_TEXTURE = 1.3
"""So much more than usual a row may cost without being suspicious."""
_REST = 2.0
"""How much it speaks against a piece that the bytes behind it do not fit without it either."""
_ALONE = 0.3
_HIDDEN = 0.2
"""What bytes behind the picture cost that the header does not know of, in pieces."""
_DOUBT = 3.0
_ROWS_BEHIND = 4
_SHARE = 0.3
_MOST_WAYS = 40
_MOST_CUTS = 2000
_MOST_SECONDS_MORE = 1.0
"""Pieces that were found just before the end of the time can still be put together."""
_MOST_NEIGHBOURS = 12
_MOST_IN_A_ROW = 3
_MOST_BEHIND = 10.0
"""So many pieces less than the best way another one may gain to be followed."""


@dataclass(frozen=True, slots=True)
class Way:
    """The places are counted from the first pixel in the damaged file."""

    deletions: Deletions
    trailing: int
    """Bytes behind the picture."""
    finished: bool
    clear: bool = True
    """Whether nothing in the picture looks like more junk if there are bytes behind it."""


@dataclass(frozen=True, slots=True)
class Piece:
    """Bytes that may be junk, counted from the first pixel."""

    place: int
    length: int
    gain: float
    """What speaks for it, without what a piece costs."""

    @property
    def end(self) -> int:
        return self.place + self.length


type _Chain = tuple[_Chain, Piece] | None
type _Chains = dict[int, tuple[float, _Chain]]
"""For every number of bytes left out the best pieces and what they gain."""


def shades(info: Info) -> bytes | None:
    """What to compare instead of a byte that stands for one or more colours."""
    if info.depth > 8:
        return None
    colours = [info.palette[i : i + 3] for i in range(0, len(info.palette), 4)]
    bright = [(c[0] + 5 * c[1] + 2 * c[2]) // 8 if len(c) == 3 else 0 for c in colours]
    bright += [0] * (256 - len(bright))
    pixels, mask = 8 // info.depth, (1 << info.depth) - 1
    return bytes(
        sum(bright[value >> shift & mask] for shift in range(0, 8, info.depth)) // pixels
        for value in range(256)
    )


def _pieces_in(chain: _Chain) -> list[Piece]:
    found = []
    while chain:
        chain, cut = chain
        found.append(cut)
    return found[::-1]


def _picture(rows: bytes, width: int) -> Image.Image:
    return Image.frombytes("L", (width, len(rows) // width), rows)


def _weights(above: bytes, rows: bytes, stride: int) -> bytes:
    """For every byte what a difference to the one above it counts there.

    Where the picture is calm, small differences say more than large ones in a pattern.
    """
    usual = ImageChops.difference(_picture(above, stride), _picture(rows, stride)).convert("F")
    height = len(rows) // stride
    areas = min(_AREAS, max(1, stride // 8)), max(1, height // _ROWS_OF_AN_AREA)
    small = usual.resize(areas, Image.Resampling.BOX)
    factors = small.point(lambda value: value * 1.0 + _CALM)
    weights = ImageMath.lambda_eval(
        lambda of: of["min"](of["calm"] * 255 / of["usual"], 255), usual=factors, calm=_CALM
    )
    large = weights.resize((stride, height), Image.Resampling.BILINEAR)
    whole: bytes = large.convert("L").tobytes()
    return whole


class Rows:
    def __init__(self, data: bytes, info: Info, stopped: Callable[[], bool]) -> None:
        table = shades(info)
        surplus = len(data) - info.size
        self._data = data[: info.size + min(surplus, _MOST_GONE)]
        if table:
            self._data = self._data.translate(table)
        self._stride, self._height, self._size = info.stride, info.height, info.size
        self._most = len(self._data) - info.size
        self._expected = surplus - info.extra
        self.stopped = stopped
        """Tells that nobody waits any more. Every question may bring its own."""
        self._share = 1.0
        self._parts = min(_PARTS, info.stride)
        self._rows = max(1, _BLOCK // info.stride)
        """So many rows are looked at in one go."""
        self._weights = bytes(info.stride)
        self._usual = self._weigh()
        """What a row usually costs."""
        self._piece = _PIECE + _PIECE_AND_MORE * self._usual
        self.is_ready = not stopped()
        """Whether all rows were weighed, so that this can be used again."""
        self._found: list[Piece] = []
        self._next = 0, 0
        """Where the search for pieces goes on: the row, and the number of the length."""

    def _weigh(self) -> float:
        """Set the weight of every byte, and return what a row usually costs."""
        stride, parts = self._stride, self._parts
        weights, costs = [], [0.0]
        for first in range(1, self._height, self._rows):
            if self.stopped():
                break
            last = min(self._height, first + self._rows)
            begin, end = first * stride, last * stride
            above, rows = self._data[begin - stride : end - stride], self._data[begin:end]
            weights.append(_weights(above, rows, stride))
        whole = b"".join(weights)
        whole = whole[:stride] + whole or b"\xff"
        self._weights = whole.ljust(len(self._data), whole[-1:])
        for first in range(1, self._height, self._rows):
            if self.stopped():
                break
            rows_of = self._sums(first, min(self._height, first + self._rows), 0)
            costs += [sum(rows_of[i : i + parts]) for i in range(0, len(rows_of), parts)]
        return median(costs)

    def _costs(self, begin: int, end: int, gone: int) -> bytes:
        """How badly every byte fits to the one above it, if so many were left out between."""
        first, last = max(begin, self._stride + gone), min(end, len(self._data))
        if last <= first:
            return bytes(end - begin)
        size, above = last - first, first - self._stride - gone
        one, other = self._data[first:last], self._data[above : above + size]
        difference = ImageChops.difference(_picture(one, size), _picture(other, size))
        scaled = _picture(difference.tobytes().translate(_SCALED), size)
        weights = _picture(self._weights[first:last], size)
        costs = ImageChops.multiply(scaled, weights).tobytes().translate(_CAPPED)
        return bytes(first - begin) + costs + bytes(end - last)

    def _sums(self, first: int, last: int, gone: int) -> list[float]:
        """The costs of these rows, each in a few equal parts."""
        stride, parts = self._stride, self._parts
        costs = _picture(self._costs(first * stride + gone, last * stride + gone, gone), stride)
        small = costs.convert("F").resize((parts, last - first), Image.Resampling.BOX)
        size = stride / parts
        return [size * value for value in memoryview(small.tobytes()).cast("f")]

    def _price(self, length: int) -> float:
        price = self._piece * (1 + _SHORT / length)
        if length > LONGEST_JUNK:
            # Whole rows can be left out, and then what they usually cost is no evidence.
            price += _LONG * self._usual * length / self._stride
        return price

    def _evidence(self, before: float, after: float, rows: float = 1.0) -> float:
        """What speaks for a piece if the bytes behind it cost so much with it and without it.

        At an edge in the picture nothing fits to the row above, and by chance some shift is
        always a little better. Behind junk everything fits as usual if it is left out.
        """
        gain = before - after
        if gain <= 0:
            return gain
        rest = max(0.0, after - _TEXTURE * rows * self._usual)
        return gain * gain / (gain + _REST * rest)

    def find(self) -> Way:
        cuts, finished = self.pieces()
        way = self.best(cuts)
        return replace(way, finished=finished and not self.stopped())

    def best(self, cuts: Sequence[Piece]) -> Way:
        """The pieces that are most likely the junk."""
        chains = self._chains(cuts)
        tail = [0, *accumulate(self._costs(self._size, len(self._data), 0))]

        def cost(gone: int) -> float:
            value, chain = chains[gone]
            pieces = len(_pieces_in(chain))
            if gone != self._expected:
                # Then the number of bytes does not speak for these pieces.
                value -= self._piece * (_HIDDEN + pieces)
            elif pieces == 1:  # for one piece of just this length, less has to speak
                value += _ALONE * self._piece
            return tail[gone] - value

        gone = min(chains, key=lambda gone: (cost(gone), -gone))
        found = self._settled(_pieces_in(chains[gone][1]))
        doubt = any(cut.gain > _DOUBT * self._piece and cut.place < self._size for cut in cuts)
        clear = gone == self._expected or not (doubt or self._goes_on(tail))
        return Way(found, gone, True, clear)

    def _goes_on(self, tail: Sequence[float]) -> bool:
        """Whether the bytes behind the picture look like more rows of it."""
        size = min(self._most, _ROWS_BEHIND * self._stride)
        return size > 0 and tail[size] / size < 2 * self._usual / self._stride + 1

    def ways_at(self, place: int, cuts: Sequence[Piece]) -> list[Deletions]:
        """The best pieces for every number of bytes that may be left out up to a place, those
        with which the picture fits best first."""
        front = self._chains([cut for cut in cuts if cut.place < place])
        behind = self._chains([cut for cut in cuts if cut.place >= place])
        found = []
        for gone, (value, chain) in front.items():
            for more in {self._expected - gone, 0}:
                if more in behind:
                    # Bytes that are left over are behind the picture, which is less likely.
                    left = self._expected - gone - more
                    other, rest = behind[more]
                    whole = value + other - (left != 0) * 2 * self._piece
                    found.append((whole, [*_pieces_in(chain), *_pieces_in(rest)]))
        found.sort(key=lambda one: -one[0])
        return [self._settled(pieces) for _, pieces in found[:_MOST_WAYS]]

    def pieces(self, *, careful: bool = True) -> tuple[list[Piece], bool]:
        """All pieces that may be junk, in the order of their places, and whether the time was
        enough. If not, the next call goes on where this one has ended. Together with a person,
        less has to speak for a piece."""
        self._share = 1.0 if careful else _SHARE
        lengths = [*range(1, min(self._most, LONGEST_JUNK) + 1)]
        lengths += [n for n in [self._expected] if LONGEST_JUNK < n <= self._most]
        begin, skipped = self._next
        for first in range(begin, self._height, self._rows):
            last = min(self._height, first + self._rows)
            stays = [0.0, *accumulate(self._sums(first, last + 2 + self._most // self._stride, 0))]
            for number in range(skipped, len(lengths)):
                self._found += self._cuts_of(lengths[number], first, last, stays)
                self._next = first, number + 1
                if self.stopped():
                    return self._best(self._found), False
            skipped = 0
            self._next = first + self._rows, 0
        return self._best(self._found), True

    def _best(self, cuts: list[Piece]) -> list[Piece]:
        best = sorted(cuts, key=lambda cut: self._price(cut.length) - cut.gain)
        return sorted(best[:_MOST_CUTS], key=lambda cut: (cut.place, cut.length))

    def _cuts_of(
        self, length: int, first: int, last: int, stays: Sequence[float]
    ) -> Iterator[Piece]:
        """The best place in each of these rows for a piece of this length, if it gains."""
        parts, size = self._parts, self._stride / self._parts
        leaves = [0.0, *accumulate(self._sums(first, last + 1, length))]
        whole, share = divmod(length / size, 1)
        count = (last - first) * parts
        ends = stays[parts + int(whole) :]
        ends = [a + share * (b - a) for a, b in zip(ends, ends[1:], strict=False)]
        before = map(sub, ends[:count], stays)
        gains = [*map(sub, before, map(sub, leaves[parts:], leaves))]
        free = _ALONE if length == self._expected else _HIDDEN
        lowest = self._share * (self._price(length) - free * self._piece)
        for row in range(last - first):
            of_row = gains[row * parts : (row + 1) * parts]
            best = max(of_row)
            if best > lowest / 2:
                near = (first + row) * self._stride + round(of_row.index(best) * size)
                cut = self._exact(near, length, int(size) + 1)
                if cut.gain > lowest:
                    yield cut

    def _exact(self, near: int, length: int, far: int) -> Piece:
        """The best place not farther away than that."""
        stride = self._stride
        low = max(0, near - far)
        high = max(low + 1, min(near + far, len(self._data) - length))
        gain = sum(self._costs(low, low + length + stride, 0))
        gain -= sum(self._costs(low + length, low + length + stride, length))
        behind = length + stride
        steps = zip(
            self._costs(low, high, 0),
            self._costs(low + behind, high + behind, 0),
            self._costs(low + length, high + length, length),
            self._costs(low + behind, high + behind, length),
            strict=True,
        )
        gains = [*accumulate((b - a + c - d for a, b, c, d in steps), initial=gain)]
        best = max(gains)
        place = low + gains.index(best)
        after = sum(self._costs(place + length, place + behind, length))
        return Piece(place, length, self._evidence(best + after, after))

    def _chains(self, cuts: Sequence[Piece]) -> _Chains:
        """The best pieces for every number of bytes that they may have together."""
        done: _Chains = {0: (0.0, None)}
        open_: list[tuple[Piece, _Chains]] = []
        limit = time.monotonic() + _MOST_SECONDS_MORE
        for cut in cuts:
            if time.monotonic() > limit and self.stopped():
                break
            still = []
            for other, chains in open_:
                if other.end + self._stride <= cut.place:
                    self._merge(done, chains)
                else:
                    still.append((other, chains))
            open_ = still
            own: _Chains = {}
            self._extend(own, done, cut)
            near = [pair for pair in open_ if pair[0].end <= cut.place]
            near.sort(key=lambda pair: self._price(pair[0].length) - pair[0].gain)
            for _, chains in near[:_MOST_NEIGHBOURS]:
                self._extend(own, chains, cut)
            if own:
                open_.append((cut, own))
        for _, chains in open_:
            self._merge(done, chains)
        return done

    def _extend(self, own: _Chains, chains: _Chains, cut: Piece) -> None:
        gains: dict[tuple[Piece, ...], float] = {}
        lowest = max(value for value, _ in chains.values()) - _MOST_BEHIND * self._piece
        for gone, (value, chain) in chains.items():
            new = gone + cut.length
            if new > self._most or value < lowest:
                continue
            if cut.place - gone >= self._size:  # that is behind the picture
                continue
            # What a piece gains depends on the other ones in the row length in front of it.
            near: tuple[Piece, ...] = ()
            rest = chain
            while rest and rest[1].end + self._stride > cut.place:
                near = (rest[1], *near)
                rest = rest[0]
            if len(near) >= _MOST_IN_A_ROW:
                continue
            if near not in gains:
                gain = self._worth([*near, cut]) - self._worth(near) if near else cut.gain
                gains[near] = gain - self._price(cut.length)
            if new not in own or own[new][0] < value + gains[near]:
                own[new] = value + gains[near], (chain, cut)

    @staticmethod
    def _merge(chains: _Chains, more: _Chains) -> None:
        for gone, pair in more.items():
            if gone not in chains or chains[gone][0] < pair[0]:
                chains[gone] = pair

    def _worth(self, cuts: Sequence[Piece]) -> float:
        """What speaks for pieces that stand close to each other."""
        end = cuts[-1].end + self._stride
        before = sum(self._costs(cuts[0].place, end, 0))
        after = before - self._gain_of(cuts)
        return self._evidence(before, after, (end - cuts[0].place) / self._stride)

    def _gain_of(self, cuts: Sequence[Piece]) -> float:
        """How much better the picture fits without pieces that stand close to each other."""
        end = cuts[-1].end + self._stride
        gain = float(sum(self._costs(cuts[0].place, end, 0)))
        starts = [-len(self._data), *(cut.end for cut in cuts)]
        ends = [*(cut.place for cut in cuts[1:]), end]
        for number, high in enumerate(ends, 1):
            gone, behind = 0, high
            # Up to a row length behind each piece, the byte above is one in front of it.
            for other in range(number, -1, -1):
                low = max(starts[number], starts[other] + self._stride + gone)
                if low < behind:
                    gain -= sum(self._costs(low, behind, gone))
                    behind = low
                if other:
                    gone += cuts[other - 1].length
        return gain

    def _settled(self, cuts: list[Piece]) -> Deletions:
        """The places of pieces that stand close to each other depend on each other."""
        size = max(1, self._stride // self._parts)
        for number in range(len(cuts)):
            first = last = number
            while first and cuts[first].place < cuts[first - 1].end + self._stride:
                first -= 1
            while last + 1 < len(cuts) and cuts[last + 1].place < cuts[last].end + self._stride:
                last += 1
            if first == last:
                continue
            for step in (size, max(1, size // 8), 1):
                self._move(cuts, number, first, last, step)
        return tuple((cut.place, cut.length) for cut in cuts)

    def _move(self, cuts: list[Piece], number: int, first: int, last: int, step: int) -> None:
        cut = cuts[number]
        low = cuts[number - 1].end if number else 0
        high = (cuts[number + 1].place if number + 1 < len(cuts) else len(self._data)) - cut.length
        # What begins behind the last pixel is not in the picture.
        high = min(high, self._size + sum(before.length for before in cuts[:number]) - 1)
        far = self._stride if step * self._parts >= self._stride else 8 * step
        window = min(cuts[first].place, cut.place - far), cuts[last].end + self._stride + far
        best = None
        for place in range(cut.place - far, cut.place + far + 1, step):
            if low <= place <= high:
                cuts[number] = Piece(place, cut.length, cut.gain)
                gain = self._gain_of(cuts[first : last + 1])
                gain -= sum(self._costs(cuts[first].place, cuts[last].end + self._stride, 0))
                gain -= sum(self._costs(window[0], cuts[first].place, 0))
                gain -= sum(self._costs(cuts[last].end + self._stride, window[1], 0))
                if best is None or gain > best[0]:
                    best = gain, place
        cuts[number] = Piece(best[1], cut.length, cut.gain) if best else cut


def find_junk(data: bytes, info: Info, stopped: Callable[[], bool] = never) -> Way:
    """What to delete between the rows of a picture. `data` starts with the first pixel."""
    surplus = len(data) - info.size
    if surplus <= 0:
        return Way((), max(0, surplus), True)
    way = Rows(data, info, stopped).find()
    gone = sum(length for _, length in way.deletions)
    return Way(way.deletions, surplus - gone, way.finished, way.clear)
