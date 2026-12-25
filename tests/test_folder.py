import json
import random

import pytest
from bitmaps import bmp
from gifs import Frame, gif, picture
from images import jpeg_photo, png
from test_extra import archive

from needfix import repairing
from needfix.cli import main
from needfix.repairing import Options, repair_folder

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
    assert set(names(folder)) == {*before, "alt klasör", "a.fixed.png", "b.dat.fixed.gif"}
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
    assert names(target) == ["a.fixed.png", "b.dat.fixed.gif"] and names(folder) == before
    assert main(["repair", str(folder), "-o", str(folder / "a")]) == 2
    assert main(["repair", str(folder), "-o", str(tmp_path / "yok" / "x")]) == 2


def test_files_with_the_same_name_do_not_get_in_each_others_way(tmp_path, capsys):
    """The whole name is used, so nothing depends on what else is in the folder."""
    (tmp_path / "x.png").write_bytes(damaged(png()) + archive())
    assert main(["repair", str(tmp_path), "--extra"]) == 0
    assert names(tmp_path) == ["x.png", "x.png.extra.zip", "x.png.fixed.png"]
    (tmp_path / "x").write_bytes(damaged(png(idat_size=500)) + archive() + b"\0")
    (tmp_path / "x.bin").write_bytes(bmp() + archive())
    assert main(["repair", str(tmp_path), "--extra"]) == 0
    assert (tmp_path / "x.fixed.png").read_bytes() == png(idat_size=500)
    assert (tmp_path / "x.png.fixed.png").read_bytes() == png()
    assert (tmp_path / "x.bin.fixed.bmp").read_bytes() == bmp()
    assert (tmp_path / "x.extra.zip").read_bytes() == archive() + b"\0"
    assert (tmp_path / "x.bin.extra.zip").read_bytes() == archive()


def test_a_report_never_replaces_anything_else(folder, tmp_path, capsys):
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    disguised = folder / "resim.json"
    disguised.write_bytes(damaged(png()))
    for name in ("a", "kedi.jpg", "a.fixed.png", "yeni", "resim.json"):
        assert main(["repair", str(folder), "--report", str(folder / name), "--force"]) == 2
        assert "rapor" in capsys.readouterr().err.lower()
    assert disguised.read_bytes() == damaged(png())
    assert all((folder / name).read_bytes() == data for name, data in before.items())
    assert not (folder / "a.fixed.png").exists()  # it was refused before the work
    target = tmp_path / "yeni"
    report = target / "r.json"
    for _ in range(2):
        command = ["repair", str(folder), "-o", str(target), "--report", str(report), "--force"]
        assert main(command) == 0
    assert len(json.loads(report.read_text("utf-8"))) == 5


def test_the_advice_to_add_extra_works(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(damaged(png()) + archive())
    assert main(["repair", str(tmp_path)]) == 0
    assert "--extra" in capsys.readouterr().out
    (tmp_path / "a.fixed.png").write_bytes(b"mine")
    assert main(["repair", str(tmp_path), "--extra"]) == 0
    assert (tmp_path / "a.extra.zip").read_bytes() == archive()
    assert (tmp_path / "a.fixed.png").read_bytes() == b"mine"
    out = capsys.readouterr().out
    assert "a.extra.zip" in out and "daha önce" in out
    assert main(["repair", str(tmp_path), "--extra"]) == 0  # nothing is left to do
    assert "-> a.extra.zip" not in capsys.readouterr().out
    # The same for one file.
    (tmp_path / "a.extra.zip").unlink()
    assert main(["repair", str(source), "--extra"]) == 0
    assert (tmp_path / "a.extra.zip").read_bytes() == archive()
    assert (tmp_path / "a.fixed.png").read_bytes() == b"mine"
    assert "değiştirilmedi" in capsys.readouterr().out
    assert main(["repair", str(source), "--extra"]) == 2


def test_results_do_not_stay_in_memory(folder):
    options = Options(None, 20, 1, False, True)
    entries = list(repair_folder(folder, folder, options))
    held = [entry.repaired for entry in entries if entry.repaired]
    assert held and all(one.result.data == b"" for one in held)
    assert all(one.extra is None or one.extra.data == b"" for one in held)


def test_an_unexpected_error_stays_with_its_file(folder, monkeypatch, capsys):
    repair = repairing.repair
    calls = []

    def fail_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise MemoryError
        return repair(*args)

    monkeypatch.setattr(repairing, "repair", fail_once)
    assert main(["repair", str(folder)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "Beklenmeyen" in next(line for line in lines if line.startswith("a:"))
    assert (folder / "b.dat.fixed.gif").exists() and "Toplam" in lines[-1]


def test_an_interrupt_keeps_what_was_done(folder, tmp_path, monkeypatch, capsys):
    repair = repairing.repair
    calls = []

    def interrupt(*args):
        calls.append(args)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return repair(*args)

    monkeypatch.setattr(repairing, "repair", interrupt)
    report = tmp_path / "r.json"
    assert main(["repair", str(folder), "--report", str(report)]) == 130
    [one] = json.loads(report.read_text("utf-8"))
    assert one["file"] == "a" and "1 dosya onarıldı" in capsys.readouterr().out


def test_what_was_skipped_is_told(tmp_path, capsys):
    (tmp_path / "foto.fixed.png").write_bytes(damaged(png()))
    assert main(["repair", str(tmp_path)]) == 3
    assert "1 NeedFix çıktısı" in capsys.readouterr().out
    (tmp_path / "b").write_bytes(damaged(png()))
    main(["repair", str(tmp_path)])
    report = tmp_path / "r.json"
    assert main(["repair", str(tmp_path), "--report", str(report)]) == 0
    [one] = json.loads(report.read_text("utf-8"))
    assert one["file"] == "b" and one["done"] is True


def test_folder_for_the_results_that_cannot_be_made(folder, tmp_path, capsys):
    target = tmp_path / "yok" / "x"
    assert main(["repair", str(folder), "-o", str(target)]) == 2
    assert str(target) in capsys.readouterr().err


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
