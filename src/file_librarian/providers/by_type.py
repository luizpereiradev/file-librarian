"""Filing by the type of file, with no AI: the ``by-type`` provider.

Every answer comes from ``KIND_OF``, a fixed table from file extension to kind
(``locales.FileKind``: images, documents, spreadsheets...). Nothing is read from the
file, no connection is ever opened and there is no key, model or cost. The answer
is only a category: no name is proposed (the planner keeps the file's own), and the
description and confidence the schema asks for are never stored (``Decision.by_type``).

The category of a kind is looked up by name among those configured
(``category_of``): the name ``flib init`` writes for it, in the configuration's language
first and then in any other, or the wider category of flib's AI set that holds the
kind (``WIDER``). A kind with no such category, an extension not in the table, a
file with no extension and a plain folder all go to the catch-all category (Other,
Outros, in any language: ``rest_of``). A configuration with none sends them to review
(``planner``), never to an arbitrary category.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Sequence
from pathlib import Path

from file_librarian.classifier import name_tags
from file_librarian.config import Config, folder_key, is_package_name, look_alike_key
from file_librarian.locales import KINDS, LOCALES, FileKind, Language, Locale
from file_librarian.models import WITHHELD, Classification, FileContext, Rules
from file_librarian.providers.base import Usage

EXTENSIONS: dict[FileKind, str] = {
    "documents": "pdf doc docx docm dot dotx dotm odt ott pages rtf rtfd txt text md markdown "
    "rst tex wpd wps xps oxps epub mobi azw azw3 fb2 djvu eml emlx msg webarchive mht mhtml",
    "spreadsheets": "xls xlsx xlsm xlsb xlt xltx xltm ods ots numbers csv tsv",
    "presentations": "ppt pptx pptm pps ppsx ppsm pot potx potm odp otp key",
    "images": "jpg jpeg jpe jfif png apng gif webp heic heif avif tif tiff bmp svg svgz ico icns "
    "psd psb ai eps xcf sketch fig raw dng cr2 cr3 nef arw orf rw2 raf",
    "video": "mp4 m4v mov avi mkv webm wmv flv mpg mpeg mpe m2ts mts 3gp 3g2 ogv vob srt vtt",
    "audio": "mp3 m4a m4b m4p m4r aac wav aif aiff aifc flac alac ogg oga opus wma mid midi amr "
    "caf m3u m3u8",
    "archives": "zip zipx rar 7z tar gz tgz bz2 tbz tbz2 xz txz zst tzst lz lz4 lzma z cab sit "
    "sitx cpio",
    "installers": "dmg pkg mpkg app iso exe msi msix appx deb rpm apk ipa xip appimage flatpak",
    "code": "py pyw ipynb js mjs cjs jsx ts tsx java kt kts c h cc cpp cxx hpp m mm cs go rs rb "
    "php pl swift scala sh bash zsh fish command bat cmd ps1 lua r jl dart sql html htm css scss "
    "sass less vue svelte json jsonl ndjson geojson xml xsd yaml yml toml ini cfg conf plist "
    "diff patch jar war db sqlite sqlite3 parquet",
}
"""Each kind's extensions, without the dot. Only the last one of a name counts, so
``backup.tar.gz`` is an archive by its ``.gz``."""
KIND_OF: dict[str, FileKind] = {
    f".{extension}": kind for kind, listed in EXTENSIONS.items() for extension in listed.split()
}
WIDER: dict[FileKind, tuple[str, ...]] = {
    "video": ("Video and audio", "Vídeos e áudio"),
    "audio": ("Video and audio", "Vídeos e áudio"),
}
"""Categories of flib's AI set that hold a kind among others, taken when the kind has no
category of its own: a configuration written for an AI can switch to ``by-type``."""


def kind_of(context: FileContext) -> FileKind | None:
    """The kind of ``context`` by its extension, in any case; ``None`` when the table does
    not say. A folder has one only when macOS shows it as a single item (``Notes.app``)
    or it is a document saved as a folder (``Plan.pages``): in any other folder's name
    the dot means nothing (``site.js``). A ``.key`` file is a presentation only when it is
    one inside: key files of other programs have that ending too. One matching
    ``never_send`` is never opened, so it has no kind."""
    extension = context.path.suffix.lower()
    if context.is_unit and not (
        is_package_name(context.path.name) or extension in DOCUMENT_PACKAGES
    ):
        return None
    if extension == ".key" and not context.is_unit:
        withheld = context.metadata.content == WITHHELD
        return "presentations" if not withheld and _is_zip(context.path) else None
    return KIND_OF.get(extension)


def _is_zip(path: Path) -> bool:
    """``path`` is a regular file (no link followed, no named pipe waited for) that starts
    like a zip container, as a Keynote file saved as one file does."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return False
        # A link or a pipe swapped in since: refused, and no wait.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        return stat.S_ISREG(os.fstat(fd).st_mode) and os.read(fd, 4) == b"PK\x03\x04"
    except OSError:
        return False
    finally:
        os.close(fd)


