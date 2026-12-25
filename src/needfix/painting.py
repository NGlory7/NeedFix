"""Shows as much of a PNG picture as can be unpacked.

A small file can hold a picture with a hundred million pixels, so it is unpacked, painted
and made smaller strip by strip.
"""

import io
import zlib

from PIL import Image

from needfix import messages
from needfix.errors import NeedFixError
from needfix.formats.png import SIGNATURE, analyze
from needfix.formats.png_picture import Layout, unfilter
from needfix.formats.png_stream import Header

_STRIP_BYTES = 4 * 1024 * 1024
_PIECE = 4096
_MAX_FILTER = 4
_MAX_WHOLE = 100_000_000
"""Unpacked bytes of a picture that cannot be painted in strips."""


def picture_data(data: bytes) -> tuple[bytes, bytes]:
    """The picture data of a file, and the chunks that change its colours."""
    packed, others = [], []
    for region in analyze(data).regions:
        raw = data[region.offset : region.offset + region.length]
        if region.label.startswith("IDAT"):
            packed.append(raw[8:-4])
        elif region.label in ("PLTE", "tRNS") and region.healthy:
            others.append(raw)
    return b"".join(packed), b"".join(others)


def header_of(data: bytes) -> Header | None:
    """The size and the kind of the picture in a file."""
    found = next((r for r in analyze(data).regions if r.label == "IHDR"), None)
    return Header.parse(data[found.offset + 8 : found.offset + 21]) if found else None


class _Reader:
    """Unpacks the rows of a picture until something is impossible."""

    def __init__(self, content: bytes) -> None:
        self._content = content
        self._place = 0
        self._decoder = zlib.decompressobj()
        self._rest = b""
        self._over = False

    def read(self, size: int) -> bytes:
        """So many bytes, or fewer if nothing more can be unpacked."""
        result = bytearray()
        while len(result) < size and not self._over:
            piece = self._rest
            if not piece:
                piece = self._content[self._place : self._place + _PIECE]
                self._place += _PIECE
            if not piece or self._decoder.eof:
                break
            before = self._decoder.copy()
            try:
                result += self._decoder.decompress(piece, size - len(result))
                self._rest = self._decoder.unconsumed_tail
            except zlib.error:
                self._over = True
                for value in piece:  # go closer to the place where it fails
                    try:
                        result += before.decompress(bytes((value,)))
                    except zlib.error:
                        break
        return bytes(result[:size])


def paint(
    header: Header, colours: bytes, content: bytes, top: int, bottom: int, width: int
) -> Image.Image:
    """The rows from top to bottom, not wider than `width`, transparent where unknown.

    `colours` are the chunks that belong to the picture, such as its palette.
    """
    factor = max(1, -(-header.width // width), -(-(bottom - top) // (4 * width)))
    layout = Layout.of(header)
    if layout is None:
        whole = _paint_whole(header, colours, content)
        return whole.crop((0, top, header.width, bottom)).reduce(factor)
    size = -(-header.width // factor), -(-(bottom - top) // factor)
    picture = Image.new("RGBA", size)
    reader, previous = _Reader(content), bytes(layout.stride - 1)
    height = factor * max(1, _STRIP_BYTES // (layout.stride * factor))
    first = 0
    while first < bottom:
        # The visible strips begin at the top, so that the smaller pixels fit together.
        last = min(first + height, top if first < top else bottom)
        rows = reader.read((last - first) * layout.stride)
        count = _valid(rows, layout.stride)
        if not count:
            break
        rows = rows[: count * layout.stride]
        if first >= top:
            strip = _open(header, count + 1, colours, b"\0" + previous + rows)
            strip = strip.crop((0, 1, header.width, count + 1)).reduce(factor)
            picture.paste(strip, (0, (first - top) // factor))
        if count < last - first:
            break
        matrix = unfilter(rows, previous, layout)
        previous = matrix.crop((0, count, layout.stride - 1, count + 1)).tobytes()
        first = last
    return picture


def _valid(rows: bytes, stride: int) -> int:
    """The number of complete rows in front of the first impossible one."""
    count = len(rows) // stride
    filters = rows[: count * stride : stride]
    return next((i for i, value in enumerate(filters) if value > _MAX_FILTER), count)


def _paint_whole(header: Header, colours: bytes, content: bytes) -> Image.Image:
    """Interlaced pictures, and the ones with more than four bytes for each pixel."""
    if header.total > _MAX_WHOLE:
        raise NeedFixError(messages.TOO_LARGE_TO_SHOW)
    rows = _Reader(content).read(header.total)
    for start, stride, count in header.passes:
        valid = _valid(rows[start : start + stride * count], stride)
        if valid < count:
            rows = rows[: start + valid * stride]
            break
    picture = _open(header, header.height, colours, rows + bytes(header.total - len(rows)))
    if not header.interlaced:
        known = len(rows) // header.passes[0][1]
        picture.paste((0, 0, 0, 0), (0, known, header.width, header.height))
    return picture


def _open(header: Header, height: int, colours: bytes, rows: bytes) -> Image.Image:
    size = header.width.to_bytes(4) + height.to_bytes(4)
    kind = bytes((header.depth, header.colour, 0, 0, header.interlaced))
    file = SIGNATURE + _chunk(b"IHDR", size + kind) + colours
    file += _chunk(b"IDAT", zlib.compress(rows, 0)) + _chunk(b"IEND", b"")
    with Image.open(io.BytesIO(file)) as image:
        return image.convert("RGBA")


def _chunk(name: bytes, content: bytes) -> bytes:
    body = name + content
    return len(content).to_bytes(4) + body + zlib.crc32(body).to_bytes(4)
