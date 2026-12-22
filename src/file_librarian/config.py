"""Configuration: one YAML file, validated at startup.

An invalid configuration aborts the run before any file is touched. Every
section mirrors a block of ``config.example.yaml``; keep the two in sync.

This module is the first line of the project's main safety rule: files only
ever move into folders under ``output_root``. Folder names and the naming
pattern are therefore validated strictly here, so later stages can rely on
them; the planner still checks every destination again.
"""

from __future__ import annotations

import functools
import ipaddress
import os
import re
import string
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal, get_args
from urllib.parse import urlsplit

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from file_librarian.i18n import Msg, english, t
from file_librarian.i18n.core import refusal
from file_librarian.locales import DEFAULT_LANGUAGE, LOCALES, Language

APP_NAME = "file-librarian"
CONFIG_ENV_VAR = "FLIB_CONFIG"

NAMING_PLACEHOLDERS = frozenset({"date", "subject"})
# Every provider name a configuration may use. Kept here, not imported from
# providers/, so config does not depend on provider code; a test keeps the two in step.
PROVIDER_NAMES = frozenset(
    {"anthropic", "fake", "by-type", "claude-code", "ollama", "openai-compat"}
)
BY_TYPE = "by-type"
"""The provider that files by extension, with no AI (``providers/by_type.py``)."""
NO_MODEL = "none"
"""``provider.model`` with ``by-type``, which has none: filled in when left out."""

OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
"""Ollama on this Mac, by its IPv4 address: ``localhost`` can resolve to ``::1`` first,
where Ollama does not listen by default and another account could."""
"""Ollama's OpenAI-compatible endpoint on this Mac, the ``ollama`` provider's default."""
DEFAULT_EMBEDDING_MODEL = "embeddinggemma"
"""Semantic search's default model: small (about 600 MB), multilingual, 768 dimensions."""

Fraction = Annotated[float, Field(ge=0.0, le=1.0)]
PositiveInt = Annotated[int, Field(gt=0)]


class ConfigError(Exception):
    """The configuration file is missing, unreadable or invalid.

    ``str(exc)`` is English, as it always was (the Settings page reads its lines);
    ``text()`` says it in the language in use (#141), for the command line.
    ``problems`` holds each refused field and why, when the parser refused values."""

    def __init__(self, message: str, problems: list[tuple[str, object]] | None = None) -> None:
        super().__init__(english(message))
        self.message = message
        self.problems = problems or []
        self.public: list[str] = []
        """For refused values: each problem's place and kind, nothing the person typed
        (what ``flib doctor`` prints)."""
        self.not_yaml = False
        """The file is not valid YAML: the parser's message quotes the file, so
        ``flib doctor`` says only where (``yaml_mark``)."""
        self.yaml_mark: tuple[int, int] | None = None
        """Where the YAML is broken: (line, column), counted from 1."""

    def text(self) -> str:
        if not self.problems:
            return self.message.text() if isinstance(self.message, Msg) else self.message
        lines = [t("term.config.invalid").text()]
        lines += [t("term.config.problem", where=w, why=why).text() for w, why in self.problems]
        return "\n".join(lines)


def folder_key(name: str) -> str:
    """How macOS compares names on a default (case-insensitive) APFS volume."""
    return unicodedata.normalize("NFC", name).casefold()


NAME_PUNCTUATION = frozenset("-&'+(),")
"""The ASCII punctuation a category name that did not come from a person typing it (the
model's suggestion, an existing folder's name) may hold, besides single spaces."""
ASCII_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _allowed_in_name(c: str) -> bool:
    """One character of such a name: by an allow-list, never a deny-list. A letter only
    when it is an ASCII letter, or one with accents on it: its decomposed form (NFD) is
    an ASCII letter followed by combining marks only (ç ã é ú ü ñ pass: Saúde, Educação,
    Café). Every other letter is refused, also Latin ones that look like another (the
    dotless i, the long s, the Latin iota, the f with a hook, the d and o with a stroke,
    eth, kra) and those that are no ASCII letter with an accent (ß, æ, œ, ĳ): such a name
    can still be typed on the Settings page."""
    if c in NAME_PUNCTUATION or c == " " or "0" <= c <= "9":
        return True
    decomposed = unicodedata.normalize("NFD", c)
    return decomposed[0] in ASCII_LETTERS and all(unicodedata.combining(m) for m in decomposed[1:])


def plain_name(name: str) -> bool:
    """A category name a person reads as what it is: only ASCII letters (with accents or
    not), ASCII digits, single spaces and ``- & ' + ( ) ,``, starting with a letter or
    digit and ending with one or a closing parenthesis. Nothing invisible,
    blank-rendering, of another script or of a look-alike letter can pass, by
    construction. For names no person typed: the model's suggestion (Review) and an
    existing folder's (``flib init``)."""
    if not name or not all(_allowed_in_name(c) for c in name) or "  " in name:
        return False
    return name[0].isalnum() and (name[-1].isalnum() or name[-1] == ")")


LOOK_ALIKE = str.maketrans({"0": "o", "1": "l", "i": "l"})
"""Characters a reader takes for one another once case is folded: ``0``/``o``, and
``1``/``I``/``l`` (``i``, since ``I`` folds to it): ``0ther``, ``BiIls`` and ``Bi11s``
are twins of ``Other`` and ``Bills``."""


def look_alike_key(name: str) -> str:
    """How alike two names look to a person: compatibility forms folded, accents dropped,
    case folded, every space and punctuation mark dropped, and the digits and letters a
    reader confuses made one (``LOOK_ALIKE``): ``Finance.``, ``Fin ance``, ``Finança``,
    ``F1nance`` and ``0ther`` are all twins of a category spelled the plain way. Two
    names with the same key are never both categories when one was not typed."""
    decomposed = unicodedata.normalize("NFKD", name)
    kept = "".join(c for c in decomposed if c.isalnum() and not unicodedata.combining(c))
    return kept.casefold().translate(LOOK_ALIKE)


PACKAGE_SUFFIXES = frozenset(
    {
        ".app", ".appex", ".bundle", ".component", ".dext", ".framework", ".kext",
        ".mdimporter", ".mpkg", ".photoslibrary", ".pkg", ".plugin", ".prefpane",
        ".qlgenerator", ".rtfd", ".saver", ".scptd", ".sparsebundle", ".systemextension",
        ".workflow", ".xpc",
    }
)  # fmt: skip
"""Folder name endings of macOS bundle and package types Finder shows as one item (an
application, an installer, a plug-in, a library), hiding what is filed inside it. Only
the system's own types: an app's document packages (``.pages``, ``.key``) are left out,
as names such as "Work.pages" are more likely meant than harmful."""


def is_package_name(name: str) -> bool:
    """``name`` ends like a package or bundle (``.app``, ``.pkg``...), in any case."""
    dot = name.rfind(".")
    return dot > 0 and unicodedata.normalize("NFC", name[dot:]).casefold() in PACKAGE_SUFFIXES


