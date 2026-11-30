"""HTML built on the server, escaped by construction (#114).

Every value that reaches a page goes through ``el`` (or ``esc``), which
escapes it with ``html.escape``: text, attribute values, everything. Only
``Markup``, what ``el`` itself returns, is put in as is. Nothing here joins
untrusted text into HTML by hand: file names, descriptions, issuers and
search words come from the index, some of it written by the model, and are
data, never markup. ``layout`` fills the page frame in one pass, so a value
that happens to read ``{{csrf}}`` is never expanded.

Words come from the catalogue (``file_librarian.i18n``, #126) as ``Msg``: ``render``
turns one into HTML in the language of the request, escaping the translation's
text and every parameter alike, so neither a translation nor a value can add
markup; only the catalogue's own `backticks` become ``<code>``, and a backtick in
a value stays a backtick.
"""

from __future__ import annotations

import contextvars
import html
import json
import re
from collections.abc import Iterable, Mapping

from file_librarian import i18n
from file_librarian.i18n import Lang, Msg, t


class Markup(str):
    """HTML that is already safe: only ``el``, ``esc`` and ``join`` make it."""

    __slots__ = ()

    def plain_text(self) -> str:
        """The text a reader sees: tags dropped, entities read (for an attribute)."""
        return html.unescape(re.sub(r"<[^>]*>", "", self))


def esc(value: object) -> Markup:
    """``value`` as safe HTML text: escaped unless it already is ``Markup``; a message
    is rendered in the language in use (``render``)."""
    if isinstance(value, Markup):
        return value
    if isinstance(value, Msg):
        return render(value)
    return Markup(html.escape(str(value), quote=True))


def render(msg: Msg, lang: Lang | None = None) -> Markup:
    """A message as HTML in ``lang`` (by default the language in use): the
    translation's text escaped, its `backticks` as ``<code>`` (an unpaired one is
    text), each parameter escaped (another message rendered, ``Markup`` as is)."""
    lang = i18n.current() if lang is None else lang
    text = i18n.template(lang, msg.msg_id, msg.params)
    parts = text.split("`")
    if len(parts) % 2 == 0:
        parts = [text]
    out = []
    for i, part in enumerate(parts):
        filled = _fill(part, msg.params, lang)
        out.append(el("code", filled) if i % 2 else filled)
    return Markup("".join(out))


def _fill(text: str, params: Mapping[str, object], lang: Lang) -> Markup:
    pieces: list[str] = []
    at = 0
    for match in i18n.PLACEHOLDER.finditer(text):
        pieces.append(html.escape(text[at : match.start()], quote=True))
        value = params[match.group(1)]
        if isinstance(value, float):
            raise TypeError("format a number with i18n.formats first")
        pieces.append(render(value, lang) if isinstance(value, Msg) else esc(value))
        at = match.end()
    pieces.append(html.escape(text[at:], quote=True))
    return Markup("".join(pieces))


def attr_text(value: object) -> str:
    """An attribute's value as text: a message in the language in use."""
    if isinstance(value, Msg):  # the catalogue's `backticks` mark code: no code here
        return value.text().replace("`", "")
    if isinstance(value, Markup):
        return value.plain_text()
    return str(value)


def join(*parts: object) -> Markup:
    """The parts one after another, each escaped unless it is ``Markup``."""
    return Markup("".join(_children(parts)))


def _children(items: Iterable[object]) -> Iterable[str]:
    for item in items:
        if item is None or item is False:
            continue
        if isinstance(item, str):  # Markup and Msg are a str too
            yield esc(item)
        elif isinstance(item, Iterable):
            yield from _children(item)
        else:
            yield esc(item)


_NAME = re.compile(r"[a-z][a-z0-9-]*")
VOID = frozenset({"input", "img", "meta", "link", "br", "wbr"})


def el(tag: str, *children: object, **attrs: object) -> Markup:
    """``<tag attrs>children</tag>``. ``class_`` is ``class``, ``aria_label`` is
    ``aria-label``; ``True`` is a bare attribute, ``None`` and ``False`` leave it out.
    Tag and attribute names are code, never data: anything else is refused."""
    if not _NAME.fullmatch(tag):
        raise ValueError(f"bad tag {tag!r}")
    parts = [tag]
    for raw, value in attrs.items():
        name = raw.rstrip("_").replace("_", "-")
        if not _NAME.fullmatch(name):
            raise ValueError(f"bad attribute {raw!r}")
        if value is None or value is False:
            continue
        parts.append(name if value is True else f'{name}="{esc(attr_text(value))}"')
    opening = f"<{' '.join(parts)}>"
    if tag in VOID:
        if children:
            raise ValueError(f"<{tag}> takes no children")
        return Markup(opening)
    return Markup(f"{opening}{join(*children)}</{tag}>")


