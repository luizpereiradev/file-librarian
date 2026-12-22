"""The whole run, stage by stage: scan, context, classify, plan, execute.

``run`` is what ``flib run`` and ``flib simulate`` call, and what the tests
drive with a fake provider. A simulation stops after planning: it moves
nothing and records no run or file state, but it does keep the
classifications it paid for in the cache, so the ``flib run`` that follows
reuses them. A real run holds the instance lock from the first read of the
index to the last write.

An automatic run (the daily run, or watch mode) also keeps to
``limits.max_cost_usd_per_day``: what automatic runs cost today, local time,
counts against it (``runs.cost_usd``), and the run's own cap is lowered to
what is left. Once nothing is left, it sends no file to the provider; files of
inputs with a fixed category (but those it would ask a name for), cached answers and
duplicates still go ahead.
With a provider whose cost is unknown (``ProviderConfig.cost_unknown``) the
cost cannot stop anything, so ``limits.max_files_per_day`` limits how many
files today's automatic runs may see instead. If the provider stops the run
(``FatalProviderError``) after calls were billed, a run row still records
that cost, so the cap counts it.

A watch run (#90) takes only items quiet for ``schedule.watch_quiet_seconds``
(``Config.for_watch``) and, when more are ready than ``max_files_per_run``,
new arrivals before items an earlier watch run left behind.

An automatic run waits up to ``lock_wait`` seconds for the instance lock. Once
it holds it, the menu bar item is told a run started (``menubar_state``).

Before anything else, the library must be reachable: an ``output_root``
whose parent folder is missing (a disk that is not connected) stops a run or
simulation at once (``LibraryUnavailableError``), with nothing read, sent or
moved and no attempt counted against any file. A folder at the top of an
input that an earlier ``output_root`` was (``scanner.earlier_libraries``) is
never taken as an item.

``before_send``, when given, hears how many files would go to the provider and
roughly what they cost (``classifier.Estimate``) before any is sent; it says
whether to go on (``flib simulate`` asks the user). A simulation then takes the
instance lock for its sending (``lock.simulation_lock``: not while it asks), and
gives way (``AlreadyRunningError``) to a run going on, which is sending the same
files; a scheduled run that finds a simulation sending gives way quietly instead.
``progress`` hears of each file before it is classified (``classifier.Progress``).

When the provider stops the run (``FatalProviderError``), the error carries how
many items the run left where they were (``untouched``). When the sending
stopped (``Outcome.outage``: throttling that persisted, or several files in a
row failing the way a server can), the files not sent yet wait for the next run
as ``deferred``, with no attempt counted. The run records it for ``flib
status`` (``status.note_outage``), and the first file classified clears it.

With ``search.semantic.enabled``, a real run ends by embedding the rows that
are new or changed (``embeddings.refresh``). That step never fails the run: a
problem is reported in ``Outcome.embedding`` and retried by the next run.

With ``search.text.enabled``, it then indexes the words of what it filed and reads
older files for ``search.text.backfill_seconds`` (``textindex.text_after_run``), on
this Mac, never failing the run (``Outcome.text``).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path

from file_librarian import menubar_state
from file_librarian.classifier import (
    CACHE_DAYS,
    Estimate,
    Progress,
    classify_all,
    correction_examples,
    estimate_contexts,
    rule_decisions,
)
from file_librarian.config import Config
from file_librarian.context import build_context_safely
from file_librarian.db.store import Store
from file_librarian.embeddings import RefreshReport, refresh
from file_librarian.executor import RECHECK_HASH_MAX_BYTES, RunReport, execute, recover
from file_librarian.i18n import Msg, t
from file_librarian.lock import instance_lock, simulation_lock
from file_librarian.models import CategoryRule, FileStatus, Rules, RunMode, RunTrigger
from file_librarian.planner import Plan, plan
from file_librarian.providers.base import FatalProviderError, Outage, Provider
from file_librarian.scanner import (
    LINKS_KEY,
    SETTLING_KEY,
    Candidate,
    HashCache,
    LinkPins,
    ScanError,
    ScanMemory,
    ScanResult,
    Settling,
    earlier_libraries,
    scan,
)
from file_librarian.scheduler import watch as watch_mod
from file_librarian.sensitive import RULES_KEY, RULES_VERSION
from file_librarian.status import DUPLICATES_MOVED, note_outage
from file_librarian.textindex import TextReport, text_after_run, tidy, trickle


@dataclass(slots=True)
class Outcome:
    scan: ScanResult
    plan: Plan
    report: RunReport | None
    """``None`` for a simulation."""
    recovered: int = 0
    cost_usd: float = 0.0
    """Estimated provider cost; leaves out calls at unknown prices (see ``cost_known``)."""
    deferred: int = 0
    """Left for the next run: over ``max_files_per_run`` or the cost cap."""
    cached: int = 0
    """Classifications reused from an earlier simulate or run, at no cost."""
    cost_known: bool = True
    """False when the provider's prices are unknown; the run then records no cost."""
    embedding: RefreshReport | None = None
    """Semantic search's vectors made after the run; ``None`` when it is off or simulated."""
    day_cap_reached: bool = False
    """An automatic run that left files for later because of ``limits.max_cost_usd_per_day``."""
    outage: tuple[Outage, str] | None = None
    """The provider's outage that stopped the sending, and its error: the files not
    classified are in ``deferred``, none failed."""
    sent: int = 0
    """Files sent to the provider."""
    declined: bool = False
    """``before_send`` said not to send: nothing was classified, planned or moved."""
    answered: int = 0
    """Files the provider answered for (cached for ``flib run``); fewer than ``sent``
    when it refused some, for load or for good."""
    internal_errors: tuple[str, ...] = ()
    """Tracebacks of providers' unexpected exceptions, for the run's log only."""
    text: TextReport | None = None
    """Search inside files: what was indexed after the run; ``None`` when it is off."""


