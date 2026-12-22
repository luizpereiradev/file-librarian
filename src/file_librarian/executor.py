"""Stage 5: apply a plan, journaling every move (RF-11, RF-12, RF-18, RF-34).

The caller holds the instance lock. For each planned move:

1. the file's index row is written and the move is journaled as ``planned``;
2. the item must still look exactly as it did at scan time (same mtime and
   size), otherwise it is left alone and retried next run;
3. the destination folder is created, refusing symlinks on the way;
4. ``move_no_replace`` renames atomically and never overwrites; if the name
   was taken in the meantime, the next free ``-N`` name is tried. When the
   destination is on another volume, ``fsops.copy_move`` copies, verifies and
   only then deletes the source (RF-33), journaling each phase on the entry
   (``copy_phase``: copying, copied, placed);
5. the journal entry becomes ``done`` and the index row points at the new place
   (with the review reason, for an item sent to review);
6. an organized item gets its category as a Finder tag (RF-36), recorded on
   the journal entry so undo removes exactly that tag. A tag failure is only
   a warning: the move stands.

A duplicate (RF-21) is moved the same way, journaled and undoable, into the
duplicates folder, and gets a row of its own (status ``duplicate``, pointing
at its original's row) and no Finder tag. Its original is checked again
first: if it is no longer filed with that content, the copy stays and
nothing is recorded. An item whose content's row is ``missing`` takes that
row over: the move is journaled on it, and the row is rewritten only once
the item is in place; an item that stays (failed, sensitive) or whose move
fails leaves it as it was.

``relocate`` does the same for files already in the library (``flib
reprocess``, RF-37), as one run with trigger ``reprocess``: the index row is
left as it is until the file is at its new place, and the entry carries the
status and category the file gets there, so then the row, the entry and the
Finder tags change together (or a failed move changes nothing). A change of
review reason is journaled with the run (``index_changes``), so undo gives the
old one back.

Each run records its provider cost (``runs.cost_usd``) when it finishes:
``None`` when the provider's prices are unknown.

A crash between 1 and 5 leaves a ``planned`` entry that ``recover`` resolves
at the start of the next run by looking at where the file actually is (for a
copy, by its phase: see ``fsops.resume_copy``). An entry made by ``flib fix``
is resolved as a whole fix (see ``fix``); one made by ``flib reprocess`` is
finished if the file reached its destination, and otherwise fails without
touching the file's row. Nothing is ever deleted, except the
source of a cross-volume move once its verified copy is in place.
"""

from __future__ import annotations

import errno
import logging
import os
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import partial
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any

from file_librarian._lazy import lazy
from file_librarian.config import Config
from file_librarian.db.store import FileRow, OperationRow, Store
from file_librarian.fields import to_minor
from file_librarian.finder_tags import tag_moved, untag_restored
from file_librarian.fix import complete_interrupted, swap_tag
from file_librarian.fsops import (
    CrossVolumeError,
    DestinationExistsError,
    Journal,
    UnavailableError,
    copy_move,
    ensure_folder,
    entry_identity,
    folder_identity,
    has_exact_name,
    move_no_replace,
    new_copy_key,
    require_rename_excl,
    resume_copy,
    volume_of,
    volume_uuid,
)
from file_librarian.hashing import check_content, unit_manifest
from file_librarian.models import (
    Classification,
    CopyPhase,
    FileContext,
    FileRecord,
    FileStatus,
    NameChoice,
    OperationStatus,
    ReviewReason,
    RunMode,
    RunTrigger,
)
from file_librarian.naming import candidate_names
from file_librarian.planner import Plan, PlannedItem
from file_librarian.protection import LOCKED_NOW, LockedOutError
from file_librarian.reconcile import content_at
from file_librarian.spotlight import (
    comment_filed,
    comment_text,
    due,
    follow,
    has_comment,
    may_comment,
    written_for,
)
from file_librarian.undo import record_restored, unit_identity

if TYPE_CHECKING:
    from file_librarian import context
else:
    # Not on the path of `flib --version` (cli imports this module): its extractors are heavy.
    context = lazy("file_librarian.context")

# A full disk or quota is not the file's fault: the item is retried every run.
_ENVIRONMENTAL = frozenset({errno.ENOSPC, errno.EDQUOT})

log = logging.getLogger(__name__)


@dataclass(slots=True)
class ItemResult:
    source: Path
    status: FileStatus
    destination: Path | None
    note: str
    warning: str | None = None
    """Something that went wrong without failing the item, e.g. a Finder tag."""
    original: Path | None = None
    """For a duplicate, where its original is."""


@dataclass(slots=True)
class RunReport:
    run_id: int | None
    items: list[ItemResult] = field(default_factory=list)
    deferred: int = 0

    def count(self, status: FileStatus, *, moved: bool | None = None) -> int:
        return sum(
            1
            for i in self.items
            if i.status is status and (moved is None or (i.destination is not None) is moved)
        )

    @property
    def moved(self) -> int:
        return sum(1 for i in self.items if i.destination is not None)

    @property
    def errors(self) -> int:
        return self.count(FileStatus.FAILED)


