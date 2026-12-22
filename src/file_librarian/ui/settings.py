"""The Settings page (#117): the essentials, changed from the interface.

What a person who does not open Terminal needs: when flib organizes (the
launchd schedule, as ``flib schedule``), who classifies (a fixed choice among
the providers this configuration can use without a new address), what is sent
or read (vision, text recognition, search by meaning), the input folders
(Downloads and the Desktop, from a fixed list), duplicates, categories (with
hints, layouts and names), the cost caps, the summary notification and the language.
Everything else stays in the file; the page says where it is and how to
check it.

How a change is made:

- ``GET /settings`` only reads: the file, the index (read-only) and launchd's
  state. Each section is a form that carries a *pin*, a digest of the file's
  bytes as the page read them.
- The form posts through the server's route table (cookie, exact origin,
  CSRF) and is answered with a redirect back to the page (``?n=<id>``), so
  reload, Back and Forward never change anything again. What happened, or why
  nothing did, is shown inside the section that was sent, where the browser
  lands, with what was typed kept on a refusal.
- Under the instance lock (a run in progress: said, and nothing done) the
  file is read again; if its pin changed (edited by hand, another tab,
  ``flib``), nothing is written and the page shows it as it is now.
- The change is made to the text (``config_edit``: only the keys asked for,
  comments and order kept), and the new text is validated by the same parser
  the command line uses (``config.parse_config``) **before** anything is
  written; a value it refuses is reported with its field and why. Then a
  timestamped backup of the old file, and an atomic write (mode 0600).
  "Restore the previous settings" puts the latest backup back, after a
  confirmation page.
- A field the user did not change is left alone: a value is compared with
  what the page showed after the same clean-up a browser and this module give
  it (line breaks, spaces, Unicode form), and a hint a text field cannot hold
  is shown, not offered for editing.
- No value from the page is used as a path, an address or a command: folders
  come from a fixed list, checked again on the server (they exist, are
  folders and the user's own, are not hidden, a system folder, the home
  folder itself or the library); providers come from what the file already
  allows; categories are checked by the configuration's own rules. A command
  the page suggests is quoted for the shell and names this configuration
  file when it is not the default one.
- No secret is ever on a page: an API key is "set" or "not set" with where it
  is found (the Keychain is asked whether there is one, never for it), and
  web addresses show their host only.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import re
import shlex
import stat
import subprocess
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.parsers.expat import ExpatError

from file_librarian import (
    config_edit,
    credentials,
    i18n,
    locality,
    menubar,
    notifier,
    scheduler,
)
from file_librarian.config import (
    BY_TYPE,
    FIXED_RULES,
    NO_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_CLOUD_HOST,
    Category,
    Config,
    ConfigError,
    InputConfig,
    ProviderConfig,
    ScheduleConfig,
    default_config_path,
    is_cloud_model,
    is_loopback_url,
    is_package_name,
    is_within,
    package_names,
    parse_config,
    plain_folder_name,
    same_place,
    stays_on_this_mac,
)
from file_librarian.config_edit import Append, Delete, Edit, EditError, Set
from file_librarian.fsops import changeable_above
from file_librarian.i18n import Msg, formats, t
from file_librarian.locales import LOCALES
from file_librarian.lock import AlreadyRunningError, instance_lock
from file_librarian.onboarding import (
    DEFAULT_MODELS,
    DESKTOP_MIN_AGE_DAYS,
    DESKTOP_ONLY,
    LOCAL_MODEL,
    display_path,
)
from file_librarian.providers import by_type
from file_librarian.scanner import input_folder_risk
from file_librarian.setup_hints import example_config
from file_librarian.ui import typed
from file_librarian.ui.actions import BUSY, Item, Malformed, Outcome, Refused, a_pin, one, stop
from file_librarian.ui.markup import (
    Markup,
    banner,
    csrf_field,
    el,
    join,
    layout,
    render,
    terminals,
)
from file_librarian.ui.views import (
    BadRequest,
    Page,
    Unreadable,
    query_params,
    read_index,
    sentence,
    shown,
)

log = logging.getLogger(__name__)

MAX_HINT = 300
"""Characters a category's hint may have (it goes to the model with every file)."""
MAX_NAME = 64
MAX_AMOUNT = 1000.0
"""The highest cost cap the page takes, in US$; more goes in the file."""
LONG_RULES = 160
"""An input folder's rules longer than this (in words) fold under a ``<details>``."""
LAYOUTS: tuple[tuple[str, str | None, str], ...] = (
    ("none", None, t("settings.layout.none")),
    ("year", "{year}", t("settings.layout.year")),
    ("year-month", "{year}/{month}", t("settings.layout.year_month")),
    ("issuer", "{issuer}", t("settings.layout.issuer")),
    ("issuer-year", "{issuer}/{year}", t("settings.layout.issuer_year")),
)
"""The sub-folder layouts the page offers (``config._layout`` checks any other)."""
SCHEDULE_MODES = ("off", "daily", "watch", "both")
SECTION_TITLES = tuple(
    (key, t(f"settings.section.{key}"))
    for key in (
        "schedule",
        "provider",
        "reading",
        "inputs",
        "categories",
        "costs",
        "notifications",
        "language",
        "file",
    )
)

STALE = t("settings.stale")
NO_PATH = t("settings.no_path")
GONE = t("settings.gone")
NOTHING = t("settings.nothing")
OTHER_DATABASE = t("settings.other_database")

LABELS = {
    key: t(f"settings.label.{key}")
    for key in (
        "language",
        "inputs",
        "output_root",
        "review_folder",
        "duplicates_folder",
        "duplicates",
        "provider.name",
        "provider.model",
        "vision.enabled",
        "ocr.enabled",
        "ocr.languages",
        "search.semantic.enabled",
        "naming.keep_original",
        "limits.max_cost_usd_per_run",
        "limits.max_cost_usd_per_day",
        "summary.notify",
        "schedule.mode",
        "schedule.time",
        "categories",
    )
}
FIELDS = {
    key: t(f"settings.field.{key}")
    for key in ("categories.name", "categories.hint", "categories.layout", "inputs.path")
}
"""Fields the parser names with a list index (``categories.5.name``)."""


# --- text: what the page wrote, and what the user did ----------------------------------

_TICK = "\x1f"
"""A backtick in the user's own text, kept apart from the page's: only the page's
`backticks` make a command (``<code>``). Never in a value: control characters are
refused in names and hints, and YAML has none."""


def lit(value: object) -> str:
    """The user's text (a name, a hint, a path) for a message: as text, never a command."""
    return shown(str(value)).replace("`", _TICK)


def prose(text: str) -> Markup:
    """Text where the page's `backticks` mark a command; the user's are text. A message
    is rendered: only its translation's backticks count, never a parameter's."""
    if isinstance(text, Msg):
        return render(text)
    parts = text.split("`")
    if len(parts) % 2 == 0:
        parts = [text.replace("`", _TICK)]
    return join(
        *(
            el("code", part.replace(_TICK, "`")) if i % 2 else part.replace(_TICK, "`")
            for i, part in enumerate(parts)
        )
    )


def message(text: str, *, error: bool = False) -> Markup:
    """A note or a refusal, in the banner every page shares."""
    body = prose(text) if isinstance(text, Msg) else prose(sentence(text))
    return banner(body, kind="error" if error else "note")


def command(config_path: Path | None, *args: str) -> Msg:
    """A ``flib`` command line the user can paste: every word quoted for the shell, and
    ``-c <file>`` when this is not the default configuration file. A message that renders
    as one ``<code>``, whatever the words hold (a name with a backtick stays text)."""
    words = ["flib", args[0]]
    if config_path is not None and config_path != default_config_path():
        words += ["-c", str(config_path)]
    words += args[1:]
    return t("settings.command", text=shown(" ".join(shlex.quote(w) for w in words)))


def listed(parts: list[Msg | str], msg_id: str = "settings.list.semicolon") -> Msg | str:
    """Parts one after another (``a; b; c``), as a message that renders in any language."""
    result = parts[-1]
    for part in reversed(parts[:-1]):
        result = t(msg_id, first=part, rest=result)
    return result


def _value(value: object) -> Msg | str:
    """A value for a message: a message as it is, anything else as text (``shown``)."""
    return value if isinstance(value, Msg) else shown(str(value))


def _exc_text(exc: BaseException) -> Msg | str:
    """An exception's words: a message when it carries one."""
    first = exc.args[0] if exc.args else None
    return first if isinstance(first, Msg) else str(exc)


def browser_text(value: str) -> str:
    """``value`` as it comes back from a one-line text field: a browser drops its line
    breaks, and ``field`` trims the ends and takes the composed Unicode form."""
    return unicodedata.normalize("NFC", value.replace("\r", "").replace("\n", "").strip())


def editable_hint(hint: str | None) -> bool:
    """A hint a text field can show and send back unchanged."""
    if hint is None:
        return True
    return len(hint) <= MAX_HINT and not any(unicodedata.category(c) in ("Cc", "Cf") for c in hint)


# --- the file --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Snapshot:
    """The configuration file as read now."""

    path: Path
    data: bytes
    text: str
    raw: dict[str, Any] | None
    config: Config | None
    problem: str | None
    """Why the file cannot be changed from here, for the page (no secret)."""

    @property
    def pin(self) -> str:
        return config_edit.pin(self.data)


