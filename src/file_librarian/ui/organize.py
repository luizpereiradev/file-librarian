"""Organize now: a run started from the interface's Status page.

Two steps, as every action of the interface: ``GET /organize`` reads and shows what
a run would do now, and its button posts ``POST /organize`` (``POST_ROUTES``: the
session cookie, the exact origin, the CSRF token), answered with a redirect to the
Status page, which shows the run going on and then what it did.

**What the confirmation shows** is read, never written: the configuration file as it
is on disk (``settings.read``, the file the run reads, not the server's copy), the
lock's holder, the library (``pipeline.library_problem``), whether the provider can
work (an API key found, ``claude`` installed, Ollama answering), and a scan of the
input folders with the index opened read-only: how many new items, duplicates, items
left for a later run (``limits.max_files_per_run``) and items left where they are and
why (protected while the Mac is locked, in iCloud only, still changing...). With a
provider that is not on this Mac it says where each file goes and what goes with it,
in the words ``flib simulate`` uses, and what else leaves (``locality.what_leaves``);
nothing is sent unless that page's button is pressed. With a local provider, or demo
mode, it still says what will be moved.

**The form carries only a pin and a nonce**: the pin is a digest of the
configuration file's bytes and of the items the scan found (their contents' digests,
never a name); the nonce is one this server gave that page, used up by the run it
starts. No field chooses a folder, a provider or a limit: the run uses the saved
configuration and nothing else. The post scans again and refuses a pin that no longer
matches ("changed since the page showed it"), so what runs is what was shown and agreed
to. Items that arrive between the post and the run's own scan are taken too, as by any
run.

**The run is ``flib run`` itself**, a child process (``command``): the same lock,
journal, cost cap, limits, sensitive rules and ``never_send``, its log, the menu bar
item told, everything the command line does, with nothing of its own. It is not a
thread of the server because the server ends when it is idle, on End session, on
Ctrl-C or a signal, and a run must never be cut off by any of them: the child runs in
a session of its own (``start_new_session``, so Ctrl-C in ``flib ui``'s terminal does
not reach it), with ``/dev/null`` for its input and output, in ``/``, and outlives the
server if it has to; the journal and the index say what it did. It gets
``--expect-config <pin of the file>``: it reads the file once and runs only if its
bytes are still the ones the page showed, so a configuration changed between the
click and the start (another provider, another folder) never runs unseen; it
then exits ``EXIT_CHANGED``, and the page asks to look again.

**One run at a time** is the instance lock's job, as everywhere: the confirmation and
the post refuse while a run (scheduled, watch, a terminal's, the menu bar's) or a
simulation holds it; a run that takes it between the post and the child's start
wins, and the child gives way (exit ``cli.EXIT_GAVE_WAY``), which the page says.
Posts are taken one at a time; while this server's run goes on, any post is sent to
the Status page that shows it. A nonce already used (a double click, a resent form,
Back then the button) is sent there too, never a second run; a run that failed or
moved nothing is tried again from a new confirmation, whose nonce is new.

The Ollama readiness check of the confirmation (a ``GET``) asks only an Ollama on this
Mac; one elsewhere is asked by the post, after its checks, with a short timeout.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from typing import Protocol

from file_librarian import activity, credentials, locality, pipeline
from file_librarian.config import OLLAMA_BASE_URL, Config, is_loopback_url
from file_librarian.db.store import Store, load_migrations
from file_librarian.i18n import Msg, formats, t
from file_librarian.lock import holder, simulating
from file_librarian.providers import is_implemented
from file_librarian.scanner import (
    LINKS_KEY,
    SETTLING_KEY,
    HashCache,
    LinkPins,
    ScanError,
    ScanResult,
    Settling,
    SkipReason,
    earlier_libraries,
    scan,
)
from file_librarian.scheduler import watch as watch_mod
from file_librarian.sensitive import sensitive_name
from file_librarian.status import demo_line
from file_librarian.ui import actions, settings
from file_librarian.ui.markup import Markup, banner, csrf_field, el, esc, join, layout, prose
from file_librarian.ui.review import card
from file_librarian.ui.views import BadRequest, Page, local_time, message

ROUTE = "/organize"
REFRESH_SECONDS = 5
"""How often the Status page reloads itself (``<meta http-equiv="refresh">``) while a
run is going on: no script needed."""
EXIT_GAVE_WAY = 75
"""``cli.EXIT_GAVE_WAY``, kept here so the interface does not import the command line."""
EXIT_CHANGED = 76
"""``cli.EXIT_CONFIG_CHANGED``: the configuration file was not the one the page showed."""
LONG_SECONDS = 30 * 60
"""A run going on longer than this gets a line on how to check it from Terminal."""
OLLAMA_TIMEOUT = 3.0
"""Seconds the readiness check waits for Ollama."""
NONCES = 32
"""Nonces kept per server, given and used: a confirmation left open longer than this many
others is refused as changed, and opened again."""
SHOWN_SKIPS = (
    SkipReason.LOCKED,
    SkipReason.CLOUD_ONLY,
    SkipReason.UNREADABLE,
    SkipReason.INPUT_UNREADABLE,
    SkipReason.NOT_WHERE_LEFT,
    SkipReason.TOO_RECENT,
    SkipReason.UNSTABLE,
    SkipReason.IN_PROGRESS,
    SkipReason.TOO_LARGE,
)
"""Items a run would leave where they are that the confirmation counts, by why: the
ones ``flib run`` reports (not hidden files, flib's own folders, ignore patterns)."""

CHANGED = t("organize.changed")
BUSY = t("organize.busy")
SIMULATING = t("organize.simulating")
NOTHING_NEW = t("organize.nothing_new")
UNREADABLE_INPUTS = t("organize.unreadable_inputs")
NOT_STARTED = t("organize.not_started")


# --- what a run would do now ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Preview:
    """What ``POST /organize`` would start now, or why it would not."""

    refusal: str | None = None
    """Why not, in flib's words (a ``Msg``, or text of the core's already in them)."""
    path: Path | None = None
    """The configuration file the run is given (the server's own)."""
    to_settings: bool = False
    """The refusal is fixed on the Settings page (the provider, the file)."""
    quiet: bool = False
    """Nothing new: a note, not a refusal in the danger colour."""
    config: Config | None = None
    config_pin: str = ""
    """``config_edit.pin`` of the file's bytes: what the run is told to expect."""
    pin: str = ""
    """What the form carries: the file and the items found, as digests."""
    new: int = 0
    sent: int = 0
    """At most this many new items go to the provider: the new ones less those of an
    input with a fixed category and those whose name alone makes them sensitive. Never
    fewer than are sent (an answer kept from a simulation is counted, not sent)."""
    unchecked: bool = False
    """Ollama elsewhere: asked once the button is pressed, not by opening the page."""
    duplicates: int = 0
    later: int = 0
    """Ready, but over ``limits.max_files_per_run``: the next run takes them."""
    skipped: tuple[tuple[SkipReason, int], ...] = ()
    forwarded: str | None = None
    """Where Ollama on this Mac says it runs a renamed cloud model (``locality``)."""

    @property
    def items(self) -> int:
        return self.new + self.duplicates


def preview(path: Path | None, *, posted: bool = False) -> Preview:
    """What a run would do now with the configuration file at ``path``. Reads only.
    ``posted``: the post, past its checks, which may ask an Ollama elsewhere."""
    if path is None:
        return Preview(settings.NO_PATH)
    snap = settings.read(path)
    cfg = snap.config
    if cfg is None:
        return Preview(t("organize.config_problem"), to_settings=True)
    if holder(cfg.database) is not None:
        return Preview(SIMULATING if simulating(cfg.database) else BUSY)
    problem = pipeline.library_problem(cfg)
    if problem is not None:
        return Preview(problem)
    trouble = provider_problem(cfg, remote=posted)
    if trouble is not None:
        return Preview(trouble, to_settings=True)
    unchecked = not posted and _ollama_elsewhere(cfg)
    try:
        found = _scan(cfg)
    except actions.Refused as exc:
        return Preview(exc.outcome.text)
    except ScanError:  # its text holds the folders' paths: general words instead
        return Preview(UNREADABLE_INPUTS)
    skipped = _skips(found)
    new, duplicates = len(found.candidates), len(found.duplicates)
    if not new and not duplicates:
        return Preview(NOTHING_NEW, quiet=True, skipped=skipped)
    forwarded = locality.forwarded_host(cfg)
    digests = sorted(
        [c.sha256 for c in found.candidates] + [d.candidate.sha256 for d in found.duplicates]
    )
    pin = _digest(snap.pin, cfg.provider.name, cfg.provider.model, forwarded, *digests)
    return Preview(
        path=path,
        config=cfg,
        config_pin=snap.pin,
        pin=pin,
        new=new,
        sent=_at_most_sent(cfg, found),
        unchecked=unchecked,
        duplicates=duplicates,
        later=found.deferred,
        skipped=skipped,
        forwarded=forwarded,
    )


def _digest(*parts: object) -> str:
    text = "\0".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[: actions.PIN_LENGTH]


def _at_most_sent(config: Config, found: ScanResult) -> int:
    """How many new items may go to the provider (``Preview.sent``): an upper bound,
    known without reading a file."""
    if not config.provider.asks_ai:
        return 0
    count = 0
    for candidate in found.candidates:
        rules = config.input_rules(candidate.input) if candidate.input is not None else None
        if rules is not None and rules.category is not None and not config.names_by_content(rules):
            continue  # an input with a fixed category: never sent, unless named by content
        detect = config.sensitive.detect_secrets
        if detect and sensitive_name(candidate.path.name, config.sensitive.allow_names):
            continue  # left in place, never sent
        count += 1
    return count


def _ollama_elsewhere(config: Config) -> bool:
    p = config.provider
    return p.name == "ollama" and not is_loopback_url(p.base_url or OLLAMA_BASE_URL)


def provider_problem(config: Config, *, remote: bool = True) -> Msg | None:
    """Why the configured provider cannot classify now, in words that point to Settings;
    ``None`` when it can (as far as can be told without sending a file). ``remote``:
    an Ollama elsewhere may be asked (never by opening a page)."""
    p = config.provider
    if not is_implemented(p.name):
        return t("organize.provider.unknown")
    if p.name == "anthropic":
        spec = credentials.key_spec(p)
        if spec is not None and credentials.key_source(p, spec) == "none":
            return t("organize.provider.no_key")
    elif p.name == "claude-code":
        from file_librarian.providers import claude_code

        if claude_code.find_claude(p) is None:
            return t("organize.provider.no_claude")
    elif p.name == "ollama" and (remote or not _ollama_elsewhere(config)):
        from file_librarian.providers import ollama
        from file_librarian.providers.base import ProviderError

        try:
            models = ollama.installed_models(p.base_url, timeout=OLLAMA_TIMEOUT)
        except ProviderError:
            return t("organize.provider.no_ollama")
        if not ollama.has_model(models, p.model):
            return t("organize.provider.no_ollama")
    return None


def _scan(config: Config) -> ScanResult:
    """The scan ``flib run`` starts with, over the index opened read-only: nothing is
    written (the digests, settling times and links it learns stay in memory)."""
    if not config.database.exists():
        return scan(config, lambda _digest: None, hashes=HashCache(), settling=Settling())
    try:
        with Store.open_read_only(config.database) as store:
            version = store.schema_version
            if version > len(load_migrations()):
                raise actions.Refused(t("organize.newer_index"))
            if version < len(load_migrations()):
                raise actions.Refused(t("organize.older_index"))
            return scan(
                config,
                store.file_state,
                hashes=HashCache(watch_mod.stored_hashes(store)),
                settling=Settling.loads(store.meta(SETTLING_KEY)),
                links=LinkPins.loads(store.meta(LINKS_KEY)),
                old_libraries=earlier_libraries(config, *store.filed_places()),
            )
    except sqlite3.Error as exc:
        raise actions.Refused(t("review.unreadable")) from exc


def _skips(found: ScanResult) -> tuple[tuple[SkipReason, int], ...]:
    counts: dict[SkipReason, int] = {}
    for _path, reason in found.skipped:
        if reason in SHOWN_SKIPS:
            counts[reason] = counts.get(reason, 0) + 1
    return tuple((reason, counts[reason]) for reason in SHOWN_SKIPS if reason in counts)


# --- the confirmation -------------------------------------------------------------------


def confirm_page(path: Path | None, csrf: str, query: str, nonce: str = "") -> Page:
    """``GET /organize``: what a run would do now, and its button. Takes no query.
    ``nonce``: the one this page's form carries (``Organizer.issue``)."""
    if query:
        raise BadRequest
    heading = t("organize.title")
    found = preview(path)
    cfg = found.config
    if found.refusal is not None or cfg is None:
        main = card(el("h1", heading), refusal(found), _skipped(found), _back())
        return HTTPStatus.OK, layout(heading, "status", main, csrf)
    leaving = _leaving(cfg, found)
    remote = bool(leaving) and found.items > 0
    parts: list[Markup | None] = [
        el("h1", heading),
        el("p", t("organize.lead", count=found.new), class_="lead") if found.new else None,
        el("p", t("organize.duplicates", count=found.duplicates)) if found.duplicates else None,
        el("p", t("organize.later", count=found.later), class_="note") if found.later else None,
        _skipped(found),
        _who(cfg, found),
        el("p", t("organize.unchecked"), class_="note") if found.unchecked else None,
        _disclosure(cfg, found, leaving) if remote else None,
        _cost(cfg) if remote and found.sent else None,
        el("p", t("organize.undo_note"), " ", t("organize.arrivals"), class_="note"),
        el(
            "form",
            csrf_field(csrf),
            el("input", type="hidden", name="pin", value=found.pin),
            el("input", type="hidden", name="once", value=nonce),
            el("a", t("common.cancel"), href="/status", class_="button"),
            el(
                "button",
                t("organize.send", count=found.items)
                if remote
                else t("organize.go", count=found.items),
                type="submit",
                class_="primary",
            ),
            method="post",
            action=ROUTE,
            class_="confirm",
        ),
    ]
    return HTTPStatus.OK, layout(heading, "status", card(*parts), csrf)


def refusal(found: Preview) -> Markup:
    text = esc(prose(found.refusal or ""))
    more = None
    if found.to_settings:
        more = el("p", el("a", t("organize.to_settings"), href="/settings#s-provider"))
    return banner(text, kind="note" if found.quiet else "error", more=more)


def _skipped(found: Preview) -> Markup | None:
    if not found.skipped:
        return None
    lines = [
        el(
            "li",
            t("organize.skipped", count=count, why=t(f"term.skip.{reason.name.lower()}")),
            el("span", " ", t("organize.skipped_locked"), class_="meta")
            if reason is SkipReason.LOCKED
            else None,
        )
        for reason, count in found.skipped
    ]
    return el("ul", *lines, class_="moves")


def _who(cfg: Config, found: Preview) -> Markup:
    """Who classifies, and, with nothing leaving the Mac, that nothing does."""
    if cfg.provider.name == "fake":
        return message(demo_line(cfg))
    if not cfg.provider.asks_ai and not _leaving(cfg, found):
        return message(t("organize.by_type"))
    label = settings.provider_choices(cfg)[0].label
    if _leaving(cfg, found):
        return el("p", t("organize.who", provider=label))
    return message(t("organize.local", provider=label))


def _leaving(cfg: Config, found: Preview) -> list[locality.Leaves]:
    """What this run sends off the Mac (``locality.what_leaves``): the classification
    request only when some item may be sent to the provider; the index's words to a
    remote embeddings server whenever something is filed (sensitive files, sensitive
    names and ``never_send`` matches are never embedded)."""
    return [
        item
        for item in locality.what_leaves(cfg, forwarded=found.forwarded)
        if found.sent or getattr(item.what, "msg_id", None) != "term.local.to_classify"
    ]


def _disclosure(cfg: Config, found: Preview, leaving: list[locality.Leaves]) -> Markup:
    """What leaves this Mac, said before anything is sent, in the words of
    ``flib simulate`` (``term.simulate.what``'s parts) and ``locality``: how many items
    at most go to the provider when any may, and every place something goes."""
    lines = [el("li", t("organize.leaves", what=item.what, where=item.where)) for item in leaving]
    listed = el("ul", *lines, class_="moves", aria_label=t("organize.leaves_label"))
    if not found.sent:
        return banner(esc(t("organize.leaves_only")), kind="note", more=listed)
    extra = ""
    compat = cfg.provider.name in ("openai-compat", "ollama")
    if cfg.vision.enabled and cfg.provider.name == "anthropic":
        extra = t("term.simulate.what_pages")
    elif cfg.vision.enabled and compat and cfg.provider.vision:
        extra = t("term.simulate.what_images")
    sent = t(
        "organize.sent",
        count=found.sent,
        where=locality.destination(cfg, found.forwarded),
    )
    what = t(
        "organize.what",
        chars=formats.grouped(Decimal(cfg.provider.max_chars_per_file), 0),
        extra=extra,
    )
    return banner(esc(prose(sent)), kind="note", more=join(el("p", prose(what)), listed))


def _cost(cfg: Config) -> Markup:
    cap = cfg.limits.max_cost_usd_per_run
    if cap is None:
        return el("p", prose(t("organize.no_cap")), class_="note")
    return el("p", prose(t("organize.cap", cap=formats.usd(cap, 2))), class_="note")


def _back() -> Markup:
    return el("p", el("a", t("organize.back"), href="/status", class_="button"), class_="confirm")


# --- the run ----------------------------------------------------------------------------


class Child(Protocol):
    """What the interface keeps of the process it started: ``subprocess.Popen``."""

    @property
    def pid(self) -> int: ...

    def poll(self) -> int | None: ...


Launcher = Callable[[list[str]], Child]


def command(config_path: Path, config_pin: str) -> list[str]:
    """``flib run`` for the saved configuration, by this flib's own interpreter, with
    ``-I`` (no ``PYTHON*`` variables, no working folder on the path). Fixed words only:
    the configuration's path is the server's own, the pin a digest."""
    return [
        sys.executable,
        "-I",
        "-m",
        "file_librarian",
        "run",
        "--config",
        str(config_path),
        "--expect-config",
        config_pin,
    ]


def launch(argv: list[str]) -> Child:
    """Start the run, never waiting for it: a session of its own (out of reach of the
    terminal's Ctrl-C and of the server's end), no input, its output dropped (the run's
    log and the index keep what it did), in ``/``."""
    return subprocess.Popen(  # noqa: S603 - fixed words (``command``), no shell
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd="/",
        start_new_session=True,
        close_fds=True,
    )


@dataclass(slots=True)
class Started:
    child: Child
    since: float
    """When it started (``time.time()``)."""
    after: int
    """The newest run before it: its run is the first by hand after this one."""
    items: int
    config: Config
    """The configuration it was started with: its index says what it did."""
    code: int | None = None


@dataclass(frozen=True, slots=True)
class State:
    """What the Status page shows of Organize now."""

    kind: str
    """``idle``, ``running`` (this server's), ``busy`` (another run), ``done``,
    ``gave_way`` or ``failed``."""
    items: int = 0
    since: float = 0.0
    run: activity.RunActivity | None = None
    long: bool = False
    """Going on for more than ``LONG_SECONDS``."""


@dataclass
class Organizer:
    """The one run this server started, if any. Posts are taken one at a time
    (``lock``); the state is read under its own lock by any request thread."""

    launcher: Launcher = launch
    clock: Callable[[], float] = time.time
    lock: threading.Lock = field(default_factory=threading.Lock)
    _state: threading.Lock = field(default_factory=threading.Lock)
    _started: Started | None = None
    _given: OrderedDict[str, str] = field(default_factory=OrderedDict)
    _used: OrderedDict[str, str] = field(default_factory=OrderedDict)

    def running(self) -> bool:
        with self._state:
            started = self._started
        return started is not None and self._code(started) is None

    def issue(self, session: str) -> str:
        """A new nonce for a confirmation page of ``session``."""
        nonce = secrets.token_urlsafe(16)
        with self._state:
            self._given[nonce] = session
            while len(self._given) > NONCES:
                self._given.popitem(last=False)
        return nonce

    def nonce(self, session: str, nonce: str) -> str:
        """``fresh`` (given to this session, not used), ``used`` (it started a run: a
        double click, a resent form) or ``unknown``."""
        with self._state:
            for kind, kept in (("fresh", self._given), ("used", self._used)):
                owner = kept.get(nonce)
                if owner is not None and hmac.compare_digest(owner, session):
                    return kind
        return "unknown"

    def start(self, found: Preview, session: str, nonce: str) -> str | None:
        """Start the run ``found`` showed, using up ``nonce``; why not, if it could not
        be started."""
        cfg, path = found.config, found.path
        if cfg is None or path is None or found.refusal is not None:
            return found.refusal or NOT_STARTED
        try:
            after = activity.newest_run(cfg)
        except activity.ActivityError:
            return t("review.unreadable")
        try:
            child = self.launcher(command(path, found.config_pin))
        except OSError:
            return NOT_STARTED
        with self._state:
            self._started = Started(child, self.clock(), after, found.items, cfg)
            self._given.pop(nonce, None)
            self._used[nonce] = session
            while len(self._used) > NONCES:
                self._used.popitem(last=False)
        return None

    def _code(self, started: Started) -> int | None:
        if started.code is None:
            code = started.child.poll()  # reaps the child once it has ended
            with self._state:
                started.code = code
        return started.code

    def state(self, config: Config) -> State:
        """What to show now. Reads the lock's holder and, once the run ended, the index."""
        with self._state:
            started = self._started
        if started is not None and self._code(started) is None:
            long = self.clock() - started.since > LONG_SECONDS
            return State("running", started.items, started.since, long=long)
        if holder(config.database) is not None:
            return State("busy")
        if started is None:
            return State("idle")
        if started.code == EXIT_GAVE_WAY:
            return State("gave_way")
        if started.code == EXIT_CHANGED:
            return State("changed")
        try:
            runs = activity.manual_runs_after(started.config, started.after)
        except activity.ActivityError:
            runs = []
        run = runs[0] if runs else None
        kind = "done" if started.code == 0 else "failed"
        return State(kind, started.items, started.since, run)


NONCE_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def a_form(fields: dict[str, list[str]]) -> tuple[str, str]:
    """The pin and the nonce, the form's only fields besides the token: anything else
    is a form the page never sends (400), so no request chooses what the run does."""
    if set(fields) - {"csrf", "pin", "once"}:
        raise actions.Malformed("organize")
    nonce = actions.one(fields, "once")
    if nonce is None or not 16 <= len(nonce) <= 43 or not set(nonce) <= NONCE_CHARS:
        raise actions.Malformed("once")
    return actions.a_pin(fields), nonce


# --- on the Status page -----------------------------------------------------------------


def action(state: State) -> Markup:
    """The button in the Status page's title row: a link to the confirmation, while no
    run is going on."""
    if state.kind in ("running", "busy"):
        return Markup("")
    return el("a", t("organize.button"), href=ROUTE, class_="button primary small")


def refresh(state: State) -> Markup:
    """Reload the page every few seconds while a run is going on (no script needed)."""
    if state.kind not in ("running", "busy"):
        return Markup("")
    return el("meta", http_equiv="refresh", content=str(REFRESH_SECONDS))


def section(state: State) -> Markup:
    """The run going on, or what the last one this server started did."""
    reload = el("a", t("organize.reload"), href="/status", class_="button small")
    if state.kind == "running":
        text = t("organize.running", count=state.items, when=_clock(state.since))
        long = el("p", prose(t("organize.long"))) if state.long else None
        return _shown(banner(esc(text), kind="note", actions=reload, more=long))
    if state.kind == "busy":
        return _shown(banner(esc(t("organize.busy_now")), kind="note", actions=reload))
    if state.kind == "gave_way":
        return _shown(banner(esc(t("organize.gave_way")), kind="note"))
    if state.kind == "changed":
        return _shown(banner(esc(t("organize.changed_at_start")), kind="note"))
    if state.kind == "failed":
        to = el("a", t("organize.to_activity"), href="/activity", class_="button small")
        return _shown(banner(esc(prose(t("organize.failed"))), error=True, actions=to))
    if state.kind == "done":
        return _shown(_done(state))
    return Markup("")


def _done(state: State) -> Markup:
    run = state.run
    to = el("a", t("organize.to_activity"), href="/activity", class_="button small")
    if run is None:
        return banner(esc(t("organize.done_nothing")), actions=to)
    row = run.run
    parts = [
        t("activity.organized", count=row.files_moved or 0) if row.files_moved else None,
        t("activity.to_review", count=row.files_review or 0) if row.files_review else None,
        t("activity.duplicates", count=row.files_duplicates or 0) if row.files_duplicates else None,
        t("activity.failed", count=row.errors or 0) if row.errors else None,
    ]
    done = [p for p in parts if p is not None]
    text = t("organize.done", done=join(*_commas(done)) if done else t("activity.no_files"))
    undo = None
    if run.undoable:
        undo = el("a", t("organize.undo"), href=f"/undo?run={row.id}", class_="button small")
    return banner(esc(text), actions=join(to, undo))


def _commas(parts: list[Msg]) -> list[object]:
    out: list[object] = []
    for i, part in enumerate(parts):
        if i:
            out.append(", ")
        out.append(part)
    return out


def _shown(inner: Markup) -> Markup:
    return el("div", inner, class_="outcome organize-state", id="organize")


def _clock(since: float) -> str:
    return local_time(datetime.fromtimestamp(since, UTC).isoformat(timespec="seconds"))