def execute(
    plan: Plan,
    config: Config,
    store: Store,
    *,
    trigger: RunTrigger,
    provider: str,
    model: str,
    seen: int,
    deferred: int = 0,
    cost_usd: float | None = None,
    inputs: Mapping[Path, tuple[int, int]] | None = None,
) -> RunReport:
    """Apply ``plan`` as one run. ``cost_usd``: what classifying it cost (``None``: unknown).
    ``inputs``: each input folder's identity when it was scanned (``ScanResult.inputs``)."""
    run_id = store.start_run(RunMode.RUN, trigger)
    report = RunReport(run_id, deferred=deferred)
    for item in plan.items:
        report.items.append(_apply(item, config, store, run_id, provider, model, inputs))
    store.finish_run(
        run_id,
        seen=seen,
        moved=report.count(FileStatus.ORGANIZED, moved=True),
        review=report.count(FileStatus.REVIEW, moved=True),
        errors=report.errors,
        cost_usd=cost_usd,
        duplicates=report.count(FileStatus.DUPLICATE, moved=True),
    )
    return report


def file_record(
    item: PlannedItem, status: FileStatus, provider: str, model: str, error: str | None = None
) -> FileRecord:
    ctx = item.context
    # Only files that were classified get a description; only organized ones a category.
    answer = item.classification if status in {FileStatus.ORGANIZED, FileStatus.REVIEW} else None
    if status is FileStatus.SENSITIVE:
        return FileRecord(
            sha256=ctx.sha256,
            original_path=ctx.path,
            current_path=ctx.path,
            status=status,
            extension=ctx.extension,
            size_bytes=ctx.size_bytes,
            is_unit=ctx.is_unit,
            source_url=ctx.source_urls[0] if ctx.source_urls else None,
            source_input=ctx.input,
            sensitive_by=ctx.metadata.sensitive_by,
            sensitive_reason=ctx.metadata.sensitive,
        )
    if answer is not None and item.by_rule:
        # Filed by its input's fixed category: no AI answer to keep, only the
        # category and the words of its name (#89).
        return FileRecord(
            sha256=ctx.sha256,
            original_path=ctx.path,
            current_path=ctx.path,
            status=status,
            extension=ctx.extension,
            size_bytes=ctx.size_bytes,
            is_unit=ctx.is_unit,
            source_url=ctx.source_urls[0] if ctx.source_urls else None,
            category=answer.category if status is FileStatus.ORGANIZED else None,
            tags=tuple(answer.tags),
            layout_date=item.layout_date.isoformat() if item.layout_date else None,
            source_input=ctx.input,
            by_rule=True,
        )
    # Filed by its extension: no AI said anything about it, so no description, confidence or
    # model is kept; ``provider`` says how it was filed (``reprocess.filed_by_type``).
    read = answer if not item.by_type else None
    return FileRecord(
        sha256=ctx.sha256,
        original_path=ctx.path,
        current_path=ctx.path,
        status=status,
        extension=ctx.extension,
        size_bytes=ctx.size_bytes,
        is_unit=ctx.is_unit,
        source_url=ctx.source_urls[0] if ctx.source_urls else None,
        category=answer.category if answer and status is FileStatus.ORGANIZED else None,
        description=read.description if read else None,
        tags=tuple(answer.tags) if answer else (),
        confidence=read.confidence if read else None,
        attempts=1 if status is FileStatus.FAILED else 0,
        last_error=error,
        provider=provider if answer else None,
        model=model if read else None,
        name_choice=item.name_choice if answer else None,
        name_choice_reason=answer.name_choice_reason if answer and item.name_choice else None,
        review_reason=item.review_reason if status is FileStatus.REVIEW else None,
        review_category=item.review_category if status is FileStatus.REVIEW else None,
        document_date=_document_date(answer),
        issuer=answer.issuer if answer else None,
        layout_date=item.layout_date.isoformat()
        if item.layout_date and status is FileStatus.ORGANIZED
        else None,
        **answer_fields(answer),
        source_input=ctx.input,
        # Named by content, its category its input's: marked so for ``flib reprocess``.
        by_rule=item.pinned and status is FileStatus.ORGANIZED,
    )


def answer_fields(answer: Classification | None) -> dict[str, Any]:
    """The structured fields of an answer (#88) as ``FileRecord`` keeps them: the amount
    in minor units, dates as ISO text; all ``None`` without an answer."""
    if answer is None:
        return dict.fromkeys(("amount_minor", "currency", "due_date", "period", "kind"))
    return {
        "amount_minor": to_minor(answer.amount, answer.currency),
        "currency": answer.currency,
        "due_date": answer.due_date.isoformat() if answer.due_date else None,
        "period": answer.period,
        "kind": answer.kind,
    }


