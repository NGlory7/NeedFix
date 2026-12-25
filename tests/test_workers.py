import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor

import pytest

from needfix.workers import Team


class StopHereError(Exception):
    pass


def times(factor, number):
    return factor * number


def die_in_a_process(factor, number):
    if number == 3 and multiprocessing.parent_process():
        os._exit(1)
    return factor * number


def sleep(_, seconds):
    time.sleep(seconds)


def go_on():
    pass


def stop():
    raise StopHereError


@pytest.mark.parametrize("jobs", [1, 3])
def test_every_task_is_done_once(jobs):
    with Team(times, 10, jobs) as team:
        for _ in range(2):  # the processes stay for more work
            assert sorted(team.map(range(20), go_on)) == [(n, 10 * n) for n in range(20)]
        assert list(team.map([], go_on)) == []


def test_work_goes_on_without_dead_processes():
    with Team(die_in_a_process, 10, 2) as team:
        assert sorted(team.map(range(20), go_on)) == [(n, 10 * n) for n in range(20)]


@pytest.mark.parametrize("jobs", [1, 2])
def test_the_caller_can_stop_it(jobs):
    begin = time.monotonic()
    with Team(sleep, None, jobs) as team, pytest.raises(StopHereError):
        list(team.map([0.1, 30, 30], stop))
    assert time.monotonic() - begin < 10


def test_lost_tasks_are_reported_only_before_the_end(capfd):
    """If the processes end while a task is being sent, Python tells about it like this."""
    team = Team(times, 10, 2)
    queue = team._pool._call_queue

    def lose_a_task():
        try:
            raise OSError("handle is closed")
        except OSError as error:
            queue._on_queue_feeder_error(error, b"task")

    lose_a_task()
    assert "handle is closed" in capfd.readouterr().err
    team.close()
    lose_a_task()
    assert capfd.readouterr().err == ""


def _large(_, size):
    return bytes(size)


def test_closing_while_results_are_sent():
    """The pool must not wait for the rest of a result whose sender was ended."""
    for number in range(12):
        team = Team(_large, None, 2)
        next(team.map([20_000_000] * 4, go_on))
        time.sleep(number / 400)
        closing = threading.Thread(target=team.close, daemon=True)
        closing.start()
        closing.join(20)
        assert not closing.is_alive()


def test_an_interrupt_waits_until_the_processes_are_started(monkeypatch):
    """One that is only half started would print an error when this program ends."""
    submit, started = ProcessPoolExecutor.submit, []

    def interrupted(pool, *args):
        signal.raise_signal(signal.SIGINT)  # as if somebody pressed Ctrl+C right now
        future = submit(pool, *args)
        started.append(len(pool._processes))
        return future

    monkeypatch.setattr(ProcessPoolExecutor, "submit", interrupted)
    before = signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt), Team(times, 2, 2) as team:
        list(team.map([1, 2, 3], go_on))
    assert len(started) == 1 and started[0] and signal.getsignal(signal.SIGINT) is before
    assert not multiprocessing.active_children()


def test_other_threads_start_processes_as_well():
    """They cannot change what happens on an interrupt."""
    found = []

    def work():
        with Team(times, 2, 2) as team:
            found.extend(sorted(result for _, result in team.map([1, 2, 3], go_on)))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(60)
    assert found == [2, 4, 6]


_CLOSED_EARLY = """
import os, sys, time
from needfix import workers
from needfix.workers import Team

class Enough(Exception):
    pass

def work(_, size):
    return bytes(size)

def check():
    if got and time.monotonic() > got[0] + 0.5:
        raise Enough

if __name__ == "__mp_main__":  # in the other processes, before they have taken over anything
    try:
        os.close(os.open(sys.argv[1], os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        time.sleep(3)  # the second process is still starting when the first one works

got = []
make = workers.ProcessPoolExecutor

def slowly(*args, **options):
    # Between seeing a result and reading it, there usually are only microseconds.
    pool = make(*args, **options)
    reader = pool._result_queue._reader
    read = reader.recv
    reader.recv = lambda: (time.sleep(0.3), read())[1]
    return pool

if __name__ == "__main__":
    workers.ProcessPoolExecutor = slowly
    try:
        with Team(work, None, 2) as team:
            for _ in team.map([3_000_000] * 300, check):
                got.append(time.monotonic())
    except Enough:
        print("closed", flush=True)
"""


@pytest.mark.parametrize("attempt", range(4))
def test_a_team_ends_while_one_starts_and_another_one_sends(attempt, tmp_path):
    """The one that starts has not taken over its end of the pipe yet. This program keeps it
    open, and would wait for the rest of the result for ever."""
    script = tmp_path / "closed_early.py"
    script.write_text(_CLOSED_EARLY, "utf-8")
    command = [sys.executable, str(script), str(tmp_path / "first")]
    done = subprocess.run(command, capture_output=True, timeout=20, check=False)
    assert (done.returncode, done.stdout.split(), done.stderr) == (0, [b"closed"], b"")
