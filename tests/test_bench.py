import io

import pytest
from gifs import Frame, gif, picture
from images import SAMPLES, jpeg_photo, png
from PIL import Image

from needfix.bench import iter_cases, right_share, run_bench, run_repair_bench
from needfix.cli import main
from needfix.corrupt import CorruptionOptions, JunkStyle, corrupt
from needfix.edits import apply_edits
from needfix.formats import Outcome, RepairResult, analyze
from needfix.formats.png_stream import Header
from needfix.identify import FileType, identify

GIF = gif(Frame(picture()))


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


def png_folder(folder, count=3):
    for number in range(count):
        (folder / f"{number}.png").write_bytes(png(seed=number))
    return folder


def test_exact_repairs_are_counted(tmp_path):
    cases = iter_cases(png_folder(tmp_path), seed=1, insertions=1)
    summary = run_repair_bench(cases, budget=20, jobs=1)
    assert set(summary.counts) == {(FileType.PNG, style) for style in JunkStyle}
    for counts in summary.counts.values():
        assert (counts.exact, counts.verified, counts.falsely_verified, counts.total) == (
            3,
            3,
            0,
            3,
        )
    assert len(summary.seconds) == 9


def test_wrong_but_verified_is_counted_separately(tmp_path, monkeypatch):
    def wrong(file_type, data, deadline, jobs):
        return RepairResult(Outcome.VERIFIED, b"wrong", (), (), 4, 4)

    monkeypatch.setattr("needfix.bench.repair", wrong)
    summary = run_repair_bench(iter_cases(png_folder(tmp_path, 1), seed=1), budget=1, jobs=1)
    for counts in summary.counts.values():
        assert (counts.exact, counts.verified, counts.falsely_verified, counts.total) == (
            0,
            1,
            1,
            1,
        )


def test_files_that_cannot_be_proven_are_not_measured(tmp_path):
    (tmp_path / "a.png").write_bytes(png() + b"more")
    (tmp_path / "b.jpg").write_bytes(jpeg_photo(320, 240) + b"more")
    (tmp_path / "c.jpg").write_bytes(jpeg_photo(320, 240, progressive=True))
    assert run_repair_bench(iter_cases(tmp_path, seed=1), budget=5, jobs=1).counts == {}


def test_limit_is_reproducible(tmp_path):
    folder = png_folder(tmp_path, 8)
    first, second = ([c.name for c in iter_cases(folder, seed=5, limit=3)] for _ in range(2))
    assert first == second and len(set(first)) == 3
    assert set(first) != {c.name for c in iter_cases(folder, seed=6, limit=3)}


def test_result_does_not_depend_on_jobs(tmp_path):
    folder = png_folder(tmp_path, 2)
    one, two = (
        run_repair_bench(iter_cases(folder, seed=1, insertions=2), budget=20, jobs=jobs).counts
        for jobs in (1, 2)
    )
    assert one == two


def test_repair_bench_command(tmp_path, capsys):
    folder = png_folder(tmp_path, 2)
    arguments = ["--repair", "--count", "1", "--limit", "1", "--jobs", "1"]
    assert main(["bench", str(folder), *arguments]) == 0
    out = capsys.readouterr().out
    assert "1 çöp" in out and "1/1" in out and "Yanlış doğrulanan : 0" in out


@pytest.mark.parametrize(
    "option",
    [
        "--jobs=0",
        "--limit=0",
        "--budget=0",
        "--count=-1",
        "--as-png=0",
        "--size=0",
        "--search-jobs=0",
    ],
)
def test_bad_numbers_are_user_errors(tmp_path, option, capsys):
    assert main(["bench", str(png_folder(tmp_path, 1)), "--repair", option]) == 2
    assert capsys.readouterr().err


def test_photos_are_measured_as_png(tmp_path):
    photo = SAMPLES[FileType.JPEG](320, 240)
    (tmp_path / "a.jpg").write_bytes(photo)
    cases = list(iter_cases(tmp_path, seed=1, insertions=1, convert=FileType.PNG, convert_size=100))
    assert [case.style for case in cases] == list(JunkStyle)
    for case in cases:
        assert case.type is FileType.PNG
        labels = [region.label for region in analyze(FileType.PNG, case.original).regions]
        assert labels == ["signature", "IHDR", "IDAT #1", "IEND"]
        assert Header.parse(case.original[16:29]) == Header(100, 75, 8, 2, False)
    assert (tmp_path / "a.jpg").read_bytes() == photo
    counts = run_repair_bench(cases, budget=20, jobs=1).counts
    assert sum(count.exact for count in counts.values()) == 3


@pytest.mark.parametrize("kind", [FileType.GIF, FileType.BMP])
def test_photos_are_measured_as_other_types(tmp_path, kind):
    (tmp_path / "a.jpg").write_bytes(SAMPLES[FileType.JPEG](320, 240))
    cases = list(iter_cases(tmp_path, seed=1, insertions=1, convert=kind, convert_size=100))
    assert len(cases) == 3 and {case.type for case in cases} == {kind}
    with Image.open(io.BytesIO(cases[0].original)) as image:
        assert image.size == (100, 75) and image.format == kind.name
    nearly, total, share = run_repair_bench(cases, budget=20, jobs=1).pictures
    assert total == 3 and nearly >= 2 and share > 0.7


def test_as_png_is_short_for_as_and_size(tmp_path, capsys):
    (tmp_path / "a.jpg").write_bytes(SAMPLES[FileType.JPEG](320, 240))
    command = ["bench", str(tmp_path), "--repair", "--count=1", "--jobs=1"]
    assert main([*command, "--as-png=90"]) == 0
    first = capsys.readouterr().out.splitlines()[:4]
    assert main([*command, "--as=png", "--size=90"]) == 0
    assert capsys.readouterr().out.splitlines()[:4] == first and "PNG" in first[-1]


def test_search_jobs_reach_the_repair(tmp_path, monkeypatch):
    seen = []

    def spy(file_type, data, deadline, jobs):
        seen.append(jobs)
        return RepairResult(Outcome.VERIFIED, data, (), (), 4, 4)

    monkeypatch.setattr("needfix.bench.repair", spy)
    cases = iter_cases(png_folder(tmp_path, 1), seed=1)
    run_repair_bench(cases, budget=1, jobs=1, search_jobs=5)
    assert seen and set(seen) == {5}


def test_jpeg_pictures_are_compared_by_what_is_seen(tmp_path, capsys):
    original = jpeg_photo(240, 160)
    (tmp_path / "a.jpg").write_bytes(original)
    summary = run_repair_bench(iter_cases(tmp_path, seed=3, insertions=1), budget=20, jobs=1)
    nearly, total, share = summary.pictures
    assert total == 3 and 0 <= nearly <= 3 and 0.3 < share <= 1
    assert main(["bench", str(tmp_path), "--repair", "--count", "1", "--budget", "5"]) == 0
    assert "/3, ortalama" in capsys.readouterr().out


def test_right_share():
    original = jpeg_photo(240, 160)
    assert right_share(original, original) == 1
    assert right_share(original, original[:200]) == 0
    assert right_share(original, jpeg_photo(160, 240)) == 0
    start = original.index(b"\xff\xda") + 14
    middle = (start + len(original)) // 2
    assert 0.2 < right_share(original, original[:middle] + b"\xff\xd9") < 0.9
    huge = GIF[:6] + b"\x30\x80\x29\x92" + GIF[10:]
    assert right_share(GIF, GIF) == 1 and right_share(GIF, huge) == 0
