"""Processes that share long calculations."""

import multiprocessing
import os
import signal
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor

DEFAULT_JOBS = min(8, os.cpu_count() or 1)
MAX_JOBS = 61
"""Windows cannot wait for more processes at once."""
CONTEXT = multiprocessing.get_context("spawn")
"""Start fresh processes on every system. Copies of a running one can break on Linux."""


def ignore_interrupts() -> None:
    """Ctrl+C reaches every process; only the main one shall react."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def run_all[T, R](function: Callable[[T], R], items: Iterable[T], jobs: int) -> Iterator[R]:
    """Apply a function of a module to every item, in order, with several processes."""
    if jobs == 1:
        yield from map(function, items)
        return
    jobs = min(jobs, MAX_JOBS)
    pool = ProcessPoolExecutor(jobs, mp_context=CONTEXT, initializer=ignore_interrupts)
    try:
        yield from pool.map(function, items)
    finally:
        pool.shutdown(cancel_futures=True)
