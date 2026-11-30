"""The interface's read-only pages: Activity and Search (#114).

Each page reads through the same modules as the command line and the MCP
server (``activity``, ``search``) and is built on the server with
``markup``, so it reads without JavaScript and every value from the index is
escaped. Nothing here writes: the index is opened read-only, never created
or migrated. The forms that change something (Activity's Undo links) go to
``actions`` through the server's route table (#115).

- **Activity** (``GET /activity?days=7|30|90``): runs by day, what each moved
  where, duplicates set aside, sensitive files left in place (a count only),
  a wait for the unlock, the cost.
- **Search** (``GET /search`` for the form, ``POST /search`` for results,
  ``POST /search/export`` for CSV): the words and filters of ``flib search``,
  in a form body, never in the address (it would stay in the browser's
  history); totals over every match as ``flib search --sum`` adds them up.
  Sensitive files never appear: they are counted. With ``search.text.enabled`` the
  words also match inside files, through the same ``search`` (``TextKey``).

Open and Show in Finder (``POST /files/open``, ``POST /files/reveal``) take a
file's index id, never a path: the path comes from the index and is checked
again (in the library or an input folder, there, not a symbolic link, not a
sensitive file) before macOS is asked to open it. Error pages say what went
wrong in general words; an ``OSError``, whose text holds paths, never
reaches the page.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import os
import re
import sqlite3
import stat
import subprocess
import threading
import unicodedata
from array import array
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs

from file_librarian import activity as activity_mod
from file_librarian import keychain, textindex
from file_librarian.config import Config, SemanticConfig, is_within
from file_librarian.db.store import GROUPS, RunRow, Store
from file_librarian.embeddings import Embedder, EmbeddingError
from file_librarian.extractors.origin import read_xattr
from file_librarian.fields import KINDS
from file_librarian.i18n import Msg, counted, english, formats, t
from file_librarian.i18n.core import core
from file_librarian.models import FileStatus, OperationStatus
from file_librarian.search import (
    SearchError,
    SearchFilters,
    SearchHit,
    Sums,
    fts_query,
    make_filters,
    semantic_search,
    split_values,
    sum_amounts,
)
from file_librarian.search import search as words_search
from file_librarian.ui.markup import (
    Markup,
    banner,
    csrf_field,
    el,
    join,
    layout,
    no_run_yet,
    prose,
    segmented,
)

Page = tuple[int, bytes]
"""A status and a whole HTML page."""

LIMITS = (20, 50, 100, 500)
_LIMIT_TEXT = frozenset(map(str, LIMITS))
DEFAULT_LIMIT = 50
OPENABLE = frozenset({FileStatus.ORGANIZED, FileStatus.REVIEW, FileStatus.DUPLICATE})
OPEN_TIMEOUT = 10.0
EMBED_TIMEOUT = 5.0
"""Seconds a search by meaning waits for the embeddings server: a request thread waits
with it (``search.semantic.timeout_seconds`` stays the command line's)."""
OPENABLE_EXTENSIONS = frozenset(
    {
        *("pdf", "txt", "md", "markdown", "csv", "tsv", "json", "rtf"),
        *("png", "jpg", "jpeg", "gif", "heic", "heif", "webp", "tif", "tiff", "bmp"),
        *("docx", "xlsx", "pptx", "odt", "ods", "odp"),
        *("pages", "numbers", "key", "eml"),
        *("mp3", "m4a", "wav", "aac", "flac", "mp4", "mov", "m4v"),
    }
)
"""What Open hands to macOS: documents it shows in an app. Never a program, an
installer, a script, a shortcut to a place (``.webloc``, ``.fileloc``), a disk
image, a profile or a folder (an ``.app`` is one): those get Show in Finder only.
Nor the legacy Office formats (``.doc``, ``.xls``, ``.ppt``), which can carry
macros without saying so in their name."""
_FINDER_INFO = "com.apple.FinderInfo"
_OPEN_WITH = "com.apple.LaunchServices.OpenWith"
"""A per-file "Open With": macOS would open the file in the app it names."""
_IS_ALIAS = 0x8000
"""``kIsAlias`` in the Finder flags, bytes 8-9 of ``com.apple.FinderInfo``."""


class Unreadable(Exception):
    """The index cannot be read; the message is fit for the page (no path)."""


def unreadable(exc: Unreadable) -> str:
    """What an ``Unreadable`` says: the message it was given (a ``Msg``, kept as one)."""
    return exc.args[0] if exc.args and isinstance(exc.args[0], str) else str(exc)


@contextmanager
def read_index(config: Config) -> Iterator[Store]:
    """The index, read-only, at the schema this flib reads; raises ``Unreadable``."""
    try:
        with Store.open_read_only(config.database) as store:
            activity_mod.check_schema(store)
            yield store
    except activity_mod.ActivityError as exc:
        raise Unreadable(core(english(exc))) from exc
    except sqlite3.Error as exc:
        raise Unreadable(t("common.unreadable")) from exc


# --- small pieces ----------------------------------------------------------------------


def shown(name: str) -> str:
    """A name for the page without format characters (Unicode ``Cf``): a right-to-left
    override could make ``invoice\u202efdp.command`` read as ``invoicecommand.pdf``."""
    return "".join(c for c in name if unicodedata.category(c) != "Cf")


def filename(name: str) -> Markup:
    """A file name on a page: as text (``shown``), isolated and left to right (``<bdi
    dir="ltr">``), so a right-to-left name keeps its order and its neighbours theirs."""
    return el("bdi", shown(name), class_="name", dir="ltr")


def short(path: Path, config: Config) -> str:
    """``path`` from the library or an input folder, as ``flib`` prints it (``shown``)."""
    for root in (config.output_root, *config.input_paths):
        if path.is_relative_to(root):
            return shown(str(path.relative_to(root)))
    return shown(str(path))


def folder(path: Path, config: Config) -> str:
    """The folder ``path`` is in, as the pages show it: ``Images/``, ``Downloads/``."""
    where = short(path.parent, config)
    return (where + "/") if where != "." else (shown(path.parent.name) + "/")


def local_time(instant: str | None) -> str:
    if not instant:
        return ""
    try:
        moment = datetime.fromisoformat(instant)
    except ValueError:
        return instant
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return formats.clock(moment.astimezone())


def local_moment(instant: str | None) -> str:
    """A stored instant (UTC ISO text) as a date and time on this Mac, for people:
    ``27 Nov 2026, 12:30`` (``27/11/2026 12:30``)."""
    if not instant:
        return ""
    try:
        moment = datetime.fromisoformat(instant)
    except ValueError:
        return instant
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return formats.page_moment(moment.astimezone())


def money(value: float | None, *, exact: bool = True) -> str:
    """A cost as every page shows it: ``USD 0.0123``, ``no cost``, ``no cost recorded``;
    ``exact`` ``False``: a run's or a day's, to the cent (``< USD 0.01``)."""
    if value is None:
        return t("common.no_cost_recorded")
    if value == 0:
        return t("common.no_cost")
    return formats.page_usd(value) if exact else formats.page_cost(value)


def plural(count: int, word: str, many: str | None = None) -> str:
    """English only: for words not in the catalogue (``i18n.counted``)."""
    return counted(count, word, many)


_NUMBER_AND_WORD = re.compile(r"(\d) (?=\w)")


def together(text: str) -> str:
    """A number and the word after it on one line on a page ("1 day", "há 3 dias"): a
    no-break space between them. For the pages only (the terminal's words stay as they
    are)."""
    words = text.text() if isinstance(text, Msg) else str(text)
    return _NUMBER_AND_WORD.sub("\\1\u00a0", words)


def capital(text: str) -> str:
    """Text at the start of a heading or a line, with a capital first letter: a message
    too, as the words it says in the language in use (``daily run`` -> ``Daily run``)."""
    words = text.text() if isinstance(text, Msg) else str(text)
    if words.split(" ", 1)[0] == "flib":
        return words  # the product's name: lower case everywhere, at a line's start too
    return words[:1].upper() + words[1:]


def sentence(text: str) -> str:
    """Text from another module as a sentence: a capital first letter, unless the
    first word is spelled with capitals of its own (``macOS``, ``iCloud``). A message
    of the catalogue is written as a sentence already: it is left as it is."""
    if isinstance(text, Msg) or not text:
        return text
    first = text.split(" ", 1)[0]
    if first[1:] != first[1:].lower() or first == "flib":  # flib: lower case, always
        return text
    return text[:1].upper() + text[1:]


def message(text: str, *, error: bool = False) -> Markup:
    """Something to know (a ``note`` banner) or a refusal (``error``): the one message
    component every page shares; `backticks` mark commands (``<code>``)."""
    return banner(prose(sentence(text)), kind="error" if error else "note")


def file_actions(
    file_id: int,
    name: str,
    csrf: str,
    *,
    can_open: bool,
    back: Sequence[tuple[str, str]] = (),
    first: Markup | None = None,
    then: Markup | None = None,
    group: bool = False,
) -> Markup:
    """Open and Show in Finder, the same small secondary buttons on every page: forms
    that post the file's id, never its path. Open only for a document ``openable`` says
    macOS shows in an app rather than runs. ``back``: the page they are on (``back_to``
    reads it), where a refusal is shown (#127). ``first`` and ``then``: the page's own
    actions, before and after them, in the same row."""

    def action(path: str, label: Msg, named: Msg) -> Markup:
        return el(
            "form",
            csrf_field(csrf),
            el("input", type="hidden", name="id", value=file_id),
            *(el("input", type="hidden", name=k, value=v) for k, v in back),
            el("button", label, type="submit", class_="small", aria_label=named),
            method="post",
            action=path,
            class_="inline",
        )

    return el(
        "div",
        first,
        action("/files/open", t("common.open"), t("common.open_named", name=name))
        if can_open
        else None,
        action("/files/reveal", t("common.reveal"), t("common.reveal_named", name=name)),
        then,
        class_="acts group" if group else "acts",
    )


_NUM: dict[str, object] = {"scope": "col", "class_": "num"}


def query_params(query: str, known: frozenset[str]) -> dict[str, list[str]]:
    """The address's choices; any name but ``known`` is refused (400)."""
    try:
        params = parse_qs(query, keep_blank_values=True, max_num_fields=8)
    except ValueError as exc:
        raise BadRequest from exc
    if not set(params) <= known:
        raise BadRequest
    return params


class BadRequest(Exception):
    """A choice in the address or the form that the page does not offer (400)."""


def one_choice(params: dict[str, list[str]], name: str) -> str | None:
    """The one value of ``name`` in the address, or ``None``; two is a bad request."""
    values = params.get(name, [])
    if len(values) > 1:
        raise BadRequest
    return values[0] if values else None


KEPT_KEY = re.compile(r"[A-Za-z0-9_-]{16}")
"""A kept search's or outcome's id in an address (``secrets.token_urlsafe(12)``)."""
BACK_PAGES = ("search", "review")
"""The pages whose Open and Show in Finder buttons say where they are (``back_to``)."""


def back_to(fields: dict[str, list[str]]) -> str | None:
    """The address of the page an Open or Show in Finder form came from, built here
    from fixed parts only (never from the form's text): ``/search`` with the kept
    search's id, ``/review``. ``None`` when the form names no page (a script);
    ``BadRequest`` for anything the pages never send."""
    page = _choice(fields, "back", BACK_PAGES)
    if page is None:
        if "r" in fields:
            raise BadRequest
        return None
    if page == "search":
        key = one_choice(fields, "r")
        if key is None:
            return "/search"
        if not KEPT_KEY.fullmatch(key):
            raise BadRequest
        return f"/search?r={key}"
    if "r" in fields:
        raise BadRequest
    return "/review"


def _choice(params: dict[str, list[str]], name: str, allowed: tuple[str, ...]) -> str | None:
    values = params.get(name, [])
    if not values:
        return None
    if len(values) != 1 or values[0] not in allowed:
        raise BadRequest
    return values[0]


# --- Activity --------------------------------------------------------------------------


def activity_page(config: Config, csrf: str, query: str, *, notice: Markup | None = None) -> Page:
    """``notice``: what an undo started here did (``server`` keeps it)."""
    params = query_params(query, frozenset({"days"}))
    days = int(_choice(params, "days", tuple(map(str, activity_mod.DAYS))) or 0) or (
        activity_mod.DEFAULT_DAYS
    )
    links = [
        (t("activity.days", count=d), f"/activity?days={d}", d == days) for d in activity_mod.DAYS
    ]
    title = t("nav.activity")
    parts: list[Markup | None] = [
        el("h1", title),
        el("p", t("activity.lead"), class_="lead"),
        notice,
    ]
    try:
        found = activity_mod.collect(config, days)
    except activity_mod.ActivityError as exc:
        parts.append(message(core(english(exc)), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(title, "activity", join(parts), csrf)
    if not config.database.exists():
        parts[1:] = [notice, no_run_yet("activity")]
        return HTTPStatus.OK, layout(title, "activity", join(parts), csrf)
    parts.append(segmented(links, t("views.window")))
    if not found.found:
        parts.append(message(t("activity.none", count=days)))
    anchor = [True]  # the newest failed files get id="failed": Status links there
    for day in found.found:
        parts.append(_day(day, config, anchor))
    if found.capped:
        parts.append(message(t("activity.capped", count=activity_mod.MAX_RUNS)))
    return HTTPStatus.OK, layout(title, "activity", join(parts), csrf)


def _day(day: activity_mod.Day, config: Config, anchor: list[bool] | None = None) -> Markup:
    # How many runs, when more than one; what each cost is said once, in the run.
    many = len(day.runs) > 1
    return el(
        "section",
        el("h2", formats.long_day(day.day)),
        el("p", t("js.runs", count=len(day.runs)), class_="meta") if many else None,
        *(_run(item, config, anchor) for item in day.runs),
        el("p", t("activity.quiet_runs", count=day.quiet), class_="meta") if day.quiet else None,
        class_="day",
    )


TRIGGERS: dict[str, Msg] = {
    "schedule": t("activity.trigger.schedule"),
    "manual": t("activity.trigger.manual"),
    "mcp": t("activity.trigger.mcp"),
    "reprocess": t("activity.trigger.reprocess"),
    "watch": t("activity.trigger.watch"),
}
"""``activity.TRIGGERS`` in the catalogue's words."""


def trigger_label(trigger: object) -> str:
    value = str(getattr(trigger, "value", trigger))
    return TRIGGERS.get(value, value)


SHOWN_MOVES = 5
"""Moves a run shows at first; the rest fold behind "Show all"."""


def run_summary(run: RunRow) -> Markup:
    """What a run did in short items, only those that are not zero: ``3 organized · 1
    failed · USD 0.0067`` (a failure in the danger colour)."""
    items: list[Markup] = []
    for key, count in (
        ("activity.organized", run.files_moved),
        ("activity.to_review", run.files_review),
        ("activity.duplicates", run.files_duplicates),
    ):
        if count:
            items.append(el("span", t(key, count=count)))
    if run.errors:
        items.append(el("span", t("activity.failed", count=run.errors), class_="fail"))
    if not items:
        items.append(el("span", t("activity.no_files")))
    return el("p", *items, class_="summary")


def _run(
    item: activity_mod.RunActivity, config: Config, anchor: list[bool] | None = None
) -> Markup:
    run = item.run
    facts: list[Markup] = [run_summary(run)]
    if run.finished_at is None:
        facts.append(el("p", t("activity.unfinished"), class_="note"))
    if item.sensitive:
        facts.append(el("p", t("activity.sensitive", count=item.sensitive), class_="note"))
    if item.index_changes:
        facts.append(el("p", t("activity.index_changes", count=item.index_changes), class_="note"))
    unlock = _unlock(item.unlock)
    if unlock:
        facts.append(el("p", unlock, class_="note special"))
    moves = [_move(move, config) for move in item.moves]
    if item.more:
        moves.append(el("li", t("views.more", count=item.more), class_="note"))
    listed: list[Markup | None] = [
        el("ul", *moves[:SHOWN_MOVES], class_="moves") if moves else None
    ]
    if len(moves) > SHOWN_MOVES:
        listed.append(
            el(
                "details",
                el("summary", t("activity.show_all", count=len(item.moves) + item.more)),
                el("ul", *moves[SHOWN_MOVES:], class_="moves"),
                class_="fold more-moves",
            )
        )
    if item.failed:
        first = anchor is not None and anchor[0]
        if anchor is not None and first:
            anchor[0] = False
        listed.append(
            el(
                "ul",
                *(_failed(name, kind) for name, kind in item.failed),
                class_="moves failed",
                id="failed" if first else None,
                aria_label=t("activity.failed_label"),
            )
        )
    undo = None
    if item.undoable:
        undo = el(
            "a",
            t("activity.undo_run"),
            href=f"/undo?run={run.id}",
            # quiet here, on every run; the banner's Undo after an action is a button
            class_="button small quiet",
            aria_label=t("activity.undo_run_named", run=run.id),
        )
    return el(
        "article",
        el(
            "div",
            el(
                "h3",
                local_time(run.started_at),
                " · ",
                capital(trigger_label(run.trigger)),
                el("span", t("activity.run_number", run=run.id), class_="meta"),
            ),
            el(
                "div",
                el("span", money(run.cost_usd, exact=False), class_="num cost"),
                undo,
                class_="run-end",
            ),
            class_="run-head",
        ),
        *facts,
        *listed,
        class_="run",
    )


_WAITED = {
    "waiting": "activity.waited.waiting",
    "unlocked": "activity.waited.unlocked",
    "timed out": "activity.waited.timed_out",
    "stopped": "activity.waited.stopped",
    "elsewhere": "activity.waited.elsewhere",
}


def _unlock(unlock: activity_mod.Unlock) -> Markup | None:
    """What a run's log says about the Mac being locked: whole sentences, one by one."""
    parts: list[Msg] = []
    if unlock.catch_up:
        parts.append(t("activity.catch_up"))
    if unlock.locked:
        waited = _WAITED.get(unlock.waited or "")
        if waited:
            parts.append(t("activity.locked_waited", count=unlock.locked, waited=t(waited)))
        else:
            parts.append(t("activity.locked", count=unlock.locked))
    if not parts:
        return None
    return join(*(join(" " if i else None, part) for i, part in enumerate(parts)))


OPERATION_STATES = {
    "planned": t("activity.op.planned"),
    "failed": t("activity.op.failed"),
    "skipped": t("activity.op.skipped"),
}
"""A journal entry's status (``OperationStatus``) as a badge says it."""


def _move(move: activity_mod.Move, config: Config) -> Markup:
    """``name → Folder/`` (or ``Folder/new name`` when renamed): the folder this move
    used is its category, review or duplicates folder then, whatever the file is now."""
    tags: list[Markup] = []
    if move.fix:
        tags.append(el("span", t("activity.fixed_by_hand"), class_="badge"))
    if move.status is OperationStatus.UNDONE:
        tags.append(el("span", t("activity.undone"), class_="badge"))
    elif move.status is not OperationStatus.DONE:
        state = OPERATION_STATES.get(move.status.value, move.status.value)
        danger = move.status is OperationStatus.FAILED
        tags.append(el("span", state, class_="badge danger" if danger else "badge"))
    undo = None
    if move.last and move.status is OperationStatus.DONE:
        name = shown(move.destination.name)
        undo = el(
            "a",
            t("activity.undo_move"),
            href=f"/undo?file={move.file_id}",
            class_="button quiet undo-one",
            aria_label=t("activity.undo_move_named", name=name),
        )
    return el(
        "li",
        filename(move.source.name),
        el(
            "span",
            el("span", "→", aria_hidden="true"),
            el("span", t("activity.to"), class_="sr-only"),
            el("bdi", _destination(move, config), class_="where", dir="ltr"),
            el("span", t("activity.name_kept"), class_="meta")
            if move.destination.name == move.source.name
            else None,
            *tags,
            class_="to",
        ),
        undo,
    )


FAILURE_WHY = {
    "cannot plan": "activity.why.cannot_plan",
    "classification failed": "activity.why.classification",
    "invalid answer": "activity.why.invalid_answer",
    "move failed": "activity.why.move",
    "not enough space at the destination; retried next run": "activity.why.space",
    "unknown error": "activity.why.unknown",
}
"""Each kind of failure the index records (``status.error_kind``), as a reason in plain
words: a fixed list, never the stored detail (it can hold a path)."""


def _failed(name: str, kind: str) -> Markup:
    """A file the run failed on: its name, a red "failed", and why in plain words (the
    kind of failure from a fixed list; anything else is "something unexpected")."""
    return el(
        "li",
        filename(name),
        el(
            "span",
            el("span", t("activity.op.failed"), class_="badge danger"),
            el(
                "span",
                sentence(capital(t(FAILURE_WHY.get(kind, "activity.why.unknown")))),
                class_="why",
            ),
            class_="to",
        ),
    )


def _destination(move: activity_mod.Move, config: Config) -> str:
    folder = short(move.destination.parent, config) + "/"
    if move.destination.name == move.source.name:
        return folder
    return folder + shown(move.destination.name)


# --- Search ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SearchForm:
    """The search form's fields, as typed; ``make_filters`` validates them."""

    q: str = ""
    categories: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    ext: str | None = None
    since: str | None = None
    until: str | None = None
    issuer: str | None = None
    min_amount: str | None = None
    max_amount: str | None = None
    currency: str | None = None
    due_before: str | None = None
    due_after: str | None = None
    period: str | None = None
    duplicates: bool = False
    semantic: bool = False
    by: str | None = None
    limit: int = DEFAULT_LIMIT

    @classmethod
    def parse(cls, fields: dict[str, list[str]]) -> SearchForm:
        def one(name: str) -> str | None:
            values = fields.get(name, [])
            value = values[0].strip() if values else ""
            return value or None

        limit = one("limit")
        by = one("by")
        if by is not None and by not in GROUPS:
            raise BadRequest  # the form offers fixed choices only
        if limit is not None and limit not in _LIMIT_TEXT:
            raise BadRequest
        return cls(
            q=one("q") or "",
            categories=split_values(fields.get("category")),
            kinds=split_values(fields.get("kind")),
            ext=one("ext"),
            since=one("since"),
            until=one("until"),
            issuer=one("issuer"),
            min_amount=one("min_amount"),
            max_amount=one("max_amount"),
            currency=one("currency"),
            due_before=one("due_before"),
            due_after=one("due_after"),
            period=one("period"),
            duplicates=one("duplicates") == "1",
            semantic=one("semantic") == "1",
            by=by,
            limit=int(limit) if limit is not None else DEFAULT_LIMIT,
        )

    @property
    def has_filters(self) -> bool:
        return bool(
            self.categories
            or self.kinds
            or any(
                v is not None
                for v in (
                    self.ext,
                    self.since,
                    self.until,
                    self.issuer,
                    self.min_amount,
                    self.max_amount,
                    self.currency,
                    self.due_before,
                    self.due_after,
                    self.period,
                )
            )
        )

    def filters(self, known: list[str]) -> SearchFilters:
        return make_filters(
            categories=self.categories,
            extensions=[self.ext] if self.ext else None,
            since=self.since,
            until=self.until,
            known_categories=known,
            issuer=self.issuer,
            kinds=self.kinds,
            min_amount=_amount(self.min_amount, "--min-amount"),
            max_amount=_amount(self.max_amount, "--max-amount"),
            currency=self.currency,
            due_before=self.due_before,
            due_after=self.due_after,
            period=self.period,
        )


class AmountRefused(SearchError):
    """An amount typed in a filter that ``formats.parse_amount`` refuses; ``msg`` says why
    in the page's words."""

    def __init__(self, msg: Msg) -> None:
        super().__init__(str(msg))
        self.msg = msg


_AMOUNT_FIELDS = {
    "--min-amount": "search.label.min_amount",
    "--max-amount": "search.label.max_amount",
}


def _amount(text: str | None, flag: str) -> str | None:
    """A filter's amount read by the one rule every typed amount follows (``formats.
    parse_amount``: ``1.234,56`` refused, ``1.234`` refused in pt-BR as it could be read
    two ways), handed on as a plain decimal (``1234.5``)."""
    if text is None:
        return None
    try:
        value = formats.parse_amount(text, whole=12)
    except formats.AmountError as exc:
        field = t(_AMOUNT_FIELDS[flag])
        if exc.kind == "ambiguous":
            raise AmountRefused(t("search.amount_ambiguous", field=field, typed=text)) from exc
        raise AmountRefused(t("core.search.amount", field=field, value=repr(text))) from exc
    return str(value)


def _for_the_page(error: SearchError) -> str:
    """A filter error in the form's words rather than the command line's (``core``
    knows each of them; one it does not is shown as it is, capitalised)."""
    if isinstance(error, AmountRefused):
        return error.msg
    text = core(english(error))
    return text if isinstance(text, Msg) else text[:1].upper() + text[1:]


KEY_READ_TIMEOUT = 3.0
"""Seconds a search from the interface waits for the Keychain to give the key of search
inside files (the command line waits 10)."""


class TextKey:
    """The key of search inside files, for one interface session (``Ui.text_key``).

    Asked for only by a search with words that can match the text, once every check
    that needs no Keychain has passed (``textindex.for_search``); then kept in memory
    until the server ends, or until a search finds the option off, nothing indexed (as
    after ``flib reindex --forget-text``) or an index made with another key. A search
    reads the Keychain at most once, twice when the key it held is no longer the
    index's; usually a session reads it once in all. Never created and never written:
    a missing key stays missing.

    Reading a locked keychain would put a password dialog on screen and hold the request
    until it is answered, so the Security framework is asked first, with no dialog,
    whether the default keychain is unlocked and where it is
    (``keychain.default_keychain``), and only that keychain is read; when it is not
    unlocked, or that cannot be told, the search skips the text and says so. A read
    that fails or takes longer than ``KEY_READ_TIMEOUT`` is not tried again in this
    session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: bytes | None = None
        self._refused = False

    def __repr__(self) -> str:
        return "<TextKey>"  # never the key

    def __call__(self) -> bytes:
        """The key; raises ``textindex.KeyUnavailableError``."""
        with self._lock:
            if self._key is not None:
                return self._key
            if self._refused:
                raise textindex.KeyUnavailableError("unreadable")
            unlocked, path = keychain.default_keychain()
            if unlocked is False:
                raise textindex.KeyUnavailableError("locked")
            if unlocked is None or path is None:
                raise textindex.KeyUnavailableError("unchecked")
            try:
                value = keychain.read(
                    keychain.TEXT_KEY_ACCOUNT, timeout=KEY_READ_TIMEOUT, keychain=path
                )
            except keychain.KeychainError:
                self._refused = True
                raise textindex.KeyUnavailableError("unreadable") from None
            if value is None:
                raise textindex.KeyUnavailableError("missing")
            self._key = textindex.key_from(value)
            return self._key

    @property
    def held(self) -> bool:
        """Whether a key is kept now."""
        with self._lock:
            return self._key is not None

    def forget(self) -> None:
        """Drop the key kept, if any."""
        with self._lock:
            self._key = None


DROPS_THE_KEY = frozenset({"off", "empty"})
"""Why search inside files did not run that drops the key kept: the option is off, or
nothing is indexed (``flib reindex --forget-text`` deleted the index and the key)."""


def _inside(
    config: Config, store: Store, text: str, text_key: TextKey | None
) -> tuple[textindex.TextQuery | None, Msg | None]:
    """Search inside files for the form's words, as ``flib search`` has it, or ``None``
    and one line saying why not (``None`` when it is off or the words cannot match the
    text: nothing to say)."""
    if text_key is None:
        return None, None
    if not config.search.text.enabled:
        text_key.forget()  # turned off while the server runs: no copy is kept
        return None, None
    if not textindex.query_words(text):
        return None, None
    held = text_key.held
    inside, why = textindex.for_search(config, store, key=text_key)
    if why == "other_key":
        text_key.forget()
        if held:  # the key kept is no longer the index's (another key made since)
            inside, why = textindex.for_search(config, store, key=text_key)
            if why == "other_key":
                text_key.forget()
    if why in DROPS_THE_KEY:
        text_key.forget()
    if inside is not None or why is None or why == "off":
        return inside, None
    return None, t("search.text_unavailable", why=t(f"search.text_why.{why}"))


@dataclass(slots=True)
class Found:
    hits: list[tuple[SearchHit, int | None]] = field(default_factory=list)
    """Each hit with its index id (for Open and Show in Finder)."""
    sums: Sums | None = None
    notice: str | None = None
    weak: int = 0
    sensitive: int = 0
    """Sensitive files that matched; never shown."""
    total: int | None = None
    """Every match by words that may be shown (no sensitive file), however many are
    listed; ``None`` for a search by meaning, which keeps only the closest (#127)."""
    error: str | None = None
    categories: list[str] = field(default_factory=list)
    inside: bool = False
    """The words were also matched inside files (search inside files ran)."""
    text_note: str | None = None
    """Why the words were not matched inside files, when that is worth a line."""
    cut: list[str] = field(default_factory=list)
    """Words on too many pages to match them all (``TextQuery.cut``)."""


NOTHING = t("search.nothing")


class _QuickEmbedder(Embedder):
    """The embeddings client for a search from the interface: made only when the query
    is actually embedded, with at most ``EMBED_TIMEOUT`` per socket operation. A
    failure to make it is an ``EmbeddingError``, so the search falls back to words
    with its usual notice instead of failing the page."""

    def __init__(self, settings: SemanticConfig) -> None:  # the real client: in embed
        self._settings = settings.model_copy(
            update={"timeout_seconds": min(settings.timeout_seconds, EMBED_TIMEOUT)}
        )
        self._real: Embedder | None = None

    def embed(self, texts: Sequence[str]) -> list[array[float]]:
        if self._real is None:
            try:
                self._real = Embedder(self._settings)
            except Exception as exc:  # a client that cannot be made: search by words
                raise EmbeddingError(f"cannot set up ({type(exc).__name__})") from exc
        return self._real.embed(texts)


def find(
    config: Config,
    form: SearchForm | None,
    *,
    totals: bool = True,
    text_key: TextKey | None = None,
) -> Found:
    """``flib search`` for the form; ``None`` is the empty form (categories only).
    Sensitive matches are left out, and never take the place of one that is shown:
    up to ``form.limit`` others are kept. ``text_key``: the session's key of search
    inside files; without it the words match names, descriptions and tags only."""
    configured = [c.name for c in config.categories]
    found = Found(categories=configured)
    if not config.database.exists():
        found.notice = t("common.no_index")
        if form is not None:
            try:
                form.filters(configured)
            except SearchError as exc:
                found.error = _for_the_page(exc)
        return found
    with read_index(config) as store:
        known = configured + [c for c in store.categories() if c not in configured]
        found.categories = known
        if form is None:
            return found
        if not form.q.strip() and not form.has_filters:
            found.error = NOTHING
            return found
        try:
            filters = form.filters(known)
        except SearchError as exc:
            found.error = _for_the_page(exc)
            return found
        # Sensitive matches are left out: fetch that many more, so they never take
        # the place of a match that can be shown.
        limit = form.limit + store.stats().by_status[FileStatus.SENSITIVE.value]
        inside, found.text_note = _inside(config, store, form.q, text_key)
        found.inside = inside is not None
        if form.semantic and config.search.semantic.enabled:
            outcome = semantic_search(
                store,
                form.q,
                config,
                filters=filters,
                limit=limit,
                include_duplicates=form.duplicates,
                embedder=_QuickEmbedder(config.search.semantic),
                inside=inside,
            )
            notice = None if outcome.notice is None else core(outcome.notice)
            hits, found.notice, found.weak = outcome.hits, notice, outcome.weak
        else:
            hits = words_search(
                store,
                form.q,
                filters=filters,
                limit=limit,
                include_duplicates=form.duplicates,
                inside=inside,
            )
        if inside is not None:
            found.cut = list(inside.cut)
        for hit in hits:
            if hit.status == FileStatus.SENSITIVE.value:
                found.sensitive += 1
                continue
            if len(found.hits) < form.limit:
                row = store.file_by_current_path(Path(hit.path))
                found.hits.append((hit, None if row is None else row.id))
        if not form.semantic or not config.search.semantic.enabled:
            # By words, every match is known: all fetched, or counted when there are more.
            # Inside files too when all were fetched; past the limit only the best are.
            everything = len(hits) < limit
            if everything:
                found.total = len(hits) - found.sensitive
            elif not found.inside:
                found.total = count_matches(store, form.q, filters, form.duplicates)
        if totals:
            found.sums = sum_amounts(store, form.q, filters=filters, by=form.by)
    return found


SEARCH_GONE = t("search.gone")


def search_page(
    config: Config,
    csrf: str,
    fields: dict[str, list[str]] | None,
    *,
    notice: str | None = None,
    key: str | None = None,
    outcome: Markup | None = None,
    text_key: TextKey | None = None,
) -> Page:
    """The form, and the results when ``fields`` (a kept search, ``key`` its id) are
    given. ``outcome``: what an Open or Show in Finder from this page refused (#127).
    ``text_key``: the session's key of search inside files (``find``); the empty form
    never asks for it."""
    form = None if fields is None else SearchForm.parse(fields)
    try:
        found = find(config, form, text_key=text_key)
    except Unreadable as exc:
        main = join(el("h1", t("nav.search")), message(unreadable(exc), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(t("nav.search"), "search", main, csrf)
    results = form is not None and found.error is None
    title = t("nav.search")
    inside_on = text_key is not None and config.search.text.enabled
    parts: list[Markup | None] = [
        el("h1", t("nav.search")),
        el("p", t("search.lead_text" if inside_on else "search.lead"), class_="lead"),
        outcome,
        message(notice) if notice else None,
    ]
    if not config.database.exists():  # nothing to search yet: no filters, no export
        # As every empty page: no lede (it describes a page there is nothing on yet).
        parts[1:2] = [message(found.error, error=True) if found.error else None]
        parts.append(no_run_yet("search"))
        return HTTPStatus.OK, layout(title, "search", join(parts), csrf)
    shown_form = form or SearchForm(semantic=_semantic_default(config))
    parts.append(_search_form(config, csrf, shown_form, found, collapsed=results, inside=inside_on))
    parts.append(_clear_filters(shown_form, csrf))
    if found.error:
        parts.append(message(found.error, error=True))
    elif form is not None:
        back = (("back", "search"),) + ((("r", key),) if key is not None else ())
        parts.append(_results(found, form, config, csrf, back))
        title = _title(found, form)
    elif found.notice:
        parts.append(message(found.notice))
    return HTTPStatus.OK, layout(title, "search", join(parts), csrf)


def _title(found: Found, form: SearchForm) -> Msg:
    """The page's title says how many matched: all of them, or how many of how many
    are listed (``Search: 50 of 111 matches``), never just the page's limit."""
    count = len(found.hits)
    if found.total is not None and found.total > count:
        return t("search.title_of", shown=count, count=found.total)
    if found.total is None and count >= form.limit:
        if found.inside and not form.semantic:
            return t("search.title_best", count=count)
        return t("search.title_capped", count=count)
    return t("search.title_matches", count=count)


def count_matches(store: Store, text: str, filters: SearchFilters, include_duplicates: bool) -> int:
    """How many files the search by words matches, sensitive files left out (they are
    counted apart): what ``words_search`` would list without a limit."""
    if fts_query(text) is None and not filters:
        return 0
    return store.count_files(
        fts_query(text),
        categories=filters.categories,
        extensions=filters.extensions,
        since=filters.since,
        until=filters.until,
        include_duplicates=include_duplicates,
        fields=filters.fields,
    )


def _semantic_default(config: Config) -> bool:
    semantic = config.search.semantic
    return semantic.enabled and semantic.default


def _search_form(
    config: Config,
    csrf: str,
    form: SearchForm,
    found: Found,
    *,
    collapsed: bool,
    inside: bool = False,
) -> Markup:
    """The search bar, and the filters: open on an empty form, folded once results
    are shown (the results come right under it). ``inside``: search inside files is on,
    and the placeholder says so."""

    def text(name: str, label: Msg, value: str | None, **attrs: object) -> Markup:
        return el(
            "label",
            el("span", label),
            el("input", type=attrs.pop("type", "text"), name=name, value=value or "", **attrs),
            class_="field",
        )

    def boxes(name: str, legend: Msg, options: list[tuple[str, str]], chosen: list[str]) -> Markup:
        picked = {c.casefold() for c in chosen}
        return el(
            "fieldset",
            el("legend", legend),
            *(
                el(
                    "label",
                    el(
                        "input",
                        type="checkbox",
                        name=name,
                        value=option,
                        checked=option.casefold() in picked,
                    ),
                    el("span", label),
                    class_="chip",
                )
                for option, label in options
            ),
            class_="chips",
        )

    def select(name: str, label: Msg, options: list[tuple[str, str]], chosen: str) -> Markup:
        return el(
            "label",
            el("span", label),
            el(
                "select",
                *(
                    el("option", text, value=value, selected=value == chosen)
                    for value, text in options
                ),
                name=name,
            ),
            class_="field",
        )

    def check(name: str, label: Msg, on: bool) -> Markup:
        return el(
            "label",
            el("input", type="checkbox", name=name, value="1", checked=on),
            el("span", label),
            class_="check",
        )

    more = el(
        "details",
        el("summary", t("search.more_filters")),
        el(
            "div",
            text("ext", t("search.label.ext"), form.ext, placeholder="pdf"),
            text("since", t("search.label.since"), form.since, type="date"),
            text("until", t("search.label.until"), form.until, type="date"),
            text("period", t("search.label.period_field"), form.period, placeholder="2026-09"),
            text("issuer", t("search.label.issuer"), form.issuer),
            text("min_amount", t("search.label.min_amount"), form.min_amount, inputmode="decimal"),
            text("max_amount", t("search.label.max_amount"), form.max_amount, inputmode="decimal"),
            text(
                "currency",
                t("search.label.currency"),
                form.currency,
                placeholder="USD",
                maxlength=3,
            ),
            text("due_after", t("search.label.due_after"), form.due_after, type="date"),
            text("due_before", t("search.label.due_before"), form.due_before, type="date"),
            select(
                "by",
                t("search.label.by"),
                [("", t("search.by_currency_only")), *((g, group_label(g)) for g in GROUPS)],
                form.by or "",
            ),
            select(
                "limit",
                t("search.label.limit"),
                [(str(n), str(n)) for n in LIMITS],
                str(form.limit),
            ),
            class_="grid",
        ),
        check("duplicates", t("search.label.duplicates"), form.duplicates),
        check("semantic", t("search.label.semantic"), form.semantic)
        if config.search.semantic.enabled
        else None,
        open=_advanced(form),
        class_="fold",
    )
    return el(
        "form",
        csrf_field(csrf),
        el(
            "div",
            el(
                "label",
                el("span", t("search.words"), class_="sr-only"),
                el(
                    "input",
                    type="search",
                    name="q",
                    value=form.q,
                    placeholder=t("search.placeholder_text" if inside else "search.placeholder"),
                    autofocus=True,
                ),
                class_="query",
            ),
            el("button", t("search.button"), type="submit", class_="primary"),
            class_="searchbar",
        ),
        el(
            "details",
            el("summary", _filters_summary(form)),
            boxes(
                "category",
                t("search.label.category"),
                [(c, c) for c in found.categories],
                form.categories,
            ),
            boxes(
                "kind",
                t("search.label.kind"),
                [(k, capital(kind_label(k))) for k in KINDS],  # as the categories beside
                form.kinds,
            ),
            more,
            class_="fold filters",
            open=not collapsed,
        ),
        method="post",
        action="/search",
        class_="search",
        id="search-form",
    )


def _filters_summary(form: SearchForm) -> Markup:
    """ "Filters", and while the filters are folded, which are on: "Filters · Finance,
    Invoice" (and how many more of the others)."""
    chosen = [*form.categories, *(capital(kind_label(k)) for k in form.kinds)]
    others = sum(1 for flag in _more_filters(form) if flag)
    if not chosen and not others:
        return join(t("search.filters"))
    named = ", ".join(chosen[:3])
    rest = len(chosen) - 3 + others if len(chosen) > 3 else others
    if rest:
        named = t("search.filters_more", named=named, count=rest).text() if named else ""
        named = named or t("search.filters_others", count=rest).text()
    return join(t("search.filters"), el("span", " · ", named, class_="chosen"))


def _clear_filters(form: SearchForm, csrf: str) -> Markup | None:
    """ "Clear filters": the same search again, its words kept, no filter (a small form
    of its own: the words never go in an address)."""
    if not (form.categories or form.kinds or any(_more_filters(form))):
        return None
    return el(
        "form",
        csrf_field(csrf),
        el("input", type="hidden", name="q", value=form.q),
        el("input", type="hidden", name="semantic", value="1") if form.semantic else None,
        el("button", t("search.clear_filters"), type="submit", class_="small quiet"),
        method="post",
        action="/search",
        class_="inline clear-filters",
    )


GROUP_LABELS = {
    "issuer": t("search.group.issuer"),
    "month": t("search.group.month"),
    "year": t("search.group.year"),
    "kind": t("search.group.kind"),
    "category": t("search.group.category"),
}
"""The ways to group totals (``store.GROUPS``) in words."""
GROUP_HEADINGS = {
    "issuer": t("search.heading.issuer"),
    "month": t("search.heading.month"),
    "year": t("search.heading.year"),
    "kind": t("search.heading.kind"),
    "category": t("search.heading.category"),
}
"""The same, as a column's heading."""


def group_label(group: str) -> str:
    return GROUP_LABELS.get(group, group)


def _more_filters(form: SearchForm) -> list[bool]:
    hidden: list[object] = [form.ext, form.since, form.until, form.period, form.issuer]
    hidden += [form.min_amount, form.max_amount, form.currency, form.due_after, form.due_before]
    return [v is not None for v in hidden] + [form.duplicates]


def _advanced(form: SearchForm) -> bool:
    """The more filters stay open when one of them is in use."""
    hidden = [form.ext, form.since, form.until, form.period, form.issuer, form.min_amount]
    hidden += [form.max_amount, form.currency, form.due_after, form.due_before, form.by]
    return any(v is not None for v in hidden) or form.duplicates or form.limit != DEFAULT_LIMIT


def _results(
    found: Found,
    form: SearchForm,
    config: Config,
    csrf: str,
    back: Sequence[tuple[str, str]] = (),
) -> Markup:
    """The count, with Export beside it; the totals in a line; then each match."""
    parts: list[Markup | None] = []
    if found.notice:
        parts.append(message(found.notice))
    if found.text_note:
        parts.append(message(found.text_note))
    if found.cut:
        parts.append(message(t("search.text_cut", words=", ".join(found.cut))))
    if found.sensitive:
        parts.append(message(t("search.sensitive", count=found.sensitive)))
    count = len(found.hits)
    heading: Markup | None = None
    if not found.hits:
        if found.weak:
            parts.append(message(t("search.no_close")))
        elif config.database.exists():
            parts.append(message(t("search.no_matches")))
    elif found.total is not None and found.total > count:
        heading = el("h2", t("search.matches_of", shown=count, count=found.total), class_="count")
    else:
        capped = found.total is None and count >= form.limit  # by meaning: the closest
        key = "search.matches_capped" if capped else "search.matches"
        heading = el("h2", t(key, count=count), class_="count")
    if heading is not None:
        export = el(
            "button",
            t("search.export"),
            type="submit",
            form="search-form",
            formaction="/search/export",
            class_="small",
        )
        parts.insert(0, el("div", heading, export, class_="results-head"))
    if found.sums is not None and (found.hits or found.sums.totals):
        words = fts_query(form.q) is not None
        hidden = found.total is None or found.total > len(found.hits)
        parts.append(
            _sums(found.sums, semantic=form.semantic, words=words, hidden=hidden, text=found.inside)
        )
    if found.hits:
        items = [_hit(hit, i, config, csrf, back) for hit, i in found.hits]
        parts.append(el("ol", *items, class_="hits", aria_label=t("search.matches_label")))
    return el("section", *parts, class_="results", aria_label=t("search.results_label"))


def _input_of(path: Path, config: Config) -> str:
    """The input folder ``path`` is in, by name (``Downloads``)."""
    for root in config.input_paths:
        if path.is_relative_to(root):
            return shown(root.name)
    return shown(path.parent.name)


def _hit(
    hit: SearchHit,
    file_id: int | None,
    config: Config,
    csrf: str,
    back: Sequence[tuple[str, str]] = (),
) -> Markup:
    """One match, as ``flib search`` lists it. A file that is not filed (put back by
    ``flib undo``, missing, failed) says where it is and offers no button: those
    are for files in the library."""
    path = Path(hit.path)
    status = hit.status
    filed = status in {s.value for s in OPENABLE}
    tags: list[Markup] = []
    if status == FileStatus.REVIEW.value:
        tags.append(el("span", t("common.in_review"), class_="badge"))
    elif status == FileStatus.SKIPPED.value:
        put_back = t("search.not_filed", folder=_input_of(path, config))
        tags.append(el("span", put_back, class_="badge"))
    elif not filed:
        tags.append(el("span", FILE_STATES.get(status, status), class_="badge"))
    if not hit.exists:
        tags.append(el("span", t("common.missing"), class_="badge warn"))
    where = short(path.parent, config)
    was = None
    if hit.original_name != path.name:
        was = join(" · ", t("views.was", name=filename(hit.original_name)))
    details: list[Markup | None] = [
        el("div", el("strong", filename(path.name)), " ", *tags, class_="hit-head"),
        el(
            "div",
            where + "/" if where != "." else _input_of(path, config) + "/",
            was,
            class_="where",
        ),
    ]
    if hit.matched_in:
        details.append(el("div", found_in(hit), class_="note"))
    if hit.duplicate_of is not None:
        original = el("bdi", short(Path(hit.duplicate_of), config), dir="ltr")
        details.append(el("div", t("search.duplicate_of", path=original), class_="note"))
    if (line := fields_line(hit)) is not None:
        details.append(el("div", line, class_="fields"))
    if hit.description:
        details.append(el("p", hit.description, class_="desc"))
    if hit.tags:
        details.append(
            el(
                "ul",
                *(el("li", tag) for tag in hit.tags),
                class_="tags",
                aria_label=t("search.tags_label"),
            )
        )
    if file_id is not None and hit.exists and filed:
        can_open = openable(path)
        details.append(file_actions(file_id, shown(path.name), csrf, can_open=can_open, back=back))
    return el("li", *details, class_="hit")


WHERE_FIELDS = ("name", "description", "tags")
"""Where search inside files found the words, other than the text (``matched_in``)."""
PART_KINDS = frozenset({"page", "slide", "part", "line", "message", "list"})
"""The kinds of part a file's text is indexed in (``extractors.base.PartKind``)."""


def found_in(hit: SearchHit) -> Msg:
    """Where the words were found, from ``matched_in`` and ``text_where``: "Found in the
    name and inside the file (page 4 and 2 more)". Numbers flib counted, never a word
    of the text (the index holds none)."""
    places = [t(f"search.where.{m}") for m in hit.matched_in if m in WHERE_FIELDS]
    fields = join(*(join(", " if i else None, place) for i, place in enumerate(places)))
    if "text" not in hit.matched_in:
        return t("search.found_fields", fields=fields)
    at = _text_at(hit.text_where)
    if not places:
        return t("search.found_text") if at is None else t("search.found_text_at", at=at)
    if at is None:
        return t("search.found_both", fields=fields)
    return t("search.found_both_at", fields=fields, at=at)


def _text_at(where: dict[str, object] | None) -> Msg | None:
    """The first part holding the words (``page 4``), and how many more; ``None`` when
    the index does not say."""
    locations = None if where is None else where.get("locations")
    count = None if where is None else where.get("count")
    first = locations[0] if isinstance(locations, list) and locations else None
    if not isinstance(first, dict) or not isinstance(count, int):
        return None
    kind, number = first.get("kind"), first.get("number")
    if kind not in PART_KINDS or not isinstance(number, int):
        return None
    said = t(f"search.part.{kind}", number=number)
    return t("search.part_more", first=said, count=count - 1) if count > 1 else said


FILE_STATES = {
    "skipped": t("search.state.skipped"),
    "missing": t("search.state.missing"),
    "failed": t("search.state.failed"),
    "sensitive": t("search.state.sensitive"),
}
"""A file's status (``FileStatus``) as a badge says it."""


def _day_text(value: str) -> str:
    """A ``YYYY-MM-DD`` from the index as the page shows dates; anything else as it is."""
    return formats.page_day_text(value)


def kind_label(code: str) -> str:
    """A kind of document (``models.Kind``) by its label in the page's language; the
    code stays the value of a form's field, the address and the CSV."""
    return t(KIND_IDS[code]) if code in KIND_IDS else code


KIND_IDS = {
    "bill": "kind.bill",
    "receipt": "kind.receipt",
    "invoice": "kind.invoice",
    "statement": "kind.statement",
    "contract": "kind.contract",
    "payslip": "kind.payslip",
    "tax": "kind.tax",
    "ticket": "kind.ticket",
    "policy": "kind.policy",
    "report": "kind.report",
    "form": "kind.form",
    "letter": "kind.letter",
    "manual": "kind.manual",
    "other": "kind.other",
}


def _group_value(by: str, group: str | None) -> str:
    if group is None:
        return t("search.no_group")
    return kind_label(group) if by == "kind" else group


def fields_line(hit: SearchHit) -> Markup | None:
    """``SearchHit.fields_line`` in the page's words and formats: kind, issuer, amount,
    due date, period or document date."""
    parts: list[str] = [p for p in (hit.kind and kind_label(hit.kind), hit.issuer) if p]
    if hit.amount_minor is not None and hit.currency is not None:
        parts.append(formats.amount(hit.amount_minor, hit.currency))
    if hit.due_date:
        parts.append(t("search.field.due", date=_day_text(hit.due_date)))
    if hit.period:
        parts.append(t("search.field.period", period=formats.page_period(hit.period)))
    elif hit.document_date:
        parts.append(t("search.field.dated", date=_day_text(hit.document_date)))
    if not parts:
        return None
    return join(*(join(" · " if i else None, part) for i, part in enumerate(parts)))


def _sums(
    sums: Sums, *, semantic: bool, words: bool = True, hidden: bool = False, text: bool = False
) -> Markup:
    """The totals in one line (``Total: BRL 1,850.00 (1) · USD 48.00 (1)``), what they
    cover under it, and the table by group when one was asked for. ``words``: the search
    had words (the totals add up every match by them); without, every match of the
    filters. ``hidden``: some matches are not listed; only then does the note say so.
    ``text``: the words were matched inside files too, which the totals leave out (as
    ``flib search --sum``, they match names, descriptions and tags only)."""
    parts: list[Markup | None] = []
    if sums.totals:
        amounts = [
            join(
                " · " if i else None,
                formats.amount(total.total_minor, total.currency),
                " ",
                el("span", t("search.total_files", count=total.files), class_="meta"),
            )
            for i, total in enumerate(sums.totals)
        ]
        parts.append(el("p", t("search.total_line", amounts=join(*amounts)), class_="sum-line"))
    else:
        parts.append(el("p", t("search.no_amounts"), class_="sum-line"))
    if words and text:
        note = t("search.totals_note_text")
    elif words and semantic:
        note = t("search.totals_note_semantic")
    else:
        note = t("search.totals_note_more") if hidden else t("search.totals_note")
    if sums.without_amount:
        note = t(
            "search.note_and",
            note=note,
            rest=t("search.without_amount", count=sums.without_amount),
        )
    parts.append(el("p", note, class_="meta"))
    if sums.groups:
        ordered = sorted(
            sums.groups, key=lambda t: (t.group is None, (t.group or "").casefold(), t.currency)
        )
        rows = [
            el(
                "tr",
                el("td", _group_value(str(sums.by), total.group)),
                el("td", formats.amount(total.total_minor, total.currency), class_="num"),
                el("td", total.files, class_="num"),
            )
            for total in ordered
        ]
        by = str(sums.by)
        parts.append(
            el(
                "table",
                el("caption", t("search.by_caption", group=group_label(by))),
                el(
                    "thead",
                    el(
                        "tr",
                        el("th", GROUP_HEADINGS.get(by, by.capitalize()), scope="col"),
                        el("th", t("views.total"), **_NUM),
                        el("th", t("views.files"), **_NUM),
                    ),
                ),
                el("tbody", *rows),
                class_="totals",
            )
        )
    return el("section", *parts, class_="sums", aria_label=t("search.totals"))


# --- CSV export ------------------------------------------------------------------------

CSV_COLUMNS = (
    "path",
    "original_name",
    "category",
    "status",
    "kind",
    "issuer",
    "amount",
    "currency",
    "document_date",
    "due_date",
    "period",
    "processed_at",
    "description",
    "tags",
)
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def cell(value: object, *, number: bool = False) -> str:
    """A CSV cell a spreadsheet never runs as a formula: text that starts like one gets
    a leading apostrophe. ``number``: a decimal amount stays as it is."""
    text = "" if value is None else str(value)
    if number:
        try:
            Decimal(text)
        except InvalidOperation:
            pass
        else:
            return text
    return "'" + text if text.startswith(_FORMULA) else text


EXPORT_LIMIT = 5000
"""Most matches in a CSV export, whatever the page's limit; a last row says when cut."""
CUT_ROW = "search.csv_cut"
"""The message of the CSV's last row when it was cut, in the language of the request."""
TEXT_CUT_ROW = "search.csv_text_cut"
"""The last row when a word was on too many pages to match them all (``Found.cut``)."""


def search_csv(
    config: Config, fields: dict[str, list[str]], *, text_key: TextKey | None = None
) -> tuple[int, bytes, str]:
    """The matches as CSV (status, body, type), or an error page. Up to ``EXPORT_LIMIT``
    matches, not the page's limit; a last row says so when there were more. The same
    matches as the page (``text_key``: inside files too)."""
    form = dataclasses.replace(SearchForm.parse(fields), limit=EXPORT_LIMIT + 1)
    try:
        found = find(config, form, totals=False, text_key=text_key)
    except Unreadable as exc:
        return _plain_error(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
    if found.error:
        return _plain_error(HTTPStatus.BAD_REQUEST, found.error)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    cut = len(found.hits) > EXPORT_LIMIT  # sensitive matches are left out, not counted
    for hit, _ in found.hits[:EXPORT_LIMIT]:
        writer.writerow(
            [
                cell(hit.path),
                cell(hit.original_name),
                cell(hit.category),
                cell(hit.status),
                cell(hit.kind),
                cell(hit.issuer),
                cell(hit.amount, number=True),
                cell(hit.currency),
                cell(hit.document_date),
                cell(hit.due_date),
                cell(hit.period),
                cell(hit.processed_at),
                cell(hit.description),
                cell(", ".join(hit.tags)),
            ]
        )
    if cut:
        writer.writerow([t(CUT_ROW, count=EXPORT_LIMIT).text()])
    if found.cut:
        writer.writerow([cell(t(TEXT_CUT_ROW, words=", ".join(found.cut)).text())])
    return HTTPStatus.OK, out.getvalue().encode("utf-8"), "text/csv; charset=utf-8"


def _plain_error(code: int, text: str) -> tuple[int, bytes, str]:
    return code, (text + "\n").encode("utf-8"), "text/plain; charset=utf-8"


# --- Open and Show in Finder -----------------------------------------------------------

Opener = Callable[[list[str]], int]


def run_open(argv: list[str]) -> int:
    # A fixed binary; the path is one argument, never parsed by a shell.
    result = subprocess.run(  # noqa: S603
        argv, capture_output=True, timeout=OPEN_TIMEOUT, check=False
    )
    return result.returncode


def real_location(path: Path, config: Config) -> Path | None:
    """Where ``path`` really is, when that is in the library or an input folder and the
    way there has no ``..`` and no symbolic link below that folder; else ``None``. (A
    link above the folder, such as ``/var`` to ``/private/var``, is the folder's own.)"""
    text = str(path)
    if not path.is_absolute() or os.path.normpath(text) != text:
        return None
    real = Path(os.path.realpath(text))
    for root in (config.output_root, *config.input_paths):
        if not path.is_relative_to(root):
            continue
        real_root = Path(os.path.realpath(root))
        if real == real_root / path.relative_to(root) and is_within(real, real_root):
            return real
    return None


def openable(path: Path) -> bool:
    """A document macOS shows in its usual app, never a program it would run: a
    regular file (not a folder, a bundle or a link) with no execute bit and an
    extension in ``OPENABLE_EXTENSIONS``, that chose no app of its own (no per-file
    "Open With", no Finder type or creator code) and is not an alias. An attribute
    that cannot be read counts against it. Never raises."""
    try:
        info = os.lstat(path)
        finder = read_xattr(path, _FINDER_INFO)
        open_with = read_xattr(path, _OPEN_WITH)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o111:
        return False
    if path.suffix.lower().removeprefix(".") not in OPENABLE_EXTENSIONS:
        return False
    if open_with is not None:
        return False
    if finder is None:
        return True
    if any(finder[:8]):  # a type or creator code picks the app
        return False
    return not (len(finder) >= 10 and (finder[8] << 8) & _IS_ALIAS)


def open_by_id(
    config: Config,
    fields: dict[str, list[str]],
    *,
    reveal: bool,
    program: str,
    runner: Opener = run_open,
) -> tuple[int, str | None]:
    """Ask macOS to open (or show in Finder) the file with this index id.

    ``(204, None)`` when it was asked; otherwise a status and a message for the
    page, in general words."""
    values = fields.get("id", [])
    if len(values) != 1 or not values[0].isdigit() or len(values[0]) > 18:
        return HTTPStatus.BAD_REQUEST, t("open.no_file")
    if not config.database.exists():
        return HTTPStatus.NOT_FOUND, t("open.not_indexed")
    try:
        with read_index(config) as store:
            row = store.file_by_id(int(values[0]))
    except LookupError:
        return HTTPStatus.NOT_FOUND, t("open.not_indexed")
    except Unreadable as exc:
        return HTTPStatus.SERVICE_UNAVAILABLE, unreadable(exc)
    if row.status not in OPENABLE:
        return HTTPStatus.FORBIDDEN, t("open.not_openable")
    real = real_location(row.current_path, config)
    if real is None:
        return HTTPStatus.FORBIDDEN, t("open.outside")
    try:
        os.lstat(real)
    except OSError:
        return HTTPStatus.NOT_FOUND, t("open.gone")
    if not reveal and not openable(real):
        return HTTPStatus.FORBIDDEN, t("open.not_a_document")
    # The path is one argument after "--": never an option, never parsed by a shell.
    argv = [program, "-R", "--", str(real)] if reveal else [program, "--", str(real)]
    try:
        code = runner(argv)
    except (OSError, subprocess.SubprocessError):
        code = -1
    if code != 0:
        return HTTPStatus.BAD_GATEWAY, t("open.failed")
    return HTTPStatus.NO_CONTENT, None


def problem_page(code: int, text: str, csrf: str | None) -> Page:
    """A refusal as a page with the menu, in the centred card of the session-ended page:
    a title in plain words, one sentence of what to do, and the way back to Status;
    ``csrf`` ``None`` for a browser without the session (no End session button)."""
    title = problem_title(code)
    to_status = el("a", t("problem.to_status"), href="/status", class_="button primary")
    main = el(
        "section",
        el("img", src="/static/icon.png", alt="", width="56", height="56"),
        el("h1", title),
        el("p", prose(sentence(text)), class_="lead"),
        el("p", to_status, class_="acts center"),
        class_="session-card",
    )
    return code, layout(title, "", main, csrf)


PROBLEM_TITLES = {
    400: t("problem.title.400"),
    403: t("problem.title.403"),
    404: t("problem.title.404"),
    413: t("problem.title.413"),
    502: t("problem.title.502"),
    503: t("problem.title.503"),
}
"""The statuses a page refuses with, by a title in plain words."""


def problem_title(code: int) -> Msg:
    return PROBLEM_TITLES.get(code) or t("problem.title.other", code=code)