NAV = (
    ("status", t("nav.status")),
    ("review", t("nav.review")),
    ("search", t("nav.search")),
    ("activity", t("nav.activity")),
    ("settings", t("nav.settings")),
)


def nav(current: str, class_: str = "pages") -> Markup:
    items = [
        # data-text: the label again, for a hidden bold copy that reserves its width
        # (app.css): the page in view turns bold without moving its neighbours.
        el(
            "a",
            label,
            href=f"/{name}",
            aria_current="page" if name == current else None,
            data_text=label,
        )
        for name, label in NAV
    ]
    return el("nav", *items, class_=class_, aria_label=t("nav.label"))


def menu(current: str, csrf: str | None) -> Markup:
    """The same menu folded into a disclosure, for a phone (``app.css`` shows one of the
    two by the screen's width), with End session in it: one row of header, no script.
    Its button names the page in view."""
    here = dict(NAV).get(current)
    return el(
        "details",
        el(
            "summary",
            el("span", t("nav.menu"), " ", class_="sr-only") if here is not None else None,
            here if here is not None else t("nav.menu"),
        ),
        el(
            "div",
            nav(current, "pages-menu"),
            el("p", t("frame.local"), class_="local", title=t("frame.local_title"))
            if csrf is not None
            else None,
            end_form(csrf),
            class_="menu-panel",
        ),
        class_="menu",
    )


def end_form(csrf: str | None) -> Markup | None:
    """End session, for a page that has the session."""
    if csrf is None:
        return None
    return el(
        "form",
        csrf_field(csrf),
        el("button", t("frame.end_session"), type="submit", class_="bar-button"),
        class_="end",
        method="post",
        action="/session/end",
    )


def header(current: str, csrf: str | None) -> Markup:
    """The bar at the top of every page with the session: the name, the menu (in full on a
    wide screen, folded on a phone), "Local only", End session. Without the session
    (``csrf`` ``None``): the name and the menu only, at the same height."""
    return el(
        "header",
        el(
            "a",
            el("img", src="/static/icon.png", alt="", width="28", height="28"),
            el("span", "file-librarian"),
            class_="brand",
            href="/status",
        ),
        nav(current),
        el("a", t("frame.demo"), class_="demo", href="/settings", title=t("frame.demo_title"))
        if DEMO.get()
        else None,
        el("span", t("frame.local"), class_="local", title=t("frame.local_title")),
        end_form(csrf),
        menu(current, csrf),
        class_="top",
    )


DEMO: contextvars.ContextVar[bool] = contextvars.ContextVar("demo", default=False)
"""The running configuration uses the demo provider: every page's bar says so, with a
link to the Settings page that changes it (``server`` sets it per request)."""

_SLOT = re.compile(r"\{\{(title|header|main|lang|skip|script)\}\}")
LAYOUT = """<!doctype html>
<html lang="{{lang}}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{title}} · file-librarian</title>
<link rel="icon" href="/static/icon.png">
<link rel="stylesheet" href="/static/app.css">
{{script}}</head>
<body>
<a class="skip" href="#main">{{skip}}</a>
{{header}}
<main id="main" tabindex="-1">
{{main}}
</main>
</body>
</html>
"""


_MAIN_OPEN = '<main id="main" tabindex="-1">\n'
_MAIN_CLOSE = "\n</main>"


def _main_of(page: bytes) -> str:
    """The ``<main>`` content of a page ``layout`` built (the server's own HTML)."""
    text = page.decode("utf-8")
    start = text.index(_MAIN_OPEN) + len(_MAIN_OPEN)
    return text[start : text.rindex(_MAIN_CLOSE)]


