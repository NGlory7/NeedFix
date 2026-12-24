"""Repair damaged JPEG files on the screen's session with a simulated person.

    python tools/try_screen.py FOLDER --count 10 --limit 12 --files 2 --jobs 8

The person knows the original, points roughly at the first place that looks wrong and takes
the choice with which the picture is right for the longest stretch. Prints how many pictures
are at least 95 % right before and after, and how long the questions took.
"""

import argparse
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))

from person import Person, settled

from needfix.bench import BenchCase, iter_cases, right_share
from needfix.errors import NeedFixError
from needfix.identify import FileType
from needfix.screens import open_session

_NEARLY_RIGHT = 0.95


def try_one(case: BenchCase, budget: float, jobs: int, seconds: float) -> dict[str, object]:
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
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--budget", type=float, default=20)
    parser.add_argument("--seconds", type=float, default=120, help="for the person")
    parser.add_argument("--files", type=int, default=2, help="files at the same time")
    parser.add_argument("--jobs", type=int, default=8, help="processes for each file")
    args = parser.parse_args()
    cases = iter_cases(
        args.folder, args.seed, insertions=args.count, limit=args.limit, types=[FileType.JPEG]
    )
    begin = time.monotonic()
    with ThreadPoolExecutor(args.files) as pool:
        results = list(
            pool.map(lambda case: try_one(case, args.budget, args.jobs, args.seconds), cases)
        )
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
    print(f"engine : {sum(asked)}/{len(asked)} of its own questions had a right choice")
    print(f"took   : {time.monotonic() - begin:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
