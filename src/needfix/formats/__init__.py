"""Knowledge about individual file formats."""

from needfix.formats import bmp, bmp_repair, gif, jpeg_repair, jpeg_scan, png, png_repair
from needfix.formats.base import Outcome, Region, RepairResult, Structure
from needfix.identify import FileType

REPAIRABLE = frozenset({FileType.PNG, FileType.JPEG, FileType.BMP})
"""The types that `repair` supports."""

__all__ = ["REPAIRABLE", "Outcome", "Region", "RepairResult", "Structure", "analyze", "repair"]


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


def repair(file_type: FileType, data: bytes, deadline: float, jobs: int = 1) -> RepairResult | None:
    """Repair a file until the deadline, or return None when the type is not supported yet.

    The deadline is a value of `time.monotonic()`, and `jobs` the number of processes for
    difficult searches.
    """
    if file_type is FileType.PNG:
        return png_repair.repair(data, deadline, jobs)
    if file_type is FileType.JPEG:
        return jpeg_repair.repair(data, deadline, jobs)
    if file_type is FileType.BMP:
        return bmp_repair.repair(data, deadline, jobs)
    return None
