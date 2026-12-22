import multiprocessing
import os
import time
from dataclasses import dataclass

import pytest

from needfix.search import Search, Step


@dataclass(frozen=True)
class Digits:
    """Find a number digit by digit. A wrong digit costs its distance to the right one."""

    wanted: str
    pause: float = 0.0

    def work(self, task: str) -> Step[str, str]:
        time.sleep(self.pause)
        if len(task) == len(self.wanted):
            return Step([task] if task == self.wanted else [], [])
        costs = {d: abs(int(d) - int(self.wanted[len(task)])) for d in "0123456789"}
        so_far = sum(abs(int(a) - int(b)) for a, b in zip(task, self.wanted, strict=False))
        return Step([], [(so_far + cost, task + d) for d, cost in costs.items()])


@pytest.mark.parametrize("jobs", [1, 3])
def test_finds_the_result(jobs):
    search = Search(Digits("4711"), [(0, "")], time.monotonic() + 30, jobs)
    assert next(iter(search)) == "4711"


def test_cheapest_task_comes_first():
    seen = []

    class Recorder:
        def work(self, task):
            seen.append(task)
            return Step([], [(1, "b"), (0.5, "a")] if task == "start" else [])

    assert list(Search(Recorder(), [(3, "late"), (0, "start")], time.monotonic() + 5, 1)) == []
    assert seen == ["start", "a", "b", "late"]


def test_best_task_has_the_highest_merit():
    class Words:
        def work(self, task):
            return Step([], [(1, "long word"), (5, "a"), (0, "word")] if task == "" else [])

    search = Search(Words(), [(0, "")], time.monotonic() + 5, 1, len)
    assert list(search) == [] and search.best == "long word"
    cheapest = Search(Words(), [(3, "")], time.monotonic() + 5)
    assert list(cheapest) == [] and cheapest.best == "word"


def test_equal_tasks_are_worked_on_once():
    seen = []

    class Loop:
        def work(self, task):
            seen.append(task)
            return Step([], [(0, 1), (0, 2), (0, 1)])

    list(Search(Loop(), [(0, 1)], time.monotonic() + 5))
    assert sorted(seen) == [1, 2]


def test_all_results_are_found_when_asked_for():
    class Even:
        def work(self, task):
            return Step([task] if task % 2 == 0 else [], [(task, task + 1)] if task < 6 else [])

    assert list(Search(Even(), [(0, 1)], time.monotonic() + 5, 1)) == [2, 4, 6]


# Starting other processes takes a while on a busy computer.
@pytest.mark.parametrize(("jobs", "seconds"), [(1, 1), (2, 10)])
def test_stops_at_the_deadline_and_keeps_the_best_task(jobs, seconds):
    start = time.monotonic()
    search = Search(Digits("9" * 900, pause=0.05), [(0, "")], start + seconds, jobs)
    assert list(search) == []
    assert time.monotonic() - start < seconds + 8
    assert search.best and set(search.best) == {"9"}


def test_no_process_is_left_behind():
    before = set(multiprocessing.active_children())
    search = iter(Search(Digits("77", pause=0.2), [(0, "")], time.monotonic() + 30, 3))
    assert next(search) == "77"
    search.close()
    deadline = time.monotonic() + 5
    while set(multiprocessing.active_children()) - before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert set(multiprocessing.active_children()) <= before


def test_error_in_a_worker_is_not_hidden():
    with pytest.raises(ValueError):
        list(Search(Digits("12x"), [(0, "")], time.monotonic() + 30, 2))


@dataclass(frozen=True)
class Fragile(Digits):
    """Every other process dies, as if there were not enough memory."""

    def work(self, task: str) -> Step[str, str]:
        if multiprocessing.parent_process() is not None:
            os._exit(1)
        return super().work(task)


def test_search_goes_on_alone_when_other_processes_die():
    search = Search(Fragile("402"), [(0, "")], time.monotonic() + 40, 2)
    assert next(iter(search)) == "402"


@pytest.mark.parametrize("jobs", [1, 2])
def test_can_be_stopped_before_the_deadline(jobs):
    start = time.monotonic()
    before = set(multiprocessing.active_children())
    stopped = lambda: time.monotonic() - start > 1  # noqa: E731
    search = Search(Digits("9" * 900, pause=0.05), [(0, "")], start + 60, jobs, stopped=stopped)
    assert list(search) == []
    assert time.monotonic() - start < 15
    assert set(multiprocessing.active_children()) <= before