def plain_folder_name(name: str) -> str:
    """``name`` with a package ending (``Acme.app``) made plain (``Acme app``), so the
    folder never shows in Finder as an application or package."""
    while is_package_name(name):
        dot = name.rfind(".")
        name = f"{name[:dot].rstrip(' .')} {name[dot + 1 :]}"
    return name


def package_names(config: Config) -> list[tuple[str, str]]:
    """Each folder name in ``config`` that ends like a package, as (option, name): a
    category, the review or duplicates folder, an input's fixed category, or a layout
    segment (filled with sample values). Warned about, never refused: the file worked
    before; the place a name is added refuses it (``Settings``)."""
    found: list[tuple[str, str]] = []
    for i, category in enumerate(config.categories):
        found.append((f"categories.{i}.name", category.name))
        for segment in layout_segments(category.layout or ""):
            found.append((f"categories.{i}.layout", segment.format(**_LAYOUT_SAMPLES)))
    found += [("review_folder", config.review_folder)]
    found += [("duplicates_folder", config.duplicates_folder)]
    for i, entry in enumerate(config.inputs):
        for segment in layout_segments(entry.layout or ""):
            found.append((f"inputs.{i}.layout", segment.format(**_LAYOUT_SAMPLES)))
    return [(where, name) for where, name in found if is_package_name(name)]


def _safe_folder_name(value: str) -> str:
    """A single path component that cannot escape or hide: no separators, no dot names.
    A package ending is only warned about (``package_names``): refusing it would stop
    a configuration that worked before; a name being added is refused where it is added."""
    value = unicodedata.normalize("NFC", value)
    if value != value.strip():
        raise ValueError(t("term.config.spaces"))
    if any(ch in value for ch in "/:\\"):
        raise ValueError(t("term.config.plain_folder"))
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise ValueError(t("term.config.control_or_invisible"))
    if value.startswith("."):
        raise ValueError(t("term.config.leading_dot"))
    return value


SafeFolderName = Annotated[
    str, Field(min_length=1, max_length=64), AfterValidator(_safe_folder_name)
]


def _normalize_path(value: Path) -> Path:
    path = Path(os.path.normpath(value.expanduser()))
    if not path.is_absolute():
        raise ValueError(t("term.config.absolute", value=str(value)))
    return path


AbsolutePath = Annotated[Path, AfterValidator(_normalize_path)]


def canonical(path: Path) -> Path:
    """The path as macOS sees it: symlinks resolved, case and Unicode form folded.

    Two spellings of the same folder (``~/downloads`` vs ``~/Downloads``, NFD vs
    NFC, through a symlink) give the same result. Use it only to compare paths.
    """
    real = _without_data_volume(Path(os.path.realpath(path)))
    return Path(*(folder_key(part) for part in real.parts))


_DATA_VOLUME = ("/", "system", "volumes", "data")
FIRMLINKS_FILE = Path("/usr/share/firmlinks")
_FIRMLINK_FALLBACK = (
    "Applications", "Library", "Users", "Volumes", "cores", "opt", "private", "usr/local",
    "usr/libexec/cups", "usr/share/snmp", "AppleInternal", "System/Library/Caches",
    "System/Library/Assets", "System/Library/PreinstalledAssets", "System/Library/AssetsV2",
    "System/Library/PreinstalledAssetsV2",
    "System/Library/CoreServices/CoreTypes.bundle/Contents/Library",
    "System/Library/Speech",
)  # fmt: skip


@functools.cache
def firmlinked_roots() -> tuple[tuple[str, ...], ...]:
    """The folders of the system volume that are firmlinks into the data volume, as
    folded path parts (``/usr/share/firmlinks``, else a built-in list)."""
    try:
        lines = FIRMLINKS_FILE.read_text(encoding="utf-8").splitlines()
        roots = [line.split("\t", 1)[0].strip().strip("/") for line in lines if line.strip()]
    except OSError:
        roots = []
    roots = [r for r in roots if r] or list(_FIRMLINK_FALLBACK)
    return tuple(tuple(folder_key(p) for p in r.split("/")) for r in roots)


def _without_data_volume(path: Path) -> Path:
    """``/System/Volumes/Data/Users/x`` is ``/Users/x``: macOS joins the two with a
    firmlink, which ``realpath`` does not resolve. Stripped whenever what follows is
    one of the firmlinked folders, whether or not the path exists."""
    parts = path.parts
    if len(parts) <= 4 or tuple(folder_key(p) for p in parts[:4]) != _DATA_VOLUME:
        return path
    rest = tuple(folder_key(p) for p in parts[4:])
    if any(rest[: len(root)] == root for root in firmlinked_roots()):
        return Path("/", *parts[4:])
    return path


def identity(path: Path) -> tuple[int, int] | None:
    """``path``'s device and inode, following links; ``None`` if it cannot be read."""
    return _identity(path)


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_dev, st.st_ino


def same_place(a: Path, b: Path) -> bool:
    """``a`` and ``b`` are the same folder: by path the way macOS compares it, or, when
    both exist, by device and inode (any other spelling: a firmlink, a hard link)."""
    if canonical(a) == canonical(b):
        return True
    ident = _identity(a)
    return ident is not None and ident == _identity(b)


def is_within(path: Path, folder: Path) -> bool:
    """``path`` is ``folder`` or inside it, comparing the way macOS does.

    Paths are compared first; then, when ``folder`` exists, ``path`` and each
    folder above it by device and inode, so no spelling of ``folder`` escapes.
    """
    a, b = canonical(path), canonical(folder)
    if a == b or a.is_relative_to(b):
        return True
    target = _identity(folder)
    if target is None:
        return False
    real = Path(os.path.realpath(path))
    return any(_identity(p) == target for p in (real, *real.parents))


class _Section(BaseModel):
    # Unknown keys are almost always typos; reject them instead of ignoring them.
    model_config = ConfigDict(extra="forbid", frozen=True)


def is_loopback_url(url: str) -> bool:
    """``url`` points at this Mac: ``localhost`` itself or a loopback address.

    Another ``.localhost`` name (``gpu.localhost``) is not taken for this Mac by
    its spelling: it goes to the system resolver like any name, which may
    answer anything. It counts as remote everywhere (proxy, rate limit, cost,
    "fully local", plain ``http://``).
    """
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


OLLAMA_CLOUD_HOST = "ollama.com"


def is_cloud_model(model: str) -> bool:
    """An Ollama cloud model (``gpt-oss:120b-cloud``, ``glm-4.6:cloud``): Ollama on this
    Mac answers for it, but it runs on ollama.com, so what it is sent leaves the Mac."""
    name = model.strip().lower()
    return name.endswith((":cloud", "-cloud"))


def stays_on_this_mac(url: str, model: str) -> bool:
    """A server on this Mac running ``model`` on this Mac: a loopback ``url`` and not an
    Ollama cloud model (which the local daemon forwards to ollama.com)."""
    return is_loopback_url(url) and not is_cloud_model(model)


