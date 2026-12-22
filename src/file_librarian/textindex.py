"""Search inside files: a keyed index of the words flib reads (``search.text``, opt in).

What is read: the text a run already reads to look for secrets (``context.SCAN_WINDOW``,
a PDF's first 20 pages), handed over by ``context.build_context`` only once that scan
found nothing (``FileContext.indexable``). ``flib reindex`` reads the files filed
before, on this Mac, with no provider call. Never indexed: files left in place as
sensitive, names that look like credentials, ``never_send``, ``search.text.exclude``
and ``exclude_categories``, folders, and text read only for the secret scan.

What is kept (the design's option "C", ``docs/privacy.md``):

- No text and no word order. Each part of a file (a page, a slide, 50 lines) is a row of
  ``text_parts``; the words of the part are kept only as *marks* in ``text_marks``, a
  contentless FTS5 table (``detail=none``: which rows hold a mark, nothing else; no
  position, no count).
- A mark is ``HMAC-SHA256(key, "flib-text-1" 0 kind 0 word)`` cut to 8 bytes, written in
  base32 (13 letters and digits). ``key`` is 32 random bytes in the Keychain (account
  ``text-index-key``), never in the database, the configuration, a log or a backup
  flib makes. Without it a mark says nothing about its word.
- Words are folded (lower case, no accents: ``orçamento`` is ``orcamento``), 3 to 64
  letters or digits; ``STOPWORDS`` (English and Portuguese) are dropped, so the most
  frequent words of either language have no mark to be guessed from.
- Plurals: a word also gets the mark of each form ``singulars`` takes for its singular
  (``contratos`` -> ``contrato``, ``acoes`` -> ``acao``), as an ordinary word mark, and
  a query word matches its own mark or its singulars' marks, so a plural and its
  singular find each other. There is no prefix search: ``contrat`` finds nothing (a
  prefix's marks would be linkable to their word from the database alone, and with the
  key they could be walked letter by letter).

Measured on a synthetic corpus of 10,000 files (63 MB of text): 16 MB of marks in
FTS5 (a plain ``(mark, part)`` table is several times larger); queries of 1 to 6 words
in about 1 ms.

What a copy of ``library.db`` alone still shows (see ``docs/privacy.md``): how many
marks each part has, which parts and files share a mark (the same unknown word), and,
by frequency analysis with a sample of the same kind of documents, the commonest
words that are not stopwords; a plural's mark sits on pages its singular's also holds,
which links the two. With the key as well, any whole word can be tested, so a
dictionary recovers the dictionary words of each part, without their order.

Cleanup: triggers (migration 0024) delete a file's text when it leaves the library
(undo, missing, sensitive, a duplicate) or its content changes; the marks of deleted
parts are listed in ``text_gone`` and removed by ``sweep``. The FTS5 table is created
here, not by the migration: ``contentless_delete`` needs SQLite 3.43, and an older
SQLite must never fail a migration or an update of ``files`` (the triggers touch only
plain tables).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
import unicodedata
import zlib
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache
from typing import TYPE_CHECKING, Literal

from file_librarian import keychain
from file_librarian import sensitive as sensitive_rules
from file_librarian.config import Config
from file_librarian.db.store import FileRow, Store
from file_librarian.models import (
    WITHHELD,
    FileContext,
    FileMetadata,
    FileStatus,
    RunTrigger,
    TextParts,
)
from file_librarian.sensitive import sensitive_name, withheld_by_config

if TYPE_CHECKING:
    from file_librarian.extractors.base import PartKind

log = logging.getLogger(__name__)

VERSION = 2
"""What the index of a file was made with (extraction, folding, stopwords, marks); a row
of an older version is read again by ``flib reindex``."""
MIN_WORD = 3
MAX_WORD = 64
MARK_BYTES = 8
MAX_QUERY_WORDS = 20
DOMAIN = b"flib-text-1"
KEY_BYTES = 32
KEY_CHECK = "text.key_check"
"""``meta``: a mark of a fixed string under the key, to tell which key the index was made
with (it says nothing about the key)."""
RULES = "text.rules"
"""``meta``: a hash of the settings that decide what may be indexed (``rules_print``); when
it changes, indexed files are checked again and excluded ones looked at again."""
SKIPPED = "text.skipped"
"""``meta``: why the last run indexed nothing (``{"at": ..., "why": ...}``), for ``flib status``."""
MAX_PARTS_PER_MARK = 50_000
"""A query word whose mark is on more parts than this (a word in nearly every page of a
large library) matches only the first this many: a search never loads the whole index."""
SEEN_MAX = 10_000
"""Marks a ``Marker`` remembers (word -> mark) before it starts again: one batch's worth."""
CHECKPOINT_SECONDS = 5.0
RETRYABLE = ("ocr_failed", "time_cap")
"""Why a file could not be read this time, but may be next time: text recognition failed
(Vision busy or not ready), or reading took longer than allowed (a busy Mac)."""
RETRY_DAYS = (1, 3, 7)
"""After a retryable failure, the file is read again this many days later, then the next;
failing after the last, it stays ``unreadable`` until its content changes."""
BATCH_FILES = 50
BATCH_SECONDS = 20.0
WATCH_BACKFILL_SECONDS = 10
DEEP_READ_SECONDS = 30.0
DEEP_OCR_PAGES = 10
FILED = (FileStatus.ORGANIZED.value, FileStatus.REVIEW.value)
State = Literal["full", "partial", "empty", "unreadable", "none", "excluded"]
INDEXED: tuple[State, ...] = ("full", "partial")

_FTS = (
    "CREATE VIRTUAL TABLE text_marks USING fts5("
    "m, content='', contentless_delete=1, detail=none, tokenize='ascii')"
)

# --- words -----------------------------------------------------------------------------