def _document_date(answer: Classification | None) -> str | None:
    """The answer's document date as the index stores it, for category layouts (#86)."""
    when = answer.document_date if answer else None
    return when.isoformat() if when else None


def _apply(
    item: PlannedItem,
    config: Config,
    store: Store,
    run_id: int,
    provider: str,
    model: str,
    inputs: Mapping[Path, tuple[int, int]] | None = None,
) -> ItemResult:
    ctx = item.context
    if item.original is not None:
        return _apply_duplicate(item, config, store, run_id, inputs)
    known = store.file_by_sha256(ctx.sha256)
    # A file found again after reconcile marked its content ``missing`` takes over
    # that row, but only once it is actually moved (RF-21).
    takeover = known.id if known is not None and known.status is FileStatus.MISSING else None
    if item.destination is None:
        if takeover is not None:
            # The row stays ``missing``; a failure still counts toward max_attempts, and
            # one that may be the server's waits and comes back, like any other file's.
            if item.status is FileStatus.FAILED:
                with store.transaction():
                    store.count_attempt(takeover, item.reason)
                    if item.backoff:
                        store.set_backoff(takeover, config.limits.max_attempts, pause=item.pause)
            return ItemResult(ctx.path, item.status, None, item.reason)
        error = item.reason if item.status is FileStatus.FAILED else None
        with store.transaction():
            file_id = store.upsert_file(
                file_record(item, item.status, provider, model, error), run_id=run_id
            )
            if item.status is FileStatus.FAILED and item.backoff:
                store.set_backoff(file_id, config.limits.max_attempts, pause=item.pause)
        return ItemResult(ctx.path, item.status, None, item.reason)

    record = file_record(item, item.status, provider, model)
    return _place(item, record, config, store, run_id, takeover=takeover, inputs=inputs)


def _apply_duplicate(
    item: PlannedItem,
    config: Config,
    store: Store,
    run_id: int,
    inputs: Mapping[Path, tuple[int, int]] | None = None,
) -> ItemResult:
    """Move a duplicate to the duplicates folder, if its original is still filed (RF-21).

    The original is checked again right before: its row must be organized or
    in review and the file there must still have this content (not read if it
    is only in iCloud). Otherwise the copy stays and nothing is recorded; the
    next run looks at it again. A copy that stays because its original does
    (``destination`` ``None``) records nothing either.
    """
    ctx = item.context
    if item.destination is None:
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, item.reason, original=item.original)
    original = store.file_by_sha256(ctx.sha256)
    if (
        original is None
        or original.status not in {FileStatus.ORGANIZED, FileStatus.REVIEW}
        or content_at(original.current_path, ctx.sha256) is not True
    ):
        why = "its original is no longer in the library with this content; next run"
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, why)
    record = FileRecord(
        sha256=ctx.sha256,
        original_path=ctx.path,
        current_path=ctx.path,
        status=FileStatus.DUPLICATE,
        extension=ctx.extension,
        size_bytes=ctx.size_bytes,
        is_unit=ctx.is_unit,
        duplicate_of=original.id,
        source_input=ctx.input,
    )
    result = _place(item, record, config, store, run_id, inputs=inputs)
    result.original = original.current_path
    return result


def _place(
    item: PlannedItem,
    record: FileRecord,
    config: Config,
    store: Store,
    run_id: int,
    *,
    takeover: int | None = None,
    inputs: Mapping[Path, tuple[int, int]] | None = None,
) -> ItemResult:
    """Index the item, journal its move, move it, then record where it went.

    ``takeover``: the id of a ``missing`` row this item takes over. The move is
    journaled on that row, which is left as it is until the item is in place;
    a failed move leaves it untouched. ``inputs``: the identity of each input
    folder when it was scanned; the item's folder must still be that very
    folder (not a symlink, not another folder put in its place).
    """
    ctx = item.context
    parent = folder_identity(ctx.path.parent)
    scanned = (inputs or {}).get(ctx.input) if ctx.input is not None else None
    if parent is None or (scanned is not None and parent != scanned):
        why = "its input folder was replaced since the scan (a symbolic link or another folder)"
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, why)
    identity = _unchanged(ctx)
    if identity is None or item.destination is None:
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, "changed since the scan; next run")

    destination = item.destination
    with store.transaction():
        file_id = takeover if takeover is not None else store.upsert_file(record, run_id=run_id)
        op_id = store.add_operation(
            run_id,
            file_id,
            ctx.path,
            destination,
            identity=identity,
            pending=record if takeover is not None else None,
            parent=parent,
            parent_volume=volume_uuid(ctx.path.parent),
        )
    try:
        _require_safe_volume(ctx.path, config.output_root)
        _made(store, run_id, ensure_folder(destination.parent, inside=config.output_root))
        cap = config.limits.max_hash_bytes if ctx.is_unit else None
        destination, kept = _move(ctx.path, destination, store, op_id, ctx.sha256, cap)
    except (OSError, ValueError) as exc:
        environmental = isinstance(exc, OSError) and exc.errno in _ENVIRONMENTAL
        if isinstance(exc, OSError) and environmental:
            error = f"not enough space at the destination; retried next run: {exc.strerror}"
        else:
            error = f"move failed: {exc}"
        if takeover is not None:
            with store.transaction():
                store.set_operation(op_id, OperationStatus.FAILED)
                if not environmental:
                    store.count_attempt(takeover, error)
            return ItemResult(ctx.path, FileStatus.FAILED, None, error[:300])
        return _fail(store, op_id, file_id, ctx.path, error, attempt=not environmental)
    unit = unit_identity(destination, ctx.sha256) if ctx.is_unit else None
    with store.transaction():
        if takeover is not None:
            store.upsert_file(record, run_id=run_id)
        store.set_operation(op_id, OperationStatus.DONE, destination)
        store.set_file_location(file_id, destination, item.status)
        if unit is not None:
            store.set_file_identity(file_id, unit)
    tagged = _tag(item, destination, config, store, op_id)
    commented = _comment(
        config,
        store,
        op_id,
        destination,
        item.status,
        record.description,
        context.withheld(ctx, config),
    )
    warnings = [w for w in (kept, tagged, commented) if w]
    return ItemResult(ctx.path, item.status, destination, item.reason, "; ".join(warnings) or None)


