import io
import os
import time

import pytest

from needfix.waiting import waiting


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_the_time_is_shown_and_removed_again():
    stream = Terminal()
    with waiting("a.png", stream, after=0.05, every=0.05):
        time.sleep(0.4)
    written = stream.getvalue()
    assert "a.png" in written and written.count("\r") >= 4 and "\n" not in written
    # Nothing of it stays on the line.
    line = ""
    for part in written.split("\r"):
        line = part + line[len(part) :]
    assert line.strip() == ""


def test_the_line_never_wraps(monkeypatch):
    size = os.terminal_size((45, 20))
    monkeypatch.setattr("shutil.get_terminal_size", lambda *_: size)
    stream = Terminal()
    with waiting("a" * 60 + ".png", stream, after=0, every=0.02):
        time.sleep(0.1)
    assert all(len(part) < 45 for part in stream.getvalue().split("\r"))
    assert "sn" in stream.getvalue()


def test_short_work_shows_nothing():
    stream = Terminal()
    with waiting("a.png", stream, after=5, every=0.05):
        pass
    assert stream.getvalue() == ""


def test_files_and_pipes_get_nothing():
    stream = io.StringIO()
    with waiting("a.png", stream, after=0, every=0.02):
        time.sleep(0.1)
    assert stream.getvalue() == ""


def test_the_line_is_removed_after_an_error_too():
    stream = Terminal()
    with pytest.raises(KeyboardInterrupt), waiting("a.png", stream, after=0, every=0.02):
        time.sleep(0.2)
        raise KeyboardInterrupt
    before = stream.getvalue()
    assert before.endswith("\r")
    time.sleep(0.1)
    assert stream.getvalue() == before  # the thread has ended


def test_a_terminal_that_is_gone_does_not_matter():
    class Gone(Terminal):
        def write(self, text):
            raise OSError("closed")

    with waiting("a.png", Gone(), after=0, every=0.02):
        time.sleep(0.1)