def over(confirmation: bytes, behind: bytes | None) -> bytes:
    """A confirmation page drawn over the page it came from: that page's content, dimmed
    and inert underneath, and the confirmation's card over it as a modal dialog.

    What is underneath is a picture of the page, not a page to act on: it is wrapped in
    an element with ``inert`` (no focus, no click, no text selection, out of the
    accessibility tree) and ``aria-hidden``, and the caller renders it with an empty CSRF
    token, so even a browser without ``inert`` could only post forms the server refuses
    (403). The dialog takes the focus (``autofocus`` on it); its Cancel is a plain link
    back. ``behind`` ``None``, or a page with nothing to confirm (no form: the thing is
    gone, or the library is empty): the confirmation alone, as before."""
    if behind is None:
        return confirmation
    text = confirmation.decode("utf-8")
    start = text.index(_MAIN_OPEN) + len(_MAIN_OPEN)
    end = text.rindex(_MAIN_CLOSE)
    if '<form method="post"' not in text[start:end]:
        return confirmation
    card = text[start:end].replace("<h1>", '<h1 id="dialog-title">', 1)
    composed = join(
        el("div", Markup(_main_of(behind)), class_="behind", inert=True, aria_hidden="true"),
        el(
            "div",
            el(
                "div",
                Markup(card),
                class_="dialog",
                role="dialog",
                aria_modal="true",
                aria_labelledby="dialog-title",
                tabindex="-1",
                autofocus=True,
            ),
            class_="layer",
        ),
    )
    return (text[:start] + composed + text[end:]).encode("utf-8")


SCRIPTS = frozenset({"settings.js"})
"""The scripts a page built here may load, each a packaged file (``ui/static``): only
the Settings page's (``status.js`` and ``opening.js`` belong to packaged pages)."""


def layout(
    title: str, current: str, main: Markup, csrf: str | None, *, script: str | None = None
) -> bytes:
    """A whole page: the frame, the navigation and ``main``; one pass, no re-expansion.
    ``csrf`` ``None``: a page for a browser without the session (no End session).
    In the language in use: ``<html lang>`` says which. ``script``: one of ``SCRIPTS``,
    loaded with ``defer`` (the page works without it)."""
    if script is not None and script not in SCRIPTS:
        raise ValueError(f"no script {script!r}")
    slots = {
        "script": el("script", src=f"/static/{script}", defer=True) + "\n" if script else "",
        "title": esc(attr_text(title)),
        "header": header(current, csrf),
        "main": esc(main),
        "lang": esc(i18n.current()),
        "skip": render(t("frame.skip")),
    }
    return _SLOT.sub(lambda m: slots[m.group(1)], LAYOUT).encode("utf-8")


PARTS = ("organize", "organize_action", "refresh")
"""Slots of a packaged page the server fills with markup it built (``el``): the Status
page's Organize now (``ui/organize.py``)."""
_PAGE_SLOT = re.compile(
    r"\{\{(?:t:([a-z0-9_.]+)|(lang|csrf|messages|header|" + "|".join(PARTS) + r"))\}\}"
)