_WORD = re.compile(r"[^\W_]+")

_STOP_EN = """
the and for are but not you all any can had her was one our out has him his how its may new
now old see two way who did get let put say she too use that with have this will your from
they know want been good much some time very when come here just like long make many more
only over such take than them well were what which their there would about could other these
into then also each those after before being both does doing done down during few further
most must off once same should under until upon while whom whose why yet own nor ever every
per via within without again against between through above below because shall among
""".split()  # noqa: SIM905 - a list of words to read
_STOP_PT = """
que não uma para com por mais como mas foi ele das tem seu sua ser quando muito nos já está
também só pelo pela até isso ela entre era depois sem mesmo aos ter seus quem nas esse eles
estão você tinha foram essa num nem suas meu minha têm numa pelos elas havia seja qual será
tenho lhe deles essas esses pelas este fosse dele isto aquele aquela aquilo estou esta estas
estes estava estamos somos são fui ainda onde sobre todo toda todos todas outro outra outros
outras cada pois porque então assim aqui ali lá bem pouco nosso nossa nossos nossas vocês
dos
""".split()  # noqa: SIM905 - a list of words to read


def fold(text: str) -> str:
    """Lower case, without accents (``Orçamento`` is ``orcamento``), like the name index."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


STOPWORDS = frozenset(fold(w) for w in _STOP_EN + _STOP_PT)
"""The commonest English and Portuguese words of 3+ letters: never indexed, ignored in a query."""


def _keep(word: str) -> bool:
    return MIN_WORD <= len(word) <= MAX_WORD and word not in STOPWORDS


def words(text: str) -> set[str]:
    """The words of ``text`` the index keeps: folded, 3 to 64 letters or digits, no stopword."""
    return {w for w in _WORD.findall(fold(text)) if _keep(w)}


def query_words(text: str) -> list[str]:
    """The words of a query that can match the text, in order, each once, at most 20."""
    found: list[str] = []
    for word in _WORD.findall(fold(text)):
        if _keep(word) and word not in found:
            found.append(word)
    return found[:MAX_QUERY_WORDS]


def pack(
    items: Iterable[tuple[PartKind, int, str]],
    *,
    total: int | None = None,
    complete: bool = True,
    why: str | None = None,
    source: Literal["text", "ocr"] = "text",
) -> TextParts:
    """The words of each part, compressed, for ``FileContext.indexable``."""
    rows: list[list[object]] = []
    chars = 0
    for kind, number, text in items:
        chars += len(text)
        rows.append([kind, number, " ".join(sorted(words(text)))])
    blob = zlib.compress(json.dumps(rows, ensure_ascii=False).encode("utf-8"))
    return TextParts(blob, chars, total, complete, why, source)


def unpack(parts: TextParts) -> list[tuple[str, int, list[str]]]:
    rows = json.loads(zlib.decompress(parts.blob))
    return [(str(kind), int(number), str(text).split()) for kind, number, text in rows]


# --- marks and the key -----------------------------------------------------------------


class KeyUnavailableError(Exception):
    """The key could not be had; ``reason`` is ``missing``, ``unreadable`` or ``malformed``."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


def load_key(*, create: bool) -> bytes:
    """The index's key from the Keychain; with ``create``, a new one when there is none.

    A scheduled run passes ``create=False``: it never writes to the Keychain. Raises
    ``KeyUnavailableError``.
    """
    try:
        value = keychain.read(keychain.TEXT_KEY_ACCOUNT)
    except keychain.KeychainError as exc:
        raise KeyUnavailableError("unreadable", str(exc)) from None
    if value is None:
        if not create:
            raise KeyUnavailableError("missing")
        key = secrets.token_bytes(KEY_BYTES)
        try:
            keychain.write(key.hex(), keychain.TEXT_KEY_ACCOUNT)
        except keychain.KeychainError as exc:
            raise KeyUnavailableError("unreadable", str(exc)) from None
        return key
    return key_from(value)


def key_from(value: str) -> bytes:
    """The key as the Keychain holds it (hex text) in bytes; raises
    ``KeyUnavailableError("malformed")``."""
    try:
        key = bytes.fromhex(value)
    except ValueError:
        raise KeyUnavailableError("malformed") from None
    if len(key) != KEY_BYTES:
        raise KeyUnavailableError("malformed")
    return key


def key_state() -> str:
    """``found``, ``missing`` or ``unreachable``, without reading the key itself."""
    try:
        return "found" if keychain.exists(keychain.TEXT_KEY_ACCOUNT) else "missing"
    except keychain.KeychainError:
        return "unreachable"


def mark(key: bytes, kind: bytes, word: str) -> str:
    digest = hmac.digest(key, DOMAIN + b"\0" + kind + b"\0" + word.encode("utf-8"), "sha256")
    return base64.b32encode(digest[:MARK_BYTES]).decode("ascii").rstrip("=").lower()


