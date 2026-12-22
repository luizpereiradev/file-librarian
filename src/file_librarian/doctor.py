"""``flib doctor``: one redacted report to attach to a bug report (RF-39).

The report gathers what a maintainer asks first: versions, how flib was
installed, the configuration, where the API key comes from, the schedule, the
database and the recent run logs. It is meant to be posted publicly, so
everything personal is replaced before it is written:

- **The API key never appears**, not even its last characters; only the word
  for where it comes from (``environment``, ``keychain``, ``env_file``,
  ``none``).
- **Paths** start with a placeholder for the folder they are in: ``<home>``,
  ``<input-1>``, ``<output>``, ``<data>`` (flib's own folder). Every other folder
  name becomes ``<dir-N>``, except the names flib suggests itself (default
  categories, review and duplicates folders) and a few standard macOS
  folders; a category or folder name the person chose becomes
  ``<category-N>``, ``<review-folder>`` or ``<duplicates-folder>``.
- **The configuration** is shown by allow-list (``redacted_config``): only
  numbers, switches, closed choices and defaults stay. A file that is not
  YAML is described by line and column only, and every key flib can find is
  replaced even when the configuration does not load.
- **File names** become ``<file-N>`` plus the extension (``<file-3>.pdf``). The
  same name always gets the same number within one report, so a reader can
  still follow one file through the logs.
- **Secrets** (anything :mod:`file_librarian.sensitive` detects), **e-mail
  addresses**, **URLs** and **quoted text** are replaced too, as is the account
  name.

Run logs are parsed line by line in the formats ``flib run`` writes them, so a
name with spaces is replaced whole; any other text goes through the generic
rules above. The report never fails as a whole: a section that cannot be
collected shows its (redacted) error instead.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import importlib.util
import os
import platform
import re
import sqlite3
import sys
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import yaml
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from file_librarian import (
    __version__,
    credentials,
    i18n,
    locality,
    menubar,
    notifier,
    protection,
    scheduler,
    textindex,
)
from file_librarian import status as status_mod
from file_librarian.config import (
    DEFAULT_EMBEDDING_MODEL,
    Category,
    Config,
    ConfigError,
    InputConfig,
    default_config_path,
    default_database_path,
    inactive_options_set,
    is_loopback_url,
    load_config,
    package_names,
)
from file_librarian.db.store import Store, load_migrations
from file_librarian.extractors import ocr
from file_librarian.locales import LOCALES
from file_librarian.models import FileStatus
from file_librarian.providers.by_type import rest_category
from file_librarian.runlog import logs_dir
from file_librarian.scanner import input_folder_risk

# The detection patterns of sensitive.py, reused to replace values instead of naming kinds.
from file_librarian.sensitive import EMAIL_PATTERN, SECRET_PATTERNS

Format = Literal["text", "markdown"]

KEEP_REPORTS = 10
"""Doctor reports kept in the logs folder; older ones are removed."""
SCHEDULE_LOG_LINES = 40
_REPORT_PREFIX = "doctor-"

# Folder names that say nothing about the person: standard macOS and tool folders.
_SAFE_DIRS = frozenset(
    {
        "Users", "Volumes", "Library", "Application Support", "LaunchAgents", "Logs",
        "file-librarian", "logs", "usr", "local", "bin", "opt", "homebrew", "private",
        "var", "tmp", "Applications", ".config", ".local", "share", "Downloads",
        "Desktop", "Documents", "Mobile Documents", "uv", "tools", ".venv",
    }
)  # fmt: skip
# Files flib itself writes; their names are safe and useful.
_OWN_FILES = re.compile(
    r"(?:watch-)?run-\d+\.log|library\.db(?:-wal|-shm)?|(?:schedule|watch)\.(?:out|err)\.log"
    r"|doctor-[\d-]+\.(?:txt|md)|config\.yaml|flib-python|.*\.plist"
    r"|flib(?:-reprocess|-waiter|-watch)?\.lock"
)
_ASSIGNMENT = "password or secret assignment"
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,8}")

_URL = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'\"<>]+")
_QUOTED = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")
# An unquoted path may hold spaces: up to the first extension when there is one, else
# to the end of the line, a quote, two spaces, or ": " / "; " (where a message goes on
# after a path). Taking too much only hides more.
_PATH = re.compile(
    r"(?<![\w<>~/.])(?:~/|/)(?:"
    r"[^\n'\"<>]*?\.[A-Za-z0-9]{1,8}(?=[\s'\",;:)<>]|$)"
    r"|(?:(?!: |; |  )[^\n'\"<>])*)"
)
_FILE_TOKEN = re.compile(
    r"(?<![\w<>./-])([^\s/\\'\"()<>\[\]{},;:=|]+)(\.[A-Za-z0-9]{1,8})(?![\w.])"
)
_PYTHON_CODE = (
    (re.compile(r".*/site-packages/"), "<site-packages>/"),
    (re.compile(r".*/src/(?=file_librarian/)"), "<src>/"),
    (re.compile(r".*/lib/python3\.\d+/"), "<python>/"),
)


class Redactor:
    """Replaces names, paths and secrets with stable placeholders."""

    def __init__(
        self,
        *,
        home: Path,
        roots: Iterable[tuple[Path, str]] = (),
        keep: Iterable[str] = (),
        named: Iterable[tuple[str, str]] = (),
    ) -> None:
        self.home = home
        pairs = [(str(home), "<home>"), *((str(path), name) for path, name in roots)]
        # Most specific first: <output> inside <input-1> inside <home>.
        self.roots = sorted(
            ((_nfc(path).rstrip("/") or "/", name) for path, name in pairs),
            key=lambda pair: -len(pair[0]),
        )
        self.keep = {_nfc(name) for name in keep}
        self.named = {_nfc(name): placeholder for name, placeholder in named}
        """Names from the configuration the person chose (a category of their own):
        always the same placeholder, in paths, quotes and the configuration block."""
        user = home.name
        self._user = re.compile(rf"\b{re.escape(user)}\b") if len(user) >= 3 else None
        self._files: dict[str, str] = {}
        self._dirs: dict[str, str] = {}
        self.secrets: list[str] = []
        """Exact values that must never appear (the API key); replaced as a last resort."""

    # --- names and paths -----------------------------------------------------

    def file_name(self, name: str) -> str:
        name = _nfc(name)
        if name in self.named:
            return self.named[name]
        if name in self.keep or name in _SAFE_DIRS or _OWN_FILES.fullmatch(name):
            return name
        stem, dot, ext = name.rpartition(".")
        suffix = f".{ext}" if dot and stem and _EXTENSION.fullmatch(f".{ext}") else ""
        key = name.casefold()
        if key not in self._files:
            self._files[key] = f"<file-{len(self._files) + 1}>"
        return self._files[key] + suffix

    def dir_name(self, name: str) -> str:
        name = _nfc(name)
        if name in self.named:
            return self.named[name]
        if name in self.keep or name in _SAFE_DIRS or name in ("", ".", ".."):
            return name
        key = name.casefold()
        if key not in self._dirs:
            self._dirs[key] = f"<dir-{len(self._dirs) + 1}>"
        return self._dirs[key]

    def path(self, text: str) -> str:
        """A path, absolute or relative to a known folder, with every component replaced."""
        text = _nfc(text)
        if text.startswith("~/"):
            text = str(self.home) + text[1:]
        for pattern, placeholder in _PYTHON_CODE:
            match = pattern.match(text)
            if match:  # flib's and Python's own code: the rest of the path is safe
                return placeholder + text[match.end() :]
        for root, placeholder in self.roots:
            if text == root:
                return placeholder
            if text.startswith(root.rstrip("/") + "/"):
                return f"{placeholder}/{self._relative(text[len(root.rstrip('/')) + 1 :])}"
        if text.startswith("/"):
            return "/" + self._relative(text[1:])
        return self._relative(text)

    def _relative(self, text: str) -> str:
        *folders, last = text.split("/")
        parts = [self.dir_name(part) for part in folders]
        parts.append(self.file_name(last) if last else "")
        return "/".join(parts)

    # --- free text -----------------------------------------------------------

    def text(self, text: str) -> str:
        """Free text (an error message, a note): every rule of the module docstring."""
        text = self.secrets_and_contacts(_nfc(text))
        text = _QUOTED.sub(self._quoted, text)
        text = _PATH.sub(self._free_path, text)
        text = _FILE_TOKEN.sub(self._file_token, text)
        if self._user is not None:
            text = self._user.sub("<user>", text)
        return text

    def secrets_and_contacts(self, text: str, *, assignments: bool = True) -> str:
        """Secrets, URLs and e-mail addresses. ``assignments=False`` keeps ``key: value``
        lines, for the final pass over the configuration (``api_key_source: keychain``)."""
        for value in self.secrets:
            if value:
                text = text.replace(value, "<secret>")
        for kind, pattern in SECRET_PATTERNS:
            if assignments or kind != _ASSIGNMENT:
                text = pattern.sub(f"<secret: {kind}>", text)
        text = _URL.sub("<url>", text)
        return EMAIL_PATTERN.sub("<email>", text)

    def _free_path(self, match: re.Match[str]) -> str:
        """A path found in free text; a closing parenthesis it took from the text
        around it (``(cannot read /a/b c)``) is given back."""
        found = match.group(0).rstrip()
        tail = match.group(0)[len(found) :]
        while found.endswith(")") and found.count(")") > found.count("("):
            found, tail = found[:-1], ")" + tail
        return self.path(found) + tail if found not in ("/", "~/") else match.group(0)

    def _quoted(self, match: re.Match[str]) -> str:
        quote = match.group(0)[0]
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        if inner in self.named:
            return quote + self.named[inner] + quote
        if inner in self.keep:
            return match.group(0)
        if inner.startswith(("/", "~/")):
            return quote + self.path(inner) + quote
        return f"{quote}<text>{quote}"

    def _file_token(self, match: re.Match[str]) -> str:
        if re.fullmatch(r"[\d.]+", match.group(1)):  # a number such as 0.75, not a name
            return match.group(0)
        return self.file_name(match.group(1) + match.group(2))

    # --- run logs ------------------------------------------------------------

    def log_line(self, line: str) -> str:
        """One line in a format ``flib run`` writes; anything else goes through :meth:`text`."""
        for pattern, rebuild in self._log_formats:
            match = pattern.fullmatch(line)
            if match:
                return rebuild(self, match)
        return self.text(line)

    _log_formats: tuple[tuple[re.Pattern[str], Callable[[Redactor, re.Match[str]], str]], ...] = (
        (re.compile(r"# flib run \d+ finished \S+"), lambda _r, m: m.group(0)),
        (
            re.compile(r"  dup     (.+)  ->  (.+)  \(same content as (.+)\)"),
            lambda r, m: (
                f"  dup     {r.path(m.group(1))}  ->  {r.path(m.group(2))}  "
                f"(same content as {r.path(m.group(3))})"
            ),
        ),
        (
            re.compile(r"  moved   (.+)  ->  (.+)"),
            lambda r, m: f"  moved   {r.path(m.group(1))}  ->  {r.path(m.group(2))}",
        ),
        (
            re.compile(r"  (warning |skip    )(.+)  \((.*)\)"),
            lambda r, m: f"  {m.group(1)}{r.path(m.group(2))}  ({r.text(m.group(3))})",
        ),
        (
            re.compile(rf"  ({'|'.join(s.value for s in FileStatus)}) *(.+)  \((.*)\)"),
            lambda r, m: f"  {m.group(1):<8}{r.path(m.group(2))}  ({r.text(m.group(3))})",
        ),
    )


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def builtin_names() -> frozenset[str]:
    """The folder names flib itself suggests, in every language: they say nothing about
    the person, so they stay in the report."""
    names: set[str] = set()
    for locale in LOCALES.values():
        names.update(c.name for c in locale.categories)
        names.update((locale.output_folder, locale.review_folder, locale.duplicates_folder))
    return frozenset(names)


def configured_names(config: Config) -> list[tuple[str, str]]:
    """Each folder name the person chose (not a built-in one) and its placeholder."""
    builtin = builtin_names()
    named: list[tuple[str, str]] = []
    for i, category in enumerate(config.categories, start=1):
        if category.name not in builtin:
            named.append((category.name, f"<category-{i}>"))
    for name, placeholder in (
        (config.review_folder, "<review-folder>"),
        (config.duplicates_folder, "<duplicates-folder>"),
    ):
        if name not in builtin:
            named.append((name, placeholder))
    return named


def redactor_for(config: Config | None) -> Redactor:
    home = Path.home()
    roots: list[tuple[Path, str]] = [(default_database_path().parent, "<data>")]
    named: list[tuple[str, str]] = []
    if config is not None:
        roots.append((config.database.parent, "<data>"))
        roots.extend((path, f"<input-{i}>") for i, path in enumerate(config.input_paths, start=1))
        roots.append((config.output_root, "<output>"))
        named = configured_names(config)
    # Also the resolved spelling (/private/var for /var, a symlinked Downloads).
    roots.extend((Path(os.path.realpath(path)), name) for path, name in list(roots))
    roots.append((Path(os.path.realpath(home)), "<home>"))
    return Redactor(home=home, roots=roots, keep=builtin_names(), named=named)


# --- the report --------------------------------------------------------------------


@dataclass(slots=True)
class Section:
    title: str
    lines: list[str] = field(default_factory=list)
    """``key: value`` lines."""
    blocks: list[tuple[str, list[str]]] = field(default_factory=list)
    """Verbatim blocks (a log, the configuration), each with a caption."""


@dataclass(frozen=True, slots=True)
class Options:
    config_path: Path | None = None
    run_logs: int = 5
    runs: int = 10


def collect(options: Options) -> tuple[list[Section], Redactor]:
    """Every section of the report, already redacted. Never raises."""
    path = options.config_path or default_config_path()
    config: Config | None = None
    config_error: Exception | None = None
    try:
        config = load_config(path)
    except Exception as exc:  # reported in the configuration section
        config_error = exc
    try:
        redactor = redactor_for(config)
    except Exception:  # pragma: no cover - only Path.home() could fail here
        redactor = Redactor(home=Path("/nonexistent"))
    builders: list[tuple[str, Callable[[Section], None]]] = [
        ("flib", _versions),
        ("Configuration", lambda s: _configuration(s, redactor, path, config, config_error)),
        ("API key", lambda s: _api_key(s, redactor, config, path)),
        ("Schedule", lambda s: _schedule(s, redactor, path)),
        ("Menu bar", lambda s: _menu_bar(s, path)),
        ("Database", lambda s: _database(s, redactor, config, options.runs)),
        ("Search inside files", lambda s: _text_index(s, config)),
        ("Status", lambda s: _status(s, redactor, config)),
        ("Logs", lambda s: _logs(s, redactor, config, options.run_logs)),
    ]
    sections = []
    for title, build in builders:
        section = Section(title)
        try:
            build(section)
        except Exception as exc:  # one broken section must not hide the others
            section.lines.append(f"error: {type(exc).__name__}: {redactor.text(str(exc))}")
        sections.append(section)
    return sections, redactor


def render(sections: list[Section], redactor: Redactor, fmt: Format) -> str:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    intro = [
        f"flib doctor report, generated {stamp}",
        "File names, paths, secrets and e-mail addresses are replaced with placeholders.",
        "Please read it before attaching it to an issue.",
    ]
    out: list[str] = []
    if fmt == "markdown":
        out += ["# flib doctor report", "", *(f"{line}  " for line in intro[1:])]
        for section in sections:
            out += ["", f"## {section.title}", ""]
            # In code spans, or GitHub would take <home> and the like for HTML tags.
            out += ["- `" + line.replace("`", "'") + "`" for line in section.lines]
            for caption, block in section.blocks:
                fence = "````" if any("```" in line for line in block) else "```"
                out += ["", f"{caption}:", "", f"{fence}text", *block, fence]
        out.append(f"\n_Generated {stamp}._")
    else:
        out += intro
        for section in sections:
            out += ["", f"== {section.title} =="]
            out += section.lines
            for caption, block in section.blocks:
                out += ["", f"{caption}:", *(f"    {line}" for line in block)]
    # Last line of defence: whatever slipped through above still loses its secrets.
    return redactor.secrets_and_contacts("\n".join(out) + "\n", assignments=False)


def build_report(options: Options, fmt: Format = "text") -> str:
    """The report, always in English (#141): maintainers read it in bug reports."""
    with i18n.using(i18n.DEFAULT):
        sections, redactor = collect(options)
        return render(sections, redactor, fmt)


def default_report_path(config_path: Path | None, fmt: Format) -> Path:
    """``doctor-<time>.txt`` in flib's logs folder (docs/troubleshooting.md says why there)."""
    try:
        database = load_config(config_path).database
    except Exception:
        database = default_database_path()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = "md" if fmt == "markdown" else "txt"
    return logs_dir(database) / f"{_REPORT_PREFIX}{stamp}.{suffix}"


def write_report(path: Path, report: str) -> Path:
    """Write owner-only, then keep only the newest ``KEEP_REPORTS`` reports next to it."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(report)
    if path.name.startswith(_REPORT_PREFIX):
        old = sorted(p for p in path.parent.glob(f"{_REPORT_PREFIX}*") if p.is_file())
        for stale in old[:-KEEP_REPORTS]:
            stale.unlink()
    return path


# --- sections ----------------------------------------------------------------------


def _versions(section: Section) -> None:
    section.lines += [
        f"version: {__version__}",
        f"python: {platform.python_version()} ({platform.python_implementation()})",
        f"macos: {platform.mac_ver()[0] or 'unknown'} ({platform.machine()})",
        f"install: {install_kind()}",
        f"mcp extra: {_mcp_extra()}",
    ]


def install_kind() -> str:
    method = scheduler.install_method()
    if method is not None:
        return method
    package = Path(__file__).resolve().parent
    if package.parent.name == "src" and (package.parent.parent / "pyproject.toml").exists():
        return "development checkout"
    if sys.prefix != sys.base_prefix:
        return "virtual environment"
    return "system Python"


def _mcp_extra() -> str:
    if importlib.util.find_spec("mcp") is None:
        return "not installed"
    try:
        return f"installed (mcp {importlib.metadata.version('mcp')})"
    except importlib.metadata.PackageNotFoundError:
        return "installed"


def _configuration(
    section: Section, r: Redactor, path: Path, config: Config | None, error: Exception | None
) -> None:
    section.lines.append(f"file: {r.path(str(path))}")
    section.lines.append(f"FLIB_CONFIG set: {'yes' if os.environ.get('FLIB_CONFIG') else 'no'}")
    if config is None:
        section.lines.append(f"valid: no ({_load_error(error, r)})")
        return
    section.lines.append("valid: yes")
    for option, milestone in inactive_options_set(config):
        section.lines.append(f"inactive option set: {option} (planned for {milestone})")
    for option in dict.fromkeys(_retired_name(o) for o in config.retired_options):
        section.lines.append(f"retired option set: {option} (no longer does anything)")
    for option, _name in package_names(config):
        section.lines.append(f"folder name ending like a package: {option}")
    for i, entry in enumerate(config.inputs, start=1):
        risk = _INPUT_RISKS.get(input_folder_risk(entry.path) or "", "")
        section.lines.append(f"input-{i}: {_folder_state(entry.path)}{risk}")
        if entry.has_rules:
            # Counts of patterns, never the patterns: they may hold names.
            rules = config.input_summary(entry, patterns=False)
            section.lines.append(f"input-{i} rules: {r.text(rules)}")
    output = _folder_state(config.output_root)
    section.lines.append(f"output: {output}")
    if not config.provider.asks_ai and rest_category(config) is None:
        section.lines.append("WARNING: no catch-all category: files of no known type go to review")
    section.lines.append(f"ocr: {_ocr_state(config, r)}")
    mode = "read-only" if config.mcp.read_only else "read and write (mcp.read_only: false)"
    section.lines.append(f"mcp: {mode}")
    forwarded = locality.forwarded_host(config)  # a renamed Ollama cloud model
    section.lines.extend(locality.summary_lines(config, hosts=False, forwarded=forwarded))
    section.blocks.append(("Configuration (redacted)", redacted_config(config, r)))


_RETIRED_KEYS = frozenset(
    {"due", "due.kinds", "due.remind", "due.remind_days_before", "due.done_tag"}
)
"""The keys a retired section had: any other key there is the person's own text."""


def _retired_name(option: str) -> str:
    """A retired option as the report names it: flib's own keys stay, never a value,
    and a key someone typed into a retired section becomes ``<key>``."""
    if option in _RETIRED_KEYS:
        return option
    return f"{option.partition('.')[0]}.<key>"


_INPUT_RISKS = {
    "above": ", REACHED THROUGH A FOLDER ANOTHER ACCOUNT CAN CHANGE (not read)",
    "link": ", A SYMBOLIC LINK (not read)",
    "other_owner": ", OWNED BY ANOTHER ACCOUNT",
    "others_write": ", WRITABLE BY OTHER ACCOUNTS",
}
"""What ``scanner.input_folder_risk`` found, as the report says it."""


def _load_error(error: Exception | None, r: Redactor) -> str:
    """Why the configuration did not load. A file that is not YAML is described by
    where only: the parser's message quotes the line itself, which may be a hint, a
    name or a key pasted in the wrong place."""
    if isinstance(error, ConfigError) and error.not_yaml:
        if error.yaml_mark is None:
            return "not valid YAML"
        line, column = error.yaml_mark
        return f"not valid YAML at line {line}, column {column}"
    if isinstance(error, ConfigError) and error.public:
        # A refused value is quoted in the parser's message: only where, and what kind.
        return "invalid configuration: " + "; ".join(error.public)
    return r.text(str(error))


def _ocr_state(config: Config, r: Redactor) -> str:
    if not config.ocr.enabled:
        return "off"
    if not config.recognizes_text:
        return "on, not used (no AI, and the secret scan and search.text are off)"
    found = ocr.availability()
    if not found.available:
        return f"on, unavailable ({r.text(found.reason or 'unknown')})"
    unknown = [lang for lang in config.ocr.languages if lang not in found.languages]
    missing = f"; not supported here: {', '.join(unknown)}" if unknown else ""
    return f"on, available ({', '.join(config.ocr.languages)}{missing})"


def _folder_state(folder: Path) -> str:
    if not folder.exists():
        return "missing"
    if not folder.is_dir():
        return "not a folder"
    return "exists" if os.access(folder, os.R_OK | os.X_OK) else "exists, not readable"


def redacted_config(config: Config, r: Redactor) -> list[str]:
    """The configuration, by allow-list: numbers, switches, the values of closed lists
    (``Literal`` fields) and values left at their default stay; every other text is
    replaced (``_SPECIAL`` says how, else ``<field>``), so a field added later is
    redacted until someone decides it is safe."""
    data = _allowed(config, "", r)
    dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return dumped.rstrip("\n").splitlines()


def _allowed(model: BaseModel, prefix: str, r: Redactor) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, info in type(model).model_fields.items():
        dotted = prefix + name
        value = getattr(model, name)
        special = _SPECIAL.get(dotted)
        if special is not None:
            out[name] = special(value, r)
        elif isinstance(value, BaseModel):
            out[name] = _allowed(value, dotted + ".", r)
        elif isinstance(value, list):
            out[name] = [_scalar(v, info, name) for v in value]
        else:
            out[name] = _scalar(value, info, name)
    return out


def _scalar(value: Any, info: FieldInfo, name: str) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str) and _closed(info.annotation):
        return value
    default = info.get_default(call_default_factory=True)
    if value == default or (isinstance(default, list) and value in default):
        return value if isinstance(value, str) else f"<{name}>"
    return f"<{name}>"


