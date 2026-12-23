import io
import random
import struct
import time
import tracemalloc
import zlib

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from images import KINDS, chunk, png, png_of_kind
from PIL import Image

from needfix.corrupt import CorruptionOptions, corrupt
from needfix.edits import Evidence, apply_edits
from needfix.errors import NeedFixError
from needfix.formats import analyze, png_repair
from needfix.formats import repair as repair_any
from needfix.formats.base import Outcome
from needfix.formats.png_repair import repair_with_puzzle, signature_edits, verify
from needfix.identify import FileType

SIG = b"\x89PNG\r\n\x1a\n"
JUNK = b"\x9d\x5a\x11\x7e\xc3"
ONE_IDAT = png(idat_size=10**9)


def repair(data, seconds=20):
    result = repair_any(FileType.PNG, data, time.monotonic() + seconds)
    assert result is not None
    assert apply_edits(data, result.edits) == result.data
    return result


def region(data, label):
    return next(r for r in analyze(FileType.PNG, data).regions if r.label == label)


def insert(data, *places):
    for offset, junk in sorted(places, reverse=True):
        data = data[:offset] + junk + data[offset:]
    return data


def pixels(data):
    with Image.open(io.BytesIO(data)) as image:
        return image.size, image.mode, image.tobytes()


def assert_exact(data, original):
    result = repair(data)
    assert result.data == original
    assert result.outcome is Outcome.VERIFIED and result.unsolved == ()
    assert result.checks_passed == result.checks_total > 0
    return result


@pytest.mark.parametrize(
    "head",
    [SIG, b"", SIG[2:], b"\0" + SIG[1:], SIG[:3] + JUNK + SIG[3:], bytes(8), b"junk" + SIG]
    + [bytes(3000), bytes(2000) + SIG],
)
def test_signature_is_restored(head):
    edits = signature_edits(head)
    assert apply_edits(head, edits) == SIG
    assert (edits == ()) == (head == SIG)


def test_healthy_file_needs_no_edit():
    for data in (png(), ONE_IDAT, *map(png_of_kind, KINDS)):
        assert assert_exact(data, data).edits == ()


@pytest.mark.parametrize("seed", range(36))
def test_one_piece_per_chunk_comes_back_exactly(seed):
    rng = random.Random(seed)
    original = png(seed=seed % 3)
    regions = [r for r in analyze(FileType.PNG, original).regions if r.label != "signature"]
    places = [
        (r.offset + rng.randrange(r.length), rng.randbytes(rng.randint(4, 20))) for r in regions
    ]
    damaged = insert(original, *places)
    options = CorruptionOptions(seed=seed, insertions=0, damage_header=True)
    assert_exact(corrupt(damaged, options).data, original)


@pytest.mark.parametrize("seed", range(10))
def test_two_pieces_in_one_large_idat(seed):
    damaged = corrupt(ONE_IDAT, CorruptionOptions(seed=seed, insertions=2, damage_header=True))
    assert_exact(damaged.data, ONE_IDAT)


def test_every_edit_is_certain_in_a_verified_file():
    result = repair(insert(png(), (500, JUNK), (3000, JUNK)))
    assert {e.evidence for e in result.edits} == {Evidence.CERTAIN}


def test_trailing_data_is_removed_and_reported():
    hidden = random.Random(1).randbytes(512)
    result = assert_exact(png() + hidden, png())
    (edit,) = result.edits
    assert (edit.reason, edit.offset, edit.length) == ("trailing", len(png()), 512)


@pytest.mark.parametrize("offset", [2, 5, 11])
def test_junk_in_the_name_of_ihdr(offset):
    assert_exact(insert(png(), (8 + offset, JUNK)), png())


def test_changed_name_of_ihdr():
    assert_exact(png().replace(b"IHDR", b"IHD\x01"), png())


def test_wrong_size_in_ihdr_is_found():
    for idat_size in (2048, 10**9):
        original = png(idat_size=idat_size)
        assert_exact(original[:16] + bytes(8) + original[24:], original)


