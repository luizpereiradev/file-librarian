"""Stage 4: turn classifications into a plan (RF-08, RF-09, RF-10, RF-31, RF-32).

This is where the model's answer stops being trusted. For each item:

- sensitive files stay where they are (status ``sensitive``);
- a provider failure leaves the file in place (status ``failed``);
- a category outside the configuration, or confidence below
  ``confidence_threshold``, goes to the review folder with its original name,
  and the item says which (``ReviewReason``) and what the model suggested;
- otherwise the file goes to its category folder, renamed only when the
  category allows it, confidence reaches ``rename_confidence_threshold`` and
  the suggestion yields a usable name. Files whose content the model could
  not read (video, installers, images with vision off) and folder units keep
  their name: a name invented from the old name alone is worse than the
  original. An image or scanned PDF the model actually saw (``vision``)
  counts as read content, so it can be renamed like a text document.
  When a rename is allowed, the model's ``name_choice`` picks the subject:
  ``original`` keeps the subject of the current name (a descriptive name the
  model judged better than its own proposal), ``proposed`` uses
  ``suggested_name``. Either way the naming rules (pattern, date, sanitising,
  length, extension) are applied here, never by the model.
- with ``naming.keep_original`` no file is renamed at all, whatever its
  category, its input or the model say: it keeps the name it came with,
  touched only by the safety rules of ``_destination`` and a ``-N`` on a
  collision. The answer (description, tags, fields) is indexed all the same,
  so search finds the file by what the model read in it.

Every destination is ``output_root / <configured folder> / <safe name>``, or,
for a category with a ``layout``, ``output_root / <category> / <sub-folders> /
<safe name>``; ``_destination`` re-checks that before returning it.

Layouts (#86): each segment of the category's ``layout`` becomes one folder.
``{year}`` and ``{month}`` (two digits) come from the document date the model
read, else the file's download date, else the processing date: the same date
the naming pattern uses, so a file's folder and its name agree. That date is
kept in the index (``files.layout_date``) and used as it is ever after. ``{issuer}``
is the organisation the model named; its folder is matched against the
sub-folders already there (and those planned earlier in the same plan) with
``naming.issuer_matches``, so the same company lands in the same folder,
spelled as it was the first time; at a deeper level (``{year}/{issuer}``) a
company new to that folder takes the spelling it has in the sibling folders.
Of two folders holding it, the one the file is in wins, then one flib made
(the journal), then the oldest. An existing folder is used as the disk spells
it; a layout folder that cannot take the file sends it to the category's own
folder with a note, never failing it. A value that is unknown (no issuer) or
unusable (nothing left once made a folder name, or something that is not a
real folder already at that place) stops the layout there: the file goes
to the deepest folder that could be resolved, at worst the category's own.

Names are unique per final folder against what is already on disk and
earlier items in the same plan, compared the way APFS compares them; an
item's own current name is free for it, so a file
``flib reprocess`` re-plans into the folder it is already in keeps its name.
Duplicates (RF-21) come last, unclassified: each goes to
``output_root / duplicates_folder`` under its own name (``-N`` if taken), once
its original is filed. A copy of an item of this run follows that item: if
the original stays where it is (sensitive, failed, left for later), so does
the copy, and nothing is recorded about it.

Inputs with a fixed ``category`` (#89): their files arrive with that
category and no AI answer (``Decision.by_rule``). They are filed there,
never sent to review, keeping their name unless the input has
``rename: true`` (the naming pattern applied to the original name), under
the input's ``layout`` when it has one, else the category's. An input with
``name: content`` gets an AI answer for the files it had something to send
for (``pinned_input``): filed in the input's category whatever the answer
says and whatever its confidence (the confidence then decides only the
name), renamed from the answer even under a category with ``rename: false``,
dated by the file's own date like any file of the input, under the same
layout.

With ``provider.name: by-type`` (``Decision.by_type``) no AI was asked either: a file
goes to the category of its kind under its own name, as with
``naming.keep_original``, and no confidence can send it to review. What goes there: a
file that could not be read, so not checked for secrets, and one with neither a category
for its type nor a catch-all one.

``flib simulate`` stops after this stage.
"""

from __future__ import annotations

import os
import re
import stat
import string
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import chain
from pathlib import Path
from typing import cast

