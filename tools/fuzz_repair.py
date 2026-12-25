"""Damage small files at random and check that a wrong repair is never called verified.

    python tools/fuzz_repair.py --type gif --cases 20000 --jobs 12 --seed 1

Prints how the repairs ended. Every wrong result that was called verified, every crash and
every repair that took far too long is described so that it can be repeated, and makes the
exit code 1. Only a PNG file may ever be called verified.
"""

import argparse
import io
import random
import struct
import sys
import time
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from PIL import Image

from needfix.edits import apply_edits
from needfix.errors import NeedFixError
from needfix.formats import repair
from needfix.formats.base import Outcome
from needfix.formats.bmp import read_info
from needfix.formats.gif import blocks
from needfix.formats.jpeg import segments
from needfix.identify import FileType

MODES = ("L", "RGB", "RGBA", "LA", "P", "1")
JPEG_MODES = ("L", "RGB", "RGB", "RGB", "CMYK")
BMP_MODES = ("1", "L", "P", "RGB", "RGB", "RGBA")
_LATE = 3.0  # seconds more than the budget, of the processor and not of the clock
NAMES = (b"IHDR", b"IDAT", b"IEND", b"tEXt", b"PLTE", b"gAMA", b"iTXt")


def chunk(name: bytes, content: bytes) -> bytes:
    body = name + content
    return struct.pack(">I", len(content)) + body + struct.pack(">I", zlib.crc32(body))


def picture(rng: random.Random) -> bytes:
    """A small file with smooth or noisy pixels and a random set of other chunks."""
    size = rng.randint(1, 60), rng.randint(1, 40)
    red, green = (
        Image.linear_gradient("L").rotate(90 * rng.randrange(4)).resize(size) for _ in "ab"
    )
    noise = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    blue = Image.blend(red, noise, rng.choice((0.0, 0.1, 1.0)))
    buffer = io.BytesIO()
    Image.merge("RGB", (red, green, blue)).convert(rng.choice(MODES)).save(buffer, "PNG")
    data = buffer.getvalue()
    parts, position = [data[:8]], 8
    split = rng.choice((40, 200, 10**9))
    while position < len(data):
        length, name = struct.unpack_from(">I4s", data, position)
        content = data[position + 8 : position + 8 + length]
        position += length + 12
        if name == b"IDAT":
            parts += (chunk(name, content[i : i + split]) for i in range(0, length, split))
            continue
        parts.append(chunk(name, content))
        if name == b"IHDR" and rng.random() < 0.6:
            parts.append(chunk(b"gAMA", struct.pack(">I", 45455)))
        if name == b"IHDR" and rng.random() < 0.6:
            parts.append(chunk(b"tEXt", b"Comment\0" + rng.randbytes(rng.randint(0, 40))))
    return b"".join(parts)


def jpeg_picture(rng: random.Random) -> bytes:
    """The same in one of the many ways to write a JPEG file."""
    size = rng.randint(1, 130), rng.randint(1, 90)
    ramp = Image.linear_gradient("L").rotate(90 * rng.randrange(4)).resize(size)
    noise = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    blue = Image.blend(ramp, noise, rng.choice((0.0, 0.1, 1.0)))
    options: dict[str, object] = {"quality": rng.choice((5, 40, 75, 90, 100))}
    options["subsampling"] = rng.randrange(3)
    options["optimize"] = rng.random() < 0.3
    options["progressive"] = rng.random() < 0.1
    if rng.random() < 0.2:
        options["restart_marker_blocks"] = rng.randint(1, 30)
    if rng.random() < 0.2:
        options["comment"] = rng.randbytes(rng.randint(0, 60))
    buffer = io.BytesIO()
    image = Image.merge("RGB", (ramp, noise if rng.random() < 0.2 else ramp, blue))
    image.convert(rng.choice(JPEG_MODES)).save(buffer, "JPEG", **options)
    return buffer.getvalue()