@dataclass(frozen=True, slots=True)
class Relocation:
    """One file already in the library, and where ``flib reprocess`` files it now."""

    file_id: int
    context: FileContext
    """The file where it is now, as checked when it was selected."""
    destination: Path | None
    """``None``, or its current path: it stays."""
    status: FileStatus
    """``organized`` or ``review`` at the destination."""
    category: str | None
    reason: str
    answer: Classification | None = None
    """The new classification, if one was asked for; its description and tags go to the index."""
    name_choice: NameChoice | None = None
    previous: tuple[FileStatus, str | None] | None = None
    """The (status, category) the index had when it was planned; checked again before
    anything changes, and given back by undo."""
    review_reason: ReviewReason | None = None
    """Why it goes to (or stays in) review; ``None`` for ``organized``."""
    review_category: str | None = None
    """The category the model suggested, for a file in review."""
    read: bool = False
    """``context`` was built from the file's content, so whether it is withheld is known in
    full. Without that the file gets no new Spotlight comment."""

    @property
    def review(self) -> tuple[ReviewReason | None, str | None]:
        return self.review_reason, self.review_category


def relocate(
    relocations: list[Relocation],
    config: Config,
    store: Store,
    *,
    run_id: int,
    provider: str | None,
    model: str | None,
    deferred: int = 0,
    cost_usd: float | None = None,
) -> RunReport:
    """Move files already in the library, in the run ``run_id`` (trigger ``reprocess``).

    The plan may be older than the lock (it was shown and confirmed first):
    each item is applied only if its index row and the file itself are still
    as planned.
    """
    report = RunReport(run_id, deferred=deferred)
    for item in relocations:
        report.items.append(_relocate_one(item, config, store, run_id, provider, model))
    store.finish_run(
        run_id,
        seen=len(relocations),
        moved=report.count(FileStatus.ORGANIZED, moved=True),
        review=report.count(FileStatus.REVIEW, moved=True),
        errors=report.errors,
        cost_usd=cost_usd,
    )
    return report


def _relocate_one(
    item: Relocation,
    config: Config,
    store: Store,
    run_id: int,
    provider: str | None,
    model: str | None,
) -> ItemResult:
    ctx = item.context
    record = _answer_record(item, provider, model)
    row = store.file_by_id(item.file_id)
    previous = (row.status, row.category)
    if (row.current_path, row.sha256) != (ctx.path, ctx.sha256) or (
        item.previous is not None and previous != item.previous
    ):
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, "changed in the index since the plan")
    hidden = _withheld(item, row, config)
    if item.destination is None or item.destination == ctx.path:
        return _stay(item, row, record, config, store, run_id, hidden)
    identity = _unchanged(ctx)
    if identity is None:
        return ItemResult(ctx.path, FileStatus.SKIPPED, None, "changed since it was checked")
    with store.transaction():
        op_id = store.add_operation(
            run_id,
            item.file_id,
            ctx.path,
            item.destination,
            identity=identity,
            fix=(item.status, item.category),
            previous=previous,
            parent=folder_identity(ctx.path.parent),
            parent_volume=volume_uuid(ctx.path.parent),
        )
    try:
        _made(store, run_id, ensure_folder(item.destination.parent, inside=config.output_root))
        cap = config.limits.max_hash_bytes if ctx.is_unit else None
        destination, kept = _move(ctx.path, item.destination, store, op_id, ctx.sha256, cap)
    except (OSError, ValueError) as exc:
        # The file is still where it was, and so is its row.
        with store.transaction():
            store.set_operation(op_id, OperationStatus.FAILED)
        return ItemResult(ctx.path, FileStatus.FAILED, None, f"move failed: {exc}"[:300])
    warnings = finish_relocation(
        config,
        store,
        op_id,
        item.file_id,
        destination,
        item.status,
        item.category,
        record,
        review=item.review,
        withheld=hidden,
    )
    if kept:
        warnings.insert(0, kept)
    return ItemResult(ctx.path, item.status, destination, item.reason, "; ".join(warnings) or None)


