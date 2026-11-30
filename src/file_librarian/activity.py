"""What flib did, run by run and day by day: the interface's Activity page (#114).

Read-only and lock-free, like ``flib status``: the runs of the last days
(never simulations), newest first, each with what it moved where (the undo
journal, ``operations``), what it set aside as a duplicate, how many
sensitive files it left in place (a count only: a sensitive file is never
listed with details), the index changes it made without moving anything
(``flib fix --done``, renamed categories), its cost, and what its log says
about the Mac being locked: files skipped while it was, a wait for the
unlock and how it ended, or a catch-up run made after it. Logs are kept for
the newest runs only (``runlog.KEEP``), so older runs say nothing about it.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from file_librarian import catchup
from file_librarian.config import Config
from file_librarian.db.store import FileRow, OperationRow, RunRow, Store, load_migrations
from file_librarian.models import FileStatus, OperationStatus, RunTrigger
from file_librarian.runlog import log_path
from file_librarian.status import count_skips, error_kind

DAYS = (7, 30, 90)
"""The windows the Activity page offers, in days."""
DEFAULT_DAYS = 7
MAX_RUNS = 200
"""Most runs listed: a busy watch mode makes many small ones."""
MAX_MOVES = 50
"""Most moves listed per run; the rest are counted."""
MIN_SCHEMA = 17
"""The oldest index the interface reads: every column a row holds is there. Never
migrated from here; an older one is updated by the next run."""


class ActivityError(ValueError):
    """The index cannot be read here; the message says why (never a path)."""


@dataclass(frozen=True, slots=True)
class Move:
    """One journaled move of a run, as the page shows it."""

    file_id: int
    source: Path
    destination: Path
    status: OperationStatus
    """``done``, or ``undone`` once ``flib undo`` put it back; ``failed``..."""
    file_status: FileStatus
    """What the file is now: organized, review, duplicate..."""
    category: str | None
    fix: bool
    """A correction by hand (``flib fix``)."""
    last: bool = False
    """The file's last move still in effect (``flib undo --file`` reverts it), with the
    file still where it put it and its old place free: undo can put it back."""

    @property
    def duplicate(self) -> bool:
        return self.file_status is FileStatus.DUPLICATE


@dataclass(frozen=True, slots=True)
class Unlock:
    """What a run's log says about the Mac being locked."""

    locked: int = 0
    """Files skipped because macOS protects them while the Mac is locked."""
    catch_up: bool = False
    """This run was made after the Mac was unlocked."""
    waited: str | None = None
    """``unlocked``, ``timed out``, ``stopped`` or ``waiting`` when the run waited
    for an unlock; ``elsewhere`` when another run was waiting already."""


@dataclass(frozen=True, slots=True)
class RunActivity:
    run: RunRow
    moves: list[Move] = field(default_factory=list)
    more: int = 0
    """Moves left out past ``MAX_MOVES``."""
    sensitive: int = 0
    index_changes: int = 0
    """Changes to the index that moved nothing."""
    unlock: Unlock = Unlock()
    undoable: bool = False
    """``flib undo --run`` has something to revert: a move or index change in effect."""
    failed: list[tuple[str, str]] = field(default_factory=list)
    """Files the run failed on, left where they were: each one's name and the kind of
    error (``status.error_kind``: the words before the first colon, no path)."""

    @property
    def duplicates(self) -> int:
        return sum(1 for m in self.moves if m.duplicate)


@dataclass(frozen=True, slots=True)
class Day:
    day: date
    """Local date."""
    runs: list[RunActivity]
    quiet: int = 0
    """Runs of the day that found nothing new and did nothing (``did_nothing``): only
    counted, so a day of watch runs does not bury the ones that filed something."""

    @property
    def cost_usd(self) -> float:
        return sum(r.run.cost_usd or 0.0 for r in self.runs)

    @property
    def unpriced(self) -> int:
        return sum(1 for r in self.runs if r.run.cost_usd is None)


@dataclass(frozen=True, slots=True)
class Activity:
    days: int
    """The window asked for."""
    found: list[Day]
    capped: bool = False
    """More runs than ``MAX_RUNS`` in the window: the oldest are left out."""


def local_day(instant: str) -> date:
    """The local date of a UTC ISO instant from the index."""
    moment = datetime.fromisoformat(instant)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone().date()


def collect(
    config: Config,
    days: int = DEFAULT_DAYS,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Activity:
    """The runs of the last ``days`` days; raises ``ActivityError``. Creates nothing."""
    if not config.database.exists():
        return Activity(days, [])
    today = now().astimezone().date()
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time()).astimezone()
    since = start.astimezone(UTC).isoformat(timespec="seconds")
    try:
        with Store.open_read_only(config.database) as store:
            check_schema(store)
            runs = store.runs_since(since, limit=MAX_RUNS + 1)
            capped = len(runs) > MAX_RUNS
            runs = runs[:MAX_RUNS]
            sensitive = store.sensitive_by_run([r.id for r in runs])
            failed = store.failed_by_run([r.id for r in runs])
            found = [
                _run(store, config, run, sensitive.get(run.id, 0), failed.get(run.id, []))
                for run in runs
            ]
    except sqlite3.Error as exc:
        raise ActivityError("cannot read the index") from exc
    grouped: dict[date, list[RunActivity]] = {}
    quiet: dict[date, int] = {}
    for item in found:
        day = local_day(item.run.started_at)
        shown = grouped.setdefault(day, [])
        if did_nothing(item):
            quiet[day] = quiet.get(day, 0) + 1
        else:
            shown.append(item)
    return Activity(days, [Day(d, items, quiet.get(d, 0)) for d, items in grouped.items()], capped)


