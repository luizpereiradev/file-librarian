"""``flib init``: everything in the guided first run except the questions (RF-38).

The prompts live in ``cli.py``; this module holds what can be tested without
them:

- ``detect_language`` and ``Answers``/``render_config``/``write_config``: the
  configuration ``init`` writes, short and commented, mode 600;
- ``desktop_folder`` and ``screenshot_folder``: the extra inputs ``init``
  offers (#89). The Desktop gets conservative rules (``DESKTOP_ONLY``,
  ``DESKTOP_MIN_AGE_DAYS``, folders left alone) because people keep work in
  progress there; a screenshots folder gets a fixed category, so no AI is
  asked about it, unless the person chose to have screenshots named by what
  they show (``Answers.screenshot_names``: ``name: content``, never in demo
  mode). Where macOS saves screenshots is read with ``defaults``
  (``DEFAULTS``; tests swap in a fake);
- ``pick_sample``: the most recent items in the input folders that are worth
  a trial: not hidden, not in progress or ignored, not sensitive or
  ``never_send``, not only in iCloud, and not big;
- ``run_trial``: copies that sample into a temporary folder and runs a
  *simulation* over the copies with a throwaway database;
- ``local_state`` and ``pull_model``: the fully local setup (``flib init
  --local``, #92): whether Ollama is installed and running, which of
  ``LOCAL_MODELS`` it lacks, and downloading them through Ollama's own API
  (only after the user said yes). Installing and starting Ollama itself, also
  only after a yes, is ``homebrew.py``'s.

**The trial never touches a real file or the real database.** It reads the
originals only to copy them; the configuration it runs with points
``inputs``, ``output_root`` and ``database`` into the temporary folder, which
is deleted afterwards; and it only simulates, so even the copies stay put.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from file_librarian import hashing, pipeline
from file_librarian.classifier import Estimate, Progress
from file_librarian.config import (
    BY_TYPE,
    DEFAULT_EMBEDDING_MODEL,
    Config,
    InputConfig,
    folder_key,
    is_package_name,
    is_within,
    look_alike_key,
    parse_config,
    plain_name,
    same_place,
)
from file_librarian.globs import matches_any
from file_librarian.i18n import Msg, t
from file_librarian.locales import DEFAULT_LANGUAGE, LOCALES, DefaultCategory, Language
from file_librarian.models import FileStatus
from file_librarian.providers.base import Provider
from file_librarian.providers.by_type import category_of, rest_of
from file_librarian.scanner import DAY, IN_PROGRESS_PATTERNS, item_age
from file_librarian.sensitive import sensitive_name, withheld_by_config
from file_librarian.setup_hints import example_config

MAX_ITEM_BYTES = 20 * 1024 * 1024
"""Larger files and folders are left out of the trial: copying them takes too long."""
MAX_UNIT_ENTRIES = 500
MAX_CATEGORY_NAME = 64
"""The longest category name (``config.SafeFolderName``, the Settings page's limit)."""
DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "claude-code": "haiku",
    "openai-compat": "gpt-5-mini",
    "ollama": "llama3.2",
}
OPENAI_COMPAT_URL = "https://api.openai.com/v1"
"""What ``init`` suggests for ``openai-compat``; any compatible server works."""
OLLAMA_PROBE_SECONDS = 1.0
LOCAL_MODEL = "gemma4:e4b"
"""The classification model ``flib init --local`` sets up (docs/quality.md, "Local models")."""
LOCAL_EMBEDDING_MODEL = DEFAULT_EMBEDDING_MODEL
LOCAL_MODELS = {LOCAL_MODEL: 9.5, LOCAL_EMBEDDING_MODEL: 0.6}
"""The local setup's models and their download sizes in GB, as ``ollama list`` shows them."""
LOCAL_VISION = False
"""Whether the local setup turns vision on. ``gemma4:e4b`` reads images, but on the
corpus's six images with text it gained one item in twelve at half the speed
(docs/quality.md, "Local models"), so it stays off, as flib's default."""
LOCAL_QUALITY = t("term.init.local_quality", model=LOCAL_MODEL)
"""One honest sentence about the measured gap, from docs/quality.md (a message: said in
the language of the moment when printed)."""
PULL_TIMEOUT = 600.0
"""Seconds without a word from Ollama before a download is given up."""
DEFAULTS = "/usr/bin/defaults"
"""Reads where macOS saves screenshots; tests swap in a fake (``tests/fake_defaults.py``)."""
DESKTOP_MIN_AGE_DAYS = 7
DESKTOP_ONLY = (
    "*.pdf", "*.doc", "*.docx", "*.odt", "*.rtf", "*.pages",
    "*.xls", "*.xlsx", "*.ods", "*.numbers", "*.ppt", "*.pptx", "*.odp", "*.key",
    "*.png", "*.jpg", "*.jpeg", "*.heic", "*.gif", "*.webp", "*.tif", "*.tiff",
)  # fmt: skip
"""Documents and images: all ``flib init`` lets flib take from the Desktop. Plain text,
Markdown and CSV are left out: scratch notes and exports live there."""
SCREENSHOT_LAYOUT = "{year}/{month}"
SCREENSHOT_NAMES = (
    "Screenshot*", "Screen Shot*", "Screen Recording*",  # English
    "Captura de Tela*", "Gravação de Tela*",  # Portuguese
    "Captura de pantalla*", "Grabación de pantalla*",  # Spanish
    # French
    "Capture d\u2019écran*", "Capture d'écran*", "Enregistrement de l\u2019écran*",
    "Enregistrement de l'écran*", "Enregistrement d\u2019écran*", "Enregistrement d'écran*",
    "Bildschirmfoto*", "Bildschirmaufnahme*",  # German
    "Schermata*", "Registrazione schermo*",  # Italian
    "スクリーンショット*", "画面収録*",  # Japanese
)  # fmt: skip
"""How macOS names screenshots and screen recordings in the languages it is most used in."""
SCREENSHOT_EXTENSIONS = (".png", ".jpg", ".jpeg", ".heic", ".tif", ".tiff", ".gif", ".mov", ".mp4")
SCREENSHOT_ONLY = tuple(
    f"{name}{ext}" for name in SCREENSHOT_NAMES for ext in SCREENSHOT_EXTENSIONS
)
"""The screenshots input's ``only``: nothing else in that folder is ever taken."""
SHARED_FOLDERS = (
    "", "Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music", "Library",
    "Library/Mobile Documents/com~apple~CloudDocs",
)  # fmt: skip
"""The home folder and the standard folders in it (relative to home; ``""`` is home)."""