DOCUMENT_PACKAGES = frozenset({".pages", ".numbers", ".key"})
"""Documents that older versions of their apps save as a folder."""


def category_of(kind: FileKind, names: Sequence[str], language: str) -> str | None:
    """The configured category among ``names`` that ``kind`` goes to, or ``None``."""
    wanted = [locale.kind_categories[kind].name for locale in _locales(language)]
    return _first_named((*wanted, *WIDER.get(kind, ())), names)


def rest_of(names: Sequence[str], language: str) -> str | None:
    """The catch-all category among ``names`` (Other, Outros), in ``language`` first and
    then in any other; ``None`` when there is none."""
    return _first_named([locale.starters[-1].name for locale in _locales(language)], names)


def rest_category(config: Config) -> str | None:
    """The catch-all category of ``config`` (``rest_of``)."""
    return rest_of([c.name for c in config.categories], config.language)


def _locales(language: str) -> list[Locale]:
    own = LOCALES.get(language)  # type: ignore[call-overload]
    return ([own] if own is not None else []) + list(LOCALES.values())


def _first_named(wanted: Iterable[str], names: Sequence[str]) -> str | None:
    """The first of ``wanted`` found among ``names``, as spelled there: the same name, else
    one that looks like it (``Videos`` for ``Vídeos``)."""
    same = {folder_key(name): name for name in reversed(names)}
    alike = {look_alike_key(name): name for name in reversed(names)}
    for name in wanted:
        found = same.get(folder_key(name)) or alike.get(look_alike_key(name))
        if found is not None:
            return found
    return None


def unplaced_kinds(config: Config) -> list[str]:
    """The kinds with no category in ``config``, by the name ``flib init`` gives their
    category: such files go to the catch-all one, or to review without one
    (``flib check-config``, Settings)."""
    names = [c.name for c in config.categories]
    language: Language = config.language
    return [
        LOCALES[language].kind_categories[kind].name
        for kind in KINDS
        if category_of(kind, names, language) is None
    ]


class ByTypeProvider:
    name = "by-type"
    local = True
    attachments: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self.last_usage = Usage()

    def cost_usd(self, usage: Usage) -> float:
        return 0.0

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        names = [c.name for c in rules.categories]
        kind = kind_of(context)
        category = category_of(kind, names, rules.language) if kind is not None else None
        category = category or rest_of(names, rules.language)
        if category is None:
            # Not configured: the planner sends the file to review with this suggestion.
            own = _locales(rules.language)[0]
            category = (own.kind_categories[kind] if kind else own.starters[-1]).name
        return Classification(
            category=category,
            suggested_name=(context.path.stem.strip() or "unnamed")[:200],
            description="filed by its type",  # the schema wants one; never stored
            tags=name_tags(context.path.name),
            confidence=1.0,
            name_choice="original",
        )
