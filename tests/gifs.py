"""Makers of GIF files. Pillow writes only one kind of them."""

import random
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

from images import _shapes
from PIL import Image


def encode(pixels: bytes, code_size: int, *, clear_when_full: bool = True) -> bytes:
    """Compress pixels like a GIF does."""
    clear = 1 << code_size
    codes = {bytes((i,)): i for i in range(clear)}
    count, width = clear + 2, code_size + 1
    bits, size = clear, width
    out = bytearray()
    word = b""

    def put(code: int) -> None:
        nonlocal bits, size
        bits |= code << size
        size += width
        while size >= 8:
            out.append(bits & 255)
            bits >>= 8
            size -= 8

    for value in pixels:
        longer = word + bytes((value,))
        if longer in codes:
            word = longer
            continue
        put(codes[word])
        if count < 4096:
            codes[longer] = count
            count += 1
            if count - 1 == 1 << width:
                width += 1
        elif clear_when_full:
            put(clear)
            codes = {bytes((i,)): i for i in range(clear)}
            count, width = clear + 2, code_size + 1
        word = bytes((value,))
    put(codes[word])
    if count == 1 << width and width < 12:
        width += 1
    put(clear + 1)
    if size:
        out.append(bits & 255)
    return bytes(out)


def chain(data: bytes, size: int = 255) -> bytes:
    parts = (data[i : i + size] for i in range(0, len(data), size))
    return b"".join(bytes((len(part),)) + part for part in parts) + b"\0"


@dataclass(frozen=True)
class Frame:
    image: Image.Image
    """With a palette."""
    local: bool = False
    interlaced: bool = False
    left: int = 0
    top: int = 0


def _colours(image: Image.Image) -> tuple[int, bytes]:
    """The number of bits for a colour, and as many colours."""
    colours = bytes(image.getpalette("RGB") or ())[: 3 * (max(image.tobytes()) + 1)]
    bits = max(1, (len(colours) // 3 - 1).bit_length())
    return bits, colours.ljust(3 << bits, b"\0")


def _rows(image: Image.Image, *, interlaced: bool) -> bytes:
    width, height = image.size
    data = image.tobytes()
    order: Iterable[int] = range(height)
    if interlaced:
        passes = ((0, 8), (4, 8), (2, 4), (1, 2))
        order = [row for first, step in passes for row in range(first, height, step)]
    return b"".join(data[row * width : (row + 1) * width] for row in order)


def gif(
    *frames: Frame,
    version: bytes = b"GIF89a",
    block: int = 255,
    extras: bytes = b"",
    behind: bytes = b"",
    clear_when_full: bool = True,
) -> bytes:
    """The first frame gives the size and the colours for all without their own."""
    first = frames[0].image
    bits, colours = _colours(first)
    size = b"".join(value.to_bytes(2, "little") for value in first.size)
    data = version + size + bytes((0x80 | (bits - 1), 0, 0)) + colours + extras
    for frame in frames:
        if len(frames) > 1:
            data += b"\x21\xf9\x04\x04\x0a\0\0\0"
        own, local = _colours(frame.image) if frame.local else (bits, b"")
        flags = (0x80 | (own - 1) if local else 0) | (0x40 if frame.interlaced else 0)
        box = (frame.left, frame.top, *frame.image.size)
        data += b"\x2c" + b"".join(value.to_bytes(2, "little") for value in box)
        data += bytes((flags,)) + local + bytes((max(2, own),))
        rows = _rows(frame.image, interlaced=frame.interlaced)
        data += chain(encode(rows, max(2, own), clear_when_full=clear_when_full), block)
    return data + b"\x3b" + behind


@cache
def picture(width: int = 200, height: int = 150, colours: int = 256, seed: int = 3) -> Image.Image:
    """A smooth picture with a few shapes, in so many colours."""
    image = _shapes(width, height)
    if seed != 3:
        image = image.rotate(seed * 40, expand=False).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return image.quantize(colours)


COMMENT = b"\x21\xfe" + chain(b"Made for a test.")
LOOP = b"\x21\xff\x0bNETSCAPE2.0\x03\x01\0\0\0"


def animation(count: int = 4, width: int = 120, height: int = 90) -> bytes:
    frames = [Frame(picture(width, height, 64, seed), local=seed > 0) for seed in range(count)]
    return gif(*frames, extras=LOOP)


def noise(width: int = 60, height: int = 40, colours: int = 256) -> Image.Image:
    rng = random.Random(5)
    image = Image.new("P", (width, height))
    image.putpalette(rng.randbytes(768))
    image.putdata([rng.randrange(colours) for _ in range(width * height)])
    return image


HEALTHY = {
    "photo": lambda: gif(Frame(picture())),
    "gif87": lambda: gif(Frame(picture(90, 70)), version=b"GIF87a"),
    "grey": lambda: gif(Frame(_shapes(120, 90).convert("L").convert("P"))),
    "two colours": lambda: gif(Frame(picture(colours=2))),
    "sixteen colours": lambda: gif(Frame(picture(colours=16))),
    "one colour": lambda: gif(Frame(Image.new("P", (300, 200)))),
    "smallest": lambda: gif(Frame(Image.new("P", (1, 1)))),
    "interlaced": lambda: gif(Frame(picture(), interlaced=True)),
    "local palette": lambda: gif(Frame(picture(100, 80), local=True)),
    "animation": animation,
    "comment": lambda: gif(Frame(picture(100, 80)), extras=COMMENT + LOOP),
    "short blocks": lambda: gif(Frame(picture()), block=100),
    "blocks of 254": lambda: gif(Frame(picture()), block=254),
    "dictionary stays full": lambda: gif(Frame(picture(300, 200)), clear_when_full=False),
    "noise": lambda: gif(Frame(noise())),
}