_SINGULAR = (
    ("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("ois", "ol"), ("uis", "ul"),
    ("ns", "m"), ("ies", "y"), ("res", "r"), ("zes", "z"), ("ses", "s"), ("xes", "x"),
    ("ches", "ch"), ("shes", "sh"),
)  # fmt: skip
"""Plural endings of Portuguese and English (folded: ``ações`` is ``acoes``) and the
singular ending each gives, tried in addition to dropping a final ``s``."""
STEM_MIN = 5
"""Shorter words (and any word with a digit) are their own singular: ``seis``, ``mes``."""
SCHEME = "words+singular-1"
"""What every index is made with; part of ``KEY_CHECK``, so an index made otherwise (by
an earlier build, or with another rule set) is deleted and read again, never mixed."""


def singulars(word: str) -> tuple[str, ...]:
    """The forms of ``word`` that may be its singular, besides itself, by ending alone:
    ``contratos`` gives ``contrato``; ``acoes`` gives ``acoe`` and ``acao``; ``itens``
    gives ``iten`` and ``item``; ``companies`` gives ``companie`` and ``company``.

    Deterministic, and applied alike to the words of a file and to a query, so a plural
    and its singular find each other through the singular's mark. It stems little on
    purpose: a final ``s`` (never of ``ss``, ``us``, or ``is`` after a consonant, as in
    ``analysis``) and one plural ending at most, both kept; a wrong form (``plans`` also
    gives ``plam``) only adds a mark no real word has. Two different words can meet
    (``cores``, plural of ``core``, also gives ``cor``); that only adds a result."""
    if len(word) < STEM_MIN or any(c.isdigit() for c in word):
        return ()
    found: list[str] = []
    keeps_s = word.endswith(("ss", "us")) or (word.endswith("is") and word[-3] not in "aeiou")
    if word.endswith("s") and not keeps_s:
        found.append(word[:-1])
    for ending, singular in _SINGULAR:
        if word.endswith(ending) and len(word) - len(ending) >= 2:
            found.append(word[: -len(ending)] + singular)
            break
    return tuple(dict.fromkeys(f for f in found if f != word))


class Marker:
    """Marks under one key, remembered for the words seen in one batch."""

    __slots__ = ("_key", "_seen")

    def __init__(self, key: bytes) -> None:
        self._key = key
        self._seen: dict[str, str] = {}

    def __repr__(self) -> str:
        return "<Marker>"  # never the key nor the words it has seen

    def _mark(self, word: str) -> str:
        found = self._seen.get(word)
        if found is None:
            if len(self._seen) >= SEEN_MAX:
                self._seen.clear()
            found = self._seen[word] = mark(self._key, b"w", word)
        return found

    def marks(self, found: Iterable[str]) -> list[str]:
        """Every mark of a part's words and of their singulars, each once, in no
        meaningful order."""
        out: set[str] = set()
        for word in found:
            out.add(self._mark(word))
            out.update(self._mark(s) for s in singulars(word))
        return sorted(out)

    def exact(self, word: str) -> str:
        return self._mark(word)

    def variants(self, word: str) -> list[str]:
        """The marks of a query word's singulars: ``contratos`` also finds ``contrato``."""
        return [self._mark(s) for s in singulars(word)]

    def check(self) -> str:
        """A mark of the key and ``SCHEME``: an index made with either different is
        rebuilt (``prepare``)."""
        return mark(self._key, b"check", f"key|{SCHEME}")


def forget_key() -> bool:
    """Delete the key from the Keychain; ``False`` if there was none. Raises
    ``keychain.KeychainError`` when the Keychain cannot be changed (locked)."""
    return keychain.delete(keychain.TEXT_KEY_ACCOUNT)


# --- the tables ------------------------------------------------------------------------


@cache
def supported() -> str | None:
    """``None`` when this SQLite can hold the index, else why not."""
    if sqlite3.sqlite_version_info < (3, 43, 0):
        return f"SQLite {sqlite3.sqlite_version} is too old (3.43 or later is needed)"
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute(_FTS)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return f"this SQLite cannot make the index ({exc})"
    return None


def has_marks(store: Store) -> bool:
    row = store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'text_marks'"
    ).fetchone()
    return row is not None


def has_tables(store: Store) -> bool:
    """Migration 0024 has run (a read-only database of an older flib may lack it)."""
    row = store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'text_state'"
    ).fetchone()
    return row is not None


def ensure(store: Store) -> None:
    if not has_marks(store):
        store.conn.execute(_FTS)


def sweep(store: Store) -> int:
    """Delete the marks of parts that are gone (``text_gone``, filled by a trigger), so
    that they are gone from the file too: with ``secure_delete`` freed pages are zeroed,
    and FTS5 ``optimize`` rewrites the index into one segment, dropping the deleted
    entries a contentless table otherwise keeps until its segments merge (about 0.2 s
    for 10,000 files, only when something was deleted). The copy still in the
    write-ahead log goes at the next checkpoint (``tidy`` makes one at once)."""
    gone = int(store.conn.execute("SELECT COUNT(*) FROM text_gone").fetchone()[0])
    if not gone:
        return 0
    if has_marks(store):
        store.conn.execute("PRAGMA secure_delete = ON")
        store.conn.execute("DELETE FROM text_marks WHERE rowid IN (SELECT part_id FROM text_gone)")
        store.conn.execute("INSERT INTO text_marks (text_marks) VALUES ('optimize')")
    store.conn.execute("DELETE FROM text_gone")
    return gone


def checkpoint(store: Store, seconds: float = 0.0) -> bool:
    """Copy the write-ahead log into the database and empty it; try for up to ``seconds``
    while another connection reads. Whether it was emptied."""
    deadline = time.monotonic() + seconds
    while True:
        busy, logged, copied = store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy == 0 and logged == copied:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def tidy(store: Store) -> int:
    """Remove the marks of every part deleted since the last sweep, whatever the
    configuration (search inside files may be off by now), and checkpoint: what
    ``Store.close`` calls for every writable store, and a run at its start. A no-op
    costing one query when nothing is queued; never raises."""
    try:
        if not has_tables(store) or store.conn.in_transaction:
            return 0
        if store.conn.execute("SELECT 1 FROM text_gone LIMIT 1").fetchone() is None:
            return 0
        if has_marks(store) and supported() is not None:
            return 0  # this SQLite cannot change the marks table; a newer one will
        with store.transaction():
            removed = sweep(store)
        if removed:
            checkpoint(store)
        return removed
    except sqlite3.Error as exc:
        log.debug("search inside files: sweep postponed: %s", exc)
        return 0


