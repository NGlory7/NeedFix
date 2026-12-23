"""Small images generated on the fly, so that no image is stored in the repository."""

import io
import random
import struct
import zlib
from collections.abc import Callable, Sequence
from functools import cache

from PIL import Image, ImageDraw

from needfix.identify import FileType


@cache
def _pixels(width: int, height: int, seed: int) -> bytes:
    """RGB rows of a gradient with noise, so that compressed data looks realistic."""
    noise = random.Random(seed).randbytes(width * height * 3)
    base = (
        value
        for y in range(height)
        for x in range(width)
        for value in (x * 200 // width, y * 200 // height, (x + y) * 100 // (width + height))
    )
    return bytes(b + n % 32 for b, n in zip(base, noise, strict=True))


def chunk(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(
    width: int = 160,
    height: int = 120,
    seed: int = 0,
    idat_size: int = 2048,
    extra: Sequence[tuple[bytes, bytes]] = (),
) -> bytes:
    pixels, stride = _pixels(width, height, seed), width * 3
    rows = b"".join(b"\0" + pixels[y * stride : (y + 1) * stride] for y in range(height))
    packed = zlib.compress(rows)
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
        *extra,
        *((b"IDAT", packed[i : i + idat_size]) for i in range(0, len(packed), idat_size)),
        (b"IEND", b""),
    ]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(name, data) for name, data in chunks)


def _with_pillow(file_format: str) -> Callable[..., bytes]:
    def make(width: int = 160, height: int = 120, seed: int = 0) -> bytes:
        image = Image.frombytes("RGB", (width, height), _pixels(width, height, seed))
        buffer = io.BytesIO()
        image.save(buffer, file_format)
        return buffer.getvalue()

    return make


jpeg = _with_pillow("JPEG")
gif = _with_pillow("GIF")
bmp = _with_pillow("BMP")

SAMPLES: dict[FileType, Callable[..., bytes]] = {
    FileType.PNG: png,
    FileType.JPEG: jpeg,
    FileType.GIF: gif,
    FileType.BMP: bmp,
}

_ADAM7 = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)
KINDS = {
    # name: depth, colour type, interlaced
    "palette": (8, 3, 0),
    "one-bit": (1, 0, 0),
    "sixteen-bit": (16, 2, 0),
    "grey-alpha": (8, 4, 0),
    "interlaced": (8, 2, 1),
}


def png_of_kind(kind: str, width: int = 90, height: int = 70, idat_size: int = 10**9) -> bytes:
    """A smooth picture in one of the less common kinds of PNG."""
    depth, colour, interlaced = KINDS[kind]
    bits = depth * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    noise = random.Random(kind)
    rows = b""
    for x0, y0, dx, dy in _ADAM7 if interlaced else ((0, 0, 1, 1),):
        size = (-(-(width - x0) // dx) * bits + 7) // 8
        for y in range(y0, height, dy):
            rows += b"\0" + bytes((x // 4 + y + noise.randrange(6)) % 256 for x in range(size))
    packed = zlib.compress(rows)
    palette = [(b"PLTE", bytes(i for i in range(256) for _ in range(3)))] if colour == 3 else []
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlaced)),
        *palette,
        *((b"IDAT", packed[i : i + idat_size]) for i in range(0, len(packed), idat_size)),
        (b"IEND", b""),
    ]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(name, data) for name, data in chunks)


def _shapes(width: int, height: int) -> Image.Image:
    """A smooth picture with a few shapes and a little grain."""
    ramp = Image.linear_gradient("L").resize((width, height))
    round_ = Image.radial_gradient("L").resize((width, height))
    image = Image.merge("RGB", (ramp, round_, Image.blend(ramp, round_, 0.5)))
    draw = ImageDraw.Draw(image)
    rng = random.Random(3)
    for _ in range(12):
        x, y, size = rng.randrange(width), rng.randrange(height), rng.randrange(20, 90)
        colour = rng.randrange(256), rng.randrange(256), rng.randrange(256)
        draw.ellipse((x, y, x + size, y + size), fill=colour)
    grain = Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))
    return Image.blend(image, grain, 0.03)


@cache
def jpeg_photo(
    width: int = 320, height: int = 240, subsampling: int = 0, mode: str = "RGB", **options: object
) -> bytes:
    """The picture of `photo` as a JPEG. The options are those of Pillow."""
    buffer = io.BytesIO()
    image = _shapes(width, height).convert(mode)
    image.save(buffer, "JPEG", **{"quality": 85, "subsampling": subsampling} | options)
    return buffer.getvalue()


@cache
def photo(width: int = 320, height: int = 240, idat_size: int = 10**9) -> bytes:
    """A smooth picture with a few shapes and a little grain, saved with row filters."""
    buffer = io.BytesIO()
    _shapes(width, height).save(buffer, "PNG")
    data = buffer.getvalue()
    start, packed, position = data[:33], b"", 33
    while position < len(data):
        end = position + 12 + int.from_bytes(data[position : position + 4])
        if data[position + 4 : position + 8] == b"IDAT":
            packed += data[position + 8 : end - 4]
        position = end
    parts = (packed[i : i + idat_size] for i in range(0, len(packed), idat_size))
    return start + b"".join(chunk(b"IDAT", part) for part in parts) + chunk(b"IEND", b"")
