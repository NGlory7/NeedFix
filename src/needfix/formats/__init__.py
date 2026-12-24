"""Knowledge about individual file formats."""

from needfix.formats import bmp, bmp_repair, jpeg_repair, jpeg_scan, png, png_repair
from needfix.formats.base import Outcome, Region, RepairResult, Structure
from needfix.identify import FileType

REPAIRABLE = frozenset({FileType.PNG, FileType.JPEG, FileType.BMP})
"""The types that `repair` supports."""

__all__ = ["REPAIRABLE", "Outcome", "Region", "RepairResult", "Structure", "analyze", "repair"]


def analyze(file_type: FileType, data: bytes) -> Structure | None:
    """Map the structure of a file, or return None when the type is not supported yet."""
    if file_type is FileType.PNG:
        return png.analyze(data)
    if file_type is FileType.JPEG:
        return jpeg_scan.analyze(data)
    if file_type is FileType.BMP:
        return bmp.analyze(data)
    return None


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
