"""What the independent review of the JPEG repair found."""

import io
import random
import re
import struct
import time

import pytest
from images import jpeg_photo
from person import settled
from PIL import Image, ImageDraw

from needfix.bench import right_share
from needfix.cli import main
from needfix.edits import apply_edits
from needfix.formats import Outcome, analyze
from needfix.formats.jpeg import END, read_frame, segments
from needfix.formats.jpeg_repair import repair, repair_with_puzzle
from needfix.formats.jpeg_scan import Layout, overview, unstuffed
from needfix.identify import FileType
from needfix.screens import open_session
from needfix.session import Phase


def repaired(data, seconds=30, jobs=2):
    result = repair(data, time.monotonic() + seconds, jobs)
    assert apply_edits(data, result.edits) == result.data
    return result


def saved(image, **options):
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", **{"quality": 80} | options)
    return buffer.getvalue()


def drawn(kind, seed, size=(400, 300)):
    """Pictures with edges from the left to the right, or whose rows really have moved."""
    rng = random.Random(f"{kind}/{seed}")
    wide, high = size

    def colour():
        return rng.randrange(256), rng.randrange(256), rng.randrange(256)

    image = Image.new("RGB", size, colour())
    draw = ImageDraw.Draw(image)
    if kind == "bands":
        top = 0
        while top < high:
            step = rng.choice((8, 16, 24, 40))
            draw.rectangle((0, top, wide, top + step - 1), fill=colour())
            top += step
    elif kind == "sunset":
        draw.rectangle((0, rng.randrange(high // 3, 2 * high // 3), wide, high), fill=colour())
        for _ in range(4):
            x = rng.randrange(wide)
            box = x, rng.randrange(high), x + rng.randrange(20, 300), high
            draw.rectangle((box[0], min(box[1], high), box[2], high), fill=colour())
    elif kind == "torn":
        base = Image.radial_gradient("L").resize(size).convert("RGB")
        for top in range(0, high, 16):
            strip = base.crop((0, top, wide, top + 16))
            image.paste(strip, (rng.choice((0, 0, 16, -16, 32)), top))
    grain = Image.frombytes("RGB", size, rng.randbytes(wide * high * 3))
    return saved(Image.blend(image, grain, rng.choice((0, 0, 0.04, 0.1))), subsampling=2)


def test_file_without_its_last_bytes():
    data = jpeg_photo(160, 120)
    assert repaired(data[:-1], 5, 1).data == data
    place = data.index(b"\xff\x00", segments(data)[1] + 2000)
    for end in (place + 1, place + 2):
        assert repaired(data[:end], 3, 1).outcome is Outcome.PARTIAL


@pytest.mark.parametrize("seed", [0, 3, 6])
def test_healthy_picture_with_moved_rows_loses_nothing(seed):
    data = drawn("torn", seed, (320, 240))
    result = repaired(data)
    assert result.data == data and result.edits == ()


@pytest.mark.parametrize("tables", [[[60] + [300] * 63] * 2, [[600] + [300] * 63] * 2])
def test_quantisers_of_two_bytes(tables):
    image = Image.open(io.BytesIO(jpeg_photo(240, 160)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", qtables=tables)
    data = buffer.getvalue()
    assert struct.unpack(">H", data[data.index(b"\xff\xdb") + 5 :][:2]) == (tables[0][0],)
    result = repaired(data)
    assert result.data == data and result.outcome is Outcome.OPENS


def test_quantiser_that_starts_with_zero():
    data = bytearray(jpeg_photo(240, 160))
    data[data.index(b"\xff\xdb") + 5] = 0
    assert repaired(bytes(data), 5, 1).outcome is not Outcome.VERIFIED


@pytest.mark.parametrize("kind", ["bands", "sunset"])
@pytest.mark.parametrize("seed", range(6))
def test_barely_damaged_picture_does_not_get_worse(kind, seed):
    original = drawn(kind, seed)
    start = segments(original)[1]
    rng = random.Random(seed)
    place = rng.randrange(start + 20, len(original) - 20)
    damaged = original[:place] + rng.randbytes(rng.randrange(4, 21)) + original[place:]
    before, after = (right_share(original, d) for d in (damaged, repaired(damaged).data))
    assert after > before - 0.03


def test_marker_inside_the_scan_is_damage():
    """The number of blocks fits by chance, but no scan contains a bare FF."""
    original = jpeg_photo(320, 240, 2)
    start = segments(original)[1]
    for seed in range(200):
        rng = random.Random(seed)
        place = rng.randrange(start + 500, len(original) - 1500)
        junk = rng.randbytes(3) + b"\xff" + bytes([rng.randrange(0x40, 0xBF)]) + rng.randbytes(3)
        damaged = original[:place] + junk + original[place:]
        if len(segments(damaged)[0]) and right_share(original, damaged) == 0:
            break
    else:
        raise AssertionError
    assert not analyze(FileType.JPEG, damaged).healthy
    result = repaired(damaged)
    assert result.outcome is not Outcome.FAILED
    assert right_share(original, result.data) > 0.6


@pytest.mark.parametrize("gap", [b"\0", b"\n", bytes(range(1, 17)), b"\0" * 2000])
def test_hidden_jpeg_behind_a_gap(gap):
    data = jpeg_photo(160, 120)
    behind = gap + jpeg_photo(320, 240)
    result = repaired(data + behind)
    assert result.data == data and result.outcome is Outcome.OPENS
    assert [(e.reason, e.length) for e in result.edits] == [("trailing", len(behind))]


def test_end_of_the_time_is_told(tmp_path, capsys):
    path = tmp_path / "a"
    path.write_bytes(jpeg_photo(480, 360))
    result = repaired(path.read_bytes(), 0.001, 1)
    assert result.outcome is Outcome.PARTIAL and not result.in_time
    assert main(["repair", str(path), "--budget", "0.001", "--jobs", "1"]) == 1
    assert "süre doldu" in capsys.readouterr().out


def test_many_segments_in_front_of_a_run_of_fill_bytes():
    data = jpeg_photo(64, 48)
    count, run = 4000, 1_500_000
    segment = struct.pack(">BBH", 0xFF, 0xFE, 60_000)
    hostile = data[:2] + segment * count + b"\xff" * run + data[2:]
    begin = time.monotonic()
    repaired(hostile, 1, 1)
    assert time.monotonic() - begin < 6


@pytest.mark.parametrize("share", [0.15, 0.6])
def test_cut_progressive_file_is_partial(share):
    data = jpeg_photo(320, 240, 2, progressive=True)
    start = segments(data)[1]
    cut = data[: start + int((len(data) - start) * share)]
    assert repaired(cut, 5, 1).outcome is Outcome.PARTIAL


@pytest.mark.parametrize("fill", [b"\xff", b"\xff\xff\xff"])
def test_fill_bytes_in_front_of_a_marker_are_allowed(fill):
    plain, parts = jpeg_photo(160, 120), jpeg_photo(160, 120, restart_marker_blocks=5)
    place = parts.index(b"\xff\xd3")
    for data in (plain[:-2] + fill + END, parts[:place] + fill + parts[place:]):
        assert analyze(FileType.JPEG, data).healthy
        result = repaired(data, 10, 1)
        assert result.edits == () and result.outcome is Outcome.OPENS


def test_doubts_in_a_damaged_file_make_it_partial(tmp_path, capsys):
    """The place where the colours change could be real, but the header was damaged, too."""
    original = jpeg_photo(480, 240, restart_marker_rows=2)
    place = original.index(b"\xff\xd4") + 700
    path = tmp_path / "a"
    damaged = original[:place] + b"\x37\xff\xd6\x91\x18" + original[place:]
    for seed in range(60):
        rng = random.Random(seed)
        place = rng.randrange(segments(original)[1] + 3000, len(original) - 3000)
        damaged = original[:place] + rng.randbytes(5) + original[place:]
        healthy = repaired(damaged, 20)
        if healthy.unsolved and not healthy.edits:
            break
    else:
        pytest.skip("every place was clear")
    assert healthy.outcome is Outcome.OPENS
    path.write_bytes(damaged)
    assert main(["repair", str(path), "--jobs", "2"]) == 0
    assert "Şüpheli" in capsys.readouterr().out
    assert repaired(b"\xff\xd9" + damaged[2:], 20).outcome is Outcome.PARTIAL


@pytest.mark.parametrize("seed", [4, 30, 32])
def test_right_number_of_units_does_not_end_the_search_too_early(seed):
    """The shifts of the pieces that are left add up to nothing for a while."""
    original = jpeg_photo(480, 360, 2)
    start = segments(original)[1]
    rng = random.Random(seed)
    damaged = original
    places = (rng.randrange(start + 500, len(original) - 500) for _ in range(5))
    for place in sorted(places, reverse=True):
        damaged = damaged[:place] + rng.randbytes(rng.randrange(4, 21)) + damaged[place:]
    assert right_share(original, repaired(damaged, 60).data) > 0.95


# --- the review of the repair screen -----------------------------------------


def session_for(data, budget=0.05, jobs=2):
    session = open_session(FileType.JPEG, data, budget, jobs)
    session.start()
    return session, settled(session)


@pytest.mark.parametrize("seed", range(3))
def test_end_of_a_part_can_be_pointed_at(seed):
    """Only a few squares follow, so there is little to compare."""
    original = jpeg_photo(480, 240, 2, restart_marker_rows=2)
    found, start = segments(original)
    layout = Layout(read_frame(found))
    clean = unstuffed(original[start:-2], layout.frame.interval, layout.units)
    view = overview(layout, clean.data, clean.starts)
    part = 1 + 2 * seed
    unit = (part + 1) * layout.part - 7
    place = clean.place(view.positions[unit * layout.kinds] // 8)
    junk = random.Random(seed).randbytes(9).replace(b"\xff", b"\x11")
    damaged = original[: start + place] + junk + original[start + place :]
    session, before = session_for(damaged)
    try:
        row, column = divmod(unit, layout.across)
        session.look_at(before.version, 16 * row, 16 * column)
        after = settled(session)
        shares = []
        for choice in after.choices:
            shares.append(
                right_share(
                    original,
                    damaged[: choice.offset] + damaged[choice.offset + choice.length :],
                )
            )
        assert max(shares, default=0) > 0.98
    finally:
        session.close()


def test_cuts_on_both_sides_of_a_restart_marker():
    original = jpeg_photo(480, 240, restart_marker_rows=2)
    marker = original.index(b"\xff\xd2")
    damaged = original[:marker] + b"\x31\x32\x33\x34\x35\x36" + original[marker : marker + 2]
    damaged += b"\x41\x42\x43\x44\x45" + original[marker + 2 :]
    session, view = session_for(damaged)
    try:
        for index in range(len(view.cuts)):  # the engine may have found something
            session.put_back(view.version, len(view.cuts) - 1 - index)
            view = settled(session)
        for piece in ((marker, 6), (marker + 8, 5)):
            session.cut(view.version, *piece)
            view = settled(session)
        assert [(cut.offset, cut.length) for cut in view.cuts] == [(marker, 6), (marker + 8, 5)]
        assert session.output().data == original
        assert view.phase is Phase.CHECK and session.output().outcome is Outcome.OPENS
        session.put_back(view.version, 0)
        assert [cut.offset for cut in settled(session).cuts] == [marker + 8]
    finally:
        session.close()


def test_junk_between_ff_and_its_00():
    original = jpeg_photo(480, 360)
    start = segments(original)[1]
    places = [m.start() + 1 for m in re.finditer(rb"\xff\x00", original[start:])][3:60:9]
    assert len(places) > 3
    for place in places:
        at = start + place
        damaged = original[:at] + b"\x21\x43\x65\x87\x19" + original[at:]
        _, puzzle = repair_with_puzzle(damaged, time.monotonic() - 1, 1, read_anyway=True)
        piece = puzzle.in_scan(at, 5)
        assert puzzle.in_file(*piece) == (at, 5)
        view = puzzle.view((piece,))
        assert puzzle.file((piece,)) == original
        assert view.healthy and puzzle.fits((piece,), view)
        # What the engine offers may leave the 00 to the picture, but means the same bytes.
        session, before = session_for(damaged, jobs=1)
        try:
            for index in range(len(before.cuts)):
                session.put_back(before.version, len(before.cuts) - 1 - index)
                before = settled(session)
            session.cut(before.version, at, 5)
            assert settled(session).phase is Phase.CHECK
        finally:
            session.close()


def test_search_for_places_can_be_interrupted(monkeypatch):
    original = jpeg_photo(480, 360)
    start = segments(original)[1]
    session, view = session_for(
        original[: start + 9000] + b"\x31\x99\x17" + original[start + 9000 :]
    )
    seen = []

    def endless(view, shift=None, check=lambda: None):
        seen.append(1)
        while True:
            check()
            time.sleep(0.01)

    try:
        monkeypatch.setattr("needfix.jpeg_session.spots", endless)
        session.cut(view.version, start + 3000, 2)
        end = time.monotonic() + 5
        while not seen and time.monotonic() < end:
            time.sleep(0.05)
        begin = time.monotonic()
        session.undo(session.view().version)
        assert settled(session).phase == view.phase
        session.close()
        assert seen and time.monotonic() - begin < 3
    finally:
        session.close()