def prepare(store: Store, key: bytes) -> Marker:
    """The tables ready for ``key``: an index made with another key is useless, and is
    deleted (``flib reindex`` reads the files again)."""
    marker = Marker(key)
    with store.transaction():
        ensure(store)
        check = marker.check()
        if store.meta(KEY_CHECK) != check:
            store.conn.execute("DELETE FROM text_state")
            store.set_meta(KEY_CHECK, check)
        sweep(store)
    return marker


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _record(
    store: Store,
    file_id: int,
    sha256: str,
    state: State,
    why: str | None = None,
    *,
    parts: TextParts | None = None,
    marker: Marker | None = None,
) -> int:
    """Replace what the index holds for a file; returns the parts written. A retryable
    failure (``RETRYABLE``) counts one more attempt than the last, for the same content."""
    conn = store.conn
    attempts = 0
    if state == "unreadable" and why in RETRYABLE:
        before = conn.execute(
            "SELECT attempts FROM text_state WHERE file_id = ? AND sha256 = ? AND why IN (?, ?)",
            (file_id, sha256, *RETRYABLE),
        ).fetchone()
        attempts = (int(before[0]) if before else 0) + 1
    conn.execute("DELETE FROM text_state WHERE file_id = ?", (file_id,))
    rows = unpack(parts) if parts is not None and marker is not None else []
    rows = [r for r in rows if r[2]]
    if parts is not None and state in INDEXED and not rows:
        state, why = "empty", None
    conn.execute(
        """INSERT INTO text_state (file_id, sha256, state, why, parts_read, parts_total, chars,
               source, version, attempts, indexed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            file_id,
            sha256,
            state,
            why,
            len(rows) if parts is not None else None,
            parts.total if parts is not None else None,
            parts.chars if parts is not None else 0,
            parts.source if parts is not None else None,
            VERSION,
            attempts,
            _now(),
        ),
    )
    if state not in INDEXED or marker is None:
        return 0
    for kind, number, found in rows:
        cur = conn.execute(
            "INSERT OR IGNORE INTO text_parts (file_id, kind, number) VALUES (?, ?, ?)",
            (file_id, kind, number),
        )
        if cur.rowcount != 1 or cur.lastrowid is None:
            continue
        conn.execute(
            "INSERT INTO text_marks (rowid, m) VALUES (?, ?)",
            (cur.lastrowid, " ".join(marker.marks(found))),
        )
    return len(rows)


def excluded(row: FileRow, config: Config) -> str | None:
    """Why ``row``'s text may not be indexed with this configuration, or ``None``."""
    if row.status.value not in FILED or row.duplicate_of is not None:
        return "not_filed"
    names = {row.original_name, row.current_name}
    allow = config.sensitive.allow_names
    if any(sensitive_name(n, allow) for n in names):
        return "sensitive_name"
    if any(withheld_by_config(n, config.never_send) for n in names):
        return "never_send"
    text = config.search.text
    if any(withheld_by_config(n, text.exclude) for n in names):
        return "exclude"
    if text.excludes_category(row.category) or text.excludes_category(row.review_category):
        return "category"  # in review, the category the AI suggested counts too
    return None


def unindexed(ctx: FileContext) -> tuple[State, str | None]:
    """What to record for a file whose context holds nothing to index. A file kept out
    (a secret found in it, a name or setting) is ``excluded`` with no reason: the
    database never says which filed file holds something that looked like a secret."""
    meta = ctx.metadata
    if ctx.sensitive or meta.content == WITHHELD:
        return "excluded", None
    if ctx.is_unit:
        return "none", "folder"
    if meta.extraction_error:
        slow = "longer than" in meta.extraction_error
        return "unreadable", "time_cap" if slow else "damaged"
    if meta.ocr_error:
        return "unreadable", "ocr_failed"  # tried again later (``RETRY_DAYS``)
    if meta.content == "no extractor for this format":
        return "none", "no_extractor"
    return "empty", None


def _state_of(parts: TextParts) -> tuple[State, str | None]:
    return ("full", None) if parts.complete else ("partial", parts.why)


def purge(store: Store, config: Config) -> int:
    """Delete the text of files a newer configuration excludes (a ``never_send`` or
    ``exclude`` pattern added since); returns how many."""
    rows = store.conn.execute(
        "SELECT file_id FROM text_state WHERE state IN ('full', 'partial')"
    ).fetchall()
    found = store.files_by_ids([int(r[0]) for r in rows])
    removed = 0
    for file_id, row in found.items():
        why = excluded(row, config)
        if why is not None and why != "not_filed":
            _record(store, file_id, row.sha256, "excluded")
            removed += 1
    return removed


def rules_print(config: Config) -> str:
    """A hash of every setting that decides what may be indexed."""
    text = config.search.text
    rules = [
        sorted(config.never_send),
        sorted(text.exclude),
        sorted(c.casefold() for c in text.exclude_categories),
        sorted(config.sensitive.allow_names),
        config.sensitive.detect_secrets,
        sensitive_rules.RULES_VERSION,  # built-in names a newer flib calls sensitive
        SCHEME,
    ]
    return hashlib.sha256(json.dumps(rules, ensure_ascii=False).encode()).hexdigest()


def follow_rules(store: Store, config: Config) -> int:
    """When those settings changed since the index last looked: delete the text of files
    they now exclude, and forget which were excluded, so each is looked at again (one
    read; a pattern needs no read). Otherwise nothing, at the cost of one query."""
    current = rules_print(config)
    if store.meta(RULES) == current:
        return 0
    store.conn.execute("DELETE FROM text_state WHERE state = 'excluded'")
    removed = purge(store, config)
    store.set_meta(RULES, current)
    return removed


# --- after a run, and the backfill --------------------------------------------------------


@dataclass(slots=True)
class TextReport:
    indexed: int = 0
    """Files whose text was indexed."""
    parts: int = 0
    recorded: int = 0
    """Files recorded with nothing to index (excluded, no text, unreadable...)."""
    removed: int = 0
    """Files whose text was deleted because the configuration now excludes them."""
    pending: int = 0
    """Filed files still to read (``flib reindex``)."""
    cloud_only: int = 0
    locked: int = 0
    changed: int = 0
    missing: int = 0
    secret: int = 0
    later: int = 0
    """Read, but left to be read again with OCR (``--no-ocr``)."""
    skipped: str | None = None
    """Why nothing was indexed: ``key_missing``, ``key_unreadable``, ``sqlite``, ``error``."""
    detail: str | None = None
    timed_out: bool = False
    stopped: bool = False
    """The index was deleted or made again by another flib meanwhile: nothing more written."""
    estimate_seconds: float = 0.0
    """``--simulate``: a rough time for what is pending."""


def note_skip(store: Store, why: str | None) -> None:
    """Remember why the last run indexed nothing (``None``: it did)."""
    if not has_tables(store):
        return
    if why is None:
        store.conn.execute("DELETE FROM meta WHERE key = ?", (SKIPPED,))
    else:
        store.set_meta(SKIPPED, json.dumps({"at": _now(), "why": why}))


def last_skip(store: Store) -> str | None:
    raw = store.meta(SKIPPED)
    if raw is None:
        return None
    try:
        return str(json.loads(raw)["why"])
    except (ValueError, KeyError, TypeError):
        return None


def open_index(store: Store, *, create_key: bool) -> tuple[Marker | None, str | None]:
    """The marker to index with, or why there is none (``TextReport.skipped``)."""
    if supported() is not None:
        return None, "sqlite"
    try:
        key = load_key(create=create_key)
    except KeyUnavailableError as exc:
        return None, f"key_{exc.reason}"
    return prepare(store, key), None


def text_after_run(
    config: Config, store: Store, contexts: Sequence[FileContext], trigger: RunTrigger
) -> TextReport | None:
    """Index the files this run filed, then read older ones for ``backfill_seconds``.

    Never raises: the files are filed already, and what was missed is picked up later.
    A scheduled run never creates the key (nor asks the Keychain anything but to read
    it): without one, it indexes nothing and says why in ``flib status``.
    """
    if not config.search.text.enabled:
        return None
    try:
        report = _after_run(config, store, contexts, trigger)
    except Exception as exc:  # the files are filed; never fail the run for this
        log.warning("search inside files: indexing failed, retried later: %s", exc)
        report = TextReport(skipped="error", detail=f"{type(exc).__name__}: {exc}"[:200])
    with contextlib.suppress(sqlite3.Error):
        note_skip(store, report.skipped)
    return report


def _after_run(
    config: Config, store: Store, contexts: Sequence[FileContext], trigger: RunTrigger
) -> TextReport:
    marker, problem = open_index(store, create_key=not trigger.automatic)
    if marker is None:
        return TextReport(skipped=problem)
    report = TextReport()
    with store.transaction():
        report.removed = follow_rules(store, config)
    for start in range(0, len(contexts), BATCH_FILES):
        with store.transaction():
            for ctx in contexts[start : start + BATCH_FILES]:
                _index_context(store, config, marker, ctx, report)
    report.pending = pending_count(store)
    return report


def trickle(
    config: Config,
    trigger: RunTrigger,
    lock: Callable[[], AbstractContextManager[object]],
) -> TextReport | None:
    """After a run, with the instance lock released: read older files for
    ``search.text.backfill_seconds`` (10 at most in watch mode), taking ``lock`` only to
    write each batch, so a run or the interface is never held up for the reads. Gives
    way at once to another flib holding the lock. Never raises."""
    seconds = config.search.text.backfill_seconds
    if trigger is RunTrigger.WATCH:
        seconds = min(seconds, WATCH_BACKFILL_SECONDS)
    if not config.search.text.enabled or seconds <= 0:
        return None
    from file_librarian.lock import AlreadyRunningError

    try:
        with Store.open(config.database) as store:
            with lock():
                marker, _ = open_index(store, create_key=False)
            if marker is None:
                return None
            return backfill(config, store, marker, seconds=seconds, lock=lock)
    except AlreadyRunningError:
        return None
    except Exception as exc:  # the run is done; this is only a head start for later
        log.warning("search inside files: reading older files stopped: %s", exc)
        return None


def _index_context(
    store: Store, config: Config, marker: Marker, ctx: FileContext, report: TextReport
) -> None:
    row = store.file_by_sha256(ctx.sha256)
    if row is None or row.status.value not in FILED or row.duplicate_of is not None:
        return
    if excluded(row, config) is not None:
        _record(store, row.id, row.sha256, "excluded")
        report.recorded += 1
        return
    if ctx.indexable is not None:
        state, reason = _state_of(ctx.indexable)
        report.parts += _record(
            store, row.id, row.sha256, state, reason, parts=ctx.indexable, marker=marker
        )
        report.indexed += 1
        return
    state, reason = unindexed(ctx)
    _record(store, row.id, row.sha256, state, reason)
    report.recorded += 1


_WAIT = " ".join(f"WHEN {n} THEN {days}" for n, days in enumerate(RETRY_DAYS, start=1))
_PENDING = f"""FROM files f LEFT JOIN text_state s ON s.file_id = f.id
    WHERE f.status IN ('organized', 'review') AND f.duplicate_of IS NULL
      AND (s.file_id IS NULL OR s.sha256 != f.sha256 OR s.version < ?
           OR (s.state = 'unreadable' AND s.why IN ('ocr_failed', 'time_cap')
               AND s.attempts <= {len(RETRY_DAYS)}
               AND julianday('now') - julianday(s.indexed_at)
                   >= CASE s.attempts {_WAIT} ELSE 0 END))"""


def pending_rows(store: Store) -> list[FileRow]:
    """Filed files with nothing recorded for their content and this version. One query:
    whether the configuration excludes one is decided when it is read (no file is
    read for that), and a change of those settings is ``follow_rules``'s."""
    rows = store.conn.execute(f"SELECT f.* {_PENDING} ORDER BY f.id", (VERSION,))
    return [FileRow.from_row(r) for r in rows]


def pending_count(store: Store) -> int:
    return int(store.conn.execute(f"SELECT COUNT(*) {_PENDING}", (VERSION,)).fetchone()[0])


ESTIMATE_SECONDS = {".pdf": 0.2, "image": 0.5, "office": 0.05}


def _estimate(rows: Sequence[FileRow], *, ocr: bool) -> float:
    from file_librarian.extractors.visual import is_image

    total = 0.0
    for row in rows:
        ext = row.current_path.suffix.lower()
        if ext == ".pdf":
            total += ESTIMATE_SECONDS[".pdf"]
        elif is_image(row.current_path):
            total += ESTIMATE_SECONDS["image"] if ocr else 0.0
        elif ext in (".docx", ".pptx", ".xlsx", ".docm", ".pptm", ".xlsm"):
            total += ESTIMATE_SECONDS["office"]
        else:
            total += 0.01
    return total


def backfill(
    config: Config,
    store: Store,
    marker: Marker | None,
    *,
    seconds: float | None = None,
    limit: int | None = None,
    ocr: bool = True,
    simulate: bool = False,
    locked: bool = False,
    lock: Callable[[], AbstractContextManager[object]] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> TextReport:
    """Read the filed files not indexed yet, on this Mac, and index them.

    Each file is read only if it is on this Mac (never one that exists only in iCloud),
    still at its recorded path and of the recorded content (its hash); then exactly as
    a run reads it (``context.build_context_safely``, with the file's original name too),
    so the sensitive, ``never_send`` and secret rules hold, up to
    ``search.text.max_pages`` pages and ``DEEP_READ_SECONDS``. No provider is called.

    Files are read without the instance lock, ``BATCH_FILES`` or ``BATCH_SECONDS`` at a
    time; ``lock`` (a context manager factory) is held only to write each batch, after
    checking that each row is still the one read. ``locked``: the caller holds it (a
    run). Resumable: the state is per file.
    """
    rows = pending_rows(store)
    report = TextReport()
    if simulate:
        report.pending = len(rows)
        report.estimate_seconds = _estimate(rows, ocr=ocr and config.ocr.enabled)
        return report
    if marker is None:
        raise ValueError("backfill needs the index's key")
    deadline = None if seconds is None else time.monotonic() + seconds
    deep = _deep_config(config, ocr=ocr)
    todo = rows if limit is None else rows[:limit]
    done = 0
    batch: list[tuple[FileRow, _Read]] = []
    started = time.monotonic()
    for row in todo:
        if deadline is not None and time.monotonic() >= deadline:
            report.timed_out = True
            break
        batch.append((row, _read(row, config, deep, ocr=ocr)))
        done += 1
        if len(batch) >= BATCH_FILES or time.monotonic() - started >= BATCH_SECONDS:
            if not _write_batch(store, config, marker, batch, report, locked=locked, lock=lock):
                break
            batch, started = [], time.monotonic()
            if progress is not None:
                progress(done, len(todo))
    if batch and not report.stopped:
        _write_batch(store, config, marker, batch, report, locked=locked, lock=lock)
        if progress is not None:
            progress(done, len(todo))
    report.pending = pending_count(store)
    return report


def _deep_config(config: Config, *, ocr: bool) -> Config:
    pages = min(max(config.ocr.max_pages, DEEP_OCR_PAGES), 20)
    settings = config.ocr.model_copy(
        update={"enabled": config.ocr.enabled and ocr, "max_pages": pages}
    )
    return config.model_copy(update={"ocr": settings})


@dataclass(slots=True)
class _Read:
    outcome: Literal[
        "context", "cloud_only", "missing", "locked", "changed", "excluded", "unit", "skip"
    ]
    context: FileContext | None = None
    why: str | None = None


def _read(row: FileRow, config: Config, deep: Config, *, ocr: bool) -> _Read:
    import os

    from file_librarian.context import build_context_safely
    from file_librarian.extractors import extractor_for
    from file_librarian.extractors.base import page_limit
    from file_librarian.extractors.visual import is_image
    from file_librarian.hashing import check_content
    from file_librarian.reconcile import in_cloud_only
    from file_librarian.scanner import Candidate

    why = excluded(row, config)
    if why is not None:
        return _Read("excluded", why=why)
    if row.is_unit:
        return _Read("unit")
    path = row.current_path
    if in_cloud_only(path):
        return _Read("cloud_only")
    try:
        st = os.lstat(path)
    except OSError:
        return _Read("missing")
    readable_later = is_image(path) or path.suffix.lower() == ".pdf"
    if extractor_for(path) is None and not readable_later:
        return _Read("context", FileContext(path, row.sha256, st.st_size, path.suffix.lower(),
            metadata=_no_extractor()))  # fmt: skip
    same = check_content(path, row.sha256)
    if same is None:
        return _Read("locked")
    if not same:
        return _Read("changed")
    candidate = Candidate(
        path=path,
        sha256=row.sha256,
        size_bytes=row.size_bytes if row.size_bytes is not None else st.st_size,
        mtime=st.st_mtime,
        is_unit=False,
        mtime_ns=st.st_mtime_ns,
        created=float(getattr(st, "st_birthtime", st.st_mtime)),
        inode=st.st_ino,
    )
    with page_limit(config.search.text.max_pages):
        ctx = build_context_safely(
            candidate, deep, also_named=(row.original_name,), seconds=DEEP_READ_SECONDS
        )
    if not ocr and ctx.indexable is None and readable_later and not ctx.sensitive:
        return _Read("skip")  # read again with OCR some other time
    return _Read("context", ctx)


def _no_extractor() -> FileMetadata:

    return FileMetadata(content="no extractor for this format")


def _write_batch(
    store: Store,
    config: Config,
    marker: Marker,
    batch: list[tuple[FileRow, _Read]],
    report: TextReport,
    *,
    locked: bool,
    lock: Callable[[], AbstractContextManager[object]] | None,
) -> bool:
    """Write one batch; ``False`` (and ``report.stopped``) when the index it was read for
    is gone (``IndexChangedError``)."""
    try:
        if locked or lock is None:
            _write(store, config, marker, batch, report)
        else:
            with lock():
                _write(store, config, marker, batch, report)
    except IndexChangedError:
        report.stopped = True
        return False
    return True


class IndexChangedError(Exception):
    """The marks table is gone, or was made again with another key (``flib reindex
    --forget-text`` and a run meanwhile): the batch read for it is not written."""


def _write(
    store: Store,
    config: Config,
    marker: Marker,
    batch: list[tuple[FileRow, _Read]],
    report: TextReport,
) -> None:
    with store.transaction():
        # Under the lock: the index this batch was read for must still be the one there.
        if not has_marks(store) or store.meta(KEY_CHECK) != marker.check():
            raise IndexChangedError
        sweep(store)
        current = store.files_by_ids([row.id for row, _ in batch])
        for row, read in batch:
            now = current.get(row.id)
            if now is None or now.sha256 != row.sha256 or now.current_path != row.current_path:
                continue  # it changed while it was read: the next pass takes it
            if excluded(now, config) == "not_filed":
                continue  # undone, missing or sensitive meanwhile: nothing to record
            if read.outcome == "cloud_only":
                report.cloud_only += 1
            elif read.outcome == "locked":
                report.locked += 1
            elif read.outcome == "missing":
                report.missing += 1
            elif read.outcome == "skip":
                report.later += 1
            elif read.outcome == "changed":
                _record(store, row.id, row.sha256, "unreadable", "changed")
                report.changed += 1
            elif read.outcome == "unit":
                _record(store, row.id, row.sha256, "none", "folder")
                report.recorded += 1
            elif excluded(now, config) is not None or read.outcome == "excluded":
                _record(store, row.id, row.sha256, "excluded")
                report.recorded += 1
            else:
                ctx = read.context
                if ctx is None:
                    continue
                if ctx.indexable is not None:
                    state, reason = _state_of(ctx.indexable)
                    report.parts += _record(
                        store, row.id, row.sha256, state, reason, parts=ctx.indexable,
                        marker=marker,
                    )  # fmt: skip
                    report.indexed += 1
                else:
                    state, reason = unindexed(ctx)
                    _record(store, row.id, row.sha256, state, reason)
                    report.recorded += 1
                    if ctx.sensitive:
                        report.secret += 1


# --- forgetting --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Forgotten:
    files: int
    """Files whose text was indexed."""
    key: Literal["deleted", "none", "failed"]
    """``failed``: the Keychain could not be changed (locked); the key is still there."""
    log_emptied: bool
    """False: another process kept reading the database, so its write-ahead log could
    not be emptied, and may still hold marks until the next checkpoint."""


def forget(store: Store) -> Forgotten:
    """Delete everything the index holds and the key: the rows, the marks table, the
    Keychain item; then overwrite what was freed (``secure_delete``), rebuild the file
    (``VACUUM``) and empty the write-ahead log (for up to ``CHECKPOINT_SECONDS`` while
    another process reads), so no mark is left in ``library.db`` or its ``-wal``."""
    conn = store.conn
    count = 0
    conn.execute("PRAGMA secure_delete = ON")
    if has_tables(store):
        with store.transaction():
            count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM text_state WHERE state IN ('full', 'partial')"
                ).fetchone()[0]
            )
            conn.execute("DELETE FROM text_state")
            conn.execute("DELETE FROM text_gone")
            conn.execute("DELETE FROM meta WHERE key IN (?, ?, ?)", (KEY_CHECK, SKIPPED, RULES))
            if has_marks(store):
                conn.execute("DROP TABLE text_marks")
    key: Literal["deleted", "none", "failed"]
    try:
        key = "deleted" if forget_key() else "none"
    except keychain.KeychainError:
        key = "failed"
    conn.execute("VACUUM")
    return Forgotten(count, key, checkpoint(store, CHECKPOINT_SECONDS))


