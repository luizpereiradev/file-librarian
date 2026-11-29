"""Add the suggested category from Review, and move the file there (#155).

A file in review because the AI chose a category that is not set up ("Category not
set up: suggested Recipes") can be filed in it from the Review page: the category
is added to the configuration file, then the file (or the group, as one run) is
moved into it. Two files change, in this order, under one hold of the instance
lock:

1. **The configuration file**, through the Settings page's own path: the new
   category is built by ``settings.new_category`` with the defaults a category added
   on that page gets (no hint, renamed with the naming pattern, no sub-folders), made
   in the text by ``config_edit``, checked by ``config.parse_config``
   (``settings.prepare``), backed up and written atomically (``settings.write_file``).
2. **The move**, through ``fix.fix_file`` / ``fix.fix_files`` (``flib fix``), with the
   configuration just written. Every move is planned (``fix.plan_fix``) before the
   file is written, so a move that cannot be done refuses the whole action with
   nothing written; one that fails after the write (a race) is said, with the
   category kept.

**The name is never taken from the request.** The server reads it from its own
index record of the file (``review_category``, the model's words: a document can
steer them) and judges it here (``judge``) as the Settings page judges a typed name,
and stricter: never cleaned up into something else, never close to an existing
category or one of flib's own folders, never over something in the library that is
not a plain folder. A suggestion that fails is not offered; the card says why. The
confirmation page has no field for the name: the name is fixed to the suggestion, so
the request carries no name to forge (another name is the Settings page's job).

Each form carries the file's pin (or the group's) and the configuration file's pin;
both are checked again under the lock. A run holding the lock, the file or the group
changed since, the configuration file changed since: refused, nothing written.
"""

from __future__ import annotations

import hashlib
import itertools
import logging
import os
import sqlite3
import unicodedata
from dataclasses import dataclass, replace
from http import HTTPStatus
from pathlib import Path

from file_librarian.config import Config, ConfigError, folder_key
from file_librarian.config_edit import Append, EditError
from file_librarian.db.store import FileRow, Store
from file_librarian.fix import FixError, FixItem, fix_file, fix_files, plan_fix
from file_librarian.i18n import Msg, t
from file_librarian.locales import LOCALES
from file_librarian.models import FileStatus, ReviewReason
from file_librarian.onboarding import display_path
from file_librarian.ui import actions, settings
from file_librarian.ui.actions import (
    SENSITIVE,
    STALE,
    STALE_GROUP,
    Group,
    Malformed,
    Outcome,
    Refused,
)
from file_librarian.ui.markup import Markup, csrf_field, el, join, layout
from file_librarian.ui.views import (
    BadRequest,
    Page,
    Unreadable,
    filename,
    folder,
    message,
    one_choice,
    query_params,
    read_index,
    sentence,
    shown,
)

log = logging.getLogger(__name__)

ROUTE = "/review/new-category"
"""The confirmation page (GET) and the action (POST)."""
OFFERED = frozenset({ReviewReason.UNKNOWN_CATEGORY})
"""The review reasons whose suggestion may be added: the AI chose a category that is not
set up. (A low-confidence suggestion names a configured category; a removed category
was removed on purpose.)"""
DEFAULTS = {"new.rename": ["1"], "new.layout": ["none"]}
"""What the Settings page's "Add a category" sends when only a name is typed."""
MAX_COUNTED = 1000
"""Items counted in an existing folder of that name; more are said as this many."""
NO_PATH = t("review.new.why.no_path")
STALE_SETTINGS = t("review.new.stale_settings")
NO_LONGER = t("review.new.no_longer")


# --- the judgement ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Proposal:
    """The suggestion can be added: what would be written, checked, not yet written."""

    name: str
    """The category to add: the suggestion, in the composed Unicode form the parser keeps."""
    snap: settings.Snapshot
    """The configuration file as read; its pin goes in the form."""
    ready: settings.Prepared
    """Its new text and configuration, as ``parse_config`` took them."""
    folder: Path
    """Where the files go: ``output_root/<name>``."""
    holds: int | None
    """Items already in that folder; ``None``: there is no such folder yet."""


