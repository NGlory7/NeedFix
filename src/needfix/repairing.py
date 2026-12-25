"""Repair files on the disk: one, or all of a folder."""

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from needfix import messages
from needfix.errors import NeedFixError
from needfix.extra import Extra, find_extra
from needfix.files import check_output, read_input, write_output
from needfix.formats import Outcome, RepairResult, repair
from needfix.identify import FileType, Identification, SignatureMatch, identify

_SUFFIXES = {FileType.JPEG: ".jpg", FileType.GIF: ".gif", FileType.BMP: ".bmp"}
"""How the names of repaired files end. All others end with `.png`."""
_OUR_OWN = re.compile(r"\.(fixed\.(png|jpg|gif|bmp)|extra\.\w+|truth\.json)$")
"""The names of files that this program writes."""


@dataclass(frozen=True, slots=True)
class Options:
    file_type: FileType | None
    budget: float
    jobs: int
    force: bool
    extra: bool
    """Whether to save what is hidden behind the end."""


@dataclass(frozen=True, slots=True)
class Repaired:
    """What was done with one file."""

    file_type: FileType
    signature: SignatureMatch
    result: RepairResult
    output: Path | None
    extra: Extra | None
    extra_output: Path | None

    @property
    def is_healthy(self) -> bool:
        good = self.result.outcome in (Outcome.VERIFIED, Outcome.OPENS)
        return good and not self.result.edits


@dataclass(frozen=True, slots=True)
class Entry:
    """One file of a folder. If it was not repaired, there is either a problem, or it is no
    picture."""

    name: str
    repaired: Repaired | None = None
    problem: str | None = None
    is_done: bool = False
    """Whether it was repaired before."""


def output_name(stem: str, file_type: FileType | None) -> str:
    return f"{stem}.fixed{_SUFFIXES.get(file_type or FileType.PNG, '.png')}"


def repair_file(
    source: Path, data: bytes, found: Identification, output: Path, stem: str, options: Options
) -> Repaired | None:
    """Repair a file, or return None if it is not known to be a picture.

    What is hidden in it is written next to the output."""
    # Check the output first, so that nobody waits a minute for a refusal.
    check_output(output, source=source, force=options.force)
    file_type = options.file_type or (found.best.type if found.best else None)
    if file_type is None:
        return None
    result = repair(file_type, data, time.monotonic() + options.budget, options.jobs)
    extra = find_extra(data, result.edits)
    extra_output = None
    if extra and options.extra:
        extra_output = output.with_name(f"{stem}.extra.{extra.suffix}")
        check_output(extra_output, source=source, force=options.force)
    written = output if result.edits and result.outcome is not Outcome.FAILED else None
    if written:
        write_output(written, result.data, source=source, force=options.force)
    if extra and extra_output:
        write_output(extra_output, extra.data, source=source, force=options.force)
    match = next(c.signature for c in found.candidates if c.type is file_type)
    return Repaired(file_type, match, result, written, extra, extra_output)


def repair_folder(folder: Path, target: Path, options: Options) -> Iterator[Entry]:
    """Repair all files of a folder, but not those in the folders within it."""
    if options.file_type is not None:
        raise NeedFixError(messages.TYPE_NEEDS_A_FILE)
    try:
        paths = sorted(path for path in folder.iterdir() if path.is_file())
        target.mkdir(exist_ok=True)
    except OSError as error:
        raise NeedFixError(messages.cannot_read(folder, error)) from error
    taken: set[Path] = set()
    for path in paths:
        if not _OUR_OWN.search(path.name.lower()):
            yield _entry(path, target, taken, options)


def _entry(path: Path, target: Path, taken: set[Path], options: Options) -> Entry:
    try:
        data = read_input(path)
        found = identify(data)
        if found.best is None:
            return Entry(path.name)
        stem = path.stem
        output = target / output_name(stem, found.best.type)
        if output in taken:  # a.png and a.dat may both be damaged
            stem = path.name
            output = target / output_name(stem, found.best.type)
        taken.add(output)
        if output.exists() and not options.force:
            return Entry(path.name, is_done=True)
        return Entry(path.name, repair_file(path, data, found, output, stem, options))
    except NeedFixError as error:
        return Entry(path.name, problem=str(error))
