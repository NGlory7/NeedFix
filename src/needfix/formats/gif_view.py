"""How the pictures of a GIF look, and what is unusual in them."""

from collections.abc import Sequence

from PIL import Image, ImageChops

from needfix.deletions import Deletions
from needfix.formats.gif import Picture
from needfix.formats.gif_grid import Cell
from needfix.formats.gif_lzw import Lzw

_LIMITED = [min(value, 40) for value in range(256)]
_PASSES = ((0, 8), (4, 8), (2, 4), (1, 2))


def brightness(palette: bytes) -> bytes:
    """The brightness of every colour."""
    colours = [palette[i : i + 3] for i in range(0, len(palette), 3)]
    bright = [(2 * c[0] + 5 * c[1] + c[2]) // 8 if len(c) == 3 else 0 for c in colours]
    return bytes(bright[:256]).ljust(256, b"\0")


def stored_rows(picture: Picture) -> list[int]:
    """The rows of the picture in the order in which the file holds them."""
    if not picture.interlaced:
        return [*range(picture.height)]
    return [row for first, step in _PASSES for row in range(first, picture.height, step)]


def in_order(pixels: bytes, picture: Picture) -> bytes:
    """The pixels from the top to the bottom."""
    if not picture.interlaced:
        return pixels
    order, width = stored_rows(picture), picture.width
    places = sorted(range(picture.height), key=order.__getitem__)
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


def painted(pixels: bytes, picture: Picture, palette: bytes) -> Image.Image:
    """The picture. The pixels at its end that are missing are transparent."""
    width, colours = picture.width, palette.ljust(768, b"\0")[:768]
    image = Image.new("RGBA", (width, picture.height))
    for number, row in enumerate(stored_rows(picture)):
        numbers = pixels[number * width : (number + 1) * width]
        if not numbers:
            break
        part = Image.frombytes("P", (len(numbers), 1), numbers)
        part.putpalette(colours)
        image.paste(part.convert("RGBA"), (0, row))
    return image


def line(data: bytes) -> Image.Image:
    return Image.frombytes("L", (len(data), 1), data)


def roughness(light: bytes, picture: Picture) -> float:
    """How much the pixels of a picture differ from those next to them."""
    return _steps(in_order(light.ljust(picture.pixels, b"\0"), picture), picture.width)


def _steps(pixels: bytes, width: int) -> float:
    height = len(pixels) // width
    image = Image.frombytes("L", (width, height), pixels)
    whole = 0.0
    for x, y in ((1, 0), (0, 1)):
        if width > x and height > y:
            one = image.crop((x, y, width, height))
            other = image.crop((0, 0, width - x, height - y))
            steps = ImageChops.difference(one, other).point(_LIMITED).histogram()
            whole += sum(value * count for value, count in enumerate(steps))
    return whole


def roughness_of_rows(light: bytes, picture: Picture, first: int, last: int, most: int) -> float:
    """The same for some of the rows, in the order in which the file holds them. No more than
    so many pixels behind the first of them are looked at."""
    width = picture.width
    last = min(last, first + max(8, most // width))
    if last <= first:
        return 0.0
    if not picture.interlaced:
        return _steps(light[first * width : last * width], width)
    # The rows between those of this pass came earlier, and they are next to them.
    order = stored_rows(picture)[:last]
    places = sorted(range(last), key=order.__getitem__)
    return _steps(b"".join(light[place * width : (place + 1) * width] for place in places), width)
