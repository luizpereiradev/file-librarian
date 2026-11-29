"""The `flib` command's entry point: the CLI, or one clear line when the installation
is incomplete.

`scripts/install.sh` installs flib into its tool environment first and the locked
dependencies right after; interrupted in between, or after `uv tool upgrade`
(which reinstalls flib without them), the environment has flib but not its
dependencies. Importing the CLI would then end in an ImportError traceback; this
says what happened and what to run instead. Only a missing module that belongs
to one of flib's own runtime dependencies (direct or not, from the installed
metadata) is reported that way: any other import error keeps its traceback.
Imports nothing outside the standard library before that check.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata

INCOMPLETE = (
    "flib's installation is incomplete: the Python package {name!r} is missing.\n"
    "Run ./scripts/install.sh again from your clone of file-librarian "
    "(or `brew reinstall flib` if you installed it with Homebrew)."
)

ALIASES = {"yaml": "pyyaml", "jwt": "pyjwt", "multipart": "python-multipart"}
"""Modules whose distribution has another name."""


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def required() -> set[str]:
    """flib's runtime dependencies, direct and indirect, as normalized distribution
    names: the installed ones' own requirements are followed; a missing one counts by
    its name. Empty when flib's own metadata cannot be read."""
    seen: set[str] = set()
    todo = ["file-librarian"]
    while todo:
        name = todo.pop()
        try:
            requires = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        for requirement in requires:
            dist = _normal(re.split(r"[\s<>=!~;\[(]", requirement, maxsplit=1)[0])
            if dist and dist not in seen:
                seen.add(dist)
                todo.append(dist)
    return seen


def is_dependency(module: str) -> bool:
    top = module.partition(".")[0]
    if not top or top == "file_librarian":
        return False
    return _normal(ALIASES.get(top, top)) in required()


def main() -> None:
    try:
        from file_librarian.cli import main as cli
    except ModuleNotFoundError as exc:
        if not is_dependency(exc.name or ""):
            raise
        print(INCOMPLETE.format(name=(exc.name or "").partition(".")[0]), file=sys.stderr)
        raise SystemExit(1) from None
    cli()