# --- searching ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TextQuery:
    """What ``search`` needs to match words in the text: the marker and the rules."""

    marker: Marker
    config: Config
    cut: list[str] = field(default_factory=list)
    """Words of the last search that were on too many parts to match them all (``match``)."""


@dataclass(slots=True)
class FileMatch:
    """Where a file's text holds the query's words."""

    words: set[int] = field(default_factory=set)
    """Indexes of the query words found in the text."""
    exact: set[int] = field(default_factory=set)
    """Of those, found as the word itself (not only through a singular)."""
    parts: dict[tuple[str, int], set[int]] = field(default_factory=dict)
    """Each part that holds a query word, and which."""

    def where(self) -> list[tuple[str, int]]:
        """The parts holding every word found in the text, else any of them; in order."""
        full = [p for p, found in self.parts.items() if found >= self.words]
        return sorted(full or self.parts, key=lambda p: (p[1], p[0]))

    def one_part(self) -> bool:
        return any(found >= self.words for found in self.parts.values())


def _token_parts(store: Store, token: str) -> list[tuple[int, str, int]]:
    """The parts holding ``token``, oldest first, at most ``MAX_PARTS_PER_MARK`` + 1 (one
    more than kept tells the caller the list was cut short)."""
    rows = store.conn.execute(
        """SELECT p.file_id, p.kind, p.number FROM text_marks
           JOIN text_parts p ON p.id = text_marks.rowid
           WHERE text_marks MATCH ? ORDER BY text_marks.rowid LIMIT ?""",
        (f'"{token}"', MAX_PARTS_PER_MARK + 1),
    )
    return [(int(r[0]), str(r[1]), int(r[2])) for r in rows]


