"""Word, Excel and PowerPoint (OOXML) documents (RF-04, RF-27).

OOXML files are ZIP archives of XML parts, so the standard library is enough:
no third-party parser touches untrusted Office files. Defences:

- only named XML parts are read, never extracted to disk;
- each part is streamed with a hard cap on decompressed bytes, and the whole
  document with another (``MAX_PART_BYTES``, ``MAX_TOTAL_BYTES``: zip bombs);
- a part declaring a DTD is refused by the XML parser itself, wherever the
  declaration is and in whatever encoding (a doctype handler that raises:
  no entity is ever declared, so none is expanded);
- reading stops as soon as ``max_chars`` of text are collected.

Password-protected Office files are not ZIP archives at all; they raise
``ExtractionError`` and are classified from metadata (RF-27). Legacy binary
formats (``.doc``, ``.xls``, ``.ppt``) have no extractor on purpose.
"""

from __future__ import annotations

import re
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import NoReturn, TypeVar
from xml.etree.ElementTree import Element, ParseError, XMLPullParser
from xml.parsers import expat

from file_librarian.extractors import register
from file_librarian.extractors.base import (
    ExtractionError,
    PartKind,
    Parts,
    ProtectedError,
    check_time,
)

MAX_PART_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
"""Decompressed bytes read from one document, all its parts together."""
# What a damaged or truncated OOXML file raises while we stream it.
# NotImplementedError: zipfile's answer to a corrupted version or compression field.
_DAMAGED = (
    ParseError,
    expat.ExpatError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    OSError,
    RuntimeError,
    ValueError,
    NotImplementedError,
)
MAX_PARTS = 500
_CHUNK = 64 * 1024


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _elements(parser: XMLPullParser[Element]) -> Iterator[Element]:
    for event in parser.read_events():
        item = event[-1]
        if isinstance(item, Element):
            yield item


class _Bytes:
    """What is left of ``MAX_TOTAL_BYTES`` for one document."""

    def __init__(self) -> None:
        self.left = MAX_TOTAL_BYTES


def _no_dtd(name: str) -> expat.XMLParserType:
    """An expat parser that refuses a document type declaration wherever it is: after
    a long comment, in UTF-16, anywhere expat finds one. Fed the same bytes as the
    parser that collects the text, before it, so a DTD never reaches that one."""
    guard = expat.ParserCreate()

    def refuse(*_args: object) -> NoReturn:
        raise ExtractionError(f"{name}: XML with a DTD is not allowed")

    guard.StartDoctypeDeclHandler = refuse
    guard.EntityDeclHandler = refuse
    return guard


def _part_text(
    zf: zipfile.ZipFile,
    name: str,
    text_tags: set[str],
    break_tags: set[str],
    budget: int,
    spent: _Bytes | None = None,
) -> str:
    """Collect text from one XML part, streaming, until ``budget`` characters."""
    parser: XMLPullParser[Element] = XMLPullParser(events=("end",))
    guard = _no_dtd(name)
    spent = spent or _Bytes()
    pieces: list[str] = []
    collected = 0
    read = 0
    with zf.open(name) as fh:
        while collected < budget:
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            read += len(chunk)
            spent.left -= len(chunk)
            if read > MAX_PART_BYTES or spent.left < 0:
                break
            check_time()
            guard.Parse(chunk, False)
            parser.feed(chunk)
            for elem in _elements(parser):
                tag = _local(elem.tag)
                if tag in text_tags and elem.text:
                    pieces.append(elem.text)
                    collected += len(elem.text)
                elif tag in break_tags:
                    pieces.append("\n")
                elem.clear()
    return "".join(pieces)


def _collect_raw(
    zf: zipfile.ZipFile,
    parts: Iterable[str],
    text_tags: set[str],
    break_tags: set[str],
    max_chars: int,
) -> tuple[list[tuple[str, str]], bool]:
    """Each part's raw text, ``(part name, text)``, and whether every part was read."""
    out: list[tuple[str, str]] = []
    remaining = max_chars
    spent = _Bytes()
    complete = True
    for name in parts:
        if remaining <= 0 or spent.left <= 0:
            complete = False
            break
        try:
            text = _part_text(zf, name, text_tags, break_tags, remaining, spent)
        except KeyError:
            continue
        out.append((name, text))
        remaining -= len(text)
    return out, complete and remaining > 0 and spent.left > 0


def _joined(raw: list[tuple[str, str]], max_chars: int) -> str | None:
    joined = re.sub(r"\n{3,}", "\n\n", "".join(text for _, text in raw)).strip()
    return joined[:max_chars] or None


def _collect(
    zf: zipfile.ZipFile,
    parts: Iterable[str],
    text_tags: set[str],
    break_tags: set[str],
    max_chars: int,
) -> str | None:
    return _joined(_collect_raw(zf, parts, text_tags, break_tags, max_chars)[0], max_chars)


DOCUMENT_PART_CHARS = 3000
"""A Word document has no pages in its XML: it is kept in parts of about this many
characters, cut at the end of a paragraph, numbered from 1."""

_T = TypeVar("_T")


