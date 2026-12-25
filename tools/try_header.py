"""Write over single bytes in the headers of files, and see what the repair brings back.

    python tools/try_header.py FOLDER --type bmp --limit 20 --jobs 8
    python tools/try_header.py FOLDER --type gif --as-size 420 --bytes 2

`needfix corrupt` only changes the first ten bytes, but the size of the picture and much else
stands behind them. This changes any byte in front of the pixels, but none of a palette, because
nothing in the file tells what a lost colour was.
"""

import argparse
import random
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from needfix.bench import DEFAULT_SIZE, iter_cases, right_share
from needfix.formats import Outcome, analyze, repair
from needfix.formats.gif import blocks
from needfix.identify import FileType, identify

RIGHT = 0.95


def places_of(file_type: FileType, data: bytes) -> list[int]:
    """The bytes in front of the pixels that are not colours."""
    if file_type is FileType.GIF:
        first = next(part.picture for part in blocks(data) if part.picture)
        colours = {
            place
            for part in blocks(data)
            if part.label == "palette"
            for place in range(part.offset, part.offset + part.length)
        }
        own = range(first.offset + 10, first.data - 1)
        return [n for n in range(first.data) if n not in colours and n not in own]
    regions = analyze(file_type, data).regions
    end = {"png": "IDAT", "jpeg": "scan", "bmp": "palette"}[file_type]
    last = next((r.offset for r in regions if r.label.startswith((end, "pixels"))), 0)
    colours = {
        place
        for region in regions
        if region.label == "PLTE"
        for place in range(region.offset, region.offset + region.length)
    }
    return [place for place in range(last) if place not in colours]


def attempt(task: tuple[FileType, bytes, tuple[int, ...], int, float]) -> tuple[str, bool]:
    file_type, data, places, seed, budget = task
    rng, damaged = random.Random(seed), bytearray(data)
    for place in places:
        damaged[place] ^= rng.randrange(1, 256)
    recognised = identify(bytes(damaged)).likely is file_type
    result = repair(file_type, bytes(damaged), time.monotonic() + budget, 1)
    if not recognised:
        return "not recognised", result.data == data
    if result.outcome is Outcome.FAILED or right_share(data, result.data) < RIGHT:
        return "wrong", False
    return "right", result.data == data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--type", type=FileType, choices=list(FileType), required=True)
    parser.add_argument("--as-size", type=int, help="turn every picture into this type first")
    parser.add_argument("--limit", type=int, default=20, help="number of files")
    parser.add_argument("--tries", type=int, default=20, help="damaged copies of each file")
    parser.add_argument("--bytes", type=int, default=1, help="wrong bytes in each copy")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--budget", type=float, default=20.0)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    cases = iter_cases(
        args.folder,
        args.seed,
        types=(args.type,),
        limit=None if args.as_size is None else args.limit,
        convert=None if args.as_size is None else args.type,
        convert_size=args.as_size or DEFAULT_SIZE,
    )
    files = [*{case.name: case.original for case in cases}.values()]
    rng = random.Random(args.seed)
    if len(files) > args.limit:
        files = rng.sample(files, args.limit)
    tasks = [
        (args.type, data, tuple(rng.sample(places, args.bytes)), rng.randrange(2**32), args.budget)
        for data in files
        if (places := places_of(args.type, data))
        for _ in range(args.tries)
    ]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = Counter(pool.map(attempt, tasks, chunksize=4))
    print(f"{args.type}: {len(files)} files, {len(tasks)} copies, {args.bytes} wrong byte(s)")
    for kind in ("right", "wrong", "not recognised"):
        count = results[kind, True] + results[kind, False]
        print(f"  {kind:15} {count:5}   the same as before: {results[kind, True]}")


if __name__ == "__main__":
    main()
