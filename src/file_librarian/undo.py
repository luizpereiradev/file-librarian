"""Reverting moves (RF-17).

``undo_run`` walks a run's ``done`` operations newest first; ``undo_file``
reverts the last operation on one file. Before moving anything back, each
item must still be the same content that was moved (same SHA-256, or the same
manifest digest for a folder unit), and its original path must be free.
Anything else is skipped and listed, never forced. An item that has to go
back to another volume is copied, verified and only then removed from the
library (``fsops.copy_move``), each phase journaled on the entry, which stays
``done`` until the copy is complete; ``executor.recover`` finishes or rolls
back an undo a crash cut off. Restored files are marked
``skipped`` in the index, so the next run leaves them where you put them (a
duplicate too: its row lists it in ``FileState.kept``), and
lose the Finder tag the move added (if any), keeping every other tag. One that
leaves the library also loses its Spotlight comment, if that is still flib's.
Given the configuration, a file restored into the library (undoing ``flib
fix`` or ``flib reprocess``) gets back the status and category of the folder
it returns to, and the Finder tag flib had given it there. An undone entry
records when (``operations.undone_at``). A file that leaves review loses its
review reason; one that returns to review gets back the reason the run
cleared, from the run's ``index_changes``.
"""

from __future__ import annotations

import errno
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from file_librarian._lazy import lazy
from file_librarian.config import Config
from file_librarian.db.store import IndexChange, OperationRow, Store
from file_librarian.finder_tags import tag_moved, untag_restored
from file_librarian.fsops import (
    CrossVolumeError,
    DestinationExistsError,
    Journal,
    copy_move,
    copy_move_into,
    ensure_folder,
    entry_identity,
    move_into,
    move_no_replace,
    new_copy_key,
    open_folder,
    trusted_path,
    volume_of,
    volume_uuid,
)
from file_librarian.hashing import check_content, unit_manifest
from file_librarian.i18n import t
from file_librarian.models import CopyPhase, FileStatus, OperationStatus
from file_librarian.protection import LOCKED_NOW
from file_librarian.reconcile import in_cloud_only, partly_in_cloud, place
from file_librarian.spotlight import comment_text, follow, uncomment_restored

if TYPE_CHECKING:
    from file_librarian import context
else:
    # Not on the path of `flib --version` (cli imports this module): its extractors are heavy.
    context = lazy("file_librarian.context")


CLOUD_ONLY_NOW = "only in iCloud; download it in Finder and try again"
"""Why undo leaves a filed item macOS evicted to iCloud: checking its content before
moving it back would read it, and reading it makes macOS download it."""


class NothingToUndoError(LookupError):
    pass


@dataclass(slots=True)
class UndoReport:
    restored: list[tuple[Path, Path]] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    warnings: list[tuple[Path, str]] = field(default_factory=list)
    """Restored, but something minor went wrong (a Finder tag left behind)."""
    reverted: int = 0
    """Index changes put back (a category renamed by ``flib reprocess``)."""


def undo_run(
    store: Store, run_id: int | None = None, *, config: Config | None = None
) -> UndoReport:

    explicit = run_id is not None
    hint: str = "" if explicit else t("term.undo.hint")
    if run_id is None:
        run_id = store.last_run_with_operations()
        # A `flib reprocess` that changed nothing (every move skipped or failed)
        # was what the user asked for last: undo must not reach past it and
        # unwind an unrelated earlier run in its place.
        reprocess = store.newest_reprocess_after(run_id)
        if reprocess is not None:
            raise NothingToUndoError(
                t("term.undo.reprocess_nothing", run=str(reprocess), hint=hint)
            )
        if run_id is None:
            raise NothingToUndoError(t("term.undo.no_run"))
    ops, changes = run_undo_plan(store, run_id, hint=hint)
    report = UndoReport()
    for op in reversed(ops):
        _undo_one(store, op, report, config)
    _revert(store, list(reversed(changes)), report, config)
    return report


REVERT_BATCH = 500
"""Index changes put back per transaction. One commit per change made undoing a
reprocess of a large library (several changes per file) wait on the disk for minutes."""


