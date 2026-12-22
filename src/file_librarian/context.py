"""Stage 2: build the ``FileContext`` the classifier may see.

For each candidate this decides what, if anything, of its content goes to the
provider:

1. Folder units send only their name and a listing of entry names (and, for
   ``.app`` bundles, the name and version from ``Info.plist``). A unit is
   sensitive when its own name is, or when any name inside it is (every
   entry is checked, not only the ``UNIT_LISTING`` that are sent); a unit
   matching ``never_send`` sends its metadata only, no listing.
2. Files matching ``never_send`` are classified from metadata only. Of the
   download origin they send ``scheme://host`` only. Every other file sends
   its download URLs without query, fragment or user, with token-like path
   segments and identifiers replaced (``privacy.safe_url``): a presigned link
   is a credential to the file itself.
3. Otherwise the format's extractor reads up to ``SCAN_WINDOW`` characters.
   Files without an extractor that are small enough are read as text for the
   secret scan only; that text is never sent.
4. With ``sensitive.detect_secrets``, a sensitive name or any secret found in
   that window marks the file ``sensitive``: nothing is sent and it stays put.
   An archive whose list of names holds a sensitive name (``id_rsa``,
   ``.env``, ``client_secret_*.json``) is sensitive like a folder holding one,
   and so is an e-mail message with an attachment so named. The names checked
   are those the listing reaches: ``archive.MAX_CHECKED``, and for a
   compressed tarball what ``archive.MAX_TAR_READ`` inflated bytes reach; an
   archive inside an archive is not opened.
5. What remains is cut to ``provider.max_chars_per_file`` for the provider.
   With ``ocr.enabled`` (the default), an image or a PDF with no text layer
   (scanned) is read on this Mac with macOS's text recognition first (see
   ``extractors/ocr.py``). What it finds is the file's text from here on: the
   secret scan of step 4 sees it, so a screenshot of a password or a key makes
   the file sensitive and nothing is sent. Text with fewer than
   ``ocr.min_chars`` letters and digits (a photo, not a document) is scanned
   but not sent. With no AI (``provider.name: by-type``) nothing is sent, but the secret
   scan needs the text all the same (``Config.recognizes_text``).
6. With ``vision.enabled``, an image, or a PDF with no text layer (scanned),
   is marked ``visual``: the classifier sends a downscaled image or the first
   pages to a provider that reads them (see ``extractors/visual.py``). When
   OCR found enough text, what is sent depends on what the file is (#100):

   - a scanned PDF, or an image that looks like a document (many lines
     covering much of it: ``ocr.looks_like_document``), sends the text only
     (cheaper, and it went through the secret scan);
   - any other image (a flyer, a poster, a meme, a chat screenshot, a photo
     with a caption) sends the image *and* the text: the image tells the model
     what the file is, the text helps it read small print.

   Steps 1, 2 and 4 come first, so ``never_send`` and sensitive names hold.
   Pixels cannot be scanned for secrets, which is one reason vision is
   opt-in. With vision off, or a provider that reads no images, the text of
   an image goes with ``metadata.picture`` (its size, lines and how much of it
   is text), so the model judges a flyer as a picture with words in it.

7. With ``search.text.enabled``, the final step (and no earlier return) hands the
   words of what was read to search inside files (``FileContext.indexable``,
   ``textindex``): the extractor's pages, slides or parts, or the recognised
   pages, only once the secret scan found nothing in them (run for this even
   with ``sensitive.detect_secrets`` off). Text read only for that scan is never
   indexed. What the provider is sent does not change.

Extraction failures never stop a run (RF-27): the file falls back to metadata.
"""

from __future__ import annotations

import os
import plistlib
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

