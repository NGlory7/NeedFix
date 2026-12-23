import pytest

from needfix.errors import NeedFixError
from needfix.files import read_input, write_output


def missing_file(folder):
    return folder / "yok"


def directory(folder):
    return folder


def empty_file(folder):
    path = folder / "empty"
    path.write_bytes(b"")
    return path


def test_reads_path_with_spaces_and_turkish_letters(tmp_path):
    path = tmp_path / "bozuk dosya çğışöü"
    path.write_bytes(b"\x89PNG")
    assert read_input(path) == b"\x89PNG"


@pytest.mark.parametrize("make", [missing_file, directory, empty_file])
def test_unreadable_input_is_a_user_error(tmp_path, make):
    with pytest.raises(NeedFixError):
        read_input(make(tmp_path))


def test_rejects_input_over_limit(tmp_path):
    path = tmp_path / "big"
    path.write_bytes(b"x" * 11)
    with pytest.raises(NeedFixError):
        read_input(path, max_bytes=10)


def test_accepts_input_at_limit(tmp_path):
    path = tmp_path / "big"
    path.write_bytes(b"x" * 10)
    assert read_input(path, max_bytes=10) == b"x" * 10


def test_never_overwrites_source_even_with_force(tmp_path):
    source = tmp_path / "in"
    source.write_bytes(b"original")
    with pytest.raises(NeedFixError):
        write_output(source, b"new", source=source, force=True)
    assert source.read_bytes() == b"original"


def test_existing_output_needs_force(tmp_path):
    source, out = tmp_path / "in", tmp_path / "out"
    source.write_bytes(b"s")
    out.write_bytes(b"old")
    with pytest.raises(NeedFixError):
        write_output(out, b"new", source=source)
    assert out.read_bytes() == b"old"
    write_output(out, b"new", source=source, force=True)
    assert out.read_bytes() == b"new"


def test_missing_output_folder_is_a_user_error_and_leaves_nothing(tmp_path):
    source = tmp_path / "in"
    source.write_bytes(b"s")
    with pytest.raises(NeedFixError):
        write_output(tmp_path / "yok" / "out", b"new", source=source)
    assert [p.name for p in tmp_path.iterdir()] == ["in"]


def test_output_that_is_a_folder_is_a_user_error_and_leaves_nothing(tmp_path):
    source, out = tmp_path / "in", tmp_path / "out"
    source.write_bytes(b"s")
    out.mkdir()
    with pytest.raises(NeedFixError):
        write_output(out, b"new", source=source, force=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in", "out"]


def test_interrupted_write_leaves_nothing(tmp_path, monkeypatch):
    def interrupt(*_):
        raise KeyboardInterrupt

    source = tmp_path / "in"
    source.write_bytes(b"s")
    monkeypatch.setattr("needfix.files.os.replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        write_output(tmp_path / "out", b"new", source=source)
    assert [p.name for p in tmp_path.iterdir()] == ["in"]
