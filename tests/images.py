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


def _chunk(name: bytes, data: bytes) -> bytes:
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
    return b"\x89PNG\r\n\x1a\n" + b"".join(_chunk(name, data) for name, data in chunks)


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
