"""What a Settings form held that the file does not (#117, the review of #158).

A refused Save comes back with every field as it was typed, and those values are
the form's defaults: to a browser (and to ``settings.js``) nothing would look
unsaved, so leaving would lose the work without a word. And a Save refused because
the file changed since (another tab, an edit by hand) must not put its values back
over the new file (the next Save would undo that edit unseen), yet must not lose
them silently either.

Both need the same answer: which of the typed values differ from what the page shows
for the file as it is, in the page's words. This module reads the page's own form,
rendered for the file (``Controls``: each control's name, value, section and words,
from the markup the server just built, never from the browser), and compares the
typed values with it (``differences``). Nothing here is shown as HTML: the words are
text, put on the page by ``markup.el`` like any other.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser

from file_librarian.i18n import Msg, t

IGNORED = frozenset({"csrf", "pin", "schedule"})
"""Not values a person types: the token, the file's pin, launchd's state as shown."""


@dataclass(slots=True)
class Control:
    """One control of the page's form, as rendered for the file."""

    name: str
    kind: str  # text, time, hidden, radio, checkbox, select
    value: str
    on: bool  # a radio or checkbox ticked, an option selected
    section: str
    label: str  # the words beside it: a field's label, a box's or radio's text
    group: str  # the legend of its fieldset, if any
    options: list[tuple[str, str, bool]] = field(default_factory=list)  # select


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.controls: list[Control] = []
        self.section = ""
        self.legend: list[str] = []
        self.in_legend = False
        self.label: list[Control] | None = None
        self.label_text: list[str] = []
        self.span_depth = 0
        self.text_span = False
        self.select: Control | None = None
        self.option: tuple[str, bool] | None = None
        self.option_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "section" and a.get("id", "").startswith("s-"):
            self.section = a["id"][2:]
        elif tag == "fieldset":
            self.legend.append("")
        elif tag == "legend":
            self.in_legend = True
        elif tag == "label":
            self.label, self.label_text = [], []
        elif tag == "span" and self.label is not None:
            self.span_depth += 1
            # The label's words: its first plain span (not a help line).
            if self.span_depth == 1 and not self.label_text and "help" not in a.get("class", ""):
                self.text_span = True
        elif tag == "input" and a.get("name"):
            kind = a.get("type", "text")
            control = Control(
                a["name"], kind, a.get("value", ""), "checked" in a, self.section, "",
                self.legend[-1] if self.legend else "",
            )  # fmt: skip
            self.controls.append(control)
            if self.label is not None:
                self.label.append(control)
        elif tag == "select" and a.get("name"):
            self.select = Control(
                a["name"], "select", "", False, self.section, "",
                self.legend[-1] if self.legend else "",
            )  # fmt: skip
            self.controls.append(self.select)
            if self.label is not None:
                self.label.append(self.select)
        elif tag == "option" and self.select is not None:
            self.option, self.option_text = (a.get("value", ""), "selected" in a), []

    def handle_endtag(self, tag: str) -> None:
        if tag == "fieldset" and self.legend:
            self.legend.pop()
        elif tag == "legend":
            self.in_legend = False
        elif tag == "span" and self.label is not None:
            self.span_depth -= 1
            self.text_span = False
        elif tag == "label" and self.label is not None:
            words = "".join(self.label_text).strip()
            for control in self.label:
                control.label = words
            self.label = None
        elif tag == "option" and self.select is not None and self.option is not None:
            value, chosen = self.option
            self.select.options.append((value, "".join(self.option_text).strip(), chosen))
            self.option = None
        elif tag == "select":
            self.select = None

    def handle_data(self, data: str) -> None:
        if self.in_legend and self.legend:
            self.legend[-1] += data
        if self.text_span:
            self.label_text.append(data)
        if self.option is not None:
            self.option_text.append(data)