from file_librarian import textindex
from file_librarian._entry import incomplete
from file_librarian.config import Config
from file_librarian.extractors import ExtractionError, extractor_for, ocr
from file_librarian.extractors.archive import ArchiveListing, Listing
from file_librarian.extractors.base import (
    Parts,
    ProtectedError,
    TooSlowError,
    read_deadline,
    read_parts,
)
from file_librarian.extractors.mail import EmailExtractor
from file_librarian.extractors.origin import download_origin
from file_librarian.extractors.visual import is_image
from file_librarian.models import (
    WITHHELD,
    BundleInfo,
    FileContext,
    FileMetadata,
    TextParts,
    VisualKind,
)
from file_librarian.privacy import safe_urls
from file_librarian.scanner import Candidate
from file_librarian.sensitive import (
    find_secrets,
    name_sensitive,
    sensitive_name,
    sensitive_reason,
    withheld_by_config,
)

PROTECTED = "protected by a password: filed from its name; flib could not look inside"
"""What a password-protected PDF or Office file's metadata says (and the model reads)."""
SCAN_WINDOW = 256_000
SNIFF_LIMIT = 1024 * 1024
UNIT_LISTING = 100
UNIT_CHECKED = 100_000
"""Names inside a folder unit checked against the sensitive names."""


def build_context_safely(
    candidate: Candidate,
    config: Config,
    *,
    also_named: tuple[str, ...] = (),
    seconds: float | None = None,
) -> FileContext:
    """``build_context``, but nothing about one item can stop the run (RF-27).

    Whatever goes wrong while reading an item, it is classified from its name
    and size alone. This is the per-item boundary the pipeline relies on; the
    narrower handlers inside only make the recorded reason more precise.
    """
    try:
        with read_deadline(seconds):
            return build_context(candidate, config, also_named=also_named)
    except Exception as exc:
        incomplete(exc)  # a dependency's module missing: never filed unread
        return FileContext(
            path=candidate.path,
            sha256=candidate.sha256,
            size_bytes=candidate.size_bytes,
            extension=candidate.path.suffix.lower(),
            mtime_ns=candidate.mtime_ns,
            inode=candidate.inode,
            downloaded=date.fromtimestamp(candidate.created) if candidate.created else None,
            is_unit=candidate.is_unit,
            metadata=FileMetadata(
                extraction_error=f"{type(exc).__name__}: {exc}"[:200], unscanned=True
            ),
            input=candidate.input,
        )


