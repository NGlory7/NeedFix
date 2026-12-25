"""BMP files of every kind, made in memory."""

import io
import random
import struct

from PIL import Image


def picture(mode="RGB", width=61, height=40, seed=0):
    rng = random.Random(seed)
    image = Image.radial_gradient("L").resize((width, height)).convert("RGB")
    grain = Image.frombytes("RGB", image.size, rng.randbytes(3 * width * height))
    image = Image.blend(image, grain, 0.05)
    if mode == "P":
        return image.quantize(200)
    if mode == "4":
        return image.quantize(16)
    return image.convert(mode)


def bmp(mode="RGB", width=61, height=40, seed=0):
    buffer = io.BytesIO()
    picture(mode, width, height, seed).save(buffer, "BMP")
    return buffer.getvalue()


def field(data, offset, value, kind="<I"):
    changed = bytearray(data)
    struct.pack_into(kind, changed, offset, value)
    return bytes(changed)


def header_of(start, width, height, depth, compression, size, colours=0):
    numbers = start + size, 0, start, 40, width, height, 1, depth, compression, size, 0, 0
    return b"BM" + struct.pack("<IIIIiiHHIIiiII", *numbers, colours, 0)


def four_bits(width=61, height=40):
    """Pillow writes no such files."""
    image = picture("4", width, height)
    palette = bytes(image.getpalette()[:48]).ljust(48, b"\0")
    colours = b"".join(
        bytes((palette[i + 2], palette[i + 1], palette[i], 0)) for i in range(0, 48, 3)
    )
    stride = (4 * width + 31) // 32 * 4
    rows = []
    for y in reversed(range(height)):
        line = image.crop((0, y, width, y + 1)).tobytes() + b"\0"
        packed = bytes(line[i] << 4 | line[i + 1] for i in range(0, width, 2))
        rows.append(packed.ljust(stride, b"\0"))
    pixels = b"".join(rows)
    start = 54 + 64
    header = header_of(start, width, height, 4, 0, len(pixels), 16)
    return header + colours + pixels


def sixteen_bits(width=61, height=40):
    stride = (16 * width + 31) // 32 * 4
    pixels = b"".join(
        bytes((x * 3 + y) % 256 for x in range(2 * width)).ljust(stride, b"\0")
        for y in range(height)
    )
    start = 14 + 40 + 12
    header = header_of(start, width, height, 16, 3, len(pixels))
    return header + struct.pack("<III", 0xF800, 0x7E0, 0x1F) + pixels


def compressed(width=61, height=40):
    """Runs of equal pixels, as very few programs still write them."""
    image = picture("P", width, height)
    start, rows = 54 + 1024, []
    for y in reversed(range(height)):
        line, x = image.crop((0, y, width, y + 1)).tobytes(), 0
        while x < width:
            run = next((n for n in range(1, width - x) if line[x + n] != line[x]), width - x)
            rows.append(bytes((run, line[x])))
            x += run
        rows.append(b"\0\0")
    pixels = b"".join(rows) + b"\0\1"
    colours = bmp("P", width, height)[54:start]
    return header_of(start, width, height, 8, 1, len(pixels)) + colours + pixels


def long_header(size, extra=b""):
    data = bmp()
    more = size - 40
    data = data[:14] + struct.pack("<I", size) + data[18:54] + bytes(more) + data[54:] + extra
    return field(field(data, 2, len(data)), 10, 14 + size)


def upside_down():
    data = bmp()
    rows = data[54:]
    stride = len(rows) // 40
    turned = b"".join(rows[y * stride : (y + 1) * stride] for y in reversed(range(40)))
    return field(data[:54] + turned, 22, -40, "<i")


HEALTHY = {
    "1 bit": lambda: bmp("1"),
    "4 bit": four_bits,
    "8 bit": lambda: bmp("P"),
    "grey": lambda: bmp("L"),
    "16 bit": sixteen_bits,
    "24 bit": bmp,
    "32 bit": lambda: bmp("RGBA"),
    "top down": upside_down,
    "header of 108": lambda: long_header(108),
    "header of 124": lambda: long_header(124),
    "profile behind": lambda: long_header(124, b"profile" * 40),
    "padding": lambda: field(bmp() + b"\0\0", 2, len(bmp()) + 2),
    "padding that nobody counts": lambda: bmp() + b"\0\0",
    "size of the file left out": lambda: field(bmp(), 2, 0),
    "smallest": lambda: bmp(width=1, height=1),
}