@dataclass(frozen=True, slots=True)
class NotOffered:
    """The suggestion cannot be added from here; ``why`` says so in a sentence."""

    why: str


PUNCTUATION = frozenset("-&'+(),")
"""The ASCII punctuation a name the model wrote may hold, besides single spaces."""
ASCII_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _allowed(c: str) -> bool:
    """One character of a name the model wrote: by an allow-list, never a deny-list. A
    letter only when it is an ASCII letter, or one with accents on it: its decomposed
    form (NFD) is an ASCII letter followed by combining marks only (ç ã é ú ü ñ pass:
    Saúde, Educação, Café). Every other letter is refused, also Latin ones that look like
    another (the dotless i, the long s, the Latin iota, the f with a hook, the d and o with a
    stroke, eth, kra) and those that are no ASCII letter
    with an accent (ß, æ, œ, ĳ): such a name can still be added on the Settings page."""
    if c in PUNCTUATION or c == " " or "0" <= c <= "9":
        return True
    decomposed = unicodedata.normalize("NFD", c)
    return decomposed[0] in ASCII_LETTERS and all(unicodedata.combining(m) for m in decomposed[1:])


def plain(name: str) -> bool:
    """A name the model wrote that a person reads as what it is: only ASCII letters (with
    accents or not), ASCII digits, single spaces and ``- & ' + ( ) ,``, starting with a
    letter or digit and ending with one or a closing parenthesis. Nothing invisible,
    blank-rendering, of another script or of a look-alike letter can pass, by
    construction."""
    if not name or not all(_allowed(c) for c in name) or "  " in name:
        return False
    return name[0].isalnum() and (name[-1].isalnum() or name[-1] == ")")


TWINS = str.maketrans({"0": "o", "1": "l", "i": "l"})
"""Characters a reader takes for one another once case is folded: ``0``/``o``, and
``1``/``I``/``l`` (``i``, since ``I`` folds to it): ``0ther``, ``BiIls`` and ``Bi11s``
are twins of ``Other`` and ``Bills``."""


def _looks(name: str) -> str:
    """How alike two names look to a person: compatibility forms folded, accents dropped,
    case folded, every space and punctuation mark dropped, and the digits and letters a
    reader confuses made one (``TWINS``): ``Finance.``, ``Fin ance``, ``Finança``,
    ``F1nance`` and ``0ther`` are all twins of a category spelled the plain way."""
    decomposed = unicodedata.normalize("NFKD", name)
    kept = "".join(c for c in decomposed if c.isalnum() and not unicodedata.combining(c))
    return kept.casefold().translate(TWINS)


def _reserved() -> list[tuple[str, str]]:
    """flib's own folders in every language it speaks, with why each is refused: a
    change of language later must never find a category of that name."""
    found = []
    for locale in LOCALES.values():
        found.append((locale.review_folder, "review.new.why.review_folder"))
        found.append((locale.duplicates_folder, "review.new.why.duplicates_folder"))
    return found