from file_librarian.config import (
    Category,
    Config,
    InputConfig,
    folder_key,
    is_package_name,
    layout_segments,
)
from file_librarian.hashing import is_dataless
from file_librarian.models import (
    Classification,
    Decision,
    FileContext,
    FileStatus,
    NameChoice,
    ReviewReason,
)
from file_librarian.naming import (
    MAX_COUNTER,
    build_name,
    candidate_names,
    issuer_folder_name,
    issuer_key,
    issuer_matches,
    original_subject,
    safe_component,
    split_name,
    with_counter,
)
from file_librarian.scanner import Candidate, Duplicate


@dataclass(frozen=True, slots=True)
class PlannedItem:
    context: FileContext
    status: FileStatus
    destination: Path | None
    """``None`` means the item stays where it is."""
    reason: str
    classification: Classification | None = None
    renamed: bool = False
    name_choice: NameChoice | None = None
    """The subject the name was built from; ``None`` when no rename was considered."""
    review_reason: ReviewReason | None = None
    """Why it goes to review; ``None`` unless ``status`` is ``review``."""
    original: Path | None = None
    """For a duplicate, where its original is (or goes, in this run)."""
    layout_date: date | None = None
    """For an organized item, the date its category layout's ``{year}``/``{month}``
    come from; the index keeps it so the file never changes folders on its own."""
    by_rule: bool = False
    """Filed into its input's fixed category, with no AI (#89)."""
    pinned: bool = False
    """Filed into its input's fixed category, named by the AI (``name: content``): the
    index marks it filed by its input's rule all the same (``files.filed_by_rule``)."""
    by_type: bool = False
    """Filed by its extension, with no AI (``Decision.by_type``)."""
    backoff: bool = False
    """A failure that may be the server's: once out of attempts, tried again later."""
    pause: bool = False
    """One of the failures that stopped the run: tried again a day later."""

    @property
    def review_category(self) -> str | None:
        """The category the model suggested for an item going to review."""
        if self.status is not FileStatus.REVIEW or self.classification is None:
            return None
        return self.classification.category[:MAX_SUGGESTED]


@dataclass(slots=True)
class Plan:
    items: list[PlannedItem] = field(default_factory=list)

    def moves(self) -> list[PlannedItem]:
        return [i for i in self.items if i.destination is not None]


# How much of a suggested category outside the configuration is kept.
MAX_SUGGESTED = 100


class UnsafeDestinationError(RuntimeError):
    """A computed destination escaped the configured folders. Always a bug."""


def _key(path: Path) -> tuple[str, ...]:
    return tuple(folder_key(part) for part in path.parts)


def same_folder(a: Path, b: Path) -> bool:
    """``a`` and ``b`` are the same folder: by identity when both exist, else by
    name compared the way APFS compares names (a folder renamed only in case,
    or stored in another Unicode form, is the same folder)."""
    if a == b:
        return True
    try:
        return a.samefile(b)
    except OSError:
        return _key(a) == _key(b)


class _Names:
    """Names taken per folder: on disk plus already planned, APFS-style.

    ``items``: the paths items of this plan are given (``_key``), so no layout
    folder is ever planned at one of them.
    """

    def __init__(self) -> None:
        self._taken: dict[Path, set[str]] = {}
        self.items: set[tuple[str, ...]] = set()

    def claim(self, folder: Path, name: str, own: Path, tag: str = "") -> str:
        """A free name in ``folder``. ``own`` is where the item is now: its own
        name is free for it (``flib reprocess`` re-plans files already in place).

        After ``name-999``, ``tag`` (the start of the content's hash) makes another
        name, ``name-<tag>``, then ``name-<tag>-2``...: a thousandth ``photo.png``
        in one folder is still filed.
        """
        taken = self._listed(folder)
        mine = folder_key(own.name) if same_folder(own.parent, folder) else None
        candidates = candidate_names(name)
        if tag:
            candidates = chain(candidates, candidate_names(with_counter(name, tag)))
        for candidate in candidates:
            key = folder_key(candidate)
            if key not in taken or key == mine:
                taken.add(key)
                self.items.add(_key(folder / candidate))
                return candidate
        # What to do comes before the folder: the reason kept is cut at 300 characters.
        raise UnsafeDestinationError(
            f"no free name for {name}: rename or move some of the {MAX_COUNTER} or more "
            "files of that name already there (a layout such as {year} spreads a folder "
            f"out), then run flib again; folder: {folder}"
        )

    def reserve(self, folder: Path, name: str) -> None:
        """``name`` is a layout folder planned in ``folder``: no item gets that name."""
        self._listed(folder).add(folder_key(name))

    def _listed(self, folder: Path) -> set[str]:
        """The names taken in ``folder``, listed once per plan and kept up to date by
        claims and reservations: listing it per file made planning quadratic."""
        taken = self._taken.get(folder)
        if taken is None:
            taken = self._taken[folder] = self._on_disk(folder)
        return taken

    @staticmethod
    def _on_disk(folder: Path) -> set[str]:
        try:
            return {folder_key(p.name) for p in folder.iterdir()}
        except FileNotFoundError:
            return set()
        except NotADirectoryError as exc:
            raise UnsafeDestinationError(f"{folder} exists and is not a folder") from exc