def build_context(
    candidate: Candidate, config: Config, *, also_named: tuple[str, ...] = ()
) -> FileContext:
    """The context for ``candidate``. ``also_named``: other names the item had (an
    indexed file's original name, for ``flib reprocess``); a sensitive name or a
    ``never_send`` match under any of them counts as under the current one."""
    path = candidate.path
    known_as = (path.name, *also_named)
    origin = download_origin(path)
    base = FileContext(
        path=path,
        sha256=candidate.sha256,
        size_bytes=candidate.size_bytes,
        extension=path.suffix.lower(),
        mtime_ns=candidate.mtime_ns,
        inode=candidate.inode,
        downloaded=date.fromtimestamp(candidate.created) if candidate.created else None,
        source_urls=safe_urls(origin),
        is_unit=candidate.is_unit,
        input=candidate.input,
    )
    detect = config.sensitive.detect_secrets
    allow = config.sensitive.allow_names

    # The item's own name, a file's or a folder unit's, comes first.
    named = next((r for n in known_as if (r := sensitive_reason(n, allow))), None)
    if detect and named is not None:
        metadata = FileMetadata(sensitive=name_sensitive(named), sensitive_by="name")
        return replace(base, sensitive=True, metadata=metadata)

    if candidate.is_unit and detect and (inside := _sensitive_inside(path, allow)) is not None:
        return _holds(base, inside, allow)
    if any(withheld_by_config(n, config.never_send) for n in known_as):
        return _withheld(base, origin)
    if candidate.is_unit:
        names, bundle = _unit_listing(path)
        if _never_send_inside(names, config.never_send):
            return _withheld(base, origin)
        return replace(
            base, text=_describe_unit(names, bundle, config), metadata=FileMetadata(bundle=bundle)
        )

    error: str | None = None
    extractor = extractor_for(path)
    text: str | None = None
    inner: list[str] = []
    sendable = True
    unscanned = slow = protected = False
    read: Parts | None = None
    try:
        if isinstance(extractor, ArchiveListing):
            listing: Listing | None = extractor.listing(path)
            text = None if listing is None else listing.text(SCAN_WINDOW)
            inner = [] if listing is None else listing.names
            read = Parts(text, (("list", 1, text),) if text else ())
        elif isinstance(extractor, EmailExtractor):
            text, inner = extractor.extract_with_names(path, SCAN_WINDOW)
            read = Parts(text, (("message", 1, text),) if text else ())
        elif extractor is not None:
            read = read_parts(extractor, path, SCAN_WINDOW)
            text = read.text
        elif candidate.size_bytes <= SNIFF_LIMIT:
            text = _sniff_text(path)
            sendable = False
    except TooSlowError as exc:
        # The time is up: nothing more is read. Often a busy Mac, so it fails and is
        # tried again; only once out of attempts does it wait in review.
        error = str(exc)[:200]
        if candidate.attempts + 1 >= config.limits.max_attempts:
            unscanned = True
        else:
            slow = True
    except ProtectedError as exc:
        # Expected, not damage: nothing inside can be read, so nothing inside is sent
        # or could hold a secret flib would send. Filed from its name, as before.
        error, protected = str(exc)[:200], True
    except ExtractionError as exc:
        error = str(exc)[:200]
    except OSError as exc:
        error, unscanned = f"unreadable: {exc.strerror or exc}"[:200], True
    except Exception as exc:
        # This is the boundary that keeps one damaged file from stopping every run
        # (RF-27); an installation missing a dependency stops the run instead.
        incomplete(exc)
        error = f"{type(exc).__name__}: {exc}"[:200]
    if error is not None and not (unscanned or slow or protected):
        # Its reader failed (damaged, not what its extension says, password-protected):
        # the secret scan still reads it as raw text when it is text-like and small
        # enough. Never sent. Otherwise nothing scanned it.
        text, sendable, inner = _raw_text(path, candidate.size_bytes), False, []
        unscanned = text is None

    if detect and inner:
        inside = next((n for n in inner if _sensitive_entry(n, allow)), None)
        if inside is not None:
            return _holds(base, inside, allow)
    if _never_send_inside(inner, config.never_send):
        return _withheld(base, origin)

    recognized: ocr.Recognized | None = None
    ocr_error: str | None = None
    if config.recognizes_text and error is None and _needs_ocr(base, text):
        try:
            recognized = ocr.recognize(path, config.ocr, SCAN_WINDOW)
        except ocr.OcrError as exc:
            ocr_error = str(exc)[:200]
    found = recognized.text if recognized is not None else None

    # Recognised text is scanned for secrets even when too short to be sent.
    scanned = "\n".join(t for t in (text, found) if t)
    indexing = config.search.text.enabled
    kinds = find_secrets(scanned) if scanned and (detect or indexing) else []
    if detect and scanned and kinds:
        metadata = FileMetadata(
            sensitive=f"content: looks like {', '.join(kinds)}", sensitive_by="content"
        )
        return replace(base, sensitive=True, metadata=metadata)

    from_ocr = found is not None and ocr.enough_text(found, config.ocr)
    if from_ocr:
        text, sendable = found, True
    picture = recognized.picture() if from_ocr and recognized and is_image(path) else None
    sent = text[: config.provider.max_chars_per_file] if (text and sendable) else None
    content: str | None = None
    if from_ocr:
        pass  # the recognised text is the content
    elif protected:
        content = PROTECTED
    elif extractor is None:
        content = "no extractor for this format"
    elif sent is None and error is None:
        content = "no readable text"
    metadata = FileMetadata(
        content=content,
        extraction_error=error,
        unscanned=unscanned,
        too_slow=slow,
        text_source="ocr" if from_ocr else None,
        ocr_error=ocr_error,
        picture=picture,
    )
    document = from_ocr and recognized is not None and ocr.looks_like_document(recognized)
    visual = _visual(base, sent, metadata, config, document=document)
    # Search inside files gets the text only here, once the secret scan found nothing
    # (even with sensitive.detect_secrets off): never on an earlier return, never text
    # read only for the scan (``_sniff_text``).
    indexable = None
    if indexing and not kinds:
        indexable = _indexable(read if sendable else None, recognized, config)
    return replace(base, text=sent, metadata=metadata, visual=visual, indexable=indexable)


