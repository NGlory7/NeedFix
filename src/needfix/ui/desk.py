"""What is on the repair screen: one file, or none before the first one is dropped."""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from needfix.session import AnySession

type Save = Callable[[bytes, bool], Path]
"""Writes the file and returns where it is. The flag allows to overwrite another file."""


@dataclass(frozen=True, slots=True)
class Job:
    """A file that is being repaired."""

    session: AnySession
    name: str
    save: Save | None = None
    """How to write the result next to the file. A browser does not tell where a dropped file
    comes from, so the result of such a file is downloaded."""
    download: str = ""
    """The name for that."""


type Open = Callable[[str, bytes], Job]
"""Makes a job of a name and the content of a file, or refuses it with a NeedFixError."""


class OtherFileError(Exception):
    """The page shows a file that is not on the desk any more."""


class Desk:
    def __init__(self, open_file: Open, job: Job | None = None) -> None:
        self._open, self._job = open_file, job
        self._number = 1
        self._changing = threading.Lock()

    def start(self) -> None:
        """Begin with the first file, if there is one."""
        if self._job:
            self._job.session.start()

    @property
    def now(self) -> tuple[int, Job | None]:
        """The file and a number that no other file has had."""
        with self._changing:
            return self._number, self._job

    def put(self, name: str, data: bytes, shown: int | None = None) -> None:
        """Begin with another file. If it is refused, the old one stays.

        Sending a file takes a while. If the one that was shown before is not there any more,
        somebody has opened another one in the meantime, and that stays."""
        self._change(self._open(name, data), shown)

    def clear(self, shown: int | None = None) -> None:
        self._change(None, shown)

    def _change(self, job: Job | None, shown: int | None) -> None:
        with self._changing:
            if shown is not None and shown != self._number:
                raise OtherFileError
            old, self._job = self._job, job
            self._number += 1
        if job:
            job.session.start()
        if old:
            old.session.close()  # ends its processes, which may take a moment