def _extract(
    path: Path, max_chars: int, kind: str, read: Callable[[zipfile.ZipFile, list[str], int], _T]
) -> _T:
    """Open ``path`` as a ZIP once and hand the open archive to ``read``.

    Any damage maps to ``ExtractionError``: while opening (not a ZIP, or a
    password-protected OLE container) and while reading the parts.
    """
    try:
        zf = zipfile.ZipFile(path)
    except _DAMAGED as exc:
        if encrypted_ooxml(path):
            raise ProtectedError("password-protected Office file") from exc
        raise ExtractionError("not a readable Office file (damaged)") from exc
    with zf:
        names = zf.namelist()
        if len(names) > 10_000:
            raise ExtractionError("too many parts for an Office file")
        try:
            return read(zf, names, max_chars)
        except _DAMAGED as exc:
            raise ExtractionError(f"cannot read {kind}: {exc}") from exc


_CFB = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
"""The signature of an OLE compound file, the container Office writes for an Office Open
XML document (.docx, .xlsx, .pptx) protected by a password or by rights management."""
_PROTECTED_STREAMS = tuple(
    name.encode("utf-16-le") for name in ("EncryptedPackage", "\x06DataSpaces")
)
"""The streams such a container holds; an old binary ``.doc`` renamed has neither."""
_DIRECTORY_BYTES = 1024 * 1024


def encrypted_ooxml(path: Path) -> bool:
    """``path``, named as an Office Open XML document, is an OLE compound file whose
    directory (in its first ``_DIRECTORY_BYTES``) names an encrypted package: what
    Office writes for one protected by a password. A legacy ``.doc`` or ``.xls``
    renamed is not: it is read as a file its reader failed on."""
    try:
        with path.open("rb") as fh:
            head = fh.read(_DIRECTORY_BYTES)
    except OSError:
        return False
    return head.startswith(_CFB) and any(name in head for name in _PROTECTED_STREAMS)


def _numbered(names: list[str], prefix: str) -> list[str]:
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)\.xml$")
    found = [(int(m.group(1)), n) for n in names if (m := pattern.match(n))]
    return [n for _, n in sorted(found)][:MAX_PARTS]


def _docx_parts(zf: zipfile.ZipFile, names: list[str], max_chars: int) -> Parts:
    parts = [n for n in names if n == "word/document.xml"]
    raw, complete = _collect_raw(zf, parts, {"t"}, {"p", "br", "tab"}, max_chars)
    text = _joined(raw, max_chars)
    items: list[tuple[PartKind, int, str]] = []
    if text:
        chunk: list[str] = []
        size = 0
        for paragraph in text.split("\n"):
            chunk.append(paragraph)
            size += len(paragraph) + 1
            if size >= DOCUMENT_PART_CHARS:
                items.append(("part", len(items) + 1, "\n".join(chunk)))
                chunk, size = [], 0
        if "".join(chunk).strip():
            items.append(("part", len(items) + 1, "\n".join(chunk)))
    return _parts(text, items, None, complete)


def _pptx_parts(zf: zipfile.ZipFile, names: list[str], max_chars: int) -> Parts:
    slides = _numbered(names, "ppt/slides/slide")
    raw, complete = _collect_raw(zf, slides, {"t"}, {"p"}, max_chars)
    items: list[tuple[PartKind, int, str]] = []
    for name, piece in raw:
        cleaned = re.sub(r"\n{3,}", "\n\n", piece).strip()
        if cleaned:
            items.append(("slide", _slide_number(name), cleaned))
    return _parts(_joined(raw, max_chars), items, len(slides), complete)


def _slide_number(name: str) -> int:
    found = re.search(r"(\d+)\.xml$", name)
    return int(found.group(1)) if found else 0


def _parts(
    text: str | None, items: list[tuple[PartKind, int, str]], total: int | None, complete: bool
) -> Parts:
    return Parts(text, tuple(items), total, complete, None if complete else "chars_cap")


def _xlsx_text(zf: zipfile.ZipFile, names: list[str], max_chars: int) -> str | None:
    sheet_names = _sheet_names(zf) if "xl/workbook.xml" in names else []
    header = f"Sheets: {', '.join(sheet_names)}\n" if sheet_names else ""
    body = _collect(zf, ["xl/sharedStrings.xml"], {"t"}, {"si"}, max_chars)
    text = (header + (body or "")).strip()
    return text[:max_chars] or None


class DocxExtractor:
    extensions = frozenset({".docx", ".docm"})

    def extract(self, path: Path, max_chars: int) -> str | None:
        return self.extract_parts(path, max_chars).text

    def extract_parts(self, path: Path, max_chars: int) -> Parts:
        return _extract(path, max_chars, "document", _docx_parts)


class PptxExtractor:
    extensions = frozenset({".pptx", ".pptm"})

    def extract(self, path: Path, max_chars: int) -> str | None:
        return self.extract_parts(path, max_chars).text

    def extract_parts(self, path: Path, max_chars: int) -> Parts:
        return _extract(path, max_chars, "presentation", _pptx_parts)


class XlsxExtractor:
    extensions = frozenset({".xlsx", ".xlsm"})

    def extract(self, path: Path, max_chars: int) -> str | None:
        return _extract(path, max_chars, "spreadsheet", _xlsx_text)


def _sheet_names(zf: zipfile.ZipFile) -> list[str]:
    parser: XMLPullParser[Element] = XMLPullParser(events=("start",))
    with zf.open("xl/workbook.xml") as fh:
        data = fh.read(MAX_PART_BYTES)
    _no_dtd("workbook XML").Parse(data, False)
    parser.feed(data)
    return [
        elem.attrib["name"]
        for elem in _elements(parser)
        if _local(elem.tag) == "sheet" and "name" in elem.attrib
    ][:50]


register(DocxExtractor())
register(PptxExtractor())
register(XlsxExtractor())
