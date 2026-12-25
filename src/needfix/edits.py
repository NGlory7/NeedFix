"""The list of changes that turns a damaged file into a repaired one.

Offsets always refer to the original data, so edits can be reported, undone and
reordered without recalculating anything.
"""

import difflib
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum


class EditKind(StrEnum):
    DELETE = "delete"
    REPLACE = "replace"
    INSERT = "insert"


class Evidence(StrEnum):
    CERTAIN = "certain"
    """A checksum confirms the edit."""
    PROBABLE = "probable"
    """The structure improves, but no checksum covers it."""
    UNCERTAIN = "uncertain"


class EditState(StrEnum):
    APPLIED = "applied"
    SUGGESTED = "suggested"
    REJECTED = "rejected"


class EditConflictError(ValueError):
    """The edits overlap, are empty or fall outside the data."""


@dataclass(frozen=True, slots=True)
class Edit:
    """Replace `length` original bytes at `offset` with `data`."""

    kind: EditKind
    offset: int
    length: int
    data: bytes
    reason: str
    evidence: Evidence
    state: EditState

    @classmethod
    def delete(cls, offset: int, length: int, reason: str, evidence: Evidence) -> "Edit":
        return cls(EditKind.DELETE, offset, length, b"", reason, evidence, _first_state(evidence))

    @classmethod
    def replace(cls, offset: int, data: bytes, reason: str, evidence: Evidence) -> "Edit":
        return cls(
            EditKind.REPLACE, offset, len(data), data, reason, evidence, _first_state(evidence)
        )

    @classmethod
    def insert(cls, offset: int, data: bytes, reason: str, evidence: Evidence) -> "Edit":
        return cls(EditKind.INSERT, offset, 0, data, reason, evidence, _first_state(evidence))


def _first_state(evidence: Evidence) -> EditState:
    if evidence is Evidence.UNCERTAIN:
        return EditState.SUGGESTED
    return EditState.APPLIED


def rewrite(old: bytes, new: bytes, reason: str, evidence: Evidence) -> tuple[Edit, ...]:
    """The few small edits that turn `old` into `new`. Bytes that are left over are "junk"."""
    edits = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for kind, a, a_end, b, b_end in matcher.get_opcodes():
        if kind == "equal":
            continue
        common = min(a_end - a, b_end - b)
        if common:
            edits.append(Edit.replace(a, new[b : b + common], reason, evidence))
        if a_end - a > common:
            edits.append(Edit.delete(a + common, a_end - a - common, "junk", evidence))
        elif b_end - b > common:
            edits.append(Edit.insert(a_end, new[b + common : b_end], reason, evidence))
    return tuple(edits)


def untouched(numbers: Iterable[Edit], edits: Collection[Edit]) -> Iterator[Edit]:
    """The replacements that no other edit touches. The others count from the file in which
    they were already made."""
    for edit in numbers:
        begin, end = edit.offset, edit.offset + edit.length
        if all(other.offset >= end or other.offset + other.length <= begin for other in edits):
            yield edit


def apply_edits(source: bytes, edits: Iterable[Edit]) -> bytes:
    """Return a copy of the source with all applied edits carried out."""
    applied = [edit for edit in edits if edit.state is EditState.APPLIED]
    # At the same offset an insertion comes first.
    applied.sort(key=lambda edit: (edit.offset, edit.length))
    parts: list[bytes] = []
    position = 0
    last_insert = -1
    for edit in applied:
        end = edit.offset + edit.length
        if edit.offset < position or end > len(source):
            raise EditConflictError(f"{edit.kind} at {edit.offset} overlaps or is out of range")
        if not edit.length and not edit.data:
            raise EditConflictError(f"{edit.kind} at {edit.offset} is empty")
        if edit.kind is EditKind.INSERT:
            if edit.offset == last_insert:
                raise EditConflictError(f"two insertions at {edit.offset}")
            last_insert = edit.offset
        parts += (source[position : edit.offset], edit.data)
        position = end
    parts.append(source[position:])
    return b"".join(parts)