def read(path: Path) -> Snapshot:
    """The file at ``path`` and what the configuration's parser makes of it."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return Snapshot(path, b"", "", None, None, t("settings.file.missing"))
    except OSError:
        return Snapshot(path, b"", "", None, None, t("settings.file.unreadable"))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return Snapshot(path, data, "", None, None, t("settings.file.not_utf8"))
    try:
        raw = config_edit.load(text)
    except EditError as exc:  # YAML's own words, as the command line shows them
        return Snapshot(path, data, text, None, None, sentence_of(str(exc)))
    try:
        config = parse_config(raw)
    except ConfigError as exc:
        return Snapshot(path, data, text, raw, None, invalid(exc))
    return Snapshot(path, data, text, raw, config, None)


def sentence_of(text: str) -> str:
    return stop(text[:1].upper() + text[1:])


def invalid(exc: ConfigError) -> Msg | str:
    """The parser's refusal: each field and why, in one paragraph (as text). The field's
    name is the page's (translated); why is the parser's, in the page's language when the
    catalogue words it (``i18n.core.refusal``, #141), else pydantic's English."""
    if exc.problems:
        found = [(where, str(why)) for where, why in exc.problems]
    else:
        lines = str(exc).splitlines()[1:] or [str(exc)]
        found = [line.strip().partition(": ")[::2] for line in lines]
    parts: list[Msg | str] = []
    for where, said in found:
        why = shown(said.removeprefix("Value error, "))
        if where == "(root)":
            parts.append(why)
            continue
        label = LABELS.get(where) or FIELDS.get(re.sub(r"\.\d+(?=\.|$)", "", where))
        where = shown(where)
        if label:
            parts.append(
                t("settings.invalid.labelled", label=label, where=where, why=why)
                if why
                else t("settings.invalid.labelled_only", label=label, where=where)
            )
        else:
            parts.append(t("settings.invalid.where", where=where, why=why) if why else where)
    return listed(parts)


@contextmanager
def locked(config: Config) -> Iterator[None]:
    """The instance lock, as ``flib run`` takes it: a run in progress is said."""
    try:
        with instance_lock(config.database):
            yield
    except AlreadyRunningError as exc:
        raise Refused(BUSY) from exc


def _current(path: Path, pin: str) -> tuple[Snapshot, dict[str, Any], Config]:
    """The file again, under the lock: refused unless it is as the page showed it."""
    snap = read(path)
    if snap.pin != pin:
        raise Refused(STALE)
    if snap.config is None or snap.raw is None:
        raise Refused(t("settings.file.cannot_change", problem=_value(snap.problem)))
    return snap, snap.raw, snap.config


@dataclass(frozen=True, slots=True)
class Saved:
    config: Config
    changes: tuple[Item, ...]


def write_file(path: Path, old: bytes, text: str) -> None:
    try:
        config_edit.write(path, old, text)
    except config_edit.Changed as exc:
        raise Refused(STALE) from exc
    except EditError as exc:
        raise Refused(t("settings.file.not_saved", error=shown(str(exc)))) from exc
    except OSError as exc:
        raise Refused(t("settings.file.write_failed")) from exc


SECTION_OF = {
    "schedule": "schedule",
    "provider": "provider",
    "vision": "reading",
    "ocr": "reading",
    "search": "reading",
    "inputs": "inputs",
    "duplicates": "inputs",
    "categories": "categories",
    "naming": "categories",
    "limits": "costs",
    "summary": "notifications",
    "language": "language",
}
"""The section of the page a key of the file is set in: where its refusal is said."""


class Unsaved(Refused):
    """The file with the changes would be refused (its text could not be edited
    exactly, the parser refuses a value, it names another database): nothing is
    written. ``sections``: where the page says it."""

    def __init__(self, text: str, sections: tuple[str, ...] = ("file",)) -> None:
        super().__init__(text)
        self.sections = sections


@dataclass(frozen=True, slots=True)
class Prepared:
    """The file's new text and what it holds, checked, not yet written."""

    text: str
    raw: dict[str, Any]
    config: Config


def prepare(snap: Snapshot, edits: list[Edit], running: Config) -> Prepared:
    """``edits`` made to the file's text, all of them at once and checked: the new text
    must parse to the old data with exactly these changes (``config_edit.edit_text``),
    and the parser must take it. Raises ``Unsaved``; writes nothing."""
    try:
        text = config_edit.edit_text(snap.text, edits)
    except EditError as exc:
        raise Unsaved(t("settings.file.edit_failed", error=shown(str(exc)))) from exc
    raw = config_edit.load(text)
    try:
        config = parse_config(raw)
    except ConfigError as exc:
        keys = [str(where).split(".", 1)[0] for where, _ in exc.problems]
        sections = tuple(dict.fromkeys(SECTION_OF.get(k, "file") for k in keys)) or ("file",)
        raise Unsaved(t("settings.file.invalid", problem=invalid(exc)), sections) from exc
    if config.database != running.database:
        raise Unsaved(OTHER_DATABASE)
    old = package_names(snap.config) if snap.config is not None else []
    before = {name for _, name in old}
    added = [found for found in package_names(config) if found[1] not in before]
    if added:
        # A name ending like a package is refused where it is added; one the file
        # already had only gets a note (it worked before).
        where, name = added[0]
        problem = t(
            "settings.why.package_name",
            name=shown(name),
            suffix=name[name.rfind(".") :],
            example=shown(plain_folder_name(name)),
        )
        raise Unsaved(
            t("settings.file.invalid", problem=problem),
            (SECTION_OF.get(where.split(".", 1)[0], "file"),),
        )
    return Prepared(text, raw, config)


def commit(snap: Snapshot, old: dict[str, Any], edits: list[Edit], running: Config) -> Saved:
    """Make ``edits`` to the file: in the text, validated, backed up, written."""
    ready = prepare(snap, edits, running)
    write_file(snap.path, snap.data, ready.text)
    return Saved(ready.config, tuple(diff(old, ready.raw, snap.config, ready.config)))


# --- what changed ----------------------------------------------------------------------


_LISTS = {"categories": "category", "inputs": "input"}
"""Lists of entries told apart field by field, each named by its name or path."""


def _flat(data: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(data, dict) and prefix.rstrip(".") not in _LISTS:
        found: dict[str, Any] = {}
        for key, value in data.items():
            found |= _flat(value, f"{prefix}{key}.")
        return found
    return {prefix.rstrip("."): data}


_ABSENT = object()


def describe(key: str, value: Any) -> Msg | str:
    """A value as the page shows it (as text): web addresses by their host only."""
    if value is _ABSENT:
        return t("settings.value.default")
    if key.endswith("base_url") and isinstance(value, str):
        return host_of(value)
    if value is None:
        return t("settings.value.none")
    if isinstance(value, bool):
        return t("settings.value.on") if value else t("settings.value.off")
    if isinstance(value, list):
        return ", ".join(_ident(v) for v in value) or t("settings.value.none")
    if isinstance(value, dict):
        return "…"
    if isinstance(value, float):  # a cost cap: with the page's decimal separator
        return formats.amount_input(value)
    if key == "language" and value in i18n.NAMES:  # by its own name: English, Português
        return i18n.NAMES[value]
    return str(value)


def _ident(entry: Any) -> str:
    if isinstance(entry, dict):
        return str(entry.get("name") or entry.get("path") or "…")
    return str(entry)


def _fields_of(entry: Any) -> dict[str, Any]:
    return entry if isinstance(entry, dict) else {"path": entry}


def _entries(key: str, old: Any, new: Any) -> list[Item]:
    """What changed in a list of categories or input folders, one line per field: a
    renamed category, a hint, an entry added or removed (never the whole list)."""
    noun = _LISTS[key]

    def entry(name: str, field: str | None = None) -> Msg:
        if field is None:
            return t(f"settings.entry.{noun}", name=shown(name))
        return t(f"settings.entry.{noun}_field", name=shown(name), field=shown(field))

    if not isinstance(new, list):
        return [Item(LABELS[key], t("settings.change.language_default"))]
    if not isinstance(old, list):
        return [Item(LABELS[key], t("settings.change.written"))]
    items: list[Item] = []
    if len(old) == len(new):
        pairs = list(zip(old, new, strict=True))
    else:
        before = {_ident(e): e for e in old}
        after = {_ident(e): e for e in new}
        pairs = [(before[n], after[n]) for n in after if n in before]
        items += [Item(entry(n), t("settings.change.added")) for n in after if n not in before]
        items += [Item(entry(n), t("settings.change.removed")) for n in before if n not in after]
    for a, b in pairs:
        name = _ident(a)
        if _ident(b) != name:
            items.append(Item(entry(name), t("settings.change.renamed", name=shown(_ident(b)))))
        fa, fb = _fields_of(a), _fields_of(b)
        for field in dict.fromkeys([*fb, *fa]):
            if field in ("name", "path"):
                continue
            va, vb = fa.get(field, _ABSENT), fb.get(field, _ABSENT)
            if va != vb:
                text = t(
                    "settings.change.value",
                    old=_value(describe(field, va)),
                    new=_value(describe(field, vb)),
                )
                items.append(Item(entry(_ident(b), field), text))
    return items


def implicit(config: Config | None) -> dict[str, Any]:
    """The lists a file may leave to their defaults (the language's categories, the
    Downloads folder), as the file would hold them: so a list written out for the first
    time is compared with what it was, not with nothing."""
    if config is None:
        return {}
    return {
        "categories": [category_entry(c) for c in config.categories],
        "inputs": [display_path(p) for p in config.input_paths],
    }


def diff(
    old: dict[str, Any],
    new: dict[str, Any],
    old_config: Config | None = None,
    new_config: Config | None = None,
) -> list[Item]:
    """Each setting that differs, as ``label: old → new`` (all of it text)."""
    before = implicit(old_config) | _flat(old)
    after = implicit(new_config) | _flat(new)
    items = []
    for key in dict.fromkeys([*after, *before]):
        a, b = before.get(key, _ABSENT), after.get(key, _ABSENT)
        if a == b:
            continue
        if key in _LISTS:
            items += _entries(key, a, b)
        else:
            text = t(
                "settings.change.value", old=_value(describe(key, a)), new=_value(describe(key, b))
            )
            items.append(Item(LABELS.get(key) or shown(key), text))
    return items


def host_of(url: str) -> Msg | str:
    """Where a web address goes, and nothing else of it: ``api.example.com``."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or "?"
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return t("settings.address_in_file")
    return f"{host}{port}"


# --- what the page offers --------------------------------------------------------------


NO_AI = frozenset({"fake", BY_TYPE})
"""The providers with no model to name."""


@dataclass(frozen=True, slots=True)
class ProviderChoice:
    name: str
    model: str
    label: str


def _provider_label(name: str, config: ProviderConfig) -> Msg:
    if name == "anthropic":
        return t("settings.provider.anthropic")
    if name == "claude-code":
        return t("settings.provider.claude_code")
    if name == "ollama":
        return t("settings.provider.ollama")
    if name == "openai-compat":
        return t("settings.provider.openai_compat", host=host_of(config.base_url or ""))
    if name == BY_TYPE:
        return t("settings.provider.by_type")
    return t("settings.provider.fake")


_MODEL_WORDS = re.compile(r"([a-z]+)([0-9][0-9.]*)?")
_FAMILIES = frozenset({"gemma", "llama", "qwen", "mistral", "phi", "granite", "deepseek"})
"""Local model families whose ids read as a name and a version (``gemma4`` -> Gemma 4)."""


def model_name(model: str) -> str:
    """A model's name as a person says it, from its id: ``claude-haiku-5-5`` -> "Claude
    Haiku 5.5", ``haiku`` -> "Claude Haiku", ``gemma4:e4b`` -> "Gemma 4",
    ``llama3.2`` -> "Llama 3.2". An id it cannot read is shown as it is."""
    base = model.split(":", 1)[0].strip().lower()
    if base in ("haiku", "sonnet", "opus"):
        return f"Claude {base.capitalize()}"
    if base.startswith("claude-"):
        words = [w for w in base.split("-")[1:] if w]
        names = [w.capitalize() for w in words if w.isalpha()]
        numbers = [w for w in words if w.isdigit() and len(w) < 4]
        if names:
            return " ".join(["Claude", *names, ".".join(numbers)]).strip()
    found = _MODEL_WORDS.fullmatch(base)
    if found and found.group(1) in _FAMILIES:
        word, number = found.group(1), found.group(2)
        return f"{word.capitalize()} {number}" if number else word.capitalize()
    return model


def provider_choices(config: Config) -> list[ProviderChoice]:
    """The providers and models this file can switch to without a new address: never an
    address typed on the page. Ollama only on this Mac. An OpenAI-compatible server only
    as the current choice: the page cannot know which models another server has."""
    p = config.provider
    pairs = [(p.name, p.model)]
    pairs += [
        ("anthropic", DEFAULT_MODELS["anthropic"]),
        ("claude-code", DEFAULT_MODELS["claude-code"]),
    ]
    if p.base_url is None or is_loopback_url(p.base_url):
        pairs += [("ollama", LOCAL_MODEL), ("ollama", DEFAULT_MODELS["ollama"])]
    pairs.append((BY_TYPE, NO_MODEL) if p.name != BY_TYPE else (p.name, p.model))
    return [
        ProviderChoice(
            name,
            model,
            _provider_label(name, p)
            if name in NO_AI
            else t(
                "settings.provider.choice",
                provider=_provider_label(name, p),
                model=model_name(model),
            ),
        )
        for name, model in dict.fromkeys(pairs)
    ]


def leaves(config: Config, name: str | None = None, *, forwarded: str | None = None) -> Msg:
    """What leaves the Mac to classify a file, in one sentence. ``forwarded``: where
    Ollama on this Mac says it really runs the configured model (a renamed copy of a
    cloud model, ``locality.forwarded_host``)."""
    p = config.provider
    name = name or p.name
    chars = p.max_chars_per_file
    if name == "anthropic":
        return t("settings.leaves.anthropic", chars=chars)
    if name == "claude-code":
        return t("settings.leaves.claude_code", chars=chars)
    if name in ("ollama", "openai-compat"):
        url = p.base_url or (OLLAMA_BASE_URL if name == "ollama" else "")
        model = p.model if name == p.name else ""
        if is_loopback_url(url) and (is_cloud_model(model) or (model and forwarded)):
            return t("settings.leaves.ollama_cloud", chars=chars, model=model)
        if is_loopback_url(url):
            return t("settings.leaves.local")
        return t("settings.leaves.remote", chars=chars, host=host_of(url))
    if name == BY_TYPE:
        return _by_type_leaves(config)
    return t("settings.leaves.none")


def _by_type_leaves(config: Config) -> Msg:
    """``leaves`` with no AI: what the index's words do (semantic search may send them to
    another machine), and where the files of a type with no category go."""
    semantic = config.search.semantic
    where = locality.remote_host(semantic.base_url, semantic.model) if semantic.enabled else None
    first = t("settings.leaves.by_type")
    if where is not None:
        first = t("settings.leaves.by_type_index", host=where)
    missing, rest = ", ".join(by_type.unplaced_kinds(config)), by_type.rest_category(config)
    parts: list[Msg] = []
    if missing and rest is not None:
        parts.append(t("settings.leaves.by_type_missing", missing=missing, other=shown(rest)))
    elif missing:
        parts.append(t("settings.leaves.by_type_missing_review", missing=missing))
    if rest is None:
        other = LOCALES[config.language].starters[-1].name
        parts.append(t("settings.leaves.by_type_no_rest", other=other))
    result = first
    for part in parts:
        result = t("settings.list.sentences", first=result, rest=part)
    return result


KEY_LABELS = {
    "anthropic": t("settings.key.anthropic"),
    "openai-compat": t("settings.key.openai_compat"),
    "embeddings": t("settings.key.embeddings"),
}


def key_state(config: ProviderConfig) -> Msg | None:
    """Whether the provider's API key is found, and where: never the key itself (the
    Keychain is only asked whether it holds one)."""
    spec = credentials.key_spec(config)
    if spec is None:
        return None
    source = credentials.key_source(config, spec)
    label = KEY_LABELS.get(spec.provider) or spec.label
    if source == "none":
        return t("settings.key.not_set", label=label)
    where = source if source in ("environment", "keychain") else "env_file"
    return t("settings.key.set", label=label, where=t(f"settings.key.where.{where}"))


@dataclass(frozen=True, slots=True)
class Candidate:
    key: str
    path: Path
    label: Msg
    note: Msg
    entry: Any
    """What goes in ``inputs``: the path as ``flib init`` writes it, with its rules."""


def candidates() -> list[Candidate]:
    """The input folders the page can add: a fixed list, never a typed path."""
    home = Path.home()
    downloads, desktop = home / "Downloads", home / "Desktop"
    return [
        Candidate(
            "downloads",
            downloads,
            t("settings.folder.downloads"),
            t("settings.folder.downloads_note"),
            display_path(downloads),
        ),
        Candidate(
            "desktop",
            desktop,
            t("settings.folder.desktop"),
            t("settings.folder.desktop_note", days=DESKTOP_MIN_AGE_DAYS),
            {
                "path": display_path(desktop),
                "only": list(DESKTOP_ONLY),
                "min_age_days": DESKTOP_MIN_AGE_DAYS,
                "folders": "ignore",
            },
        ),
    ]


ALREADY = "settings.why.already"
"""Why a folder cannot be added that is no problem: it is an input folder already."""


def folder_problem(path: Path, config: Config) -> Msg | None:
    """Why ``path`` cannot be an input folder, or ``None``. Checked on the server, at the
    moment of the change: a folder of the user's own under the home folder, really there,
    not a link, not hidden, not ``~/Library``, not the home folder or ``/``, not the
    library or inside it, not already an input."""
    home = Path.home()
    text = str(path)
    if not path.is_absolute() or os.path.normpath(text) != text:
        return t("settings.why.plain")
    try:
        info = os.lstat(path)
    except OSError:
        return t("settings.why.missing")
    if stat.S_ISLNK(info.st_mode):
        return t("settings.why.link")
    if not stat.S_ISDIR(info.st_mode):
        return t("settings.why.not_folder")
    if same_place(path, Path(path.anchor)) or same_place(path, home):
        return t("settings.why.broad")
    if not path.is_relative_to(home) or not is_within(path, home):
        return t("settings.why.outside")
    if any(part.startswith(".") for part in path.relative_to(home).parts):
        return t("settings.why.hidden")
    if is_within(path, home / "Library"):
        return t("settings.why.system")
    if info.st_uid != os.getuid():
        return t("settings.why.not_yours")
    if is_within(path, config.output_root):
        return t("settings.why.library")
    if any(same_place(path, p) for p in config.input_paths):
        return t(ALREADY)
    return None


def other_schedule(path: Path) -> Path | None:
    """The configuration file the installed agents use, when it is not ``path``. Raises
    what reading the agents' files may raise (``UNREADABLE_STATE``): a caller says
    launchd cannot be read, never takes an unreadable file for "this one"."""
    scheduled = scheduler.scheduled_config()
    if scheduled is None or scheduled == path.resolve():
        return None
    return scheduled


# --- the page --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _View:
    """What one rendering needs: the file, the token, and the outcome of the last
    change. After a refused Save the page shows every field as it was typed (the
    outcome keeps the form) and each problem in its section."""

    snap: Snapshot
    csrf: str
    outcome: Outcome | None

    @property
    def refused(self) -> bool:
        """The last Save was refused: the fields show what was typed, not the file."""
        outcome = self.outcome
        if outcome is None or not outcome.error:
            return False
        # A Save's refusal keeps the form and its pin (``save``); an action's has no pin.
        return bool(outcome.errors) or (outcome.pin is not None and bool(outcome.form))

    def value(self, name: str, default: str) -> str:
        """A field's value: as typed when the Save was refused, else ``default``."""
        if not self.refused or self.outcome is None:
            return default
        return next((v for k, v in self.outcome.form if k == name), "")

    def checked(self, name: str, value: str, default: bool) -> bool:
        """Whether a checkbox or radio is on: as typed after a refused Save."""
        if not self.refused or self.outcome is None:
            return default
        return (name, value) in self.outcome.form

    def notice(self, key: str) -> Markup | None:
        """What happened in section ``key``: an action's outcome, or a refused field."""
        outcome = self.outcome
        if outcome is None:
            return None
        problems = [text for anchor, text in outcome.errors if anchor == key]
        if problems:
            return join(*(message(text, error=True) for text in problems))
        if outcome.anchor != key:
            return None
        return outcome_notice(outcome, False, anchor=key)

    def typed(self, key: str, **match: str) -> dict[str, str]:
        """The values a refused action form of section ``key`` had (``match``: which)."""
        outcome = self.outcome
        if outcome is None or not outcome.error or outcome.anchor != key or outcome.errors:
            return {}
        values = dict(outcome.form)
        if any(values.get(k) != v for k, v in match.items()):
            return {}
        return values


