import pytest
from images import SAMPLES, png

from needfix.bench import iter_cases, run_bench
from needfix.cli import main
from needfix.corrupt import CorruptionOptions, JunkStyle, corrupt
from needfix.edits import apply_edits
from needfix.identify import FileType, identify


@pytest.mark.parametrize(
    ("kind", "minimum"),
    [(FileType.PNG, 49), (FileType.JPEG, 49), (FileType.GIF, 45), (FileType.BMP, 45)],
)
def test_recognition_rate_on_damaged_images(kind, minimum):
    hits = 0
    for seed in range(50):
        options = CorruptionOptions(seed=seed, damage_header=True)
        best = identify(corrupt(SAMPLES[kind](seed=seed), options).data).best
        hits += best is not None and best.type is kind
    assert hits >= minimum


def test_each_file_is_tried_with_each_junk_style(tmp_path):
    (tmp_path / "alt").mkdir()
    (tmp_path / "alt" / "a.PNG").write_bytes(png())
    (tmp_path / "tiny.png").write_bytes(png(4, 4))
    (tmp_path / "fake.png").write_bytes(b"not an image " * 1000)
    (tmp_path / "notes.txt").write_bytes(png())
    cases = list(iter_cases(tmp_path, seed=1))
    assert [c.style for c in cases] == list(JunkStyle)
    assert {c.name for c in cases} == {"alt/a.PNG"}
    for case in cases:
        assert {i.style for i in case.damaged.insertions} == {case.style}
        assert apply_edits(case.damaged.data, case.damaged.undo) == case.original == png()


def test_cases_are_reproducible_but_differ_between_files(tmp_path):
    for name in ("a.png", "b.png"):
        (tmp_path / name).write_bytes(png())
    first, second = (list(iter_cases(tmp_path, seed=1)) for _ in range(2))
    assert first == second
    assert first[0].damaged != first[3].damaged


def test_summary_counts_by_type_and_style(tmp_path):
    for kind, make in SAMPLES.items():
        (tmp_path / f"a.{kind}").write_bytes(make(320, 240))
    summary = run_bench(iter_cases(tmp_path, seed=1))
    assert set(summary.recognised) == {(kind, style) for kind in FileType for style in JunkStyle}
    assert all(total == 1 for _, total in summary.recognised.values())


def test_command_prints_a_row_per_type(tmp_path, capsys):
    (tmp_path / "a.png").write_bytes(png())
    assert main(["bench", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PNG" in out and "1/1" in out and "JPEG" not in out


def test_folder_without_images_is_a_user_error(tmp_path):
    assert main(["bench", str(tmp_path)]) == 2
    assert main(["bench", str(tmp_path / "yok")]) == 2