def manual_runs_after(config: Config, run_id: int) -> list[RunActivity]:
    """The runs started by hand (``flib run``, Organize now) after run ``run_id``, oldest
    first, each as Activity shows it (at most a few: the instance lock lets one run at a
    time). Read-only, like ``collect``; raises ``ActivityError``."""
    if not config.database.exists():
        return []
    try:
        with Store.open_read_only(config.database) as store:
            check_schema(store)
            runs = [
                run
                for run in store.runs_since("", limit=8)
                if run.id > run_id and run.trigger is RunTrigger.MANUAL
            ]
            ids = [r.id for r in runs]
            sensitive = store.sensitive_by_run(ids)
            failed = store.failed_by_run(ids)
            return [
                _run(store, config, run, sensitive.get(run.id, 0), failed.get(run.id, []))
                for run in reversed(runs)
            ]
    except sqlite3.Error as exc:
        raise ActivityError("cannot read the index") from exc


def newest_run(config: Config) -> int:
    """The id of the newest run (never a simulation), 0 before the first; read-only."""
    if not config.database.exists():
        return 0
    try:
        with Store.open_read_only(config.database) as store:
            check_schema(store)
            runs = store.runs_since("", limit=1)
    except sqlite3.Error as exc:
        raise ActivityError("cannot read the index") from exc
    return runs[0].id if runs else 0


def did_nothing(item: RunActivity) -> bool:
    """A finished run that saw no file and changed, cost and waited for nothing."""
    run = item.run
    return (
        run.finished_at is not None
        and not run.files_seen
        and not (run.files_moved or run.files_review or run.files_duplicates or run.errors)
        and not run.cost_usd
        and not (item.moves or item.index_changes or item.failed or item.sensitive)
        and not item.undoable
        and item.unlock == Unlock()
    )


def check_schema(store: Store) -> None:
    version = store.schema_version
    if version > len(load_migrations()):
        raise ActivityError(
            f"the index (schema {version}) is newer than this flib; upgrade file-librarian"
        )
    if version < MIN_SCHEMA:
        raise ActivityError("the index is from an older flib; the next `flib run` updates it")


def _run(
    store: Store,
    config: Config,
    run: RunRow,
    sensitive: int,
    failed: list[tuple[str, str | None]] | None = None,
) -> RunActivity:
    operations = store.operations(run_id=run.id)
    files = store.files_by_ids(sorted({op.file_id for op in operations}))
    last = store.last_done_operations(sorted(files))
    can = {op.id for op in operations if _can_go_back(op, last)}
    moves = [
        _move(op, files[op.file_id], last=op.id in can)
        for op in operations
        if op.file_id in files and files[op.file_id].status is not FileStatus.SENSITIVE
    ]
    changes = store.index_changes(run.id)
    sensitive_moved = any(
        files[op.file_id].status is FileStatus.SENSITIVE for op in operations if op.file_id in files
    )
    done = any(op.status is OperationStatus.DONE for op in operations)
    # Undo is offered when it would put something back: a move whose file is still
    # where it put it, with its old place free; or, for a run that moved nothing,
    # its index changes. Never for moves taken further since.
    in_effect = bool(can) or (not done and bool(changes))
    return RunActivity(
        run=run,
        moves=moves[:MAX_MOVES],
        more=max(0, len(moves) - MAX_MOVES),
        sensitive=sensitive,
        index_changes=len(changes),
        unlock=read_unlock(config.database, run.id),
        undoable=in_effect and not sensitive_moved,
        failed=[(name, error_kind(error)) for name, error in failed or []],
    )


def _can_go_back(op: OperationRow, last: dict[int, int]) -> bool:
    """Undo could put this move back, as far as a look tells (no hashing): it is its
    file's last move, the file is where it put it, and its old place is free."""
    return (
        op.status is OperationStatus.DONE
        and last.get(op.file_id) == op.id
        and os.path.lexists(op.dst_path)
        and not os.path.lexists(op.src_path)
    )


def _move(op: OperationRow, row: FileRow, *, last: bool = False) -> Move:
    return Move(
        file_id=op.file_id,
        source=op.src_path,
        destination=op.dst_path,
        status=op.status,
        file_status=row.status,
        category=row.category,
        fix=op.fix is not None,
        last=last,
    )


_WAITING = catchup.WAITING_LINE.split("{hours}", 1)[0]
_TIMED_OUT = catchup.TIMED_OUT_LINE.split("{hours}", 1)[0]


def read_unlock(database: Path, run_id: int) -> Unlock:
    """What the run's log says about the Mac being locked; nothing without a log."""
    try:
        text = log_path(database, run_id).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return Unlock()
    lines = text.splitlines()
    waited = None
    for line in lines:
        if line.startswith(_WAITING) and waited is None:
            waited = "waiting"
        elif line == catchup.UNLOCKED_LINE:
            waited = "unlocked"
        elif line.startswith(_TIMED_OUT):
            waited = "timed out"
        elif line == catchup.STOPPED_LINE:
            waited = "stopped"
        elif line == catchup.NOT_WAITING_LINE:
            waited = "elsewhere"
    return Unlock(count_skips(lines)["locked"], catchup.CATCH_UP_LINE in lines, waited)


TRIGGERS = {
    RunTrigger.SCHEDULE: "daily run",
    RunTrigger.MANUAL: "by hand",
    RunTrigger.MCP: "from an assistant",
    RunTrigger.REPROCESS: "reprocess",
    RunTrigger.WATCH: "on arrival (watch)",
}