class _Folders:
    """Sub-folders per parent folder: real folders on disk plus those already planned.

    ``made_by_flib``: folders flib moved files into (from the journal), preferred
    when two folders hold the same issuer. ``units``: where the index has folder
    units, and ``names`` the item names of this plan: a downloaded folder is an
    item of its own, never a folder to file anything else into, and neither is a
    folder that looks like a package (``config.is_package_name``).
    """

    def __init__(
        self,
        made_by_flib: Collection[Path] = (),
        units: Collection[Path] = (),
        names: _Names | None = None,
    ) -> None:
        self._known: dict[Path, list[str]] = {}
        self._made = {_key(path) for path in made_by_flib}
        self._units = {_key(path) for path in units}
        self._names = names

    def _item(self, path: Path) -> bool:
        key = _key(path)
        claimed = self._names.items if self._names is not None else set()
        return key in self._units or key in claimed or is_package_name(path.name)

    def _listed(self, parent: Path) -> list[str]:
        """The folders in ``parent``, listed once per plan (then kept up to date)."""
        names = self._known.get(parent)
        if names is None:
            names = self._known[parent] = _real_folders(parent)
        return names

    def names(self, parent: Path) -> list[str]:
        return [n for n in self._listed(parent) if not self._item(parent / n)]

    def add(self, parent: Path, name: str) -> None:
        """``name`` is planned under ``parent`` (a no-op if it is there already)."""
        names = self._listed(parent)
        if not any(folder_key(n) == folder_key(name) for n in names):
            names.append(name)
        if self._names is not None:
            self._names.reserve(parent, name)

    def level(self, top: Path, segments: Sequence[str]) -> list[Path]:
        """The folders below ``top`` that the layout ``segments`` could have made (one
        level per segment: four digits for ``{year}``, two for ``{month}``), on disk
        or planned, in a fixed order. The user's own folders are not among them."""
        found = [top]
        for segment in segments:
            pattern = _segment_pattern(segment)
            found = [
                parent / name
                for parent in found
                for name in self.names(parent)
                if pattern.fullmatch(unicodedata.normalize("NFC", name))
            ]
        return sorted(found)

    def issuer(
        self,
        parent: Path,
        issuer: str,
        *,
        own: Path | None = None,
        siblings: Collection[Path] = (),
    ) -> str | None:
        """The folder under ``parent`` for ``issuer``; ``None`` when no folder name
        can be made.

        The folder ``own`` (the file being placed) is already in wins if it holds
        this issuer at all: a file is never moved because a sibling folder with an
        equivalent name appeared. Otherwise one that holds it (``issuer_matches``;
        of several, one flib made, then the oldest). Otherwise a new folder,
        spelled like the issuer's folder in one of ``siblings`` (the same level of
        the layout elsewhere, such as other years), else like the issuer.
        """
        names = self.names(parent)
        if own is not None and own.is_relative_to(parent):
            inside = own.relative_to(parent).parts
            if len(inside) > 1 and issuer_matches(issuer, [inside[0]]):
                # As spelled on disk now (the user may have changed its case).
                here = [n for n in names if same_folder(parent / n, parent / inside[0])]
                if here:
                    return here[0]
        found = issuer_matches(issuer, names)
        if found:
            return self._prefer(parent, found)
        name = None
        key = issuer_key(issuer)
        for other in siblings:
            if same_folder(other, parent):
                continue
            # Only the same name: a spelling is never borrowed through a slip.
            spelled = [n for n in self.names(other) if issuer_key(n) == key]
            if spelled:
                name = issuer_folder_name(self._prefer(other, spelled))
                break
        name = name or issuer_folder_name(issuer)
        if name is None or self._item(parent / name):
            return None  # an item of its own is there, or will be: never a folder for it
        self._listed(parent).append(name)
        return name

    def _prefer(self, parent: Path, found: list[str]) -> str:
        if len(found) == 1:
            return found[0]
        made = [name for name in found if _key(parent / name) in self._made]
        return min(made or found, key=lambda name: (_born(parent / name), name))