def match(
    store: Store, marker: Marker, query: Sequence[str], cut: list[str] | None = None
) -> dict[int, FileMatch]:
    """For each file whose text holds at least one of ``query``'s words: where. A word on
    more than ``MAX_PARTS_PER_MARK`` parts matches only the oldest of them, and is added
    to ``cut``: files with it may be missing, and "and N more" may count too few."""
    found: dict[int, FileMatch] = {}
    for index, word in enumerate(query):
        tokens = [(marker.exact(word), True)]
        tokens += [(other, False) for other in marker.variants(word)]
        for token, whole in tokens:
            parts = _token_parts(store, token)
            if len(parts) > MAX_PARTS_PER_MARK:
                parts = parts[:MAX_PARTS_PER_MARK]
                if cut is not None and word not in cut:
                    cut.append(word)
            for file_id, kind, number in parts:
                hit = found.setdefault(file_id, FileMatch())
                hit.words.add(index)
                if whole:
                    hit.exact.add(index)
                hit.parts.setdefault((kind, number), set()).add(index)
    return found


def states(store: Store, file_ids: Sequence[int]) -> dict[int, tuple[str, int | None, int | None]]:
    """``file_id -> (state, parts read, parts total)``."""
    out: dict[int, tuple[str, int | None, int | None]] = {}
    for start in range(0, len(file_ids), 500):
        chunk = list(file_ids[start : start + 500])
        rows = store.conn.execute(
            "SELECT file_id, state, parts_read, parts_total FROM text_state "  # noqa: S608
            f"WHERE file_id IN ({', '.join('?' * len(chunk))})",
            chunk,
        )
        out.update((int(r[0]), (str(r[1]), r[2], r[3])) for r in rows)
    return out


