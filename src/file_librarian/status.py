"""``flib status`` and the periodic summary after a scheduled run (RF-40).

``collect`` reads what waits for the user: files in the review folder,
grouped by why they are there, failed files grouped by the kind of error,
files left in place as sensitive, the last and next run, and this month's
provider cost. It never takes the lock and opens the index read-only (it
neither creates nor migrates it), so it works before the first run and while
a run is going on.

``after_scheduled_run`` is the periodic summary: after a *scheduled* run, at
most once every ``summary.every_days`` (counted in calendar days), and only
when some file has waited in review or failed for ``summary.min_age_days`` or
more, it writes one line to the run log and, with ``summary.notify``, posts
one macOS notification. The notification holds counts only, never a file
name: notifications show on the lock screen. It is in the configuration's
``language`` (#141), never the environment's: launchd starts the scheduled run
with almost none. The run's log line stays English, like every log. Whether it shows at all is up to
macOS (see docs/troubleshooting.md); the log and ``flib status`` are enough on their own,
and a notification that fails never fails the run.

The notification comes from flib's own notifier app when it is built and
current (``notifier``: it shows as "file-librarian" with flib's icon), and
otherwise from ``osascript``, which macOS shows as Script Editor. All
``osascript`` calls go through ``OSASCRIPT`` (tests swap in a fake). Either
way the text is passed as arguments, never written into a script, so nothing
in it can run as AppleScript.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypeVar
from xml.parsers.expat import ExpatError

from file_librarian import notifier, scheduler, textindex
from file_librarian.config import Config, canonical
from file_librarian.db.store import RunRow, Store, WaitingRow, load_migrations
from file_librarian.hashing import file_sha256, is_dataless
from file_librarian.i18n import Msg, formats, language_of, t
from file_librarian.i18n.core import detail, sensitive
from file_librarian.models import FileStatus, ReviewReason, RunTrigger, explain_review
from file_librarian.runlog import log_path
from file_librarian.scanner import SkipReason
from file_librarian.sensitive import RULES_KEY, RULES_UNCHECKED_KEY, RULES_VERSION

OSASCRIPT = "/usr/bin/osascript"
NOTIFICATION_TITLE = "file-librarian"
DUPLICATES_MOVED = "duplicates.first_moved_at"
"""The ``meta`` key holding when a run first set duplicates aside (UTC, RF-21)."""
DUPLICATES_NOTICE_SEEN = "duplicates.notice_seen_at"
"""The ``meta`` key holding when the note about it was shown at a terminal (UTC)."""
SUMMARY_KEY = "summary.last_at"
"""The ``meta`` key holding when the last periodic summary was written (UTC)."""
BACKLOG_KEY = "watch.backlog"
"""The ``meta`` key holding what the last watch start left in the inputs (a count)."""
DAY_CAP_KEY = "limits.day_cap_reached_on"
OUTAGE_KEY = "provider.outage"
"""Runs in a row that ended in a provider outage (``classifier``), since when, and its
kind; ``{}`` once a run reached the provider again."""
"""The ``meta`` key holding the local date automatic runs last reached the daily cost cap."""

# The first schema with what status reads (review reasons, run costs).
_MIN_SCHEMA = 10
# The first schema with the meta table.
_META_SCHEMA = 11
# The skips of the last run worth telling the user about, as its log words them.
_LOGGED_SKIPS = {
    "unreadable": SkipReason.UNREADABLE,
    "cloud_only": SkipReason.CLOUD_ONLY,
    "not_where_left": SkipReason.NOT_WHERE_LEFT,
    "locked": SkipReason.LOCKED,
    "too_recent": SkipReason.TOO_RECENT,
    "input_unreadable": SkipReason.INPUT_UNREADABLE,
}
_SKIP_LINE = re.compile(r"  skip    .*  \((.*)\)")
_SCRIPT = (
    "-e", "on run argv",
    "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
    "-e", "end run",
)  # fmt: skip


class StatusError(Exception):
    """The index cannot be read (written by another version of flib)."""


@dataclass(frozen=True, slots=True)
class ReviewGroup:
    """Files in review for the same reason, with the same suggested category."""

    reason: ReviewReason | None
    suggested: str | None
    count: int
    oldest: datetime

    @property
    def explanation(self) -> str:
        return explain_review(self.reason, self.suggested, None)


@dataclass(frozen=True, slots=True)
class FailedGroup:
    """Failed files with the same kind of error, still retried or given up on."""

    error: str
    """The kind of error: its text up to the first colon (no names or paths)."""
    count: int
    attempts: int
    """The most attempts any of them took."""
    retried: bool
    """Fewer than ``limits.max_attempts``: the next run tries them again."""
    oldest: datetime
    next_try: datetime | None = None
    """Out of attempts on an error that may be the server's: when the first of them is
    tried again (``Store.set_backoff``); ``None`` when they are not."""


@dataclass(frozen=True, slots=True)
class InputCount:
    """How many files flib took from one input folder, and where they are now."""

    index: int
    """1-based, in the configured order (``<input-N>`` in ``flib doctor``)."""
    folder: Path
    filed: int
    """Organized or in review."""
    left: int
    """Left in place: sensitive, skipped, failed, missing."""


@dataclass(frozen=True, slots=True)
class NextRun:
    installed: bool
    loaded: bool
    time: str | None
    at: datetime | None
    """The next scheduled run, local time; ``None`` when nothing is scheduled."""
    error: str | None = None
    mode: str | None = None
    """``daily``, ``watch`` or ``both`` from the agents installed; ``None`` with none."""
    watched: int = 0
    """Input folders the watch agent watches."""
    watch_interval_minutes: int | None = None
    stale_watch: str | None = None
    """The watch agent watches other folders than the inputs: what to do about it."""
    program_current: bool = True
    """False when an agent starts a program that is gone or another install's
    (``scheduler.program_is_current``)."""
    program_runs: bool = True
    """False when an agent's program is gone or cannot start, whichever install looks
    (``scheduler.program_runs``): the only one of these the menu bar shows."""
    interpreter_current: bool = True
    """False when flib's interpreter copy is missing, changed or out of date."""
    exposed: str | None = None
    """Other accounts can change what flib's interpreter loads: the warning
    (``scheduler.interpreter_exposure``)."""