def _born(path: Path) -> float:
    try:
        st = os.lstat(path)
    except OSError:
        return float("inf")  # planned, not made yet: the newest
    return float(getattr(st, "st_birthtime", st.st_mtime))


def _real_folders(parent: Path) -> list[str]:
    """The visible real folders in ``parent`` (no symlinks, no files, nothing only in
    iCloud), by name as stored. A ``parent`` only in iCloud, or unreadable, is not
    listed at all: listing it would download it (RF-24)."""
    try:
        if is_dataless(os.lstat(parent)):
            return []
        entries = list(os.scandir(parent))
    except OSError:
        return []
    names = []
    for entry in entries:
        try:
            if entry.name.startswith(".") or not entry.is_dir(follow_symlinks=False):
                continue
            if is_dataless(entry.stat(follow_symlinks=False)):
                continue
        except OSError:
            continue
        names.append(entry.name)
    return sorted(names)


def _segment_pattern(segment: str) -> re.Pattern[str]:
    """What a folder made from one layout segment looks like."""
    pattern = ""
    for text, name, _, _ in string.Formatter().parse(segment):
        pattern += re.escape(text)
        if name == "year":
            pattern += r"\d{4}"
        elif name == "month":
            pattern += r"(?:0[1-9]|1[0-2])"
        elif name is not None:
            pattern += r".+"
    return re.compile(pattern)


