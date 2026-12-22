"""Tell a calm picture from noise.

Behind a piece of junk the unpacked rows turn into noise, long before the
compressed data becomes invalid. That shows where the junk is.
"""

import math
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from typing import Self

from PIL import Image, ImageChops

from needfix.formats.png_stream import Header

SEGMENT = 48
"""The picture is judged in pieces of this many bytes."""
_BATCH = 64 * 1024
"""Attempts are judged together until they have so many bytes."""
_MODES = {1: "L", 2: "LA", 3: "RGB", 4: "RGBA"}

_CALM_MEAN, _NOISE_MEAN = 6, 50
_PRIOR_WEIGHT = 20
_MAX_LEARNED = 1500
_MAX_SCORE = 4.0
_FLAT, _ROUGH = (3, 0.5), (64, -1.0)
"""Up to or from which roughness the points have a limit, and the limit."""


@dataclass(frozen=True, slots=True)
class Layout:
    """Bytes per row with its filter byte, bytes per pixel, and size of the unpacked data."""

    stride: int
    bpp: int
    total: int

    @classmethod
    def of(cls, header: Header) -> "Layout | None":
        """Return None for interlaced pictures and more than four bytes per pixel."""
        bpp = max(1, header.bits // 8)
        if header.interlaced or bpp not in _MODES:
            return None
        return cls(header.passes[0][1], bpp, header.total)

    @property
    def segments(self) -> int:
        """Number of judged pieces in a row."""
        return -(-(self.stride - 1) // SEGMENT)

    def judged(self, size: int) -> int:
        """Number of complete pieces in the first `size` bytes of the unpacked rows."""
        count, rest = divmod(size, self.stride)
        return count * self.segments + max(0, rest - 1) // SEGMENT


def unfilter(rows: bytes, previous: bytes, layout: Layout) -> Image.Image:
    """Undo the row filters. The result has one byte per pixel and `previous` as top row.

    Pillow does the work, because Python would need a hundred times longer.
    """
    count = len(rows) // layout.stride + 1
    packed = zlib.compress(b"\0" + previous + rows, 0)
    mode = _MODES[layout.bpp]
    width = (layout.stride - 1) // layout.bpp
    picture = Image.frombytes(mode, (width, count), packed, "zip", mode)
    if mode == "L":
        return picture
    return Image.frombytes("L", (layout.stride - 1, count), picture.tobytes())


def roughness(matrix: Image.Image) -> bytes:
    """How much each segment differs from the row above it, row by row."""
    width, height = matrix.size
    if height < 2:
        return b""
    above = matrix.crop((0, 0, width, height - 1))
    difference = ImageChops.difference(matrix.crop((0, 1, width, height)), above)
    return difference.reduce((min(SEGMENT, width), 1)).tobytes()


def judge(rows: bytes | bytearray, previous: bytes, layout: Layout) -> bytes:
    """The roughness of rows, of which the last one may be incomplete."""
    count = layout.judged(len(rows))
    if not count:
        return b""
    missing = -len(rows) % layout.stride
    return roughness(unfilter(bytes(rows) + bytes(missing), previous, layout))[:count]


def judge_all(attempts: Sequence[tuple[bytes, bytes]], layout: Layout) -> list[bytes]:
    """The same as `judge` for many rows, each with the row above them.

    All of them become one tall picture, because every call of Pillow takes a while. A
    row without a filter gives each attempt its own row above.
    """
    result = []
    batch: list[tuple[bytes, bytes]] = []
    size = 0
    for rows, previous in attempts:
        batch.append((rows, previous))
        size += len(rows) + layout.stride
        if size >= _BATCH:
            result += _judge_batch(batch, layout)
            batch, size = [], 0
    return result + _judge_batch(batch, layout)


def _judge_batch(attempts: list[tuple[bytes, bytes]], layout: Layout) -> list[bytes]:
    parts: list[bytes] = []
    places = []
    height = 0
    for rows, previous in attempts:
        parts += (b"\0", previous, rows, bytes(-len(rows) % layout.stride))
        places.append(height)
        height += 1 + -(-len(rows) // layout.stride)
    if not parts:
        return []
    # The first row has nothing above it, so its roughness is missing: item i of the
    # values belongs to row i + 1.
    values = roughness(unfilter(b"".join(parts[2:]), parts[1], layout))
    result = []
    for (rows, _), place in zip(attempts, places, strict=True):
        start = place * layout.segments
        result.append(values[start : start + layout.judged(len(rows))])
    return result


def _distribution(values: bytes, mean: float) -> list[float]:
    """How likely each roughness is, from examples on top of a rough expectation."""
    ratio = mean / (1 + mean)
    weights = [_PRIOR_WEIGHT * (1 - ratio) * ratio**value + 1e-3 for value in range(256)]
    for value in values:
        reach = 1 + value // 8  # neighbouring values are nearly as likely
        for near in range(max(0, value - reach), min(255, value + reach) + 1):
            weights[near] += 1 / (2 * reach + 1)
    total = sum(weights)
    return [weight / total for weight in weights]


@dataclass(frozen=True, slots=True)
class CalmModel:
    """Positive points for a roughness that fits the calm picture, negative for noise."""

    points: tuple[float, ...]

    @classmethod
    def learn(cls, calm: bytes = b"", noise: bytes = b"") -> Self:
        calm_chance = _distribution(calm[-_MAX_LEARNED:], _CALM_MEAN)
        noise_chance = _distribution(noise[:_MAX_LEARNED], _NOISE_MEAN)
        points = [math.log(c / n) for c, n in zip(calm_chance, noise_chance, strict=True)]
        # Few examples can be misleading: flat rows never speak for noise, and a big
        # difference never speaks for a calm picture.
        points = [
            max(point, _FLAT[1])
            if value <= _FLAT[0]
            else min(point, _ROUGH[1])
            if value >= _ROUGH[0]
            else point
            for value, point in enumerate(points)
        ]
        return cls(tuple(max(-_MAX_SCORE, min(_MAX_SCORE, point)) for point in points))

    def running(self, values: bytes, start: float = 0.0) -> list[float]:
        """The sum of the points after each value, beginning with the start."""
        return list(accumulate(map(self.points.__getitem__, values), initial=start))

    def score(self, values: bytes, start: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float]:
        """The sum of all points and its highest value on the way."""
        sums = self.running(values, start[0])
        return sums[-1], max(start[1], *sums)
