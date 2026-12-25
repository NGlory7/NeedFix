import json
import random
import subprocess
import sys

import pytest
from images import bmp, chunk, gif, png

from needfix.cli import main
from needfix.corrupt import CorruptionOptions, corrupt
from needfix.edits import Edit, EditKind, EditState, Evidence, apply_edits
from needfix.formats import analyze
from needfix.identify import FileType

JUNK = b"\x9d\x5a\x11\x7e\xc3"
DAMAGED = JUNK + png()[:900] + b"\x01\x02\x03" + png()[900:]


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "bozuk"
    path.write_bytes(DAMAGED)
    return path


def files(folder):
    return sorted(path.name for path in folder.iterdir())


def test_repairs_and_writes_next_to_the_input(source, tmp_path, capsys):
    assert main(["repair", str(source)]) == 0
    assert (tmp_path / "bozuk.fixed.png").read_bytes() == png()
    assert source.read_bytes() == DAMAGED
    assert files(tmp_path) == ["bozuk", "bozuk.fixed.png"]
    out = capsys.readouterr().out
    assert "DOĞRULANDI" in out and "2 yerde 8 bayt (kesin 2)" in out
    assert "bozuk.fixed.png" in out and "araya 5 çöp bayt girmiş" in out


def test_extension_of_the_input_is_replaced(tmp_path):
    source = tmp_path / "resim yeni.dat"
    source.write_bytes(DAMAGED)
    assert main(["repair", str(source)]) == 0
    assert (tmp_path / "resim yeni.fixed.png").read_bytes() == png()


def test_healthy_file_writes_nothing(tmp_path, capsys):
    source = tmp_path / "a.png"
    source.write_bytes(png())
    assert main(["repair", str(source)]) == 0
    assert "Onarılacak bir şey yok" in capsys.readouterr().out and files(tmp_path) == ["a.png"]