FORM_ID = "settings"
"""The one form every value of the page belongs to; its Save writes them together."""


def settings_page(
    path: Path | None,
    csrf: str,
    outcome: Outcome | None,
    *,
    gone: bool,
    running: Config | None = None,
) -> Page:
    """Every setting in ONE form with ONE Save (in a bar that stays in view): what was
    changed in any section is written together, or nothing is. Actions that are not
    values (stop organizing a folder, organize another, remove a category, open the
    file, restore) keep their own small forms and confirmations, after the main form:
    forms cannot nest, so their buttons name their form (``form=``), and Enter in a
    field submits the main form's only button, Save."""
    parts: list[Markup | None] = [
        el("h1", t("settings.title")),
        el("p", prose(t("settings.lead")), class_="lead"),
    ]
    snap = read(path) if path is not None else None
    lost: tuple[tuple[str, str], ...] = ()
    if (
        outcome is not None
        and outcome.pin is not None
        and outcome.form
        and (snap is None or outcome.pin != snap.pin)
    ):
        # A Save refused, then shown again over a file that changed since (by hand, in
        # another tab), or refused because it had: its values are never put back over
        # the new file (the next Save would undo that change unseen); what was typed
        # that differs from the file is listed instead, to be typed again.
        lost = outcome.form
        outcome = Outcome(STALE, error=True)
    if gone or (outcome is not None and outcome.anchor is None):
        parts.append(outcome_notice(outcome, gone))
    if path is None or snap is None:
        parts.append(message(NO_PATH))
        return HTTPStatus.OK, layout(t("settings.title"), "settings", join(parts), csrf)
    view = _View(snap, csrf, outcome)
    if snap.config is None:
        if outcome is not None and outcome.anchor is not None:  # no section to show it in
            parts.append(outcome_notice(outcome, False))
        parts.append(message(t("settings.unusable", problem=_value(snap.problem)), error=True))
        if lost and running is not None:  # named by the configuration in effect
            controls = typed.Controls(_sections(_View(snap, csrf, None), running))
            parts.append(_not_saved_list(typed.differences(controls, lost)))
        parts.append(_file_section(view, inside=False))
        return HTTPStatus.OK, layout(t("settings.title"), "settings", join(parts), csrf)
    config = snap.config
    toc = el(
        "nav",
        el("ol", *(el("li", el("a", title, href=f"#s-{key}")) for key, title in SECTION_TITLES)),
        class_="toc",
        aria_label=t("settings.toc"),
    )
    sections = _sections(view, config)
    changes = 0
    changed_in: Msg | None = None  # the one section every unsaved change is in
    file_values: str | None = None
    if lost or view.refused:  # what differs from the file, by the page's form for it
        controls = typed.Controls(_sections(_View(snap, csrf, None), config))
        found = typed.differences(controls, lost or (view.outcome.form if view.outcome else ()))
        if lost:
            parts.append(_not_saved_list(found))
        else:
            changes = len(found)
            keys = {d.section for d in found if d.section}
            if len(keys) == 1:
                changed_in = dict(SECTION_TITLES).get(keys.pop())
            # The file's values, for settings.js to compare each field with (the fields
            # hold what was typed). Data only, escaped as any attribute; never a secret:
            # the form has none, and the token and the pin are left out.
            sent = {k: v for k, v in controls.sent().items() if k not in ("csrf", "pin")}
            file_values = json.dumps(sent, ensure_ascii=False, separators=(",", ":"))
    main_form = el(
        "form",
        csrf_field(csrf),
        el("input", type="hidden", name="pin", value=snap.pin),
        sections,
        _file_section(view),
        _save_bar(changes, changed_in),
        method="post",
        action="/settings/save",
        id=FORM_ID,
        class_="settings-all",
        # A refused Save's page: its fields hold what was typed, not the file's values
        # (the bar already says which sections; settings.js compares with these).
        data_file=file_values,
    )
    forms = el("div", main_form, *_action_forms(view, config))
    parts.append(el("div", toc, forms, class_="settings-layout"))
    page = layout(t("settings.title"), "settings", join(parts), csrf, script="settings.js")
    return HTTPStatus.OK, page


def _sections(view: _View, config: Config) -> Markup:
    """The sections of values, in the page's order, as ``view`` shows them."""
    return join(
        _schedule_section(view, config),
        _provider_section(view, config),
        _reading_section(view, config),
        _inputs_section(view, config),
        _categories_section(view, config),
        _costs_section(view, config),
        _notifications_section(view, config),
        _language_section(view, config),
    )


def _save_bar(unsaved: int, section: Msg | None = None) -> Markup:
    """The one Save, in a bar that stays in view. Its words: what it says now (after a
    refused Save, that what was typed is not saved, in how many sections: so without
    script too), and what settings.js says once a field differs from what was served
    (from the catalogue, never the script's own). After a refused Save, Discard goes back
    to the file's values (the page again), not to what was typed."""
    # ``unsaved``: how many fields hold what was typed, not the file's values (after a
    # refused Save; 0 otherwise). ``section``: the one section they are all in, named.
    if not unsaved:
        now: Msg | str = ""  # nothing to say: the page's lead says how Save works
    elif section is not None:
        now = t("settings.unsaved_in", count=unsaved, section=section)
    else:
        now = t("settings.unsaved", count=unsaved)
    if unsaved:
        discard = el("a", t("settings.discard"), href="/settings", class_="button small quiet")
    else:
        discard = el("button", t("settings.discard"), type="reset", class_="small quiet")
    bar = el(
        "div",
        el(
            "p",
            now,
            class_="meta",
            id="save-state",
            data_clean="",
            data_dirty_one=t("settings.unsaved", count=1),
            # the script puts the number in place of {count} (a placeholder it fills)
            data_dirty_other=t("settings.unsaved_many", count="{count}"),
            # the same, when every change is in one section: the script names it
            data_dirty_one_in=t("settings.unsaved_in", count=1, section="{section}"),
            data_dirty_other_in=t("settings.unsaved_many_in", count="{count}", section="{section}"),
            data_changed=t("settings.changed_mark"),
        ),
        el(
            "div",
            discard,
            el("button", t("settings.save_all"), type="submit", class_="primary"),
            class_="acts",
        ),
        class_="save-bar is-dirty" if unsaved else "save-bar",
    )
    # the same words for a screen reader, in a live region outside the bar, so never
    # hidden with it (the bar hides while nothing has changed)
    return join(bar, el("p", now, class_="sr-only", id="save-said", aria_live="polite"))


