"""Measure success on healthy files that are damaged on purpose."""

import zlib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from needfix import messages
from needfix.corrupt import CorruptionOptions, CorruptionResult, JunkStyle, corrupt
from needfix.files import NeedFixError, read_input
from needfix.identify import FileType, identify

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


def _recognised_as(data: bytes) -> FileType | None:
    best = identify(data).best
    return best.type if best else None


def iter_cases(
    folder: Path, seed: int, min_bytes: int = 5 * 1024, max_bytes: int = 2 * 1024 * 1024
) -> Iterator[BenchCase]:
    """Damage every suitable image below the folder once with each style of junk."""
    if not folder.is_dir():
        raise NeedFixError(messages.not_a_folder(folder))
    for path in sorted(folder.rglob("*")):
        file_type = _SUFFIXES.get(path.suffix.lower())
        if file_type is None or not path.is_file():
            continue
        try:
            original = read_input(path, max_bytes)
        except NeedFixError:
            continue
        if len(original) < min_bytes or _recognised_as(original) is not file_type:
            continue
        name = path.relative_to(folder).as_posix()
        for style in JunkStyle:
            # A seed of its own for each case, independent of the other files.
            case_seed = zlib.crc32(f"{seed}/{name}/{style}".encode())
            options = CorruptionOptions(seed=case_seed, styles=(style,), damage_header=True)
            yield BenchCase(name, file_type, style, original, corrupt(original, options))


def run_bench(cases: Iterable[BenchCase]) -> BenchSummary:
    recognised: dict[tuple[FileType, JunkStyle], tuple[int, int]] = {}
    for case in cases:
        hits, total = recognised.get((case.type, case.style), (0, 0))
        hit = _recognised_as(case.damaged.data) is case.type
        recognised[case.type, case.style] = (hits + hit, total + 1)
    return BenchSummary(recognised)
