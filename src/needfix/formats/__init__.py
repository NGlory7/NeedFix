"""Knowledge about individual file formats."""

from needfix.formats import png
from needfix.formats.base import Region, Structure
from needfix.identify import FileType

__all__ = ["Region", "Structure", "analyze"]


def analyze(file_type: FileType, data: bytes) -> Structure | None:
    """Map the structure of a file, or return None when the type is not supported yet."""
    if file_type is FileType.PNG:
        return png.analyze(data)
    return None
