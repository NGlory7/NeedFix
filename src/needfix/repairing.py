"""Repair files on the disk: one, or all of a folder."""

import re
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from os.path import normcase
from pathlib import Path

from needfix import messages
from needfix.errors import NeedFixError
from needfix.extra import Extra, find_extra
from needfix.files import check_output, read_input, write_output
from needfix.formats import Outcome, RepairResult, repair
from needfix.identify import FileType, Identification, SignatureMatch, identify
from needfix.preview import SHOWN, preview
from needfix.waiting import waiting

_SUFFIXES = {FileType.JPEG: ".jpg", FileType.GIF: ".gif", FileType.BMP: ".bmp"}
"""How the names of repaired files end. All others end with `.png`."""
_GOOD = (Outcome.VERIFIED, Outcome.OPENS)
_PICTURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}
_OUR_OWN = re.compile(r"\.(fixed\.(png|jpg|gif|bmp)|preview\.png|extra\.\w+|truth\.json)$")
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
    stays: bool = False
    """Whether the output was there already and was not written again."""
    preview: Path | None = None
    """The part that opens, if other programs refuse the output."""
    preview_stays: bool = False
    """Whether such a file was there already and was not written again."""

    @property
    def is_healthy(self) -> bool:
        return self.result.outcome in _GOOD and not self.result.edits


@dataclass(frozen=True, slots=True)
class Entry:
    """One file of a folder. If it was not repaired, there is either a problem, or it is no
    picture."""

    name: str
    repaired: Repaired | None = None
    problem: str | None = None
    is_done: bool = False
    """Whether it was repaired before."""
    is_own: bool = False
    """Whether it was skipped because its name is that of a result."""


def output_name(stem: str, file_type: FileType | None) -> str:
    return f"{stem}.fixed{_SUFFIXES.get(file_type or FileType.PNG, '.png')}"


def preview_name(stem: str) -> str:
    return f"{stem}.preview.png"


def better_name(name: str, file_type: FileType | None) -> str | None:
    """The name with the extension that fits to the type, or None if it has it already."""
    if file_type is None:
        return None
    right = _SUFFIXES.get(file_type, ".png")
    path = Path(name)
    now = path.suffix.lower()
    if now == right or (now == ".jpeg" and file_type is FileType.JPEG):
        return None
    # An extension of another picture is wrong, and any other one may belong to the name.
    return path.stem + right if now in _PICTURE_SUFFIXES else name + right


def repair_file(
    source: Path, data: bytes, found: Identification, output: Path, stem: str, options: Options
) -> Repaired | None:
    """Repair a file, or return None if it is not known to be a picture.

    What is hidden in it is written next to the output. If only that is missing yet, the output
    stays as it is."""
    # Check the output first, so that nobody waits a minute for a refusal.
    hidden = _hidden_outputs(output, stem)
    stays = output.is_file() and options.extra and not options.force and not hidden
    check_output(output, source=source, force=options.force or stays)
    file_type = options.file_type or found.likely
    if file_type is None:
        return None
    shown = None if stays or file_type not in SHOWN else output.with_name(preview_name(stem))
    if shown and normcase(shown) == normcase(output):
        shown = None
    with waiting(source.name, sys.stderr):
        result = repair(file_type, data, time.monotonic() + options.budget, options.jobs)
    if not (options.file_type or found.best) and result.outcome not in _GOOD:
        return None  # it was only a guess
    extra = find_extra(data, result.edits)
    extra_output = None
    if extra and options.extra:
        extra_output = output.with_name(f"{stem}.extra.{extra.suffix}")
        check_output(extra_output, source=source, force=options.force)
    if stays and not extra:
        raise NeedFixError(messages.already_exists(output))
    is_partial = result.outcome is Outcome.PARTIAL
    written = output if result.edits and result.outcome is not Outcome.FAILED else None
    if written and not stays:
        write_output(written, result.data, source=source, force=options.force)
    # Without edits there is no output, but the file itself does not open either.
    part = preview(file_type, result.data) if shown and is_partial else None
    # Another file may have the same one. The result does not depend on it.
    taken = part is not None and shown is not None and shown.exists() and not options.force
    if shown and part and not taken:
        write_output(shown, part, source=source, force=options.force)
    if extra and extra_output:
        write_output(extra_output, extra.data, source=source, force=options.force)
    match = next(c.signature for c in found.candidates if c.type is file_type)
    return Repaired(
        file_type,
        match,
        result,
        written,
        extra,
        extra_output,
        bool(stays),
        shown if part else None,
        taken,
    )


def _hidden_outputs(output: Path, stem: str) -> bool:
    """Whether the hidden data of this file was written before."""
    begin = f"{stem}.extra."
    try:
        return any(path.name.startswith(begin) for path in output.parent.iterdir())
    except OSError:
        return False


def repair_folder(folder: Path, target: Path, options: Options) -> Iterator[Entry]:
    """Repair all files of a folder, but not those in the folders within it."""
    if options.file_type is not None:
        raise NeedFixError(messages.TYPE_NEEDS_A_FILE)
    try:
        paths = sorted(path for path in folder.iterdir() if path.is_file())
    except OSError as error:
        raise NeedFixError(messages.cannot_read(folder, error)) from error
    for path in paths:
        yield Entry(path.name, is_own=True) if is_own(path) else _entry(path, target, options)


def is_own(path: Path) -> bool:
    """Whether the file has a name that this program gives to what it writes."""
    return _OUR_OWN.search(path.name.lower()) is not None


def make_folder(target: Path) -> None:
    """Make the folder for the results, but not the ones that it lies in."""
    try:
        target.mkdir(exist_ok=True)
    except OSError as error:
        raise NeedFixError(messages.cannot_write(target, error)) from error


def _entry(path: Path, target: Path, options: Options) -> Entry:
    """Repair one of many files. Whatever goes wrong with it, the others come next."""
    try:
        data = read_input(path)
        found = identify(data)
        if found.likely is None:
            return Entry(path.name)
        # The whole name is used, because a.png and a.dat may both be there, or come later.
        output = target / output_name(path.name, found.likely)
        shown = target / preview_name(path.name)
        if (output.exists() or shown.exists()) and not options.force:
            if not options.extra or _hidden_outputs(output, path.name):
                return Entry(path.name, is_done=True)
            try:
                done = repair_file(path, data, found, output, path.name, options)
            except NeedFixError:  # nothing is hidden in it
                return Entry(path.name, is_done=True)
            return Entry(path.name, _light(done), is_done=True)
        return Entry(path.name, _light(repair_file(path, data, found, output, path.name, options)))
    except NeedFixError as error:
        return Entry(path.name, problem=str(error))
    except Exception:
        return Entry(path.name, problem=messages.UNEXPECTED)


def _light(done: Repaired | None) -> Repaired | None:
    """Without the content of the files, because a folder may hold thousands of them."""
    if done is None:
        return None
    extra = done.extra and replace(done.extra, data=b"")
    return replace(done, result=replace(done.result, data=b""), extra=extra)
