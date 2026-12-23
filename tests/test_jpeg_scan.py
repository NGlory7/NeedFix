import io
import random
import time

import pytest
from hypothesis import given
from hypothesis import strategies as st
from images import jpeg, jpeg_photo
from PIL import Image

from needfix.formats import analyze
from needfix.formats.jpeg import END, Table, end_of_image, read_frame, segments
from needfix.formats.jpeg_scan import Blocks, Layout, overview, unstuffed
from needfix.identify import FileType


def opened(data):
    """The layout of a file and its scan without the stuffing."""
    found, start = segments(data)
    raw = data[start : end_of_image(data, start) - len(END)]
    return Layout(read_frame(found)), unstuffed(raw).data


def with_junk(data, count, seed=0, longest=20):
    rng = random.Random(seed)
    places = sorted(rng.sample(range(500, len(data) - 2000), count))
    result, position = b"", 0
    for place in places:
        result += data[position:place] + rng.randbytes(rng.randint(1, longest))
        position = place
    return result + data[position:], places


def junk_in_scan(data, count, seed=0):
    start = segments(data)[1]
    return data[:start] + with_junk(data[start:], count, seed)[0]


@pytest.mark.parametrize(
    ("subsampling", "mode"), [(0, "RGB"), (1, "RGB"), (2, "RGB"), (0, "L"), (0, "CMYK")]
)
def test_counts_and_mean_colours_match_pillow(subsampling, mode):
    data = jpeg_photo(300, 220, subsampling, mode)
    layout, scan = opened(data)
    view = overview(layout, scan)
    assert not view.impossible and view.surplus == 0 and 0 <= view.bits_left < 8
    assert len(view.values) == layout.units * layout.kinds
    image = Image.open(io.BytesIO(data))
    if mode == "RGB":
        image.draft("YCbCr", image.size)
    means = image.getchannel(0).reduce(8)
    step = layout.frame.quantisers[layout.frame.components[0].quantiser][0]
    for index, value in enumerate(view.values):
        component, column, row = layout.place(index)
        if component == 0 and column < 300 // 8 and row < 220 // 8:
            seen = means.getpixel((column, row))
            seen = 255 - seen if mode == "CMYK" else seen
            assert abs(min(255, max(0, value * step / 8 + 128)) - seen) <= 2


def test_optimised_tables_work():
    view = overview(*opened(jpeg_photo(optimize=True, quality=40)))
    assert not view.impossible and view.surplus == 0


@pytest.mark.parametrize("subsampling", [0, 2])
def test_above_leads_to_the_block_above(subsampling):
    layout, _ = opened(jpeg_photo(subsampling=subsampling))
    first = 3 * layout.row + 5 * layout.kinds
    for kind in range(layout.kinds):
        component, column, row = layout.place(first + kind)
        if layout.above[kind]:
            place = layout.place(first + kind - layout.above[kind])
            assert place == (component, column, row - 1)
    assert sum(distance > 0 for distance in layout.above) == (3 if subsampling == 0 else 4)


@pytest.mark.parametrize("seed", range(6))
def test_data_falls_into_step_again_behind_junk(seed):
    layout, scan = opened(jpeg_photo(subsampling=seed % 3))
    whole = overview(layout, scan)
    broken, _ = with_junk(scan, 4, seed)
    view = overview(layout, broken)
    count = 30 * layout.kinds
    assert [view.step(i) for i in range(-count, 0)] == [whole.step(i) for i in range(-count, 0)]
    assert view.bits_left == whole.bits_left


@pytest.mark.parametrize("seed", range(6))
def test_surplus_of_units_is_known_without_repair(seed):
    layout, scan = opened(jpeg_photo(subsampling=seed % 3))
    broken, _ = with_junk(scan, 5, seed)
    view = overview(layout, broken)
    whole = overview(layout, scan)
    # The blocks at the end stand exactly that far from their right places.
    shift = len(view.values) - len(whole.values)
    assert shift == view.surplus * layout.kinds
    assert view.step(len(whole.values) + shift - 50) == whole.step(len(whole.values) - 50)
    assert overview(layout, scan[:-300]).surplus < 0


def test_blocks_can_start_anywhere():
    layout, scan = opened(jpeg_photo())
    view, blocks = overview(layout, scan), Blocks(layout, scan)
    for index in range(1000, 1200):
        found = blocks.step(view.positions[index], index % layout.kinds)
        assert found == (view.positions[index + 1], view.step(index))
    assert blocks.step(8 * len(scan) + 1, 0) is None


