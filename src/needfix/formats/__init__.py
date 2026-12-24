"""Knowledge about individual file formats."""

from needfix.formats import (
    bmp,
    bmp_repair,
    gif,
    gif_repair,
    jpeg_repair,
    jpeg_scan,
    png,
    png_repair,
)
from needfix.formats.base import Outcome, Region, RepairResult, Structure
from needfix.identify import FileType

__all__ = ["Outcome", "Region", "RepairResult", "Structure", "analyze", "repair"]


def analyze(file_type: FileType, data: bytes) -> Structure:
    """Map the structure of a file."""
    match file_type:
        case FileType.PNG:
            return png.analyze(data)
        case FileType.JPEG:
            return jpeg_scan.analyze(data)
        case FileType.GIF:
            return gif.analyze(data)
        case FileType.BMP:
            return bmp.analyze(data)


def repair(file_type: FileType, data: bytes, deadline: float, jobs: int = 1) -> RepairResult:
    """Repair a file until the deadline.

    The deadline is a value of `time.monotonic()`, and `jobs` the number of processes for
    difficult searches.
    """
    match file_type:
        case FileType.PNG:
            return png_repair.repair(data, deadline, jobs)
        case FileType.JPEG:
            return jpeg_repair.repair(data, deadline, jobs)
        case FileType.GIF:
            return gif_repair.repair(data, deadline, jobs)
        case FileType.BMP:
            return bmp_repair.repair(data, deadline, jobs)