def _indexable(
    read: Parts | None, recognized: ocr.Recognized | None, config: Config
) -> TextParts | None:
    """What search inside files may index: the recognised pages when OCR found text,
    else the extractor's parts."""
    if recognized is not None and recognized.text.strip():
        pages = recognized.pages or ((1, recognized.text),)
        complete = len(pages) < config.ocr.max_pages
        return textindex.pack(
            [("page", number, text) for number, text in pages],
            complete=complete,
            why=None if complete else "ocr_pages",
            source="ocr",
        )
    if read is None or not read.items:
        return None
    return textindex.pack(read.items, total=read.total, complete=read.complete, why=read.why)


def _visual(
    base: FileContext, text: str | None, metadata: FileMetadata, config: Config, *, document: bool
) -> VisualKind | None:
    """``"image"``, ``"pdf"`` (scanned: readable, but no text) or ``None``.

    An image whose recognised text makes it a document, and a scanned PDF with
    recognised text, send the text only; any other image is shown as well.
    """
    if not (config.vision.enabled and config.provider.asks_ai):
        return None
    if is_image(base.path):
        return None if document else "image"
    scanned = text is None and metadata.extraction_error is None
    if base.extension == ".pdf" and metadata.text_source is None and scanned:
        return "pdf"
    return None


def _needs_ocr(base: FileContext, text: str | None) -> bool:
    """An image, or a PDF the extractor found no text layer in."""
    return is_image(base.path) or (base.extension == ".pdf" and text is None)


def _raw_text(path: Path, size: int) -> str | None:
    """``path`` as text for the secret scan, when its reader failed: ``None`` when it is
    larger than ``SNIFF_LIMIT``, binary, or cannot be read."""
    if size > SNIFF_LIMIT:
        return None
    try:
        return _sniff_text(path)
    except OSError:
        return None


def _sniff_text(path: Path) -> str | None:
    with path.open("rb") as fh:
        raw = fh.read(SNIFF_LIMIT)
    if b"\0" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace")


def withheld(ctx: FileContext, config: Config, names: Sequence[str] = ()) -> bool:
    """Nothing of the item's content may leave it: sensitive, or withheld by ``never_send``
    (its name, or a name inside a folder, an archive or a message); or, whatever
    ``sensitive.detect_secrets`` says, what ``withheld_by_names`` finds under its name or
    ``names`` (other names it had). So an item ``withheld_by_names`` holds back is always
    held back here too."""
    if ctx.sensitive or ctx.metadata.content == WITHHELD:
        return True
    return withheld_by_names(ctx.path, (ctx.path.name, *names), config, is_unit=ctx.is_unit)


def withheld_by_names(path: Path, names: Sequence[str], config: Config, *, is_unit: bool) -> bool:
    """What ``withheld`` can tell of an indexed item without reading its content: one of
    ``names`` looks sensitive or matches ``never_send``, or, for a folder unit, so does an
    entry inside it. (An archive's or a message's inner names are not read here.)

    Names that look sensitive count with ``sensitive.detect_secrets`` off too, as for
    embeddings and correction examples: what is said about such a file stays in the index.
    """
    allow = config.sensitive.allow_names
    if any(sensitive_name(n, allow) or withheld_by_config(n, config.never_send) for n in names):
        return True
    if not is_unit or path.is_symlink() or not path.is_dir():
        return False
    if _sensitive_inside(path, allow) is not None:
        return True
    inside, _ = _unit_listing(path)
    return _never_send_inside(inside, config.never_send)