log = logging.getLogger(__name__)


class LibraryUnavailableError(ScanError):
    """The library (``output_root``) cannot be reached: nothing was read or moved."""


def library_problem(config: Config) -> Msg | None:
    """Why the library cannot take files now, or ``None``. ``output_root`` and the folders
    above it may not exist yet: a real run creates them (``_make_library``). It stops
    only when they cannot be made: the first missing one is a disk's mount point
    (``/Volumes/<name>``: the disk is not connected), or the folder it would go in
    cannot be written."""
    root = config.output_root
    if root.is_dir():
        return None
    if root.exists() or root.is_symlink():
        return t("term.library.not_folder", root=str(root))
    missing = root
    while not missing.parent.exists() and missing.parent != missing:
        missing = missing.parent
    if missing.parent == Path("/Volumes"):
        return t("term.library.disk", root=str(root), missing=str(missing))
    above = missing.parent
    if not above.is_dir() or not os.access(above, os.W_OK | os.X_OK):
        return t("term.library.missing", root=str(root), missing=str(missing))
    return None


def _make_library(config: Config) -> None:
    """Create the folders above ``output_root`` that are missing (``ensure_folder``
    creates ``output_root`` itself, refusing symlinks inside it)."""
    try:
        config.output_root.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise LibraryUnavailableError(
            t("term.library.missing", root=str(config.output_root), missing=str(exc.filename))
        ) from exc


def rules_for(config: Config, store: Store | None = None) -> Rules:
    """The rules for the provider; with a store, past corrections become examples."""
    examples = correction_examples(store.current_corrections(), config) if store is not None else ()
    return Rules(
        categories=tuple(CategoryRule(c.name, c.hint) for c in config.categories),
        language=config.language,
        examples=examples,
        date_order=config.naming.date_order,
    )


def run(
    config: Config,
    provider: Provider,
    *,
    simulate: bool,
    trigger: RunTrigger = RunTrigger.MANUAL,
    now: float | None = None,
    lock_wait: float = 0.0,
    memory: ScanMemory | None = None,
    progress: Progress | None = None,
    before_send: Callable[[Estimate], bool] | None = None,
) -> Outcome:
    """``memory``: digests and future-dated items a watch process already knows.
    ``progress`` and ``before_send``: see the module's notes."""
    if trigger is RunTrigger.WATCH:
        config = config.for_watch()
    problem = library_problem(config)
    if problem is not None:
        raise LibraryUnavailableError(problem)
    hooks = _Hooks(progress, before_send)
    if simulate:
        with Store.open(config.database) as store:
            return _run(
                config, provider, store, simulate=True, trigger=trigger, now=now, memory=memory,
                hooks=hooks,
            )  # fmt: skip
    with instance_lock(config.database, wait=lock_wait):
        # The menu bar item turns busy; it is told again when the lock is released.
        menubar_state.changed(config.database)
        with Store.open(config.database) as store:
            outcome = _run(
                config, provider, store, simulate=False, trigger=trigger, now=now, memory=memory,
                hooks=hooks,
            )  # fmt: skip
    if outcome.text is not None and outcome.text.skipped is None:
        # Older files are read with the lock released, taken back only to write.
        later = trickle(config, trigger, partial(instance_lock, config.database))
        if later is not None:
            outcome.text.indexed += later.indexed
            outcome.text.parts += later.parts
            outcome.text.recorded += later.recorded
            outcome.text.pending = later.pending
    return outcome