def judge(
    running: Config,
    path: Path | None,
    suggested: str | None,
    *,
    snap: settings.Snapshot | None = None,
) -> Proposal | NotOffered:
    """Whether ``suggested`` (from the index, never from a request) can be added as a
    category of the configuration file at ``path``: the Settings page's checks of a typed
    name (its length, no invisible character, the configuration's own rules by
    ``parse_config``), plus: nothing cleaned up into another name, nothing that looks
    like an existing category or flib's own folders, nothing in the library of that name
    that is not a plain folder. ``snap``: the file as already read (under the lock).
    Reads only."""
    if not suggested:
        return NotOffered(t("review.new.why.rules", problem="?"))
    if path is None:
        return NotOffered(NO_PATH)
    snap = settings.read(path) if snap is None else snap
    if snap.config is None or snap.raw is None:
        return NotOffered(t("review.new.why.file", problem=sentence(snap.problem or "")))
    config = snap.config
    if len(suggested) > settings.MAX_NAME:
        return NotOffered(t("review.new.why.too_long", limit=settings.MAX_NAME))
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in suggested):
        return NotOffered(t("review.new.why.invisible"))
    name = unicodedata.normalize("NFC", suggested)
    if not plain(name):
        return NotOffered(t("review.new.why.characters"))
    try:
        edits = settings.new_category({"new.name": [suggested], **DEFAULTS})
    except Refused as exc:  # the Settings page's own refusal of the typed name
        return NotOffered(exc.outcome.text)
    if [e.value.get("name") for e in edits if isinstance(e, Append)] != [name]:
        return NotOffered(t("review.new.why.trimmed"))  # cleaned up into another name
    key = _looks(name)
    for category in [*config.categories, *running.categories]:
        if _looks(category.name) == key:
            return NotOffered(t("review.new.why.like_category", category=shown(category.name)))
    for special, why in (
        (config.review_folder, "review.new.why.review_folder"),
        (config.duplicates_folder, "review.new.why.duplicates_folder"),
        (running.review_folder, "review.new.why.review_folder"),
        (running.duplicates_folder, "review.new.why.duplicates_folder"),
        *_reserved(),
    ):
        if _looks(special) == key:
            return NotOffered(t(why))
    try:
        ready = settings.prepare(snap, settings.categories_edit(snap.raw, config, edits), running)
    except settings.Unsaved as exc:
        cause = exc.__cause__
        if isinstance(cause, ConfigError):
            return NotOffered(t("review.new.why.rules", problem=settings.invalid(cause)))
        if isinstance(cause, EditError):
            return NotOffered(t("review.new.why.layout"))
        return NotOffered(exc.outcome.text)  # another database
    target = ready.config.output_root / name
    holds = _holds(target)
    if isinstance(holds, NotOffered):
        return holds
    return Proposal(name, snap, ready, _on_disk(target) if holds is not None else target, holds)


def _on_disk(target: Path) -> Path:
    """The folder as it is spelled on disk: on a volume that ignores case, a folder
    ``recipes`` already there is where ``Recipes`` goes, and the page names it so."""
    try:
        with os.scandir(target.parent) as entries:
            for entry in entries:
                if folder_key(entry.name) == folder_key(target.name):
                    return target.parent / entry.name
    except OSError:
        pass
    return target


def _holds(target: Path) -> int | NotOffered | None:
    """How many items the folder ``target`` already holds (``None``: no such folder);
    refused when something else has its name (a link, a file) or it cannot be read."""
    if not os.path.lexists(target):
        return None
    if target.is_symlink() or not target.is_dir():
        return NotOffered(t("review.new.why.not_a_folder"))
    try:
        with os.scandir(target) as entries:
            found = (e for e in entries if e.name != ".DS_Store")
            return sum(1 for _ in itertools.islice(found, MAX_COUNTED))
    except OSError:
        return NotOffered(t("review.new.why.unreadable_folder"))


def offer(running: Config, path: Path | None, group: Group) -> Proposal | NotOffered | None:
    """What the Review page offers a group: a proposal, why not, or nothing (the group's
    suggestion is configured, or it is in review for another reason)."""
    if group.reason not in OFFERED or not group.suggested or group.target(running) is not None:
        return None
    return judge(running, path, group.suggested)


# --- the confirmation page -------------------------------------------------------------


def _card(*parts: Markup | None) -> Markup:
    return el("section", *parts, class_="confirm-card")


