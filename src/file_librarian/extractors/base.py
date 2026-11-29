"""The interface every content extractor implements.

One module per format, registered by extension. An extractor turns a file into
plain text (capped at ``max_chars``) or returns ``None`` when it has nothing
readable. It must never raise for a damaged, encrypted or legacy file: raise
``ExtractionError`` and the pipeline falls back to metadata (RF-27).
See docs/adding-an-extractor.md.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

READ_SECONDS = 15.0
"""The longest one file may take to read (``context.build_context``), whatever its format."""
_deadline: ContextVar[float | None] = ContextVar("flib_read_deadline", default=None)


class ExtractionError(Exception):
    """The file could not be read; classify it from metadata only."""


class ProtectedError(ExtractionError):
    """The file is protected by a password (a PDF, an Office document): an expected
    state, not damage. Nothing inside can be read, so nothing inside can be sent."""


class TooSlowError(ExtractionError):
    """Reading the file took longer than ``READ_SECONDS``."""


@contextmanager
def read_deadline(seconds: float | None = None) -> Iterator[None]:
    """Bound the reading of one file: extractors call ``check_time`` as they go, and
    one that is still reading when the time is up raises ``TooSlowError``."""
    token = _deadline.set(time.monotonic() + (READ_SECONDS if seconds is None else seconds))
    try:
        yield
    finally:
        _deadline.reset(token)


def time_left() -> float | None:
    """Seconds left to read the current file; ``None`` outside ``read_deadline``."""
    deadline = _deadline.get()
    return None if deadline is None else deadline - time.monotonic()


def check_time() -> None:
    """Raise ``TooSlowError`` once the current file's time is up."""
    left = time_left()
    if left is not None and left <= 0:
        raise TooSlowError(f"reading it took longer than {READ_SECONDS:g} s")


class Extractor(Protocol):
    extensions: frozenset[str]
    """Lower-case extensions with the leading dot, e.g. ``frozenset({".pdf"})``."""

    def extract(self, path: Path, max_chars: int) -> str | None: ...


PartKind = Literal["page", "slide", "part", "line", "message", "list"]


@dataclass(frozen=True, slots=True)
class Parts:
    """What an extractor read, split where a person would say "page 4" (search inside
    files, ``textindex``). ``text`` is exactly what ``extract`` returns: an extractor
    with ``extract_parts`` builds both from the same strings, so the provider is sent
    the same text whether or not the parts are kept."""

    text: str | None
    items: tuple[tuple[PartKind, int, str], ...] = ()
    """``(kind, number, text)``: page 4, slide 2, the part of a document starting at line 51."""
    total: int | None = None
    """How many pages or slides the file has, when the format says."""
    complete: bool = True
    """False when reading stopped before the end (``why``)."""
    why: str | None = None
    """``pages_cap``, ``chars_cap`` or ``time_cap``."""


def read_parts(extractor: Extractor, path: Path, max_chars: int) -> Parts:
    """``extractor``'s parts of ``path``; one part for an extractor that keeps none."""
    split = getattr(extractor, "extract_parts", None)
    if split is not None:
        found: Parts = split(path, max_chars)
        return found
    text = extractor.extract(path, max_chars)
    complete = text is None or len(text) < max_chars
    return Parts(
        text,
        (("part", 1, text),) if text else (),
        complete=complete,
        why=None if complete else "chars_cap",
    )


_pages: ContextVar[int | None] = ContextVar("flib_page_limit", default=None)


@contextmanager
def page_limit(pages: int) -> Iterator[None]:
    """Within the block, a PDF is read up to ``pages`` pages instead of its usual cap
    (``flib reindex``, which sends nothing to any provider)."""
    token = _pages.set(pages)
    try:
        yield
    finally:
        _pages.reset(token)


def pages_allowed(default: int) -> int:
    limit = _pages.get()
    return default if limit is None else limit
