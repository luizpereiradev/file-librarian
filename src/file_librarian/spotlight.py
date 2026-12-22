"""A filed file's description as its Spotlight comment.

After a move, flib writes the description it keeps in its index (the one the
AI wrote, already through ``privacy.scrub`` when that is on) into the
extended attribute ``com.apple.metadata:kMDItemFinderComment``: a binary
property list holding one string. Spotlight indexes it, so typing words of
the description into Spotlight or ``mdfind`` finds a file whose name says
nothing. Like a Finder tag it is stored on the file itself and goes wherever
the file's extended attributes go.

A comment is flib's only while it is exactly a text flib wrote for the file: the
description the index holds, or an earlier one (``written_for``); any other comment
(the user's, or one flib cannot parse) is never changed or removed. The rule is the description, not
how the file was filed: one with none (filed by its input's fixed category under
its own name, a duplicate) gets none, one named by content (``name: content``)
gets its own, and ``may_comment`` decides for every described file: never with
``spotlight.comment`` off, in demo mode, or for an item whose content is withheld
(sensitive, ``never_send``).

A reprocess that read the file gives a described one with no comment at all its own,
so one that could not be written before (a crash, a locked file) is not lost for good;
one the user deleted comes back the same way. Undo removes flib's comment only when
the file leaves the library.

The text is journaled before the file carries it (on the move, or as the
index's description), so undo and recovery always recognise flib's own.
Callers use ``comment_filed``, ``uncomment_restored`` and
``follow``, which never raise: a comment is a convenience and must never fail
a move.
"""

from __future__ import annotations

import plistlib
import unicodedata
from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING

from file_librarian.config import Config
from file_librarian.extractors.origin import read_xattr
from file_librarian.finder_tags import write_xattr

if TYPE_CHECKING:
    from file_librarian.db.store import FileRow, Store

FINDER_COMMENT = "com.apple.metadata:kMDItemFinderComment"

MAX_CHARS = 600
"""The longest comment written: a description is at most this long already, so this
only guards against one stored by another version."""

_PLACEHOLDER = "No description."
"""What the index holds when the model gave no description: nothing to find a file by."""


def may_comment(config: Config | None, *, withheld: bool) -> bool:
    """Whether flib may write a description on an item now: the option is on, the
    provider is a real AI (not demo mode), and nothing of the item's content is withheld
    (``context.withheld``, or ``context.withheld_by_names`` without a context). Without
    a configuration, never."""
    return (
        config is not None
        and config.spotlight.comment
        and config.provider.name != "fake"
        and not withheld
    )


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
        raise ValueError("unreadable Spotlight comment") from exc
    if not isinstance(value, str):
        raise ValueError("unexpected Spotlight comment")
    return value or None


def _write(path: Path, text: str | None) -> None:
    value = None if text is None else plistlib.dumps(text, fmt=plistlib.FMT_BINARY)
    write_xattr(path, FINDER_COMMENT, value)


def has_comment(path: Path) -> tuple[bool, str | None]:
    """Whether the file has a comment (any: one flib cannot parse counts), and a warning
    when it cannot be read."""
    try:
        return read_comment(path) is not None, None
    except (OSError, ValueError) as exc:
        return True, f"Spotlight comment not set: {_describe(exc)}"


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


def written_for(store: Store, row: FileRow) -> set[str]:
    """Every text that is flib's own as the comment of ``row``'s file: what was journaled
    for it, and each description it has or had (a crash or a locked file can leave an
    earlier one there). Empty for a file flib never journaled a comment for."""
    journaled = store.comments_of(row.id)
    if not journaled:
        return set()
    texts = (comment_text(d) for d in {row.description, *store.past_descriptions(row.id)})
    return journaled | {text for text in texts if text is not None}


def follow(
    path: Path,
    old: str | None,
    new: str | None,
    *,
    ours: Collection[str] = (),
    config: Config | None,
    withheld: bool,
) -> str | None:
    """After a file's description changed from ``old`` to ``new`` (as the index holds
    them, already committed), flib's comment (exactly ``old``'s text, or one of ``ours``,
    from ``written_for``) follows it when ``may_comment`` allows; when it does not, flib's
    comment goes: at once if the item is withheld, else once it no longer says the index's
    description. Returns a warning or ``None``."""
    mine = _mine(old, ours)
    if not mine:
        return None
    try:
        current = read_comment(path)
        wanted = _followed(current, mine, new, config, withheld)
        if wanted != current:
            _write(path, wanted)
    except (OSError, ValueError) as exc:
        return f"Spotlight comment not updated: {_describe(exc)}"
    return None


def due(
    path: Path,
    old: str | None,
    new: str | None,
    *,
    ours: Collection[str] = (),
    config: Config | None,
    withheld: bool,
) -> bool:
    """Whether a reprocess that leaves the file with the description ``new`` has a comment
    to write, change or remove: what ``follow`` would do, or a first comment. Reads the
    comment alone, never the file's content; ``False`` when it cannot be read."""
    try:
        current = read_comment(path)
    except (OSError, ValueError):
        return False
    if current is None:
        return comment_text(new) is not None and may_comment(config, withheld=withheld)
    return _followed(current, _mine(old, ours), new, config, withheld) != current


def _mine(old: str | None, ours: Collection[str]) -> set[str]:
    before = comment_text(old)
    return {*ours} if before is None else {*ours, before}


def _followed(
    current: str | None, mine: set[str], new: str | None, config: Config | None, withheld: bool
) -> str | None:
    """What the comment ``current`` becomes under ``follow``'s rule."""
    if current is None or current not in mine:
        return current
    after = comment_text(new)
    if may_comment(config, withheld=withheld):
        return after
    return current if current == after and not withheld else None


def _describe(exc: Exception) -> str:
    return getattr(exc, "strerror", None) or str(exc)
