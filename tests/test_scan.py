import json

import pytest
from images import gif, jpeg_photo, png

from needfix.cli import main
from needfix.report import scan


def write(folder, data):
    path = folder / "a"
    path.write_bytes(data)
    return path


def test_healthy_png_exits_0(tmp_path, capsys):
    path = write(tmp_path, png())
    assert main(["scan", str(path)]) == 0
    out = capsys.readouterr().out
    assert "PNG" in out and "Önce bakılacak" not in out and "bozuk" not in out


def test_damaged_png_lists_the_chunk(tmp_path, capsys):
    path = write(tmp_path, png() + b"\xc3" * 12)
    before = path.read_bytes()
    assert main(["scan", str(path), "--report", str(tmp_path / "r.json")]) == 1
    out = capsys.readouterr().out
    assert "dosya sonu" in out and "12 fazla bayt" in out and "C3 tekrarı" in out
    report = json.loads((tmp_path / "r.json").read_text("utf-8"))
    assert report["type"] == "png"
    assert [r["surplus"] for r in report["regions"] if not r["healthy"]] == [12]
    assert report["hints"] == [{"offset": len(png()), "length": 12, "unit": "c3"}]
    assert path.read_bytes() == before


def test_changed_and_unknown_damage_are_told_apart(tmp_path, capsys):
    data = bytearray(png())
    data[200] ^= 0xFF
    assert main(["scan", str(write(tmp_path, bytes(data)))]) == 1
    assert "baytlar değişmiş" in capsys.readouterr().out
    assert main(["scan", str(write(tmp_path, png()[:3000]))]) == 1
    assert "fazlalık bilinmiyor" in capsys.readouterr().out


def test_truncated_png_exits_1(tmp_path, capsys):
    assert main(["scan", str(write(tmp_path, png()[:-12]))]) == 1
    assert "eksik" in capsys.readouterr().out


def test_unsupported_structure_is_not_called_healthy(tmp_path, capsys):
    assert main(["scan", str(write(tmp_path, gif()))]) == 1
    assert "henüz yok" in capsys.readouterr().out


def test_type_can_be_forced(tmp_path, capsys):
    path = write(tmp_path, b"merhaba " * 100)
    assert main(["scan", str(path)]) == 3
    assert "tanınmadı" in capsys.readouterr().out
    assert main(["scan", str(path), "--type", "png"]) == 1
    assert "PNG" in capsys.readouterr().out


def test_unknown_type_name_is_a_usage_error(tmp_path):
    with pytest.raises(SystemExit) as stop:
        main(["scan", str(write(tmp_path, png())), "--type", "zip"])
    assert stop.value.code == 2


def test_report_never_overwrites_the_input(tmp_path):
    path = write(tmp_path, png())
    assert main(["scan", str(path), "--report", str(path), "--force"]) == 2
    assert path.read_bytes() == png()


def test_repeats_in_healthy_parts_are_not_hints():
    text = (b"tEXt", b"Comment\x00" + b"-" * 200)
    assert scan(png(extra=[text])).hints == ()
    (hint,) = scan(png(extra=[text]) + b"\x9d" * 9).hints
    assert (hint.length, hint.unit) == (9, b"\x9d")


def test_jpeg(tmp_path, capsys):
    path = write(tmp_path, jpeg_photo())
    assert main(["scan", str(path)]) == 0
    path = write(tmp_path, jpeg_photo()[:9000] + jpeg_photo()[8000:])
    assert main(["scan", str(path)]) == 1
    assert "resim" in capsys.readouterr().out
    path = write(tmp_path, jpeg_photo(progressive=True))
    assert main(["scan", str(path)]) == 1
    assert "denetlenemiyor" in capsys.readouterr().out