def _check_url(value: str, option: str) -> str:
    """An http(s) URL with a host and nothing that could hide a secret or change the path."""
    value = value.strip()
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError as exc:
        raise ValueError(t("term.config.url_invalid", option=option, error=str(exc))) from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(t("term.config.url_scheme", option=option))
    if parts.username is not None or parts.password is not None:
        raise ValueError(t("term.config.url_credentials", option=option))
    if parts.query or parts.fragment:
        raise ValueError(t("term.config.url_query", option=option))
    return value.rstrip("/")


def _base_url(value: str) -> str:
    return _check_url(value, "provider.base_url")


def _semantic_base_url(value: str) -> str:
    return _check_url(value, "search.semantic.base_url")


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ProviderConfig(_Section):
    name: str = "anthropic"
    model: str = Field(min_length=1)
    max_chars_per_file: PositiveInt = 4000
    max_examples: Annotated[int, Field(ge=0, le=50)] = 10
    """Recent corrections sent with each request as examples (RF-29); ``0`` sends none."""
    requests_per_minute: PositiveInt = 30
    max_retries: Annotated[int, Field(ge=0)] = 3
    timeout_seconds: Annotated[float, Field(gt=0)] = 60.0
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    """How hard the model thinks. Classification is a simple task; ``low`` is plenty."""
    api_key_source: Literal["auto", "environment", "keychain", "env_file"] = "auto"
    """Where the API key comes from; ``auto`` tries environment, Keychain, then env_file."""
    env_file: AbsolutePath | None = None
    """A ``.env`` file with ``ANTHROPIC_API_KEY=...``, used by ``auto`` and ``env_file``."""
    command: AbsolutePath | None = None
    """The ``claude`` executable for the ``claude-code`` provider; found on PATH and in
    the usual install folders when unset."""
    base_url: Annotated[str, AfterValidator(_base_url)] | None = None
    """``openai-compat`` (required) and ``ollama``: the API root, the part before
    ``/chat/completions``. ``ollama`` defaults to ``OLLAMA_BASE_URL``."""
    api_key_env: str | None = None
    """``openai-compat``: the environment variable holding the key; unset, it is
    ``FLIB_OPENAI_COMPAT_API_KEY``."""
    price_input_per_mtok: Annotated[float, Field(ge=0)] = 0.0
    """``openai-compat`` and ``ollama``: US$ per million input tokens; ``0`` means
    unknown (or free), and then ``limits.max_cost_usd_per_run`` cannot stop a run."""
    price_output_per_mtok: Annotated[float, Field(ge=0)] = 0.0
    """US$ per million output tokens, like ``price_input_per_mtok``."""
    vision: bool = False
    """``openai-compat`` and ``ollama``: the model reads images, so with ``vision.enabled``
    they are sent to it. Scanned PDFs are never sent to these providers."""
    allow_key_over_http: bool = False
    """Send the API key to a plain ``http://`` address on another machine (the
    ``base_url`` of ``openai-compat`` and ``ollama``; for ``anthropic``, the
    ``ANTHROPIC_BASE_URL`` the SDK reads), where anyone on the network can read it (and
    the files). Off, such a request is refused before anything is sent."""

    @property
    def asks_ai(self) -> bool:
        """``False`` for ``by-type``: files are sorted by extension, so nothing is prepared
        for a model, sent, billed or named by one. Demo mode (``fake``) counts as asking:
        it stands in for an AI."""
        return self.name != BY_TYPE

    @property
    def cost_unknown(self) -> bool:
        """A remote ``openai-compat`` server with no prices configured: its calls cost
        something, but nothing can tell how much, so no cost cap can stop it."""
        if self.name != "openai-compat" or self.base_url is None:
            return False
        priced = self.price_input_per_mtok > 0 or self.price_output_per_mtok > 0
        return not priced and not stays_on_this_mac(self.base_url, self.model)

    @model_validator(mode="before")
    @classmethod
    def _ollama_default_url(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("name") == "ollama" and not data.get("base_url"):
            data = dict(data) | {"base_url": OLLAMA_BASE_URL}
        return data

    @model_validator(mode="before")
    @classmethod
    def _no_model_by_type(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("name") == BY_TYPE and data.get("model") is None:
            data = dict(data) | {"model": NO_MODEL}
        return data

    @model_validator(mode="after")
    def _openai_compat_needs_a_url(self) -> ProviderConfig:
        if self.name == "openai-compat" and self.base_url is None:
            raise ValueError(t("term.config.base_url_required"))
        return self

    @field_validator("api_key_env")
    @classmethod
    def _env_name(cls, value: str | None) -> str | None:
        if value is not None and not _ENV_NAME.fullmatch(value):
            raise ValueError(t("term.config.env_name", option="provider.api_key_env"))
        return value

    @field_validator("name")
    @classmethod
    def _known_provider(cls, value: str) -> str:
        known = PROVIDER_NAMES
        if value not in known:
            raise ValueError(
                t("term.config.unknown_provider", value=repr(value), known=", ".join(sorted(known)))
            )
        return value


DAY_CAP_RUNS = 3
DAY_FILES_RUNS = 5
"""Without ``limits.max_files_per_day``: how many ``max_files_per_run`` a day."""
"""Without ``limits.max_cost_usd_per_day``: how many per-run caps automatic runs get a day."""


MAX_HASH_BYTES = 32 * 1024**3
"""``limits.max_hash_bytes`` by default: 32 GiB."""


class LimitsConfig(_Section):
    max_files_per_run: PositiveInt = 200
    stable_seconds: Annotated[int, Field(ge=0)] = 60
    max_hash_bytes: PositiveInt = MAX_HASH_BYTES
    """A file larger than this (in bytes) is never read: identifying it means reading
    it all on every run, so it is left in place as ``too large``."""
    max_attempts: PositiveInt = 3
    confidence_threshold: Fraction = 0.7
    max_cost_usd_per_run: Annotated[float, Field(gt=0)] | None = 1.0
    """Stop sending files once the estimated provider cost reaches this; ``None`` = no cap."""
    max_cost_usd_per_day: Annotated[float, Field(gt=0)] | None = None
    """Automatic runs (daily and watch) stop sending files once their cost today, local
    time, reaches this. Left out: ``DAY_CAP_RUNS`` times ``max_cost_usd_per_run``; set to
    ``null``: no daily cap. See ``cost_cap_per_day``."""

    @property
    def cost_cap_per_day(self) -> float | None:
        """The daily cap for automatic runs, or ``None`` for none."""
        if "max_cost_usd_per_day" in self.model_fields_set:
            return self.max_cost_usd_per_day
        per_run = self.max_cost_usd_per_run
        return None if per_run is None else per_run * DAY_CAP_RUNS

    max_files_per_day: PositiveInt | None = None
    """Automatic runs with a provider whose cost is unknown (``cost_unknown``) stop
    sending files once today's runs saw this many. Left out: ``DAY_FILES_RUNS`` times
    ``max_files_per_run``; ``null``: no limit."""

    @property
    def files_cap_per_day(self) -> int | None:
        if "max_files_per_day" in self.model_fields_set:
            return self.max_files_per_day
        return self.max_files_per_run * DAY_FILES_RUNS


class NamingConfig(_Section):
    pattern: str = "{date}_{subject}"
    date_order: Literal["DMY", "MDY", "YMD"] = "DMY"
    max_length: Annotated[int, Field(ge=16, le=255)] = 80
    rename_confidence_threshold: Fraction = 0.8
    keep_original: bool = False
    """File every file under the name it arrived with: no name from the AI, no date
    added, whatever a category's or an input's ``rename`` says. Only the safety rules
    (``planner._destination``) and a ``-N`` on a collision change it."""

    @field_validator("pattern")
    @classmethod
    def _pattern_is_a_file_name(cls, value: str) -> str:
        try:
            parts = list(string.Formatter().parse(value))
        except ValueError as exc:
            raise ValueError(t("term.config.pattern_invalid", error=str(exc))) from exc
        fields = {name for _, name, _, _ in parts if name is not None}
        unknown = fields - NAMING_PLACEHOLDERS
        if unknown:
            allowed = ", ".join(f"{{{p}}}" for p in sorted(NAMING_PLACEHOLDERS))
            raise ValueError(
                t(
                    "term.config.pattern_unknown",
                    count=len(unknown),
                    unknown=str(unknown),
                    allowed=allowed,
                )
            )
        if "subject" not in fields:
            raise ValueError(t("term.config.pattern_subject", name="{subject}"))
        if any(spec or conv for _, name, spec, conv in parts if name is not None):
            raise ValueError(t("term.config.pattern_spec"))
        literal = "".join(text for text, _, _, _ in parts)
        if any(ch in literal for ch in "/:\\") or ".." in literal:
            raise ValueError(t("term.config.pattern_path"))
        if any(unicodedata.category(ch).startswith("C") for ch in literal):
            raise ValueError(t("term.config.pattern_control"))
        return value


LAYOUT_PLACEHOLDERS = frozenset({"year", "month", "issuer"})
MAX_LAYOUT_DEPTH = 3
"""Sub-folders a category's layout may add under its folder."""
# What each placeholder stands for when a layout is checked: the longest value
# ``year`` and ``month`` take, and a plain issuer folder name.
_LAYOUT_SAMPLES = {"year": "2026", "month": "12", "issuer": "Acme"}


def layout_segments(layout: str) -> tuple[str, ...]:
    """A validated layout's sub-folder templates, outermost first."""
    return tuple(layout.split("/"))


def _layout(value: str) -> str:
    """A category's sub-folder layout: ``{year}``, ``{year}/{month}``, ``{issuer}``...

    Each ``/``-separated segment becomes one folder name: at least one
    placeholder in the whole layout, only known placeholders, ``{issuer}``
    alone in its segment (its folder is matched with the ones already there),
    and every segment a safe folder name once filled in.
    """
    value = unicodedata.normalize("NFC", value)
    segments = value.split("/")
    if len(segments) > MAX_LAYOUT_DEPTH:
        raise ValueError(t("term.config.layout_depth", levels=MAX_LAYOUT_DEPTH))
    used: set[str] = set()
    for segment in segments:
        if not segment:
            raise ValueError(t("term.config.layout_slashes"))
        try:
            parts = list(string.Formatter().parse(segment))
        except ValueError as exc:
            raise ValueError(t("term.config.layout_invalid", error=str(exc))) from exc
        fields = {name for _, name, _, _ in parts if name is not None}
        unknown = fields - LAYOUT_PLACEHOLDERS
        if unknown or "" in fields:
            allowed = ", ".join(f"{{{p}}}" for p in sorted(LAYOUT_PLACEHOLDERS))
            raise ValueError(
                t(
                    "term.config.layout_unknown",
                    count=max(1, len(unknown)),
                    segment=repr(segment),
                    allowed=allowed,
                )
            )
        if any(spec or conv for _, name, spec, conv in parts if name is not None):
            raise ValueError(t("term.config.layout_spec"))
        if "issuer" in fields and segment != "{issuer}":
            raise ValueError(t("term.config.layout_issuer", name="{issuer}"))
        literal = "".join(text for text, _, _, _ in parts)
        if any(ch in literal for ch in ":\\"):
            raise ValueError(t("term.config.layout_separators"))
        filled = segment.format(**_LAYOUT_SAMPLES)
        if filled in {".", ".."}:
            raise ValueError(t("term.config.layout_dots", segment=repr(segment)))
        try:
            _safe_folder_name(filled)
        except ValueError as exc:
            raise ValueError(
                t("term.config.layout_folder", segment=repr(segment), why=exc.args[0])
            ) from exc
        if len(filled) > 64:
            raise ValueError(t("term.config.layout_long", segment=repr(segment)))
        used |= fields
    if not used:
        raise ValueError(
            t("term.config.layout_none", first="{year}", second="{month}", third="{issuer}")
        )
    return value


class Category(_Section):
    name: SafeFolderName
    hint: str | None = None
    rename: bool = True
    layout: Annotated[str, AfterValidator(_layout)] | None = None
    """Sub-folders inside the category folder, such as ``"{year}"`` or
    ``"{issuer}/{year}"``; ``None`` files everything at its top level."""


MAX_MIN_AGE_DAYS = 3650


def _glob(value: str) -> str:
    """A name pattern for ``only``/``ignore``: matched against a name, so never a path."""
    if not value.strip():
        raise ValueError(t("term.config.glob_empty"))
    if "/" in value:
        raise ValueError(t("term.config.glob_path", value=repr(value)))
    return value


Glob = Annotated[str, AfterValidator(_glob)]


class InputConfig(_Section):
    """One input folder and the rules for what flib may take from it (#89).

    A plain path in ``inputs`` is this with every rule at its default: flib
    takes everything at the folder's top level, as before.
    """

    path: AbsolutePath
    only: Annotated[list[Glob], Field(min_length=1)] | None = None
    """Name patterns; when set, everything that matches none of them is left alone."""
    ignore: list[Glob] = Field(default_factory=list)
    """Name patterns left alone in this folder, on top of the global ``ignore``."""
    min_age_days: Annotated[int, Field(ge=0, le=MAX_MIN_AGE_DAYS)] = 0
    """Only items that have not changed for this many days (see ``item_age``)."""
    category: SafeFolderName | None = None
    """A fixed category: everything taken from here is filed there, with no AI call
    unless ``name`` is ``content``."""
    rename: bool = False
    """With ``category``: apply ``naming.pattern`` to the original name (no AI)."""
    name: Literal["original", "content"] = "original"
    """With ``category``: ``content`` asks the AI for a name and description from what
    the file shows (its recognised text, the image with ``vision.enabled``); the category
    stays the input's. A file with nothing to send is named as with ``original``."""
    layout: Annotated[str, AfterValidator(_layout)] | None = None
    """With ``category``: the sub-folders for files from here, instead of the category's."""
    folders: Literal["as_unit", "ignore"] | None = None
    """Overrides the global ``folders`` for this folder."""
    duplicates: Literal["move", "leave"] | None = None
    """Overrides the global ``duplicates`` for this folder."""

    @model_validator(mode="after")
    def _needs_a_category(self) -> InputConfig:
        if self.category is None:
            for option, used in (
                ("rename", self.rename),
                ("layout", self.layout is not None),
                ("name", self.name != "original"),
            ):
                if used:
                    raise ValueError(
                        t("term.config.input_option", path=str(self.path), option=option)
                    )
        return self

    @property
    def has_rules(self) -> bool:
        """Anything set besides the path."""
        return bool(self.model_fields_set - {"path"})


def _input_entry(value: Any) -> Any:
    """A plain path in ``inputs`` stands for an input with no rules."""
    if isinstance(value, str | Path):
        return {"path": value}
    return value


class FinderTagsConfig(_Section):
    enabled: bool = True


class SpotlightConfig(_Section):
    comment: bool = True
    """Write a filed file's description into its Spotlight comment (``spotlight.py``), so
    Spotlight finds the file by what it is about. A comment the user wrote is kept."""


class VisionConfig(_Section):
    """Images and scanned PDFs sent to the model (RF-05, RF-26). Off by default: opt in.

    With it off, such files are classified from their name and metadata only.
    """

    enabled: bool = False
    max_image_px: Annotated[int, Field(ge=256, le=2576)] = 1568
    """Images are downscaled so the longer side is at most this many pixels."""
    max_pdf_pages: Annotated[int, Field(ge=1, le=20)] = 3
    """Only this many first pages of a PDF with no text layer are sent."""


_OCR_LANGUAGE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")


def _ocr_language(value: str) -> str:
    if not _OCR_LANGUAGE.fullmatch(value):
        raise ValueError(t("term.config.ocr_language", value=repr(value)))
    return value


class OcrConfig(_Section):
    """Text recognised locally in images and scanned PDFs (RF-26). On by default.

    It runs on this Mac (macOS's Vision framework); nothing is sent anywhere for
    it. The text then follows the same path as any document's text: the secret
    scan, ``never_send``, ``provider.max_chars_per_file``.
    """

    enabled: bool = True
    languages: Annotated[
        list[Annotated[str, AfterValidator(_ocr_language)]], Field(min_length=1, max_length=10)
    ] = Field(default_factory=lambda: ["en-US"])
    """Vision's language codes, most likely first. Filled from ``language`` when omitted."""
    max_pages: Annotated[int, Field(ge=1, le=20)] = 3
    """Only this many first pages of a PDF with no text layer are read."""
    min_chars: Annotated[int, Field(ge=1, le=10_000)] = 40
    """Fewer letters and digits than this and the file is not a document (a photo):
    it goes to vision when that is on, else it is classified from metadata."""


class SensitiveConfig(_Section):
    detect_secrets: bool = True
    allow_names: list[Glob] = Field(default_factory=list)
    """Name patterns never sensitive by their name alone (a "password reset guide.pdf");
    a secret found in the content still makes a file sensitive."""


class PrivacyConfig(_Section):
    """What happens to personal identifiers in the model's answers (#82)."""

    descriptions: Literal["redact", "verbatim"] = "redact"
    """``redact`` replaces phone numbers, e-mail addresses, document, card and account
    numbers in descriptions, tags and proposed names with markers (``privacy.scrub``)
    before they are stored; ``verbatim`` stores what the model wrote. The prompt asks
    the model to leave them out either way."""


class McpConfig(_Section):
    """The MCP server (``flib mcp``): what a connected assistant may do."""

    read_only: bool = True
    """``true`` (the default): the assistant can only ask (search, describe, count).
    ``false`` adds the tools that change files: ``recategorize_file`` and ``undo``.
    The text an assistant reads comes from downloaded files, and a file can be
    written to talk an assistant into a change; each change can be undone, but
    turn them on only with an assistant that asks before it acts."""


class SemanticConfig(_Section):
    """Semantic search with embeddings (RF-15). Off by default: opt in.

    Embeddings come from ``POST {base_url}/embeddings`` of any OpenAI-compatible
    server, configured apart from the classification provider. Only what the
    index already stores is embedded (names, description, tags, category), never
    file content, and never a sensitive file.
    """

    enabled: bool = False
    """With it off nothing is embedded and ``flib search --semantic`` searches by words."""
    default: bool = False
    """Search semantically without ``--semantic`` (the MCP tool too, unless told otherwise)."""
    base_url: Annotated[str, AfterValidator(_semantic_base_url)] = OLLAMA_BASE_URL
    """The API root, the part before ``/embeddings``; Ollama on this Mac by default."""
    model: str = Field(default=DEFAULT_EMBEDDING_MODEL, min_length=1)
    """Changing it re-embeds the library on the next run or ``flib search --reindex``."""
    api_key_env: str | None = None
    """The environment variable holding the key; unset, it is ``FLIB_EMBEDDINGS_API_KEY``.
    The Keychain account ``embeddings-api-key`` (``flib key set --provider embeddings``)
    is tried next. Never the classification provider's key."""
    timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    allow_key_over_http: bool = False
    """Send the key to a plain ``http://`` ``base_url`` on another machine, where anyone
    on the network can read it. Off, such a request is refused before anything is sent."""
    batch_size: Annotated[int, Field(ge=1, le=256)] = 32
    """Texts sent per request."""
    min_similarity: Annotated[float, Field(ge=0, le=1)] = 0.25
    """Files found only by meaning need at least this cosine similarity to the query;
    files that match the words are always kept. 0 keeps every one. Measured for
    ``embeddinggemma`` with its prefixes; another model needs its own value."""
    query_prefix: Annotated[str | None, Field(max_length=200)] = None
    """Put before each query; unset, the one ``model`` documents (``embeddinggemma``),
    else none. ``""`` turns it off."""
    document_prefix: Annotated[str | None, Field(max_length=200)] = None
    """Put before each file's text; like ``query_prefix``. Changing it re-embeds the library."""

    @field_validator("api_key_env")
    @classmethod
    def _env_name(cls, value: str | None) -> str | None:
        if value is not None and not _ENV_NAME.fullmatch(value):
            raise ValueError(t("term.config.env_name", option="search.semantic.api_key_env"))
        return value


class TextSearchConfig(_Section):
    """Search inside files (``textindex``). Off by default: opt in.

    flib keeps, on this Mac, a mark of each word it reads in a filed file (the
    same text it already reads to look for secrets), never the text: a mark is
    made with a secret key in the Keychain, so the database alone does not say
    which words they are. Nothing new is sent anywhere.
    """

    enabled: bool = False
    """Off: nothing is read for it, nothing is indexed, and ``flib search`` matches names
    and descriptions only. ``flib reindex --forget-text`` deletes what was indexed."""
    exclude: list[Glob] = Field(default_factory=list)
    """Name patterns whose text is never indexed (as ``never_send``, which is never read)."""
    exclude_categories: list[str] = Field(default_factory=list)
    """Categories whose files' text is never indexed (any case)."""
    max_pages: Annotated[int, Field(ge=1, le=200)] = 50
    """Pages of a PDF ``flib reindex`` reads (a run reads its usual 20)."""
    backfill_seconds: Annotated[int, Field(ge=0, le=3600)] = 60
    """After each run, files filed earlier are read for this long (10 s at most in watch
    mode); 0 leaves them to ``flib reindex``."""
    mcp: bool = True
    """Whether the MCP server may match words in the text (a later release; unused now)."""

    def excludes_category(self, category: str | None) -> bool:
        wanted = {c.casefold() for c in self.exclude_categories}
        return category is not None and category.casefold() in wanted


class SearchConfig(_Section):
    semantic: SemanticConfig = SemanticConfig()
    text: TextSearchConfig = TextSearchConfig()


class ScheduleConfig(_Section):
    time: str = "12:30"
    """Local time of the daily run, HH:MM (24-hour). Applied by ``flib schedule``."""
    wait_for_unlock_hours: Annotated[int, Field(ge=0, le=23)] = 8
    """After a scheduled run that skipped files readable only while the Mac is
    unlocked, how long it waits for an unlock to run once more; 0 = never waits."""
    mode: Literal["daily", "watch", "both"] = "daily"
    """``daily``: once a day at ``time``. ``watch``: whenever something arrives in an
    input folder (launchd ``WatchPaths``). ``both``: watch, with the daily run as a
    safety net. Applied by ``flib schedule``."""
    watch_min_interval_minutes: Annotated[int, Field(ge=1, le=1440)] = 5
    """In watch mode, launchd starts flib at most once every this many minutes."""
    watch_settle_minutes: Annotated[int, Field(ge=0, le=120)] = 10
    """In watch mode, how long a run goes on waiting for downloads in progress (and files
    still changing) once they stopped changing at all; while they change it waits, up to
    6 hours. What is still pending then waits for the next start. 0 = never waits."""
    watch_fallback_minutes: Annotated[int, Field(ge=0, le=1440)] = 30
    """In watch mode, the agent also starts every this many minutes (``StartInterval``),
    for what launchd did not report (changes made while flib was running); a start with
    nothing new exits silently. 0 = never."""
    watch_quiet_seconds: Annotated[int, Field(ge=0, le=86400)] = 300
    """In watch mode, an item must not have changed for this long (never less than
    ``limits.stable_seconds``) before it is taken: a file written slowly under its final
    name (a torrent, ``curl -o``, a copy from a slow disk) often pauses for longer than a
    minute."""

    @property
    def watches(self) -> bool:
        return self.mode in ("watch", "both")

    @property
    def daily(self) -> bool:
        return self.mode in ("daily", "both")

    @field_validator("time")
    @classmethod
    def _hh_mm(cls, value: str) -> str:
        hour, _, minute = value.partition(":")
        # ASCII digits only: str.isdigit also takes Arabic-Indic and full-width digits.
        digits = hour.isascii() and minute.isascii() and hour.isdigit() and minute.isdigit()
        if not (digits and len(minute) == 2):
            raise ValueError(t("term.config.time_form"))
        if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
            raise ValueError(t("term.config.time_invalid"))
        return f"{int(hour):02d}:{minute}"


class SummaryConfig(_Section):
    """The periodic summary after a scheduled run (RF-40): what waits for the user.

    It comes at most once every ``every_days``, and only when a file has waited
    in review or failed for ``min_age_days`` or more. It always goes to the run
    log; with ``notify`` it is also a macOS notification (counts only, no names).
    """

    notify: bool = True
    every_days: PositiveInt = 7
    min_age_days: Annotated[int, Field(ge=0)] = 2


class UiConfig(_Section):
    """``flib ui`` (#113): the local interface, a server that exists only while in use."""

    idle_minutes: Annotated[int, Field(ge=1, le=1440)] = 10
    """The server ends after this many minutes without a request."""


def default_database_path() -> Path:
    """The database lives outside the organized folders so it is never moved by mistake."""
    return Path.home() / "Library" / "Application Support" / APP_NAME / "library.db"


def default_config_path() -> Path:
    override = os.environ.get(CONFIG_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / APP_NAME / "config.yaml"


class Config(_Section):
    language: Language = DEFAULT_LANGUAGE
    inputs: list[InputConfig] = Field(min_length=1)
    """Each a plain path or a mapping with ``path`` and per-folder rules (#89)."""
    output_root: AbsolutePath
    review_folder: SafeFolderName
    duplicates: Literal["move", "leave"] = "move"
    """What happens to a file with the same content as one already filed (RF-21):
    ``move`` puts it in ``duplicates_folder``; ``leave`` leaves it where it is."""
    duplicates_folder: SafeFolderName
    """Under ``output_root``, like ``review_folder``; never scanned, never a category."""
    database: AbsolutePath = Field(default_factory=default_database_path)
    provider: ProviderConfig
    limits: LimitsConfig = LimitsConfig()
    naming: NamingConfig = NamingConfig()
    categories: list[Category] = Field(min_length=1)
    """Filled from ``language`` when omitted, like ``output_root`` and ``review_folder``."""
    folders: Literal["as_unit", "ignore"] = "as_unit"
    finder_tags: FinderTagsConfig = FinderTagsConfig()
    spotlight: SpotlightConfig = SpotlightConfig()
    ignore: list[str] = Field(default_factory=list)
    never_send: list[str] = Field(default_factory=list)
    vision: VisionConfig = VisionConfig()
    ocr: OcrConfig = OcrConfig()
    """``ocr.languages`` is filled from ``language`` when omitted."""
    sensitive: SensitiveConfig = SensitiveConfig()
    privacy: PrivacyConfig = PrivacyConfig()
    mcp: McpConfig = McpConfig()
    schedule: ScheduleConfig = ScheduleConfig()
    summary: SummaryConfig = SummaryConfig()
    search: SearchConfig = SearchConfig()
    ui: UiConfig = UiConfig()
    _retired: tuple[str, ...] = PrivateAttr(default=())

    @model_validator(mode="wrap")
    @classmethod
    def _set_retired_aside(cls, data: Any, handler: ModelWrapValidatorHandler[Config]) -> Config:
        found: tuple[str, ...] = ()
        if isinstance(data, dict):
            data, found = _without_retired(data)
        config = handler(data)
        config._retired = found
        return config

    @property
    def retired_options(self) -> tuple[str, ...]:
        """Options of an earlier version the file still sets, which no longer do anything
        (``RETIRED_SECTIONS``), as dotted paths, for ``flib check-config`` and ``doctor``."""
        return self._retired

    @model_validator(mode="before")
    @classmethod
    def _apply_language_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        locale = LOCALES.get(data.get("language", DEFAULT_LANGUAGE))
        if locale is None:
            return data  # the language field itself reports the error
        data = dict(data)
        data.setdefault("inputs", ["~/Downloads"])
        data.setdefault("output_root", f"~/Downloads/{locale.output_folder}")
        data.setdefault("review_folder", locale.review_folder)
        data.setdefault("duplicates_folder", locale.duplicates_folder)
        data.setdefault("categories", [c.as_dict() for c in locale.categories])
        ocr = data.get("ocr")
        if ocr is None:
            data["ocr"] = {"languages": list(locale.ocr_languages)}
        elif isinstance(ocr, dict) and "languages" not in ocr:
            data["ocr"] = {"languages": list(locale.ocr_languages)} | ocr
        return _moved_keys(data)

    @model_validator(mode="after")
    def _check_folder_names(self) -> Config:
        seen: dict[str, str] = {}
        special = {self.review_folder: "review_folder", self.duplicates_folder: "duplicates_folder"}
        for name in [
            *(c.name for c in self.categories),
            self.review_folder,
            self.duplicates_folder,
        ]:
            key = folder_key(name)
            if key in seen:
                what = special.get(name, "category")
                raise ValueError(
                    t(f"term.config.same_folder.{what}", name=repr(name), other=repr(seen[key]))
                )
            seen[key] = name
        return self

    @field_validator("inputs", mode="before")
    @classmethod
    def _plain_paths(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [_input_entry(item) for item in value]
        return value

    @model_validator(mode="after")
    def _check_input_categories(self) -> Config:
        for entry in self.inputs:
            if entry.category is not None and self.category(entry.category) is None:
                known = ", ".join(c.name for c in self.categories)
                raise ValueError(
                    t(
                        "term.config.input_category",
                        path=str(entry.path),
                        category=repr(entry.category),
                        known=known,
                    )
                )
        return self

    @model_validator(mode="after")
    def _check_paths(self) -> Config:
        home = Path.home()
        for folder in self.input_paths:
            if same_place(folder, Path(folder.anchor)) or same_place(folder, home):
                raise ValueError(t("term.config.input_broad", folder=str(folder)))
            if is_within(folder, self.output_root):
                raise ValueError(
                    t(
                        "term.config.input_in_output",
                        folder=str(folder),
                        output=str(self.output_root),
                    )
                )
        paths = self.input_paths
        for i, a in enumerate(paths):
            for b in paths[i + 1 :]:
                if same_place(a, b):
                    raise ValueError(t("term.config.input_twice", path=str(a), other=str(b)))
                if is_within(a, b) or is_within(b, a):
                    inner, outer = (a, b) if is_within(a, b) else (b, a)
                    raise ValueError(
                        t("term.config.inputs_overlap", inner=str(inner), outer=str(outer))
                    )
        if is_within(self.database, self.output_root) or any(
            is_within(self.database, folder) for folder in paths
        ):
            raise ValueError(t("term.config.database_inside"))
        return self

    def for_watch(self) -> Config:
        """This configuration as a watch run uses it: items must have been quiet for
        ``schedule.watch_quiet_seconds`` (at least ``limits.stable_seconds``)."""
        quiet = max(self.schedule.watch_quiet_seconds, self.limits.stable_seconds)
        if quiet == self.limits.stable_seconds:
            return self
        limits = self.limits.model_copy(update={"stable_seconds": quiet})
        return self.model_copy(update={"limits": limits})

    @property
    def input_paths(self) -> list[Path]:
        """The input folders, in the order configured."""
        return [entry.path for entry in self.inputs]

    def input_rules(self, folder: Path) -> InputConfig:
        """The rules of the input ``folder`` (no rules for a folder that is not one)."""
        for entry in self.inputs:
            if entry.path == folder:
                return entry
        found = (e for e in self.inputs if same_place(e.path, folder))
        return next(found, InputConfig(path=folder))

    def input_of(self, path: Path) -> InputConfig | None:
        """The input whose top level holds ``path``, if any (not deeper: flib reads only
        the top level of an input, and ``output_root`` may sit inside one)."""
        for entry in self.inputs:
            if path.parent == entry.path:
                return entry
        return next((e for e in self.inputs if same_place(e.path, path.parent)), None)

    def input_summary(self, entry: InputConfig, *, patterns: bool = True) -> str:
        """``entry``'s effective rules in words, for ``flib check-config`` and ``doctor``:
        the Settings page's words (``settings.rules.*``), in the language in use.

        ``patterns=False`` gives counts instead of the patterns (they may hold names).
        """

        def globs(values: list[str]) -> str:
            if not patterns:
                return t("term.input.patterns", count=len(values))
            return ", ".join(values)

        parts: list[str] = []
        if entry.only is not None:
            parts.append(t("settings.rules.only", patterns=globs(entry.only)))
        ignore = [*self.ignore, *entry.ignore]
        if ignore:
            if entry.ignore:
                own = len(entry.ignore)
                parts.append(t("settings.rules.ignore_own", patterns=globs(ignore), own=own))
            else:
                parts.append(t("settings.rules.ignore", patterns=globs(ignore)))
        if entry.min_age_days:
            parts.append(t("settings.rules.min_age", days=entry.min_age_days))
        parts.append(t(f"settings.rules.folders.{self.folders_for(entry)}"))
        parts.append(t(f"settings.rules.duplicates.{self.duplicates_for(entry)}"))
        if entry.category is not None:
            category = self.category(entry.category)
            layout = entry.layout or (category.layout if category else None)
            msg_id = FIXED_RULES[self.fixed_naming(entry), bool(layout)]
            parts.append(t(msg_id, category=entry.category, layout=layout or ""))
        else:
            parts.append(t(self.unfixed_rule))
        return " ".join(parts)  # each rule is a sentence of its own

    @property
    def unfixed_rule(self) -> str:
        """The message id for how files of an input with no fixed category are sorted."""
        return "settings.rules.ai" if self.provider.asks_ai else "settings.rules.by_type"

    def names_by_content(self, entry: InputConfig) -> bool:
        """Files from ``entry`` (a fixed category) are named by the AI from what they show:
        its ``name: content``, unless ``naming.keep_original`` keeps every name (then
        nothing is sent for them) or there is no AI (``by-type``)."""
        return (
            entry.category is not None
            and entry.name == "content"
            and not self.naming.keep_original
            and self.provider.asks_ai
        )

    @property
    def recognizes_text(self) -> bool:
        """Text is recognised in images and scanned PDFs (``ocr.enabled``). With no AI to
        read it (``by-type``), still for the secret scan (``sensitive.detect_secrets``: a
        screenshot of a password stays where it is) and for search inside files."""
        return self.ocr.enabled and (
            self.provider.asks_ai or self.sensitive.detect_secrets or self.search.text.enabled
        )

    def fixed_naming(self, entry: InputConfig) -> Literal["content", "renamed", "kept"]:
        """How files from ``entry`` (a fixed category) are named, for the words that say
        so: by the AI from what they show, by ``naming.pattern``, or not at all."""
        if self.names_by_content(entry):
            return "content"
        return "renamed" if self.renames_by_rule(entry) else "kept"

    def renames_by_rule(self, entry: InputConfig) -> bool:
        """Files from ``entry`` (a fixed category) get ``naming.pattern`` applied to
        their name: its ``rename: true``, unless ``naming.keep_original`` or ``by-type``
        keeps every name."""
        return entry.rename and not self.naming.keep_original and self.provider.asks_ai

    def folders_for(self, entry: InputConfig) -> Literal["as_unit", "ignore"]:
        return entry.folders or self.folders

    def duplicates_for(self, entry: InputConfig | None) -> Literal["move", "leave"]:
        if entry is None or entry.duplicates is None:
            return self.duplicates
        return entry.duplicates

    def category(self, name: str) -> Category | None:
        return next((c for c in self.categories if c.name == name), None)


FIXED_RULES: dict[tuple[Literal["content", "renamed", "kept"], bool], str] = {
    ("content", False): "settings.rules.fixed_content",
    ("content", True): "settings.rules.fixed_layout_content",
    ("renamed", False): "settings.rules.fixed_renamed",
    ("renamed", True): "settings.rules.fixed_layout_renamed",
    ("kept", False): "settings.rules.fixed_kept",
    ("kept", True): "settings.rules.fixed_layout_kept",
}
"""The words for an input with a fixed category, by ``Config.fixed_naming`` and whether
a layout applies (the Settings page's, also said by ``check-config`` and ``doctor``)."""

# Options the configuration accepts but no code reads yet, as dotted paths
# (``"limits.some_option"``) mapped to the milestone that activates them.
# ``flib check-config`` warns when one is set to anything but its default. The PR
# that activates an option removes it from here. Planned providers are tracked in
# ``providers.PLANNED`` instead.
INACTIVE_OPTIONS: dict[str, str] = {"search.text.mcp": "the MCP slice of search inside files"}


def _option_value_and_default(config: Config, dotted: str) -> tuple[Any, Any]:
    *sections, field = dotted.split(".")
    section: BaseModel = config
    for name in sections:
        section = getattr(section, name)
    info = type(section).model_fields[field]
    return getattr(section, field), info.get_default(call_default_factory=True)


def inactive_options_set(config: Config) -> list[tuple[str, str]]:
    """Each inactive option set to a non-default value, with the milestone that activates it."""
    found = []
    for dotted, milestone in sorted(INACTIVE_OPTIONS.items()):
        value, default = _option_value_and_default(config, dotted)
        if value != default:
            found.append((dotted, milestone))
    return found


def _moved_keys(data: dict[str, Any]) -> dict[str, Any]:
    """Accept keys that moved, so an older configuration keeps working.

    ``limits.scanned_pdf_max_pages`` (a placeholder before vision existed) is
    now ``vision.max_pdf_pages``; an explicit ``vision.max_pdf_pages`` wins.
    """
    limits = data.get("limits")
    if isinstance(limits, dict) and "scanned_pdf_max_pages" in limits:
        limits = dict(limits)
        pages = limits.pop("scanned_pdf_max_pages")
        data["limits"] = limits
        vision = data.get("vision")
        if vision is None:
            data["vision"] = {"max_pdf_pages": pages}
        elif isinstance(vision, dict):
            data["vision"] = {"max_pdf_pages": pages} | vision
    return data


RETIRED_SECTIONS = ("due",)
"""Sections an earlier version read and this one ignores, whatever they hold. ``due``
(``kinds``, ``remind``, ``remind_days_before``, ``done_tag``) configured the list of what
is due and its reminders, removed after 0.1.0-rc1: a file that still has it loads as before,
and the section is never read, changed or deleted (the Settings page edits only the
keys it is asked to). ``Config.retired_options`` names what was found."""


def _without_retired(data: dict[Any, Any]) -> tuple[dict[Any, Any], tuple[str, ...]]:
    """``data`` without ``RETIRED_SECTIONS``, and the dotted paths of what they set."""
    found: list[str] = []
    for section in RETIRED_SECTIONS:
        if section not in data:
            continue
        # Never validated: a value only an earlier version understood must not stop flib.
        value = data[section]
        data = {key: kept for key, kept in data.items() if key != section}
        if isinstance(value, dict) and value:
            found.extend(sorted(f"{section}.{key}" for key in value))
        else:
            found.append(section)
    return data, tuple(found)


def parse_config(raw: object) -> Config:
    """Validate an already-parsed YAML document."""
    if not isinstance(raw, dict):
        raise ConfigError(t("term.config.not_mapping"))
    try:
        return Config.model_validate(raw)
    except ValidationError as exc:
        lines = []
        problems: list[tuple[str, object]] = []
        public: list[str] = []
        for err in exc.errors():
            where = ".".join(str(part) for part in err["loc"]) or "(root)"
            said = refusal(err)
            lines.append(f"  {where}: {said.english}")  # English, whatever the language
            problems.append((where, said))
            public.append(_public_problem(err["loc"], str(err["type"]), said.said))
        error = ConfigError("invalid configuration:\n" + "\n".join(lines), problems)
        error.public = public
        raise error from exc


def _public_problem(loc: tuple[int | str, ...], kind: str, said: Msg | None) -> str:
    """One refusal with nothing the person typed: the option's place, with a key that is
    not one of flib's as ``<key>``, and the kind of problem (a message id, or
    pydantic's error type), in English with each value replaced by its name, never the
    value or the message that quotes it."""
    known = _field_names()
    parts = [str(p) if isinstance(p, int) or p in known else "<key>" for p in loc]
    why = kind
    if said is not None:
        # The message in English for a maintainer, each value in it a placeholder.
        shown = {k: v if isinstance(v, int) else f"<{k}>" for k, v in said.params.items()}
        why = english(t(said.msg_id, **shown))
    return f"{'.'.join(parts) or '(root)'}: {why}"


@functools.cache
def _field_names() -> frozenset[str]:
    """Every option name the configuration has, at any depth."""
    names: set[str] = set()
    sections: list[type[BaseModel]] = [Config]
    while sections:
        section = sections.pop()
        for name, info in section.model_fields.items():
            names.add(name)
            for kind in _models_in(info.annotation):
                sections.append(kind)
    return frozenset(names)


def _models_in(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in get_args(annotation) for m in _models_in(arg)]


def load_config(
    path: Path | None = None, *, check: Callable[[bytes], None] | None = None
) -> Config:
    """Read and validate the configuration file. ``check`` sees the file's bytes, read
    once, before they are parsed, and may raise ``ConfigError``: a run the interface
    started (``flib run --expect-config``) refuses a file other than the one it showed."""
    path = path or default_config_path()
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        from file_librarian.setup_hints import example_config  # needs the scheduler

        raise ConfigError(
            t("term.config.missing", path=str(path), example=example_config())
        ) from exc
    except OSError as exc:
        raise ConfigError(t("term.config.unreadable", path=str(path), error=str(exc))) from exc
    if check is not None:
        check(data)
    text = data.decode("utf-8")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        error = ConfigError(t("term.config.not_yaml", path=str(path), error=str(exc)))
        error.not_yaml = True
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            error.yaml_mark = (mark.line + 1, mark.column + 1)
        raise error from exc
    return parse_config(raw)
