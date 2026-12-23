"""Measure success on healthy files that are damaged on purpose."""

import io
import random
import time
import zlib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from needfix import messages
from needfix.corrupt import CorruptionOptions, CorruptionResult, JunkStyle, corrupt
from needfix.errors import NeedFixError
from needfix.files import read_input
from needfix.formats import REPAIRABLE, Outcome, repair
from needfix.formats.png import SIGNATURE
from needfix.identify import FileType, identify
from needfix.workers import run_all

_SUFFIXES = {
    ".png": FileType.PNG,
    ".jpg": FileType.JPEG,
    ".jpeg": FileType.JPEG,
    ".gif": FileType.GIF,
    ".bmp": FileType.BMP,
}


@dataclass(frozen=True, slots=True)
class BenchCase:
    name: str
    type: FileType
    style: JunkStyle
    original: bytes
    damaged: CorruptionResult


@dataclass(frozen=True, slots=True)
class BenchSummary:
    """Successful and total cases for each file type and junk style."""

    recognised: Mapping[tuple[FileType, JunkStyle], tuple[int, int]]


@dataclass(frozen=True, slots=True)
class RepairCounts:
    """`falsely_verified` results claim to be proven but differ from the original."""

    exact: int = 0
    verified: int = 0
    falsely_verified: int = 0
    total: int = 0


@dataclass(frozen=True, slots=True)
class RepairSummary:
    """Results for each file type and junk style, and how long each repair took."""

    counts: Mapping[tuple[FileType, JunkStyle], RepairCounts]
    seconds: tuple[float, ...]


def _recognised_as(data: bytes) -> FileType | None:
    best = identify(data).best
    return best.type if best else None


def _suitable_files(
    folder: Path, min_bytes: int, max_bytes: int
) -> Iterator[tuple[Path, FileType, bytes]]:
    for path in sorted(folder.rglob("*")):
        file_type = _SUFFIXES.get(path.suffix.lower())
        if file_type is None or not path.is_file():
            continue
        try:
            original = read_input(path, max_bytes)
        except NeedFixError:
            continue
        if len(original) >= min_bytes and _recognised_as(original) is file_type:
            yield path, file_type, original


def _to_png(data: bytes, size: int) -> bytes:
    """The picture as a PNG with one chunk of data and no side longer than `size`."""
    with Image.open(io.BytesIO(data)) as image:
        small = image.convert("RGB")
    small.thumbnail((size, size))
    buffer = io.BytesIO()
    small.save(buffer, "PNG")
    packed = buffer.getvalue()
    start, picture, position = b"", b"", len(SIGNATURE)
    while position < len(packed):
        end = position + 12 + int.from_bytes(packed[position : position + 4])
        if packed[position + 4 : position + 8] == b"IDAT":
            start, picture = start or packed[:position], picture + packed[position + 8 : end - 4]
        last, position = packed[position:end], end
    body = b"IDAT" + picture
    return start + len(picture).to_bytes(4) + body + zlib.crc32(body).to_bytes(4) + last


def iter_cases(
    folder: Path,
    seed: int,
    min_bytes: int = 5 * 1024,
    max_bytes: int = 2 * 1024 * 1024,
    insertions: int = 10,
    limit: int | None = None,
    types: Iterable[FileType] = tuple(FileType),
    as_png: int | None = None,
) -> Iterator[BenchCase]:
    """Damage every suitable image below the folder once with each style of junk.

    With a limit, the seed chooses that many files. With `as_png`, images of every type
    are first turned into PNG files of at most that many pixels on a side.
    """
    if not folder.is_dir():
        raise NeedFixError(messages.not_a_folder(folder))
    if as_png is not None:
        types = tuple(FileType)
    files = (file for file in _suitable_files(folder, min_bytes, max_bytes) if file[1] in types)
    if limit is not None:
        names = [path for path, _, _ in files]
        chosen = set(random.Random(seed).sample(names, min(limit, len(names))))
        files = (
            file for file in _suitable_files(folder, min_bytes, max_bytes) if file[0] in chosen
        )
    for path, file_type, original in files:
        if as_png is not None:
            file_type, original = FileType.PNG, _to_png(original, as_png)
        name = path.relative_to(folder).as_posix()
        for style in JunkStyle:
            # A seed of its own for each case, independent of the other files.
            case_seed = zlib.crc32(f"{seed}/{name}/{style}".encode())
            options = CorruptionOptions(
                seed=case_seed, insertions=insertions, styles=(style,), damage_header=True
            )
            yield BenchCase(name, file_type, style, original, corrupt(original, options))


def run_bench(cases: Iterable[BenchCase]) -> BenchSummary:
    recognised: dict[tuple[FileType, JunkStyle], tuple[int, int]] = {}
    for case in cases:
        hits, total = recognised.get((case.type, case.style), (0, 0))
        hit = _recognised_as(case.damaged.data) is case.type
        recognised[case.type, case.style] = (hits + hit, total + 1)
    return BenchSummary(recognised)


@dataclass(frozen=True, slots=True)
class _RepairTask:
    case: BenchCase
    budget: float
    search_jobs: int


def _repair_case(task: _RepairTask) -> tuple[BenchCase, RepairCounts, float] | None:
    """Repair one case, or return None when even the original cannot be proven right."""
    case = task.case
    start = time.monotonic()
    healthy = repair(case.type, case.original, start + task.budget, task.search_jobs)
    if healthy is None or healthy.edits or healthy.outcome is not Outcome.VERIFIED:
        return None
    start = time.monotonic()
    result = repair(case.type, case.damaged.data, start + task.budget, task.search_jobs)
    seconds = time.monotonic() - start
    if result is None:
        return None
    exact = result.data == case.original
    verified = result.outcome is Outcome.VERIFIED
    return case, RepairCounts(exact, verified, verified and not exact, 1), seconds


def run_repair_bench(
    cases: Iterable[BenchCase], budget: float, jobs: int, search_jobs: int = 1
) -> RepairSummary:
    """Repair every case: `jobs` at the same time, each one with `search_jobs` processes."""
    counts: dict[tuple[FileType, JunkStyle], RepairCounts] = {}
    seconds = []
    tasks = (_RepairTask(case, budget, search_jobs) for case in cases if case.type in REPAIRABLE)
    for result in run_all(_repair_case, tasks, jobs):
        if result is None:
            continue
        case, new, duration = result
        old = counts.get((case.type, case.style), RepairCounts())
        counts[case.type, case.style] = RepairCounts(
            old.exact + new.exact,
            old.verified + new.verified,
            old.falsely_verified + new.falsely_verified,
            old.total + new.total,
        )
        seconds.append(duration)
    return RepairSummary(counts, tuple(seconds))
