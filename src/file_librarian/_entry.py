"""The `flib` command's entry point: the CLI, or one clear line when the installation
is incomplete.

`scripts/install.sh` installs flib into its tool environment first and the locked
dependencies right after; interrupted in between, or after `uv tool upgrade`
(which reinstalls flib without them), the environment has flib but not its
dependencies. This says what happened and what to run instead, before
anything runs: every runtime dependency flib always needs (direct or not, from
the installed metadata; an optional extra such as ``mcp`` is not one) must be
installed, and the modules flib imports from its direct ones must be findable
(``importlib.util.find_spec``, which imports nothing). The CLI imports most
modules on first use, so a dependency missing past that check (removed while
flib runs) is reported the same way where it is first imported: ``incomplete``
turns its ``ModuleNotFoundError`` into ``IncompleteInstallError``, which no
per-file boundary catches, so a file is never filed without its content read.
Any other import error keeps its traceback. Imports nothing outside the
standard library.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from functools import cache
from importlib import metadata

INCOMPLETE = (
    "flib's installation is incomplete: the Python package {name!r} is missing.\n"
    "Run ./scripts/install.sh again from your clone of file-librarian "
    "(or `brew reinstall flib` if you installed it with Homebrew)."
)

ALIASES = {"yaml": "pyyaml", "jwt": "pyjwt", "multipart": "python-multipart"}
"""Modules whose distribution has another name."""
MODULES = {"pyyaml": "yaml"}
"""The module a direct dependency is imported as, where it is not its own name."""


class IncompleteInstallError(BaseException):
    """A module of one of flib's dependencies is missing. Not an ``Exception``: the
    boundaries that keep one damaged file from stopping a run must let it through."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirements(name: str) -> list[tuple[str, str]] | None:
    """``name``'s requirements as (normalized distribution, marker); ``None`` when it is
    not installed."""
    try:
        requires = metadata.requires(name) or []
    except metadata.PackageNotFoundError:
        return None
    found = []
    for requirement in requires:
        spec, _, marker = requirement.partition(";")
        dist = _normal(re.split(r"[\s<>=!~\[(]", spec.strip(), maxsplit=1)[0])
        if dist:
            found.append((dist, marker.strip()))
    return found


@cache
def required() -> frozenset[str]:
    """flib's runtime dependencies, direct and indirect, as normalized distribution
    names: the installed ones' own requirements are followed; a missing one counts by
    its name; an optional extra's are left out. Empty when flib's own metadata cannot
    be read."""
    seen: set[str] = set()
    todo = ["file-librarian"]
    while todo:
        for dist, marker in _requirements(todo.pop()) or []:
            if "extra" not in marker and dist not in seen:
                seen.add(dist)
                todo.append(dist)
    return frozenset(seen)


def missing() -> list[str]:
    """The dependencies flib always needs that are not installed, by distribution name:
    those required with no condition (no marker), followed from flib's own metadata;
    and, of the direct ones, any whose module cannot be found. Empty for a source tree
    without flib's metadata."""
    direct = _requirements("file-librarian")
    if direct is None:
        return []
    gone: list[str] = []
    seen: set[str] = set()
    todo = [d for d, marker in direct if not marker]
    for dist in todo:
        if importlib.util.find_spec(MODULES.get(dist, dist.replace("-", "_"))) is None:
            gone.append(dist)
    while todo:
        dist = todo.pop()
        if dist in seen:
            continue
        seen.add(dist)
        found = _requirements(dist)
        if found is None:
            gone.append(dist)
            continue
        todo += [d for d, marker in found if not marker and d not in seen]
    return sorted(set(gone))


def is_dependency(module: str) -> bool:
    top = module.partition(".")[0]
    if not top or top == "file_librarian":
        return False
    return _normal(ALIASES.get(top, top)) in required()


def incomplete(exc: BaseException) -> None:
    """Raise ``IncompleteInstallError`` if ``exc`` is a dependency's module missing."""
    if isinstance(exc, ModuleNotFoundError) and is_dependency(exc.name or ""):
        raise IncompleteInstallError((exc.name or "").partition(".")[0]) from exc


def _stop(name: str) -> None:
    print(INCOMPLETE.format(name=name), file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    gone = missing()
    if gone:
        _stop(gone[0])
    try:
        from file_librarian.cli import main as cli
    except ModuleNotFoundError as exc:
        if not is_dependency(exc.name or ""):
            raise
        _stop((exc.name or "").partition(".")[0])
    try:
        cli()
    except IncompleteInstallError as exc:
        _stop(exc.name)
