"""Opens the repair screen's session for each type of file."""

from needfix.bitmap_session import BmpSession, GifSession
from needfix.identify import FileType
from needfix.jpeg_session import JpegSession
from needfix.png_session import PngSession
from needfix.session import DEFAULT_BUDGET, AnySession
from needfix.workers import DEFAULT_JOBS

_SESSIONS: dict[FileType, type[AnySession]] = {
    FileType.PNG: PngSession,
    FileType.JPEG: JpegSession,
    FileType.GIF: GifSession,
    FileType.BMP: BmpSession,
}


def open_session(
    file_type: FileType, data: bytes, budget: float = DEFAULT_BUDGET, jobs: int = DEFAULT_JOBS
) -> AnySession:
    """A session that has not started yet."""
    return _SESSIONS[file_type](data, budget, jobs)
