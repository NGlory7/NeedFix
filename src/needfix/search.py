"""Best-first search with a time limit, on one or several processes.

It knows nothing about file formats. A problem turns one task into results and
further tasks, and the tasks with the lowest cost are worked on first.
"""

import heapq
import itertools
import math
import multiprocessing
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from typing import Any, Protocol

from needfix.workers import CONTEXT, MAX_JOBS, ignore_interrupts

_LONGEST_WAIT = 3600.0  # the system cannot wait for any number of seconds


@dataclass(frozen=True, slots=True)
class Step[T, R]:
    """What the work on one task gave."""

    results: list[R]
    tasks: list[tuple[float, T]]
    """Further tasks, each with its cost."""


class Problem[T, R](Protocol):
    """With several processes, the problem and its tasks are sent to other processes."""

    def work(self, task: T) -> Step[T, R]: ...


_problem: Problem[Any, Any] | None = None


def _start_worker(problem: Problem[Any, Any]) -> None:
    global _problem
    _problem = problem
    ignore_interrupts()


def _work(task: object) -> Step[Any, Any]:
    assert _problem is not None
    return _problem.work(task)


def never() -> bool:
    return False


@dataclass(slots=True)
class Search[T, R]:
    """Iterate over it to get the results as they are found.

    Equal tasks are worked on only once, so tasks must be hashable.
    """

    problem: Problem[T, R]
    first: Iterable[tuple[float, T]]
    deadline: float
    jobs: int = 1
    merit: Callable[[T], float] | None = None
    """What makes a task good if there is no result. Without it, a low cost does."""
    stopped: Callable[[], bool] = never
    """Asked again and again whether to end before the deadline."""
    best: T | None = field(default=None, init=False)
    """The latest task with the highest merit."""

    def __iter__(self) -> Iterator[R]:
        queue: list[tuple[float, int, T]] = []
        numbers = itertools.count()

        known: set[T] = set()
        highest = -math.inf

        def add(tasks: Iterable[tuple[float, T]]) -> None:
            nonlocal highest
            for cost, task in tasks:
                if task in known:
                    continue
                known.add(task)
                heapq.heappush(queue, (cost, next(numbers), task))
                merit = self.merit(task) if self.merit else -cost
                if merit >= highest:
                    highest, self.best = merit, task

        add(self.first)
        if self.jobs > 1:
            running: dict[Future[Step[T, R]], tuple[float, int, T]] = {}
            try:
                yield from self._with_others(queue, running, add)
            except BrokenProcessPool:  # perhaps too little memory, so go on alone
                for entry in running.values():
                    heapq.heappush(queue, entry)
        while queue and time.monotonic() < self.deadline and not self.stopped():
            step = self.problem.work(heapq.heappop(queue)[2])
            add(step.tasks)
            yield from step.results

    def _with_others(
        self,
        queue: list[tuple[float, int, T]],
        running: dict[Future[Step[T, R]], tuple[float, int, T]],
        add: Callable[[Iterable[tuple[float, T]]], None],
    ) -> Iterator[R]:
        """Let other processes work until the queue is empty or the time is up."""
        others = set(multiprocessing.active_children())
        jobs = min(self.jobs, MAX_JOBS)
        pool = ProcessPoolExecutor(jobs, CONTEXT, _start_worker, (self.problem,))
        try:
            while (left := self.deadline - time.monotonic()) > 0 and (queue or running):
                if self.stopped():
                    return
                while queue and len(running) < jobs and not self.stopped():
                    entry = heapq.heappop(queue)
                    try:
                        running[pool.submit(_work, entry[2])] = entry
                    except BrokenProcessPool:
                        heapq.heappush(queue, entry)
                        raise
                done, _ = wait(running, min(left, _LONGEST_WAIT), FIRST_COMPLETED)
                steps = []
                for future in done:
                    steps.append(future.result())
                    del running[future]
                for step in steps:
                    add(step.tasks)
                for step in steps:
                    yield from step.results
        finally:
            # The other tasks are of no use any more, so do not wait for them.
            workers = set(multiprocessing.active_children()) - others
            pool.shutdown(wait=False, cancel_futures=True)
            for worker in workers:
                worker.terminate()
            for worker in workers:
                worker.join()