def for_search(
    config: Config, store: Store, *, key: Callable[[], bytes] | None = None
) -> tuple[TextQuery | None, str | None]:
    """The text query for ``flib search``, or ``None`` and a reason code: ``off``,
    ``sqlite``, ``empty``, ``key_missing``, ``key_unreadable``, ``key_malformed``,
    ``other_key`` (and ``key_<reason>`` for any other reason ``key`` gives). It never
    creates the key or writes anything.

    ``key``: how to get the key, once every check that needs no Keychain has passed;
    raises ``KeyUnavailableError``. By default ``load_key(create=False)``; the interface
    passes its own, which never waits on a dialog (``ui.views.TextKey``)."""
    if not config.search.text.enabled:
        return None, "off"
    if supported() is not None:
        return None, "sqlite"
    if not has_tables(store) or not has_marks(store):
        return None, "empty"
    indexed = store.conn.execute(
        "SELECT 1 FROM text_state WHERE state IN ('full', 'partial') LIMIT 1"
    ).fetchone()
    if indexed is None:
        return None, "empty"
    try:
        secret = load_key(create=False) if key is None else key()
    except KeyUnavailableError as exc:
        return None, f"key_{exc.reason}"
    marker = Marker(secret)
    if store.meta(KEY_CHECK) != marker.check():
        return None, "other_key"
    return TextQuery(marker, config), None