@dataclass(frozen=True, slots=True)
class _Hooks:
    progress: Progress | None = None
    before_send: Callable[[Estimate], bool] | None = None


def _run(
    config: Config,
    provider: Provider,
    store: Store,
    *,
    simulate: bool,
    trigger: RunTrigger,
    now: float | None,
    memory: ScanMemory | None = None,
    hooks: _Hooks = _Hooks(),
) -> Outcome:
    recovered = 0 if simulate else recover(store, config)
    if not simulate:
        tidy(store)  # marks of parts deleted since, whatever the configuration says now
    store.prune_cache(max_age_days=CACHE_DAYS)
    config, files_left = _files_capped(config, store, trigger, simulate=simulate)
    # Every run reuses the digests the last scan kept (watch's, or the last run's), by
    # device, inode, size, mtime, ctime and birth time: a backlog, or a large file left
    # in place, is not read again by each run while it is unchanged.
    hashes = memory.hashes if memory is not None else HashCache(watch_mod.stored_hashes(store))
    settling = memory.settling if memory is not None else Settling.loads(store.meta(SETTLING_KEY))
    # The executor re-hashes only small files before moving: a larger one going ahead
    # on a cached digest is read again by the scan.
    hashes.verify_above = RECHECK_HASH_MAX_BYTES
    links = LinkPins.loads(store.meta(LINKS_KEY))
    try:
        found = scan(
            config,
            store.file_state,
            now=now,
            prefer=_prefer(store, trigger),
            hashes=hashes,
            settling=settling,
            links=links,
            old_libraries=earlier_libraries(config, *store.filed_places()),
        )
    finally:
        hashes.verify_above = None
    if not simulate:
        store.set_meta(SETTLING_KEY, settling.dumps())
        if store.meta(RULES_KEY) is None:
            # The rules the library's files were filed under: today's for a new index,
            # "before versions were kept" for one with files already filed.
            filed = store.stats().by_status
            old = filed.get("organized", 0) + filed.get("review", 0)
            store.set_meta(RULES_KEY, "1" if old else RULES_VERSION)
        store.set_meta(LINKS_KEY, links.dumps())
        if memory is None:  # a watch process keeps its own (``watch.keep_memory``)
            watch_mod.keep_hashes(store, hashes)
    contexts = [build_context_safely(c, config) for c in found.candidates]
    read = list(contexts)  # for search inside files, once the files are filed
    # Files of inputs with a fixed category are never sent: no provider call, no cost (#89),
    # unless the input names them by content and they have something to send.
    ruled, contexts = rule_decisions(contexts, config, provider)
    capped, left_today = _day_capped(config, store, trigger, simulate=simulate)
    rules = rules_for(config, store)
    if hooks.before_send is not None and contexts:
        estimate = estimate_contexts(contexts, provider, rules, capped, store)
        estimate = replace(estimate, others=len(ruled) + len(found.duplicates))
        if not hooks.before_send(estimate):
            return Outcome(found, Plan(), None, declined=True)
    # A simulation holds the instance lock while it sends, as a run does: never the same
    # files sent (and paid for) twice by a simulation and the run going on beside it.
    # Not while ``before_send`` waits for an answer, which would hold up the daily run.
    sending = simulation_lock(config.database) if simulate and contexts else nullcontext()
    try:
        back = {c.sha256 for c in found.candidates if c.returning}
        with sending:
            classified = classify_all(
                contexts, provider, rules, capped, cache=store, progress=hooks.progress,
                returning=back,
            )  # fmt: skip
    except FatalProviderError as exc:
        exc.untouched = len(found.candidates) + len(found.duplicates)
        # What was billed counts toward the daily cap; with unknown prices (``None``) the
        # files seen count toward limits.max_files_per_day.
        spent = getattr(exc, "spent", 0.0)
        if not simulate and (spent is None or spent > 0):
            run_id = store.start_run(RunMode.RUN, trigger)
            store.finish_run(
                run_id, seen=len(found.candidates), moved=0, review=0, errors=0, cost_usd=spent
            )
        raise
    if not simulate:
        if classified.outage is not None:
            note_outage(store, classified.outage[0])
        elif classified.answered:
            note_outage(store, None)  # the provider classified a file again
    day_cap_reached = left_today is not None and (left_today <= 0 or bool(classified.deferred))
    if files_left is not None and (files_left <= 0 or found.deferred):
        day_cap_reached = True
    # Duplicates are never classified: no provider call, no cost (RF-21).
    planned = plan(
        [*ruled, *classified.decisions],
        config,
        today=date.fromtimestamp(now) if now is not None else None,
        duplicates=found.duplicates,
        made_by_flib=store.flib_folders(),
        units=store.unit_paths(),
    )
    deferred = found.deferred + len(classified.deferred)
    if simulate:
        return Outcome(
            found,
            planned,
            None,
            cost_usd=classified.cost_usd,
            deferred=deferred,
            cached=classified.cached,
            cost_known=classified.cost_known,
            outage=classified.outage,
            sent=classified.sent,
            answered=classified.answered,
        )
    if planned.moves():
        _make_library(config)
    report = execute(
        planned,
        config,
        store,
        trigger=trigger,
        provider=provider.name,
        model=config.provider.model,
        seen=len(found.candidates) + len(found.duplicates),
        deferred=deferred,
        cost_usd=classified.run_cost,
        inputs=found.inputs,
    )
    forgot = False
    for item in report.items:
        if item.status is FileStatus.SKIPPED and item.note.startswith("changed since"):
            hashes.forget(item.source)  # the re-hash disagreed: never reuse that digest
            forgot = True
    if forgot and memory is None:
        watch_mod.keep_hashes(store, hashes)
    if report.count(FileStatus.DUPLICATE, moved=True) and store.meta(DUPLICATES_MOVED) is None:
        # Remembered so the one-time note about duplicates is shown (``status.py``).
        store.set_meta(DUPLICATES_MOVED, datetime.now(UTC).isoformat(timespec="seconds"))
    return Outcome(
        found,
        planned,
        report,
        recovered,
        classified.cost_usd,
        deferred,
        classified.cached,
        classified.cost_known,
        embed_after_run(config, store),
        day_cap_reached,
        classified.outage,
        classified.sent,
        internal_errors=tuple(classified.internal_errors),
        text=text_after_run(config, store, read, trigger),
    )