@dataclass(frozen=True, slots=True)
class Outage:
    """Runs in a row that ended in a provider outage: they filed nothing new."""

    runs: int
    since: str
    """When the first of them ran (UTC, ISO 8601)."""
    kind: str
    """``unreachable``, ``overloaded`` or ``rate_limited`` (``ProviderError.outage``)."""


@dataclass(frozen=True, slots=True)
class Status:
    database_exists: bool
    review: list[ReviewGroup]
    failed: list[FailedGroup]
    sensitive: int
    last_run: RunRow | None
    skipped: dict[str, int] | None
    """``unreadable``, ``cloud_only``, ``not_where_left`` and ``locked`` counts from the last
    run's log; ``None`` without one."""
    schedule: NextRun
    month_cost_usd: float
    month_unpriced_runs: int
    last_summary: datetime | None
    duplicates_notice: bool = False
    """The one-time note about duplicates set aside was not seen at a terminal yet."""
    duplicates: int = 0
    """Copies set aside in the duplicates folder (RF-21)."""
    by_input: list[InputCount] | None = None
    """Files per input folder, in the configured order; ``None`` with a single input
    or an index from before #89."""
    last_watch: RunRow | None = None
    """The newest watch-mode run (#90)."""
    automatic_cost_today: float = 0.0
    """What automatic runs (daily and watch) cost today, local time."""
    day_cap_reached: bool = False
    rules_changed: bool = False
    rules_unchecked: int = 0
    """Files the last full ``flib reprocess`` could not read again."""
    """Files were filed under older sensitive rules (``sensitive.RULES_KEY``): ``flib
    reprocess`` checks them again."""
    """Automatic runs reached ``limits.max_cost_usd_per_day`` today."""
    backlog: tuple[int, str | None] | None = None
    """Ready items the last watch start left in the inputs today, and why."""
    automatic_files_today: int = 0
    notifier: notifier.Choice | None = None
    """How a summary would be posted; ``None`` with ``summary.notify`` off."""
    menu_bar: str | None = None
    """The line about the menu bar item (#116); ``None`` when it is not installed."""
    outage: Outage | None = None
    """The provider could not be used in the last runs (``note_outage``)."""
    text: textindex.Counts | None = None
    """Search inside files, with ``search.text.enabled``: how much is indexed (counts only)."""

    @property
    def review_total(self) -> int:
        return sum(g.count for g in self.review)

    @property
    def failed_total(self) -> int:
        return sum(g.count for g in self.failed)

    @property
    def oldest_review(self) -> datetime | None:
        return min((g.oldest for g in self.review), default=None)


# --- reading ---------------------------------------------------------------------------


def collect(
    config: Config, *, now: datetime | None = None, menu_bar: bool = True, probe: bool = True
) -> Status:
    """What waits for the user (see ``_collect``). A full look (``menu_bar`` and
    ``probe``: ``flib status``, the interface, ``flib doctor``) also hands what it
    found to the menu bar item, which then shows launchd's real answer and drops a
    "running" left by a run that was killed; that writes only the item's own state
    file, and only when it is installed."""
    found = _collect(config, now=now, menu_bar=menu_bar, probe=probe)
    if menu_bar and probe:
        from file_librarian import menubar_state  # it builds on this module

        menubar_state.changed(config.database, status=found)
    return found


def _collect(
    config: Config, *, now: datetime | None = None, menu_bar: bool = True, probe: bool = True
) -> Status:
    """What waits for the user. Read-only and lock-free; raises ``StatusError``.
    ``menu_bar=False`` leaves out the menu bar item's own state (what it shows is
    computed from the rest). ``probe=False`` is the cheap form the menu bar item's
    state uses on every write: the schedule from its plists only (no ``launchctl``),
    and no notifier check."""
    now = now or datetime.now(UTC)
    schedule = next_run(now, config.input_paths, probe=probe)
    posting = notifier.choice() if config.summary.notify and probe else None
    menu_line = _menu_bar_line() if menu_bar else None
    if not config.database.exists():
        return Status(
            False, [], [], 0, None, None, schedule, 0.0, 0, None,
            notifier=posting, menu_bar=menu_line,
        )  # fmt: skip
    with Store.open_read_only(config.database) as store:
        version = store.schema_version
        if version > len(load_migrations()):
            raise StatusError(t("term.index.newer", schema=str(version)))
        if version < _MIN_SCHEMA:
            raise StatusError(t("term.index.older"))
        waiting = store.waiting()
        stats = store.stats()
        last_summary = _last_summary(store)
        notice = duplicates_notice_due(store)
        by_input = input_counts(config, store) if len(config.inputs) > 1 else None
        last_watch = store.last_run_by(RunTrigger.WATCH)
        backlog = _backlog(store) if version >= _META_SCHEMA else None
        files_today = store.automatic_files_today()
        cost_today = store.automatic_cost_today()
        capped = version >= _META_SCHEMA and store.meta(DAY_CAP_KEY) == _today()
        older_rules = version >= _META_SCHEMA and store.meta(RULES_KEY) not in (
            None,
            RULES_VERSION,
        )
        unchecked = store.meta(RULES_UNCHECKED_KEY) if older_rules else None
        left_unchecked = int(unchecked) if unchecked and unchecked.isdigit() else 0
        outage = read_outage(store) if version >= _META_SCHEMA else None
        text = (
            textindex.counts(store, config if probe else None)
            if config.search.text.enabled
            else None
        )
    last = stats.last_run
    return Status(
        database_exists=True,
        review=review_groups(waiting),
        failed=failed_groups(waiting, config.limits.max_attempts),
        sensitive=stats.by_status[FileStatus.SENSITIVE.value],
        last_run=last,
        skipped=None if last is None else logged_skips(config.database, last.id),
        schedule=schedule,
        month_cost_usd=stats.month_cost_usd,
        month_unpriced_runs=stats.month_unpriced_runs,
        last_summary=last_summary,
        duplicates=stats.by_status.get(FileStatus.DUPLICATE.value, 0),
        duplicates_notice=notice,
        by_input=by_input,
        last_watch=last_watch,
        backlog=backlog,
        automatic_files_today=files_today,
        automatic_cost_today=cost_today,
        day_cap_reached=capped,
        rules_changed=older_rules,
        rules_unchecked=left_unchecked,
        notifier=posting,
        menu_bar=menu_line,
        outage=outage,
        text=text,
    )