def _not_saved_list(found: list[typed.Difference]) -> Markup | None:
    """What was typed and not saved because the file changed: read only, to type again
    on the page as it is now (never put back in the fields)."""
    if not found:
        return None
    titles = dict(SECTION_TITLES)
    return el(
        "div",
        el("p", t("settings.not_saved_typed"), class_="meta"),
        el(
            "ul",
            *(
                el(
                    "li",
                    el("strong", titles.get(d.section, d.section) if d.section else d.label),
                    " · " if d.section else None,
                    d.label if d.section else None,
                    ": " if d.value else None,
                    # Both sides: what this page had may be the person's change, or the
                    # old value another change replaced since; the file's says which.
                    t("settings.page_and_file", page=d.value, file=d.now)
                    if d.value and d.now is not None
                    else d.value or None,
                )
                for d in found
            ),
            class_="moves",
            aria_label=t("settings.not_saved_typed"),
        ),
        class_="outcome",
    )


def _action_forms(view: _View, config: Config) -> list[Markup]:
    """The small forms of the page's actions, outside the main form (forms cannot nest):
    the buttons inside the sections name them with ``form=``."""
    forms = [
        el(
            "form",
            csrf_field(view.csrf),
            el("input", type="hidden", name="pin", value=view.snap.pin),
            el("input", type="hidden", name="category", value=category.name),
            method="post",
            action="/settings/category-remove",
            id=f"remove-{i}",
        )
        for i, category in enumerate(config.categories)
    ]
    forms += [
        el(
            "form",
            csrf_field(view.csrf),
            el("input", type="hidden", name="pin", value=view.snap.pin),
            el("input", type="hidden", name="folder", value=candidate.key),
            method="post",
            action="/settings/input-add",
            id=f"add-{candidate.key}",
        )
        for candidate in candidates()
        if folder_problem(candidate.path, config) is None  # only what the page offers
    ]
    forms.append(_open_form(view, ident="open-file"))
    return forms


def outcome_notice(
    outcome: Outcome | None, gone: bool, *, anchor: str | None = None
) -> Markup | None:
    """What the last change did. A refused Save: what was refused, each problem a link
    to its section (where it is said again, by its field)."""
    if gone:
        return message(GONE)
    if outcome is None:
        return None
    items = [
        el("li", el("strong", _text_of(item.name)), ": ", prose(item.text))
        for item in outcome.items
    ]
    items += [
        el(
            "li",
            el("a", dict(SECTION_TITLES).get(key, key), href=f"#s-{key}"),
            ": ",
            prose(text) if isinstance(text, Msg) else prose(sentence(text)),
        )
        for key, text in outcome.errors
    ]
    restore = None
    if outcome.restore:
        restore = el(
            "a", t("settings.restore_link"), href="/settings/restore", class_="button small"
        )
    text = prose(outcome.text) if isinstance(outcome.text, Msg) else prose(sentence(outcome.text))
    return el(
        "div",
        banner(text, error=outcome.error, actions=restore),
        el("ul", *items, class_="moves", aria_label=t("settings.what_changed")) if items else None,
        class_="outcome",
        id=None if anchor is None else f"o-{anchor}",
        tabindex=None if anchor is None else "-1",
    )


def _text_of(label: str) -> str:
    if isinstance(label, Msg):
        return label
    return label.replace(_TICK, "`")


def _section(view: _View, key: str, *body: Markup | None) -> Markup:
    title = dict(SECTION_TITLES)[key]
    return el(
        "section",
        el("h2", title, id=f"h-{key}"),
        view.notice(key),
        *body,
        class_="settings",
        id=f"s-{key}",
        aria_labelledby=f"h-{key}",
    )


def _form(view: _View, *children: object, action: str) -> Markup:
    """An action's own form (stop organizing a folder): the file's pin, and what the
    action takes."""
    return el(
        "form",
        csrf_field(view.csrf),
        el("input", type="hidden", name="pin", value=view.snap.pin),
        *children,
        method="post",
        action=action,
        class_="settings-form",
    )


def _check(name: str, label: str, checked: bool, help_text: str | None = None) -> Markup:
    return el(
        "label",
        el("input", type="checkbox", name=name, value="1", checked=checked),
        el("span", label),
        el("span", prose(help_text), class_="help") if help_text else None,
        class_="check",
    )


def _field(label: str, control: Markup) -> Markup:
    return el("label", el("span", label), control, class_="field")


def _help(text: str) -> Markup:
    return el("p", prose(text), class_="note")


def _fields(*children: object) -> Markup:
    """A section's fields, in the page's one form."""
    return el("div", *children, class_="settings-form")


def _schedule_section(view: _View, config: Config) -> Markup:
    notes: list[Markup | None] = []
    shown_now = shown_schedule(view.snap.path, config, notes)
    token = el("input", type="hidden", name="schedule", value=shown_now.token)
    if not shown_now.readable:  # nothing to change: the Save leaves launchd alone
        return _section(
            view,
            "schedule",
            _help(t("settings.schedule.help")),
            *notes,
            token,
            terminals(t("settings.schedule.terminal"), menu_bar_note()),
        )
    current, at, other = shown_now.mode, shown_now.time, shown_now.other
    # What was typed in a refused Save comes back only if launchd is as it was then.
    replay = view.value("schedule", shown_now.token) == shown_now.token
    takeover = None
    if other is not None:
        takeover = _check(
            "takeover",
            t("settings.schedule.takeover"),
            view.checked("takeover", "1", False) if replay else False,
        )
    at = view.value("time", at) if replay else at
    words = {mode: t(f"settings.schedule.mode.{mode}") for mode in SCHEDULE_MODES}
    radios = [
        el(
            "label",
            el(
                "input",
                type="radio",
                name="mode",
                value=mode,
                checked=view.checked("mode", mode, mode == current) if replay else mode == current,
            ),
            el("span", words[mode]),
            class_="check",
        )
        for mode in SCHEDULE_MODES
    ]
    return _section(
        view,
        "schedule",
        _help(t("settings.schedule.help")),
        *notes,
        token,
        _fields(
            el("fieldset", el("legend", t("settings.schedule.legend")), *radios, class_="choices"),
            _field(
                t("settings.schedule.time"),
                el("input", type="time", name="time", value=at, step=60),
            ),
            el("p", t("settings.schedule.time_help"), class_="help time-help"),
            takeover,
        ),
        terminals(t("settings.schedule.terminal"), menu_bar_note()),
    )


UNREADABLE_STATE = (
    scheduler.ScheduleError,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
    KeyError,
    ExpatError,
)
"""What reading launchd's state may raise: its own error, a file it cannot read, a
plist in ~/Library/LaunchAgents that is not one (``plistlib`` raises ``ValueError``, or
``ExpatError`` for XML cut short), or one not of the shape flib writes (a list where a
dictionary should be). Each is "cannot be read now", never a failed page."""
UNREADABLE = "unreadable"
"""The schedule token of a page shown while launchd's state could not be read: that page
has no schedule fields, and its Save never touches launchd."""


@dataclass(frozen=True, slots=True)
class Shown:
    """The schedule as the page shows it: the mode launchd has (``off`` when nothing is
    installed), the time, the other configuration file whose agents these are, if any,
    and whether launchd's state could be read at all."""

    mode: str
    time: str
    other: Path | None
    readable: bool = True

    @property
    def token(self) -> str:
        """What the page carries (``schedule``, a hidden field) and the Save compares with
        launchd's state then: another state since is a stale page, refused."""
        if not self.readable:
            return UNREADABLE
        seen = f"{self.mode}\x1f{self.time}\x1f{self.other or ''}".encode()
        return hashlib.sha256(seen).hexdigest()[:16]


def shown_schedule(
    path: Path, config: Config, notes: list[Markup | None] | None = None, *, probe: bool = True
) -> Shown:
    """The schedule as the page shows it (``Shown``); ``notes`` gets what the page says
    about it. The Save reads it again and compares its ``token`` with the page's: the
    same state, and the same mode and time, is no change to launchd. An unreadable state
    is never taken for "off": the page then offers no schedule to change. ``probe``
    ``False``: the agents' files only, no ``launchctl`` (what the Save compares: the
    token holds the mode, time and file, never whether launchd has loaded them)."""
    try:
        state = scheduler.status(probe=probe)
        other = other_schedule(path) if state.installed else None
    except UNREADABLE_STATE:
        if notes is not None:
            notes.append(message(t("settings.schedule.unreadable"), error=True))
        return Shown("off", config.schedule.time, None, readable=False)
    current, at = "off", config.schedule.time
    if state.installed:
        current = state.mode or "daily"
        at = state.time or at
        if notes is not None:
            if not state.loaded:
                notes.append(message(t("settings.schedule.not_loaded"), error=True))
            if other is not None:
                notes.append(
                    message(
                        t("settings.schedule.other", other=shown(display_path(other))),
                        error=True,
                    )
                )
            elif scheduler.stale_watch_message(state, config.input_paths):
                notes.append(message(t("settings.schedule.stale_watch")))
    return Shown(current, at, other)


def menu_bar_note() -> Msg:
    """Whether flib is in the menu bar (#116), and the command that changes it: a line,
    not a toggle (installing it builds an app and a LaunchAgent; that stays a command)."""
    if menubar.installed():
        return t("settings.menu.shown")
    return t("settings.menu.hidden")


def _provider_section(view: _View, config: Config) -> Markup:
    """Who classifies: one radio per provider the file can switch to, each with what it
    sends under it (the current one first, chosen)."""
    choices = provider_choices(config)
    # Asks Ollama on this Mac, if that is it, at most once a minute: the page renders often.
    forwarded = locality.forwarded_host(config, max_age=locality.SETTINGS_MAX_AGE)
    radios = [
        el(
            "label",
            el(
                "input",
                type="radio",
                name="choice",
                value=str(i),
                checked=view.checked("choice", str(i), i == 0),
            ),
            el("span", c.label),
            # the model's id, small, under its name: what the configuration file says
            el("code", c.model, class_="model-id") if c.name not in NO_AI else None,
            el(
                "span",
                leaves(config, forwarded=forwarded) if i == 0 else leaves(config, c.name),
                class_="help",
            ),
            class_="check",
        )
        for i, c in enumerate(choices)
    ]
    key = key_state(config.provider)
    return _section(
        view,
        "provider",
        _help(key) if key else None,
        _fields(
            el("fieldset", el("legend", t("settings.provider.field")), *radios, class_="choices")
        ),
        _help(t("settings.provider.help")),
        terminals(t("settings.provider.key_terminal"), t("settings.provider.terminal")),
    )


def _reading_section(view: _View, config: Config) -> Markup:
    semantic = config.search.semantic
    where = (
        OLLAMA_CLOUD_HOST
        if is_loopback_url(semantic.base_url) and is_cloud_model(semantic.model)
        else host_of(semantic.base_url)
    )
    vision_help = t(
        "settings.reading.vision_help_claude"
        if config.provider.name == "claude-code"
        else "settings.reading.vision_help"
    )
    return _section(
        view,
        "reading",
        _fields(
            _check(
                "vision",
                t("settings.reading.vision"),
                view.checked("vision", "1", config.vision.enabled),
                vision_help,
            ),
            _check(
                "ocr",
                t("settings.reading.ocr"),
                view.checked("ocr", "1", config.ocr.enabled),
                t("settings.reading.ocr_help"),
            ),
            _check(
                "semantic",
                t("settings.reading.semantic"),
                view.checked("semantic", "1", semantic.enabled),
                t("settings.reading.semantic_help_local")
                if stays_on_this_mac(semantic.base_url, semantic.model)
                else t("settings.reading.semantic_help", where=where),
            ),
        ),
        terminals(t("settings.reading.semantic_terminal")),
    )