def _stay(
    item: Relocation,
    row: FileRow,
    record: FileRecord | None,
    config: Config,
    store: Store,
    run_id: int,
    withheld: bool | None,
) -> ItemResult:
    """A reprocessed file that does not move: its new answer, review reason and Spotlight
    comment. It is checked again (which reads all of it) only when one of them changes."""
    path = item.context.path
    in_review = row.status is FileStatus.REVIEW and item.status is FileStatus.REVIEW
    new = record.description if record is not None else row.description
    if not (
        (record is not None and store.answer_changes(row.id, record))
        or (in_review and item.review != row.review)
        or _comment_due(config, store, row, path, new, withheld)
    ):
        return ItemResult(path, item.status, None, item.reason)
    if _unchanged(item.context) is None:
        return ItemResult(path, FileStatus.SKIPPED, None, "changed since it was checked")
    with store.transaction():
        if record is not None:
            store.set_file_answer(row.id, record, run_id=run_id)
        if in_review:
            store.set_review(run_id, row.id, item.review, old=row.review)
    warning = _describe(
        config, store, _last_move(store, row), row, path, item.status, new, withheld
    )
    return ItemResult(path, item.status, None, item.reason, warning)


def _last_move(store: Store, row: FileRow) -> int | None:
    """The move a comment written without one is journaled on: the file's last."""
    last = store.last_done_operation(row.id)
    return last.id if last is not None else None


def _comment_due(
    config: Config,
    store: Store,
    row: FileRow,
    path: Path,
    new: str | None,
    withheld: bool | None,
) -> bool:
    """``_describe`` would write, change or remove the file's comment."""
    return withheld is not None and due(
        path,
        row.description,
        new,
        ours=written_for(store, row),
        config=config,
        withheld=withheld,
    )


def _withheld(item: Relocation, row: FileRow, config: Config) -> bool | None:
    """``context.withheld`` for a file of the library, under every name it had; ``None``
    when its content was not read, so it cannot be told."""
    if not item.read:
        return None
    return context.withheld(item.context, config, (row.original_name, row.current_name))


def write_comments(
    items: list[Relocation], config: Config, store: Store
) -> tuple[int, list[tuple[Path, str]]]:
    """Give files that stay the Spotlight comment for the description the index has, where
    it is missing or says an earlier one. Each is checked again first, as ``relocate``
    does; one that is no longer as planned is left alone. Not a run: nothing moves
    and the index does not change. Each comment is journaled on the file's last move.
    Returns how many were written, and what went wrong."""
    written = 0
    problems: list[tuple[Path, str]] = []
    for item in items:
        path = item.context.path
        row = store.file_by_id(item.file_id)
        if (row.current_path, row.sha256) != (path, item.context.sha256):
            problems.append((path, "changed in the index since the plan"))
            continue
        hidden = _withheld(item, row, config)
        if not _comment_due(config, store, row, path, row.description, hidden):
            continue
        if _unchanged(item.context) is None:
            problems.append((path, "changed since it was checked"))
            continue
        op_id, new = _last_move(store, row), row.description
        warning = _describe(config, store, op_id, row, path, row.status, new, hidden)
        if warning:
            problems.append((path, warning))
        else:
            written += 1
    return written, problems


def _answer_record(item: Relocation, provider: str | None, model: str | None) -> FileRecord | None:
    answer = item.answer
    if answer is None:
        return None
    ctx = item.context
    return FileRecord(
        sha256=ctx.sha256,
        original_path=ctx.path,
        current_path=ctx.path,
        status=item.status,
        description=answer.description,
        tags=tuple(answer.tags),
        confidence=answer.confidence,
        provider=provider,
        model=model,
        name_choice=item.name_choice,
        name_choice_reason=answer.name_choice_reason if item.name_choice else None,
        document_date=_document_date(answer),
        issuer=answer.issuer,
        **answer_fields(answer),
    )