def _colourful(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    ramp = Image.linear_gradient("L").rotate(90 * rng.randrange(4)).resize(size)
    noise = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    blue = Image.blend(ramp, noise, rng.choice((0.0, 0.1, 1.0)))
    return Image.merge("RGB", (ramp, noise if rng.random() < 0.2 else ramp, blue))


def gif_picture(rng: random.Random) -> bytes:
    """One picture or a short animation, with few or many colours."""
    size = rng.randint(1, 150), rng.randint(1, 100)
    count = rng.choice((1, 1, 1, 2, 4))
    frames = [
        _colourful(rng, size).quantize(rng.choice((2, 7, 16, 100, 256))) for _ in range(count)
    ]
    options: dict[str, object] = {"interlace": rng.randrange(2)}
    if count > 1:
        options |= {"save_all": True, "append_images": frames[1:], "loop": 0, "duration": 80}
    if rng.random() < 0.2:
        options["comment"] = rng.randbytes(rng.randint(1, 300))
    buffer = io.BytesIO()
    frames[0].save(buffer, "GIF", **options)
    return buffer.getvalue()


def bmp_picture(rng: random.Random) -> bytes:
    """All numbers of bits, and now and then bytes that belong to nothing at the end."""
    size = rng.randint(1, 200), rng.randint(1, 120)
    buffer = io.BytesIO()
    _colourful(rng, size).convert(rng.choice(BMP_MODES)).save(buffer, "BMP")
    return buffer.getvalue() + rng.choice((b"", b"", b"\0\0", rng.randbytes(rng.randint(1, 90))))


def borders(data: bytes) -> list[int]:
    if data.startswith(b"\xff\xd8"):
        found, start = segments(data)
        return [0, 2, *(segment.end for segment in found), start, len(data)]
    if data.startswith(b"GIF"):
        parts = blocks(data)
        return [0, *(part.offset + part.length for part in parts)]
    if data.startswith(b"BM"):
        info = read_info(data)
        return [0, 14, 54, info.start if info else 54, len(data)]
    places, position = [0, 8], 8
    while position < len(data):
        position += struct.unpack_from(">I", data, position)[0] + 12
        places.append(position)
    return places


def damage(data: bytes, rng: random.Random) -> tuple[bytes, list[str]]:
    """A few changes, half of them close to where a chunk begins."""
    changed = bytearray(data)
    log = []
    near = borders(data)
    for _ in range(rng.randint(1, 5)):
        place = rng.randint(0, len(changed))
        if rng.random() < 0.5:
            place = min(len(changed), max(0, rng.choice(near) + rng.randint(-14, 14)))
        junk = rng.randbytes(rng.randint(1, 14))
        if rng.random() < 0.15:
            junk = rng.randbytes(4) + rng.choice(NAMES) + rng.randbytes(rng.randint(0, 6))
        kind = rng.choice(("insert", "insert", "overwrite", "cut"))
        if kind == "insert":
            changed[place:place] = junk
        elif kind == "overwrite":
            changed[place : place + len(junk)] = junk
        else:
            del changed[place : place + min(len(junk), 11)]  # never a whole chunk
        log.append(f"{kind} {len(junk)} at {place}")
    return bytes(changed), log


def pixels(data: bytes) -> tuple[tuple[int, int], str, bytes]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size, image.mode, image.convert("RGBA").tobytes()


MAKERS = {
    FileType.PNG: picture,
    FileType.JPEG: jpeg_picture,
    FileType.GIF: gif_picture,
    FileType.BMP: bmp_picture,
}


def one_case(file_type: FileType, seed: int, budget: float) -> tuple[str, str]:
    rng = random.Random(seed)
    is_png = file_type is FileType.PNG
    original = MAKERS[file_type](rng)
    damaged, log = damage(original, rng)
    begin = time.process_time()  # does not depend on what else the computer does
    try:
        result = repair(file_type, damaged, time.monotonic() + budget)
    except NeedFixError:
        return "refused", ""  # damage can make a picture far too large
    except Exception as error:  # any crash is what we are looking for
        return "crash", f"seed {seed}: {type(error).__name__}: {error}; {', '.join(log)}"
    seconds = time.process_time() - begin
    if seconds > budget + _LATE:
        return "LATE", f"seed {seed}: {seconds:.0f} s; {', '.join(log)}"
    if apply_edits(damaged, result.edits) != result.data:
        return "WRONG", f"seed {seed}: the edits do not lead to the result; {', '.join(log)}"
    if not is_png:
        if result.outcome is Outcome.VERIFIED:
            return "WRONG", f"seed {seed}: {', '.join(log)}"
        return str(result.outcome), ""
    if result.outcome is Outcome.VERIFIED and result.data != original:
        # Inserted bytes can always be removed again. Other damage may leave nothing of a
        # chunk that says who wrote the file, but the picture must be the same.
        only_junk = all(entry.startswith("insert") for entry in log)
        if only_junk or pixels(result.data) != pixels(original):
            return "WRONG", f"seed {seed}: {', '.join(log)}"
        return "verified without a side chunk", ""
    return str(result.outcome), ""


def cases(file_type: FileType, seeds: range, budget: float) -> list[tuple[str, str]]:
    return [one_case(file_type, seed, budget) for seed in seeds]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--type", choices=list(FileType), type=FileType, default="png")
    parser.add_argument("--cases", type=int, default=2000)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--seed", type=int, default=1, help="number of the first case")
    parser.add_argument("--budget", type=float, default=1.0, help="seconds for each file")
    args = parser.parse_args()
    counts: Counter[str] = Counter()
    with ProcessPoolExecutor(args.jobs) as pool:
        parts = [
            range(first, min(first + 50, args.seed + args.cases))
            for first in range(args.seed, args.seed + args.cases, 50)
        ]
        types = [args.type] * len(parts)
        for results in pool.map(cases, types, parts, [args.budget] * len(parts)):
            for outcome, detail in results:
                counts[outcome] += 1
                if detail:
                    print(outcome, detail, flush=True)
    print(dict(counts))
    return 1 if counts["WRONG"] or counts["crash"] or counts["LATE"] else 0


if __name__ == "__main__":
    sys.exit(main())
