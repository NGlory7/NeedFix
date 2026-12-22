"""Small images generated on the fly, so that no image is stored in the repository."""

import io
import random
import struct
import zlib
from collections.abc import Callable, Sequence
from functools import cache

from PIL import Image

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
