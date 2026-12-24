"""How the pictures of a GIF look, and what is unusual in them."""

from collections.abc import Sequence

from PIL import Image, ImageChops

from needfix.deletions import Deletions
from needfix.formats.gif import Picture
from needfix.formats.gif_grid import Cell
from needfix.formats.gif_lzw import Lzw

CALM = 0.5
"""Added to what is usual, for otherwise nothing could differ in a plain area."""
MOST_ROWS = 8
_SCALED = bytes(min(255, 6 * value) for value in range(256))
_CAPPED = bytes(min(value, 24) for value in range(256))
_LIMITED = [min(value, 40) for value in range(256)]
_PASSES = ((0, 8), (4, 8), (2, 4), (1, 2))
_MOST_AREAS = 32


def brightness(palette: bytes) -> bytes:
    """The brightness of every colour."""
    colours = [palette[i : i + 3] for i in range(0, len(palette), 3)]
    bright = [(2 * c[0] + 5 * c[1] + c[2]) // 8 if len(c) == 3 else 0 for c in colours]
    return bytes(bright[:256]).ljust(256, b"\0")


def in_order(pixels: bytes, width: int, height: int, picture: Picture) -> bytes:
    """The rows of a picture from the top to the bottom."""
    if not picture.interlaced:
        return pixels
    order = [row for first, step in _PASSES for row in range(first, height, step)]
    places = sorted(range(height), key=order.__getitem__)
    return b"".join(pixels[place * width : (place + 1) * width] for place in places)


def decoded(data: bytes, picture: Picture, cells: Sequence[Cell], deletions: Deletions) -> bytes:
    """The numbers of the colours of all pixels if this is left out in the blocks."""
    lzw = Lzw(picture.code_size, picture.pixels)
    parts = []
    for cell in cells:
        end, place = cell.start + cell.size + cell.junk, cell.start
        for offset, length in deletions:
            if cell.start <= offset < end:
                parts.append(lzw.feed(data[place:offset]))
                place = offset + length
        parts.append(lzw.feed(data[place:end]))
    return b"".join(parts)


def line(data: bytes) -> Image.Image:
    return Image.frombytes("L", (len(data), 1), data)


def roughness(light: bytes, picture: Picture) -> float:
    """How much the pixels of a picture differ from those next to them."""
    width, height = picture.width, picture.height
    pixels = in_order(light.ljust(picture.pixels, b"\0"), width, height, picture)
    image = Image.frombytes("L", (width, height), pixels)
    whole = 0.0
    for x, y in ((1, 0), (0, 1)):
        if width > x and height > y:
            one = image.crop((x, y, width, height))
            other = image.crop((0, 0, width - x, height - y))
            steps = ImageChops.difference(one, other).point(_LIMITED).histogram()
            whole += sum(value * count for value, count in enumerate(steps))
    return whole


class Scale:
    """What differences between the rows are usual in each part of a row."""

    def __init__(self, pixels: bytes, width: int) -> None:
        rows = min(len(pixels) // width, MOST_ROWS + 1)
        areas = max(1, min(_MOST_AREAS, width // 8))
        usual: Sequence[float] = [0.0] * areas
        if rows > 1:
            part = pixels[-rows * width :]
            size = (width, rows - 1)
            above = Image.frombytes("L", size, part[:-width])
            below = Image.frombytes("L", size, part[width:])
            small = ImageChops.difference(above, below).convert("F")
            small = small.resize((areas, 1), Image.Resampling.BOX)
            usual = memoryview(small.tobytes()).cast("f")
        self._row = b"".join(
            bytes((min(255, round(255 * CALM / (value + CALM))),))
            * (width * (number + 1) // areas - width * number // areas)
            for number, value in enumerate(usual)
        )
        self._width = width
        self.known = rows > 1
        self.usual = 0.0
        if rows > 1:
            # The first pixel of a picture is at the left, wherever this part begins.
            begin = len(pixels) - (rows - 1) * width
            self.usual = self.cost(pixels[begin:], pixels[:begin], 0) / (len(pixels) - begin)

    def cost(self, pixels: bytes, tail: bytes, column: int) -> float:
        """How badly the pixels fit to the ones above. The first of them is in this column."""
        width = self._width
        above = (tail[-width:] + pixels)[: len(pixels)]
        if len(tail) < width:  # nothing is above the first row
            missing = width - len(tail)
            pixels, above = pixels[missing:], (tail + pixels)[: max(0, len(pixels) - missing)]
            column += missing
        if not pixels:
            return 0.0
        differences = ImageChops.difference(line(pixels), line(above))
        scaled = line(differences.tobytes().translate(_SCALED))
        column %= width
        weights = self._row[column:] + self._row * (len(pixels) // width + 1)
        weighted = ImageChops.multiply(scaled, line(weights[: len(pixels)])).tobytes()
        return sum(weighted.translate(_CAPPED)) - self.usual * len(pixels)
