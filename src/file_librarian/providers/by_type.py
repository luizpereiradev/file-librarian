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
Outros), or the last one when the configuration has none.
"""

from __future__ import annotations

from collections.abc import Sequence

from file_librarian.classifier import name_tags
from file_librarian.config import Config, folder_key, is_package_name
from file_librarian.locales import KINDS, LOCALES, FileKind, Language
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.providers.base import Usage
from file_librarian.providers.fake import catch_all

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
    the dot means nothing (``site.js``)."""
    extension = context.path.suffix.lower()
    if context.is_unit and not (
        is_package_name(context.path.name) or extension in DOCUMENT_PACKAGES
    ):
        return None
    return KIND_OF.get(extension)


DOCUMENT_PACKAGES = frozenset({".pages", ".numbers", ".key"})
"""Documents that older versions of their apps save as a folder."""


def category_of(kind: FileKind, names: Sequence[str], language: str) -> str | None:
    """The configured category among ``names`` that ``kind`` goes to, or ``None``."""
    by_key = {folder_key(name): name for name in names}
    own = LOCALES.get(language)  # type: ignore[call-overload]
    locales = ([own] if own is not None else []) + list(LOCALES.values())
    wanted = [locale.kind_categories[kind].name for locale in locales]
    for name in (*wanted, *WIDER.get(kind, ())):
        if folder_key(name) in by_key:
            return by_key[folder_key(name)]
    return None


def unplaced_kinds(config: Config) -> list[str]:
    """The kinds with no category in ``config``, by the name ``flib init`` gives their
    category: such files go to the catch-all one (``flib check-config``, Settings)."""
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
        return Classification(
            category=category or catch_all(names, rules.language),
            suggested_name=(context.path.stem.strip() or "unnamed")[:200],
            description="filed by its type",  # the schema wants one; never stored
            tags=name_tags(context.path.name),
            confidence=1.0,
            name_choice="original",
        )
