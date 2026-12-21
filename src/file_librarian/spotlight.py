"""A filed file's description as its Spotlight comment.

After a move, flib writes the description it keeps in its index (the one the
AI wrote, already through ``privacy.scrub`` when that is on) into the
extended attribute ``com.apple.metadata:kMDItemFinderComment``: a binary
property list holding one string. Spotlight indexes it, so typing words of
the description into Spotlight or ``mdfind`` finds a file whose name says
nothing. Like a Finder tag it is stored on the file itself and goes wherever
the file's extended attributes go.

A comment is flib's only while it is exactly the text flib wrote for the
description the index holds; any other comment (the user's, or one flib
cannot parse) is never changed or removed. A file with no AI description (a
sensitive file, one filed by its input's fixed category, a duplicate) gets
none.

Callers use ``comment_filed``, ``uncomment_restored`` and ``recomment``,
which never raise: a comment is a convenience and must never fail a move.
"""

from __future__ import annotations

import plistlib
import unicodedata
from collections.abc import Collection
from pathlib import Path

from file_librarian.extractors.origin import read_xattr
from file_librarian.finder_tags import write_xattr

FINDER_COMMENT = "com.apple.metadata:kMDItemFinderComment"

MAX_CHARS = 600
"""The longest comment written: a description is at most this long already, so this
only guards against one stored by another version."""

_PLACEHOLDER = "No description."
"""What the index holds when the model gave no description: nothing to find a file by."""


def comment_text(description: str | None) -> str | None:
    """The comment flib writes for ``description``, or ``None`` when there is nothing to
    write. One line, no control characters, at most ``MAX_CHARS``."""
    if description is None:
        return None
    # Whitespace becomes one space; other control and format characters go.
    kept = "".join(
        " " if c.isspace() else c
        for c in description
        if c.isspace() or unicodedata.category(c) not in {"Cc", "Cf"}
    )
    text = " ".join(kept.split())
    if not text or text == _PLACEHOLDER:
        return None
    if len(text) > MAX_CHARS:
        text = text[: MAX_CHARS - 1].rstrip() + "…"
    return text


def read_comment(path: Path) -> str | None:
    """The file's comment, ``None`` if it has none (or an empty one). Raises ``ValueError``
    on a value flib cannot parse and ``OSError`` if the file cannot be read."""
    raw = read_xattr(path, FINDER_COMMENT)
    if not raw:
        return None
    try:
        value = plistlib.loads(raw)
    except Exception as exc:
        raise ValueError(f"unreadable Spotlight comment on {path}") from exc
    if not isinstance(value, str):
        raise ValueError(f"unexpected Spotlight comment on {path}")
    return value or None


def _write(path: Path, text: str | None) -> None:
    value = None if text is None else plistlib.dumps(text, fmt=plistlib.FMT_BINARY)
    write_xattr(path, FINDER_COMMENT, value)


def comment_filed(path: Path, text: str | None) -> tuple[str | None, str | None]:
    """Write ``text`` (from ``comment_text``) as the comment of a file flib just filed,
    unless the file already has a comment. Returns (the comment written or ``None``, a
    warning or ``None``)."""
    if text is None:
        return None, None
    try:
        if read_comment(path) is not None:
            return None, None
        _write(path, text)
    except (OSError, ValueError) as exc:
        return None, f"Spotlight comment not set: {_describe(exc)}"
    return text, None


def uncomment_restored(path: Path, ours: Collection[str | None]) -> str | None:
    """Remove the comment of a file undo moved back, if it is one of ``ours`` (what flib
    wrote). Returns a warning or ``None``."""
    try:
        current = read_comment(path)
        if current is not None and current in ours:
            _write(path, None)
    except (OSError, ValueError) as exc:
        return f"Spotlight comment not removed: {_describe(exc)}"
    return None


def recomment(path: Path, old: str | None, new: str | None) -> str | None:
    """After a file's description changed from ``old`` to ``new`` (both as
    ``comment_text`` gives them), change its comment the same way if it is still the
    one flib wrote for ``old``; ``new`` ``None`` removes it. Returns a warning or ``None``."""
    if old is None or old == new:
        return None
    try:
        if read_comment(path) == old:
            _write(path, new)
    except (OSError, ValueError) as exc:
        return f"Spotlight comment not updated: {_describe(exc)}"
    return None


def _describe(exc: Exception) -> str:
    return getattr(exc, "strerror", None) or str(exc)
