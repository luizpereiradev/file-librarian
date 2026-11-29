"""The Review page and the undo pages (#115), built on the server like the others.

- **Review** (``GET /review``): the files waiting in the review folder, by
  reason and suggested category, the biggest group first. Each file has
  Accept (its suggested category, when that is configured), another category
  and/or a new name, Put back (undo its last move), and Open / Show in
  Finder. A group of more than one with a configured suggestion has "Accept
  all", which goes to a confirmation page first. A suggestion that is not set up
  is offered as a new category instead (``ui.suggested``, #155), or the group says
  why it cannot be.
- **Accept all** (``GET /review/accept?g=<group>``): lists the files it would
  move (at most ``actions.BULK_CAP``, never one missing on disk) and posts
  them, as one run. ``g`` is keyed with the session's secret.
- **Undo** (``GET /undo?run=<id>`` or ``?file=<id>``): what undoing would
  put back, and where, and what it would skip and why, before anything is
  done; the button posts it.

Every page only reads (the index is opened read-only); the forms post to
the routes in ``server.POST_ROUTES`` (``actions`` does the work), and each
POST ends in a redirect back here with ``?n=<id>``: what happened, kept on
the server for the session, so no name goes in an address and reload,
Back and Forward never do anything again. Text from the index or the model
(names, suggested categories, descriptions) loses its format characters
(``views.shown``); names are isolated (``<bdi>``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

from file_librarian.config import Config
from file_librarian.db.store import FileRow, OperationRow
from file_librarian.i18n import Msg, t
from file_librarian.models import ReviewReason
from file_librarian.ui import actions, suggested, thumbnails
from file_librarian.ui.actions import Group, Outcome
from file_librarian.ui.markup import (
    Markup,
    banner,
    csrf_field,
    el,
    join,
    layout,
    no_run_yet,
    prose,
)
from file_librarian.ui.views import (
    BadRequest,
    Page,
    Unreadable,
    file_actions,
    filename,
    folder,
    local_moment,
    message,
    one_choice,
    openable,
    query_params,
    read_index,
    sentence,
    shown,
    together,
    unreadable,
)

GONE = t("review.outcome_gone")
MAX_UNDO_LISTED = 200
"""Most moves an undo confirmation lists; the rest are counted."""

REASONS = {
    ReviewReason.LOW_CONFIDENCE: t("review.reason.low_confidence"),
    ReviewReason.UNKNOWN_CATEGORY: t("review.reason.unknown_category"),
    ReviewReason.CATEGORY_REMOVED: t("review.reason.category_removed"),
    ReviewReason.MOVED_BY_HAND: t("review.reason.moved_by_hand"),
    ReviewReason.UNREAD: t("review.reason.unread"),
}


def outcome_notice(outcome: Outcome | None, gone: bool) -> Markup | None:
    """What the last action did, at the top of the page it led to: a banner (green when
    it was done, in the danger colour when refused) with its Undo inside it, and the
    files it named under it."""
    if gone:
        return message(GONE)
    if outcome is None:
        return None
    items = [
        el("li", filename(item.name), " ", el("span", prose(item.text))) for item in outcome.items
    ]
    undo = None
    if outcome.undo_run is not None:
        undo = el(
            "a", outcome.undo_label, href=f"/undo?run={outcome.undo_run}", class_="button small"
        )
    if outcome.name is not None:
        text = join(filename(outcome.name), " ", prose(outcome.text))
    else:
        text = prose(sentence(outcome.text))
    added = None
    if outcome.added is not None:  # a category this action added (#155): it stays
        stays = "review.new.stays" if outcome.undo_run is not None else "review.new.stays_not_moved"
        added = el(
            "p",
            t(stays, name=shown(outcome.added)),
            " ",
            el("a", t("review.new.to_settings"), href="/settings#s-categories"),
            class_="note",
        )
    listed = None
    if items:  # under the banner, folded: the banner says what happened
        listed = el(
            "details",
            el("summary", t("review.show_files", count=len(items))),
            el("ul", *items, class_="moves"),
            class_="fold",
            open=outcome.error,  # what was refused, and why, is never folded away
        )
    # One banner: what happened, then inside it the second line (the category that
    # stays) and the files, folded; its Undo at its right.
    more = join(added, listed) if added is not None or listed is not None else None
    return el(
        "div",
        banner(text, error=outcome.error, actions=undo, more=more),
        class_="outcome",
    )


def _in_review(processed_at: str, now: datetime) -> str:
    """How long a file has waited in review, in words."""
    try:
        moment = datetime.fromisoformat(processed_at)
    except ValueError:
        return t("review.in_review")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    days = (now - moment).days
    if days <= 0:
        return t("review.in_review_today")
    return together(t("review.in_review_days", count=days))  # "há 1 dia" never split


def _confidence(value: float) -> Msg:
    """How sure the AI was, in words, with the percentage: ``low confidence (55%)``."""
    percent = round(value * 100)
    level = "low" if value < 0.6 else "medium" if value < 0.8 else "high"
    return t(f"review.confidence.{level}", percent=percent)


def _title(group: Group, config: Config | None = None) -> Msg:
    """``Category not set up: suggested Recipes``; ``Category set up since: ...`` once
    the suggestion is configured (added from here, or in Settings, #155)."""
    reason = t("review.reason.none") if group.reason is None else REASONS[group.reason]
    if _set_up_since(group, config):
        reason = t("review.reason.set_up_since")
    if group.suggested:
        return t("review.group_suggested", reason=reason, suggested=shown(group.suggested))
    return reason


def _set_up_since(group: Group, config: Config | None) -> bool:
    """A category that was not set up when the file was filed, and is now."""
    return (
        config is not None
        and group.reason is ReviewReason.UNKNOWN_CATEGORY
        and group.target(config) is not None
    )


def _explained(reason: ReviewReason | None, suggested: str | None) -> Msg:
    """``models.explain_review`` as a sentence, in the catalogue's words."""
    if reason is ReviewReason.LOW_CONFIDENCE:
        if suggested:
            return t("review.explain.low_confidence_suggested", suggested=suggested)
        return t("review.explain.low_confidence")
    if reason is ReviewReason.UNKNOWN_CATEGORY:
        return t("review.explain.unknown_category", suggested=suggested or "?")
    if reason is ReviewReason.CATEGORY_REMOVED:
        return t("review.explain.category_removed")
    if reason is ReviewReason.MOVED_BY_HAND:
        return t("review.explain.moved_by_hand")
    if reason is ReviewReason.UNREAD:
        return t("review.explain.unread")
    return t("review.explain.unknown")


# --- Review ----------------------------------------------------------------------------


def review_page(
    config: Config,
    csrf: str,
    outcome: Outcome | None,
    *,
    gone: bool,
    secret: str,
    config_path: Path | None = None,
    pictures: thumbnails.Thumbnails | None = None,
    page: int = 1,
) -> Page:
    """``secret``: the session's, which keys each group's name and each thumbnail's
    address. ``config_path``: the configuration file, where a suggested
    category that is not set up can be added (#155). ``pictures``: the server's
    thumbnails (#155); without them every file gets its icon. When every file in review
    is listed, the pictures of the others go.

    ``page``: which ``PER_PAGE`` files of the groups, in order, the page shows (each
    file has its own forms: 500 on one page made 1.5 MB). Each group keeps its whole
    count and its "Accept all"; a pager says which files these are of how many."""
    heading = t("nav.review")
    parts: list[Markup | None] = [
        el("h1", heading),
        None,  # the subtitle, once the files are counted
        outcome_notice(outcome, gone),
    ]
    if not config.database.exists():  # no file waits: the lead would say one does
        parts[1:] = [outcome_notice(outcome, gone), no_run_yet("review")]
        return HTTPStatus.OK, layout(heading, "review", join(parts), csrf)
    try:
        with read_index(config) as store:
            groups, more = actions.review_groups(store, secret)
    except Unreadable as exc:
        parts.append(message(unreadable(exc), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(heading, "review", join(parts), csrf)
    total = sum(len(g.rows) for g in groups) + more
    parts[1] = el("p", t("review.lead_count", count=total), class_="lead") if total else None
    if pictures is not None and not more:
        pictures.keep_only([r for g in groups for r in g.rows])
    if not groups:
        parts.append(message(t("review.nothing")))
        return HTTPStatus.OK, layout(heading, "review", join(parts), csrf)
    listed = sum(len(g.rows) for g in groups)
    pages = max(1, -(-listed // PER_PAGE))
    page = min(page, pages)  # files handled since: the last page there is
    first_page = {g.key: _page_of(groups, g) for g in groups}
    if len(groups) > 2:  # two groups are both in view: no list of links to them
        links = [
            el(
                "a",
                t("review.group_chip", title=_title(g, config), count=len(g.rows)),
                href=f"#g-{g.key}" if first_page[g.key] == page else _at(first_page[g.key], g),
            )
            for g in groups
        ]
        parts.append(
            el(
                "nav",
                el("span", t("review.jump"), class_="label"),
                *links,
                class_="jump",
                aria_label=t("review.groups_label"),
            )
        )
    now = datetime.now(UTC)
    picture = _Pictures(secret, pictures)
    pager = _pager(page, pages, listed)
    parts.append(pager)
    start = (page - 1) * PER_PAGE
    for group in groups:
        here = group.rows[max(0, start) : max(0, start + PER_PAGE)]
        start -= len(group.rows)
        if here:
            parts.append(_group(group, config, csrf, now, picture, config_path, here))
    parts.append(pager)
    if more:
        parts.append(message(t("review.more", count=more)))
    title = t("review.title", count=total)
    return HTTPStatus.OK, layout(title, "review", join(parts), csrf)


PER_PAGE = 100
"""Files one Review page shows; the pager leads to the others."""


def _page_of(groups: list[Group], group: Group) -> int:
    """The page a group's first file is on."""
    before = 0
    for g in groups:
        if g is group:
            break
        before += len(g.rows)
    return before // PER_PAGE + 1


def _at(page: int, group: Group | None = None) -> str:
    """The address of Review page ``page`` (at ``group``, if given)."""
    where = "/review" if page == 1 else f"/review?page={page}"
    return where if group is None else f"{where}#g-{group.key}"


def _pager(page: int, pages: int, listed: int) -> Markup | None:
    """Which files this page shows, of how many, and the way to the others."""
    if pages == 1:
        return None
    first, last = (page - 1) * PER_PAGE + 1, min(page * PER_PAGE, listed)
    return el(
        "nav",
        el("span", t("review.page", first=first, last=last, total=listed), class_="label"),
        el("a", t("review.page_previous"), href=_at(page - 1)) if page > 1 else None,
        el("a", t("review.page_next"), href=_at(page + 1)) if page < pages else None,
        class_="jump pager",
        aria_label=t("review.pages_label"),
    )


def page_number(text: str | None) -> int:
    """``page`` in the address: a whole number from 1, at most four digits."""
    if text is None:
        return 1
    if not (text.isascii() and text.isdigit()) or len(text) > 4 or int(text) < 1:
        raise BadRequest
    return int(text)


def _facts(row: FileRow, config: Config, now: datetime) -> tuple[Msg, str]:
    """Where a file came from, and how long it has waited, in words."""
    return t("review.from", folder=folder(row.original_path, config)), _in_review(
        row.processed_at, now
    )


def _sure(values: list[float]) -> Markup | None:
    """How sure flib was, as one small tag: "unsure · 30%" (amber) or "confident · 90%"
    (neutral); for files that differ, the range ("unsure · 30-45%", an en dash). None
    when no file says, or when they are not all on the same side."""
    if not values or len({v < SURE for v in values}) != 1:
        return None
    low, high = round(min(values) * 100), round(max(values) * 100)
    unsure = values[0] < SURE
    kind = "unsure" if unsure else "confident"
    if low == high:
        words = t(f"review.tag.{kind}", percent=low)
    else:
        words = t(f"review.tag.{kind}_range", low=low, high=high)
    return el("span", words, class_=f"badge sure {kind}")


SURE = 0.7
"""From this confidence on, a file reads as "confident" (below it, "unsure")."""


def _shared_facts(rows: list[FileRow], config: Config, now: datetime) -> Markup | None:
    """What every file of a group shares (where from, how long it waited, how sure
    flib was), said once in the group's header, for a group of one file too: every
    group says its facts in the same place. ``None`` when they differ: each card says
    its own."""
    if not rows:
        return None
    facts = {tuple(together(m) for m in _facts(r, config, now)) for r in rows}
    known = [r.confidence for r in rows if r.confidence is not None]
    if len(facts) != 1 or (known and len(known) != len(rows)):
        return None
    tag = _sure(known)
    if known and tag is None:  # some unsure, some confident: each card says its own
        return None
    origin, waited = _facts(rows[0], config, now)
    return join(el("span", origin, " · ", waited, class_="when"), " ", tag)


def _group(
    group: Group,
    config: Config,
    csrf: str,
    now: datetime,
    picture: _Pictures,
    config_path: Path | None = None,
    here: list[FileRow] | None = None,
) -> Markup:
    """A group's heading, why its files are here, and "Accept all" when it has one: the
    one filled button of the group (each file's Accept is then secondary). A suggestion
    that is not set up is offered as a new category instead (#155), or the heading says
    why it cannot be. ``here``: the group's files on this page (all, by default)."""
    target = group.target(config)
    explained = _explained(group.reason, group.suggested and shown(group.suggested))
    if _set_up_since(group, config):
        explained = t("review.explain.set_up_since", suggested=shown(target or ""))
    says_it = group.reason in (ReviewReason.LOW_CONFIDENCE, ReviewReason.UNKNOWN_CATEGORY)
    shared = _shared_facts(group.rows, config, now)
    head: list[Markup | None] = [
        el(
            "h2",
            _title(group, config),
            "\u00a0",  # the count stays with the last word when the heading wraps
            el("span", str(len(group.rows)), class_="badge count"),
        ),
        None if says_it and not _set_up_since(group, config) else el("p", explained, class_="note"),
        el("p", shared, class_="meta shared") if shared is not None else None,
    ]
    count, present = len(group.batch), len(group.present)
    verdict = suggested.offer(config, config_path, group)
    new = verdict.name if isinstance(verdict, suggested.Proposal) else None
    if isinstance(verdict, suggested.NotOffered):
        head.append(el("p", t("review.new.not_offered", why=verdict.why), class_="note"))
    bulk = (target is not None or new is not None) and count > 1
    if bulk and target is not None:
        label = t("review.accept_all_link", target=target, count=count)
        if count < present:
            label = t("review.accept_some_link", target=target, count=count, present=present)
        head.append(el("a", label, href=f"/review/accept?g={group.key}", class_="button primary"))
    elif bulk and new is not None:
        name = shown(new)
        label = t("review.new.all_link", name=name, count=count)
        if count < present:
            label = t("review.new.some_link", name=name, count=count, present=present)
        href = f"{suggested.ROUTE}?g={group.key}"
        head.append(el("a", label, href=href, class_="button primary"))
    files = [
        _file(row, target, config, csrf, now, picture, new=new, shared=shared is not None)
        for row in (group.rows if here is None else here)
    ]
    return el(
        "section",
        el("div", *head, class_="group-head"),
        el("ol", *files, class_="review-files", aria_label=_title(group, config)),
        class_="group",
        id=f"g-{group.key}",
    )


def _hidden(row: FileRow, csrf: str) -> Markup:
    return join(
        csrf_field(csrf),
        el("input", type="hidden", name="id", value=row.id),
        el("input", type="hidden", name="pin", value=actions.file_pin(row)),
    )


class _Pictures:
    """Each file's picture at the left of its card (#155): a neutral icon with its
    extension, drawn by the stylesheet, and on top of it, for an image or a PDF not known
    to fail, the thumbnail the server makes (an ``<img>`` that, when it fails, leaves the
    icon showing). ``alt`` is empty: the name and the description beside it say what the
    file is, and the picture only shows it."""

    def __init__(self, secret: str, pictures: thumbnails.Thumbnails | None) -> None:
        self.secret = secret
        self.pictures = pictures

    def __call__(self, row: FileRow, *, exists: bool) -> Markup:
        kind = thumbnails.family(row.current_name)
        image = None
        if exists and kind is not None and self.pictures and not self.pictures.failed(row):
            image = el(
                "img",
                src=thumbnails.address(self.secret, row),
                alt="",
                width=96,
                height=96,
                loading="lazy",
                decoding="async",
                class_="page" if kind == "pdf" else None,
            )
        ext = thumbnails.label(shown(row.current_name))
        return el(
            "div",
            el("span", ext, class_="ext") if ext else None,
            image,
            # a document's picture is drawn as a page, with its type on it: a sheet of
            # mostly white is a page, not a picture that failed (``app.css``)
            class_="thumb doc" if kind == "pdf" else "thumb",
            aria_hidden="true",
        )


def _file(
    row: FileRow,
    target: str | None,
    config: Config,
    csrf: str,
    now: datetime,
    picture: _Pictures,
    *,
    new: str | None = None,
    shared: bool = False,
) -> Markup:
    """One file: its name, where it came from, how long it waited, how sure the AI was;
    then one row of actions (Accept, Open, Show in Finder, Put back), and another
    category or a new name folded under it. ``primary``: Accept is the filled button
    (no "Accept all" above it). ``new``: a suggested category that is not set up and can
    be added (#155): its link takes Accept's place."""
    name = shown(row.current_name)
    exists = row.current_path.exists() or row.current_path.is_symlink()
    # Only what differs from the group's shared facts: where from and how long (one
    # line), how sure (a tag on its own line on a phone).
    origin, waited = _facts(row, config, now)
    parts: list[Markup | None] = [
        picture(row, exists=exists),
        el("div", el("strong", filename(row.current_name)), class_="hit-head"),
        None
        if shared
        else el(
            "div",
            el("span", origin, " · ", waited, class_="when"),
            " ",
            _sure([row.confidence] if row.confidence is not None else []),
            class_="meta",
        ),
    ]
    if row.original_name != row.current_name:
        parts.append(el("div", t("views.was", name=filename(row.original_name)), class_="meta"))
    if row.description:
        parts.append(el("p", shown(row.description), class_="desc"))
    if not exists:
        parts.append(
            el(
                "p",
                el("span", t("common.missing"), class_="badge danger"),
                " ",
                prose(t("review.reconcile")),
                class_="note",
            )
        )
        return el("li", *parts, class_="hit")
    accept = None
    if target is not None:
        accept = el(
            "form",
            _hidden(row, csrf),
            el("input", type="hidden", name="category", value=target),
            el(
                "button",
                t("review.accept", target=target),
                type="submit",
                class_="small",  # the section's one primary is its group action
                aria_label=t("review.accept_named", target=target, name=name),
            ),
            method="post",
            action="/review/file",
            class_="inline accept",
        )
    elif new is not None:  # a confirmation follows: a link, like "Accept all"
        label = shown(new)
        accept = el(
            "a",
            t("review.new.link", name=label),
            href=f"{suggested.ROUTE}?file={row.id}",
            class_="button small accept",
            aria_label=t("review.new.link_named", name=label, file=name),
        )
    put_back = el(
        "a",
        t("review.put_back"),
        href=f"/undo?file={row.id}",
        class_="button small caution",
    )
    can_open = openable(row.current_path)
    tools = file_actions(row.id, name, csrf, can_open=can_open, back=(("back", "review"),))
    # Not set up: "Choose a category…" either way; folded when adding it is offered.
    choose = target is None
    more = el(
        "details",
        el(
            "summary",
            t("review.more_menu"),
            el("span", " ", el("bdi", name, dir="ltr"), class_="sr-only"),
            class_="button small",
        ),
        el(
            "div",
            # the harmless two together; Put back, which moves the file, apart
            el("div", tools, put_back, class_="more-acts"),
            _move_form(row, config, csrf, name, choose=choose),
            class_="more-panel",
        ),
        class_="more",
        open=choose and new is None,  # nothing to accept: this is the way
    )
    parts.append(el("div", accept, more, class_="file-acts"))
    return el("li", *parts, class_="hit")


def _move_form(row: FileRow, config: Config, csrf: str, name: str, *, choose: bool) -> Markup:
    """Another category or a new name. It starts on "Keep in review": a new name typed
    alone only renames (#115 review), never files. The button says which it does
    (``app.css`` reads the choice), and a line under it says so too.

    ``choose``: a file with no suggestion to accept (its category is not set up): it
    starts on "Choose a category…", which must be changed (``required``), since keeping
    it in review does nothing for it. In the card's "More" menu, under its heading."""
    if choose:
        options = [el("option", t("review.choose"), value="", selected=True, disabled=True)]
    else:
        options = [el("option", t("review.keep"), value="", selected=True)]
    options += [
        el("option", t("review.move_to", category=c.name), value=c.name) for c in config.categories
    ]
    return el(
        "div",
        el("h3", t("review.other"), class_="more-head"),
        el(
            "form",
            _hidden(row, csrf),
            el(
                "label",
                el("span", t("review.category")),
                el(
                    "select",
                    *options,
                    name="category",
                    required=choose,
                    aria_label=t("review.category_named", name=name),
                ),
                class_="field",
            ),
            el(
                "label",
                el("span", t("review.new_name_optional")),
                el(
                    "input",
                    type="text",
                    name="name",
                    value="",
                    maxlength=255,
                    autocomplete="off",
                    spellcheck="false",
                    aria_label=t("review.new_name_named", name=name),
                ),
                class_="field",
            ),
            el(
                "button",
                el("span", t("review.rename_button"), class_="when-renaming"),
                el("span", t("review.move_button"), class_="when-moving"),
                el(
                    "span",
                    t("review.button_for", name=el("bdi", name, dir="ltr")),
                    class_="sr-only",
                ),
                type="submit",
            ),
            el("p", t("review.move_help_choose" if choose else "review.move_help"), class_="help"),
            method="post",
            action="/review/file",
            class_="move must-choose" if choose else "move",
        ),
        class_="other",
    )


# --- Accept all ------------------------------------------------------------------------


def card(*parts: Markup | None) -> Markup:
    """A confirmation or what it did: one centred card of readable width."""
    return el("section", *parts, class_="confirm-card")


def accept_page(config: Config, csrf: str, query: str, *, secret: str) -> Page:
    params = query_params(query, frozenset({"g"}))
    try:
        key = actions.a_group(one_choice(params, "g"))
    except actions.Malformed as exc:
        raise BadRequest from exc
    heading = t("review.accept_all")
    try:
        group = _read_group(config, secret, key)
    except Unreadable as exc:
        main = card(el("h1", heading), message(unreadable(exc), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(heading, "review", main, csrf)
    target = None if group is None else group.target(config)
    batch = [] if group is None else group.batch
    if group is None or target is None or not batch:
        main = card(el("h1", heading), message(t("review.group_gone"), error=True), _onward())
        return HTTPStatus.OK, layout(heading, "review", main, csrf)
    title = t("review.accept_title", count=len(batch), target=target)
    missing = sum(1 for r in group.rows if r not in batch and not r.current_path.exists())
    files = el(
        "ol",
        *(
            el(
                "li",
                filename(r.current_name),
                " ",
                el(
                    "span", t("review.from", folder=folder(r.original_path, config)), class_="where"
                ),
            )
            for r in batch
        ),
        class_="moves",
        aria_label=t("views.files"),
    )
    form = el(
        "form",
        csrf_field(csrf),
        el("input", type="hidden", name="g", value=key),
        el("input", type="hidden", name="ids", value=",".join(str(r.id) for r in batch)),
        el("input", type="hidden", name="pin", value=actions.group_pin(batch)),
        el("a", t("common.cancel"), href=f"/review#g-{key}", class_="button"),
        el(
            "button",
            t("review.accept_button", count=len(batch), target=target),
            type="submit",
            class_="primary",
        ),
        method="post",
        action="/review/accept",
        class_="confirm",
    )
    main = card(
        el("h1", title),
        el("p", t("review.accept_lead", count=len(batch), target=target), class_="lead"),
        message(t("review.accept_missing", count=missing)) if missing else None,
        message(t("review.accept_capped", count=len(batch)))
        if len(batch) + missing < len(group.rows)
        else None,
        files,
        form,
    )
    return HTTPStatus.OK, layout(title, "review", main, csrf)


def _read_group(config: Config, secret: str, key: str) -> Group | None:
    if not config.database.exists():
        return None
    with read_index(config) as store:
        return actions.find_group(store, secret, key)


# --- Undo ------------------------------------------------------------------------------


ORIGINS = ("review", "activity")
"""Where an undo is started from: the menu stays there, and the way back leads there."""


def _onward(origin: str = "activity") -> Markup:
    """Where to go from an Undo page: back where the undo started (the primary button,
    last: on every confirmation and result the main button is on the right), or the
    other page."""
    review = el(
        "a",
        t("common.back_to_review"),
        href="/review",
        class_="button primary" if origin == "review" else "button",
    )
    activity = el(
        "a",
        t("undo.to_activity"),
        href="/activity",
        class_="button primary" if origin != "review" else "button",
    )
    other, main = (activity, review) if origin == "review" else (review, activity)
    return el("p", other, main, class_="confirm")


def undo_page(
    config: Config,
    csrf: str,
    query: str,
    outcome: Outcome | None,
    *,
    gone: bool,
    origin: str = "activity",
) -> Page:
    """The confirmation (``?run=`` or ``?file=``), or what an undo did (``?n=``).
    ``origin``: the page it was started from (Review or Activity), which the menu keeps
    showing and the way back leads to; the confirmation's form carries it."""
    params = query_params(query, frozenset({"run", "file", "n"}))
    run = one_choice(params, "run")
    file = one_choice(params, "file")
    noted = one_choice(params, "n")
    if sum(v is not None for v in (run, file, noted)) != 1:
        raise BadRequest
    origin = origin if origin in ORIGINS else "activity"
    heading = t("undo.title")
    if noted is not None:
        if outcome is not None and outcome.origin in ORIGINS:
            origin = outcome.origin
        main = card(el("h1", heading), outcome_notice(outcome, gone), _onward(origin))
        return HTTPStatus.OK, layout(heading, origin, main, csrf)
    value = run or file or ""
    if not value.isdigit() or not value.isascii() or len(value) > actions.MAX_ID_DIGITS:
        raise BadRequest
    number = int(value)
    if not config.database.exists():
        main = card(el("h1", heading), no_run_yet("activity"))
        return HTTPStatus.OK, layout(heading, origin, main, csrf)
    try:
        with read_index(config) as store:
            if run is not None:
                plan = actions.plan_run(store, number, config)
                title, body = _run_plan(plan, config, csrf, origin)
            else:
                file_plan = actions.plan_file(store, number, config)
                title, body = _file_plan(file_plan, config, csrf, origin)
    except actions.Refused as exc:
        main = card(el("h1", heading), message(exc.outcome.text, error=True), _onward(origin))
        return HTTPStatus.OK, layout(heading, origin, main, csrf)
    except Unreadable as exc:
        main = card(el("h1", heading), message(unreadable(exc), error=True))
        return HTTPStatus.SERVICE_UNAVAILABLE, layout(heading, origin, main, csrf)
    return HTTPStatus.OK, layout(title, origin, card(el("h1", title), body), csrf)


TRIGGERS = ("schedule", "manual", "mcp", "watch", "reprocess")


def _which_run(plan: actions.RunPlan) -> Markup | None:
    """Who did it and when, as a sentence: ``You did this on 28 Nov 2026, 14:02.``"""
    run = plan.run
    if run is None:
        return None
    trigger = str(getattr(run.trigger, "value", run.trigger))
    if trigger not in TRIGGERS:
        return None
    return el("p", t(f"undo.by.{trigger}", when=local_moment(run.started_at)), class_="meta")


def _put_back(ops: list[OperationRow], config: Config, count: int) -> Msg:
    """The button, saying what happens: ``Put these 4 files back in review``."""
    where, name = actions.back_to([op.src_path for op in ops], config)
    if where == "review":
        return t("undo.put_back_review", count=count)
    if where == "folder":
        return t("undo.put_back_in", count=count, folder=(name or "").rstrip("/"))
    return t("undo.put_back_where", count=count)


def _back(
    op: OperationRow, config: Config, row: FileRow | None, name: str, why: str | None = None
) -> Markup:
    """One move as undo would treat it: where the file is now and where it goes back to,
    or that it is skipped and why."""
    if why is not None:
        return el("li", filename(name), " ", el("span", t("undo.skipped", why=why), class_="meta"))
    renamed = None
    if op.src_path.name != name:
        renamed = el("span", t("undo.old_name_back", name=filename(op.src_path.name)))
    now = folder(row.current_path if row is not None else op.dst_path, config)
    return el(
        "li",
        filename(name),
        " ",
        el(
            "span",
            t(
                "undo.now_and_back",
                now=el("bdi", now, dir="ltr"),
                back=el("bdi", folder(op.src_path, config), dir="ltr"),
            ),
            class_="where",
        ),
        renamed,
    )


def _form(field: str, value: int, pin: str, label: Msg, csrf: str, origin: str) -> Markup:
    return el(
        "form",
        csrf_field(csrf),
        el("input", type="hidden", name=field, value=value),
        el("input", type="hidden", name="pin", value=pin),
        el("input", type="hidden", name="from", value=origin),
        el("a", t("common.cancel"), href=f"/{origin}", class_="button"),
        el("button", label, type="submit", class_="primary"),
        method="post",
        action="/undo",
        class_="confirm",
    )


def _undo_title(plan: actions.RunPlan, config: Config) -> Msg:
    """The question the page asks, in the user's terms: ``Undo moving 4 files to Work?``
    when every move went to one folder, else ``Undo this run?``."""
    folders = {op.dst_path.parent for op in plan.ops}
    if len(folders) == 1 and plan.ops:
        where = folder(plan.ops[0].dst_path, config).rstrip("/")
        return t("undo.title_moving", count=len(plan.ops), folder=where)
    return t("undo.title_run")


def _run_plan(
    plan: actions.RunPlan, config: Config, csrf: str, origin: str = "activity"
) -> tuple[Msg, Markup]:
    """The question, then what goes back where, in the order the files were moved (the
    order of the list they came from), then the buttons; the run's time and number as a
    detail under the title."""
    listed = plan.ops[:MAX_UNDO_LISTED]
    moves = [
        _back(
            op,
            config,
            plan.rows.get(op.file_id),
            plan.rows[op.file_id].current_name,
            plan.blocked.get(op.id),
        )
        for op in listed
    ]
    if len(plan.ops) > MAX_UNDO_LISTED:
        moves.append(
            el("li", t("views.more", count=len(plan.ops) - MAX_UNDO_LISTED), class_="note")
        )
    count, can = len(plan.ops), plan.restorable
    which = _which_run(plan)
    title = _undo_title(plan, config)
    listing = el("ul", *moves, class_="moves", aria_label=t("undo.moves_label")) if moves else None
    if count and not can:
        return title, join(
            which, el("p", t("undo.run_none", count=count), class_="lead"), listing, _onward(origin)
        )
    if count:
        key = {
            (False, False): "undo.run_lead",
            (False, True): "undo.run_lead_changes",
            (True, False): "undo.run_lead_skipped",
            (True, True): "undo.run_lead_skipped_changes",
        }[can < count, bool(plan.changes)]
        skipped = t("undo.run_skipped", count=count - can)
        lead = t(key, count=can, skipped=skipped) if can < count else t(key, count=can)
    else:
        lead = t("undo.run_index_only")
    going = [op for op in plan.ops if op.id not in plan.blocked]
    label = _put_back(going, config, can) if going else t("undo.records_button")
    return title, join(
        which,
        el("p", lead, class_="lead"),
        listing,
        _inputs_note(plan.ops, config),
        _form("run", plan.run_id, plan.pin, label, csrf, origin),
    )


def _inputs_note(ops: list[OperationRow], config: Config) -> Markup | None:
    """A file put back in an input folder stays there: the next runs leave it alone."""
    if any(not op.src_path.is_relative_to(config.output_root) for op in ops):
        return message(t("undo.inputs_note"))
    return None


def _file_plan(
    plan: actions.FilePlan, config: Config, csrf: str, origin: str = "activity"
) -> tuple[Msg, Markup]:
    row = plan.row
    title = t("undo.title_file")
    if plan.blocked is not None:
        return title, join(
            el("p", t("undo.file_blocked"), class_="lead"),
            el("ul", _back(plan.op, config, row, row.current_name, plan.blocked), class_="moves"),
            _onward(origin),
        )
    return title, join(
        el("p", t("undo.file_lead"), class_="lead"),
        el("ul", _back(plan.op, config, row, row.current_name), class_="moves"),
        _inputs_note([plan.op], config),
        _form("file", row.id, plan.pin, _put_back([plan.op], config, 1), csrf, origin),
    )
