"""Files with restart markers. Every part between two of them can be read on its own."""

import random
import re
import time

import pytest
from images import jpeg_photo

from needfix.bench import right_share
from needfix.cli import main
from needfix.formats import Outcome, analyze
from needfix.formats.jpeg import read_frame, segments
from needfix.formats.jpeg_repair import rate, repair
from needfix.formats.jpeg_scan import Layout, overview, unstuffed
from needfix.identify import FileType

MARKER = re.compile(rb"\xff[\xd0-\xd7]")


def photo(**options):
    return jpeg_photo(480, 240, **options)


def markers(data):
    start = segments(data)[1]
    return [match.start() for match in MARKER.finditer(data, start)]


def view_of(data):
    found, start = segments(data)
    frame = read_frame(found)
    scan = unstuffed(data[start:-2], frame.interval, frame.across * frame.down)
    return overview(Layout(frame), scan.data, scan.starts), scan, start


def repaired(data):
    return repair(data, time.monotonic() + 40, 2)


OPTIONS = [{"restart_marker_rows": 1}, {"restart_marker_blocks": 25}, {"restart_marker_rows": 4}]


@pytest.mark.parametrize("subsampling", [0, 2])
@pytest.mark.parametrize("options", OPTIONS)
def test_healthy_parts_are_read_to_their_ends(subsampling, options):
    data = photo(subsampling=subsampling, **options)
    view, scan, start = view_of(data)
    assert view.healthy and len(view.starts) == len(markers(data)) + 1
    plain, _, _ = view_of(photo(subsampling=subsampling))
    assert view.values == plain.values  # the same colours as without any markers
    raw = data[start:-2]
    assert all(raw[scan.place(i)] == scan.data[i] for i in range(len(scan.data)))
    structure = analyze(FileType.JPEG, data)
    assert structure.checked and structure.healthy


def test_healthy_file_is_not_changed():
    data = jpeg_photo(240, 160, restart_marker_rows=1)
    result = repaired(data)
    assert result.edits == () and result.outcome is Outcome.OPENS


@pytest.mark.parametrize("options", OPTIONS)
def test_restart_markers_limit_the_damage(options):
    original = photo(**options)
    places = markers(original)
    rng = random.Random(len(places))
    damaged = original
    for number in sorted(rng.sample(range(1, len(places) - 1), 3), reverse=True):
        place = rng.randrange(places[number] + 30, places[number + 1] - 30)
        damaged = damaged[:place] + rng.randbytes(9) + damaged[place:]
    view, _, _ = view_of(damaged)
    assert not view.healthy and rate(damaged) is Outcome.PARTIAL
    assert right_share(original, damaged) > 0.6
    result = repaired(damaged)
    assert result.outcome is Outcome.OPENS
    assert right_share(original, result.data) > 0.98
    assert len(markers(result.data)) == len(places)


def test_false_marker_inside_the_junk():
    original = photo(restart_marker_rows=2)
    places = markers(original)
    middle = (places[4] + places[5]) // 2 + 150
    for seed in range(20):
        rng = random.Random(seed)
        junk = rng.randbytes(5) + b"\xff\xd6" + rng.randbytes(5)
        damaged = original[:middle] + junk + original[middle:]
        view = view_of(damaged)[0]
        assert len(view.starts) == len(places) + 1
        if not view.healthy:
            break
    assert right_share(original, repaired(damaged).data) > 0.98


@pytest.mark.parametrize("change", ["inside", "gone"])
def test_lost_marker_costs_only_its_neighbours(change):
    original = photo(restart_marker_rows=1)
    place = markers(original)[9]
    junk = b"\xff\x31\x32\x33\xd1" if change == "inside" else b""
    damaged = original[:place] + junk + original[place + 2 :]
    view, _, _ = view_of(damaged)
    assert len(view.starts) == len(markers(original)) + 1
    assert view.values[-300:] == view_of(original)[0].values[-300:]
    assert right_share(original, repaired(damaged).data) > 0.9


def test_doubtful_place_is_told_but_not_changed(tmp_path, capsys):
    """The colours change at the start of a row, and all numbers are right. Many healthy
    pictures look like this."""
    original = photo(restart_marker_rows=2)
    places = markers(original)
    middle = (places[4] + places[5]) // 2
    path = tmp_path / "a"
    path.write_bytes(original[:middle] + b"\x37\xff\xd6\x91\x18" + original[middle:])
    result = repaired(path.read_bytes())
    assert result.outcome is Outcome.OPENS and result.edits == ()
    assert any(abs(region.offset - middle) < 300 for region in result.unsolved)
    assert main(["repair", str(path), "--jobs", "2"]) == 0
    assert "Çözülemeyen" in capsys.readouterr().out