def test_two_changed_bytes_in_ihdr_are_found():
    data = bytearray(png())
    data[19] ^= 0x41
    data[25] ^= 0x04
    assert_exact(bytes(data), png())


def test_overwritten_crc_of_ihdr_only_opens():
    result = repair(png()[:29] + b"\x01\x02\x03\x04" + png()[33:])
    assert result.data == png() and result.outcome is Outcome.OPENS


def test_missing_iend_is_added():
    assert_exact(png()[:-12], png())


def test_changed_name_of_iend():
    assert_exact(png()[:-8] + b"IE\0D" + png()[-4:], png())


def test_overwritten_crc_of_an_idat_is_rewritten():
    r = region(png(), "IDAT #2")
    end = r.offset + r.length
    assert_exact(png()[: end - 4] + b"\x01\x02\x03\x04" + png()[end:], png())


def test_solvable_text_chunk():
    original = png(extra=[(b"tEXt", b"Comment\0needfix" * 9)])
    r = region(original, "tEXt")
    assert_exact(insert(original, (r.offset + 40, JUNK), (r.offset + 90, JUNK)), original)


def test_unsolvable_text_chunk_is_left_out():
    original = png(extra=[(b"tEXt", b"Comment\0needfix" * 9)])
    r = region(original, "tEXt")
    result = repair(original[: r.offset + 40] + b"\x01\x02\x03" + original[r.offset + 43 :])
    assert result.outcome is Outcome.OPENS
    assert pixels(result.data) == pixels(original) and b"tEXt" not in result.data
    assert [e.evidence for e in result.edits] == [Evidence.PROBABLE]


def test_overwritten_pixels_are_partial():
    r = region(ONE_IDAT, "IDAT #1")
    middle = r.offset + r.length // 2
    result = repair(ONE_IDAT[:middle] + bytes(40) + ONE_IDAT[middle + 40 :], seconds=5)
    assert result.outcome is Outcome.PARTIAL
    assert [u.label for u in result.unsolved] == ["IDAT #1"]
    assert result.checks_passed < result.checks_total


def test_cut_file_is_partial():
    result = repair(ONE_IDAT[: len(ONE_IDAT) // 2], seconds=5)
    assert result.outcome is Outcome.PARTIAL and result.data.endswith(b"IEND\xaeB`\x82")


@pytest.mark.parametrize("data", [b"", b"IDAT", SIG, bytes(5000), b"hello world" * 50])
def test_hopeless_files_fail(data):
    assert repair(data, seconds=5).outcome is Outcome.FAILED


def test_huge_dimensions_are_refused_before_decoding():
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 6, 0, 0, 0))
    data = SIG + ihdr + chunk(b"IDAT", zlib.compress(bytes(10_000_000))) + chunk(b"IEND", b"")
    tracemalloc.start()
    with pytest.raises(NeedFixError, match="megapiksel"):
        repair(data)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 50_000_000


def test_right_checksums_but_wrong_picture_size_is_not_verified():
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", 160, 121, 8, 2, 0, 0, 0))
    data = SIG + ihdr + png()[33:]
    outcome, passed, total = verify(data)
    assert outcome is Outcome.PARTIAL and passed == total
    assert repair(data).outcome is Outcome.PARTIAL


def test_wrong_adler_is_not_verified():
    r = region(ONE_IDAT, "IDAT #1")
    content = bytearray(ONE_IDAT[r.offset + 8 : r.offset + r.length - 4])
    content[-1] ^= 1
    data = ONE_IDAT[: r.offset] + chunk(b"IDAT", bytes(content)) + chunk(b"IEND", b"")
    outcome, passed, total = verify(data)
    assert outcome is Outcome.PARTIAL and passed == total - 1