def test_partial_result_is_written_and_named(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(png()[:20000] + bytes(30) + png()[20030:])
    assert main(["repair", str(source), "--budget", "3"]) == 1
    out = capsys.readouterr().out
    regions = analyze(FileType.PNG, png()).regions
    offset = next(r.offset for r in regions if r.offset + r.length > 20000)
    assert "KISMİ" in out and f"0x{offset:08X}  IDAT" in out and "DOĞRULANDI" not in out
    assert (tmp_path / "a.fixed.png").exists()


def test_failed_repair_writes_nothing(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(png()[:33] + png()[-12:])
    assert main(["repair", str(source)]) == 3
    assert "BAŞARISIZ" in capsys.readouterr().out and files(tmp_path) == ["a"]


def test_unknown_type_writes_nothing(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(b"hello world" * 40)
    assert main(["repair", str(source)]) == 3
    assert "tanınmadı" in capsys.readouterr().out and files(tmp_path) == ["a"]


def test_trailing_data_is_mentioned(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(png() + bytes(512))
    assert main(["repair", str(source)]) == 0
    out = capsys.readouterr().out
    assert "512 bayt" in out and f"0x{len(png()):08X}" in out and "sonunda" in out


def test_left_out_chunk_is_mentioned(tmp_path, capsys):
    source = tmp_path / "a"
    original = png(extra=[(b"tEXt", b"Comment\0needfix")])
    source.write_bytes(original.replace(b"needfix", b"needfiz"))
    assert main(["repair", str(source)]) == 0
    out = capsys.readouterr().out
    assert "AÇILIYOR" in out and "DOĞRULANDI" not in out and "0x00000021" in out


def test_existing_output_needs_force(source, tmp_path, capsys):
    target = tmp_path / "bozuk.fixed.png"
    target.write_bytes(b"old")
    assert main(["repair", str(source)]) == 2
    assert target.read_bytes() == b"old" and "--force" in capsys.readouterr().err
    assert main(["repair", str(source), "--force"]) == 0
    assert target.read_bytes() == png()


def test_output_is_never_the_input(source, capsys):
    assert main(["repair", str(source), "-o", str(source), "--force"]) == 2
    assert source.read_bytes() == DAMAGED


def test_report_matches_the_output(source, tmp_path):
    output, report = tmp_path / "out.png", tmp_path / "r.json"
    assert main(["repair", str(source), "-o", str(output), "--report", str(report)]) == 0
    content = json.loads(report.read_text("utf-8"))
    assert content["type"] == "png" and content["outcome"] == "verified"
    assert content["checks_passed"] == content["checks_total"] and content["unsolved"] == []
    assert content["output"] == str(output)
    edits = [
        Edit(
            EditKind(e["kind"]),
            e["offset"],
            e["length"],
            bytes.fromhex(e["data"]),
            e["reason"],
            Evidence(e["evidence"]),
            EditState(e["state"]),
        )
        for e in content["edits"]
    ]
    assert apply_edits(DAMAGED, edits) == output.read_bytes() == png()


def test_report_and_output_must_differ(source, tmp_path):
    target = str(tmp_path / "same")
    assert main(["repair", str(source), "-o", target, "--report", target]) == 2
    assert files(tmp_path) == ["bozuk"]


@pytest.mark.parametrize("make", [gif, bmp])
def test_healthy_files_of_other_types(make, tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(make())
    assert main(["repair", str(source)]) == 0
    assert "sağlam görünüyor" in capsys.readouterr().out and files(tmp_path) == ["a"]


@pytest.mark.parametrize(("make", "suffix"), [(gif, "gif"), (bmp, "bmp")])
def test_every_type_has_its_suffix(make, suffix, tmp_path, capsys):
    source = tmp_path / "a"
    data = make()
    source.write_bytes(data[:-40] + b"\x91\x02\x5b\x77\x31" + data[-40:])
    main(["repair", str(source)])
    assert suffix.upper() in capsys.readouterr().out
    assert files(tmp_path) == ["a", f"a.fixed.{suffix}"]


def test_type_can_be_forced(source, tmp_path):
    assert main(["repair", str(source), "--type", "png"]) == 0
    assert main(["repair", str(source), "--type", "gif", "--force"]) == 3


@pytest.mark.parametrize("budget", ["0", "-1", "nan", "inf"])
def test_budget_must_be_a_positive_number(source, tmp_path, budget, capsys):
    assert main(["repair", str(source), f"--budget={budget}"]) == 2
    assert "süre" in capsys.readouterr().err.lower() and files(tmp_path) == ["bozuk"]


def test_jobs_must_be_positive(source, tmp_path, capsys):
    assert main(["repair", str(source), "--jobs", "0"]) == 2
    assert capsys.readouterr().err and files(tmp_path) == ["bozuk"]


def test_interrupt_ends_the_other_processes(tmp_path):
    """Ctrl+C during a long search: exit code 130, no traceback, no process left behind."""
    body = random.Random(1).randbytes(30)
    data = png(idat_size=10**9)
    for place in range(30000, 1000, -2500):
        data = data[:place] + body[: place % 17 + 4] + data[place:]
    (tmp_path / "a").write_bytes(data)
    script = (
        "import _thread, multiprocessing, sys, threading\n"
        "from needfix.cli import main\n"
        "if __name__ == '__main__':\n"
        "    threading.Timer(6, _thread.interrupt_main).start()\n"
        "    code = main(['repair', sys.argv[1], '--jobs', '2'])\n"
        "    sys.exit(code + len(multiprocessing.active_children()))\n"
    )
    (tmp_path / "run.py").write_text(script, "utf-8")
    command = [sys.executable, str(tmp_path / "run.py"), str(tmp_path / "a")]
    done = subprocess.run(command, capture_output=True, timeout=50, check=False)
    assert done.returncode == 130 and b"Traceback" not in done.stderr
    assert not (tmp_path / "a.fixed.png").exists()


@pytest.mark.parametrize("option", ["-o", "--report"])
def test_missing_folder_is_noticed_before_the_search(source, tmp_path, option, monkeypatch, capsys):
    monkeypatch.setattr("needfix.repairing.repair", lambda *_: pytest.fail("searched too early"))
    assert main(["repair", str(source), option, str(tmp_path / "yok" / "x")]) == 2
    assert "yok" in capsys.readouterr().err and files(tmp_path) == ["bozuk"]


def test_result_is_shown_even_if_the_report_cannot_be_written(
    source, tmp_path, monkeypatch, capsys
):
    from needfix import cli
    from needfix.files import NeedFixError

    write = cli.write_output

    def fail_for_reports(path, *args, **options):
        if path.suffix == ".json":
            raise NeedFixError("rapor yazılamadı")
        write(path, *args, **options)

    monkeypatch.setattr(cli, "write_output", fail_for_reports)
    assert main(["repair", str(source), "--report", str(tmp_path / "r.json")]) == 2
    captured = capsys.readouterr()
    assert "DOĞRULANDI" in captured.out and "rapor yazılamadı" in captured.err


def test_failed_repair_says_that_nothing_was_written(tmp_path, capsys):
    source = tmp_path / "a"
    source.write_bytes(JUNK + png()[:33] + chunk(b"IDAT", b"nonsense") + png()[-12:])
    assert main(["repair", str(source), "--budget", "3"]) == 3
    assert "yazılmadı" in capsys.readouterr().out and files(tmp_path) == ["a"]


@pytest.mark.parametrize("options", [["--jobs", "500"], ["--budget", "1e12"]])
def test_extreme_options_work(tmp_path, options):
    source = tmp_path / "a"
    damaged = corrupt(png(idat_size=10**9), CorruptionOptions(seed=2, insertions=3))
    source.write_bytes(damaged.data)
    assert main(["repair", str(source), "--jobs", "2", *options]) == 0
    assert (tmp_path / "a.fixed.png").read_bytes() == png(idat_size=10**9)
