import os
import subprocess
import sys

import pytest
from images import png

import needfix
from needfix.cli import main


def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"needfix {needfix.__version__}"


def test_no_command_is_usage_error():
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code == 2


def test_identify_reports_type_and_junk(tmp_path, capsys):
    path = tmp_path / "bozuk"
    path.write_bytes(b"\xc3\x9d\x5a" + png())
    assert main(["identify", str(path)]) == 0
    out = capsys.readouterr().out
    assert "PNG" in out and "8/8" in out and "3 çöp bayt" in out
    assert "IHDR, IDAT, IEND" in out


def test_identify_reports_changed_bytes(tmp_path, capsys):
    path = tmp_path / "bozuk"
    path.write_bytes(b"XX" + png()[2:])
    assert main(["identify", str(path)]) == 0
    out = capsys.readouterr().out
    assert "6/8" in out and "2 bayt değişmiş" in out and "çöp" not in out


def test_unknown_file_exits_3(tmp_path, capsys):
    path = tmp_path / "x"
    path.write_bytes(b"merhaba " * 100)
    assert main(["identify", str(path)]) == 3
    assert "tanınmadı" in capsys.readouterr().out


def test_missing_file_exits_2_without_traceback(tmp_path, capsys):
    assert main(["identify", str(tmp_path / "yok")]) == 2
    assert capsys.readouterr().err.startswith("Hata:")


def test_console_that_cannot_print_turkish(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(png())
    run = subprocess.run(
        [sys.executable, "-m", "needfix", "identify", str(path)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
    )
    assert run.returncode == 0 and b"PNG" in run.stdout and b"Traceback" not in run.stderr


def test_interrupt_ends_without_traceback(tmp_path, monkeypatch, capsys):
    def interrupt(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr("needfix.cli.read_input", interrupt)
    assert main(["identify", str(tmp_path)]) == 130
    assert "İptal" in capsys.readouterr().err


def test_reader_that_stops_early_causes_no_traceback(tmp_path):
    path = tmp_path / "a"
    path.write_bytes(png())
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        run = subprocess.run(
            [sys.executable, "-m", "needfix", "scan", str(path)],
            stdout=write_end,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(write_end)
    assert run.stderr == b""


def test_container_is_named(tmp_path, capsys):
    path = tmp_path / "a"
    path.write_bytes(b"PK\x03\x04" + bytes(30) + png())
    assert main(["identify", str(path)]) == 3
    out = capsys.readouterr().out
    assert "tanınmadı" in out and "ZIP" in out
