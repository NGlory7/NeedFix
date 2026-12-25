"""Measure success on healthy files that are damaged on purpose."""

import io
import random
import time
import zlib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

from needfix import messages
from needfix.corrupt import CorruptionOptions, CorruptionResult, JunkStyle, corrupt
from needfix.errors import NeedFixError
from needfix.files import read_input
from needfix.formats import Outcome, RepairResult, analyze, repair
from needfix.formats.png import SIGNATURE
from needfix.identify import FileType, identify
from needfix.workers import run_all

DEFAULT_SIZE = 420
"""The longest side of pictures that are turned into another format."""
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
    nearly_right: int = 0
    """Pictures of which at least 95 % are right. Only JPEG files are compared this way."""
    right: float = 0.0
    """The sum of the shares that are right."""

    def __add__(self, other: "RepairCounts") -> "RepairCounts":
        return RepairCounts(
            self.exact + other.exact,
            self.verified + other.verified,
            self.falsely_verified + other.falsely_verified,
            self.total + other.total,
            self.nearly_right + other.nearly_right,
            self.right + other.right,
        )


_NEARLY = 0.95
_SAME_SHADE = 6


def right_share(original: bytes, repaired: bytes) -> float:
    """How much of a picture has the right brightness, looked at in squares of 8 pixels."""
    try:
        one, other = (_brightness(data) for data in (original, repaired))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return 0.0
    if one.size != other.size:
        return 0.0
    squares = ImageChops.difference(one, other).reduce(8).tobytes()
    return sum(value <= _SAME_SHADE for value in squares) / len(squares)


def _brightness(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("L")


@dataclass(frozen=True, slots=True)
class RepairSummary:
    """Results for each file type and junk style, and how long each repair took."""

    counts: Mapping[tuple[FileType, JunkStyle], RepairCounts]
    seconds: tuple[float, ...]

    @property
    def pictures(self) -> tuple[int, int, float] | None:
        """Of those without checksums, how many are nearly right, how many there are, and the mean
        share of what is right in them."""
        cases = [counts for (kind, _), counts in self.counts.items() if kind is not FileType.PNG]
        total = sum(counts.total for counts in cases)
        if not total:
            return None
        share = sum(counts.right for counts in cases) / total
        return sum(counts.nearly_right for counts in cases), total, share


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


def _converted(data: bytes, file_type: FileType, size: int) -> bytes:
    """The picture in another format, and no side longer than `size`."""
    if file_type is FileType.PNG:
        return _to_png(data, size)
    with Image.open(io.BytesIO(data)) as image:
        small = image.convert("RGB")
    small.thumbnail((size, size))
    buffer = io.BytesIO()
    if file_type is FileType.GIF:
        small.quantize(256).save(buffer, "GIF")
    else:
        small.save(buffer, file_type.name)
    return buffer.getvalue()


def iter_cases(
    folder: Path,
    seed: int,
    min_bytes: int = 5 * 1024,
    max_bytes: int = 2 * 1024 * 1024,
    insertions: int = 10,
    limit: int | None = None,
    types: Iterable[FileType] = tuple(FileType),
    convert: FileType | None = None,
    convert_size: int = DEFAULT_SIZE,
) -> Iterator[BenchCase]:
    """Damage every suitable image below the folder once with each style of junk.

    With a limit, the seed chooses that many files. With `convert`, images of every type
    are first turned into files of that one, with at most `convert_size` pixels on a side.
    """
    if not folder.is_dir():
        raise NeedFixError(messages.not_a_folder(folder))
    if convert is not None:
        types = tuple(FileType)
    files = (file for file in _suitable_files(folder, min_bytes, max_bytes) if file[1] in types)
    if limit is not None:
        names = [path for path, _, _ in files]
        chosen = set(random.Random(seed).sample(names, min(limit, len(names))))
        files = (
            file for file in _suitable_files(folder, min_bytes, max_bytes) if file[0] in chosen
        )
    for path, file_type, original in files:
        if convert is not None:
            file_type, original = convert, _converted(original, convert, convert_size)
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
    if not _is_proven(case, task):
        return None
    start = time.monotonic()
    try:
        result = repair(case.type, case.damaged.data, start + task.budget, task.search_jobs)
    except NeedFixError:  # damage can make a picture look far too large
        result = RepairResult(Outcome.FAILED, case.damaged.data, (), (), 0, 0)
    seconds = time.monotonic() - start
    exact = result.data == case.original
    verified = result.outcome is Outcome.VERIFIED
    share = right_share(case.original, result.data) if case.type is not FileType.PNG else 0.0
    counts = RepairCounts(exact, verified, verified and not exact, 1, share >= _NEARLY, share)
    return case, counts, seconds


def _is_proven(case: BenchCase, task: _RepairTask) -> bool:
    """Whether the original is right, as far as its format allows to prove it."""
    if case.type is not FileType.PNG:
        structure = analyze(case.type, case.original)
        return structure.checked and structure.healthy
    start = time.monotonic()
    result = repair(case.type, case.original, start + task.budget, task.search_jobs)
    return not result.edits and result.outcome is Outcome.VERIFIED


def run_repair_bench(
    cases: Iterable[BenchCase], budget: float, jobs: int, search_jobs: int = 1
) -> RepairSummary:
    """Repair every case: `jobs` at the same time, each one with `search_jobs` processes."""
    counts: dict[tuple[FileType, JunkStyle], RepairCounts] = {}
    seconds = []
    tasks = (_RepairTask(case, budget, search_jobs) for case in cases)
    for result in run_all(_repair_case, tasks, jobs):
        if result is None:
            continue
        case, new, duration = result
        counts[case.type, case.style] = counts.get((case.type, case.style), RepairCounts()) + new
        seconds.append(duration)
    return RepairSummary(counts, tuple(seconds))
