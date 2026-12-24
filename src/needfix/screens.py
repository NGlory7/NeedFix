"""Opens the repair screen's session for each type of file."""

from needfix import messages
from needfix.errors import NeedFixError
from needfix.identify import FileType
from needfix.jpeg_session import JpegSession
from needfix.png_session import PngSession
from needfix.session import DEFAULT_BUDGET, AnySession
from needfix.workers import DEFAULT_JOBS

_SESSIONS: dict[FileType, type[AnySession]] = {
    FileType.PNG: PngSession,
    FileType.JPEG: JpegSession,
}
SCREENS = frozenset(_SESSIONS)
"""The types of files that a person can repair together with the engine."""


def open_session(
    file_type: FileType, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
) -> AnySession:
    """A session that has not started yet."""
    if file_type not in _SESSIONS:
        raise NeedFixError(messages.no_screen(file_type))
    return _SESSIONS[file_type](data, budget, jobs)
