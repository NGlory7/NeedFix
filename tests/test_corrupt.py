import json
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import png

from needfix.cli import main
from needfix.corrupt import CorruptionOptions, JunkStyle, corrupt
from needfix.edits import apply_edits
from needfix.errors import NeedFixError


@given(st.binary(min_size=20, max_size=3000), st.integers(0, 2**32), st.booleans())
def test_undo_restores_the_original(original, seed, header):
    result = corrupt(original, CorruptionOptions(seed=seed, damage_header=header))
    assert apply_edits(result.data, result.undo) == original
    assert len(result.data) == len(original) + sum(i.length for i in result.insertions)


def test_same_seed_same_damage():
    options = CorruptionOptions(seed=7)
    assert corrupt(png(), options) == corrupt(png(), options)
    assert corrupt(png(), options) != corrupt(png(), CorruptionOptions(seed=8))


def test_insertions_respect_the_options():
    options = CorruptionOptions(seed=1, insertions=25, min_length=3, max_length=5)
    insertions = corrupt(png(), options).insertions
    assert len(insertions) == 25
    assert {i.length for i in insertions} == {3, 4, 5}
    assert {i.style for i in insertions} == set(JunkStyle)


def test_repeated_byte_junk_is_not_tied_to_one_value():
    values = set()
    for seed in range(20):
        options = CorruptionOptions(seed=seed, insertions=1, styles=(JunkStyle.REPEATED_BYTE,))
        result = corrupt(png(), options)
        (junk,) = result.insertions
        content = result.data[junk.offset : junk.offset + junk.length]
        assert len(set(content)) == 1
        values.add(content[0])
    assert len(values) > 10


def test_header_damage_changes_one_to_four_of_first_ten_bytes():
    source = png()
    for seed in range(30):
        options = CorruptionOptions(seed=seed, insertions=0, damage_header=True)
        data = corrupt(source, options).data
        assert 1 <= sum(a != b for a, b in zip(source[:10], data[:10], strict=True)) <= 4
        assert data[10:] == source[10:]


@pytest.mark.parametrize(
    "options",
    [
        CorruptionOptions(seed=1, insertions=-1),
        CorruptionOptions(seed=1, min_length=0),
        CorruptionOptions(seed=1, min_length=5, max_length=4),
        CorruptionOptions(seed=1, insertions=100),
        CorruptionOptions(seed=1, styles=()),
    ],
)
def test_impossible_options_are_a_user_error(options):
    with pytest.raises(NeedFixError):
        corrupt(b"short data", options)


def test_command_writes_damaged_file_and_truth(tmp_path):
    source = tmp_path / "a.png"
    source.write_bytes(png())
    assert main(["corrupt", str(source), "--seed", "3"]) == 0
    truth = json.loads((tmp_path / "a.corrupt.truth.json").read_text("utf-8"))
    assert truth["seed"] == 3 and len(truth["insertions"]) == 10
    assert truth["source"] == "a.png" and truth["header_changes"] == []
    assert (tmp_path / "a.corrupt").read_bytes() == corrupt(png(), CorruptionOptions(seed=3)).data
    assert source.read_bytes() == png()


def test_command_passes_its_options(tmp_path):
    source, out = tmp_path / "a.png", tmp_path / "out"
    source.write_bytes(png())
    arguments = ["--seed", "3", "--count", "2", "--min", "6", "--max", "6", "--header"]
    assert main(["corrupt", str(source), *arguments, "-o", str(out)]) == 0
    truth = json.loads((tmp_path / "out.truth.json").read_text("utf-8"))
    assert [i["length"] for i in truth["insertions"]] == [6, 6]
    assert truth["header_changes"]


def test_command_writes_nothing_when_an_output_exists(tmp_path):
    source, truth = tmp_path / "a.png", tmp_path / "a.corrupt.truth.json"
    source.write_bytes(png())
    truth.write_text("keep")
    assert main(["corrupt", str(source), "--seed", "3"]) == 2
    assert truth.read_text() == "keep" and not (tmp_path / "a.corrupt").exists()
    assert main(["corrupt", str(source), "--seed", "3", "--force"]) == 0
    assert truth.read_text() != "keep"


def test_insertions_point_at_the_junk():
    source = png()
    result = corrupt(source, CorruptionOptions(seed=5, insertions=30))
    data = result.data
    for junk in sorted(result.insertions, key=lambda i: i.offset, reverse=True):
        data = data[: junk.offset] + data[junk.offset + junk.length :]
    assert data == source


def test_more_junk_than_a_file_may_hold_is_a_user_error():
    with pytest.raises(NeedFixError):
        corrupt(
            b"data", CorruptionOptions(seed=1, insertions=1, min_length=10**11, max_length=10**11)
        )


@pytest.mark.parametrize("output", [".", "", "/"])
def test_output_that_is_a_folder_is_a_user_error(tmp_path, monkeypatch, output):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.png").write_bytes(png())
    assert main(["corrupt", "a.png", "--seed", "1", "-o", output]) == 2
    assert main(["corrupt", ".", "--seed", "1"]) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["a.png"]


@pytest.mark.skipif(sys.platform != "win32", reason="needs a file system that allows the name")
def test_file_name_that_is_not_valid_unicode(tmp_path):
    source = tmp_path / "a\ud800.png"
    source.write_bytes(png())
    assert main(["corrupt", str(source), "--seed", "1"]) == 0
    truth = json.loads((tmp_path / "a\ud800.corrupt.truth.json").read_text("utf-8"))
    assert truth["source"] == "a\ud800.png"
