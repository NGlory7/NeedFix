import json
import random

import pytest
from bitmaps import bmp
from gifs import Frame, gif, picture
from images import jpeg_photo, png
from test_extra import archive

from needfix.cli import main

JUNK = b"\x9d\x5a\x11\x7e\xc3"


def damaged(data, place=None):
    place = len(data) // 2 if place is None else place
    return data[:place] + JUNK + data[place:]


def names(folder):
    return sorted(path.name for path in folder.iterdir())


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "ctf"
    folder.mkdir()
    (folder / "a").write_bytes(damaged(png()))
    (folder / "b.dat").write_bytes(damaged(gif(Frame(picture()))))
    (folder / "kedi.jpg").write_bytes(jpeg_photo(160, 120))
    (folder / "notlar.txt").write_text("merhaba", "utf-8")
    (folder / "alt klasör").mkdir()
    (folder / "alt klasör" / "c").write_bytes(damaged(png()))
    return folder


def test_every_picture_is_repaired(folder, capsys):
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    assert main(["repair", str(folder)]) == 0
    assert (folder / "a.fixed.png").read_bytes() == png()
    assert set(names(folder)) == {*before, "alt klasör", "a.fixed.png", "b.fixed.gif"}
    assert all((folder / name).read_bytes() == data for name, data in before.items())
    assert names(folder / "alt klasör") == ["c"]
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert next(line for line in lines if line.startswith("a:")).endswith("a.fixed.png")
    assert "sağlam" in next(line for line in lines if line.startswith("kedi.jpg:"))
    assert "resim değil" in next(line for line in lines if line.startswith("notlar.txt:"))
    assert "2 dosya onarıldı" in lines[-1] and "1 sağlam" in lines[-1]


def test_the_second_run_changes_nothing(folder, capsys):
    main(["repair", str(folder)])
    (folder / "a.fixed.png").write_bytes(b"mine")
    before = names(folder)
    capsys.readouterr()
    assert main(["repair", str(folder)]) == 0
    assert names(folder) == before and (folder / "a.fixed.png").read_bytes() == b"mine"
    out = capsys.readouterr().out
    assert "a.fixed.png:" not in out and "--force" in out
    assert main(["repair", str(folder), "--force"]) == 0
    assert (folder / "a.fixed.png").read_bytes() == png()


def test_another_folder_for_the_results(folder, tmp_path):
    before = names(folder)
    target = tmp_path / "yeni"
    assert main(["repair", str(folder), "-o", str(target)]) == 0
    assert names(target) == ["a.fixed.png", "b.fixed.gif"] and names(folder) == before
    assert main(["repair", str(folder), "-o", str(folder / "a")]) == 2
    assert main(["repair", str(folder), "-o", str(tmp_path / "yok" / "x")]) == 2


def test_files_with_the_same_name_do_not_get_in_each_others_way(tmp_path):
    (tmp_path / "x").write_bytes(damaged(png()))
    (tmp_path / "x.bin").write_bytes(damaged(png(idat_size=500)))
    for _ in range(2):
        assert main(["repair", str(tmp_path), "--force"]) == 0
        assert names(tmp_path) == ["x", "x.bin", "x.bin.fixed.png", "x.fixed.png"]
        assert (tmp_path / "x.fixed.png").read_bytes() == png()
        assert (tmp_path / "x.bin.fixed.png").read_bytes() == png(idat_size=500)


def test_one_bad_file_does_not_stop_the_others(folder, monkeypatch, capsys):
    (folder / "0bos").write_bytes(b"")
    (folder / "1kotu").write_bytes(png()[:40] + bytes(30))
    assert main(["repair", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "boş" in next(line for line in out.splitlines() if line.startswith("0bos:"))
    assert (folder / "a.fixed.png").exists()


def test_folder_without_pictures(tmp_path, capsys):
    assert main(["repair", str(tmp_path)]) == 3
    (tmp_path / "a.txt").write_text("merhaba", "utf-8")
    assert main(["repair", str(tmp_path)]) == 3
    assert names(tmp_path) == ["a.txt"]


def test_report_of_a_folder(folder, tmp_path):
    report = tmp_path / "r.json"
    assert main(["repair", str(folder), "--report", str(report)]) == 0
    found = {one["file"]: one for one in json.loads(report.read_text("utf-8"))}
    assert set(found) == {"a", "b.dat", "kedi.jpg", "notlar.txt"}
    assert found["a"]["type"] == "png" and found["a"]["outcome"] == "verified"
    assert found["notlar.txt"]["type"] is None
    assert main(["repair", str(folder), "--report", str(report)]) == 2


def test_type_is_only_for_one_file(folder, capsys):
    assert main(["repair", str(folder), "--type", "png"]) == 2
    assert "--type" in capsys.readouterr().err


# What is hidden behind the end.


def test_hidden_data_is_mentioned_and_saved_on_request(tmp_path, capsys):
    source = tmp_path / "bozuk"
    source.write_bytes(damaged(png()) + archive())
    assert main(["repair", str(source)]) == 0
    out = capsys.readouterr().out
    assert "ZIP" in out and "--extra" in out
    assert names(tmp_path) == ["bozuk", "bozuk.fixed.png"]
    assert main(["repair", str(source), "--extra", "--force"]) == 0
    assert (tmp_path / "bozuk.extra.zip").read_bytes() == archive()
    assert (tmp_path / "bozuk.fixed.png").read_bytes() == png()
    assert "bozuk.extra.zip" in capsys.readouterr().out
    # Neither of the two files is overwritten without being asked to.
    (tmp_path / "bozuk.fixed.png").unlink()
    (tmp_path / "bozuk.extra.zip").write_bytes(b"mine")
    assert main(["repair", str(source), "--extra"]) == 2
    assert (tmp_path / "bozuk.extra.zip").read_bytes() == b"mine"


def test_junk_at_the_end_is_no_hidden_data(tmp_path, capsys):
    source = tmp_path / "bozuk"
    source.write_bytes(png() + random.Random(1).randbytes(20))
    assert main(["repair", str(source), "--extra"]) == 0
    assert "--extra" not in capsys.readouterr().out
    assert names(tmp_path) == ["bozuk", "bozuk.fixed.png"]


def test_hidden_data_in_a_folder_and_in_the_report(tmp_path):
    (tmp_path / "a").write_bytes(bmp() + archive())
    report = tmp_path / "r.json"
    assert main(["repair", str(tmp_path), "--extra", "--report", str(report)]) == 0
    assert (tmp_path / "a.extra.zip").read_bytes() == archive()
    [one] = json.loads(report.read_text("utf-8"))
    assert one["extra"] == {
        "offset": len(bmp()),
        "length": len(archive()),
        "type": "zip",
        "output": str(tmp_path / "a.extra.zip"),
    }
    assert main(["repair", str(tmp_path)]) == 0  # the archive is not taken for a damaged picture
    assert names(tmp_path) == ["a", "a.extra.zip", "a.fixed.bmp", "r.json"]