def rules_text(config: Config, entry: InputConfig) -> Msg | str:
    """An input folder's effective rules in words, in the page's language: what
    ``Config.input_summary`` says for ``flib check-config`` (the same words in English),
    with the patterns as text."""

    def globs(values: list[str]) -> str:
        return shown(", ".join(values))

    parts: list[Msg | str] = []
    if entry.only is not None:
        parts.append(t("settings.rules.only", patterns=globs(entry.only)))
    ignore = [*config.ignore, *entry.ignore]
    if ignore:
        if entry.ignore:
            own = len(entry.ignore)
            parts.append(t("settings.rules.ignore_own", patterns=globs(ignore), own=own))
        else:
            parts.append(t("settings.rules.ignore", patterns=globs(ignore)))
    if entry.min_age_days:
        parts.append(t("settings.rules.min_age", days=entry.min_age_days))
    parts.append(t(f"settings.rules.folders.{config.folders_for(entry)}"))
    parts.append(t(f"settings.rules.duplicates.{config.duplicates_for(entry)}"))
    if entry.category is not None:
        category = config.category(entry.category)
        layout_value = entry.layout or (category.layout if category else None)
        msg_id = FIXED_RULES[config.fixed_naming(entry), bool(layout_value)]
        layout_shown = shown(layout_value) if layout_value else ""
        parts.append(t(msg_id, category=shown(entry.category), layout=layout_shown))
    else:
        parts.append(t(config.unfixed_rule))
    return listed(parts, "settings.list.sentences")  # one sentence each


def _rules(config: Config, entry: InputConfig) -> Markup:
    """An input folder's rules in words; long ones (hundreds of patterns) fold away."""
    text = rules_text(config, entry)
    if len(str(text)) <= LONG_RULES:
        return el("div", text, class_="where")
    return el(
        "details",
        el("summary", t("settings.rules.summary")),
        el("div", text, class_="where"),
        class_="fold rules",
    )


def _inputs_section(view: _View, config: Config) -> Markup:
    rows = []
    for i, entry in enumerate(config.inputs):
        name = shown(display_path(entry.path))
        remove = None
        if len(config.inputs) > 1:
            remove = el(
                "a",
                t("settings.inputs.stop"),
                href=f"/settings/input-remove?index={i}",
                class_="button small",
                aria_label=t("settings.inputs.stop_named", name=name),
            )
        risk = input_folder_risk(entry.path)
        rows.append(
            el(
                "li",
                el("bdi", name, class_="name", dir="ltr"),
                _rules(config, entry),
                el("p", t(f"settings.inputs.risk.{risk}", above=_above(entry.path)), class_="note")
                if risk
                else None,
                el("div", remove, class_="acts") if remove else None,
                class_="hit",
            )
        )
    adds = []
    for candidate in candidates():
        why = folder_problem(candidate.path, config)
        if why is not None and why.msg_id == ALREADY:
            continue
        if why is not None:
            adds.append(
                el(
                    "li",
                    t("settings.inputs.cannot_add", folder=candidate.label, why=why),
                    class_="note",
                )
            )
            continue
        adds.append(
            el(
                "li",
                el(
                    "button",
                    t("settings.inputs.add", folder=candidate.label),
                    type="submit",
                    form=f"add-{candidate.key}",  # its own form, after the page's one
                    class_="small",
                ),
                " ",
                el("span", prose(candidate.note), class_="note"),
            )
        )
    duplicates = [
        el(
            "label",
            el(
                "input",
                type="radio",
                name="duplicates",
                value=value,
                checked=view.checked("duplicates", value, config.duplicates == value),
            ),
            el("span", text),
            class_="check",
        )
        for value, text in (
            ("move", t("settings.inputs.dup_move", folder=shown(config.duplicates_folder))),
            ("leave", t("settings.inputs.dup_leave")),
        )
    ]
    return _section(
        view,
        "inputs",
        _help(t("settings.inputs.help")),
        el("ul", *rows, class_="hits", aria_label=LABELS["inputs"]),
        el("ul", *adds, class_="plain") if adds else None,
        el(
            "dl",
            el("dt", t("settings.inputs.library")),
            el("dd", el("bdi", shown(display_path(config.output_root)), dir="ltr")),
            el("dt", LABELS["review_folder"]),
            el("dd", el("bdi", shown(config.review_folder), dir="ltr")),
            class_="facts",
        ),
        _help(t("settings.inputs.help_file")),
        _fields(
            el(
                "fieldset",
                el("legend", t("settings.inputs.dup_legend")),
                *duplicates,
                class_="choices",
            )
        ),
    )


def layout_words(layout: str) -> str:
    """A category's sub-folder layout as the page names it (``by year``), or the pattern
    as it is in the file when the page offers no such layout."""
    for _, value, text in LAYOUTS:
        if value == layout:
            words = text.text() if isinstance(text, Msg) else str(text)
            return words[:1].lower() + words[1:]
    return shown(layout)


def _layout_options(current: str | None, chosen: str | None = None) -> list[Markup]:
    keys = {value: key for key, value, _ in LAYOUTS}
    picked = chosen if chosen is not None else keys.get(current, "keep")
    options = [el("option", text, value=key, selected=key == picked) for key, _, text in LAYOUTS]
    if current is not None and current not in keys:
        options.append(
            el(
                "option",
                t("settings.layout.as_file", layout=shown(current)),
                value="keep",
                selected=picked == "keep",
            )
        )
    return options


def _text_input(name: str, value: str, limit: int) -> Markup:
    return el(
        "input",
        type="text",
        name=name,
        value=value,
        maxlength=limit,
        autocomplete="off",
        spellcheck="false",
    )


def _hint_field(prefix: str, hint: str | None, typed: str | None) -> Markup:
    """The hint's field, or, for a hint a text field cannot hold, the hint as text."""
    if not editable_hint(hint):
        return el(
            "div",
            el("span", t("settings.hint.label"), class_="label"),
            el("p", shown(hint or ""), class_="where hint"),
            _help(t("settings.hint.kept")),
            class_="field",
        )
    return join(
        el("input", type="hidden", name=f"{prefix}hint_field", value="1"),
        _field(
            t("settings.hint.field"),
            _text_input(f"{prefix}hint", typed if typed is not None else hint or "", MAX_HINT),
        ),
    )


def _categories_section(view: _View, config: Config) -> Markup:
    """Each category's name, hint, sub-folders and renaming are values of the page's
    form (``cat.<i>.<field>``, the category named again so a stale page is refused);
    a new one is ``new.<field>``, added when it has a name. Removing one is an action:
    its button names its own form."""
    items = []
    for i, category in enumerate(config.categories):
        name = shown(category.name)
        prefix = f"cat.{i}."
        facts: list[Msg | str] = []
        if category.layout:
            facts.append(t("settings.category.subfolders", layout=layout_words(category.layout)))
        if not category.rename:
            facts.append(t("settings.category.names_kept"))
        if is_package_name(category.name):
            suffix = category.name[category.name.rfind(".") :]
            example = plain_folder_name(category.name)
            facts.append(t("settings.category.package_name", suffix=suffix, example=example))
        typed_name = view.value(f"{prefix}name", category.name)
        # After a refused Save, open the panel of a category whose fields were changed
        # (the one at fault is among them), and only those.
        open_ = view.refused and (
            typed_name != category.name
            or view.value(f"{prefix}hint", category.hint or "") != (category.hint or "")
        )
        edit = el(
            "details",
            el("summary", t("settings.category.change"), el("span", " ", name, class_="sr-only")),
            _fields(
                el("input", type="hidden", name=f"{prefix}category", value=category.name),
                _field(
                    t("settings.category.name"),
                    _text_input(f"{prefix}name", typed_name, MAX_NAME),
                ),
                _hint_field(
                    prefix,
                    category.hint,
                    view.value(f"{prefix}hint", category.hint or "") if view.refused else None,
                ),
                _field(
                    t("settings.category.layout"),
                    el(
                        "select",
                        *_layout_options(
                            category.layout,
                            view.value(f"{prefix}layout", "") or None if view.refused else None,
                        ),
                        name=f"{prefix}layout",
                    ),
                ),
                _check(
                    f"{prefix}rename",
                    t("settings.category.rename"),
                    view.checked(f"{prefix}rename", "1", category.rename),
                ),
                el(
                    "button",
                    t("settings.category.remove"),
                    type="submit",
                    form=f"remove-{i}",  # an action: its own form, after the page's one
                    class_="small",
                    aria_label=t("settings.category.remove_named", name=name),
                ),
            ),
            class_="fold other",
            open=open_,
        )
        items.append(
            el(
                "li",
                el("bdi", name, class_="name", dir="ltr"),
                el(
                    "div",
                    shown(category.hint) if category.hint else t("settings.category.no_hint"),
                    class_="where",
                ),
                el("div", listed(facts, "settings.list.comma"), class_="note") if facts else None,
                edit,
                class_="hit",
            )
        )
    new_name = view.value("new.name", "")
    add = el(
        "details",
        el("summary", t("settings.category.add")),
        _fields(
            _field(t("settings.category.new_name"), _text_input("new.name", new_name, MAX_NAME)),
            _field(
                t("settings.category.new_hint"),
                _text_input("new.hint", view.value("new.hint", ""), MAX_HINT),
            ),
            _field(
                t("settings.category.layout"),
                el(
                    "select",
                    *_layout_options(None, view.value("new.layout", "") or None),
                    name="new.layout",
                ),
            ),
            _check(
                "new.rename", t("settings.category.rename"), view.checked("new.rename", "1", True)
            ),
            _help(t("settings.category.add_help")),
        ),
        class_="fold other",
        open=bool(new_name),
    )
    keep = _fields(
        _check(
            "keep_names",
            t("settings.category.keep_names"),
            view.checked("keep_names", "1", config.naming.keep_original),
            t("settings.category.keep_names_help"),
        )
    )
    return _section(
        view,
        "categories",
        _help(t("settings.category.help")),
        keep,
        el("ul", *items, class_="hits", aria_label=LABELS["categories"]),
        add,
        terminals(t("settings.category.terminal")),
    )


def amount_text(value: float | None) -> str:
    """A cost cap as the page shows it: every digit the file has, never an exponent, with
    the language's decimal separator (``formats.amount_input``)."""
    return formats.amount_input(value)


def as_shown(text: str, value: float | None) -> bool:
    """Whether ``text`` is the cap as a page showed it, in either language's form: such
    a value is left alone, whatever its digits (``0.00001`` is more than the form takes)."""
    return any(text == formats.amount_input(value, lang) for lang in i18n.LANGUAGES)


def no_prices(config: Config, *, capital: bool = False) -> Msg | None:
    """``status.cost_cap_lines``'s warning in the page's words: a remote provider with no
    prices, which no cost cap can stop. ``capital``: it starts a notice."""
    if not config.provider.cost_unknown:
        return None
    files = config.limits.files_cap_per_day
    limit = (
        t("settings.costs.unlimited")
        if files is None
        else t("settings.costs.files_cap", files=files)
    )
    name = config.provider.name
    return t("settings.costs.no_prices", provider=sentence(name) if capital else name, limit=limit)


def _costs_section(view: _View, config: Config) -> Markup:
    limits = config.limits
    explicit = "max_cost_usd_per_day" in limits.model_fields_set
    day_mode = (
        "amount"
        if explicit and limits.max_cost_usd_per_day is not None
        else ("none" if explicit else "default")
    )
    day_modes = [
        ("default", t("settings.costs.default")),
        ("none", t("settings.costs.none")),
        ("amount", t("settings.costs.amount")),
    ]
    found = no_prices(config, capital=True)
    warning = [message(found, error=True)] if found is not None else []
    day_value = amount_text(limits.max_cost_usd_per_day) if explicit else ""
    return _section(
        view,
        "costs",
        _help(t("settings.costs.help")),
        *warning,
        _fields(
            _field(
                t("settings.costs.per_run"),
                el(
                    "input",
                    type="text",
                    name="per_run",
                    value=view.value("per_run", amount_text(limits.max_cost_usd_per_run)),
                    inputmode="decimal",
                    autocomplete="off",
                    maxlength=24,
                ),
            ),
            el(
                "fieldset",
                el("legend", t("settings.costs.per_day")),
                *(
                    el(
                        "label",
                        el(
                            "input",
                            type="radio",
                            name="per_day",
                            value=value,
                            checked=view.checked("per_day", value, value == day_mode),
                        ),
                        el("span", text),
                        class_="check",
                    )
                    for value, text in day_modes
                ),
                el(
                    "label",
                    el("span", t("settings.costs.day_amount"), class_="sr-only"),
                    el(
                        "input",
                        type="text",
                        name="day_amount",
                        value=view.value("day_amount", day_value),
                        inputmode="decimal",
                        autocomplete="off",
                        maxlength=24,
                    ),
                    class_="field",
                ),
                class_="choices",
            ),
        ),
    )


