"""The `flib` command's entry point: the CLI, or one clear line when the installation
is incomplete.

`scripts/install.sh` installs flib into its tool environment first and the locked
dependencies right after; interrupted in between, or after `uv tool upgrade`
(which reinstalls flib without them), the environment has flib but not its
dependencies. Importing the CLI would then end in an ImportError traceback; this
says what happened and what to run instead. Imports nothing outside the standard
library before that check.
"""

from __future__ import annotations

import sys

INCOMPLETE = (
    "flib's installation is incomplete: the Python package {name!r} is missing.\n"
    "Run ./scripts/install.sh again from your clone of file-librarian "
    "(or `brew reinstall flib` if you installed it with Homebrew)."
)


def main() -> None:
    try:
        from file_librarian.cli import main as cli
    except ModuleNotFoundError as exc:
        name = (exc.name or "").partition(".")[0]
        if not name or name == "file_librarian":
            raise
        print(INCOMPLETE.format(name=name), file=sys.stderr)
        raise SystemExit(1) from None
    cli()