class Controls:
    """The page's form for the file as it is (``markup``: the server's own HTML)."""

    def __init__(self, markup: str) -> None:
        reader = _Reader()
        reader.feed(markup)
        reader.close()
        self.all = reader.controls
        self.by_name: dict[str, list[Control]] = {}
        for control in self.all:
            self.by_name.setdefault(control.name, []).append(control)

    def sent(self) -> dict[str, list[str]]:
        """What the form sends untouched: the file's values."""
        out: dict[str, list[str]] = {}
        for control in self.all:
            if control.kind in ("radio", "checkbox"):
                if control.on:
                    out.setdefault(control.name, []).append(control.value)
            elif control.kind == "select":
                chosen = [v for v, _, on in control.options if on] or [
                    v for v, _, _ in control.options[:1]
                ]
                out.setdefault(control.name, []).extend(chosen)
            else:
                out.setdefault(control.name, []).append(control.value)
        return out

    def section_of(self, name: str) -> str:
        found = self.by_name.get(name)
        if found:
            return found[0].section
        return "categories" if name.startswith(("cat.", "new.")) else ""

    def field_words(self, name: str) -> str:
        """The words of the field ``name`` itself (a category's field: without which)."""
        found = self.by_name.get(name, [])
        first = found[0] if found else None
        if first is None:
            return ""
        words = first.group if first.kind == "radio" or len(found) > 1 else first.label
        return words or first.label or first.group

    def label_of(self, name: str) -> str:
        words = self.field_words(name)
        if name.startswith("cat."):  # which category: its name as the page showed it
            index = name.split(".")[1]
            named = self.by_name.get(f"cat.{index}.category")
            if named:
                return f"{named[0].value}: {words}"
        return words

    def words(self, name: str, values: list[str]) -> Msg | str:
        """``values`` of ``name`` in the page's words: a radio's or option's text, a box on
        or off, text as typed."""
        found = self.by_name.get(name, [])
        if found and found[0].kind == "checkbox" and len(found) == 1:
            return t("settings.value.on") if values else t("settings.value.off")
        shown: list[str] = []
        for value in values:
            text = value
            for control in found:
                if control.kind in ("radio", "checkbox") and control.value == value:
                    text = control.label or value
                elif control.kind == "select":
                    text = next((w for v, w, _ in control.options if v == value), text)
            shown.append(text)
        if not shown:
            return t("settings.value.none")
        if found and found[0].kind in ("text", "time", "number"):
            return "“" + shown[0] + "”"
        return ", ".join(shown)


@dataclass(frozen=True, slots=True)
class Difference:
    section: str
    label: str
    value: Msg | str
    """What the typed page had, in the page's words."""
    now: Msg | str | None = None
    """What the file has now, in the page's words (``None``: nothing to compare with)."""


def differences(controls: Controls, typed: Iterable[tuple[str, str]]) -> list[Difference]:
    """Each field whose typed value differs from the file's, in the page's order.

    A category's fields are matched by the category's name as the typed page showed it
    (``cat.<i>.category``), never by their place: the file may list its categories in
    another order now, or without one of them. One no longer in the file is said so,
    with what was typed for it."""
    raw: dict[str, list[str]] = {}
    for name, value in typed:
        raw.setdefault(name, []).append(value)
    sent = controls.sent()
    # The schedule as the typed page showed it is not the person's change when launchd
    # has changed since (that Save was refused as stale): its fields are not compared.
    stale_schedule = raw.get("schedule") != sent.get("schedule")
    in_file = {
        sent.get(c.name, [""])[0]: c.name.split(".")[1]
        for c in controls.all
        if c.name.startswith("cat.") and c.name.endswith(".category")
    }
    given: dict[str, list[str]] = {}
    matched: set[str] = set()
    gone: list[Difference] = []
    for name, values in raw.items():
        head, _, rest = name.partition(".")
        index, _, part = rest.partition(".")
        if head != "cat" or not part:
            given[name] = values
            continue
        category = (raw.get(f"cat.{index}.category") or [""])[0]
        there = in_file.get(category)
        if there is not None:
            given[f"cat.{there}.{part}"] = values
            matched.add(there)
        elif part == "category" or (part in ("name", "hint") and values[0] not in ("", category)):
            # Said once for the category, then each text typed for it that is not its name.
            label = t("settings.category.gone", name=category).text()
            if part != "category":
                label = f"{label}: {controls.field_words(f'cat.0.{part}') or part}"
            value = "" if part == "category" else "“" + values[0] + "”"
            gone.append(Difference("categories", label, value))
    # The file's fields only: a field of a category the file no longer has has no words
    # on this page (and a name is never shown as the form's code).
    names = [c.name for c in controls.all]
    out: list[Difference] = []
    for name in dict.fromkeys(names):
        if name in IGNORED or name.endswith((".category", ".hint_field")):
            continue
        if name.startswith("cat.") and name.split(".")[1] not in matched:
            continue  # a category the typed page did not have (added since)
        if stale_schedule and name in ("mode", "time", "takeover"):
            continue
        # An empty field is not sent back (the form is read without blank values): empty
        # is the same as absent, on both sides.
        mine = [v for v in given.get(name, []) if v]
        file = [v for v in sent.get(name, []) if v]
        if sorted(mine) == sorted(file):
            continue
        out.append(
            Difference(
                controls.section_of(name),
                controls.label_of(name),
                controls.words(name, mine),
                controls.words(name, file),
            )
        )
    return out + gone