def _notifications_section(view: _View, config: Config) -> Markup:
    return _section(
        view,
        "notifications",
        _fields(
            _check(
                "notify",
                t("settings.notifications.notify"),
                view.checked("notify", "1", config.summary.notify),
                t("settings.notifications.notify_help"),
            ),
        ),
    )


def _language_section(view: _View, config: Config) -> Markup:
    chosen = view.value("language", config.language)
    options = [
        el(
            "option",
            i18n.NAMES.get(code, locale.display_name),
            value=code,
            selected=code == chosen,
        )
        for code, locale in LOCALES.items()
    ]
    return _section(
        view,
        "language",
        _fields(
            _field(t("settings.language.field"), el("select", *options, name="language")),
            _help(t("settings.language.help")),
        ),
    )


def _file_section(view: _View, *, inside: bool = True) -> Markup:
    """Where the file is, the button that opens it, Restore; and, once on the whole
    interface, where it is served from. The last section of the page's one form (before
    its Save bar): the button names its own form (``open-file``, after the main one);
    ``inside`` ``False``: the page without the form (a file the parser refuses)."""
    backup = config_edit.backups(view.snap.path)
    if inside:
        opener = el(
            "button", t("settings.file.open"), type="submit", form="open-file", class_="small"
        )
    else:
        opener = _open_form(view)
    return _section(
        view,
        "file",
        el(
            "p",
            t(
                "settings.file.where",
                path=el("bdi", el("code", shown(display_path(view.snap.path))), dir="ltr"),
                example=el("bdi", el("code", shown(example_config())), dir="ltr"),
            ),
        ),
        el(
            "div",
            opener,
            el("a", t("settings.restore_link"), href="/settings/restore", class_="button small")
            if backup
            else None,
            class_="acts",
        ),
        terminals(t("settings.file.check"), t("settings.file.doctor")),
        el("p", prose(t("frame.privacy")), class_="note privacy"),
    )


def _open_form(view: _View, *, ident: str | None = None) -> Markup:
    return el(
        "form",
        csrf_field(view.csrf),
        None if ident else el("button", t("settings.file.open"), type="submit", class_="small"),
        method="post",
        action="/settings/open",
        class_="inline",
        id=ident,
    )


def _card(parts: list[Markup | None]) -> Markup:
    """A confirmation of this page (stop organizing a folder, restore): the centred card
    every confirmation uses."""
    return el("section", *parts, class_="confirm-card")


# --- stopping organizing a folder: a confirmation first --------------------------------


def input_remove_page(path: Path | None, csrf: str, query: str) -> Page:
    """``GET /settings/input-remove?index=<i>``: the folder, its rules, and the button."""
    params = query_params(query, frozenset({"index"}))
    values = params.get("index", [])
    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit():
        raise BadRequest
    index = int(values[0][:6])
    parts: list[Markup | None] = [el("h1", t("settings.remove.title"))]
    back = el("p", el("a", t("settings.back"), href="/settings#s-inputs", class_="button"))
    snap = read(path) if path is not None else None
    config = snap.config if snap is not None else None
    if snap is None or config is None or index >= len(config.inputs) or len(config.inputs) < 2:
        parts += [message(t("settings.remove.cannot"), error=True), back]
        return HTTPStatus.OK, layout(t("settings.remove.short"), "settings", _card(parts), csrf)
    entry = config.inputs[index]
    view = _View(snap, csrf, None)
    parts += [
        el(
            "p",
            t(
                "settings.remove.lead",
                folder=el("bdi", shown(display_path(entry.path)), class_="name", dir="ltr"),
            ),
            class_="lead",
        ),
        el("div", rules_text(config, entry), class_="where"),
        _form(
            view,
            el("input", type="hidden", name="index", value=index),
            el(
                "div",
                el("a", t("common.cancel"), href="/settings#s-inputs", class_="button"),
                el("button", t("settings.remove.button"), type="submit", class_="primary"),
                class_="confirm",
            ),
            action="/settings/input-remove",
        ),
    ]
    return HTTPStatus.OK, layout(t("settings.remove.short"), "settings", _card(parts), csrf)


# --- the changes -----------------------------------------------------------------------


Fields = dict[str, list[str]]


@dataclass(frozen=True, slots=True)
class Context:
    """What a section's change reads: the file as parsed, the form, the file's path."""

    raw: dict[str, Any]
    config: Config
    fields: Fields
    path: Path


def flag(fields: Fields, name: str) -> bool:
    values = fields.get(name, [])
    if len(values) > 1 or (values and values[0] != "1"):
        raise Malformed(name)
    return bool(values)


def field(fields: Fields, name: str, limit: int, label: Msg) -> str:
    """A text field, trimmed and composed (NFC); refused, naming it, when too long or
    holding invisible characters."""
    value = browser_text(one(fields, name, required=False) or "")
    if len(value) > limit:
        raise Refused(t("settings.field.too_long", label=label, limit=limit))
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
        raise Refused(t("settings.field.invisible", label=label))
    return value


def amount(text: str, what: Msg) -> float:
    """A cost cap typed in the form, read by ``formats.parse_amount``'s rule: ``3,00`` and
    ``3.00`` are both three; ``1.234`` in pt-BR (``1,234`` in English) is refused."""
    bad = Refused(t("settings.costs.bad_amount", what=what, max=f"{MAX_AMOUNT:g}"))
    try:
        value = formats.parse_amount(text)
    except formats.AmountError as exc:
        if exc.kind == "ambiguous":
            raise Refused(t("settings.costs.ambiguous", what=what, typed=shown(text))) from exc
        raise bad from exc
    if not 0 < value <= Decimal(str(MAX_AMOUNT)):
        raise bad
    return float(value)


def _set(edits: list[Edit], path: tuple[str | int, ...], old: Any, new: Any) -> None:
    if old != new:
        edits.append(Set(path, new))


def _provider_edits(ctx: Context) -> list[Edit]:
    choices = provider_choices(ctx.config)
    value = one(ctx.fields, "choice") or ""
    if not value.isdigit() or not value.isascii() or len(value) > 3 or int(value) >= len(choices):
        raise Malformed("choice")
    chosen = choices[int(value)]
    edits: list[Edit] = []
    _set(edits, ("provider", "name"), ctx.config.provider.name, chosen.name)
    _set(edits, ("provider", "model"), ctx.config.provider.model, chosen.model)
    return edits


def _reading_edits(ctx: Context) -> list[Edit]:
    config, fields = ctx.config, ctx.fields
    edits: list[Edit] = []
    _set(edits, ("vision", "enabled"), config.vision.enabled, flag(fields, "vision"))
    _set(edits, ("ocr", "enabled"), config.ocr.enabled, flag(fields, "ocr"))
    _set(
        edits,
        ("search", "semantic", "enabled"),
        config.search.semantic.enabled,
        flag(fields, "semantic"),
    )
    return edits


def _duplicates_edits(ctx: Context) -> list[Edit]:
    value = one(ctx.fields, "duplicates")
    if value not in ("move", "leave"):
        raise Malformed("duplicates")
    edits: list[Edit] = []
    _set(edits, ("duplicates",), ctx.config.duplicates, value)
    return edits


def _costs_edits(ctx: Context) -> list[Edit]:
    config, fields = ctx.config, ctx.fields
    mode = one(fields, "per_day")
    if mode not in ("default", "none", "amount"):
        raise Malformed("per_day")
    edits: list[Edit] = []
    current = config.limits.max_cost_usd_per_run
    per_run_text = (one(fields, "per_run", required=False) or "").strip()
    if not as_shown(per_run_text, current):  # as shown: left alone, whatever its digits
        what = t("settings.costs.what_run")
        per_run = None if not per_run_text else amount(per_run_text, what)
        _set(edits, ("limits", "max_cost_usd_per_run"), current, per_run)
    limits = ctx.raw.get("limits")
    written = isinstance(limits, dict) and "max_cost_usd_per_day" in limits
    old = limits.get("max_cost_usd_per_day") if isinstance(limits, dict) else None
    if mode == "default":
        if written:
            edits.append(Delete(("limits", "max_cost_usd_per_day")))
    elif mode == "none":
        if not written or old is not None:
            edits.append(Set(("limits", "max_cost_usd_per_day"), None))
    else:
        text = (one(fields, "day_amount", required=False) or "").strip()
        if written and old is not None and as_shown(text, old):
            return edits
        day = amount(text, t("settings.costs.what_day"))
        if not written or old != day:
            edits.append(Set(("limits", "max_cost_usd_per_day"), day))
    return edits


def _notifications_edits(ctx: Context) -> list[Edit]:
    config, fields = ctx.config, ctx.fields
    edits: list[Edit] = []
    _set(edits, ("summary", "notify"), config.summary.notify, flag(fields, "notify"))
    return edits


def category_entry(category: Category) -> dict[str, Any]:
    """A category as the file holds it: only what differs from the defaults."""
    entry: dict[str, Any] = {"name": category.name}
    if category.hint is not None:
        entry["hint"] = category.hint
    if not category.rename:
        entry["rename"] = False
    if category.layout is not None:
        entry["layout"] = category.layout
    return entry


def _language_edits(ctx: Context) -> list[Edit]:
    """The language, with what it brought written in the file first: switching it never
    moves the library or renames a folder or a category."""
    raw, config = ctx.raw, ctx.config
    value = one(ctx.fields, "language")
    if value not in LOCALES:
        raise Malformed("language")
    if value == config.language:
        return []
    edits: list[Edit] = []
    implicit: dict[str, Any] = {
        "output_root": display_path(config.output_root),
        "review_folder": config.review_folder,
        "duplicates_folder": config.duplicates_folder,
        "categories": [category_entry(c) for c in config.categories],
    }
    for key, current in implicit.items():
        if key not in raw:
            edits.append(Set((key,), current))
    ocr = raw.get("ocr")
    if not (isinstance(ocr, dict) and "languages" in ocr):
        edits.append(Set(("ocr", "languages"), list(config.ocr.languages)))
    edits.append(Set(("language",), value))
    return edits


IMPLICIT = frozenset({"output_root", "review_folder", "duplicates_folder", "categories"})
"""What a change of language writes in the file when it is not there (``_language_edits``)."""


def _under(language: list[Edit], others: list[Edit]) -> list[Edit]:
    """The language's edits, less an implicit value another section of the same Save
    already writes: that section writes the key whole, built on the same values (the
    categories as they are, with its changes on top), so its value is the one to keep.
    Two edits of one key are otherwise refused (``config_edit``): never one dropped."""
    written = {edit.path[0] for edit in others}
    return [
        edit
        for edit in language
        if not (
            isinstance(edit, Set)
            and len(edit.path) == 1
            and edit.path[0] in IMPLICIT
            and edit.path[0] in written
        )
    ]


def _layout_choice(fields: Fields, current: str | None) -> str | None:
    key = one(fields, "layout")
    if key == "keep" and current is not None:
        return current
    for name, value, _ in LAYOUTS:
        if name == key:
            return value
    raise Malformed("layout")


def _category(config: Config, fields: Fields) -> tuple[int, Category]:
    name = one(fields, "category")
    for i, category in enumerate(config.categories):
        if category.name == name:
            return i, category
    raise Refused(STALE)


def _holds_files(config: Config, name: str) -> Msg | None:
    """Why category ``name`` holds files, or ``None`` when renaming it moves nothing. A
    folder that cannot be read is taken to hold some."""
    for entry in config.inputs:
        if entry.category == name:
            return t("settings.holds.input", path=shown(display_path(entry.path)))
    count = 0
    if config.database.exists():
        try:
            with read_index(config) as store:
                count = store.files_in_category(name)
        except Unreadable as exc:
            raise Refused(t("settings.holds.index_error", problem=_exc_text(exc))) from exc
    if count:
        return t("settings.holds.index", count=count)
    folder = config.output_root / name
    try:
        if folder.is_dir() and any(p.name != ".DS_Store" for p in folder.iterdir()):
            return t("settings.holds.not_empty")
    except OSError:
        return t("settings.holds.unreadable")
    return None