def confirm_page(running: Config, path: Path | None, csrf: str, query: str, *, secret: str) -> Page:
    """``GET /review/new-category?file=<id>`` (one file) or ``?g=<group>`` (a group, at
    most ``actions.BULK_CAP``): exactly what will happen, then the button. Reads only."""
    params = query_params(query, frozenset({"file", "g"}))
    file, key = one_choice(params, "file"), one_choice(params, "g")
    if (file is None) == (key is None):
        raise BadRequest
    file_id: int | None = None
    try:
        if file is not None:
            file_id = actions.an_id({"file": [file]}, "file")
        else:
            key = actions.a_group(key)
    except Malformed as exc:
        raise BadRequest from exc
    heading = t("nav.review")
    try:
        found = _read(running, secret, file_id, key)
    except Unreadable as exc:
        main = _card(el("h1", heading), message(_unreadable(exc), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(heading, "review", main, csrf)
    if found is None:
        gone = t("review.new.file_gone") if file is not None else t("review.group_gone")
        return _stop(heading, gone, csrf)
    rows, suggested, missing, capped = found
    if (now := _configured(running, suggested)) is not None:
        return _stop(heading, t("review.new.now_set_up", name=shown(now)), csrf, error=False)
    verdict = judge(running, path, suggested)
    if isinstance(verdict, NotOffered):
        return _stop(heading, t("review.new.refused", why=verdict.why), csrf)
    name, count = shown(verdict.name), len(rows)
    title = t("review.new.title", name=name, count=count)
    hidden = (
        [("file", str(rows[0].id)), ("pin", actions.file_pin(rows[0]))]
        if file is not None
        else [
            ("g", str(key)),
            ("ids", ",".join(str(r.id) for r in rows)),
            ("pin", actions.group_pin(rows)),
        ]
    )
    back = "/review" if file is not None else f"/review#g-{key}"
    form = el(
        "form",
        csrf_field(csrf),
        *(el("input", type="hidden", name=k, value=v) for k, v in hidden),
        el("input", type="hidden", name="config", value=verdict.snap.pin),
        el("a", t("common.cancel"), href=back, class_="button"),
        el(
            "button",
            t("review.new.button", name=name, count=count),
            type="submit",
            class_="primary",
        ),
        method="post",
        action=ROUTE,
        class_="confirm",
    )
    files = el(
        "ol",
        *(
            el(
                "li",
                filename(r.current_name),
                " ",
                el(
                    "span",
                    t("review.from", folder=folder(r.original_path, running)),
                    class_="where",
                ),
            )
            for r in rows
        ),
        class_="moves",
        aria_label=t("views.files"),
    )
    main = _card(
        el("h1", title),
        el("p", t("review.new.lead", name=name, count=count), class_="lead"),
        _exact(verdict),
        message(t("review.accept_missing", count=missing)) if missing else None,
        message(t("review.accept_capped", count=count)) if capped else None,
        files,
        el(
            "details",
            el("summary", t("review.new.details")),
            _facts(verdict),
            el("p", t("review.new.later"), class_="note"),
            class_="fold",
        ),
        form,
    )
    return HTTPStatus.OK, layout(title, "review", main, csrf)


def _exact(verdict: Proposal) -> Markup:
    """The category's name exactly as it is written in the file, always in view: what
    the AI wrote is what the person agrees to add, character for character."""
    # its own row, exact, in the body font: a neutral chip (a name the AI wrote is
    # added only when it is plain letters, digits and a few signs)
    exact = el("span", verdict.name, class_="chip-name")
    return el("dl", el("dt", t("review.new.fact.name")), el("dd", exact), class_="facts")


def _facts(verdict: Proposal) -> Markup:
    """What the new category gets, as the Settings page would show it (folded under
    "Details": the name is said above, always in view)."""
    where = el("bdi", shown(display_path(verdict.folder)), dir="ltr")
    if verdict.holds is None:
        place = t("review.new.fact.folder_new", folder=where)
    elif verdict.holds == 0:
        place = t("review.new.fact.folder_empty", folder=where)
    else:
        place = t("review.new.fact.folder_holds", folder=where, count=verdict.holds)
    config_file = el("bdi", shown(display_path(verdict.snap.path)), dir="ltr")
    rows = (
        (t("review.new.fact.file"), t("review.new.fact.file_value", path=config_file)),
        (t("review.new.fact.folder"), place),
        (t("review.new.fact.layout"), t("settings.layout.none")),
        (t("review.new.fact.names"), t("review.new.fact.names_value")),
        (t("review.new.fact.hint"), t("review.new.fact.hint_value")),
    )
    return el("dl", *(join(el("dt", k), el("dd", v)) for k, v in rows), class_="facts")


def _stop(heading: Msg, text: Msg, csrf: str, *, error: bool = True) -> Page:
    back = el("p", el("a", t("common.back_to_review"), href="/review", class_="button primary"))
    main = _card(el("h1", heading), message(text, error=error), back)
    return HTTPStatus.OK, layout(heading, "review", main, csrf)


def _unreadable(exc: Unreadable) -> str:
    return exc.args[0] if exc.args and isinstance(exc.args[0], str) else str(exc)


def _configured(running: Config, suggested: str) -> str | None:
    """The configured category the suggestion names now (as Accept matches it), if any."""
    return Group("", ReviewReason.UNKNOWN_CATEGORY, suggested, []).target(running)


def _read(
    running: Config, secret: str, file_id: int | None, key: str | None
) -> tuple[list[FileRow], str, int, bool] | None:
    """The rows the page would move, their suggestion, how many of the group are missing
    on disk, and whether the group has more than one round; ``None``: not in review for a
    category that is not set up (any more)."""
    if not running.database.exists():
        return None
    with read_index(running) as store:
        if file_id is not None:
            try:
                row = store.file_by_id(file_id)
            except LookupError:
                return None
            if not _waits(row) or not os.path.lexists(row.current_path):
                return None
            return [row], str(row.review_category), 0, False
        group = actions.find_group(store, secret, str(key))
    if group is None or group.reason not in OFFERED or not group.suggested or not group.batch:
        return None
    batch = group.batch
    missing = sum(1 for r in group.rows if r not in batch and not r.current_path.exists())
    return batch, group.suggested, missing, len(batch) + missing < len(group.rows)


def _waits(row: FileRow) -> bool:
    """In review because the AI chose a category that is not set up, with that name."""
    return (
        row.status is FileStatus.REVIEW
        and row.review_reason in OFFERED
        and bool(row.review_category)
    )


# --- the action ------------------------------------------------------------------------


def _config_pin(fields: dict[str, list[str]]) -> str:
    return actions.a_pin({"pin": fields.get("config", [])})


def _ids(fields: dict[str, list[str]]) -> list[int]:
    """The files the form names: ``file`` (one) or ``ids`` (a group's). Raises
    ``Malformed`` for a form the pages never send."""
    has_file, has_group = "file" in fields, "g" in fields
    if has_file == has_group:
        raise Malformed("file or g")
    if has_file:
        return [actions.an_id(fields, "file")]
    actions.a_group(actions.one(fields, "g"))
    return actions.ids(actions.one(fields, "ids") or "")


def state(running: Config, path: Path | None, fields: dict[str, list[str]]) -> str:
    """The state an exact repeat of this form is judged against (a double click): the
    configuration file's pin and the pins of the files it names, as they are now. Empty
    when there is nothing to read (no file, no index, a malformed form)."""
    try:
        wanted = _ids(fields)
    except Malformed:
        return ""
    if path is None or not running.database.exists():
        return ""
    try:
        with read_index(running) as store:
            rows = store.files_by_ids(wanted)
    except Unreadable:
        return ""
    parts = [
        settings.read(path).pin,
        *(actions.file_pin(rows[i]) if i in rows else "-" for i in wanted),
    ]
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogatepass")).hexdigest()


def add_and_move(
    running: Config, path: Path | None, fields: dict[str, list[str]], *, secret: str
) -> tuple[Outcome, Config | None]:
    """Add the suggestion of the files the form names as a category, then move them
    there. The second value is the configuration now in the file once it was written
    (the server goes on with it), ``None`` when nothing was written. Raises ``Malformed``
    (400) or ``Refused`` only while nothing is written; once the file is written every
    outcome says so."""
    wanted = _ids(fields)
    pin, config_pin = actions.a_pin(fields), _config_pin(fields)
    if path is None:
        raise Refused(t("review.new.refused", why=NO_PATH))
    written: Config | None = None
    name = ""
    try:
        with actions.writing(running) as store:
            rows, suggested = _pinned(store, fields, wanted, pin, secret)
            snap = settings.read(path)  # both pins first: what the page showed
            if snap.pin != config_pin:
                raise Refused(STALE_SETTINGS)
            if _configured(running, suggested) is not None:
                raise Refused(NO_LONGER)
            verdict = judge(running, path, suggested, snap=snap)
            if isinstance(verdict, NotOffered):
                raise Refused(t("review.new.refused", why=verdict.why))
            name, new = verdict.name, verdict.ready.config
            # Every move planned with the new configuration first: one that cannot be done
            # now refuses the whole action before anything is written.
            failed: dict[int, FixError] = {}
            for row in rows:
                try:
                    plan_fix(new, store, row.current_path, category=name, file_id=row.id)
                except FixError as exc:
                    failed[row.id] = exc
            if len(failed) == len(rows):
                first = rows[0]
                why = actions.fix_text(failed[first.id], first.current_path)
                raise Refused(t("review.new.refused", why=why))
            # 1. The configuration file: backed up, written atomically, read again just
            # before the rename (another change meanwhile: refused, nothing written).
            try:
                settings.write_file(verdict.snap.path, verdict.snap.data, verdict.ready.text)
            except Refused as exc:
                text = exc.outcome.text
                raise Refused(STALE_SETTINGS if text == settings.STALE else text) from exc
            written = new
            # 2. The move, with the configuration just written. Whatever happens now, the
            # outcome says the category was added, and the server goes on with the file.
            try:
                return _move(new, store, rows, name), written
            except sqlite3.Error:
                raise  # ``writing`` turns it into a refusal, said below
            except Exception as exc:  # no path, no text of it: its kind only
                log.warning("move after adding a category failed: %s", type(exc).__name__)
                text = t("review.new.then", why=t("review.fix_failed"))
                return Outcome(text, error=True, added=name), written
    except Refused as exc:
        if written is None:
            raise
        # Written, then the index failed (``writing`` turns its error into this): said,
        # with the category kept; the files are where the journal says.
        text = t("review.new.then", why=exc.outcome.text)
        return Outcome(text, error=True, added=name), written


def _pinned(
    store: Store, fields: dict[str, list[str]], wanted: list[int], pin: str, secret: str
) -> tuple[list[FileRow], str]:
    """The rows the form names, refused unless they are as the page showed them."""
    if "file" in fields:
        try:
            row = store.file_by_id(wanted[0])
        except LookupError as exc:
            raise Refused(actions.GONE) from exc
        if row.status is FileStatus.SENSITIVE:
            raise Refused(SENSITIVE)
        if row.status is not FileStatus.REVIEW or actions.file_pin(row) != pin:
            raise Refused(STALE)
        if not _waits(row):
            raise Refused(NO_LONGER)
        return [row], str(row.review_category)
    group = actions.find_group(store, secret, str(actions.one(fields, "g")))
    if group is None:
        raise Refused(STALE_GROUP)
    batch = group.batch
    if [r.id for r in batch] != wanted or actions.group_pin(batch) != pin:
        raise Refused(STALE_GROUP)
    if group.reason not in OFFERED or not group.suggested:
        raise Refused(NO_LONGER)
    return batch, group.suggested


def _move(new: Config, store: Store, rows: list[FileRow], name: str) -> Outcome:
    """The move, once the category is written: never raises a refusal of its own (the
    category is there now, and the outcome says so)."""
    if len(rows) == 1:
        row = rows[0]
        try:
            report = fix_file(new, store, row.current_path, category=name, file_id=row.id)
        except FixError as exc:
            why = actions.fix_text(exc, row.current_path)
            text = t("review.new.not_moved", why=why)
            return Outcome(text, error=True, name=row.current_name, added=name)
        outcome = actions.fixed(report, new, category=name, name=None)
        return replace(outcome, added=name)
    try:
        batch = fix_files(new, store, [FixItem(r.current_path, name, None, r.id) for r in rows])
    except sqlite3.Error:
        return Outcome(t("review.new.then", why=actions.NOT_WRITTEN_TEXT), error=True, added=name)
    outcome = actions.batch_outcome(batch, rows, name)
    if not batch.fixed and not batch.broken:
        return Outcome(t("review.new.none_moved"), error=True, items=outcome.items, added=name)
    return replace(outcome, added=name)
