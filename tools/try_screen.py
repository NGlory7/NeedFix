"""Repair damaged files on the screen's session with a simulated person.

    python tools/try_screen.py FOLDER --count 10 --limit 12 --files 2 --jobs 8
    python tools/try_screen.py FOLDER --type gif --as-size 420 --most 3

The person knows the original, points roughly at the first place that looks wrong and takes
the choice that looks best. Prints how many pictures are at least 95 % right before and after,
and how long the questions took.
"""

import argparse
import statistics
import sys
import time
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))

from bitmap_person import BitmapPerson, Pages
from person import Person, settled

from needfix.bench import BenchCase, iter_cases, right_share
from needfix.errors import NeedFixError
from needfix.formats.gif import blocks
from needfix.identify import FileType
from needfix.screens import open_session

_NEARLY_RIGHT = 0.95


def pages_with_junk(case: BenchCase) -> tuple[int, ...]:
    """The numbers of the pictures of a healthy file into which junk was put."""
    if case.type is not FileType.GIF:
        return (0,)
    ends = [block.picture.end or 0 for block in blocks(case.original) if block.picture]
    found, moved = set(), 0
    for junk in case.damaged.insertions:  # their places are those in the damaged file
        place = junk.offset - moved
        moved += junk.length
        found.add(bisect_right(ends, place))
    return tuple(sorted(number for number in found if number < len(ends))) or (0,)


def try_bitmap(
    case: BenchCase, budget: float, jobs: int, seconds: float, most: int
) -> dict[str, object]:
    session = open_session(case.type, case.damaged.data, budget, jobs)
    session.start()
    try:
        person = BitmapPerson(session, Pages(case.type, case.original), pages_with_junk(case))
        settled(session, budget + 60)
        before = person.share()
        view = person.finish(most, seconds)
        return {
            "name": f"{case.name} {case.style}",
            "before": before,
            "after": person.share(),
            "phase": view.phase,
            "questions": person.questions,
            "waits": person.waits,
            "ranks": person.ranks,
            "asked": [],
        }
    except NeedFixError as error:
        return {"name": f"{case.name} {case.style}", "error": str(error)}
    finally:
        session.close()


def try_one(
    case: BenchCase, budget: float, jobs: int, seconds: float, most: int
) -> dict[str, object]:
    if case.type is not FileType.JPEG:
        return try_bitmap(case, budget, jobs, seconds, most)
    session = open_session(FileType.JPEG, case.damaged.data, budget, jobs)
    session.start()
    try:
        person = Person(session, case.original, junk=case.damaged.insertions)
        settled(session, budget + 60)
        before = right_share(case.original, session.output().data)
        view = person.finish(seconds)
        after = right_share(case.original, session.output().data)
        return {
            "name": f"{case.name} {case.style}",
            "before": before,
            "after": after,
            "phase": view.phase,
            "questions": person.questions,
            "waits": person.waits,
            "ranks": person.ranks,
            "asked": person.asked_well,
        }
    except NeedFixError as error:
        return {"name": f"{case.name} {case.style}", "error": str(error)}
    finally:
        session.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("--type", choices=["jpeg", "gif", "bmp"], default="jpeg")
    parser.add_argument("--as-size", type=int, help="turn all pictures into this type and size")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--budget", type=float, default=20)
    parser.add_argument("--seconds", type=float, default=120, help="for the person")
    parser.add_argument("--most", type=int, default=20, help="questions in a GIF or BMP file")
    parser.add_argument("--files", type=int, default=2, help="files at the same time")
    parser.add_argument("--jobs", type=int, default=8, help="processes for each file")
    args = parser.parse_args()
    kind = FileType(args.type)
    convert = {"convert": kind, "convert_size": args.as_size} if args.as_size else {}
    cases = iter_cases(
        args.folder, args.seed, insertions=args.count, limit=args.limit, types=[kind], **convert
    )
    begin = time.monotonic()
    options = {name: getattr(args, name) for name in ("budget", "jobs", "seconds", "most")}
    with ProcessPoolExecutor(args.files) as pool:  # threads would slow each other down
        results = list(pool.map(partial(try_one, **options), cases))
    good = [result for result in results if "error" not in result]
    for result in results:
        if "error" in result:
            print(result["name"], result["error"])
        elif result["after"] < _NEARLY_RIGHT:
            print(f"{result['name']}: {result['before']:.0%} -> {result['after']:.0%}")
    waits = [wait for result in good for wait in result["waits"]] or [0.0]
    asked = [well for result in good for well in result["asked"]]
    for name in ("before", "after"):
        right = sum(result[name] >= _NEARLY_RIGHT for result in good)
        mean = statistics.mean(result[name] for result in good)
        print(f"{name:7}: {right}/{len(results)} nearly right, {mean:.0%} on average")
    print(f"pointed: {sum(r['questions'] for r in good) / len(good):.1f} times for each file")
    print(f"waited : {statistics.median(waits):.1f} s (median), {max(waits):.1f} s (longest)")
    print("ranks  :", dict(sorted(Counter(rank for r in good for rank in r["ranks"]).items())))
    if asked:
        print(f"engine : {sum(asked)}/{len(asked)} of its own questions had a right choice")
    print(f"took   : {time.monotonic() - begin:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