def _prefer(store: Store, trigger: RunTrigger) -> Callable[[Candidate], bool] | None:
    """For a watch run: new arrivals first, so a backlog never keeps them out."""
    if trigger is not RunTrigger.WATCH:
        return None
    handled = watch_mod.handled_keys(store)
    return lambda candidate: watch_mod.item_key(candidate) not in handled


def _files_capped(
    config: Config, store: Store, trigger: RunTrigger, *, simulate: bool
) -> tuple[Config, int | None]:
    """With a provider whose cost is unknown, an automatic run sees at most what is left
    of ``limits.max_files_per_day``; that number, or ``None`` when it does not bind."""
    cap = config.limits.files_cap_per_day
    if simulate or cap is None or not trigger.automatic or not config.provider.cost_unknown:
        return config, None
    left = cap - store.automatic_files_today()
    if left >= config.limits.max_files_per_run:
        return config, None
    limits = config.limits.model_copy(update={"max_files_per_run": max(left, 0)})
    return config.model_copy(update={"limits": limits}), left


def _day_capped(
    config: Config, store: Store, trigger: RunTrigger, *, simulate: bool
) -> tuple[Config, float | None]:
    """The configuration to classify with, and what the daily cap leaves today when that
    is less than the run's own cap (``None`` when the daily cap does not bind)."""
    cap = config.limits.cost_cap_per_day
    if simulate or cap is None or not trigger.automatic or not config.provider.asks_ai:
        return config, None
    left = cap - store.automatic_cost_today()
    per_run = config.limits.max_cost_usd_per_run
    if per_run is not None and per_run <= left:
        return config, None
    limits = config.limits.model_copy(update={"max_cost_usd_per_run": max(left, 0.0)})
    return config.model_copy(update={"limits": limits}), left


def embed_after_run(config: Config, store: Store) -> RefreshReport | None:
    """Vectors for new and changed rows; any failure is reported, never raised."""
    if not config.search.semantic.enabled:
        return None
    try:
        result = refresh(store, config)
    except Exception as exc:  # the files are filed already; never fail the run for this
        result = RefreshReport(error=f"{type(exc).__name__}: {exc}"[:300])
    if result.error:
        log.warning("semantic search: embedding failed, retried next run: %s", result.error)
    return result