def _menu_bar_line() -> str | None:
    from file_librarian import menubar  # it builds on this module (poses)

    return menubar.status_line(menubar.summary())


def _today() -> str:
    return datetime.now().astimezone().date().isoformat()


def day_cap_line(config: Config) -> Msg:
    """Said once a day, in the log of the run that reached the cap, and by ``flib status``."""
    cap = config.limits.cost_cap_per_day
    if cap is None:
        return t("term.day_cap")
    return t("term.day_cap_amount", cap=formats.later(formats.usd, cap, 2))


def input_counts(config: Config, store: Store) -> list[InputCount] | None:
    """Files per configured input (#89); ``None`` on an index from before it."""
    try:
        counts = store.count_by_input()
    except sqlite3.OperationalError:  # no source_input column until the next run
        return None
    found = []
    for i, entry in enumerate(config.inputs, start=1):
        key = canonical(entry.path)
        by_status: dict[str, int] = {}
        for folder, statuses in counts.items():
            if canonical(Path(folder)) == key:
                for status, n in statuses.items():
                    by_status[status] = by_status.get(status, 0) + n
        filed = by_status.get(FileStatus.ORGANIZED.value, 0) + by_status.get(
            FileStatus.REVIEW.value, 0
        )
        found.append(InputCount(i, entry.path, filed, sum(by_status.values()) - filed))
    return found


def sensitive_files(config: Config) -> list[tuple[Path, str | None]]:
    """Every file left in place as sensitive, with why (``flib status --sensitive``).

    Names and paths: for the terminal on this Mac only, never for ``flib doctor``,
    notifications or the MCP server. Read-only, like ``collect``.
    """
    if not config.database.exists():
        return []
    with Store.open_read_only(config.database) as store:
        try:
            return store.sensitive_files()
        except sqlite3.OperationalError:  # an index from before reasons were recorded
            rows = store.conn.execute(
                "SELECT current_path FROM files WHERE status = 'sensitive' ORDER BY current_path"
            )
            return [(Path(r[0]), None) for r in rows]


T = TypeVar("T")


def waiting_copies(config: Config) -> list[tuple[Path, Path]]:
    """Copies of a file left in place as sensitive that wait, unfiled, at the top of an
    input folder: ``(copy, the sensitive file)``. A run skips such a copy as already
    processed (its content's row is the sensitive one), so without this nothing would
    name it (``flib status --sensitive``, on this Mac only).

    Only a regular file of the same size as a sensitive one is hashed, with
    ``limits.max_hash_bytes``; hidden items, links, folders and anything only in
    iCloud are never read. Read-only, like ``collect``.
    """
    if not config.database.exists():
        return []
    with Store.open_read_only(config.database) as store:
        try:
            rows = store.conn.execute(
                """SELECT current_path, sha256, size_bytes FROM files
                   WHERE status = 'sensitive' AND is_unit = 0 AND duplicate_of IS NULL"""
            ).fetchall()
        except sqlite3.OperationalError:  # an index from before duplicates were recorded
            return []
    by_size: dict[int, dict[str, Path]] = {}
    for path, sha256, size in rows:
        if isinstance(size, int) and size > 0:
            by_size.setdefault(size, {})[sha256] = Path(path)
    return [
        (copy, original)
        for copy, original in copies_at_top(config, by_size)
        if canonical(original) != canonical(copy)
    ]


def copies_at_top(config: Config, by_size: dict[int, dict[str, T]]) -> list[tuple[Path, T]]:
    """The regular files at the top of an input folder whose size and content are in
    ``by_size`` (size, then SHA-256, to what the caller keeps for it): ``(file, kept)``.

    Only a file of a wanted size is hashed, with ``limits.max_hash_bytes``; hidden
    items, links, folders and anything only in iCloud are never read. Read-only."""
    found: list[tuple[Path, T]] = []
    if not by_size:
        return found
    limit = config.limits.max_hash_bytes
    for folder in config.input_paths:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            same_size = by_size.get(st.st_size)
            if (
                same_size is None
                or not stat.S_ISREG(st.st_mode)
                or st.st_flags & stat.UF_HIDDEN
                or is_dataless(st)
            ):
                continue
            path = Path(entry.path)
            try:
                kept = same_size.get(file_sha256(path, limit=limit))
            except OSError:  # unreadable, locked, grew past the limit
                continue
            if kept is not None:
                found.append((path, kept))
    return found
    limit = config.limits.max_hash_bytes
    for folder in config.input_paths:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            same_size = by_size.get(st.st_size)
            if (
                same_size is None
                or not stat.S_ISREG(st.st_mode)
                or st.st_flags & stat.UF_HIDDEN
                or is_dataless(st)
            ):
                continue
            path = Path(entry.path)
            try:
                original = same_size.get(file_sha256(path, limit=limit))
            except OSError:  # unreadable, locked, grew past the limit
                continue
            if original is not None and canonical(original) != canonical(path):
                found.append((path, original))
    return found


