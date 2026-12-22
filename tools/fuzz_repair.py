"""Damage small PNG files at random and check that a wrong repair is never called verified.

    python tools/fuzz_repair.py --cases 20000 --jobs 12 --seed 1

Prints how the repairs ended. Every wrong result that was called verified, and every
crash, is described so that it can be repeated, and makes the exit code 1.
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

from needfix.formats import repair
from needfix.formats.base import Outcome
from needfix.identify import FileType

MODES = ("L", "RGB", "RGBA", "LA", "P", "1")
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


def borders(data: bytes) -> list[int]:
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


def one_case(seed: int, budget: float) -> tuple[str, str]:
    rng = random.Random(seed)
    original = picture(rng)
    damaged, log = damage(original, rng)
    try:
        result = repair(FileType.PNG, damaged, time.monotonic() + budget)
    except Exception as error:  # any crash is what we are looking for
        return "crash", f"seed {seed}: {type(error).__name__}: {error}; {', '.join(log)}"
    if result is None:
        return "unsupported", ""
    if result.outcome is Outcome.VERIFIED and result.data != original:
        # Inserted bytes can always be removed again. Other damage may leave nothing of a
        # chunk that says who wrote the file, but the picture must be the same.
        only_junk = all(entry.startswith("insert") for entry in log)
        if only_junk or pixels(result.data) != pixels(original):
            return "WRONG", f"seed {seed}: {', '.join(log)}"
        return "verified without a side chunk", ""
    return str(result.outcome), ""


def cases(seeds: range, budget: float) -> list[tuple[str, str]]:
    return [one_case(seed, budget) for seed in seeds]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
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
        for results in pool.map(cases, parts, [args.budget] * len(parts)):
            for outcome, detail in results:
                counts[outcome] += 1
                if detail:
                    print(outcome, detail, flush=True)
    print(dict(counts))
    return 1 if counts["WRONG"] or counts["crash"] else 0


if __name__ == "__main__":
    sys.exit(main())