def categories_edit(raw: dict[str, Any], config: Config, edits: list[Edit]) -> list[Edit]:
    """``edits`` to ``categories`` as asked when the file lists them; when they come from
    the language, the whole list is written with the change made."""
    if not edits or isinstance(raw.get("categories"), list):
        return edits
    entries = [category_entry(c) for c in config.categories]
    return [
        Set(("categories",), config_edit.apply_data({"categories": entries}, edits)["categories"])
    ]


def new_category(fields: Fields) -> list[Edit]:
    """The new category the page's form names (``new.*``), or none when it has no name:
    an empty "Add a category" is not a change."""
    name = field(fields, "new.name", MAX_NAME, t("settings.what.name"))
    hint = field(fields, "new.hint", MAX_HINT, t("settings.what.hint"))
    if not name:
        if hint:
            raise Refused(t("settings.category.needs_name"))
        return []
    entry: dict[str, Any] = {"name": name}
    if hint:
        entry["hint"] = hint
    if not flag(fields, "new.rename"):
        entry["rename"] = False
    layout_value = _layout_choice({"layout": fields.get("new.layout", [])}, None)
    if layout_value is not None:
        entry["layout"] = layout_value
    return [Append(("categories",), entry)]


def _category_edit(ctx: Context, i: int, prefix: str) -> list[Edit]:
    """Category ``i`` as the form has it (``<prefix><field>``): its edits, made at its
    place in the list. The form names the category again; another name is a stale page."""
    fields = {k[len(prefix) :]: v for k, v in ctx.fields.items() if k.startswith(prefix)}
    category = ctx.config.categories[i]
    if one(fields, "category") != category.name:
        raise Refused(STALE)
    name = field(fields, "name", MAX_NAME, t("settings.what.name"))
    if not name:  # emptied on the page (no "required": its panel may be closed)
        raise Refused(t("settings.category.needs_name_of", name=shown(category.name)))
    hint: str | None = category.hint
    if flag(fields, "hint_field") and editable_hint(category.hint):
        typed = field(fields, "hint", MAX_HINT, t("settings.what.hint"))
        if typed != browser_text(category.hint or ""):
            hint = typed or None
    rename = flag(fields, "rename")
    layout_value = _layout_choice(fields, category.layout)
    if name != category.name and (why := _holds_files(ctx.config, category.name)):
        raise Refused(
            t(
                "settings.category.not_renamed",
                name=shown(category.name),
                why=why,
                command=command(ctx.path, "reprocess", "--rename-category", category.name, name),
            )
        )
    edits: list[Edit] = []
    base = ("categories", i)
    _set(edits, (*base, "name"), category.name, name)
    if hint != category.hint:
        edits.append(Set((*base, "hint"), hint) if hint else Delete((*base, "hint")))
    if rename != category.rename:
        edits.append(Set((*base, "rename"), rename))
    if layout_value != category.layout:
        edits.append(
            Set((*base, "layout"), layout_value) if layout_value else Delete((*base, "layout"))
        )
    return edits


def _categories_values(ctx: Context) -> list[Edit]:
    """Every category's fields and the new one, as one change to the list: two names the
    same once changed are refused (the parser would refuse the file)."""
    edits: list[Edit] = []
    for i in range(len(ctx.config.categories)):
        edits += _category_edit(ctx, i, f"cat.{i}.")
    edits += new_category(ctx.fields)
    return categories_edit(ctx.raw, ctx.config, edits)


def _naming_edits(ctx: Context) -> list[Edit]:
    """Keep every file's name (``naming.keep_original``), above the categories."""
    edits: list[Edit] = []
    keep = flag(ctx.fields, "keep_names")
    _set(edits, ("naming", "keep_original"), ctx.config.naming.keep_original, keep)
    return edits


def _category_remove(ctx: Context) -> list[Edit]:
    if set(ctx.fields) - {"csrf", "pin", "category"}:
        raise Malformed("fields")
    i, category = _category(ctx.config, ctx.fields)
    if len(ctx.config.categories) == 1:
        raise Refused(t("settings.category.last"))
    if why := _holds_files(ctx.config, category.name):
        raise Refused(
            t(
                "settings.category.not_removed",
                name=shown(category.name),
                why=why,
                command=command(ctx.path, "reprocess", "--remove-category", category.name),
            )
        )
    return categories_edit(ctx.raw, ctx.config, [Delete(("categories", i))])


def _input_add(ctx: Context) -> list[Edit]:
    if set(ctx.fields) - {"csrf", "pin", "folder"}:
        raise Malformed("fields")
    key = one(ctx.fields, "folder")
    found = next((c for c in candidates() if c.key == key), None)
    if found is None:
        raise Malformed("folder")
    why = folder_problem(found.path, ctx.config)
    if why is not None:
        raise Refused(t("settings.inputs.not_added", folder=found.label, why=why))
    if isinstance(ctx.raw.get("inputs"), list):
        return [Append(("inputs",), found.entry)]
    return [Set(("inputs",), [display_path(p) for p in ctx.config.input_paths] + [found.entry])]


def _input_remove(ctx: Context) -> list[Edit]:
    if set(ctx.fields) - {"csrf", "pin", "index"}:
        raise Malformed("fields")
    value = one(ctx.fields, "index") or ""
    if not value.isdigit() or not value.isascii() or len(value) > 3:
        raise Malformed("index")
    if int(value) >= len(ctx.config.inputs):
        raise Malformed("index")
    if len(ctx.config.inputs) == 1 or not isinstance(ctx.raw.get("inputs"), list):
        raise Refused(t("settings.inputs.last"))
    return [Delete(("inputs", int(value)))]


Change = Callable[[Config, Path, "Fields"], tuple[Outcome, Config | None]]
"""A settings change: the running configuration, the file, the form."""
Builder = Callable[[Context], list[Edit]]
VALUES: tuple[tuple[str, Builder], ...] = (
    ("provider", _provider_edits),
    ("reading", _reading_edits),
    ("inputs", _duplicates_edits),
    ("categories", _naming_edits),
    ("categories", _categories_values),
    ("costs", _costs_edits),
    ("notifications", _notifications_edits),
    ("language", _language_edits),
)
"""What the page's one form holds, section by section (the schedule apart: it also asks
launchd), each building its edits from the form; the order is the page's."""
ACTIONS: dict[str, tuple[str, Builder]] = {
    "category-remove": ("categories", _category_remove),
    "input-add": ("inputs", _input_add),
    "input-remove": ("inputs", _input_remove),
}
"""What is an action rather than a value: each its own form, route and outcome."""
_SINGLE = frozenset(
    {"csrf", "pin", "schedule", "mode", "time", "takeover", "choice", "vision", "ocr", "semantic",
     "duplicates", "keep_names", "per_run", "per_day", "day_amount", "notify",
     "language", "new.name", "new.hint", "new.layout", "new.rename"}
)  # fmt: skip
_PER_CATEGORY = frozenset({"category", "name", "hint", "hint_field", "layout", "rename"})
_SECRET = frozenset({"csrf", "pin"})
"""Never given back to the page in a refused form's values."""


def known_fields(fields: Fields, config: Config) -> None:
    """The page's form and nothing else: a field it never sends, or one it sends once
    sent twice, is a form from somewhere else (400)."""
    for name, values in fields.items():
        if len(values) != 1:
            raise Malformed(name)
        if name in _SINGLE:
            continue
        head, _, rest = name.partition(".")
        index, _, part = rest.partition(".")
        if (
            head != "cat"
            or not index.isascii()
            or not index.isdigit()
            or len(index) > 3
            or int(index) >= len(config.categories)
            or part not in _PER_CATEGORY
        ):
            raise Malformed(name)


def _kept(fields: Fields) -> tuple[tuple[str, str], ...]:
    """What a refused Save gives back to the page: every value typed, never the token."""
    return tuple((k, v) for k, values in fields.items() if k not in _SECRET for v in values)


@dataclass(frozen=True, slots=True)
class Launchd:
    """What the Save asks of launchd once the file is written: ``off`` removes the
    agents, a mode installs them for this file."""

    mode: str
    time: str
    token: str = ""
    """launchd's state as the page showed it (``Shown.token``): checked again right
    before launchd is asked (``flib schedule`` takes no lock)."""


def _schedule_values(
    ctx: Context, running: Config, path: Path
) -> tuple[list[Edit], Launchd | None]:
    """The schedule's part of a Save. Unchanged (the mode and time as the page showed
    them): nothing, launchd untouched. Changed: the mode and time for the file (``off``
    is launchd's only, as ``flib schedule --remove``), and what to ask of launchd after
    the write. Agents another configuration file installed change only with the box
    ticked: never silently."""
    fields, config = ctx.fields, ctx.config
    token = one(fields, "schedule")
    if token == UNREADABLE:  # the page had no schedule to change: launchd is left alone
        if {"mode", "time", "takeover"} & set(fields):
            raise Malformed("mode")
        return [], None
    now = shown_schedule(path, config, probe=False)
    if token != now.token:  # launchd changed since the page was shown, or is unreadable
        raise Refused(t("settings.schedule.stale"))
    mode = one(fields, "mode")
    if mode not in SCHEDULE_MODES:
        raise Malformed("mode")
    takeover = flag(fields, "takeover")
    at = (one(fields, "time", required=False) or "").strip()
    current, shown_at, other = now.mode, now.time, now.other
    when = config.schedule.time
    if mode in ("daily", "both"):
        try:
            if not at.isascii():
                raise ValueError(at)
            when = ScheduleConfig(time=at).time
        except ValueError as exc:
            raise Refused(t("settings.schedule.bad_time")) from exc
    if mode == current and (mode in ("off", "watch") or when == shown_at):
        return [], None
    if other is not None and not takeover:
        raise Refused(t("settings.other_schedule", other=shown(display_path(other))))
    if mode == "off":
        return [], Launchd("off", when, now.token)
    edits: list[Edit] = []
    written = ctx.raw.get("schedule")
    if config.schedule.mode != mode or not (isinstance(written, dict) and "mode" in written):
        edits.append(Set(("schedule", "mode"), mode))
    _set(edits, ("schedule", "time"), config.schedule.time, when)
    return edits, Launchd(mode, when, now.token)


def save(running: Config, path: Path, fields: Fields) -> tuple[Outcome, Config | None]:
    """The page's one Save: every section's values, written together or not at all.

    Under the lock, against the file as the page showed it (its pin): each section
    builds its edits; any refusal anywhere is collected, and if there is one nothing
    is written: the page comes back with each problem in its section, a summary at the
    top, and everything as typed. Else ONE text edit of the file with every change
    (checked: it must parse to the old data with exactly these changes), ONE backup,
    ONE list of what changed, ONE Restore step. Then, once, launchd is brought in line
    with the schedule: a refusal there is said, and never undoes or hides what was
    saved. ``running``: the configuration the server uses (its database is locked)."""
    pin = a_pin(fields)
    try:
        return _save(running, path, fields, pin)
    except Refused as exc:
        # Refused as a whole (a run holds the lock, the file changed since, the write
        # failed): what was typed goes back with the pin it was typed against. Over the
        # same file the page shows it again, as unsaved; over a changed one it lists it
        # (``settings_page``). Never a page of typed work lost without a word.
        return dataclasses.replace(exc.outcome, error=True, form=_kept(fields), pin=pin), None


