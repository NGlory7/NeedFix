"""Tell somebody who waits at a terminal that something still happens."""

import contextlib
import shutil
import threading
import time
import unicodedata
from collections.abc import Iterator
from typing import TextIO

from needfix import messages

_LONGEST_NAME = 40


def _fitting(name: str, seconds: int) -> str:
    """The text without a line break, however narrow the terminal is."""
    room = shutil.get_terminal_size().columns - 1
    rest = len(messages.waiting("", seconds))
    # Letters of some languages are twice as wide.
    name = "".join(c if c.isascii() else c + ("" if _is_narrow(c) else " ") for c in name)
    return messages.waiting(name[: max(0, min(_LONGEST_NAME, room - rest))], seconds)[:room]


def _is_narrow(letter: str) -> bool:
    return unicodedata.east_asian_width(letter) not in "WF"


@contextlib.contextmanager
def waiting(name: str, stream: TextIO, after: float = 2.0, every: float = 1.0) -> Iterator[None]:
    """Show the seconds on a line of its own that disappears in the end.

    Nothing is shown at the beginning, because most files do not take that long, and nothing at
    all if the stream is no terminal."""
    if not stream.isatty():
        yield
        return
    begin, done, widest = time.monotonic(), threading.Event(), 0

    def show() -> None:
        nonlocal widest
        pause = after
        while not done.wait(pause):
            text = _fitting(name, int(time.monotonic() - begin))
            widest = max(widest, len(text))
            stream.write(f"\r{text}")
            stream.flush()
            pause = every

    def show_if_possible() -> None:
        with contextlib.suppress(OSError, ValueError):  # the terminal may be gone
            show()

    thread = threading.Thread(target=show_if_possible, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        if widest:
            with contextlib.suppress(OSError, ValueError):
                stream.write("\r" + " " * widest + "\r")
                stream.flush()