def _revert(
    store: Store, changes: list[IndexChange], report: UndoReport, config: Config | None = None
) -> None:
    """Undo index changes (a renamed category, a new description), in this order, and
    for a Finder tag, the file's tag; for a description, flib's Spotlight comment.

    Each change is put back only if the value is still the one the run set, and is
    marked undone in the same transaction, so a crash leaves every change of a batch
    reverted or none: undo again reverts the rest. A Finder tag change is never in a
    batch: it is committed alone and its file's tag changed right after, as one
    change was before batching, so a crash leaves at most that one tag behind.
    """
    batch: list[IndexChange] = []

    def flush() -> None:
        if batch:
            with store.transaction():
                # Not put back when it changed again since (a later fix, say): it stands.
                reverted = [c for c in batch if store.revert_index_change(c)]
            report.reverted += len(reverted)
            for change in reverted:
                if change.target == "files.description":
                    _recomment(store, change, report, config)
            batch.clear()

    for change in changes:
        if change.target != "operations.finder_tag":
            batch.append(change)
            if len(batch) >= REVERT_BATCH:
                flush()
            continue
        flush()  # the changes before it first, in order
        with store.transaction():
            reverted = store.revert_index_change(change)
        if reverted:
            report.reverted += 1
            _retag(store, change, report)
    flush()


def _recomment(
    store: Store, change: IndexChange, report: UndoReport, config: Config | None
) -> None:
    """A filed file's Spotlight comment, back to its old description (already back in
    the index), if it is still the one flib wrote for the description the run set; or
    removed, where ``spotlight.may_comment`` no longer allows a description on it."""
    try:
        row = store.file_by_id(change.row_id)
    except LookupError:
        return
    if row.status not in {FileStatus.ORGANIZED, FileStatus.REVIEW}:
        return
    path = row.current_path
    hidden = config is not None and context.withheld_by_names(
        path, (row.original_name, row.current_name), config, is_unit=row.is_unit
    )
    warning = follow(path, change.new_value, change.old_value, config=config, withheld=hidden)
    if warning:
        report.warnings.append((path, warning))


def _retag(store: Store, change: IndexChange, report: UndoReport) -> None:
    """The file's Finder tag, back as it was before a reverted tag change."""
    op = store.operation_by_id(change.row_id)
    path = store.file_by_id(op.file_id).current_path
    if change.new_value is not None and (warning := untag_restored(path, change.new_value)):
        report.warnings.append((path, warning))
    if change.old_value is not None:
        _, warning = tag_moved(path, change.old_value)
        if warning:
            report.warnings.append((path, warning))


def run_undo_plan(
    store: Store, run_id: int, *, hint: str = ""
) -> tuple[list[OperationRow], list[IndexChange]]:
    """What ``undo_run`` would revert of run ``run_id``: its moves still in effect and
    its index changes; raises ``NothingToUndoError`` (the words ``flib undo`` uses)
    when there is nothing. The interface shows this before it asks (#115)."""
    ops = store.operations(run_id=run_id, status=OperationStatus.DONE)
    changes = store.index_changes(run_id)
    if not ops and not changes:
        raise NothingToUndoError(t("term.undo.nothing_left", run=str(run_id), hint=hint))
    return ops, changes


def file_undo_plan(store: Store, path: Path, *, file_id: int | None = None) -> OperationRow:
    """The move ``undo_file`` would revert for ``path`` (or the row ``file_id``, as the
    interface names it: several rows can share a path); raises ``NothingToUndoError``."""
    if file_id is None:
        row = store.file_by_current_path(path.expanduser().absolute())
    else:
        try:
            row = store.file_by_id(file_id)
        except LookupError:
            row = None
    if row is None:
        raise NothingToUndoError(t("term.undo.not_moved", path=str(path)))
    op = store.last_done_operation(row.id)
    if op is None:
        raise NothingToUndoError(t("term.undo.no_move", path=str(path)))
    return op


def undo_file(
    store: Store, path: Path, *, config: Config | None = None, file_id: int | None = None
) -> UndoReport:
    op = file_undo_plan(store, path, file_id=file_id)
    row = store.file_by_id(op.file_id)
    report = UndoReport()
    _undo_one(store, op, report, config)
    if report.restored:
        # What the same run changed in the index about this file goes back with it
        # (its renamed corrections, its new description), and nothing else of the run.
        mine = [
            change
            for change in reversed(store.index_changes(op.run_id))
            if store.index_change_file(change) == row.id
        ]
        _revert(store, mine, report, config)
    return report