def _withheld(base: FileContext, origin: Sequence[str]) -> FileContext:
    """``base`` classified from its metadata only, its origin as ``scheme://host``:
    a ``never_send`` match on its name or on a name inside it."""
    return replace(
        base,
        source_urls=safe_urls(origin, origin_only=True),
        metadata=FileMetadata(content=WITHHELD),
    )


def _never_send_inside(names: Sequence[str], never_send: Sequence[str]) -> bool:
    """A name inside an archive, a folder unit or a message's attachments matches
    ``never_send``: the entry's whole path, or any folder or file on it.
    The listing would send that name, so the whole item is withheld."""
    if not never_send:
        return False
    return any(
        withheld_by_config(part, never_send) for name in names for part in (name, *_parts(name))
    )


def _sensitive_entry(name: str, allow: Sequence[str]) -> bool:
    """An entry of a folder or an archive (``dir/sub/id_rsa``, ``dir\\id_rsa`` as a
    Windows tool writes it) named like a credential, in any of the folders on its way too."""
    return any(sensitive_name(part, allow) for part in _parts(name))


def _parts(name: str) -> list[str]:
    return [part for part in re.split(r"[/\\]", name) if part]


def _holds(base: FileContext, inside: str, allow: Sequence[str]) -> FileContext:
    """``base`` as sensitive: a folder or archive holding an entry named like a secret."""
    parts = reversed(_parts(inside))
    reason = next((r for part in parts if (r := sensitive_reason(part, allow))), None)
    return replace(
        base,
        sensitive=True,
        metadata=FileMetadata(
            sensitive=f"content: holds a file named like {reason or 'a credential file'}",
            sensitive_by="content",
        ),
    )


def _sensitive_inside(root: Path, allow: Sequence[str]) -> str | None:
    """The first entry of a folder unit named like a credential, folders included, among
    ``UNIT_CHECKED`` at most: every one, not only the ``UNIT_LISTING`` that are sent."""
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in [*dirnames, *sorted(filenames)]:
            if sensitive_name(name, allow):
                return str(Path(dirpath, name).relative_to(root))
            seen += 1
            if seen >= UNIT_CHECKED:
                return None
    return None


def _unit_listing(root: Path) -> tuple[list[str], BundleInfo | None]:
    names: list[str] = []
    bundle: BundleInfo | None = None
    if root.suffix.lower() == ".app":
        plist = root / "Contents" / "Info.plist"
        try:
            if plist.is_file() and not plist.is_symlink() and plist.stat().st_size < 1_000_000:
                data = plistlib.loads(plist.read_bytes())

                def string(key: str) -> str | None:
                    value = data.get(key)
                    return value[:200] if isinstance(value, str) else None

                bundle = BundleInfo(
                    name=string("CFBundleName"),
                    identifier=string("CFBundleIdentifier"),
                    version=string("CFBundleShortVersionString"),
                )
        except Exception:  # noqa: S110 - any damaged plist: the bundle is just listed by name
            pass
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            names.append(str(Path(dirpath, name).relative_to(root)))
            if len(names) >= UNIT_LISTING:
                return names, bundle
    return names, bundle


def _describe_unit(names: list[str], bundle: BundleInfo | None, config: Config) -> str:
    lines = [f"{k}: {v}" for k, v in bundle.plist_items()] if bundle else []
    if names:
        more = "+" if len(names) >= UNIT_LISTING else ""
        lines.append(f"Folder contents ({len(names)}{more} files):")
        lines.extend(names)
    else:
        lines.append("Empty folder")
    return "\n".join(lines)[: config.provider.max_chars_per_file]
