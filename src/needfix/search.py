"""Best-first search with a time limit, on one or several processes.

It knows nothing about file formats. A problem turns one task into results and
further tasks, and the tasks with the lowest cost are worked on first.
"""

import heapq
import itertools
import multiprocessing
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Protocol

from needfix.workers import ignore_interrupts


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


@dataclass(slots=True)
class Search[T, R]:
    """Iterate over it to get the results as they are found.

    Equal tasks are worked on only once, so tasks must be hashable.
    """

    problem: Problem[T, R]
    first: Iterable[tuple[float, T]]
    deadline: float
    jobs: int = 1
    best: T | None = None
    """The task with the lowest cost of all, useful when there is no result."""
    _best_cost: float = field(default=float("inf"), init=False)

    def __iter__(self) -> Iterator[R]:
        queue: list[tuple[float, int, T]] = []
        numbers = itertools.count()

        known: set[T] = set()

        def add(tasks: Iterable[tuple[float, T]]) -> None:
            for cost, task in tasks:
                if task in known:
                    continue
                known.add(task)
                heapq.heappush(queue, (cost, next(numbers), task))
                if cost <= self._best_cost:
                    self._best_cost, self.best = cost, task

        add(self.first)
        if self.jobs == 1:
            while queue and time.monotonic() < self.deadline:
                step = self.problem.work(heapq.heappop(queue)[2])
                add(step.tasks)
                yield from step.results
            return

        others = set(multiprocessing.active_children())
        pool = ProcessPoolExecutor(self.jobs, initializer=_start_worker, initargs=(self.problem,))
        running: set[Future[Step[T, R]]] = set()
        try:
            while (left := self.deadline - time.monotonic()) > 0 and (queue or running):
                while queue and len(running) < self.jobs:
                    running.add(pool.submit(_work, heapq.heappop(queue)[2]))
                done, running = wait(running, left, FIRST_COMPLETED)
                steps = [future.result() for future in done]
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
