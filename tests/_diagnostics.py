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
from contextlib import suppress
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
    if hasattr(config, "workerinput"):
        _witness_the_connection()


TRACE_LINES = 300
"""The last lines of execnet's own trace kept in memory, written out when the worker's
connection to the controller ends."""


def _witness_the_connection() -> None:
    """A worker: how its connection to the controller (execnet) ends, and every way out
    of the process (``os._exit``, an exception no one caught, ``atexit``)."""
    import atexit
    import collections
    import gc

    from execnet import gateway_base

    ring: collections.deque[str] = collections.deque(maxlen=TRACE_LINES)
    _state["ring"] = ring

    def trace(self: Any, *msg: object) -> None:
        with suppress(Exception):  # tracing never fails the worker
            ring.append(
                f"{time.monotonic():.3f} {threading.current_thread().name} "
                + " ".join(map(str, (self.id, *msg)))
            )

    gateway_base.BaseGateway._trace = trace  # type: ignore[method-assign]

    terminate = gateway_base.WorkerGateway._terminate_execution

    def terminate_execution(self: Any) -> None:
        _testament("the connection to the controller ended (execnet _terminate_execution)")
        terminate(self)

    gateway_base.WorkerGateway._terminate_execution = terminate_execution  # type: ignore[method-assign]

    real_exit = os._exit

    def _exit(code: int) -> None:
        _testament(f"os._exit({code})")
        real_exit(code)

    os._exit = _exit  # type: ignore[assignment]

    previous_hook = threading.excepthook

    def thread_hook(args: Any) -> None:
        name = getattr(args.thread, "name", "?")
        _write(f"uncaught in thread {name}: {args.exc_type.__name__}: {args.exc_value!r}")
        previous_hook(args)

    threading.excepthook = thread_hook
    previous_sys_hook = sys.excepthook

    def sys_hook(kind: type[BaseException], value: BaseException, tb: Any) -> None:
        _testament(f"uncaught in the main thread: {kind.__name__}: {value!r}")
        previous_sys_hook(kind, value, tb)

    sys.excepthook = sys_hook
    atexit.register(lambda: _testament("atexit"))

    # The pipes to the controller: their numbers and identities, checked at every test.
    pipes: dict[int, tuple[int, int]] = {}
    for obj in gc.get_objects():
        if isinstance(obj, gateway_base.Popen2IO):
            for stream in (obj.infile, obj.outfile):
                with suppress(Exception):
                    fd = stream.fileno()
                    info = os.fstat(fd)
                    pipes[fd] = (info.st_dev, info.st_ino)
    _state["pipes"] = pipes
    _write(f"execnet pipes: {pipes}")


def _pipes_changed() -> str:
    pipes: dict[int, tuple[int, int]] = _state.get("pipes") or {}
    changed = []
    for fd, identity in pipes.items():
        try:
            info = os.fstat(fd)
            now: object = (info.st_dev, info.st_ino)
        except OSError as exc:
            now = repr(exc)
        if now != identity:
            changed.append(f"fd {fd}: {identity} -> {now}")
    return "; ".join(changed)


def _testament(why: str) -> None:
    """Everything known as the process goes: why, every thread's stack, the open files
    and execnet's last trace lines."""
    faults = _state.get("faults")
    if faults is None:
        return
    with suppress(Exception):
        _write(f"testament: {why}; pipes changed: {_pipes_changed() or 'no'}")
        faults.write(f"\n=== {time.strftime('%H:%M:%S')} {why}\n")
        faults.flush()
        faulthandler.dump_traceback(file=faults, all_threads=True)
        faults.write("--- open files\n")
        for entry in sorted(Path("/dev/fd").iterdir(), key=lambda p: int(p.name)):
            with suppress(Exception):
                info = os.fstat(int(entry.name))
                faults.write(f"{entry.name}: mode={oct(info.st_mode)} ino={info.st_ino}\n")
        faults.write("--- execnet trace\n")
        faults.writelines(line + "\n" for line in _state.get("ring", ()))
        faults.flush()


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
    changed = _pipes_changed()
    _write(
        f"end {nodeid} fds={_open_files()} threads={threading.active_count()}"
        + (f" PIPES CHANGED: {changed}" if changed else "")
    )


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