def test_order_of_chunks_matters():
    ihdr, rest = png()[8:33], png()[33:-12]
    assert verify(SIG + rest + ihdr + png()[-12:])[0] is not Outcome.VERIFIED


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("idat_size", [700, 10**9])
def test_other_kinds_of_pictures(kind, idat_size):
    original = png_of_kind(kind, idat_size=idat_size)
    pixels(original)  # the generator makes valid files
    r = region(original, "IDAT #1")
    places = [(r.offset + 150, JUNK), (20, JUNK), (r.offset + 400, b"\x01\x02")]
    assert_exact(insert(original, *places), original)


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.data())
def test_never_claims_a_wrong_result(data):
    original = png(width=40, height=30, idat_size=data.draw(st.sampled_from([300, 10**9])))
    damaged = bytearray(original)
    for _ in range(data.draw(st.integers(1, 5))):
        at = data.draw(st.integers(0, len(damaged)))
        junk = data.draw(st.binary(min_size=1, max_size=12))
        kind = data.draw(st.sampled_from(["insert", "overwrite", "cut"]))
        length = 0 if kind == "insert" else len(junk)
        damaged[at : at + length] = b"" if kind == "cut" else junk
    result = repair(bytes(damaged), seconds=3)
    if result.outcome is Outcome.VERIFIED:
        assert pixels(result.data) == pixels(original)


def test_input_is_not_kept_when_nothing_can_be_done():
    assert repair_any(FileType.JPEG, b"\xff\xd8\xff", time.monotonic() + 1) is None


@pytest.mark.parametrize("label", ["IDAT #4", "IEND"])
def test_split_name_behind_a_damaged_chunk(label):
    original = png()
    regions = analyze(FileType.PNG, original).regions
    index = next(i for i, r in enumerate(regions) if r.label == label)
    before, split = regions[index - 1], regions[index]
    assert_exact(insert(original, (before.offset + 60, JUNK), (split.offset + 6, JUNK)), original)


@pytest.mark.parametrize("seed", [1, 2])
def test_three_pieces_in_one_idat(seed):
    damaged = corrupt(ONE_IDAT, CorruptionOptions(seed=seed, insertions=3, damage_header=True))
    assert_exact(damaged.data, ONE_IDAT)


def test_time_limit_gives_a_part_of_the_picture():
    # The end is overwritten, so no search can succeed, but the junk in front can be found.
    damaged = bytearray(corrupt(ONE_IDAT, CorruptionOptions(seed=1, insertions=3)).data)
    damaged[-90:-50] = bytes(40)
    start = time.monotonic()
    result = repair(bytes(damaged), seconds=8)
    assert time.monotonic() - start < 14
    assert result.outcome is Outcome.PARTIAL
    assert [region.label for region in result.unsolved] == ["IDAT #1"]
    junk = [edit for edit in result.edits if edit.reason == "junk"]
    assert junk and {edit.evidence for edit in junk} == {Evidence.PROBABLE}


def test_many_pieces_behind_other_chunks():
    original = png(idat_size=9000)
    regions = [r for r in analyze(FileType.PNG, original).regions if r.label.startswith("IDAT")]
    second = regions[1]
    places = [(second.offset + at, random.Random(at).randbytes(9)) for at in (900, 4000, 7000)]
    assert_exact(insert(original, *places, (regions[0].offset + 70, JUNK)), original)


def test_picture_data_after_iend_or_twice_is_not_in_order():
    """Everything else about these files is right, so only the order can tell."""
    text = chunk(b"tEXt", b"a\0b")
    one = ONE_IDAT[:-12]
    r = region(ONE_IDAT, "IDAT #1")
    content = ONE_IDAT[r.offset + 8 : r.offset + r.length - 4]
    split = chunk(b"IDAT", content[:500]) + text + chunk(b"IDAT", content[500:])
    assert verify(one + text + ONE_IDAT[-12:])[0] is Outcome.VERIFIED
    assert verify(ONE_IDAT[: r.offset] + split + ONE_IDAT[-12:])[0] is not Outcome.VERIFIED


def test_a_picture_pillow_cannot_open_is_not_verified(monkeypatch):
    def refuse(*_, **__):
        raise OSError("broken")

    assert verify(png())[0] is Outcome.VERIFIED
    monkeypatch.setattr("needfix.formats.png_repair.Image.open", refuse)
    assert verify(png())[0] is Outcome.PARTIAL


