"""Collect what is known about a file and present it as text or JSON."""

from dataclasses import dataclass
from pathlib import Path

from needfix import messages
from needfix.candidates import RepeatHint, find_repeats
from needfix.edits import EditKind, Evidence
from needfix.formats import Outcome, RepairResult, Structure, analyze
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
        return self.structure is not None and self.structure.checked and self.structure.healthy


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
        if not report.structure.checked:
            lines.append(messages.not_checked(report.file_type))
        elif report.file_type is not FileType.PNG and report.structure.healthy:
            lines.append(messages.not_proven(report.file_type))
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
        "checked": structure.checked if structure else None,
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


_LEFT_OUT = ("damaged-chunk", "unreadable")


def render_repair(
    file_type: FileType, match: SignatureMatch, result: RepairResult, output: Path | None
) -> str:
    """Tell what was changed and how sure the result is."""
    lines = [messages.repair_type(file_type, match)]
    if result.outcome is Outcome.VERIFIED and not result.edits:
        return "\n".join([*lines, messages.NOTHING_TO_REPAIR])
    nothing = not result.edits and not result.unsolved and result.checked and result.in_time
    if result.outcome is Outcome.OPENS and nothing:
        return "\n".join([*lines, messages.nothing_found(file_type)])

    deleted = [e for e in result.edits if e.kind is EditKind.DELETE and e.reason == "junk"]
    if deleted:
        certain = sum(edit.evidence is Evidence.CERTAIN for edit in deleted)
        size = sum(edit.length for edit in deleted)
        lines.append(messages.repair_deleted(len(deleted), size, certain, len(deleted) - certain))
    for kind, describe in (
        (EditKind.REPLACE, messages.repair_changed),
        (EditKind.INSERT, messages.repair_added),
    ):
        edits = [edit for edit in result.edits if edit.kind is kind]
        if edits:
            lines.append(describe(len(edits), sum(len(edit.data) for edit in edits)))
    for edit in result.edits:
        if edit.reason == "trailing":
            lines.append(messages.repair_trailing(edit.offset, edit.length))
        elif edit.reason in _LEFT_OUT:
            lines.append(messages.repair_left_out(edit.offset, edit.length))

    lines.append(messages.repair_outcome(result.outcome, result.checks_passed, result.checks_total))
    if not result.checked:
        lines.append(messages.not_checked(file_type))
    if not result.in_time:
        lines.append(messages.TIME_IS_UP)
    if output or result.edits:
        lines.append(messages.repair_output(output))
    else:
        lines.append(messages.NO_CHANGE)
    if result.unsolved:
        # Such a JPEG file has the right number of blocks. So these places only look wrong.
        only_suspicious = result.outcome is Outcome.OPENS and not result.checks_total
        lines += ["", messages.SUSPICIOUS_TITLE if only_suspicious else messages.UNSOLVED_TITLE]
        lines += [messages.repair_unsolved(region) for region in result.unsolved]
    return "\n".join(lines)


def repair_to_json(
    file_type: FileType, result: RepairResult, output: Path | None
) -> dict[str, object]:
    return {
        "type": str(file_type),
        "outcome": str(result.outcome),
        "checks_passed": result.checks_passed,
        "checks_total": result.checks_total,
        "checked": result.checked,
        "in_time": result.in_time,
        "output": output and str(output),
        "edits": [
            {
                "kind": str(edit.kind),
                "offset": edit.offset,
                "length": edit.length,
                "data": edit.data.hex(),
                "reason": edit.reason,
                "evidence": str(edit.evidence),
                "state": str(edit.state),
            }
            for edit in result.edits
        ],
        "unsolved": [
            {"label": region.label, "offset": region.offset, "length": region.length}
            for region in result.unsolved
        ],
    }
