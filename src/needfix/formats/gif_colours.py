"""Find junk among the colours of a GIF.

Every place gives a list of colours of the right length, so the picture has to tell which one
is right. Where the pixels next to each other have the same number, nothing is to be seen; the
others mostly have similar colours.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import quantiles

_MOST_PAIRS = 1500
_MOST_COLOURS = 64
_LEAST_SPREAD = 5.0
_ORDER = 0.5
"""What the order of the colours counts, compared with the picture."""
_LARGEST_STEP = 60
_MOST_OTHERS = 12


@dataclass(frozen=True, slots=True)
class Colours:
    """Junk among the colours of one or more pictures."""

    begin: int
    damaged: bytes
    length: int
    place: int
    """Where the junk is, counted from the first colour."""
    pages: tuple[int, ...] = ()
    """The numbers of the pictures that use these colours."""

    def palette(self, place: int | None = None) -> bytes:
        """The colours if the junk is at this place."""
        place = self.place if place is None else place
        return self.damaged[:place] + self.damaged[place + self.length :]

    def others(self, now: int, pixels: bytes, width: int, wrong: int) -> list[int]:
        """Other places, the most likely one first. With the place as it is now, the colour
        with this number looks wrong."""
        doubts = _doubts(self.damaged, self.length, pixels, width)
        used = [3 * number for number, _ in Counter(pixels).most_common()]

        def look(place: int) -> bytes:
            palette = self.palette(place)
            return b"".join(palette[i : i + 3] for i in used)

        def keeps(place: int) -> bool:
            return self.palette(place)[3 * wrong :][:3] == old

        old = self.palette(now)[3 * wrong :][:3]
        looks, found = {look(now)}, []
        for place in sorted(range(len(doubts)), key=lambda place: (keeps(place), doubts[place])):
            if (seen := look(place)) not in looks:
                looks.add(seen)
                found.append(place)
            if len(found) == _MOST_OTHERS:
                break
        return found


def junk_place(damaged: bytes, length: int, pixels: bytes, width: int) -> int:
    """Where to leave out so many bytes of the colours. The pixels are numbers of colours."""
    doubts = _doubts(damaged, length, pixels, width)
    return doubts.index(min(doubts))


def _doubts(damaged: bytes, length: int, pixels: bytes, width: int) -> list[float]:
    """What speaks against every place for the junk."""
    size = len(damaged) - length
    last = size // 3
    pairs = Counter(zip(pixels, pixels[width:], strict=False))
    pairs.update(zip(pixels, pixels[1:], strict=False))
    near = [
        (3 * a, 3 * b, count)
        for (a, b), count in pairs.most_common(_MOST_PAIRS)
        if a != b and max(a, b) < last
    ]
    usual = [(3 * i, count) for i, count in Counter(pixels).most_common(_MOST_COLOURS) if i < last]
    places = range(size + 1)
    without = [damaged[:place] + damaged[place + length :] for place in places]
    steps = [_steps(colours) for colours in without]
    lowest = min(steps) + _LARGEST_STEP / 2
    order = [_ORDER * step / lowest for step in steps]
    if not near:
        return order
    rough = [_roughness(colours, near) for colours in without]
    spread = [_spread(colours, usual) for colours in without]
    # If all colours that are used become the same one, the picture is smooth as well.
    normal = quantiles(spread, n=4)[0] if len(spread) > 1 else spread[0]
    share = [r / (min(s, normal) + _LEAST_SPREAD) for r, s in zip(rough, spread, strict=True)]
    best = min(share) + 0.02
    return [a / best + b for a, b in zip(share, order, strict=True)]


def _steps(colours: bytes) -> int:
    """Many programs sort the colours, so the ones next to each other are similar."""
    return sum(min(_LARGEST_STEP, abs(a - b)) for a, b in zip(colours, colours[3:], strict=False))


def _roughness(colours: bytes, near: Sequence[tuple[int, int, int]]) -> float:
    """How much neighbouring pixels differ."""
    whole = sum(
        count
        * (
            abs(colours[a] - colours[b])
            + abs(colours[a + 1] - colours[b + 1])
            + abs(colours[a + 2] - colours[b + 2])
        )
        for a, b, count in near
    )
    return whole / sum(count for _, _, count in near)


def _spread(colours: bytes, usual: Sequence[tuple[int, int]]) -> float:
    """How much the colours of the picture differ from their mean."""
    total = sum(count for _, count in usual)
    found = 0.0
    for channel in range(3):
        values = [(colours[i + channel], count) for i, count in usual]
        mean = sum(value * count for value, count in values) / total
        found += sum(abs(value - mean) * count for value, count in values) / total
    return found