def skip_reason(store: Store, op: OperationRow, config: Config | None) -> str | None:
    """Why undo would skip this move now, in the words it reports; ``None`` when it can
    go back. The one judgement ``_undo_one`` acts on and the interface's undo pages
    show (#115), so the page never says one thing and the button do another. Reads
    only (a missing library folder is made again by the undo, so it does not count).

    The file must be where this move put it with the content it had: then it can
    go back, whatever moved it in between (away and back again). Otherwise, if a
    later move of flib's took it, that is the reason given. An entry still
    ``planned`` (a move a failure left half-recorded) is judged as recovery will
    leave it: done if the file got there.
    """
    src, dst = op.src_path, op.dst_path
    row = store.file_by_id(op.file_id)
    if in_cloud_only(dst):  # it, or a folder above it: looked up from the top, lstat only
        return CLOUD_ONLY_NOW
    if not os.path.lexists(dst):
        return gone_reason(store, op)
    same = check_content(dst, row.sha256)
    if same is None:
        # A folder unit with something inside only in iCloud, or the Mac is locked.
        return CLOUD_ONLY_NOW if partly_in_cloud(dst) else LOCKED_NOW
    if not same:
        later = _later_move(store, op)
        if later is not None:
            return _moved_again(later)
        return "changed since it was moved"
    if not _in_library(src, config):
        # An input folder: only the very folder the item was taken from, a real one.
        problem = folder_problem(op)
        if problem is not None:
            return problem
    elif not src.parent.is_dir():
        # A folder of the library (an emptied category folder deleted since)
        # is made again; any other missing folder is not flib's to create.
        return None
    if os.path.lexists(src) and not _same_entry(src, dst):
        return f"original path is taken: {src}"
    return None


def _in_library(src: Path, config: Config | None) -> bool:
    root = config.output_root if config is not None else None
    return root is not None and src.parent.is_relative_to(root)


def folder_problem(op: OperationRow) -> str | None:
    """Why the folder an item was taken from cannot take it back, or ``None``.

    It must be a real folder, never a symbolic link, and the very folder the
    move took it from: the same inode, on the same volume (by its UUID, which
    survives a remount, else by device), journaled since migration 0021. A
    folder of another account's can have been replaced, after the move, by a
    link to one of yours, and the item must never land there. A move
    journaled before then has no identity to compare: every folder on the way
    to it must be a real folder (or link) of this account's or the system's.
    Each refusal says where the file is, to move it back by hand if the
    folder is yours.
    """
    folder = op.src_path.parent
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return f"original folder is gone: {folder}"
    except OSError as exc:
        return _by_hand(f"original folder cannot be read ({exc.strerror or exc})", op)
    if stat.S_ISLNK(st.st_mode):
        return _by_hand("original folder is now a symbolic link, which flib does not follow", op)
    if not stat.S_ISDIR(st.st_mode):
        return f"original folder is gone: {folder}"
    if op.src_parent is not None:
        return _identity_problem(st, volume_uuid(folder), op)
    if not trusted_path(folder):
        return _by_hand(UNTRUSTED, op)
    return None


UNTRUSTED = (
    "original folder belongs to, or is reached through a folder or link of, another account, "
    "and this move is older than the check that it is still the same folder"
)
REPLACED = "original folder is not the one the file came from (replaced since the move)"
UNCONFIRMED = (
    "original folder cannot be confirmed to be the one the file came from (its volume changed)"
)


def _by_hand(why: str, op: OperationRow) -> str:
    """A refusal, with where the file is: if the folder is yours, move it back yourself."""
    return (
        f"{why}: {op.src_path.parent}; if this folder is yours, move the file back by hand "
        f"from {op.dst_path}"
    )