def probe_ollama() -> list[str] | None:
    """The models a local Ollama has pulled, or ``None`` when it does not answer.

    One ``GET /v1/models`` to this Mac, with no file content; used by ``init`` to
    say where the local setup stands, and to know when a started Ollama answers.
    """
    from file_librarian.providers import ProviderError, ollama

    try:
        return ollama.installed_models(timeout=OLLAMA_PROBE_SECONDS)
    except ProviderError:
        return None


@dataclass(frozen=True, slots=True)
class LocalState:
    """Where this Mac stands for the fully local setup."""

    command: str | None
    """The ``ollama`` executable, if installed."""
    models: list[str] | None
    """The models Ollama has pulled; ``None`` when it does not answer (not running)."""

    @property
    def missing(self) -> list[str]:
        from file_librarian.providers.ollama import has_model

        return [m for m in LOCAL_MODELS if not has_model(self.models or [], m)]


def local_state() -> LocalState:
    from file_librarian.providers import ollama

    return LocalState(ollama.ollama_command(), probe_ollama())


def pull_model(model: str, progress: Callable[[str], None]) -> None:
    """Download ``model`` into the Ollama on this Mac (``POST /api/pull``), reporting
    each step and the download in steps of 10%. Raises ``ProviderError`` if it fails."""
    from file_librarian import config as config_module
    from file_librarian.providers.base import ProviderError
    from file_librarian.providers.http import build_opener
    from file_librarian.providers.ollama import native_root

    root = native_root(config_module.OLLAMA_BASE_URL)
    request = urllib.request.Request(  # noqa: S310 - http(s) only, checked by config
        root + "/api/pull",
        data=json.dumps({"model": model, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    shown: set[str] = set()
    try:
        with build_opener(root).open(request, timeout=PULL_TIMEOUT) as response:
            for raw in response:
                event = _pull_event(raw)
                if event.get("error"):
                    raise ProviderError(f"Ollama could not pull {model}: {event['error']}")
                status = str(event.get("status", ""))
                if status == "success":
                    progress(f"{model}: done")
                    return
                total, done = event.get("total"), event.get("completed")
                if isinstance(total, int) and isinstance(done, int) and total > 0:
                    status = f"downloading {done * 10 // total * 10}%"
                if status and status not in shown:
                    shown.add(status)
                    progress(f"{model}: {status}")
    except urllib.error.HTTPError as exc:
        raise ProviderError(f"Ollama could not pull {model}: HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise ProviderError(f"cannot reach Ollama to pull {model}: {exc}") from None
    raise ProviderError(f"the download of {model} stopped before it finished")


def _pull_event(raw: bytes) -> dict[str, object]:
    try:
        event = json.loads(raw)
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


def detect_language(environ: Mapping[str, str] | None = None) -> Language:
    """``pt-BR`` when the shell's locale is Portuguese, else the default (``en``)."""
    env = os.environ if environ is None else environ
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(name, "")
        if value:
            return "pt-BR" if value.lower().startswith("pt") else DEFAULT_LANGUAGE
    return DEFAULT_LANGUAGE


def display_path(path: Path) -> str:
    """``path`` with the home folder written as ``~``."""
    home = Path.home()
    if path != home and path.is_relative_to(home):
        return f"~/{path.relative_to(home)}"
    return str(path)


def default_output_root(input_folder: Path, language: Language) -> Path:
    return input_folder / LOCALES[language].output_folder


# --- The configuration file ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Answers:
    language: Language
    input_folder: Path
    output_root: Path
    review_folder: str
    provider: str
    vision: bool = False
    command: Path | None = None
    """The ``claude`` executable, when the daily run would not find it on its own."""
    model_name: str | None = None
    """The model, when it was asked for (``openai-compat``, ``ollama``)."""
    base_url: str | None = None
    """``openai-compat``: the server's API root."""
    desktop: Path | None = None
    """The Desktop, added with conservative rules (``DESKTOP_ONLY``...)."""
    screenshots: Path | None = None
    """A screenshots folder, added with a fixed category and a year/month layout."""
    screenshot_names: bool = False
    """With ``screenshots``: name each by what it shows (``name: content``), one AI call
    per screenshot with something to send. Never in demo mode."""
    semantic: bool = False
    """Turn on semantic search with ``LOCAL_EMBEDDING_MODEL`` in Ollama (the local setup)."""
    categories: tuple[DefaultCategory, ...] | None = None
    """The categories to write instead of the language's starters: folders already in
    ``output_root`` (``existing_categories``), alone or with the starters; the types'
    categories for ``by-type`` (``by_type_answers``)."""
    folders: tuple[str, ...] = ()
    """The folders already in ``output_root`` taken as categories."""

    @property
    def model(self) -> str:
        return self.model_name or DEFAULT_MODELS.get(self.provider, "offline")

    @property
    def asks_ai(self) -> bool:
        return self.provider not in ("fake", BY_TYPE)

    @property
    def content_names(self) -> bool:
        """Screenshots named by what they show: asked for, a screenshots folder added,
        and an AI to name them (not in demo mode, nor by type)."""
        return self.screenshot_names and self.screenshots is not None and self.asks_ai


def _q(value: str) -> str:
    """A YAML double-quoted scalar (JSON strings are valid YAML)."""
    return json.dumps(value, ensure_ascii=False)


def _inputs_block(answers: Answers) -> str:
    lines = [f"  - {_q(display_path(answers.input_folder))}"]
    if answers.desktop is not None:
        lines += [
            "  # People keep work in progress on the Desktop: only documents and images",
            f"  # that have not changed for {DESKTOP_MIN_AGE_DAYS} days are taken, and folders "
            "are left alone.",
            f"  - path: {_q(display_path(answers.desktop))}",
            *_flow("    only: ", DESKTOP_ONLY),
            f"    min_age_days: {DESKTOP_MIN_AGE_DAYS}",
            "    folders: ignore",
        ]
    if answers.screenshots is not None:
        category = screenshots_category(answers)
        if answers.content_names:
            about = [
                "  # Screenshots: filed by year and month, each named by what it shows: the",
                "  # text read from it on this Mac (and the image, with vision on) goes to the",
                "  # provider, one call each. Screen recordings and screenshots with no text",
                "  # keep their names. Only what macOS names as a screenshot or screen",
                "  # recording is taken; folders and everything else there are left alone.",
            ]
        else:
            about = [
                "  # Screenshots: filed by year and month with no AI call (and no cost). Only",
                "  # what macOS names as a screenshot or screen recording is taken; folders",
                "  # and everything else there are left alone.",
            ]
        lines += [
            *about,
            f"  - path: {_q(display_path(answers.screenshots))}",
            f"    category: {_q(category)}",
            *(["    name: content"] if answers.content_names else []),
            f"    layout: {_q(SCREENSHOT_LAYOUT)}",
            *_flow("    only: ", SCREENSHOT_ONLY),
            "    folders: ignore",
        ]
    return "\n".join(lines)


def _flow(prefix: str, items: tuple[str, ...], width: int = 88) -> list[str]:
    """``prefix`` and a YAML flow list of ``items``, wrapped at ``width`` columns."""
    lines: list[str] = []
    start = f"{prefix}["
    pad = " " * len(start)
    line = start
    for i, item in enumerate(items):
        text = _q(item) + ("]" if i == len(items) - 1 else ",")
        fresh = line in (start, pad)
        joined = line + text if fresh else f"{line} {text}"
        if len(joined) > width and not fresh:
            lines.append(line)
            line = pad + text
        else:
            line = joined
    lines.append(line)
    return lines


def screenshots_category(answers: Answers) -> str:
    """The category a screenshots folder is filed into: the language's (Screenshots,
    Capturas de tela), or a category of the answers that is the same folder on disk
    (``screenshots``, an existing folder taken as a category)."""
    name = LOCALES[answers.language].screenshots_category
    for category in answers.categories or ():
        if folder_key(category.name) == folder_key(name):
            return category.name
    return name


def _categories_block(answers: Answers) -> str:
    """The categories, written out when the configuration needs them: the language's
    starters differ from its defaults (English), folders already there were taken as
    categories, or a screenshots folder needs its category. Written out, a category
    added later never drops the others."""
    locale = LOCALES[answers.language]
    chosen = answers.categories
    if answers.screenshots is None and locale.starter_categories is None and chosen is None:
        return ""
    what = "plus one for screenshots" if answers.screenshots is not None else "written out"
    if answers.provider == BY_TYPE:
        lines = [
            "",
            "# Files are sorted into the categories named after a type of file; the last one",
            "# takes the rest. Renamed, a type's category is no longer found and its files go to",
            "# the last one; with that one renamed, they wait in review. The hints and",
            "# rename: false matter once an AI is set.",
        ]
    else:
        lines = [
            "",
            f"# The categories the AI chooses from ({what}). A hint tells the AI what",
            "# belongs in a category; rename: false keeps file names as they are. Add, rename",
            "# or remove them here or on the Settings page of `flib ui`.",
        ]
    if chosen is not None and (answers.folders or answers.provider != BY_TYPE):
        lines += [
            "# Folders already in output_root are categories here, each with a hint made",
            "# from its name only: a better hint helps the AI choose.",
        ]
    lines.append("categories:")
    for category in chosen if chosen is not None else locale.starters:
        lines.append(f"  - name: {_q(category.name)}")
        if category.hint:
            lines.append(f"    hint: {_q(category.hint)}")
        if not category.rename:
            lines.append("    rename: false")
    taken = {folder_key(c.name) for c in chosen or ()}
    if answers.screenshots is not None and folder_key(locale.screenshots_category) not in taken:
        lines += [
            f"  - name: {_q(locale.screenshots_category)}",
            "    rename: false",
        ]
    return "\n".join(lines) + "\n"


def _search_block(answers: Answers) -> str:
    if not answers.semantic:
        return ""
    return f"""
search:
  semantic:
    # Find files by meaning, with embeddings from Ollama on this Mac. Only what the
    # index holds (names, tags, descriptions) is embedded, never file content.
    enabled: true
    model: {_q(LOCAL_EMBEDDING_MODEL)}
"""


def render_config(answers: Answers) -> str:
    """The configuration ``init`` writes: the answers, with a comment on each."""
    model = f"\n  model: {answers.model}" if answers.provider != BY_TYPE else ""
    command = (
        f"\n  command: {_q(display_path(answers.command))}  # found by `flib init`"
        if answers.command is not None
        else ""
    )
    if answers.base_url is not None:
        command += f"\n  base_url: {_q(answers.base_url)}"
    if answers.provider == "ollama" and answers.vision:
        command += "\n  vision: true  # the model reads images (measured: docs/quality.md)"
    if answers.provider == "openai-compat":
        command += (
            "\n  # US$ per million tokens; while both are 0 the cost cap below cannot stop a run"
            "\n  price_input_per_mtok: 0"
            "\n  price_output_per_mtok: 0"
        )
    return f"""\
# file-librarian configuration, written by `flib init`.
# Everything not set here has a default. Every setting, with its default and a
# hint, is in {example_config()}
# Check a change with: flib check-config

# Language of generated names and descriptions, and of the default folder and
# category names: en | pt-BR.
language: {answers.language}

# Folders to keep organized. Only their top level is read.
inputs:
{_inputs_block(answers)}

# Category folders are created here. Files flib is unsure about go to
# review_folder, inside it, for you to decide.
output_root: {_q(display_path(answers.output_root))}
review_folder: {_q(answers.review_folder)}

provider:
  # anthropic: the Anthropic API, key in the macOS Keychain (`flib key set`)
  # claude-code: your Claude subscription through the Claude Code CLI, no key
  # ollama: a local model through Ollama, nothing leaves this Mac
  # openai-compat: any OpenAI-compatible API at base_url
  #   (key: `flib key set --provider openai-compat`)
  # by-type: no AI and nothing sent: files are sorted by extension into the
  #   categories below that name a type, and keep their names. For names and finer
  #   categories later: set an AI above and its model, then `flib reprocess --rename`
  # fake: demo mode, no AI and nothing sent: every file goes to the catch-all
  #   category; automatic runs are paused (`flib init` again sets up a real AI)
  name: {answers.provider}{model}{command}

limits:
  max_cost_usd_per_run: 1.00  # estimated; files left over wait for the next run

vision:
  # true sends images (shrunk, without EXIF or GPS metadata) and the first pages
  # of scanned PDFs to the model; false classifies them from name and metadata.
  # Has no effect with claude-code; ollama and openai-compat also need
  # provider.vision: true, and read images only.
  enabled: {"true" if answers.vision else "false"}
{_categories_block(answers)}{_search_block(answers)}
spotlight:
  # true writes each filed file's description into its Spotlight comment, so
  # Spotlight finds it by what it is about; a comment you wrote is never changed
  comment: true

schedule:
  time: "12:30"  # the daily run, 24-hour local time; applied by `flib schedule`
"""


def check_answers(answers: Answers) -> Config:
    """Validate the configuration the answers would produce; raises ``ConfigError``."""
    import yaml

    return parse_config(yaml.safe_load(render_config(answers)))


_SCHEDULE_BLOCK = re.compile(r"^schedule:\n((?:[ \t]+[^\n]*\n|\n)*)", re.MULTILINE)


def set_schedule_mode(path: Path, mode: str) -> bool:
    """Write ``schedule.mode`` into the configuration ``flib init`` wrote, so `flib schedule`
    keeps the mode chosen. ``False`` (nothing changed) when the file has no ``schedule``
    section of that shape or already sets a mode."""
    text = path.read_text(encoding="utf-8")
    block = _SCHEDULE_BLOCK.search(text)
    if block is None or re.search(r"^\s+mode:", block.group(1), re.MULTILINE):
        return False
    line = f"  mode: {mode}  # daily | watch (as files arrive) | both\n"
    write_config(path, text[: block.end(1)].rstrip("\n") + "\n" + line + text[block.end(1) :])
    return True


def write_config(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically, readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    tmp.replace(path)


# --- More inboxes: the Desktop and screenshots (#89) ---------------------------------


def desktop_folder() -> Path | None:
    """The Desktop, if there is one."""
    desktop = Path.home() / "Desktop"
    return desktop if desktop.is_dir() else None


def screenshot_folder(timeout: float = 5.0) -> Path | None:
    """Where macOS saves screenshots (``com.apple.screencapture location``).

    Unset, that is the Desktop. ``None`` when ``defaults`` cannot be run or the
    folder it names does not exist. Nothing is written.
    """
    try:
        # A fixed binary and arguments; nothing from the user goes in.
        result = subprocess.run(  # noqa: S603
            [DEFAULTS, "read", "com.apple.screencapture", "location"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        folder = Path.home() / "Desktop"  # the key is unset: the default place
    else:
        raw = result.stdout.strip()
        if not raw:
            return None
        folder = Path(os.path.normpath(Path(raw).expanduser()))
    return folder if folder.is_absolute() and folder.is_dir() else None


def shared_folder(folder: Path) -> bool:
    """``folder`` is the home folder or one of the standard folders in it (Desktop,
    Documents, Pictures, iCloud Drive...): it holds more than screenshots."""
    home = Path.home()
    return any(same_place(folder, home / name) for name in SHARED_FOLDERS)


def count_matching(folder: Path, patterns: tuple[str, ...]) -> int:
    """How many visible items at the top of ``folder`` match ``patterns`` (nothing is read)."""
    try:
        with os.scandir(folder) as entries:
            return sum(
                1
                for entry in entries
                if not entry.name.startswith(".") and matches_any(entry.name, patterns)
            )
    except OSError:
        return 0


# --- Folders already in the output root ----------------------------------------------

MAX_OFFERED_FOLDERS = 40
"""Folders already in ``output_root`` that ``flib init`` offers as categories, at most."""
MAX_LISTED_ENTRIES = 2000
"""Entries of ``output_root`` read, at most, to find them: a folder of thousands of
items is not read to its end."""
SYSTEM_FOLDERS = frozenset(
    folder_key(name)
    for name in (
        "Applications", "Library", "System", "node_modules", "__pycache__",
        "lost+found", "System Volume Information", "Network Trash Folder",
        "Temporary Items", "venv", "site-packages",
    )
)  # fmt: skip
"""Folders that hold software or the system's own files, never offered as categories."""
DISK_FOLDERS = frozenset(
    folder_key(name)
    for name in ("Users", "Volumes", "private", "opt", "usr", "bin", "sbin", "cores", "dev")
)  # fmt: skip
"""More of the system's folders, never offered when ``output_root`` is the disk itself."""
HOME_FOLDERS = frozenset(
    folder_key(name)
    for name in ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public")
)  # fmt: skip
"""The standard folders of a home folder, never offered when ``output_root`` is the home
folder itself: they are places, not kinds of file."""
CategoryChoice = Literal["existing", "default", "both"]
CATEGORY_CHOICES: tuple[CategoryChoice, ...] = ("existing", "default", "both")


@dataclass(frozen=True, slots=True)
class ExistingFolders:
    """The folders at the top of ``output_root`` that can be categories, and why others
    cannot (each name as found; ``why`` a message)."""

    names: tuple[str, ...] = ()
    """Usable as category names, in the composed Unicode form (NFC), sorted."""
    skipped: tuple[tuple[str, Msg], ...] = ()
    left_out: int = 0
    """Usable folders past ``MAX_OFFERED_FOLDERS``, not offered."""
    cut: bool = False
    """``output_root`` holds more than ``MAX_LISTED_ENTRIES`` entries: not all were read."""
    flib_folders: bool = False
    """flib's own review or duplicates folder is there (in any language it speaks)."""

    @property
    def like_a_library(self) -> bool:
        """It looks like a library flib already filed: flib's own folders are there, or a
        folder looks like one of flib's categories (in any language)."""
        starters = _starters_by_key()
        return self.flib_folders or any(look_alike_key(n) in starters for n in self.names)


def _never_offered(entry: os.DirEntry[str], places: frozenset[str]) -> bool:
    """Not a candidate at all, and not worth a line: hidden (a dot, a ``$``, the hidden
    flag), not a folder, a package or bundle (``.app``, ``.photoslibrary``) or a folder
    of software or the system (``SYSTEM_FOLDERS``, and ``places``: those of the disk or
    of the home folder, when the root is one of them)."""
    name = entry.name
    if name.startswith((".", "$")) or is_package_name(name):
        return True
    if folder_key(name) in SYSTEM_FOLDERS or folder_key(name) in places:
        return True
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return True
    return not stat.S_ISDIR(st.st_mode) or bool(st.st_flags & stat.UF_HIDDEN)


def _reserved_names(review_folder: str) -> list[str]:
    """flib's own folders, in every language it speaks, and the review folder chosen."""
    names = [review_folder]
    for locale in LOCALES.values():
        names += [locale.review_folder, locale.duplicates_folder]
    return names


def _name_problem(name: str, review_folder: str, kept: dict[str, str]) -> Msg | None:
    """Why the folder ``name`` cannot be a category, or ``None``. The rules of a name no
    person typed (as Review's "Add the suggested category"): at most 64 characters,
    nothing invisible, only plain letters, digits and a little punctuation
    (``config.plain_name``), nothing that looks like flib's own folders or like a
    folder already taken (``kept``: look-alike key to name, ``config.look_alike_key``),
    so two spellings of one folder never become two categories."""
    if len(name) > MAX_CATEGORY_NAME:
        return t("term.init.existing.why.too_long", limit=MAX_CATEGORY_NAME)
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name):
        return t("term.init.existing.why.invisible")
    composed = unicodedata.normalize("NFC", name)
    key = look_alike_key(composed)
    if any(look_alike_key(special) == key for special in _reserved_names(review_folder)):
        return t("term.init.existing.why.reserved")
    if not plain_name(composed):
        return t("term.init.existing.why.characters")
    if key in kept:
        return t("term.init.existing.why.like", other=kept[key])
    return None


def _starters_by_key() -> dict[str, int]:
    """Every language's starter categories by look-alike key, to their place in the list:
    the languages list the same starters in the same order (Finance is Financeiro)."""
    found: dict[str, int] = {}
    for locale in LOCALES.values():
        for i, starter in enumerate(locale.starters):
            found.setdefault(look_alike_key(starter.name), i)
    return found


def _places(root: Path) -> frozenset[str]:
    """The folders never offered because of where ``root`` is: the disk, the home folder."""
    if same_place(root, Path(root.anchor or "/")):
        return DISK_FOLDERS
    if same_place(root, Path.home()):
        return HOME_FOLDERS
    return frozenset()


def _is_link(entry: os.DirEntry[str]) -> bool | None:
    """Whether ``entry`` is a link; ``None`` when that cannot be told (some network
    volumes refuse it): such an entry is left out."""
    try:
        return entry.is_symlink()
    except OSError:
        return None


def _preferred(name: str) -> tuple[str, int, str, str]:
    """The order look-alikes are taken in, the first winning: by look, then the one with
    fewer digits a reader takes for letters (``Notes`` before ``N0tes``)."""
    return (look_alike_key(name), sum(c in "01" for c in name), folder_key(name), name)


def existing_folders(root: Path, review_folder: str) -> ExistingFolders:
    """The folders at the top of ``root`` (``output_root``) that can be categories.

    Only names are read, from one listing of ``root`` (at most ``MAX_LISTED_ENTRIES``
    entries): nothing inside a folder is listed or opened, no link is followed (a link
    is listed as skipped), and nothing is written. ``root`` missing, unreadable or
    empty gives nothing."""
    try:
        with os.scandir(root) as listing:
            entries = list(itertools.islice(listing, MAX_LISTED_ENTRIES + 1))
    except OSError:
        return ExistingFolders()
    cut = len(entries) > MAX_LISTED_ENTRIES
    places = _places(root)
    own = {folder_key(n) for n in _reserved_names(review_folder)}
    candidates: list[str] = []
    skipped: list[tuple[str, Msg]] = []
    flib_folders = False
    for entry in entries[:MAX_LISTED_ENTRIES]:
        link = _is_link(entry)
        if link is None:
            continue
        if link:
            if not entry.name.startswith((".", "$")):
                skipped.append((entry.name, t("term.init.existing.why.link")))
        elif not _never_offered(entry, places):
            candidates.append(entry.name)
            flib_folders = flib_folders or folder_key(entry.name) in own
    kept: dict[str, str] = {}
    for name in sorted(candidates, key=_preferred):
        problem = _name_problem(name, review_folder, kept)
        if problem is None:
            composed = unicodedata.normalize("NFC", name)
            kept[look_alike_key(composed)] = composed
        else:
            skipped.append((name, problem))
    names = sorted(kept.values(), key=lambda n: (folder_key(n), n))
    return ExistingFolders(
        tuple(names[:MAX_OFFERED_FOLDERS]),
        tuple(sorted(skipped, key=lambda s: folder_key(s[0]))),
        max(0, len(names) - MAX_OFFERED_FOLDERS),
        cut,
        flib_folders,
    )


def folder_hint(name: str, language: Language) -> str:
    """A neutral hint for a folder taken as a category, made from its name only: nothing
    is read from the folder and nothing is sent to find a better one."""
    return t("term.init.existing.hint", name=name).text(language)


def existing_categories(
    names: tuple[str, ...], choice: CategoryChoice, language: Language
) -> tuple[DefaultCategory, ...] | None:
    """The categories for ``choice``: ``None`` for the language's starters (``default``,
    or no folder to take); ``existing``, the folders; ``both``, the starters and then the
    folders. A folder that looks like a starter (in any language) gets that starter's
    hint and ``rename`` in ``language`` (``Finance`` in Portuguese: Financeiro's), with
    its own spelling; any other folder gets a hint made from its name. The catch-all
    category is always there, once and last: a folder that looks like the language's
    (Other, Outros), else like another language's, else the language's own; another
    catch-all folder is then an ordinary one."""
    if choice == "default" or not names:
        return None
    starters = LOCALES[language].starters
    fallback = starters[-1]
    by_key = {look_alike_key(name): name for name in names}
    known = _known_categories(language)
    found: list[DefaultCategory] = []
    if choice == "both":
        for starter in starters[:-1]:
            spelled = by_key.pop(look_alike_key(starter.name), starter.name)
            found.append(DefaultCategory(spelled, starter.hint, starter.rename))
    fallbacks = [fallback.name] + [
        locale.starters[-1].name for locale in LOCALES.values() if locale.language != language
    ]
    catch_all = next(
        (by_key.pop(k) for k in map(look_alike_key, fallbacks) if k in by_key), fallback.name
    )
    for key, name in by_key.items():
        found.append(_taken_folder(name, known.get(key), language))
    found.append(DefaultCategory(catch_all, fallback.hint, fallback.rename))
    return tuple(found)


def _known_categories(language: Language) -> dict[str, DefaultCategory]:
    """flib's own categories in every language (its AI set, then the types' ones), by
    look-alike key, as ``language`` has them; the catch-all ones left out."""
    own = LOCALES[language]
    found: dict[str, DefaultCategory] = {}
    for locale in LOCALES.values():
        for theirs, ours in zip(locale.starters[:-1], own.starters[:-1], strict=True):
            found.setdefault(look_alike_key(theirs.name), ours)
    for locale in LOCALES.values():
        for kind, category in locale.kind_categories.items():
            found.setdefault(look_alike_key(category.name), own.kind_categories[kind])
    return found


def _taken_folder(name: str, same: DefaultCategory | None, language: Language) -> DefaultCategory:
    """The folder ``name`` as a category: with the hint and ``rename`` of the flib category
    it looks like (``same``), else a hint made from its name."""
    if same is None:
        return DefaultCategory(name, folder_hint(name, language))
    return DefaultCategory(name, same.hint, same.rename)


def by_type_answers(answers: Answers) -> Answers:
    """``answers`` for ``by-type``: a category per type of file, whatever was chosen for
    the folders already there, since files are sorted into nothing else. A folder
    taken that is a type's category (in any language, or looking like it) is that
    category, as spelled, and one for video and audio together takes both. The others
    stay as categories after them, for files moved by hand and for an AI later. The
    catch-all category comes last."""
    language = answers.language
    names = answers.folders
    left = list(names)
    known = _known_categories(language)
    found: list[DefaultCategory] = []
    for kind, category in LOCALES[language].kind_categories.items():
        spelled = category_of(kind, names, language)
        if spelled is None:
            found.append(category)
        elif spelled in left:  # not there: the folder already taken for another type
            left.remove(spelled)
            found.append(_taken_folder(spelled, known.get(look_alike_key(spelled)), language))
    fallback = LOCALES[language].starters[-1]
    last = rest_of(left, language) or fallback.name
    found += [_taken_folder(n, known.get(look_alike_key(n)), language) for n in left if n != last]
    found.append(DefaultCategory(last, fallback.hint, fallback.rename))
    return replace(
        answers, provider=BY_TYPE, model_name=None, categories=tuple(found), vision=False
    )


# --- The sample ----------------------------------------------------------------------


def _small_unit(root: Path) -> bool:
    """A folder small enough to copy, with nothing inside that is only in iCloud."""
    total = entries = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for name in [*dirnames, *filenames]:
                st = os.lstat(Path(dirpath, name))
                if hashing.is_dataless(st):
                    return False  # before os.walk lists it, which would download it
                entries += 1
                if stat.S_ISREG(st.st_mode):
                    total += st.st_size
                if entries > MAX_UNIT_ENTRIES or total > MAX_ITEM_BYTES:
                    return False
    except OSError:
        return False
    return True


def _sample_time(
    entry: os.DirEntry[str], config: Config, rules: InputConfig, now: float
) -> float | None:
    """The item's modification time if it belongs in a trial, else ``None``.

    The input's own rules hold as in a real run: its ``ignore`` and ``only``
    patterns, its ``folders`` and its ``min_age_days``.
    """
    name = entry.name
    if name.startswith(".") or entry.is_symlink():
        return None
    if matches_any(name, (*IN_PROGRESS_PATTERNS, *config.ignore, *rules.ignore)):
        return None
    if rules.only is not None and not matches_any(name, rules.only):
        return None
    if sensitive_name(name, config.sensitive.allow_names) or withheld_by_config(
        name, config.never_send
    ):
        return None
    path = Path(entry.path)
    if is_within(path, config.output_root):
        return None
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return None
    if st.st_flags & stat.UF_HIDDEN or hashing.is_dataless(st):
        return None
    if item_age(st, now) < rules.min_age_days * DAY:
        return None
    if stat.S_ISREG(st.st_mode):
        return st.st_mtime if 0 < st.st_size <= MAX_ITEM_BYTES else None
    if stat.S_ISDIR(st.st_mode) and config.folders_for(rules) == "as_unit" and _small_unit(path):
        return st.st_mtime
    return None


def pick_sample(config: Config, size: int, *, now: float | None = None) -> list[Path]:
    """Up to ``size`` of the most recent items worth a trial, newest first.

    Inputs with a fixed category are left out: the trial copies the sample into one
    folder with no rules, where the AI would choose their category (even with
    ``name: content``, it only names them).
    """
    now = time.time() if now is None else now
    found: list[tuple[float, Path]] = []
    for rules in config.inputs:
        if rules.category is not None:
            continue
        try:
            with os.scandir(rules.path) as entries:
                for entry in entries:
                    when = _sample_time(entry, config, rules, now)
                    if when is not None:
                        found.append((when, Path(entry.path)))
        except OSError:
            continue  # a missing or blocked folder: the real run reports it
    found.sort(key=lambda item: (-item[0], str(item[1])))
    return [path for _, path in found[:size]]


def copy_sample(paths: list[Path], into: Path) -> list[Path]:
    """Copy ``paths`` into ``into`` with their dates and extended attributes."""
    copies = []
    for path in paths:
        target = into / path.name
        if target.exists():
            continue  # the same name in two input folders: one is enough
        try:
            if path.is_dir():
                shutil.copytree(path, target, symlinks=True)
            else:
                shutil.copy2(path, target, follow_symlinks=False)
        except OSError:
            shutil.rmtree(target, ignore_errors=True)
            continue
        copies.append(target)
    return copies


# --- The trial -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TrialItem:
    name: str
    status: FileStatus
    destination: Path | None
    """Relative to ``output_root``; ``None`` when the item would stay."""
    reason: str


@dataclass(slots=True)
class Trial:
    sampled: int
    items: list[TrialItem] = field(default_factory=list)
    cost_usd: float = 0.0
    deferred: int = 0

    def count(self, status: FileStatus) -> int:
        return sum(1 for item in self.items if item.status is status)

    def by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.items:
            if item.status is FileStatus.ORGANIZED and item.destination is not None:
                folder = item.destination.parts[0]
                counts[folder] = counts.get(folder, 0) + 1
        return counts


def trial_config(config: Config, root: Path, inbox: Path, files: int) -> Config:
    """``config`` with every path inside ``root``, so nothing real can be touched."""
    data = config.model_dump(mode="json")
    data["inputs"] = [str(inbox)]
    data["output_root"] = str(root / "library")
    data["database"] = str(root / "index" / "library.db")
    data["limits"] = data["limits"] | {"stable_seconds": 0, "max_files_per_run": max(files, 1)}
    return parse_config(data)


def run_trial(
    config: Config,
    provider: Provider,
    sample: list[Path],
    *,
    progress: Progress | None = None,
    before_send: Callable[[Estimate], bool] | None = None,
) -> Trial | None:
    """Simulate a run over copies of ``sample`` in a temporary folder, then delete it.
    ``progress`` hears of each copy before it is classified; ``before_send`` decides
    whether the copies go to the provider at all, as for ``flib simulate``
    (``pipeline.run``): ``None`` when it said no, with nothing sent."""
    with tempfile.TemporaryDirectory(prefix="flib-init-") as tmp:
        root = Path(tmp)
        inbox = root / "sample"
        inbox.mkdir()
        copies = copy_sample(sample, inbox)
        cfg = trial_config(config, root, inbox, len(copies))
        outcome = pipeline.run(
            cfg, provider, simulate=True, progress=progress, before_send=before_send
        )
        if outcome.declined:
            return None
        items = [
            TrialItem(
                item.context.path.name,
                item.status,
                item.destination.relative_to(cfg.output_root) if item.destination else None,
                item.reason,
            )
            for item in outcome.plan.items
        ]
        return Trial(len(copies), items, outcome.cost_usd, outcome.deferred)