def _closed(annotation: Any) -> bool:
    """A ``Literal`` (possibly optional, annotated or in a list): its values are flib's."""
    origin = get_origin(annotation)
    if origin is Literal:
        return True
    if origin is Annotated:
        return _closed(get_args(annotation)[0])
    if origin in (list, Union, UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return bool(args) and all(_closed(a) for a in args)
    return False


def _url(value: str | None, _r: Redactor) -> str | None:
    """The host can name a private server; only what helps a bug report stays."""
    if value is None:
        return None
    where = "this Mac" if is_loopback_url(value) else "remote"
    return f"<{value.partition(':')[0]}, {where}>"


def _model(value: str, _r: Redactor) -> str:
    """A model flib names itself (a default, a priced Anthropic model) stays; any other
    id is replaced: a fine-tuned model's id names the organisation."""
    from file_librarian.config import NO_MODEL
    from file_librarian.onboarding import DEFAULT_MODELS, LOCAL_MODEL
    from file_librarian.providers.anthropic import PRICES

    known = {*DEFAULT_MODELS.values(), LOCAL_MODEL, NO_MODEL, DEFAULT_EMBEDDING_MODEL, *PRICES}
    return value if value in known else "<model>"


def _set(placeholder: str) -> Callable[[Any, Redactor], Any]:
    return lambda value, _r: None if value is None else placeholder


def _patterns(values: list[str], _r: Redactor) -> list[str]:
    return [_pattern(p, i) for i, p in enumerate(values, start=1)]


def _folder(value: str, r: Redactor) -> str:
    return r.named.get(value, value if value in r.keep else "<folder>")


def _text_length(what: str) -> Callable[[Any, Redactor], Any]:
    def redact(value: str | None, _r: Redactor) -> str | None:
        return value if not value else f"<{what}, {len(value)} characters>"

    return redact


_PLACEHOLDERS_ONLY = re.compile(r"(?:\{[a-z_]+\}|[ _.\-/()\[\]])+")


def _template(value: str | None, _r: Redactor) -> str | None:
    """A naming pattern or layout made only of placeholders and separators stays."""
    if value is None or _PLACEHOLDERS_ONLY.fullmatch(value):
        return value
    return "<template>"


_LANGUAGE_CODE = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?")


def _languages(values: list[str], _r: Redactor) -> list[str]:
    return [v if _LANGUAGE_CODE.fullmatch(v) else "<language>" for v in values]


def _categories(values: list[Category], r: Redactor) -> list[dict[str, Any]]:
    out = []
    for category in values:
        data = _allowed(category, "categories.", r)
        data["name"] = _folder(category.name, r)
        data["hint"] = _text_length("hint")(category.hint, r)
        data["layout"] = _template(category.layout, r)
        out.append(data)
    return out


def _inputs(values: list[InputConfig], r: Redactor) -> list[str | dict[str, Any]]:
    """``<input-N>``, with the input's own rules when it has any (patterns redacted)."""
    out: list[str | dict[str, Any]] = []
    for index, entry in enumerate(values, start=1):
        if not entry.has_rules:
            out.append(f"<input-{index}>")
            continue
        data = _allowed(entry, "inputs.", r)
        data = {k: v for k, v in data.items() if k in entry.model_fields_set}
        data["path"] = f"<input-{index}>"
        for key in ("only", "ignore"):
            if getattr(entry, key):
                data[key] = _patterns(getattr(entry, key), r)
        if entry.category is not None:
            data["category"] = _folder(entry.category, r)
        if entry.layout is not None:
            data["layout"] = _template(entry.layout, r)
        out.append(data)
    return out


_SPECIAL: dict[str, Callable[[Any, Redactor], Any]] = {
    "inputs": _inputs,
    "output_root": lambda _v, _r: "<output>",
    "database": lambda value, r: r.path(str(value)),
    "review_folder": _folder,
    "duplicates_folder": _folder,
    "categories": _categories,
    "ignore": _patterns,
    "never_send": _patterns,
    "sensitive.allow_names": _patterns,
    "naming.pattern": _template,
    "ocr.languages": _languages,
    "provider.name": lambda value, _r: value,  # one of the providers flib knows
    "provider.model": _model,
    "provider.base_url": _url,
    "provider.env_file": _set("<env-file>"),
    "provider.command": _set("<command>"),
    "provider.api_key_env": _set("<env-var>"),
    "schedule.time": lambda value, _r: value,  # HH:MM, checked
    "search.semantic.model": _model,
    "search.semantic.base_url": _url,
    "search.semantic.api_key_env": _set("<env-var>"),
    "search.semantic.query_prefix": _text_length("prefix"),
    "search.semantic.document_prefix": _text_length("prefix"),
    "search.text.exclude": _patterns,
    "search.text.exclude_categories": lambda values, r: [_folder(v, r) for v in values],
}
"""Fields whose values are redacted their own way (or known to be safe)."""


def _pattern(pattern: str, index: int) -> str:
    """Generic patterns (``*.dmg``, ``.DS_Store``) stay; anything with a name is replaced."""
    if re.fullmatch(r"\*?\.[A-Za-z0-9_-]{1,12}\*?|\.[A-Za-z0-9_.-]{1,20}|\*", pattern):
        return pattern
    return f"<pattern-{index}>"


def _api_key(section: Section, r: Redactor, config: Config | None, path: Path) -> None:
    if config is None:
        # The keys are still looked up, so none can leak through the broken file or a log.
        r.secrets += [value for value in _keys_without_config(path) if value]
        section.lines.append("source: unknown (the configuration did not load)")
        return
    # Every key flib could find, so none can leak through a log line; each read once
    # (a read from the Keychain is a run of ``security``).
    keys = [
        credentials.resolve(config.provider, spec)
        for spec in credentials.all_specs(config.provider)
    ]
    # Semantic search's own variable, if it has one (its Keychain entry was read above).
    semantic = credentials.spec_for("embeddings", config.search.semantic.api_key_env)
    if semantic is not None and all(s.env_var != semantic.env_var for s in _specs(config)):
        keys.append(credentials.resolve_spec(semantic, "environment", None))
    r.secrets += [key.value for key in keys if key.value]
    # A provider without a key reports the Anthropic one, as before keys were per provider.
    found = keys[0]
    section.lines.append(f"provider: {config.provider.name}")
    section.lines.append(f"api_key_source setting: {config.provider.api_key_source}")
    section.lines.append(f"source: {found.source}")
    env_file = config.provider.env_file
    if env_file is not None:
        private = credentials.env_file_is_private(env_file)
        state = (
            "missing" if not env_file.exists() else ("private" if private else "READABLE BY OTHERS")
        )
        section.lines.append(f"env_file: {state}")


def _specs(config: Config) -> list[credentials.KeySpec]:
    return credentials.all_specs(config.provider)


def _keys_without_config(path: Path) -> list[str | None]:
    """Every key flib could use, when the configuration did not load: each provider's
    from the environment and the Keychain, under the variable names a file that is still
    YAML gives (``api_key_env``), and from its ``env_file``. Each place is read once."""
    provider: dict[str, Any] = {}
    semantic: dict[str, Any] = {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raw = None
    if isinstance(raw, dict):
        provider = _mapping(raw.get("provider"))
        semantic = _mapping(_mapping(raw.get("search")).get("semantic"))
    env_name = provider.get("api_key_env")
    names = [env_name if isinstance(env_name, str) else None, None]
    env_semantic = semantic.get("api_key_env")
    specs = [
        credentials.spec_for("anthropic"),
        *(credentials.spec_for("openai-compat", n) for n in names),
        credentials.spec_for("embeddings", env_semantic if isinstance(env_semantic, str) else None),
        credentials.spec_for("embeddings"),
    ]
    env_file = provider.get("env_file")
    env_path = Path(env_file).expanduser() if isinstance(env_file, str) else None
    values: list[str | None] = []
    variables: set[str] = set()
    accounts: set[str] = set()
    for spec in specs:
        if spec is None or (spec.env_var in variables and spec.account in accounts):
            continue
        variables.add(spec.env_var)
        values.append(os.environ.get(spec.env_var, "").strip() or None)
        if env_path is not None:
            with contextlib.suppress(OSError, UnicodeError):
                values.append(credentials.read_env_file(env_path, spec.env_var))
        if spec.account not in accounts:
            accounts.add(spec.account)
            values.append(credentials.resolve_spec(spec, "keychain", None).value)
    return values


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _schedule(section: Section, r: Redactor, config_path: Path) -> None:
    state = scheduler.status()
    if not state.installed:
        section.lines.append("installed: no")
        return
    section.lines += [
        "installed: yes",
        f"loaded: {'yes' if state.loaded else 'no'}",
        f"mode: {state.mode}",
        f"time: {state.time or '-'}",
        f"interpreter current: {'yes' if state.interpreter_current else 'no'}",
        f"program current: {'yes' if state.program_current else 'no (flib schedule --refresh)'}",
        f"program can start: {'yes' if state.program_runs else 'no (flib schedule --refresh)'}",
        f"others can change what it loads: {_exposed(state.exposed)}",
        _notifier_line(),
        f"program: {' '.join(r.path(part) if '/' in part else part for part in state.program)}",
    ]
    if state.watch_paths:
        section.lines.append(
            f"watching: {i18n.counted(len(state.watch_paths), 'input folder')}, "
            "at most once every "
            f"{state.watch_interval_minutes} min"
        )
    scheduled = scheduler.scheduled_config()
    if scheduled is not None:
        same = os.path.realpath(scheduled) == os.path.realpath(config_path)
        section.lines.append(f"uses this configuration: {'yes' if same else 'no'}")


def _exposed(warning: str | None) -> str:
    """Whether other accounts can change what the dedicated interpreter loads, without
    the path (``scheduler.interpreter_exposure``)."""
    return "no" if warning is None else "YES (see `flib schedule --status`, SECURITY.md)"


def _menu_bar(section: Section, config_path: Path) -> None:
    """The menu bar item (#116): no path, no text but its pose and counts."""
    missing = menubar.missing_tools()
    found = menubar.summary(full=True)
    if not found.installed:
        section.lines.append("installed: no")
        if missing:
            section.lines.append(f"cannot be built here: {', '.join(missing)} missing")
        return
    section.lines += [
        "installed: yes",
        f"loaded: {'yes' if found.loaded else 'no'}",
        f"running: {'yes' if found.running else 'no'}",
        f"app: {found.problem or 'built and current'}",
    ]
    if found.config is not None:
        same = os.path.realpath(found.config) == os.path.realpath(config_path)
        section.lines.append(f"uses this configuration: {'yes' if same else 'no'}")
    seen = found.seen
    if seen is None:
        section.lines.append("last shown: nothing reported by the app yet")
        return
    try:
        age = datetime.now(UTC).timestamp() - (menubar.folder() / menubar.SEEN_NAME).stat().st_mtime
    except OSError:
        age = None
    when = "" if age is None else f", {max(0, int(age))} s ago"
    counts = ", ".join(f"{key} {seen[key]}" for key in menubar.STATE_COUNTS)
    busy = ", running" if seen["running"] else ""
    section.lines.append(f"last shown: {seen['pose']} ({counts}{busy}){when}")


def _notifier_line() -> str:
    choice = notifier.choice()
    if choice.kind == "app":
        return "notifier: app (file-librarian)"
    return f"notifier: osascript fallback ({choice.reason})"


def _database(section: Section, r: Redactor, config: Config | None, runs: int) -> None:
    path = config.database if config is not None else default_database_path()
    section.lines.append(f"file: {r.path(str(path))}")
    if not path.exists():
        section.lines.append("exists: no (created by the first run)")
        return
    latest = len(load_migrations())
    # Read-only: the doctor never creates, migrates or locks the database.
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        section.lines.append(f"schema version: {version} (this flib knows {latest})")
        for table, column in (("files", "status"), ("operations", "status")):
            counts = conn.execute(
                f"SELECT {column}, COUNT(*) FROM {table} GROUP BY {column} ORDER BY {column}"  # noqa: S608
            ).fetchall()
            summary = ", ".join(f"{status} {count}" for status, count in counts) or "none"
            section.lines.append(f"{table} by {column}: {summary}")
        for table in ("runs", "corrections", "classification_cache"):
            try:
                (count,) = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608
                section.lines.append(f"{table}: {count}")
            except sqlite3.OperationalError as exc:
                section.lines.append(f"{table}: {r.text(str(exc))}")
        # A database older than this flib (never migrated here) has no cost column yet.
        columns = {str(c[1]) for c in conn.execute("PRAGMA table_info(runs)")}
        cost = "cost_usd" if "cost_usd" in columns else "NULL"
        query = (
            "SELECT id, mode, trigger, started_at, finished_at, files_seen, files_moved,"  # noqa: S608 - a fixed column name
            f" files_review, errors, {cost} FROM runs ORDER BY id DESC LIMIT ?"
        )
        rows = conn.execute(query, (runs,)).fetchall()
    finally:
        conn.close()
    if rows:
        header = (
            "id  mode      trigger   started                    finished  seen moved review errors"
            "  cost US$"
        )
        block = [header]
        for row in rows:
            run_id, mode, trigger, started, finished, *counts, usd = row
            done = "yes" if finished else "no"
            numbers = " ".join(f"{'-' if c is None else c:>5}" for c in counts)
            price = "-" if not finished else "unknown" if usd is None else f"{usd:.4f}"
            block.append(
                f"{run_id:<3} {mode:<9} {trigger:<9} {started:<26} {done:<8} {numbers} {price:>9}"
            )
        section.blocks.append((f"Last {i18n.counted(len(rows), 'run')}", block))


def _text_index(section: Section, config: Config | None) -> None:
    """Search inside files: on or off, whether its key is in the Keychain, and counts.
    Never a word, a mark or the key (the key is not even read: ``key_state``)."""
    if config is None:
        section.lines.append("unknown (the configuration did not load)")
        return
    section.lines.append(f"enabled: {'yes' if config.search.text.enabled else 'no'}")
    problem = textindex.supported()
    section.lines.append(
        f"SQLite: {sqlite3.sqlite_version} ({'can hold it' if problem is None else 'too old'})"
    )
    section.lines.append(f"key: {textindex.key_state()}")
    path = config.database
    if not path.exists():
        section.lines.append("index: none (no database yet)")
        return
    with Store.open_read_only(path) as store:
        found = textindex.counts(store)
        marks = textindex.has_tables(store) and textindex.has_marks(store)
    if found is None:
        section.lines.append("index: none (schema older than 0024)")
        return
    states = ", ".join(f"{k} {v}" for k, v in sorted(found.by_state.items())) or "none"
    section.lines += [
        f"files by state: {states}",
        f"parts: {found.parts}",
        f"characters read: {found.chars}",
        f"marks table: {'present' if marks else 'absent'}",
        f"last run skipped: {found.skipped or 'no'}",
    ]


def _status(section: Section, r: Redactor, config: Config | None) -> None:
    """What ``flib status`` shows (it names no file), read-only like the rest."""
    if config is None:
        section.lines.append("unknown (the configuration did not load)")
        return
    status = status_mod.collect(config)
    lines = status_mod.render(status, config, private=True)
    section.lines += [r.text(line) for line in lines]
    section.lines += [r.text(line) for line in status_mod.cost_cap_lines(config)]
    _data_protection(section, status)


def _data_protection(section: Section, status: status_mod.Status) -> None:
    """Whether the Mac is locked now, and how many files the last run could not read
    because of it (macOS Data Protection; counts only)."""
    locked = protection.screen_locked()
    state = "unknown" if locked is None else "yes" if locked else "no"
    section.lines.append(f"screen locked now: {state}")
    if status.skipped is not None:
        count = status.skipped.get("locked", 0)
        section.lines.append(f"skipped in the last run as protected while locked: {count}")


def _logs(section: Section, r: Redactor, config: Config | None, count: int) -> None:
    database = config.database if config is not None else default_database_path()
    folder = logs_dir(database)
    section.lines.append(f"folder: {r.path(str(folder))}")
    if not folder.is_dir():
        section.lines.append("exists: no")
        return
    found = [*folder.glob("run-*.log"), *folder.glob("watch-run-*.log")]
    # By run id, daily and watch runs together.
    logs = sorted(
        (p for p in found if p.is_file() and not p.is_symlink()),
        key=lambda p: p.name.rsplit("-", 1)[-1],
    )
    section.lines.append(f"run logs: {len(logs)} (showing the last {min(count, len(logs))})")
    for log in logs[-count:] if count > 0 else []:
        section.blocks.append((log.name, _read_lines(log, r, limit=None)))
    for name in ("schedule.out.log", "schedule.err.log", "watch.out.log", "watch.err.log"):
        path = folder / name
        if path.is_file() and not path.is_symlink():
            lines = _read_lines(path, r, limit=SCHEDULE_LOG_LINES)
            section.blocks.append((f"{name} (last {SCHEDULE_LOG_LINES} lines)", lines))


def _read_lines(path: Path, r: Redactor, *, limit: int | None) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return [f"error: {r.text(str(exc))}"]
    if limit is not None:
        lines = lines[-limit:]
    return [r.log_line(line) for line in lines] or ["(empty)"]
