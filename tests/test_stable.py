"""What other programs may rely on from version 1.0 on.

If a test in here fails, somebody's script breaks. Something may be added, but nothing may be
renamed, removed or get another meaning without a new number for the format and a new main
version.
"""

import json
import re

import pytest
from bitmaps import bmp
from images import jpeg_photo, photo, png

import needfix
from needfix.cli import main
from needfix.edits import EditKind, EditState, Evidence
from needfix.formats import Outcome

JUNK = bytes(range(60, 69))
HIDDEN = b"PK\x03\x04" + bytes(range(100))

RESULT = {
    "version",
    "type",
    "outcome",
    "checks_passed",
    "checks_total",
    "checked",
    "in_time",
    "output",
    "preview",
    "edits",
    "unsolved",
    "extra",
}
SCAN = {"version", "type", "signature", "complete", "checked", "regions", "hints"}
TRUTH = {"version", "seed", "source", "insertions", "header_changes"}
EDIT = {"kind", "offset", "length", "data", "reason", "evidence", "state"}


def damaged(original: bytes) -> bytes:
    return original[:9000] + JUNK + original[9000:]


def report(tmp_path, *command):
    path = tmp_path / "r.json"
    code = main([*map(str, command), "--report", str(path), "--force"])
    return code, json.loads(path.read_text("utf-8"))


def test_the_report_of_a_repair(tmp_path):
    path = tmp_path / "bozuk"
    path.write_bytes(damaged(photo()) + HIDDEN)
    code, found = report(tmp_path, "repair", path, "--extra", "--jobs", "1")
    assert code == 0 and found.keys() >= RESULT
    assert found["version"] == 1 and found["type"] == "png" and found["outcome"] == "verified"
    assert all(edit.keys() >= EDIT for edit in found["edits"])
    assert {"kind": "delete", "offset": 9000, "length": len(JUNK)}.items() <= found["edits"][
        0
    ].items()
    assert found["extra"].keys() >= {"offset", "length", "type", "output"}
    assert found["output"].endswith("bozuk.fixed.png")
    assert found["extra"]["output"].endswith("bozuk.extra.zip")


def test_the_unsolved_places_of_a_report(tmp_path):
    path = tmp_path / "bozuk"
    data = photo()
    path.write_bytes(data[:9000] + JUNK * 5 + data[9000 + 5 * len(JUNK) :])
    code, found = report(tmp_path, "repair", path, "--jobs", "1", "--budget", "1")
    assert code == 1 and found["outcome"] == "partial"
    assert found["unsolved"] and all(
        place.keys() >= {"label", "offset", "length"} for place in found["unsolved"]
    )
    assert found["preview"].endswith("bozuk.preview.png")


def test_the_report_of_a_folder(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a").write_bytes(damaged(photo()))
    (folder / "b.txt").write_bytes(b"Merhaba, bu bir not.\n")
    code, found = report(tmp_path, "repair", folder, "--jobs", "1")
    assert code == 0 and [entry["file"] for entry in found] == ["a", "b.txt"]
    assert found[0].keys() >= RESULT | {"file", "problem", "done"}
    assert found[1].keys() >= {"version", "file", "problem", "done", "type"}
    assert found[1]["type"] is None and {entry["version"] for entry in found} == {1}


def test_the_report_of_a_scan(tmp_path):
    path = tmp_path / "bozuk"
    data = photo()
    path.write_bytes(data[:9000] + b"\x91\x05" * 9 + data[9000:])
    code, found = report(tmp_path, "scan", path)
    assert code == 1 and found.keys() >= SCAN and found["version"] == 1
    assert found["signature"].keys() >= {"expected", "matched", "inserted", "changed"}
    assert all(
        region.keys() >= {"label", "offset", "length", "healthy", "surplus"}
        for region in found["regions"]
    )
    assert found["hints"] and found["hints"][0].keys() >= {"offset", "length", "unit"}


def test_what_corrupt_writes_down(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(photo())
    assert main(["corrupt", str(path), "--seed", "1"]) == 0
    found = json.loads((tmp_path / "a.corrupt.truth.json").read_text("utf-8"))
    assert found.keys() >= TRUTH and found["version"] == 1
    assert found["source"] == "a.png" and len(found["insertions"]) == 10


def test_the_words_in_the_reports():
    assert {*map(str, Outcome)} == {"verified", "opens", "partial", "failed"}
    assert {*map(str, EditKind)} == {"delete", "insert", "replace"}
    assert {*map(str, Evidence)} >= {"certain", "probable"}
    assert "applied" in {*map(str, EditState)}


@pytest.mark.parametrize(
    ("command", "data", "code"),
    [
        ("identify", png(), 0),
        ("identify", bytes(200), 3),
        ("identify", b"", 2),
        ("scan", png(), 0),
        ("scan", damaged(photo()), 1),
        ("scan", bytes(200), 3),
        ("repair", png(), 0),
        ("repair", jpeg_photo(80, 60), 0),
        ("repair", bmp(), 0),
        ("repair", photo()[:20_000], 1),
        ("repair", bytes(200), 3),
        ("repair", b"", 2),
    ],
)
def test_the_exit_codes(command, data, code, tmp_path):
    path = tmp_path / "a"
    path.write_bytes(data)
    more = ("--jobs", "1", "--budget", "1") if command == "repair" else ()
    assert main([command, str(path), *more]) == code


def test_the_commands_and_their_options(capsys):
    options = {
        "identify": (),
        "scan": ("--type", "--report", "--force"),
        "repair": ("-o", "--output", "--extra", "--type", "--report", "--budget", "--force"),
        "ui": ("-o", "--output", "--budget", "--jobs", "--no-browser"),
        "corrupt": ("--seed", "--count", "--min", "--max", "--header", "-o", "--force"),
        "bench": ("--seed", "--count", "--limit", "--repair", "--as", "--size", "--budget"),
    }
    for command, names in options.items():
        with pytest.raises(SystemExit) as end:
            main([command, "--help"])
        shown = capsys.readouterr().out
        assert end.value.code == 0
        assert {*names} <= {*re.findall(r"(?<![\w-])--?[a-z][a-z-]*", shown)}


def test_the_version_has_three_numbers():
    assert re.fullmatch(r"\d+\.\d+\.\d+", needfix.__version__)
