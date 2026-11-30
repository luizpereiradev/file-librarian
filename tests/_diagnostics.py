"""What a test process leaves behind when it dies (#148): on only when
``FLIB_TEST_DIAGNOSTICS`` names a folder (CI sets it; uploaded when a job fails).

In that folder, per process (``<worker>-<pid>``, ``main`` without workers):

- ``.faulthandler``: the Python stack of every thread on a fatal error (SIGSEGV,
  SIGBUS, SIGABRT, SIGFPE, SIGILL), on a signal whose default ends the process
  silently (SIGTERM, SIGHUP, SIGALRM...: the stack is written, then the signal
  ends the process as it would have), and for a test still running after
  ``HANG_SECONDS``.
- ``.tests``: one line as each test starts and ends, with the process's open
  files, threads and peak memory, so the last lines say what ran before a death.
- ``.notes``: what a test recorded with ``note`` about a failure it could only
  explain from outside (who held a disk image that would not detach, #162).

``browser/`` holds, for each wait of the real-browser test that gave up
(``tests/_cdp.py``), its report and the page's markup and picture at that moment.

The controller writes ``controller.log``: each worker that went down, with its
exit status (negative: the signal that ended it).
"""

from __future__ import annotations

import faulthandler
import os
import resource
import signal
import sys
import threading
import time
from pathlib import Path
from typing import IO, Any

import pytest

ENV = "FLIB_TEST_DIAGNOSTICS"
HANG_SECONDS = 120.0
SILENT_SIGNALS = tuple(
    getattr(signal, name)
    for name in (
        "SIGTERM",
        "SIGHUP",
        "SIGALRM",
        "SIGUSR1",
        "SIGUSR2",
        "SIGXCPU",
        "SIGXFSZ",
        "SIGVTALRM",
        "SIGPROF",
    )
    if hasattr(signal, name)
)
"""Signals whose default action ends the process without a word."""

_state: dict[str, Any] = {}


def _folder() -> Path | None:
    value = os.environ.get(ENV)
    return Path(value) if value else None


def stacks_file() -> IO[str]:
    """Where a guard that dumps every thread's stack should write: this process's
    ``.faulthandler`` file when diagnostics are on, else stderr. An xdist worker's
    stderr goes nowhere, so a guard that exits the process after dumping there
    looks like a crash with no cause (#148)."""
    faults: IO[str] | None = _state.get("faults")
    return faults if faults is not None else sys.stderr


def configure(config: pytest.Config) -> None:
    folder = _folder()
    if folder is None:
        return
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{os.environ.get('PYTEST_XDIST_WORKER', 'main')}-{os.getpid()}"
    _state["notes"] = folder / f"{name}.notes"
    faults: IO[str] = (folder / f"{name}.faulthandler").open("w", encoding="utf-8")
    _state["faults"] = faults
    _state["log"] = os.open(folder / f"{name}.tests", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    procs = resource.getrlimit(resource.RLIMIT_NPROC)
    _write(
        f"python {sys.version.split()[0]} {sys.executable} pid={os.getpid()} "
        f"ppid={os.getppid()} nofile={soft}/{hard} nproc={procs[0]}/{procs[1]} "
        f"gil={getattr(sys, '_is_gil_enabled', lambda: True)()}"
    )
    # The controller of a run with workers only hears of their tests.
    _state["tests"] = hasattr(config, "workerinput") or config.getoption("dist", "no") == "no"
    _arm()


def _arm() -> None:
    """(Re)install the handlers: a test that set a handler of its own and put back
    "the default" (Python's view of it) left the plain default in place."""
    faults = _state.get("faults")
    if faults is None:
        return
    faulthandler.enable(file=faults, all_threads=True)
    for signum in SILENT_SIGNALS:
        if signal.getsignal(signum) is signal.SIG_DFL:
            faulthandler.unregister(signum)
            faulthandler.register(signum, file=faults, all_threads=True, chain=True)


def _write(line: str) -> None:
    fd = _state.get("log")
    if fd is not None:
        os.write(fd, f"{time.strftime('%H:%M:%S')} {line}\n".encode())


def note(title: str, text: str) -> Path | None:
    """Keep ``text`` in this process's ``.notes`` file, under ``title``, when
    diagnostics are on; returns that file (``None`` when they are off)."""
    path: Path | None = _state.get("notes")
    if path is None:
        return None
    with path.open("a", encoding="utf-8") as notes:
        notes.write(f"=== {time.strftime('%H:%M:%S')} {title}\n{text.rstrip()}\n\n")
    return path


def save(name: str, data: bytes) -> Path | None:
    """Keep ``data`` as ``name`` (a path inside the diagnostics folder) when
    diagnostics are on; returns where (``None`` when they are off)."""
    folder = _folder()
    if folder is None:
        return None
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _open_files() -> int:
    try:
        return sum(1 for _ in Path("/dev/fd").iterdir())
    except OSError:
        return -1


def pytest_runtest_logstart(nodeid: str, location: tuple[str, int | None, str]) -> None:
    if not _state.get("tests"):
        return
    _arm()
    faulthandler.dump_traceback_later(HANG_SECONDS, file=_state["faults"])
    _write(
        f"start {nodeid} fds={_open_files()} threads={threading.active_count()} "
        f"maxrss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}"
    )


def pytest_runtest_logfinish(nodeid: str, location: tuple[str, int | None, str]) -> None:
    if not _state.get("tests"):
        return
    faulthandler.cancel_dump_traceback_later()
    _write(f"end {nodeid} fds={_open_files()} threads={threading.active_count()}")


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: object | None) -> None:
    """Controller side (pytest-xdist): how a worker ended."""
    folder = _folder()
    if folder is None or not error:
        return
    status: object = "unknown"
    popen = getattr(getattr(node.gateway, "_io", None), "popen", None)
    if popen is not None:
        alive = popen.poll() is None
        try:
            status = popen.wait(timeout=10)
        except Exception as exc:  # only reported
            status = f"still running after 10 s ({exc!r})"
        status = f"{status} (alive when the controller saw it go down: {alive})"
    line = f"{time.strftime('%H:%M:%S')} {node.gateway.id} down: {error}; exit status {status}"
    with (folder / "controller.log").open("a", encoding="utf-8") as log:
        log.write(line + "\n")
    print(f"\n[diagnostics] {line}", file=sys.stderr, flush=True)
