"""The only module that touches user files."""

import contextlib
import os
from pathlib import Path

from needfix import messages

MAX_INPUT_BYTES = 50 * 1024 * 1024


class NeedFixError(Exception):
    """A problem whose message is shown to the user as is."""


def read_input(path: Path, max_bytes: int = MAX_INPUT_BYTES) -> bytes:
    """Read a whole file, refusing empty files and files over the limit."""
    if path.is_dir():
        raise NeedFixError(messages.is_a_folder(path))
    try:
        with path.open("rb") as file:
            data = file.read(max_bytes + 1)
    except FileNotFoundError:
        raise NeedFixError(messages.not_found(path)) from None
    except OSError as error:
        raise NeedFixError(messages.cannot_read(path, error)) from error
    if not data:
        raise NeedFixError(messages.is_empty(path))
    if len(data) > max_bytes:
        raise NeedFixError(messages.too_large(path, max_bytes))
    return data


def check_output(path: Path, *, source: Path, force: bool = False) -> None:
    """Refuse to overwrite the source file, and any other file without force."""
    if path.is_dir():
        raise NeedFixError(messages.is_a_folder(path))
    if not path.parent.is_dir():
        raise NeedFixError(messages.no_folder(path.parent))
    if path.exists():
        if os.path.samefile(path, source):
            raise NeedFixError(messages.would_overwrite_input(path))
        if not force:
            raise NeedFixError(messages.already_exists(path))


def write_output(path: Path, data: bytes, *, source: Path, force: bool = False) -> None:
    """Write data in one step, so a failure never leaves a partial file behind."""
    check_output(path, source=source, force=force)
    # A plain open keeps the user's default permissions, unlike tempfile.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("xb") as file:
            file.write(data)
        os.replace(temporary, path)
    except OSError as error:
        raise NeedFixError(messages.cannot_write(path, error)) from error
    finally:  # also when the user interrupts the program
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