def render_sensitive(
    found: list[tuple[Path, str | None]], copies: list[tuple[Path, Path]] | None = None
) -> list[str]:
    copies = copies or []
    if not found and not copies:
        return [t("term.sensitive.none")]
    lines: list[str] = []
    if found:
        lines.append(t("term.status.sensitive", files=_files(len(found))))
    for path, reason in found:
        why = sensitive(reason) if reason else t("term.sensitive.no_reason")
        lines.append(t("term.sensitive.item", path=formats.printable(str(path)), why=why))
    if copies:
        lines.append(t("term.sensitive.copies", files=_files(len(copies))))
    for copy, original in copies:
        lines.append(
            t(
                "term.sensitive.copy",
                path=formats.printable(str(copy)),
                original=formats.printable(str(original)),
            )
        )
    lines.append(t("term.sensitive.renamed"))
    return lines


def duplicates_notice_due(store: Store) -> bool:
    """Duplicates were set aside, and the note about it was not seen at a terminal."""
    try:
        moved = store.meta(DUPLICATES_MOVED)
        seen = store.meta(DUPLICATES_NOTICE_SEEN)
    except sqlite3.OperationalError:  # no meta table yet
        return False
    return moved is not None and seen is None


def acknowledge_duplicates_notice(store: Store) -> None:
    store.set_meta(DUPLICATES_NOTICE_SEEN, datetime.now(UTC).isoformat(timespec="seconds"))


def duplicates_notice(config: Config) -> Msg:
    """The note shown until a run by hand prints it to a terminal (RF-21)."""
    return t("term.duplicates_notice", folder=config.duplicates_folder)


def _last_summary(store: Store) -> datetime | None:
    try:
        value = store.meta(SUMMARY_KEY)
    except sqlite3.OperationalError:  # schema 10: no meta table until the next run
        return None
    return None if value is None else _when(value)


def review_groups(rows: Iterable[WaitingRow]) -> list[ReviewGroup]:
    groups: dict[tuple[ReviewReason | None, str | None], list[datetime]] = {}
    for row in rows:
        if row.status is FileStatus.REVIEW:
            key = (row.review_reason, row.review_category)
            groups.setdefault(key, []).append(_when(row.processed_at))
    found = [ReviewGroup(r, s, len(times), min(times)) for (r, s), times in groups.items()]
    return sorted(found, key=lambda g: (-g.count, g.oldest))


def failed_groups(rows: Iterable[WaitingRow], max_attempts: int) -> list[FailedGroup]:
    groups: dict[tuple[str, bool, bool], list[WaitingRow]] = {}
    for row in rows:
        # A ``missing`` row in ``waiting`` is a copy that failed to take it over (RF-21).
        if row.status in (FileStatus.FAILED, FileStatus.MISSING):
            waits = bool(row.retry_after)
            retried = row.attempts < max_attempts and not waits
            key = (error_kind(row.last_error), retried, waits)
            groups.setdefault(key, []).append(row)
    found = [
        FailedGroup(
            error=kind,
            count=len(members),
            attempts=max(m.attempts for m in members),
            retried=retried,
            oldest=min(_when(m.processed_at) for m in members),
            next_try=min(_when(m.retry_after) for m in members if m.retry_after) if waits else None,
        )
        for (kind, retried, waits), members in groups.items()
    ]
    return sorted(found, key=lambda g: (-g.count, g.oldest))


def error_kind(error: str | None) -> str:
    """``classification failed: <details>`` -> ``classification failed``.

    The details can hold a path or a file name, so only the words before the
    first colon are kept.
    """
    kind = (error or "").split(":", 1)[0].strip()
    return kind[:60] if kind else "unknown error"


def logged_skips(database: Path, run_id: int) -> dict[str, int] | None:
    """How many items the run skipped as unreadable or only in iCloud, from its log."""
    log = log_path(database, run_id)
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return count_skips(lines)


def count_skips(lines: Iterable[str]) -> dict[str, int]:
    """How many lines of a run log are skips, per kind of ``_LOGGED_SKIPS``."""
    counts = dict.fromkeys(_LOGGED_SKIPS, 0)
    for line in lines:
        match = _SKIP_LINE.fullmatch(line)
        if match is None:
            continue
        for key, reason in _LOGGED_SKIPS.items():
            if match.group(1).startswith(reason.value):
                counts[key] += 1
    return counts