def _identity_problem(st: os.stat_result, volume: str | None, op: OperationRow) -> str | None:
    """``st`` (and its volume's UUID) against the folder journaled with the move."""
    if op.src_parent is None:
        return None
    dev, ino = op.src_parent
    if st.st_ino != ino:
        return _by_hand(REPLACED, op)
    recorded = op.src_parent_volume
    if st.st_dev == dev and (recorded is None or volume is None or volume == recorded):
        return None
    if op.src_parent_volume is not None and volume is not None:
        if volume != op.src_parent_volume:
            return _by_hand(REPLACED, op)
        # Same volume UUID, another device: a remount, or a copy of the volume (a
        # cloned disk image, a restored backup) mounted in its place. Only a folder no
        # other account can have arranged is taken for the one the file came from.
        return None if trusted_path(op.src_path.parent) else _by_hand(UNCONFIRMED, op)
    return _by_hand(UNCONFIRMED, op)


def _same_entry(a: Path, b: Path) -> bool:
    """One directory entry under two spellings (a case-only rename on a volume that
    ignores case)."""
    try:
        first, second = os.lstat(a), os.lstat(b)
    except OSError:
        return False
    return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


def _undo_one(store: Store, op: OperationRow, report: UndoReport, config: Config | None) -> None:
    src, dst = op.src_path, op.dst_path
    row = store.file_by_id(op.file_id)
    reason = skip_reason(store, op, config)
    if reason is not None:
        report.skipped.append((dst, reason))
        return
    library = _in_library(src, config)
    if library and config is not None and not src.parent.is_dir():
        # skip_reason let it through: a library folder, emptied and deleted since.
        try:
            ensure_folder(src.parent, inside=config.output_root)
        except (OSError, ValueError):
            report.skipped.append((dst, f"original folder is gone: {src.parent}"))
            return
    try:
        try:
            if library:
                move_no_replace(dst, src)
            else:
                _move_back(op)
        except CrossVolumeError:
            if not library and (problem := folder_problem(op)) is not None:
                report.skipped.append((dst, problem))
                return
            key = new_copy_key(op.id)
            journal = _journal(store, op, key)
            if library:
                _, kept = copy_move(dst, [src], key=key, expected=row.sha256, journal=journal)
            else:
                # Into the very folder checked, through its descriptor: one swapped for a
                # link after the check cannot receive the copy.
                fd = _open_original(op)
                try:
                    kept = copy_move_into(
                        dst, fd, src, key=key, expected=row.sha256, journal=journal
                    )
                finally:
                    os.close(fd)
            if kept:
                report.warnings.append((src, kept))
    except DestinationExistsError:
        store.clear_copy_phase(op.id)
        report.skipped.append((dst, f"original path is taken: {src}"))
        return
    except OSError as exc:
        store.clear_copy_phase(op.id)
        report.skipped.append((dst, f"could not move back: {exc.strerror or exc}"))
        return
    for warning in record_restored(store, op, config):
        report.warnings.append((src, warning))
    report.restored.append((dst, src))


class _FolderChangedError(OSError):
    """The original folder, once opened, is not the one the move took the item from."""


def _move_back(op: OperationRow) -> None:
    """Rename the item back into the folder it came from, reached through a descriptor
    of that very folder (opened without following a symlink, its identity checked),
    so a folder swapped meanwhile cannot send it anywhere else."""
    fd = _open_original(op)
    try:
        move_into(op.dst_path, fd, op.src_path.name)
    finally:
        os.close(fd)


def _open_original(op: OperationRow) -> int:
    """A descriptor of the folder ``op`` took the item from, opened without following a
    symlink and checked to be that very folder (or, for a move journaled before 0021,
    one of this account's reached only through folders no one else can change)."""
    if op.src_parent is None and not trusted_path(op.src_path.parent):
        raise _FolderChangedError(errno.EAGAIN, "the way to the original folder changed")
    fd = open_folder(op.src_path.parent)
    try:
        st = os.fstat(fd)
        if op.src_parent is not None and _identity_problem(st, volume_uuid(fd), op):
            raise _FolderChangedError(errno.EAGAIN, "the original folder was replaced meanwhile")
        if op.src_parent is None and st.st_uid != os.getuid():
            raise _FolderChangedError(errno.EAGAIN, "the original folder changed owner meanwhile")
    except BaseException:
        os.close(fd)
        raise
    return fd


def gone_reason(store: Store, op: OperationRow) -> str:
    """Why the item a move put at ``op.dst_path`` is not there: a later move of flib's
    took it elsewhere, or it was moved or deleted by hand."""
    later = _later_move(store, op)
    if later is not None:
        return _moved_again(later)
    return "no longer there (moved or deleted by hand)"