def page(
    template: str,
    csrf: str | None = None,
    messages: Mapping[str, object] | None = None,
    *,
    current: str = "",
    parts: Mapping[str, Markup] | None = None,
) -> str:
    """A packaged page (``ui/pages/``) in the language in use, filled in one pass:
    ``{{t:<id>}}`` is that message rendered, ``{{lang}}`` the language, ``{{csrf}}``
    the session's token, ``{{messages}}`` what ``status.js`` reads (JSON, escaped
    for an attribute), ``{{header}}`` the bar every page has (``current``: its page),
    and each of ``PARTS`` what ``parts`` gives (``Markup`` only; empty otherwise)."""
    slots: dict[str, str] = {
        "lang": esc(i18n.current()),
        "csrf": esc(csrf or ""),
        "messages": esc(json.dumps(messages or {}, ensure_ascii=False, separators=(",", ":"))),
        "header": header(current, csrf),
    }
    for name in PARTS:
        given = (parts or {}).get(name)
        if given is not None and not isinstance(given, Markup):
            raise TypeError(f"{name}: markup built by el() only")
        slots[name] = given or ""

    def fill(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            return render(t(match.group(1)))
        return slots[match.group(2)]

    return _PAGE_SLOT.sub(fill, template)


def csrf_field(csrf: str) -> Markup:
    return el("input", type="hidden", name="csrf", value=csrf)


def prose(text: str) -> Markup:
    """Text where `backticks` mark a command: those parts become ``<code>``. A message
    is rendered (``render``): only its translation's backticks count."""
    if isinstance(text, Msg):
        return render(text)
    parts = text.split("`")
    if len(parts) % 2 == 0:  # an unpaired backtick: plain text
        return esc(text)
    return join(*(el("code", part) if i % 2 else part for i, part in enumerate(parts)))


# --- the pieces every page is built of (``app.css`` styles each one) --------------------


def first_clause(text: Markup, marks: str = ",:;.") -> Markup:
    """``text`` with its first clause in bold (up to the first of ``marks`` followed by a
    space or the end, outside any element or entity): what a result says first is what
    happened. ``marks="."``: its first sentence. Text without such a break is bold as a
    whole."""
    depth, i = 0, 0
    while i < len(text):
        char = text[i]
        if char == "<":
            close = text.find(">", i)
            tag = text[i + 1 : close]
            name = re.match(r"/?([a-z]+)", tag)
            if tag.startswith("/"):
                depth -= 1
            elif name is not None and name.group(1) not in VOID:
                depth += 1
            i = close + 1
            continue
        if char == "&":
            i = text.find(";", i) + 1
            continue
        if depth == 0 and char in marks and (i + 1 == len(text) or text[i + 1] == " "):
            end = i + 1 if char == "." else i
            return Markup(f"<strong>{text[:end]}</strong>{text[end:]}")
        i += 1
    return Markup(f"<strong>{text}</strong>")


BANNERS = ("success", "error", "note")


def banner(
    text: Markup,
    *,
    error: bool = False,
    actions: Markup | None = None,
    kind: str | None = None,
    more: Markup | None = None,
) -> Markup:
    """The one message component of every page, in three variants: ``success`` (green,
    a check mark: what an action did), ``error`` (red, an exclamation mark: refused or
    failed), ``note`` (neutral, an "i": something to know). What happened is in bold
    (the first clause of a result, the first sentence of anything else). One structure
    for all: the icon, that title, ``more`` (an optional sub-line: a note, a folded list
    of the files), then its buttons (Undo) in a row of their own under them."""
    kind = kind or ("error" if error else "success")
    if kind not in BANNERS:
        raise ValueError(f"no banner {kind!r}")
    return el(
        "div",
        el(
            "div",
            el("p", first_clause(text, ",:;." if kind == "success" else "."), class_="banner-text"),
            el("div", more, class_="banner-more") if more else None,
            el("div", actions, class_="acts") if actions else None,
            class_="banner-body",
        ),
        class_=f"banner {kind}",
        role="status",
    )


def terminal(text: object) -> Markup:
    """A command for Terminal, out of the prose: a short line marked "In Terminal"."""
    return el(
        "p",
        el("span", t("frame.in_terminal"), class_="terminal-label"),
        esc(text),
        class_="terminal",
    )


def terminals(*lines: object) -> Markup:
    """A section's commands, once, at its end: one folded "From Terminal" list of two
    columns, each command and what it does (a line of the catalogue whose first
    `backticks` are the command; the rest says what it does)."""
    rows: list[Markup] = []
    for line in lines:
        text = line.text() if isinstance(line, Msg) else str(line)
        parts = text.split("`", 2)
        if len(parts) == 3 and not parts[0].strip():
            command, rest = parts[1], parts[2].strip()
        else:
            command, rest = "", text
        words = rest[:1].upper() + rest[1:]
        code = el("code", command) if command else None
        rows.append(join(el("dt", code), el("dd", prose(words))))
    return el(
        "details",
        el("summary", t("frame.from_terminal")),
        el("dl", *rows, class_="commands"),
        class_="fold terminals",
    )


def empty_state(line: Msg, command: Msg | None = None, *, title: Msg | None = None) -> Markup:
    """The one empty state of every page: the mark, its own heading, what this page
    will show once there is something (``line``, its own), the command to run, and a
    link to the schedule setting. As wide as the page's column; the Status page's
    (``pages/status.html``) is the same markup."""
    return el(
        "section",
        el("img", src="/static/icon.png", alt="", width="48", height="48"),
        el(
            "div",
            el("h2", title or t("empty.title.status")),
            el("p", line, class_="empty-line"),
            el("p", t("empty.run")),
            el("pre", el("code", command), class_="cmd") if command else None,
            el("p", el("a", t("empty.schedule"), href="/settings#s-schedule")),
            class_="empty-body",
        ),
        class_="empty",
    )


def no_run_yet(page: str) -> Markup:
    """The empty state of a library no run has filled yet, with ``page``'s own line."""
    return empty_state(t(f"empty.line.{page}"), t("empty.command"), title=t(f"empty.title.{page}"))


def segmented(links: Iterable[tuple[object, str, bool]], label: object) -> Markup:
    """A choice of ranges as links, the chosen one filled (and marked for assistive
    technology)."""
    return el(
        "nav",
        *(
            el("a", text, href=href, aria_current="true" if chosen else None)
            for text, href, chosen in links
        ),
        class_="segmented",
        aria_label=label,
    )