def _save(running: Config, path: Path, fields: Fields, pin: str) -> tuple[Outcome, Config | None]:
    with locked(running):
        snap, raw, config = _current(path, pin)
        known_fields(fields, config)
        ctx = Context(raw, config, fields, path)
        edits: list[Edit] = []
        errors: list[tuple[str, str]] = []
        launchd: Launchd | None = None
        try:
            schedule_edits, launchd = _schedule_values(ctx, running, path)
            edits += schedule_edits
        except Refused as exc:
            errors.append(("schedule", exc.outcome.text))
        for anchor, builder in VALUES:
            try:
                made = builder(ctx)
            except Refused as exc:
                errors.append((anchor, exc.outcome.text))
                continue
            if anchor == "language":
                made = _under(made, edits)
            edits += made
        ready = None
        if not errors and edits:
            try:
                ready = prepare(snap, edits, running)
            except Unsaved as exc:  # a value the parser refuses: said where it is set
                errors += [(where, exc.outcome.text) for where in exc.sections]
        if errors:
            return _refused(errors, fields, snap.pin), None
        saved = None
        if ready is not None:  # ONE write: one backup, everything changed at once
            write_file(snap.path, snap.data, ready.text)
            saved = Saved(ready.config, tuple(diff(raw, ready.raw, snap.config, ready.config)))
        if saved is None and launchd is None:
            return Outcome(NOTHING), None
        before = config
        config = saved.config if saved is not None else config
        items = list(saved.changes) if saved is not None else []
        if launchd is None:
            return Outcome(t("settings.saved"), items=tuple(items), restore=True), config
        if shown_schedule(path, before, probe=False).token != launchd.token:
            # launchd changed while the file was written (``flib schedule`` in Terminal):
            # the settings stay saved; the schedule is not touched, and that is said.
            if saved is None:
                raise Refused(t("settings.schedule.stale"))
            text = t("settings.schedule.changed_meanwhile")
            return Outcome(text, error=True, items=tuple(items), restore=True), config
        return _launchd(path, config, launchd, items, saved is not None)


def _refused(errors: list[tuple[str, str]], fields: Fields, pin: str) -> Outcome:
    """Nothing was written: why, each problem by its section, every value typed, and the
    file's pin they were typed against (``pin``): shown again only over that file."""
    return Outcome(
        t("settings.not_saved_any", count=len(errors)),
        error=True,
        errors=tuple(errors),
        form=_kept(fields),
        pin=pin,
    )


def _launchd(
    path: Path, config: Config, launchd: Launchd, items: list[Item], saved: bool
) -> tuple[Outcome, Config | None]:
    """The schedule asked of launchd, after the file is written. What was saved stays
    saved and is said, whatever launchd answers."""
    try:
        if launchd.mode == "off":
            scheduler.remove()
            notifier.remove()
        else:
            scheduler.install_for(path, config, launchd.time, launchd.mode)
    except (scheduler.ScheduleError, OSError):
        if launchd.mode == "off":
            removed = "remove_failed_saved" if saved else "remove_failed"
            text = t(f"settings.schedule.{removed}")
        else:
            refused = "settings.schedule.refused_saved" if saved else "settings.schedule.refused"
            text = t(refused, now=schedule_now())
        outcome = Outcome(text, error=True, items=tuple(items), restore=saved)
        return outcome, config if saved else None
    if launchd.mode == "off":
        done = t("settings.schedule.off")
    else:
        done = _scheduled(launchd.mode, launchd.time, config)
        items += [Item(t("settings.note"), note) for note in schedule_notes(config)]
    if saved:
        items.insert(0, Item(t("settings.schedule.name"), done))
        return Outcome(t("settings.saved"), items=tuple(items), restore=True), config
    return Outcome(done, items=tuple(items)), None


def action(name: str) -> Change:
    """An action's own form (``/settings/<name>``): one change, its own outcome, shown in
    its section; refused with what was typed."""
    anchor, builder = ACTIONS[name]

    def do(running: Config, path: Path, fields: Fields) -> tuple[Outcome, Config | None]:
        pin = a_pin(fields)
        try:
            with locked(running):
                snap, raw, config = _current(path, pin)
                edits = builder(Context(raw, config, fields, path))
                if not edits:
                    return Outcome(NOTHING, anchor=anchor), None
                saved = commit(snap, raw, edits, running)
        except Refused as exc:
            kept = tuple((k, v[0]) for k, v in fields.items() if k not in _SECRET and len(v) == 1)
            exc.outcome = dataclasses.replace(exc.outcome, anchor=anchor, form=kept)
            raise
        notes = list(saved.changes)
        if name.startswith("input-"):
            notes += _refresh_watch(path, saved.config)
        outcome = Outcome(t("settings.saved"), items=tuple(notes), anchor=anchor, restore=True)
        return outcome, saved.config

    return do


def after_change(old: Config, new: Config, path: Path) -> list[Item]:
    """What follows a saved change, run once the server already uses ``new``: a change of
    language rebuilds the menu bar item (#126). Never raises: the change is saved."""
    if new.language == old.language:
        return []
    return refresh_menu(path)


def refresh_menu(path: Path) -> list[Item]:
    """After a change of language, the menu bar item's fixed entries follow (#126): they
    are put in the app when it is built, so it is rebuilt (``flib menu --refresh``).
    Only when it is installed for this configuration file. Whatever goes wrong (a tool,
    a bundle it cannot read) is said, never raised: the settings are already saved."""
    try:
        target = menubar.read_target() if menubar.installed() else None
        if target is None or not same_place(target.config, path):
            return []
        menubar.refresh()
    except Exception as exc:  # the menu is a convenience: it never fails a saved change
        log.warning("menu bar not rebuilt after a change of language: %s", type(exc).__name__)
        return [Item(t("settings.menu.name"), t("settings.menu.failed"))]
    return [Item(t("settings.menu.name"), t("settings.menu.done"))]


def _refresh_watch(path: Path, config: Config) -> list[Item]:
    """After the inputs change, watch mode watches the new ones (``flib schedule
    --refresh``): launchd's folders are fixed when the agent is installed. Only for
    agents of this file: another file's schedule is never taken over silently."""
    try:
        state = scheduler.status()
        if not state.installed or not state.watch_paths:
            return []
        if other_schedule(path) is not None:
            return [Item(t("settings.watch.name"), t("settings.watch.other"))]
        scheduler.install_for(
            path, config, state.time or config.schedule.time, state.mode or "watch"
        )
    except UNREADABLE_STATE:
        return [Item(t("settings.watch.name"), t("settings.watch.failed"))]
    return [Item(t("settings.watch.name"), t("settings.watch.done"))]


# --- the schedule ----------------------------------------------------------------------


def schedule_now() -> Msg:
    """What launchd has now: loaded, or only written (installed but not loaded)."""
    try:
        state = scheduler.status()
    except UNREADABLE_STATE:
        return t("settings.now.unreadable")
    if not state.installed:
        return t("settings.now.none")
    mode: Msg | str = (
        t(f"settings.mode.{state.mode}") if state.mode in SCHEDULE_MODES[1:] else str(state.mode)
    )
    what = t("settings.now.what_at", mode=mode, time=state.time) if state.time else mode
    if state.loaded:
        return t("settings.now.loaded", what=what)
    return t("settings.now.written", what=what)


def _scheduled(mode: str, when: str, config: Config) -> Msg:
    if mode == "daily":
        return t("settings.scheduled.daily", time=when)
    if mode == "both":
        return t("settings.scheduled.both", count=len(config.inputs), time=when)
    return t("settings.scheduled.watch", count=len(config.inputs))


def schedule_notes(config: Config) -> list[Msg]:
    """What ``flib schedule`` would warn about, without asking anything."""
    notes = []
    if not scheduler.is_installed_tool():
        notes.append(t("settings.notes.dev"))
    spec = credentials.key_spec(config.provider)
    if spec is not None:
        source = credentials.key_source(config.provider, spec)
        if source == "none" and spec.provider == "anthropic":
            notes.append(t("settings.notes.no_key"))
        elif source == "environment":
            notes.append(t("settings.notes.env_key"))
    if config.provider.name == "claude-code":
        from file_librarian.providers import claude_code

        if claude_code.find_claude(config.provider, search_path=scheduler.SAFE_PATH) is None:
            notes.append(t("settings.notes.claude"))
    problem = notifier.ensure()
    if problem is not None:
        notes.append(t("settings.notes.notifier"))
    if (warning := no_prices(config)) is not None:
        notes.append(warning)
    notes.append(t("settings.notes.doctor"))
    return notes


# --- restore ---------------------------------------------------------------------------


def restore_page(path: Path | None, csrf: str, query: str) -> Page:
    query_params(query, frozenset())  # it takes nothing
    parts: list[Markup | None] = [el("h1", t("settings.restore.title"))]
    back = el("p", el("a", t("settings.back"), href="/settings", class_="button"))
    title = t("settings.restore.short")
    if path is None:
        parts += [message(NO_PATH), back]
        return HTTPStatus.OK, layout(title, "settings", _card(parts), csrf)
    found = config_edit.backups(path)
    if not found:
        parts += [message(t("settings.restore.none")), back]
        return HTTPStatus.OK, layout(title, "settings", _card(parts), csrf)
    latest = found[0]
    now, then = read(path), read(latest)
    if then.config is None:
        problem = _value(then.problem)
        parts += [message(t("settings.restore.unusable", problem=problem), error=True), back]
        return HTTPStatus.OK, layout(title, "settings", _card(parts), csrf)
    changes = diff(now.raw or {}, then.raw or {}, now.config, then.config)
    parts += [
        el("p", t("settings.restore.lead", stamp=_stamp(latest, path)), class_="lead"),
        message(t("settings.restore.warning"), error=True),
        el(
            "ul",
            *(el("li", el("strong", _text_of(i.name)), ": ", prose(i.text)) for i in changes),
            class_="moves",
            aria_label=t("settings.restore.what"),
        )
        if changes
        else message(t("settings.restore.same")),
        el(
            "form",
            csrf_field(csrf),
            el("input", type="hidden", name="pin", value=now.pin),
            el("input", type="hidden", name="backup", value=config_edit.pin(then.data)),
            el("a", t("common.cancel"), href="/settings", class_="button"),
            el("button", t("settings.restore.button"), type="submit", class_="primary"),
            method="post",
            action="/settings/restore",
            class_="confirm",
        ),
    ]
    return HTTPStatus.OK, layout(title, "settings", _card(parts), csrf)


def _stamp(backup: Path, path: Path) -> Msg | str:
    """When a backup was made, in local time (``formats.moment``)."""
    found = config_edit.stamp_of(path, backup)
    if found is None:  # pragma: no cover - backups() lists only stamped names
        return t("settings.restore.earlier")
    moment = datetime.strptime(found[0], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
    return formats.moment(moment.astimezone())


def restore(running: Config, path: Path, fields: Fields) -> tuple[Outcome, Config | None]:
    pin = a_pin(fields)
    wanted = one(fields, "backup") or ""
    if len(wanted) != config_edit.PIN_LENGTH or not all(c in "0123456789abcdef" for c in wanted):
        raise Malformed("backup")
    with locked(running):
        snap = read(path)
        if snap.pin != pin:
            raise Refused(STALE)
        found = config_edit.backups(path)
        then = read(found[0]) if found else None
        if then is None or config_edit.pin(then.data) != wanted:
            raise Refused(t("settings.restore.changed"))
        if then.config is None:
            raise Refused(t("settings.restore.backup_unusable", problem=_value(then.problem)))
        if then.config.database != running.database:
            raise Refused(OTHER_DATABASE)
        write_file(path, snap.data, then.text)
    items = diff(snap.raw or {}, then.raw or {}, snap.config, then.config)
    outcome = Outcome(t("settings.restore.done"), items=tuple(items), restore=True)
    return outcome, then.config


# --- open in an editor -----------------------------------------------------------------


def open_in_editor(path: Path | None, program: str, runner: Callable[[list[str]], int]) -> Outcome:
    """``open -t`` on the configuration file (the server's own path, never one from the
    page): an outcome for the page either way."""

    def refused(text: Msg) -> Outcome:
        return Outcome(text, error=True, anchor="file")

    if path is None:
        return refused(NO_PATH)
    try:
        info = path.stat()
    except OSError:
        return refused(t("settings.file.missing"))
    if not stat.S_ISREG(info.st_mode):
        return refused(t("settings.file.not_plain"))
    try:
        code = runner([program, "-t", "--", str(path)])
    except (OSError, subprocess.SubprocessError):
        code = -1
    if code != 0:
        return refused(t("settings.file.open_failed"))
    return Outcome(t("settings.file.opened"), anchor="file")


def _above(folder: Path) -> str:
    """The folder on the way to ``folder`` another account could replace, or ``""``."""
    found = changeable_above(folder)
    return "" if found is None else str(found)