def _later_move(store: Store, op: OperationRow) -> OperationRow | None:
    """A move of the same file made after this one and still in effect. For an entry
    still ``planned``, the file's last done move is an earlier one: never "later"."""
    later = store.last_done_operation(op.file_id)
    return later if later is not None and later.id > op.id else None


def _moved_again(later: OperationRow) -> str:
    return f"moved again since, by run {later.run_id} (undo that first)"


def _journal(store: Store, op: OperationRow, key: str) -> Journal:
    """An undo's copy phases go on the entry it reverts, which keeps its paths.

    The copy goes from ``op.dst_path`` back to ``op.src_path``; their volumes
    are recorded when it starts.
    """

    def journal(phase: CopyPhase, _dst: Path) -> None:
        volumes = item = None
        if phase is CopyPhase.COPYING:
            volumes = (volume_of(op.dst_path.parent), volume_of(op.src_path.parent))
            item = entry_identity(op.dst_path)
        store.set_copy_phase(op.id, phase, key, volumes=volumes, item=item)

    return journal


def record_restored(store: Store, op: OperationRow, config: Config | None) -> list[str]:
    """Everything after the item is back at ``op.src_path``: index, journal, Finder tags.

    Recovery calls it too, for an undo a crash cut off after the copy was in
    place. Returns warnings (a Finder tag that could not be changed).
    """
    src = op.src_path
    warnings: list[str] = []
    row = store.file_by_id(op.file_id)
    identity = unit_identity(src, row.sha256) if row.is_unit else None
    status, category = op.previous if op.previous is not None else _restored_place(config, src)
    if status is FileStatus.SKIPPED and not _in_library(src, config):
        # Out of the library: flib's comment goes, whichever move it was journaled on (a
        # move undone within the library leaves it, as the description stays). Before
        # the entry is marked undone: a crash after it cannot leave the comment behind
        # with nothing to retry it. What flib journaled for the file, or wrote since for
        # a description it has or had (a change that never reached the file, say on a
        # locked file, leaves an earlier one there). Exact match only, so doing it twice
        # is harmless; a file flib never gave a comment is not looked at.
        journaled = store.comments_of(op.file_id)
        if journaled:
            descriptions = {row.description, *store.past_descriptions(op.file_id)}
            ours = {*journaled, *(comment_text(d) for d in descriptions)}
            if warning := uncomment_restored(src, ours):
                warnings.append(warning)
    with store.transaction():
        store.set_operation(op.id, OperationStatus.UNDONE)
        store.drop_corrections(op.id)  # an undone fix teaches nothing
        if identity is not None:
            store.set_file_identity(op.file_id, identity)
        if status is FileStatus.SKIPPED:
            store.set_file_location(op.file_id, src, FileStatus.SKIPPED)
        else:
            store.relocate_file(op.file_id, src, status, category)
    if op.finder_tag is not None and (warning := untag_restored(src, op.finder_tag)):
        warnings.append(warning)
    if status is FileStatus.ORGANIZED:
        # Back in a category folder (an undone fix): give back the tag flib set there.
        earlier = store.last_finder_tag(op.file_id)
        if (
            earlier is not None
            and category is not None
            and earlier.casefold() == category.casefold()
        ):
            _, warning = tag_moved(src, earlier)
            if warning:
                warnings.append(warning)
    return warnings


def _restored_place(config: Config | None, src: Path) -> tuple[FileStatus, str | None]:
    """The status and category of an item back at ``src``, from the folder it is in.

    A ``flib reprocess`` move records what the file had before instead
    (``OperationRow.previous``), so undoing a category rename or removal gives
    back the old category even though the configuration no longer has it.
    """
    if config is None:
        return FileStatus.SKIPPED, None
    return place(config, src)


def unit_identity(path: Path, current: str) -> str | None:
    """A folder unit's manifest digest where it now is, if it differs from ``current``.

    Copied to another file system (one that keeps coarser modification
    times, such as HFS+), a unit's manifest differs from the source's. The
    index takes the new one, in the same transaction that records the move,
    so undo and reconcile still recognise it there. A move within one volume
    keeps the manifest: ``None``.
    """
    try:
        digest = unit_manifest(path).digest
    except OSError:
        return None
    return digest if digest != current else None
