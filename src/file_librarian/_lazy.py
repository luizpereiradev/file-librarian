"""A module imported the first time one of its names is used.

`flib --version`, and the daily agent's and the watcher's runs with nothing to do,
start a fresh process each time: importing every module the CLI could need (the
web interface's server, the pipeline and its PDF library, embeddings) cost more
than all they did. ``cli`` names those modules through ``lazy`` instead, with the
real import under ``TYPE_CHECKING`` so the types stay exact.

Nothing is put in ``sys.modules`` until the first use.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any


class LazyModule:
    """Stands for the module ``name``; any attribute read or set imports it first."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        object.__setattr__(self, "_name", name)

    def _module(self) -> ModuleType:
        return importlib.import_module(object.__getattribute__(self, "_name"))

    def __getattr__(self, attr: str) -> Any:
        return getattr(self._module(), attr)

    def __setattr__(self, attr: str, value: Any) -> None:
        setattr(self._module(), attr, value)

    def __delattr__(self, attr: str) -> None:
        delattr(self._module(), attr)

    def __repr__(self) -> str:
        return f"<lazy module {object.__getattribute__(self, '_name')!r}>"


def lazy(name: str) -> Any:
    """``name`` (a dotted module name), imported on first use."""
    return LazyModule(name)