def finish_relocation(
    config: Config | None,
    store: Store,
    op_id: int,
    file_id: int,
    destination: Path,
    status: FileStatus,
    category: str | None,
    record: FileRecord | None = None,
    *,
    review: tuple[ReviewReason | None, str | None] | None = None,
    withheld: bool | None = None,
) -> list[str]:
    """Everything after a reprocess move: Finder tags, then the index and the journal,
    then flib's Spotlight comment, for the description now in the index (``withheld``
    ``None``, not known, as when recovery finishes the move: left to the next reprocess).

    The review reason follows the status: cleared out of review, ``review`` in
    it (``None``, when recovery finishes the move: the one the row has stays).

    The tag flib gave the old category goes and the new category's comes
    (given ``config``); a tag is a convenience, so a failure is only a
    warning. The entry stays ``planned`` until the row and the entry change
    in one transaction, so a crash in between is finished by ``recover``
    (doing the tags twice is harmless).
    """
    row = store.file_by_id(file_id)
    warnings: list[str] = []
    old = row.category if row.status is FileStatus.ORGANIZED else None
    if config is not None and category != old:
        if category is not None:
            warnings = swap_tag(config, store, file_id, op_id, destination, old, category)
        elif old is not None and store.last_finder_tag(file_id) == old:
            warning = untag_restored(destination, old)
            warnings = [warning] if warning else []
    unit = unit_identity(destination, row.sha256) if row.is_unit else None
    if status is not FileStatus.REVIEW:
        review = (None, None)
    run_id = store.operation_by_id(op_id).run_id
    with store.transaction():
        store.set_operation(op_id, OperationStatus.DONE, destination)
        store.relocate_file(file_id, destination, status, category)
        if record is not None:
            store.set_file_answer(file_id, record, run_id=run_id)
        store.set_review(run_id, file_id, row.review if review is None else review, old=row.review)
        if unit is not None:
            store.set_file_identity(file_id, unit)
    # Only now that the index holds the new description may the file carry it: a crash
    # before leaves flib's old comment, which the index still accounts for.
    new = record.description if record is not None else row.description
    warning = _describe(config, store, op_id, row, destination, status, new, withheld)
    if warning:
        warnings.append(warning)
    return warnings


def _made(store: Store, run_id: int, folders: list[Path]) -> None:
    """Remember the folders a move just created: when two folders hold the same
    issuer, the planner prefers the one flib made (#86)."""
    if folders:
        with store.transaction():
            store.add_flib_folders(run_id, folders)


def _require_safe_volume(src: Path, output_root: Path) -> None:
    """Refuse a library on a volume that cannot rename without replacing (exFAT).

    Checked before any folder is created there, in the library or, while it
    does not exist yet, the nearest folder above it, when that is on another
    volume than the item. (The staging folder is probed again before copying.)
    """
    folder = output_root
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        same = src.lstat().st_dev == folder.stat().st_dev
    except OSError:
        return
    if not same:
        require_rename_excl(folder)


def _tag(item: PlannedItem, path: Path, config: Config, store: Store, op_id: int) -> str | None:
    """Add the category as a Finder tag to an organized item. Returns a warning or ``None``."""
    answer = item.classification
    if not config.finder_tags.enabled or item.status is not FileStatus.ORGANIZED or answer is None:
        return None
    added, warning = tag_moved(path, answer.category)
    if added is not None:
        with store.transaction():
            store.set_operation_tag(op_id, added)
    return warning


def _describe(
    config: Config | None,
    store: Store,
    op_id: int | None,
    row: FileRow,
    path: Path,
    status: FileStatus,
    new: str | None,
    withheld: bool | None,
) -> str | None:
    """flib's Spotlight comment on a file a reprocess left at ``path``, its description
    now ``new`` in the index (``row``: as it was before): flib's own follows it, and
    a file with no comment at all gets one, whatever the reason it had none (filed by its
    type, a crash before the comment was written). ``op_id`` as in ``_comment``;
    ``withheld`` ``None`` (not known): nothing is done. Returns a warning or ``None``."""
    if config is None or withheld is None:
        return None
    old, ours = row.description, written_for(store, row)
    return follow(path, old, new, ours=ours, config=config, withheld=withheld) or _comment(
        config, store, op_id, path, status, new, withheld
    )


def _comment(
    config: Config,
    store: Store,
    op_id: int | None,
    path: Path,
    status: FileStatus,
    description: str | None,
    withheld: bool,
) -> str | None:
    """Write the description of an item flib just filed as its Spotlight comment, where
    ``spotlight.may_comment`` allows and the file has no comment. Returns a warning or
    ``None``.

    Journaled on the move first (``op_id``; ``None``: no move of flib's to undo), then
    written: a crash in between leaves a journal entry for a comment that is not there,
    which undo (removing only an exact match) ignores.
    """
    if status not in {FileStatus.ORGANIZED, FileStatus.REVIEW}:
        return None
    text = comment_text(description)
    if text is None or not may_comment(config, withheld=withheld):
        return None
    present, warning = has_comment(path)
    if present:
        return warning
    if op_id is not None:
        with store.transaction():
            store.set_operation_comment(op_id, text)
    _, warning = comment_filed(path, text)
    return warning