@pytest.mark.parametrize("kind", ["many-empty-chunks", "bomb", "fake-headers", "split-names"])
def test_hostile_files_respect_the_time_limit(kind):
    ihdr = png()[:33]
    if kind == "many-empty-chunks":
        data = ihdr + chunk(b"IDAT", b"") * 60_000 + png()[33:]
    elif kind == "bomb":
        packer = zlib.compressobj(9)
        packed = b"".join(packer.compress(bytes(10**7)) for _ in range(300)) + packer.flush()
        data = ihdr[:16] + bytes(17) + chunk(b"IDAT", packed) + chunk(b"IEND", b"")
    elif kind == "fake-headers":
        data = ihdr + b"\0\x0f\0\0IDAT" * 150_000 + png()[33:]
    else:
        data = ihdr + b"\0\0\0\x01I.END" * 120_000 + png()[33:]
    start = time.monotonic()
    repair(data, seconds=3)
    assert time.monotonic() - start < 9


@pytest.mark.parametrize("missing", [1, 2, 5])
def test_iend_that_lost_some_bytes(missing):
    original = png(width=40, height=30)
    for start in range(len(original) - 12, len(original) - missing + 1):
        result = repair(original[:start] + original[start + missing :], seconds=5)
        assert result.data == original
        assert result.outcome is Outcome.VERIFIED


def test_a_chunk_with_an_overwritten_name_is_not_taken_for_junk():
    """Its length still fits, so something real is lost even if the picture is complete."""
    original = png(width=40, height=30)
    lost = bytearray(chunk(b"tEXt", b"Comment\0hello"))
    lost[4:12] = b"\xdf\x5d\x95\x50\x8e\x79\x01\x02"
    result = repair(original[:33] + bytes(lost) + original[33:], seconds=5)
    assert pixels(result.data) == pixels(original)
    assert result.outcome is not Outcome.VERIFIED


@pytest.mark.parametrize("junk", [bytes(12), bytes(20), b"\xff" * 12])
def test_junk_of_one_byte_between_chunks_is_no_chunk(junk):
    original = png()
    for r in analyze(FileType.PNG, original).regions[2:4]:
        assert_exact(insert(original, (r.offset, junk)), original)


def test_a_large_chunk_does_not_break_the_time_limit():
    """The CRC calculations cannot be interrupted, so they must not start without a chance."""
    rng = random.Random(4)
    body = zlib.compress(rng.randbytes(2_000_000), 0)
    size = (4000).to_bytes(4) + (600).to_bytes(4) + b"\x08\x00\x00\x00\x00"
    start = SIG + chunk(b"IHDR", size)
    right = start + chunk(b"IDAT", body) + chunk(b"IEND", b"")
    before = time.process_time()  # does not depend on what else the computer does
    repair(insert(right, (900_000, JUNK), (1_500_000, JUNK * 11)), seconds=1)
    assert time.process_time() - before < 5


def test_searches_that_are_not_needed_any_more_are_closed(monkeypatch):
    """An open search keeps its processes. The repair must not leave that to chance."""
    states = []
    places = (9000, 15000, 22000, 30000)

    class Generous:
        """Finds the solution at once and could go on."""

        best = None

        def __iter__(self):
            states.append("open")
            try:
                size = len(JUNK)
                yield tuple((offset - 41 + size * i, size) for i, offset in enumerate(places))
                yield ()
            finally:
                states[states.index("open")] = "closed"

    monkeypatch.setattr(
        "needfix.formats.png_many.ManyPieces.search", lambda self, *args: Generous()
    )
    kept = []
    monkeypatch.setattr(
        "needfix.formats.png_repair._units",
        lambda parts, make=png_repair._units: kept.append(make(parts)) or kept[-1],
    )
    assert_exact(insert(ONE_IDAT, *((offset, JUNK) for offset in places)), ONE_IDAT)
    assert kept and states and set(states) == {"closed"}


def test_a_stopped_repair_ends_early():
    data = insert(ONE_IDAT, *((offset, JUNK) for offset in range(9000, 45000, 4000)))
    start = time.monotonic()
    result, _ = repair_with_puzzle(data, start + 60, stopped=lambda: time.monotonic() - start > 1)
    assert time.monotonic() - start < 12 and result.outcome is not Outcome.VERIFIED
