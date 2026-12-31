# Copyright 2026 Stephane Raynaud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Render several trips at the same time, one process per trip."""

from __future__ import annotations

import logging
import multiprocessing
import os
import queue
import signal
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

# each render takes about 1 GB of memory
MAX_AUTO_JOBS = 3


def job_count(requested: int) -> int:
    """How many trips to render at once: `requested`, else (0) from the processor."""
    return requested or min(MAX_AUTO_JOBS, max(1, (os.cpu_count() or 1) // 2))


def exit_with_parent() -> None:
    """Have this process stop as soon as the one that started it does, so that
    cancelling a run leaves no render behind."""
    def watch() -> None:
        multiprocessing.parent_process().join()
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


class _QueueHandler(logging.Handler):
    def __init__(self, events, trip: str):
        super().__init__()
        self.events, self.trip = events, trip

    def emit(self, record):
        self.events.put(("log", self.trip, (record.name, record.levelno, record.getMessage())))


def _render(events, level: int, name: str, args: tuple, options: dict) -> None:
    from .pipeline import render_trip

    exit_with_parent()
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is for the parent, which stops us
    logging.basicConfig(level=level, handlers=[_QueueHandler(events, name)], force=True)
    if level > logging.DEBUG:
        for library in ("matplotlib", "PIL"):
            logging.getLogger(library).setLevel(logging.WARNING)

    def progress(frame: int, total: int) -> None:
        if frame % max(1, total // 100) == 0 or frame == total - 1:
            events.put(("progress", name, (frame + 1) / total))

    try:
        output = render_trip(*args, name, progress=progress, **options)
        events.put(("done", name, output))
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - reported to the parent
        events.put(("error", name, str(exc) or type(exc).__name__))


def render_together(names: list[str], jobs: int, args: tuple, options: dict,
                    batch_progress: Callable[[int, int, float], None] | None = None) -> Iterator[Path | None]:
    """Call render_trip(*args, name, **options) for each name, `jobs` at a
    time, yielding the results as they come. After a failure no other trip is
    started: those under way are finished, then the error is raised.

    batch_progress, if given, is called as batch_progress(trips_done,
    number_of_trips, share_of_the_whole_work)."""
    context = multiprocessing.get_context("spawn")
    events = context.Queue()
    pending = list(names)
    running: dict[str, multiprocessing.process.BaseProcess] = {}
    shares = dict.fromkeys(names, 0.0)
    finished = 0
    failure = None

    def report() -> None:
        if batch_progress:
            batch_progress(finished, len(names), sum(shares.values()) / len(names))

    logger.info("rendering %d trips, %d at a time", len(names), jobs)
    report()
    try:
        while running or (pending and not failure):
            while pending and not failure and len(running) < jobs:
                name = pending.pop(0)
                running[name] = context.Process(
                    target=_render, args=(events, logger.getEffectiveLevel(), name, args, options), daemon=True)
                running[name].start()
            try:
                kind, name, value = events.get(timeout=0.2)
            except queue.Empty:
                for name, process in list(running.items()):
                    if process.exitcode not in (None, 0):
                        del running[name]
                        failure = failure or f"{name}: render process stopped (exit code {process.exitcode})"
                continue
            if kind == "log":
                source, level, text = value
                logging.getLogger(source).log(level, "%s: %s", name, text)
                continue
            if kind == "progress":
                shares[name] = value
                report()
                continue
            process = running.pop(name, None)
            if process:
                process.join()
            if kind == "error":
                failure = failure or f"{name}: {value}"
                logger.error("%s: %s", name, value)
            else:
                finished += 1
                shares[name] = 1.0
                report()
                yield value
    finally:
        for process in running.values():
            process.terminate()
            process.join()
    if failure:
        raise SystemExit(failure)
