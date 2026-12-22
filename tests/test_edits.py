import pytest

from needfix.edits import Edit, EditConflictError, EditState, Evidence, apply_edits, rewrite


def delete(offset, length, evidence=Evidence.CERTAIN):
    return Edit.delete(offset, length, "test", evidence)


def insert(offset, data):
    return Edit.insert(offset, data, "test", Evidence.CERTAIN)


def replace(offset, data):
    return Edit.replace(offset, data, "test", Evidence.CERTAIN)


def test_offsets_refer_to_the_original():
    edits = [insert(6, b"!"), delete(1, 2), replace(4, b"X")]
    assert apply_edits(b"abcdef", edits) == b"adXf!"


def test_no_edits_change_nothing():
    assert apply_edits(b"abc", []) == b"abc"


@pytest.mark.parametrize(
    ("evidence", "state"),
    [
        (Evidence.CERTAIN, EditState.APPLIED),
        (Evidence.PROBABLE, EditState.APPLIED),
        (Evidence.UNCERTAIN, EditState.SUGGESTED),
    ],
)
def test_evidence_decides_the_first_state(evidence, state):
    assert delete(0, 1, evidence).state is state


def test_only_applied_edits_take_effect():
    assert apply_edits(b"abc", [delete(0, 1, Evidence.UNCERTAIN)]) == b"abc"


def test_insert_goes_before_a_delete_at_the_same_offset():
    assert apply_edits(b"abc", [delete(1, 1), insert(1, b"Z")]) == b"aZc"


@pytest.mark.parametrize(
    "edits",
    [
        [delete(0, 3), delete(2, 2)],
        [delete(5, 2)],
        [delete(-1, 1)],
        [delete(1, 0)],
        [insert(7, b"x")],
        [insert(1, b"")],
        [insert(2, b"x"), delete(1, 3)],
        [insert(1, b"x"), insert(1, b"y")],
    ],
)
def test_conflicts_are_rejected(edits):
    with pytest.raises(EditConflictError):
        apply_edits(b"abcdef", edits)


@pytest.mark.parametrize(
    ("old", "new"),
    [(b"", b"abc"), (b"abc", b""), (b"xaybzc", b"abc"), (b"aXc", b"abc"), (b"a", b"a")],
)
def test_rewrite_gives_the_new_bytes(old, new):
    edits = rewrite(old, new, "why", Evidence.CERTAIN)
    assert apply_edits(old, edits) == new
    assert (edits == ()) == (old == new)
