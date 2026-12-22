"""Collect what is known about a file and present it as text or JSON."""

from dataclasses import dataclass

from needfix import messages
from needfix.candidates import RepeatHint, find_repeats
from needfix.formats import Structure, analyze
from needfix.identify import FileType, Identification, SignatureMatch, identify

_MAX_HINTS = 20
_NOT_CHUNKS = ("signature", "trailing")


@dataclass(frozen=True, slots=True)
class ScanReport:
    """`file_type` is the recognised or requested type, or None when unrecognised."""

    file_type: FileType | None
    identification: Identification
    structure: Structure | None
    hints: tuple[RepeatHint, ...]

    @property
    def signature(self) -> SignatureMatch | None:
        for candidate in self.identification.candidates:
            if candidate.type is self.file_type:
                return candidate.signature
        return None

    @property
    def is_healthy(self) -> bool:
        """True only when the whole structure was checked and nothing is wrong."""
        return (
            self.structure is not None
            and self.structure.complete
            and all(region.healthy for region in self.structure.regions)
        )


def scan(data: bytes, file_type: FileType | None = None) -> ScanReport:
    """Locate the damage in a file; a given type is used without question."""
    identification = identify(data)
    if file_type is None and identification.best is not None:
        file_type = identification.best.type
    if file_type is None:
        return ScanReport(None, identification, None, ())
    structure = analyze(file_type, data)
    if structure is None:
        areas = [(0, len(data))]
    else:
        areas = [(r.offset, r.offset + r.length) for r in structure.regions if not r.healthy]
    hints = [hint for area in areas for hint in find_repeats(data, *area, limit=_MAX_HINTS)]
    longest = sorted(hints, key=lambda hint: hint.length, reverse=True)[:_MAX_HINTS]
    ordered = tuple(sorted(longest, key=lambda hint: hint.offset))
    return ScanReport(file_type, identification, structure, ordered)


def render_text(report: ScanReport) -> str:
    if report.file_type is None or report.signature is None:
        return messages.identification(report.identification)
    lines = [messages.scan_type(report.file_type, report.signature)]
    if report.structure is None:
        lines.append(messages.STRUCTURE_NOT_SUPPORTED)
    else:
        chunks = [r for r in report.structure.regions if r.label not in _NOT_CHUNKS]
        lines.append(messages.scan_chunks(sum(r.healthy for r in chunks), len(chunks)))
        if not report.structure.complete:
            lines.append(messages.INCOMPLETE)
        damaged = [r for r in report.structure.regions if not r.healthy]
        if damaged:
            lines += ["", *(messages.scan_region(region) for region in damaged)]
    if report.hints:
        lines += ["", messages.HINTS_TITLE, *(messages.scan_hint(h) for h in report.hints)]
    return "\n".join(lines)


def to_json(report: ScanReport) -> dict[str, object]:
    signature, structure = report.signature, report.structure
    return {
        "type": report.file_type and str(report.file_type),
        "signature": signature
        and {
            "expected": signature.expected,
            "matched": signature.matched,
            "inserted": signature.inserted,
            "changed": signature.changed,
        },
        "complete": structure.complete if structure else None,
        "regions": [
            {
                "label": region.label,
                "offset": region.offset,
                "length": region.length,
                "healthy": region.healthy,
                "surplus": region.surplus,
            }
            for region in (structure.regions if structure else ())
        ],
        "hints": [
            {"offset": hint.offset, "length": hint.length, "unit": hint.unit.hex()}
            for hint in report.hints
        ],
    }