def _unchanged(ctx: FileContext) -> tuple[int, int] | None:
    """(st_dev, st_ino) if the item is still the very one scanned and classified."""
    try:
        st = os.lstat(ctx.path)
    except OSError:
        return None
    if (st.st_ino, st.st_mtime_ns) != (ctx.inode, ctx.mtime_ns):
        return None
    if ctx.is_unit:
        # A file deep inside a folder can change without touching the folder's mtime.
        try:
            same = unit_manifest(ctx.path).digest == ctx.sha256
        except OSError:
            return None
    else:
        same = st.st_size == ctx.size_bytes
        if same and st.st_size <= RECHECK_HASH_MAX_BYTES:
            # Cheap enough to be sure: a writer that keeps size and mtime is rare, not
            # impossible (#90). A larger file relies on size, mtime and inode.
            same = check_content(ctx.path, ctx.sha256) is True
    return (st.st_dev, st.st_ino) if same else None


RECHECK_HASH_MAX_BYTES = 32 * 1024 * 1024
"""Right before a move, a regular file up to this size is hashed again (#90)."""


def _move(
    src: Path,
    dst: Path,
    store: Store,
    op_id: int,
    expected: str,
    unit_cap: int | None = None,
) -> tuple[Path, str | None]:
    """Move to ``dst`` or its next free name. Returns where, and a warning if any.

    ``unit_cap``: for a folder unit, the most bytes it may hold to be copied to another
    volume (``limits.max_hash_bytes``): copying and verifying reads all of it twice."""
    candidates: Iterator[Path] = (dst.with_name(name) for name in candidate_names(dst.name))
    for candidate in candidates:
        # Journal the exact name before trying it, so recovery looks in the right place.
        store.set_operation(op_id, OperationStatus.PLANNED, candidate)
        try:
            move_no_replace(src, candidate)
            return candidate, None
        except DestinationExistsError:
            continue
        except CrossVolumeError:
            if unit_cap is not None and unit_manifest(src).size_bytes > unit_cap:
                raise OSError(
                    errno.EFBIG,
                    "too large to copy to another volume (limits.max_hash_bytes)",
                    str(src),
                ) from None
            key = new_copy_key(op_id)
            return copy_move(
                src,
                chain([candidate], candidates),
                key=key,
                expected=expected,
                journal=_journal(store, op_id, key, src),
            )
    raise DestinationExistsError(f"no free name for {dst}")


def _journal(store: Store, op_id: int, key: str, src: Path) -> Journal:
    """Record each cross-volume phase on the entry, and where it aims.

    When the copy starts, the volumes of its two folders are recorded too, and
    the identity of the item copied (the only entry recovery may delete).
    """

    def journal(phase: CopyPhase, dst: Path) -> None:
        volumes = item = None
        if phase is CopyPhase.COPYING:
            volumes = (volume_of(src.parent), volume_of(dst.parent))
            item = entry_identity(src)
        store.set_copy_phase(op_id, phase, key, dst, volumes=volumes, item=item)

    return journal


def _fail(
    store: Store, op_id: int, file_id: int, src: Path, error: str, *, attempt: bool = True
) -> ItemResult:
    with store.transaction():
        store.set_operation(op_id, OperationStatus.FAILED)
        store.mark_file_failed(file_id, error, attempt=attempt)
    return ItemResult(src, FileStatus.FAILED, None, error)


def recover(store: Store, config: Config | None = None) -> int:
    """Resolve journal entries left ``planned`` by a crash. Returns how many.

    An entry made by ``flib fix`` is finished or failed as a whole (see
    ``fix.complete_interrupted``); given ``config``, that includes its Finder tags.
    A move or an undo cut off while copying to another volume is finished or
    rolled back by ``fsops.resume_copy``; one whose folders cannot be reached
    (an unmounted volume) is left as it is for a later run, with a warning.
    An entry that cannot be resolved is logged and left, never fatal: it
    must not stop every later run.
    """
    resolved = 0
    for op in store.interrupted_undos():
        resolved += _resolve(op, partial(_recover_undo, store, op, config))
    for op in store.operations(status=OperationStatus.PLANNED):
        resolved += _resolve(op, partial(_recover_one, store, op, config))
    return resolved


def _resolve(op: OperationRow, action: Callable[[], None]) -> int:
    """Run one entry's recovery; 1 if it was resolved, 0 if it was left for later."""
    try:
        action()
    except UnavailableError as exc:
        log.warning(
            "move of %s left as it is: %s is not available (an unmounted volume?); "
            "it is finished when it is back",
            op.src_path,
            exc.filename,
        )
        return 0
    except Exception as exc:
        log.warning("could not recover the move of %s: %s; left for later", op.src_path, exc)
        return 0
    return 1


def _recover_one(store: Store, op: OperationRow, config: Config | None) -> None:
    row = store.file_by_id(op.file_id)
    if op.copy_phase is not None and op.copy_key is not None:
        _recover_copy(store, op, op.copy_phase, op.copy_key, row, config)
    else:
        _recover_rename(store, op, row, config)


def _reprocessed(store: Store, op: OperationRow) -> bool:
    return op.fix is not None and store.run_trigger(op.run_id) is RunTrigger.REPROCESS


