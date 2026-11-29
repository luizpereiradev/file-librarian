"""Installing and starting Ollama through Homebrew, for ``flib init`` (only after a yes).

``flib init --local`` (and the ``local`` answer of ``flib init``) offers to run
two commands, each only after its own question, whose default is no:

- ``INSTALL``: ``brew install --formula ollama``. ``--formula`` so brew
  installs the formula (the command-line program and its server), never a
  cask (an app) that a tap might name the same: the command says which
  package it is.
- ``START``: ``brew services start ollama``, which registers a LaunchAgent so
  Ollama runs in the background and starts again at every login until
  ``brew services stop ollama`` (``STOP``, only ever shown to the person).

What this module guarantees, for a reviewer:

- **Which brew.** Only ``BREW_LOCATIONS``: where Homebrew's own installer puts
  it (``/opt/homebrew`` on Apple silicon, ``/usr/local`` on Intel). ``PATH``
  is not searched, so a ``brew`` earlier on it (a wrapper, a planted file in
  a folder the user added) is never run; the path that runs is the one shown
  in the question.
- **What runs.** A fixed argv, ``[brew, *INSTALL]`` or ``[brew, *START]``:
  nothing from the user, the configuration or a file goes into it, and there
  is no shell. The environment is the user's own, as when they type the
  command. Standard input is ``/dev/null``: brew cannot stop to ask for
  anything inside flib's output (a formula needs no password).
- **What it says.** Every line brew prints is passed on as it comes
  (``run``'s ``progress``); flib adds nothing to it.
- **Ctrl-C.** The child gets the terminal's interrupt itself; ``run`` then
  waits for it to end (``TERM``, then ``KILL`` after ``STOP_SECONDS``) and
  raises ``KeyboardInterrupt`` again, so ``init`` can say what state it left.
- **Ready means answering.** ``wait_until_ready`` asks Ollama's API for its
  model list until it answers or ``READY_SECONDS`` pass; no fixed sleep
  stands in for the check.

No test runs the real brew: ``tests/conftest.py`` points ``BREW_LOCATIONS`` at
nothing, and the tests that need one use ``tests/fake_brew.py``.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

BREW_LOCATIONS = ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")
"""Where Homebrew's installer puts ``brew``; nothing else is ever run (tests swap them)."""
INSTALL = ("install", "--formula", "ollama")
START = ("services", "start", "ollama")
STOP = ("services", "stop", "ollama")
"""Shown to the person, never run by flib."""
UNINSTALL = ("uninstall", "ollama")
"""Shown to the person, never run by flib."""
READY_SECONDS = 60.0
"""How long ``init`` waits for a freshly started Ollama to answer."""
READY_POLL = 0.5
STOP_SECONDS = 10.0
"""After Ctrl-C, how long brew gets to end on its own before it is killed."""


class HomebrewError(Exception):
    """brew could not be started at all."""


def find_brew() -> Path | None:
    """The first of ``BREW_LOCATIONS`` that is an executable file, if any."""
    for location in BREW_LOCATIONS:
        path = Path(location)
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def prefix(brew: Path) -> Path:
    """Homebrew's prefix: ``/opt/homebrew`` for ``/opt/homebrew/bin/brew``."""
    return brew.parent.parent


def manages(brew: Path, command: str) -> bool:
    """Whether ``command`` (an ``ollama`` executable) is Homebrew's ``ollama`` formula,
    which ``brew services`` can start. The app's ``ollama`` (or a hand-built one) is
    not: for it, flib only says how to start it."""
    real = Path(os.path.realpath(command))
    root = Path(os.path.realpath(prefix(brew)))
    return any(real.is_relative_to(root / sub / "ollama") for sub in ("Cellar", "opt"))


def shown(args: tuple[str, ...]) -> str:
    """The command as the person would type it: ``brew install --formula ollama``."""
    return " ".join(("brew", *args))


def argv(brew: Path, args: tuple[str, ...]) -> list[str]:
    """What ``run`` executes: the absolute ``brew`` and ``args``, nothing else."""
    return [str(brew), *args]


def run(brew: Path, args: tuple[str, ...], progress: Callable[[str], None]) -> int:
    """Run ``brew`` with ``args`` (``INSTALL`` or ``START``), passing each line it prints
    to ``progress``; its exit status. Raises ``HomebrewError`` if it cannot be started,
    and ``KeyboardInterrupt`` again, once brew has ended, if interrupted."""
    try:
        # A fixed argv from this module's constants and an absolute path; no shell.
        process = subprocess.Popen(  # noqa: S603
            argv(brew, args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise HomebrewError(f"{brew}: {exc.strerror or exc}") from None
    try:
        assert process.stdout is not None  # noqa: S101 - stdout=PIPE above
        with process.stdout:
            for line in process.stdout:
                progress(line.rstrip("\r\n"))
        return process.wait()
    except KeyboardInterrupt:
        _end(process)
        raise


def _end(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=STOP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def wait_until_ready(
    probe: Callable[[], list[str] | None],
    *,
    seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str] | None:
    """Ask ``probe`` (Ollama's model list, ``None`` while it does not answer) until it
    answers or ``seconds`` (``READY_SECONDS``) pass; the models, or ``None``."""
    deadline = clock() + (READY_SECONDS if seconds is None else seconds)
    while True:
        models = probe()
        if models is not None:
            return models
        if clock() >= deadline:
            return None
        sleep(READY_POLL)