# --- counts (flib status, flib doctor) -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Counts:
    by_state: dict[str, int]
    parts: int
    chars: int
    pending: int | None
    skipped: str | None

    @property
    def indexed(self) -> int:
        return self.by_state.get("full", 0) + self.by_state.get("partial", 0)


def counts(store: Store, config: Config | None = None) -> Counts | None:
    """How much is indexed (counts only, never a word or a mark); ``None`` before 0024."""
    if not has_tables(store):
        return None
    by_state = {
        str(s): int(n)
        for s, n in store.conn.execute("SELECT state, COUNT(*) FROM text_state GROUP BY state")
    }
    parts = int(store.conn.execute("SELECT COUNT(*) FROM text_parts").fetchone()[0])
    chars = int(
        store.conn.execute(
            "SELECT COALESCE(SUM(chars), 0) FROM text_state WHERE state IN ('full', 'partial')"
        ).fetchone()[0]
    )
    pending = None if config is None else pending_count(store)
    return Counts(by_state, parts, chars, pending, last_skip(store))


def file_state(store: Store, file_id: int) -> dict[str, object] | None:
    """What the index holds for one file, in numbers (``flib inspect``)."""
    if not has_tables(store):
        return None
    row = store.conn.execute(
        """SELECT state, why, parts_read, parts_total, chars, source, indexed_at,
                  (SELECT MIN(number) FROM text_parts WHERE file_id = ?),
                  (SELECT MAX(number) FROM text_parts WHERE file_id = ?),
                  (SELECT MIN(kind) FROM text_parts WHERE file_id = ?)
           FROM text_state WHERE file_id = ?""",
        (file_id, file_id, file_id, file_id),
    ).fetchone()
    if row is None:
        return None
    return {
        "state": row[0],
        "why": row[1],
        "parts_read": row[2],
        "parts_total": row[3],
        "chars": row[4],
        "source": row[5],
        "indexed_at": row[6],
        "first": row[7],
        "last": row[8],
        "kind": row[9],
    }
