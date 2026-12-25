"""Processes that share long calculations."""

import ctypes
import multiprocessing
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from types import FrameType
from typing import Any, Self

DEFAULT_JOBS = min(8, os.cpu_count() or 1)
MAX_JOBS = 61
"""Windows cannot wait for more processes at once."""
CONTEXT = multiprocessing.get_context("spawn")
"""Start fresh processes on every system. Copies of a running one can break on Linux."""
_CHECK_INTERVAL = 0.2
_PATIENCE = 2.0
"""Seconds. The thread of a pool usually ends in some hundredths of one."""

type Check = Callable[[], None]
"""Long calculations call it again and again. It ends them with an exception."""


def go_on() -> None:
    """The check of a calculation that nobody wants to end."""


def ignore_interrupts() -> None:
    """Ctrl+C reaches every process; only the main one shall react."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


@contextmanager
def uninterrupted() -> Iterator[None]:
    """Ctrl+C waits until this is over, which must not take long.

    A process that is only half started when this program ends would print an error."""
    before = signal.getsignal(signal.SIGINT)
    if threading.current_thread() is not threading.main_thread() or not callable(before):
        yield
        return
    waiting: list[tuple[int, FrameType | None]] = []
    signal.signal(signal.SIGINT, lambda number, frame: waiting.append((number, frame)))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)
    if waiting:
        before(*waiting[0])


def end_pool(pool: ProcessPoolExecutor) -> None:
    """End the processes of a pool at once, whatever they are doing.

    Only the thread of the pool waits for them. If two threads wait for one process, Python can
    take it for running for ever.
    """
    with uninterrupted():  # half ended, it would keep this program from ending
        processes: dict[int, multiprocessing.Process] = getattr(pool, "_processes", None) or {}
        thread: threading.Thread | None = getattr(pool, "_executor_manager_thread", None)
        results: Any = getattr(pool, "_result_queue", None)
        for process in list(processes.values()):
            process.terminate()
        # One of them may have been sending a result. As long as somebody could send something,
        # the thread waits for the rest of it for ever. That includes this process.
        if results is not None:
            results._writer.close()
        pool.shutdown(wait=False, cancel_futures=True)
        if thread is None:
            return
        thread.join(_PATIENCE)
        while thread.is_alive():
            # A process that was still starting had not taken over its end of the pipe. On
            # Windows this one keeps it then, and nobody knows its number.
            _stop_reading(results._reader)
            thread.join(_PATIENCE)


def _stop_reading(connection: Any) -> None:
    """Let another thread give up that waits for something from this connection."""
    if sys.platform == "win32":
        cancel = ctypes.WinDLL("kernel32").CancelIoEx
        cancel.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        cancel(connection.fileno(), None)


def run_all[T, R](function: Callable[[T], R], items: Iterable[T], jobs: int) -> Iterator[R]:
    """Apply a function of a module to every item, in order, with several processes."""
    if jobs == 1:
        yield from map(function, items)
        return
    jobs = min(jobs, MAX_JOBS)
    pool = ProcessPoolExecutor(jobs, mp_context=CONTEXT, initializer=ignore_interrupts)
    try:
        with uninterrupted():
            results = pool.map(function, items)
        yield from results
    finally:
        pool.shutdown(cancel_futures=True)


_work: Callable[[Any, Any], Any]
_shared: Any


def _start(work: Callable[[Any, Any], Any], shared: object) -> None:
    global _work, _shared
    _work, _shared = work, shared
    ignore_interrupts()


def _do(task: object) -> Any:
    return _work(_shared, task)


class Team[S, T, R]:
    """Processes that all know the same thing and wait for tasks that need it.

    `work` is a function of a module. With one job everything happens in this process.
    """

    def __init__(self, work: Callable[[S, T], R], shared: S, jobs: int) -> None:
        self._work = work
        self._shared = shared
        self._pool: ProcessPoolExecutor | None = None
        if jobs > 1:
            self._pool = ProcessPoolExecutor(min(jobs, MAX_JOBS), CONTEXT, _start, (work, shared))
            self._keep_quiet_in_the_end(self._pool)

    def _keep_quiet_in_the_end(self, pool: ProcessPoolExecutor) -> None:
        """A task that is still being sent when the processes end is no news for anybody."""
        queue: Any = getattr(pool, "_call_queue", None)
        report = getattr(queue, "_on_queue_feeder_error", None)
        if report:
            queue._on_queue_feeder_error = lambda error, task: self._pool and report(error, task)

    def map(self, tasks: Sequence[T], check: Check) -> Iterator[tuple[int, R]]:
        """The number and the result of every task, in any order.

        `check` is called again and again. It ends the work with an exception.
        """
        left = dict(enumerate(tasks))
        if self._pool is not None:
            try:
                for number, result in self._with_others(self._pool, tasks, check):
                    del left[number]
                    yield number, result
                return
            except BrokenProcessPool:  # perhaps too little memory, so go on alone
                self.close()
        for number, task in left.items():
            check()
            yield number, self._work(self._shared, task)

    @staticmethod
    def _with_others(
        pool: ProcessPoolExecutor, tasks: Sequence[T], check: Check
    ) -> Iterator[tuple[int, R]]:
        numbers: dict[Future[R], int] = {}
        try:
            for number, task in enumerate(tasks):
                check()
                with uninterrupted():  # the first one starts the processes
                    numbers[pool.submit(_do, task)] = number
            while numbers:
                done, _ = wait(numbers, _CHECK_INTERVAL, FIRST_COMPLETED)
                check()
                for future in done:
                    number = numbers.pop(future)
                    yield number, future.result()
        finally:
            for future in numbers:
                future.cancel()

    def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            end_pool(pool)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