def _real_folder(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _usable_folder(path: Path) -> bool:
    """Nothing is at ``path`` yet, or a real folder is that is not only in iCloud
    (listing it to find a free name would download it)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and not is_dataless(st)


def layout_parts(
    category: Category,
    folder: Path,
    when: date,
    issuer: str | None,
    folders: _Folders,
    own: Path | None = None,
) -> tuple[str, ...]:
    """The sub-folders ``category``'s layout gives a file, below its folder ``folder``.

    ``own``: where the file is now, if it is already in the library. The
    layout stops at the first value that is unknown or unusable: the file
    goes to the deepest folder resolved (see the module docstring).
    """
    if category.layout is None:
        return ()
    top = folder
    parts: list[str] = []
    segments = layout_segments(category.layout)
    for depth, segment in enumerate(segments):
        name: str | None
        if segment == "{issuer}":
            siblings = folders.level(top, segments[:depth]) if depth else []
            name = folders.issuer(folder, issuer, own=own, siblings=siblings) if issuer else None
        else:
            name = segment.format(year=f"{when.year:04d}", month=f"{when.month:02d}")
        if name is None or not _usable_folder(folder / name):
            break
        folders.add(folder, name)
        parts.append(name)
        folder = folder / name
    return tuple(parts)


class Placement:
    """The names and issuer folders one plan has taken so far, on disk and planned.

    ``flib reprocess --apply-layout`` places files with it the way a run does.
    ``made_by_flib``: folders the journal shows flib moved files into.
    """

    def __init__(self, made_by_flib: Collection[Path] = (), units: Collection[Path] = ()) -> None:
        self.names = _Names()
        self.folders = _Folders(made_by_flib, units, self.names)

    def in_category(
        self,
        config: Config,
        category: Category,
        file_name: str,
        ctx: FileContext,
        *,
        when: date,
        issuer: str | None,
    ) -> tuple[Path, str | None]:
        """Where ``ctx`` goes in ``category``, its layout applied, under ``file_name``
        (or the next free ``-N``), and a note when the layout could not be used.

        A layout folder that cannot take the file never fails it: it goes to the
        category's own folder instead, and the note says why.
        """
        folder = config.output_root / category.name
        sub = layout_parts(category, folder, when, issuer, self.folders, own=ctx.path)
        try:
            return _destination(config, category.name, file_name, self.names, ctx, sub), None
        except UnsafeDestinationError as exc:
            if not sub:
                raise
            top = _destination(config, category.name, file_name, self.names, ctx)
            return top, f"layout not used ({exc})"[:200]


def plan(
    decisions: list[Decision],
    config: Config,
    *,
    today: date | None = None,
    keep_names: Collection[Path] = (),
    duplicates: Collection[Duplicate] = (),
    layout_dates: Mapping[Path, date] | None = None,
    made_by_flib: Collection[Path] = (),
    units: Collection[Path] = (),
    original_names: Mapping[Path, str] | None = None,
    placement: Placement | None = None,
) -> Plan:
    """Plan every decision, then every duplicate. ``today`` names files that carry
    no other date.

    Items at a path in ``keep_names`` are never renamed (``flib reprocess``:
    a name the user chose). ``layout_dates`` gives files already in the
    library the date the index keeps for their layout (``files.layout_date``);
    it is used as it is, so reprocessing never moves a file to another year or
    month because of a new answer or of file metadata. ``made_by_flib``: the
    folders the journal shows flib moved files into (``Store.flib_folders``);
    ``units``: where the index has folder units (``Store.unit_paths``), never
    taken for layout folders. ``original_names``: with ``naming.keep_original``, the
    name a file had before flib first filed it (``flib reprocess --rename`` gives it
    back); a file not in it keeps its current name. ``placement``: names and folders
    already taken by the caller (``flib reprocess`` places more files after the plan).
    """
    result = Plan()
    placement = placement or Placement(made_by_flib, units)
    names = placement.names
    today = today or date.today()
    layout_dates = layout_dates or {}
    original_names = original_names or {}
    for decision in decisions:
        path = decision.context.path
        try:
            item = _plan_one(
                decision,
                config,
                placement,
                today,
                path in keep_names,
                layout_dates.get(path),
                original_names.get(path),
            )
        except (UnsafeDestinationError, OSError) as exc:
            # One odd item must never stop the run: it stays where it is.
            item = PlannedItem(
                decision.context, FileStatus.FAILED, None, f"cannot plan: {exc}"[:300]
            )
        result.items.append(item)
    going = {item.context.path: item for item in result.items}
    for duplicate in duplicates:
        ctx = duplicate_context(duplicate.candidate)
        try:
            item = _plan_duplicate(ctx, duplicate, going, config, names)
        except (UnsafeDestinationError, OSError) as exc:
            # It stays, and nothing is recorded: its content's row is the original's.
            reason = f"cannot plan: {exc}"[:300]
            item = PlannedItem(ctx, FileStatus.SKIPPED, None, reason, original=duplicate.original)
        result.items.append(item)
    return result


def duplicate_context(candidate: Candidate) -> FileContext:
    """What a duplicate needs to be moved: nothing is read from it besides the scan."""
    return FileContext(
        path=candidate.path,
        sha256=candidate.sha256,
        size_bytes=candidate.size_bytes,
        extension=candidate.path.suffix.lower(),
        mtime_ns=candidate.mtime_ns,
        inode=candidate.inode,
        is_unit=candidate.is_unit,
        input=candidate.input,
    )


def _plan_duplicate(
    ctx: FileContext,
    duplicate: Duplicate,
    going: dict[Path, PlannedItem],
    config: Config,
    names: _Names,
) -> PlannedItem:
    """A duplicate goes to the duplicates folder once its original is filed (RF-21).

    A copy of an item of this run follows it: if the original stays where it
    is (sensitive, failed, left for a later run), so does the copy.
    """
    original = duplicate.original
    if not duplicate.in_library:
        item = going.get(duplicate.original)
        if item is None or item.status not in _FILED:
            why = "is left for a later run" if item is None else f"stays ({item.status.value})"
            reason = f"same content as another item of this run, which {why}"
            return PlannedItem(ctx, FileStatus.SKIPPED, None, reason, original=duplicate.original)
        # Organized and review items always have a destination.
        original = cast(Path, item.destination)
    destination = _destination(config, config.duplicates_folder, ctx.path.name, names, ctx)
    return PlannedItem(
        ctx,
        FileStatus.DUPLICATE,
        destination,
        "duplicate",
        renamed=destination.name != ctx.path.name,
        original=original,
    )


_FILED = frozenset({FileStatus.ORGANIZED, FileStatus.REVIEW})


def _plan_one(
    decision: Decision,
    config: Config,
    placement: Placement,
    today: date,
    keep_name: bool,
    fixed: date | None,
    first_name: str | None = None,
) -> PlannedItem:
    ctx = decision.context
    names = placement.names
    if ctx.sensitive:
        reason = ctx.metadata.sensitive or "sensitive content"
        return PlannedItem(ctx, FileStatus.SENSITIVE, None, f"sensitive: {reason}")
    answer = decision.classification
    if answer is None:
        reason = decision.error or "not classified"
        return PlannedItem(
            ctx, FileStatus.FAILED, None, reason, backoff=decision.backoff, pause=decision.pause
        )

    if unread(ctx, config):
        # Its secret scan never ran: someone looks at it before it is filed.
        reason = f"could not be read, so not checked for secrets: {ctx.metadata.extraction_error}"
        item = _to_review(ctx, answer, config, names, reason[:300], ReviewReason.UNREAD)
        return replace(item, by_type=decision.by_type)

    limits = config.limits
    pin = None if decision.by_rule else pinned_input(ctx, config)
    category = config.category(pin.category if pin and pin.category else answer.category)
    if category is None and decision.by_type:
        # No category for its type, nor one for the rest: never an arbitrary one.
        reason = f"no category for its type: {answer.category}"
        item = _to_review(ctx, answer, config, names, reason, ReviewReason.UNKNOWN_CATEGORY)
        return replace(item, by_type=True)
    if category is None:
        reason = f"model chose unknown category {answer.category[:40]!r}"
        return _to_review(ctx, answer, config, names, reason, ReviewReason.UNKNOWN_CATEGORY)
    if pin is None and not decision.by_type and answer.confidence < limits.confidence_threshold:
        reason = f"confidence {answer.confidence:.2f} < {limits.confidence_threshold:.2f}"
        return _to_review(ctx, answer, config, names, reason, ReviewReason.LOW_CONFIDENCE)

    if decision.by_rule:
        return _plan_by_rule(ctx, answer, category, config, placement, today, keep_name, fixed)
    if pin is not None and answer.category != category.name:
        # The index keeps the answer's category: it must be the folder's.
        answer = answer.model_copy(update={"category": category.name})
    if pin is not None and pin.layout is not None:
        category = category.model_copy(update={"layout": pin.layout})
    # A file of an input named by content is dated like any file of a fixed category:
    # by when it was made (a screenshot's capture), not by a date it shows.
    dated = (fixed or ctx.downloaded or today) if pin is not None else None

    original = ctx.path.name
    new_name = None
    choice: NameChoice | None = None
    keep_original = config.naming.keep_original or decision.by_type
    if keep_original and not keep_name and first_name:
        new_name = first_name  # back to the name it came with (reprocess --rename)
    if (
        not keep_name
        and not keep_original
        and not ctx.is_unit
        # a new name needs evidence from the content (text, or pixels the model saw)
        and (ctx.text or ctx.vision_used)
        and (category.rename or pin is not None)
        and answer.confidence >= config.naming.rename_confidence_threshold
    ):
        when = dated or answer.document_date or ctx.downloaded or today
        choice = answer.name_choice
        if choice == "original":
            new_name = build_name(original, original_subject(original), when, config.naming)
            if new_name is None:  # nothing usable left of the original: take the proposal
                choice = "proposed"
        if choice == "proposed":
            new_name = build_name(original, answer.suggested_name, when, config.naming)
    chosen = new_name or original
    layout_date = dated or fixed or answer.document_date or ctx.downloaded or today
    destination, note = placement.in_category(
        config, category, chosen, ctx, when=layout_date, issuer=answer.issuer
    )
    reason = f"category {category.name}"
    if keep_original and new_name is not None and new_name != original:
        reason += ", original name restored"
    elif decision.by_type:
        reason += " (by type, no AI)"
    elif choice == "original" or keep_original:
        reason += ", original name kept"
    if note:
        reason += f"; {note}"
    return PlannedItem(
        ctx,
        FileStatus.ORGANIZED,
        destination,
        reason,
        answer,
        renamed=destination.name != original,
        name_choice=choice,
        # By type, a date is only worth keeping when it chose a folder: without one, the
        # first AI to read the file (``flib reprocess``) dates it by what it says.
        layout_date=layout_date if category.layout or not decision.by_type else None,
        pinned=pin is not None,
        by_type=decision.by_type,
    )


def pinned_input(ctx: FileContext, config: Config) -> InputConfig | None:
    """The input of ``ctx`` when it has a fixed category and names its files by content
    (``Config.names_by_content``): the AI named the file, the input chose its category."""
    if ctx.input is None:
        return None
    rules = config.input_rules(ctx.input)
    return rules if config.names_by_content(rules) else None


def unread(ctx: FileContext, config: Config) -> bool:
    """The item's content could not be read within the limits (reading took longer than
    ``extractors.base.READ_SECONDS``, or the reader of a format flib reads failed on it
    and it is not text-like either: ``FileMetadata.unscanned``):
    with ``sensitive.detect_secrets`` it was never checked for secrets, so it goes to
    review instead of being filed automatically. A file read only in part (past
    ``context.SCAN_WINDOW``, a PDF's first pages) is not this: it was read."""
    return config.sensitive.detect_secrets and ctx.metadata.unscanned


def _plan_by_rule(
    ctx: FileContext,
    answer: Classification,
    category: Category,
    config: Config,
    placement: Placement,
    today: date,
    keep_name: bool,
    fixed: date | None,
) -> PlannedItem:
    """A file of an input with a fixed category (#89): no AI was asked.

    It keeps its name unless the input says ``rename: true`` (and
    ``naming.keep_original`` is off), which applies
    ``naming.pattern`` to the original name with the download date; the
    input's ``layout``, when set, replaces the category's.
    """
    rules = config.input_rules(ctx.input) if ctx.input is not None else None
    if rules is not None and rules.layout is not None:
        category = category.model_copy(update={"layout": rules.layout})
    original = ctx.path.name
    when = fixed or ctx.downloaded or today
    chosen = original
    if rules is not None and config.renames_by_rule(rules) and not keep_name and not ctx.is_unit:
        chosen = build_name(original, original_subject(original), when, config.naming) or original
    destination, note = placement.in_category(config, category, chosen, ctx, when=when, issuer=None)
    reason = f"category {category.name} (input rule, no AI)"
    if config.naming.keep_original:
        reason += ", original name kept"
    if note:
        reason += f"; {note}"
    return PlannedItem(
        ctx,
        FileStatus.ORGANIZED,
        destination,
        reason,
        answer,
        renamed=destination.name != original,
        layout_date=when,
        by_rule=True,
    )


def _to_review(
    ctx: FileContext,
    answer: Classification,
    config: Config,
    names: _Names,
    reason: str,
    code: ReviewReason,
) -> PlannedItem:
    destination = _destination(config, config.review_folder, ctx.path.name, names, ctx)
    return PlannedItem(
        ctx,
        FileStatus.REVIEW,
        destination,
        reason,
        answer,
        renamed=destination.name != ctx.path.name,
        review_reason=code,
    )


def safe_file_name(file_name: str, sha256: str) -> str:
    """``file_name`` made a harmless single file name (``safe_component``); one that
    sanitizes to nothing (" ", "...") gets a neutral one from the content's hash."""
    safe = safe_component(file_name)
    if not safe.strip(" .\u00a0") or safe.startswith("."):
        safe = f"unnamed-{sha256[:8]}{split_name(file_name)[1]}"
    return safe


def _destination(
    config: Config,
    folder_name: str,
    file_name: str,
    names: _Names,
    ctx: FileContext,
    sub: tuple[str, ...] = (),
) -> Path:
    """``output_root / folder_name / *sub / <free safe name>``, checked.

    ``sub``: a category layout's sub-folders, each a single plain folder name.
    """
    allowed = {c.name for c in config.categories} | {config.review_folder, config.duplicates_folder}
    if folder_name not in allowed:
        raise UnsafeDestinationError(f"folder {folder_name!r} is not configured")
    if sub and config.category(folder_name) is None:
        raise UnsafeDestinationError(f"folder {folder_name!r} has no layout")
    safe = safe_file_name(file_name, ctx.sha256)
    top = config.output_root / folder_name
    folder = top
    for part in sub:
        if not part or part in {".", ".."} or "/" in part or "\x00" in part:
            raise UnsafeDestinationError(f"sub-folder {part!r} is not a plain folder name")
        # A folder already there is taken as it is spelled on disk (a ':' Finder
        # shows as '/', another Unicode form); a new one must be a safe name.
        if safe_component(part) != part and not _real_folder(folder / part):
            raise UnsafeDestinationError(f"sub-folder {part!r} is not a plain folder name")
        folder = folder / part
    final = folder / names.claim(folder, safe, ctx.path, ctx.sha256[:8])
    if (
        final.parent != folder
        or len(final.relative_to(top).parts) != len(sub) + 1
        or not final.is_relative_to(config.output_root)
    ):
        raise UnsafeDestinationError(f"{final} escapes {folder}")
    return final