def next_run(now: datetime, inputs: list[Path] | None = None, *, probe: bool = True) -> NextRun:
    """The daily run's next start, from the installed agent (``None`` if not active)."""
    try:
        state = scheduler.status(probe=probe)
    # A plist that is not one (XML cut short: ExpatError) or not of the shape flib
    # writes is "cannot be read", as Settings says it: never a failed Status page.
    except (
        scheduler.ScheduleError,
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        ExpatError,
    ) as exc:
        return NextRun(False, False, None, None, str(exc))
    at = None
    if state.installed and state.loaded and state.time is not None:
        hour, minute = (int(part) for part in state.time.split(":"))
        local = now.astimezone()
        at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if at <= local:
            at += timedelta(days=1)
    return NextRun(
        state.installed,
        state.loaded,
        state.time,
        at,
        mode=state.mode,
        watched=len(state.watch_paths),
        watch_interval_minutes=state.watch_interval_minutes,
        stale_watch=None if inputs is None else scheduler.stale_watch_message(state, inputs),
        program_current=state.program_current,
        program_runs=state.program_runs,
        interpreter_current=state.interpreter_current,
        exposed=state.exposed,
    )


def _when(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# --- showing ---------------------------------------------------------------------------


def render(
    status: Status, config: Config, *, now: datetime | None = None, private: bool = False
) -> list[str]:
    """``flib status`` as lines, in the language in use. ``private`` hides suggested
    categories that are not configured (model-written text), for ``flib doctor``."""
    now = now or datetime.now(UTC)
    lines: list[str] = []
    if config.provider.name == "fake":  # never left on by mistake: said first, every time
        lines.append(warning(demo_line(config)))
    if not status.database_exists:
        lines.append(t("term.status.no_run"))
    else:
        if status.outage is not None:
            lines.append(outage_line(status.outage))
        lines.extend(_review_lines(status, config, now, private=private))
        lines.extend(_failed_lines(status, config, now))
        if status.sensitive:
            lines.append(t("term.status.sensitive", files=_files(status.sensitive)))
        if status.rules_changed and status.rules_unchecked:
            lines.append(t("term.status.rules_changed_left", count=status.rules_unchecked))
        elif status.rules_changed:
            lines.append(t("term.status.rules_changed"))
        if status.duplicates_notice:
            lines.append(duplicates_notice(config))
        if status.duplicates:
            lines.append(
                t(
                    "term.status.duplicates",
                    folder=config.duplicates_folder,
                    files=_files(status.duplicates),
                )
            )
        lines.extend(_input_lines(status, private=private))
        lines.extend(_last_run_lines(status, config))
        lines.extend(_text_lines(status))
    lines.extend(_schedule_lines(status.schedule))
    if status.notifier is not None and status.schedule.installed:
        lines.append(notifier_line(status.notifier))
    if status.menu_bar is not None:
        lines.append(status.menu_bar)
    if status.database_exists:
        lines.extend(_watch_lines(status, config))
        cost = formats.usd(status.month_cost_usd)
        if status.month_unpriced_runs:
            runs = t("term.runs", count=status.month_unpriced_runs)
            lines.append(t("term.status.month_unpriced", cost=cost, runs=runs))
        else:
            lines.append(t("term.status.month", cost=cost))
    return lines


def demo_line(config: Config) -> Msg:
    """The demo provider is in use: no AI decides anything."""
    from file_librarian.providers.fake import catch_all

    return t(
        "term.status.demo",
        category=catch_all([c.name for c in config.categories], config.language),
    )


def _text_lines(status: Status) -> list[str]:
    """Search inside files: how many files are indexed, how many wait; never a name."""
    found = status.text
    if found is None:
        return []
    states = found.by_state
    lines: list[str] = [
        t(
            "term.status.text",
            count=found.indexed,
            partial=states.get("partial", 0),
            unreadable=states.get("unreadable", 0),
        )
    ]
    if found.pending:
        lines.append(t("term.status.text_pending", count=found.pending))
    if found.skipped is not None:
        lines.append(t("term.status.text_skipped", why=t(f"term.text.why.{found.skipped}")))
    return lines


def notifier_line(choice: notifier.Choice) -> Msg:
    if choice.kind == "app":
        return t("term.status.notifier_app")
    return t("term.status.notifier_osascript", reason=choice.reason)


def is_warning(line: str) -> bool:
    """A line of ``render`` or ``cost_cap_lines`` that is a warning (for stderr)."""
    return isinstance(line, Msg) and line.msg_id == "term.warning"


def warning(text: str) -> Msg:
    """``warning: <text>`` (``aviso: ...``)."""
    return t("term.warning", text=text)


def _watch_lines(status: Status, config: Config) -> list[str]:
    """The last watch run and what automatic runs cost today (#90)."""
    lines: list[str] = []
    watching = status.schedule.mode in ("watch", "both")
    run = status.last_watch
    if run is not None:
        lines.append(
            t(
                "term.status.last_watch",
                when=_local(run.finished_at or run.started_at),
                organized=t("activity.organized", count=run.files_moved or 0),
                review=t("activity.to_review", count=run.files_review or 0),
            )
        )
    elif watching:
        lines.append(t("term.status.last_watch_none"))
    if watching or status.schedule.installed or status.automatic_cost_today:
        if config.provider.cost_unknown:
            files = config.limits.files_cap_per_day
            seen = status.automatic_files_today
            provider = config.provider.name
            if files is None:
                lines.append(t("term.status.today_unpriced", provider=provider, seen=seen))
            else:
                lines.append(
                    t("term.status.today_unpriced_cap", provider=provider, seen=seen, cap=files)
                )
        else:
            cap = config.limits.cost_cap_per_day
            cost = formats.usd(status.automatic_cost_today)
            if cap is None:
                lines.append(t("term.status.today", cost=cost))
            else:
                lines.append(t("term.status.today_cap", cost=cost, cap=formats.usd(cap, 2)))
    if status.day_cap_reached:
        lines.append(day_cap_line(config))
    if status.backlog is not None:
        count, reason = status.backlog
        if reason:
            lines.append(t("term.status.backlog_why", count=count, why=detail(reason)))
        else:
            lines.append(t("term.status.backlog", count=count))
    return lines


def note_outage(store: Store, kind: str | None) -> None:
    """After a run: one more run in a row that ended in a provider outage (``kind``), or,
    with ``None``, a run that reached the provider, which clears the record."""
    if kind is None:
        if store.meta(OUTAGE_KEY) not in (None, "{}"):
            store.set_meta(OUTAGE_KEY, "{}")
        return
    old = read_outage(store)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    runs, since = (old.runs + 1, old.since) if old is not None else (1, now)
    store.set_meta(OUTAGE_KEY, json.dumps({"runs": runs, "since": since, "kind": kind}))


def read_outage(store: Store) -> Outage | None:
    try:
        value = json.loads(store.meta(OUTAGE_KEY) or "{}")
    except (ValueError, sqlite3.OperationalError):
        return None
    if not isinstance(value, dict) or not value.get("runs"):
        return None
    return Outage(int(value["runs"]), str(value.get("since", "")), str(value.get("kind", "")))


def outage_line(outage: Outage) -> Msg:
    """``flib status``'s line about a provider that could not be used lately."""
    try:
        since = formats.moment(datetime.fromisoformat(outage.since).astimezone())
    except ValueError:
        since = outage.since
    return warning(t("term.status.outage", count=outage.runs, since=since))


def note_backlog(store: Store, count: int, reason: str | None) -> None:
    """What the last watch start left (``scheduler.watch``); ``reason`` kept from before
    when this start ran nothing."""
    if count <= 0:
        store.set_meta(BACKLOG_KEY, "{}")
        return
    try:
        old = json.loads(store.meta(BACKLOG_KEY) or "{}")
    except ValueError:
        old = {}
    reason = reason or (old.get("reason") if isinstance(old, dict) else None)
    value = {"count": count, "reason": reason, "day": _today()}
    store.set_meta(BACKLOG_KEY, json.dumps(value))


def backlog_reason(outcome: object) -> str | None:
    """Why a watch run left ready items behind, from its outcome."""
    if outcome is None:
        return None
    report = getattr(outcome, "report", None)
    if getattr(outcome, "day_cap_reached", False):
        return "daily cap reached"
    if report is not None and report.errors:
        return "provider failing"
    if getattr(outcome, "deferred", 0):
        return "over max_files_per_run or the per-run cost cap"
    return None


def _backlog(store: Store) -> tuple[int, str | None] | None:
    try:
        value = json.loads(store.meta(BACKLOG_KEY) or "{}")
    except ValueError:
        return None
    if not isinstance(value, dict) or value.get("day") != _today() or not value.get("count"):
        return None
    reason = value.get("reason")
    return int(value["count"]), str(reason) if reason else None


def cost_cap_lines(config: Config) -> list[str]:
    """The caps on what automatic runs spend, for ``check-config``, ``doctor`` and
    ``flib schedule``; a warning (``is_warning``) when no cost cap can work."""
    cap = config.limits.cost_cap_per_day
    lines: list[str] = [
        t("term.cost_cap_none")
        if cap is None
        else t("term.cost_cap", cap=formats.later(formats.usd, cap, 2))
    ]
    if config.provider.cost_unknown:
        files = config.limits.files_cap_per_day
        limit = (
            t("settings.costs.unlimited")
            if files is None
            else t("settings.costs.files_cap", files=files)
        )
        lines.append(
            warning(t("settings.costs.no_prices", provider=config.provider.name, limit=limit))
        )
    return lines


def explained(reason: ReviewReason | None, suggested: str | None) -> Msg:
    """``models.explain_review`` (with no confidence) in the language in use."""
    if reason is ReviewReason.LOW_CONFIDENCE:
        if suggested:
            return t("term.explain.low_confidence_suggested", suggested=suggested)
        return t("term.explain.low_confidence")
    if reason is ReviewReason.UNKNOWN_CATEGORY:
        return t("term.explain.unknown_category", suggested=suggested or "?")
    if reason is ReviewReason.CATEGORY_REMOVED:
        return t("term.explain.category_removed")
    if reason is ReviewReason.MOVED_BY_HAND:
        return t("term.explain.moved_by_hand")
    if reason is ReviewReason.UNREAD:
        return t("term.explain.unread")
    return t("term.explain.unknown")


def _review_lines(status: Status, config: Config, now: datetime, *, private: bool) -> list[str]:
    folder = config.review_folder
    oldest = status.oldest_review
    if oldest is None:
        return [t("term.status.review_none", folder=folder)]
    lines: list[str] = [
        t(
            "term.status.review",
            files=_files(status.review_total),
            folder=folder,
            age=_age(now - oldest),
        )
    ]
    configured = {c.name for c in config.categories}
    for group in status.review:
        suggested = group.suggested
        if private and suggested is not None and suggested not in configured:
            suggested = "<other>"
        why = explained(group.reason, suggested)
        lines.append(t("term.status.group", count=f"{group.count:>3}", text=why))
    return lines


def _input_lines(status: Status, *, private: bool) -> list[str]:
    """Files per input folder; ``private`` names them ``<input-N>`` (``flib doctor``)."""
    if not status.by_input:
        return []
    lines: list[str] = [t("term.status.by_input")]
    for count in status.by_input:
        name = f"<input-{count.index}>" if private else str(count.folder)
        left = t("term.left_in_place", count=count.left)
        lines.append(t("term.status.input", name=name, filed=count.filed, left=left))
    return lines


def _failed_lines(status: Status, config: Config, now: datetime) -> list[str]:
    if not status.failed:
        return []
    lines: list[str] = [t("term.status.failed", files=_files(status.failed_total))]
    limit = config.limits.max_attempts
    for group in status.failed:
        if group.next_try is not None:
            when = formats.moment(group.next_try.astimezone())
            note = t("term.status.next_try", attempts=group.attempts, when=when)
        elif group.retried:
            note = t("term.status.retried", attempts=group.attempts, limit=limit)
        else:
            note = t("term.status.given_up", attempts=group.attempts)
        lines.append(
            t(
                "term.status.failed_group",
                count=f"{group.count:>3}",
                error=detail(group.error),
                note=note,
                age=_age(now - group.oldest),
            )
        )
    return lines


TRIGGERS = {
    RunTrigger.SCHEDULE: "js.trigger.schedule",
    RunTrigger.MANUAL: "js.trigger.manual",
    RunTrigger.MCP: "js.trigger.mcp",
    RunTrigger.WATCH: "js.trigger.watch",
    RunTrigger.REPROCESS: "js.trigger.reprocess",
}
"""Who started a run, in the Status page's words: one source for the page, the
menu bar item and ``flib status``."""


def last_run_summary(run: RunRow) -> Msg:
    """The last run in one line, as the Status page writes it (``js.last_run``)."""
    review: Msg = t("activity.to_review", count=run.files_review or 0)
    if run.files_duplicates:
        duplicates = t("activity.duplicates", count=run.files_duplicates)
        review = t("term.and", first=review, second=duplicates)
    return t(
        "js.last_run",
        when=_local(run.finished_at or run.started_at),
        trigger=t(TRIGGERS[run.trigger]),
        organized=t("activity.organized", count=run.files_moved or 0),
        review=review,
        failed=t("activity.failed", count=run.errors or 0),
        cost=t("common.no_cost_recorded") if run.cost_usd is None else formats.usd(run.cost_usd),
    )


def _last_run_lines(status: Status, config: Config) -> list[str]:
    run = status.last_run
    if run is None:
        return [t("term.status.last_run_none")]
    lines: list[str] = [t("term.status.last_run", summary=last_run_summary(run))]
    skipped = status.skipped or {}
    parts: list[Msg] = []
    for key in _LOGGED_SKIPS_SHOWN:
        if skipped.get(key):
            parts.append(t(f"term.skipped.{key}", count=skipped[key]))
    if parts:
        lines.append(t("term.status.skipped", parts=listed(parts)))
    if skipped.get("locked"):
        lines.append(t("term.indented", text=locked_advice(skipped["locked"], config)))
    return lines


_LOGGED_SKIPS_SHOWN = (
    "unreadable", "cloud_only", "not_where_left", "locked", "input_unreadable", "too_recent",
)  # fmt: skip


def listed(parts: list[Msg]) -> Msg:
    """Messages joined with commas, in the language of the message they go in."""
    joined = parts[0]
    for part in parts[1:]:
        joined = t("term.and", first=joined, second=part)
    return joined


def locked_advice(count: int, config: Config) -> Msg:
    """What to do about files skipped because the Mac was locked (no names)."""
    if config.schedule.wait_for_unlock_hours > 0:
        return t("term.locked_advice_wait", count=count)
    return t("term.locked_advice", count=count)


def _schedule_lines(schedule: NextRun) -> list[str]:
    if schedule.error is not None:
        return [t("term.schedule.unknown", error=schedule.error)]
    if not schedule.installed:
        return [t("term.schedule.none")]
    lines: list[str] = []
    if not schedule.program_runs:
        lines.append(warning(t("term.schedule.program_dead")))
    elif not schedule.program_current:
        lines.append(warning(t("term.schedule.program_other")))
    elif not schedule.interpreter_current:
        lines.append(warning(t("term.schedule.interpreter_stale")))
    if schedule.exposed:
        lines.append(warning(schedule.exposed))
    if schedule.mode in ("watch", "both"):
        state = t("term.schedule.on") if schedule.loaded else t("term.schedule.not_loaded")
        lines.append(
            t(
                "term.schedule.watch",
                state=state,
                folders=t("term.schedule.folders", count=schedule.watched),
                minutes=schedule.watch_interval_minutes,
            )
        )
        if schedule.stale_watch:
            lines.append(warning(schedule.stale_watch))
    if schedule.mode == "watch":
        return lines
    if schedule.at is None:
        lines.append(t("term.schedule.daily_not_loaded"))
    else:
        lines.append(t("term.schedule.next", when=formats.moment(schedule.at), time=schedule.time))
    return lines


def to_json(status: Status, config: Config, *, now: datetime | None = None) -> str:
    """``flib status --json``: the same facts, ages in whole days, times in ISO 8601."""
    now = now or datetime.now(UTC)
    oldest = status.oldest_review
    run = status.last_run
    data = {
        "database_exists": status.database_exists,
        "review": {
            "folder": config.review_folder,
            "total": status.review_total,
            "oldest_days": None if oldest is None else (now - oldest).days,
            "groups": [
                {
                    "reason": None if g.reason is None else g.reason.value,
                    "suggested_category": g.suggested,
                    "explanation": g.explanation,
                    "count": g.count,
                    "oldest_days": (now - g.oldest).days,
                }
                for g in status.review
            ],
        },
        "failed": {
            "total": status.failed_total,
            "max_attempts": config.limits.max_attempts,
            "groups": [
                {
                    "error": g.error,
                    "count": g.count,
                    "attempts": g.attempts,
                    "retried": g.retried,
                    "oldest_days": (now - g.oldest).days,
                }
                for g in status.failed
            ],
        },
        "sensitive": status.sensitive,
        "by_input": None
        if status.by_input is None
        else [
            {"input": str(c.folder), "filed": c.filed, "left_in_place": c.left}
            for c in status.by_input
        ],
        "duplicates": {
            "folder": config.duplicates_folder,
            "total": status.duplicates,
            "notice_pending": status.duplicates_notice,
        },
        "last_run": None
        if run is None
        else {
            "run_id": run.id,
            "trigger": run.trigger.value,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "files_seen": run.files_seen,
            "files_moved": run.files_moved,
            "files_review": run.files_review,
            "files_duplicates": run.files_duplicates,
            "errors": run.errors,
            "cost_usd": run.cost_usd,
            "skipped": status.skipped,
        },
        "schedule": {
            "installed": status.schedule.installed,
            "loaded": status.schedule.loaded,
            "mode": status.schedule.mode,
            "time": status.schedule.time,
            "next_run": None if status.schedule.at is None else status.schedule.at.isoformat(),
            "watched_folders": status.schedule.watched,
            "watch_min_interval_minutes": status.schedule.watch_interval_minutes,
            "last_watch_run": None
            if status.last_watch is None
            else {
                "run_id": status.last_watch.id,
                "finished_at": status.last_watch.finished_at,
                "files_moved": status.last_watch.files_moved,
            },
        },
        "today": {
            "automatic_cost_usd": status.automatic_cost_today,
            "max_cost_usd_per_day": config.limits.cost_cap_per_day,
            "cap_reached": status.day_cap_reached,
        },
        "month": {
            "cost_usd": status.month_cost_usd,
            "runs_with_unknown_cost": status.month_unpriced_runs,
        },
        "summary": {
            "notify": config.summary.notify,
            "notifier": None
            if status.notifier is None
            else {"kind": status.notifier.kind, "reason": status.notifier.reason},
            "every_days": config.summary.every_days,
            "min_age_days": config.summary.min_age_days,
            "last_at": None if status.last_summary is None else status.last_summary.isoformat(),
        },
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def _files(count: int) -> Msg:
    return t("term.files", count=count)


def _age(delta: timedelta) -> Msg:
    days = delta.days
    if days < 1:
        return t("term.less_than_a_day")
    return t("js.days", count=days)


def _local(text: str) -> str:
    return formats.moment(_when(text).astimezone())


# --- the periodic summary --------------------------------------------------------------


def summary_text(review: int, failed: int, not_where_left: int = 0, locked: int = 0) -> Msg:
    """The notification's body: counts only, nothing that names a file."""
    parts: list[Msg] = []
    if review:
        parts.append(t("notify.review", count=review))
    if failed:
        parts.append(t("menu.failed", count=failed))
    if not_where_left:
        parts.append(t("notify.reconcile", count=not_where_left))
    if locked:
        parts.append(t("notify.locked", count=locked))
    return t("notify.summary", parts=listed(parts))


def after_scheduled_run(
    config: Config, *, now: datetime | None = None, not_where_left: int = 0, locked: int = 0
) -> list[str]:
    """The periodic summary, when one is due: lines for the run log (else none).

    Due when some file has waited in review or failed for ``min_age_days``, or
    the run skipped ``not_where_left`` copies of filed files that are not where
    flib left them (RF-21), and the last summary was ``every_days`` or more
    calendar days ago. Files skipped as ``locked`` (readable only while the
    Mac is unlocked) are counted in it; they make it due on their own only
    when the scheduled run does not wait for an unlock
    (``schedule.wait_for_unlock_hours: 0``). The time is
    recorded before notifying, so a notification that fails is not retried
    on every run.
    """
    settings = config.summary
    now = now or datetime.now(UTC)
    with Store.open(config.database) as store:
        waiting = store.waiting()
        cutoff = now - timedelta(days=settings.min_age_days)
        stuck = not_where_left or (locked and config.schedule.wait_for_unlock_hours == 0)
        waited = bool(stuck) or any(_when(row.processed_at) <= cutoff for row in waiting)
        if waited and (last := store.meta(SUMMARY_KEY)) is not None:
            days = (now.astimezone().date() - _when(last).astimezone().date()).days
            waited = days >= settings.every_days
        if not waited:
            return []
        with store.transaction():
            store.set_meta(SUMMARY_KEY, now.astimezone(UTC).isoformat(timespec="seconds"))
    review = sum(1 for row in waiting if row.status is FileStatus.REVIEW)
    text = summary_text(review, len(waiting) - review, not_where_left, locked)
    lines: list[str] = [t("term.summary", text=text)]
    if locked:
        lines.append(locked_advice(locked, config))
    if settings.notify:
        # The configuration's language, never the environment's (launchd gives none).
        problem = notify(text.text(language_of(config)))
        if problem is not None:
            lines.append(warning(t("term.summary_not_shown", problem=problem)))
    return lines


def notify(text: str, title: str = NOTIFICATION_TITLE) -> str | None:
    """Post a macOS notification; returns why it failed, or ``None``. Never raises.

    Through the notifier app when it is ready; through ``osascript`` when it is not, or
    when launching it failed."""
    if notifier.state() is None and notifier.post(text, title) is None:
        return None
    return _notify_osascript(text, title)


def _notify_osascript(text: str, title: str) -> str | None:
    try:
        # A fixed binary and script; the text goes in as arguments (argv), never as code.
        result = subprocess.run(  # noqa: S603
            [OSASCRIPT, *_SCRIPT, "--", text, title],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc) or type(exc).__name__
    if result.returncode != 0:
        return result.stderr.strip()[:200] or f"osascript exited with {result.returncode}"
    return None
