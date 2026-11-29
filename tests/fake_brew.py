"""A stand-in for Homebrew's ``brew``, for the tests of ``flib init``'s offer to install
and start Ollama (``file_librarian.homebrew``). The real brew never runs: conftest.py
points ``homebrew.BREW_LOCATIONS`` at nothing, and a test that wants a brew links this
fake into a folder of its own (``tests/unit/test_init_ollama_install.py``).

Every call is appended as a JSON line (its argv) to FAKE_BREW_LOG. It prints two
lines, like brew's progress, then exits 0; FAKE_BREW_FAIL=<subcommand> (``install``,
``services``) makes that one print an error and exit 1, and FAKE_BREW_SLEEP=<seconds>
makes every call wait that long after its first line, for a test that interrupts it.
Nothing is installed or started.
"""

from __future__ import annotations

import json
import os
import sys
import time


def main(argv: list[str]) -> int:
    with open(os.environ["FAKE_BREW_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(argv) + "\n")
    print(f"==> fake brew {' '.join(argv)}", flush=True)
    pause = float(os.environ.get("FAKE_BREW_SLEEP", "0"))
    if pause:
        time.sleep(pause)
    if argv and os.environ.get("FAKE_BREW_FAIL") == argv[0]:
        print("Error: simulated failure", file=sys.stderr, flush=True)
        return 1
    print("==> done", flush=True)
    return 0
