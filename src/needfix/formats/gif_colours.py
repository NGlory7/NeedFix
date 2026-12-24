"""Find junk among the colours of a GIF.

Every place gives a list of colours of the right length, so the picture has to tell which one
is right. Where the pixels next to each other have the same number, nothing is to be seen; the
others mostly have similar colours.
"""

from collections import Counter
from collections.abc import Sequence
from statistics import quantiles

_MOST_PAIRS = 1500
_MOST_COLOURS = 64
_LEAST_SPREAD = 5.0
_ORDER = 0.5
"""What the order of the colours counts, compared with the picture."""
_LARGEST_STEP = 60


def junk_place(damaged: bytes, length: int, pixels: bytes, width: int) -> int:
    """Where to leave out so many bytes of the colours. The pixels are numbers of colours."""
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
        return order.index(min(order))
    rough = [_roughness(colours, near) for colours in without]
    spread = [_spread(colours, usual) for colours in without]
    # If all colours that are used become the same one, the picture is smooth as well.
    normal = quantiles(spread, n=4)[0] if len(spread) > 1 else spread[0]
    share = [r / (min(s, normal) + _LEAST_SPREAD) for r, s in zip(rough, spread, strict=True)]
    best = min(share) + 0.02
    whole = [a / best + b for a, b in zip(share, order, strict=True)]
    return whole.index(min(whole))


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