def _settle_relocation(
    store: Store, op: OperationRow, config: Config | None, final: Path | None
) -> None:
    """A reprocess move a crash cut off: finished if the file got there, else failed.

    A failed one leaves the row as it was: the file never left its place.
    """
    if final is None or op.fix is None:
        with store.transaction():
            store.set_operation(op.id, OperationStatus.FAILED)
        return
    status, category = op.fix
    finish_relocation(config, store, op.id, op.file_id, final, status, category)


def _recover_rename(store: Store, op: OperationRow, row: FileRow, config: Config | None) -> None:
    # Done if the journaled destination is the very inode we moved (a rename keeps
    # it, even if the file was edited since). The content is a fallback only when
    # the inode cannot tell (an entry journaled without it) and the source no longer
    # holds the indexed content: gone, or something else there now (a new download
    # with the old name, while the moved file was saved anew elsewhere). A name is
    # journaled before the exclusive rename tries it, so a copy with the same bytes
    # already there (the user's) must never pass for the moved file while the source
    # still holds it (#115). Its exact name must be there: on a case-insensitive
    # volume "A.pdf" opens "a.pdf".
    by_content = (  # a missing source does not hold it either (check_content: False)
        op.src_identity is None or check_content(op.src_path, row.sha256) is False
    )
    moved = has_exact_name(op.dst_path) and (
        _same_inode(op.dst_path, op.src_identity)
        or (by_content and _holds_now(op.dst_path, row.sha256))
    )
    if _reprocessed(store, op):
        _settle_relocation(store, op, config, op.dst_path if moved else None)
    elif op.fix is not None:
        complete_interrupted(config, store, op, moved=moved)
    elif moved:
        with store.transaction():
            store.set_operation(op.id, OperationStatus.DONE)
            _record_recovered(store, op, op.dst_path, row)
    else:
        with store.transaction():
            store.set_operation(op.id, OperationStatus.FAILED)
            if row.status is not FileStatus.MISSING:  # a takeover leaves the row as it was
                store.mark_file_failed(op.file_id, "interrupted before the move finished")


def _holds_now(path: Path, sha256: str) -> bool:
    """``path`` holds ``sha256``; raises when it cannot be told until the Mac is unlocked.

    The entry is then left for a later run (see ``_resolve``), never failed.
    """
    same = check_content(path, sha256)
    if same is None:
        raise LockedOutError(errno.EPERM, LOCKED_NOW, str(path))
    return same


def _record_recovered(store: Store, op: OperationRow, path: Path, row: FileRow) -> None:
    """Where an interrupted move put the item. A ``missing`` row it was taking over
    gets the record journaled with the move (its new classification)."""
    if row.status is not FileStatus.MISSING:
        store.set_file_location(op.file_id, path, row.status)
    elif op.pending is not None:
        store.upsert_file(op.pending, run_id=op.run_id)
        store.set_file_location(op.file_id, path, op.pending.status)
    else:  # never journaled without its record; left for reconcile all the same
        store.set_file_location(op.file_id, path, FileStatus.MISSING)


def _recover_copy(
    store: Store,
    op: OperationRow,
    phase: CopyPhase,
    key: str,
    row: FileRow,
    config: Config | None = None,
) -> None:
    final = resume_copy(
        op.src_path,
        op.dst_path,
        key=key,
        phase=phase,
        expected=row.sha256,
        journal=_journal(store, op.id, key, op.src_path),
        volumes=op.copy_volumes,
        # Entries journaled before the copy's own identity was: the source's, from
        # the same moment (the move is refused if the source changed since).
        item_identity=op.copy_item or op.src_identity,
    )
    if _reprocessed(store, op):
        _settle_relocation(store, op, config, final)
        return
    unit = unit_identity(final, row.sha256) if final is not None and row.is_unit else None
    with store.transaction():
        if final is not None:
            store.set_operation(op.id, OperationStatus.DONE, final)
            _record_recovered(store, op, final, row)
            if unit is not None:
                store.set_file_identity(op.file_id, unit)
        else:
            store.set_operation(op.id, OperationStatus.FAILED)
            if row.status is not FileStatus.MISSING:
                store.mark_file_failed(op.file_id, "interrupted while copying to another volume")


def _recover_undo(store: Store, op: OperationRow, config: Config | None) -> None:
    """An undo across volumes cut off mid-copy: restored now, or still where it was moved."""
    if op.copy_phase is None or op.copy_key is None:
        return
    row = store.file_by_id(op.file_id)
    key = op.copy_key
    restored = resume_copy(
        op.dst_path,
        op.src_path,
        key=key,
        phase=op.copy_phase,
        expected=row.sha256,
        journal=lambda phase, _dst: store.set_copy_phase(op.id, phase, key),
        volumes=op.copy_volumes,
        item_identity=op.copy_item,
    )
    if restored is None:
        store.clear_copy_phase(op.id)  # rolled back: the move stands and can be undone
    else:
        record_restored(store, op, config)


def _same_inode(path: Path, identity: tuple[int, int] | None) -> bool:
    if identity is None:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == identity