def test_places_lead_back_to_the_stuffed_data():
    raw = b"\x01\xff\x00\x02\xff\xd0\x03\xff\x00\xff\x00\x04"
    clean = unstuffed(raw)
    assert clean.data == b"\x01\xff\x02\xff\xd0\x03\xff\xff\x04"
    assert [clean.place(i) for i in range(10)] == [0, 1, 3, 4, 5, 6, 7, 9, 11, 12]
    assert all(raw[clean.place(i)] == byte for i, byte in enumerate(clean.data))


@given(st.binary(max_size=2000), st.integers(0, 10**6))
def test_any_data_and_any_table_come_to_an_end(noise, seed):
    data = bytearray(jpeg(40, 30))
    start = segments(bytes(data))[1]
    rng = random.Random(seed)
    for _ in range(rng.randrange(4)):
        data[rng.randrange(20, start)] = rng.randrange(256)
    frame = read_frame(segments(bytes(data[:start]))[0])
    if frame and frame.readable and frame.width * frame.height < 10**6:
        view = overview(Layout(frame), noise)
        assert len(view.positions) == len(view.values) == len(view.sizes)
        assert view.bits_left <= 8 * len(noise)


def test_endless_data_is_cut_off():
    layout, _ = opened(jpeg_photo(64, 48))
    begin = time.monotonic()
    view = overview(layout, bytes(3_000_000))
    assert view.surplus > 0 and time.monotonic() - begin < 2


def test_table_with_too_many_codes_is_invalid():
    assert not Table(bytes([3]) + bytes(15), b"\x01\x02\x03").valid
    assert Table(bytes([0, 3]) + bytes(14), b"\x01\x02\x03").valid


@pytest.mark.parametrize("subsampling", [0, 1, 2])
def test_scan_is_checked_completely(subsampling):
    data = jpeg_photo(subsampling=subsampling)
    structure = analyze(FileType.JPEG, data)
    assert structure.checked and all(region.healthy for region in structure.regions)
    broken = junk_in_scan(data, 5)
    assert [r.label for r in analyze(FileType.JPEG, broken).regions if not r.healthy] == ["scan"]


def test_progressive_scan_is_not_called_checked():
    structure = analyze(FileType.JPEG, jpeg_photo(progressive=True))
    assert structure.complete and not structure.checked


def test_every_difference_between_two_blocks_can_be_read():
    """At the best quality, neighbours can differ by any number up to more than two thousand."""
    shades = [round(128 + d / 8) for d in range(-1016, 1016, 8)] * 2
    random.Random(4).shuffle(shades)
    row = b"".join(bytes([shade]) * 8 for shade in shades)
    image = Image.frombytes("L", (len(row), 8), row * 8)
    differences = set()
    for shift in range(8):
        # Single pixels make every mean possible.
        pixels = image.load()
        for block in range(len(shades)):
            pixels[8 * block, 0] = max(0, min(255, pixels[8 * block, 0] + shift))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=100, optimize=True)
        view = overview(*opened(buffer.getvalue()))
        assert view.healthy
        differences |= {abs(view.step(index)) for index in range(1, len(view.values))}
    assert 1000 in differences and max(differences) > 1500


def assert_same_view(one, other):
    assert one.values == other.values and one.positions == other.positions
    assert one.sizes == other.sizes and one.impossible == other.impossible
    assert one.bits_left == other.bits_left and one.starts == other.starts
    assert one.surpluses == other.surpluses and one.data == other.data


@pytest.mark.parametrize("options", [{}, {"restart_marker_rows": 1}, {"restart_marker_blocks": 7}])
@pytest.mark.parametrize("seed", range(12))
def test_a_view_can_be_changed_without_reading_everything_again(options, seed):
    data = jpeg_photo(subsampling=seed % 3, **options)
    found, start = segments(data)
    layout = Layout(read_frame(found))
    clean = unstuffed(data[start:-2], layout.frame.interval, layout.units)
    rng = random.Random(seed)
    scan, starts = clean.data, clean.starts
    for _ in range(3):  # junk to delete
        place = rng.randrange(len(scan))
        length = rng.randint(1, 20)
        scan = scan[:place] + rng.randbytes(length) + scan[place:]
        starts = tuple(s + length if s > place else s for s in starts)
    view = overview(layout, scan, starts)
    for _ in range(6):
        part = rng.randrange(len(view.starts))
        end = (*view.starts[1:], len(view.data))[part]
        if end - view.starts[part] < 60:
            continue
        place, length = rng.randrange(view.starts[part], end - 40), rng.randint(1, 30)
        if rng.random() < 0.7:
            piece, gone = b"", length
        else:
            piece, gone = rng.randbytes(length), 0
        new = view.data[:place] + piece + view.data[place + gone :]
        by = len(piece) - gone
        moved = tuple(s + by if s > place else s for s in view.starts)
        changed = view.changed(place, gone, piece)
        assert_same_view(changed, overview(layout, new, moved))
        view = changed
