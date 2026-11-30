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

import os
import re
import struct
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import BinaryIO, NoReturn, TypeVar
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
_ENCRYPTED_PACKAGE = "EncryptedPackage"
"""The stream such a container holds at its root; an old binary ``.doc`` renamed has
none."""
_MAX_DIRECTORY_SECTORS = 256
"""At most this many directory sectors are read (a protected document has one)."""
_MAX_DIFAT_SECTORS = 1024
"""At most this many sectors of the allocation table's index are followed (enough for a
compound file of several gigabytes)."""
_MAX_ENTRIES = 4096
"""At most this many directory entries are looked at."""
_END_OF_CHAIN = 0xFFFFFFFE
_NO_STREAM = 0xFFFFFFFF
_HEADER_DIFAT = 109


class _Doubt(Exception):
    """The compound file is not what it says: treated as not protected."""


def encrypted_ooxml(path: Path) -> bool:
    """``path``, named as an Office Open XML document, is an OLE compound file whose root
    storage holds an ``EncryptedPackage`` stream: what Office writes for one protected
    by a password. The directory is found from the header and the allocation table,
    wherever it is in the file, with bounded reads; every offset is checked against the
    file's size. A legacy ``.doc`` or ``.xls`` renamed, or anything malformed, is not
    protected: it is read as a file its reader failed on, and waits in review."""
    try:
        with path.open("rb") as fh:
            return _CompoundFile(fh).root_has_stream(_ENCRYPTED_PACKAGE)
    except (OSError, _Doubt):
        return False


class _CompoundFile:
    """Just enough of the compound file format to list the root storage's entries."""

    def __init__(self, fh: BinaryIO) -> None:
        self._fh = fh
        self._size = os.fstat(fh.fileno()).st_size
        header = self._read(0, 512)
        if header[:8] != _CFB or header[28:30] != b"\xfe\xff":
            raise _Doubt
        major, shift = header[26] | header[27] << 8, header[30] | header[31] << 8
        if (major, shift) not in ((3, 9), (4, 12)):
            raise _Doubt
        self._sector = 1 << shift
        self._per_sector = self._sector // 4
        self._fat_count, self._directory_start = struct.unpack_from("<II", header, 44)
        self._next_difat, difat_count = struct.unpack_from("<II", header, 68)
        self._difat_left = min(difat_count, _MAX_DIFAT_SECTORS)
        self._fat_sectors: list[int] = list(struct.unpack_from(f"<{_HEADER_DIFAT}I", header, 76))
        self._difat_seen: set[int] = set()

    def _read(self, offset: int, length: int) -> bytes:
        if offset < 0 or offset + length > self._size:
            raise _Doubt
        self._fh.seek(offset)
        data = self._fh.read(length)
        if len(data) != length:
            raise _Doubt
        return data

    def _sector_bytes(self, sector: int) -> bytes:
        return self._read((sector + 1) * self._sector, self._sector)

    def _fat_sector(self, index: int) -> int:
        """The sector holding the ``index``-th sector of the allocation table."""
        if index >= self._fat_count:
            raise _Doubt
        while index >= len(self._fat_sectors):
            # The rest of the index is a chain of DIFAT sectors, each listing sectors of
            # the table and, last, the next DIFAT sector.
            if self._difat_left <= 0 or self._next_difat in self._difat_seen:
                raise _Doubt
            self._difat_seen.add(self._next_difat)
            self._difat_left -= 1
            entries = struct.unpack(f"<{self._per_sector}I", self._sector_bytes(self._next_difat))
            self._fat_sectors.extend(entries[:-1])
            self._next_difat = int(entries[-1])
        return self._fat_sectors[index]

    def _next(self, sector: int) -> int:
        """The sector after ``sector`` in its chain, from the allocation table."""
        fat = self._fat_sector(sector // self._per_sector)
        offset = (fat + 1) * self._sector + (sector % self._per_sector) * 4
        (following,) = struct.unpack("<I", self._read(offset, 4))
        return int(following)

    def _directory(self) -> list[bytes]:
        entries: list[bytes] = []
        sector, seen = self._directory_start, set[int]()
        while sector != _END_OF_CHAIN:
            if sector in seen or len(seen) >= _MAX_DIRECTORY_SECTORS:
                raise _Doubt
            seen.add(sector)
            data = self._sector_bytes(sector)
            entries.extend(data[i : i + 128] for i in range(0, len(data), 128))
            if len(entries) >= _MAX_ENTRIES:
                break
            sector = self._next(sector)
        return entries[:_MAX_ENTRIES]

    def root_has_stream(self, name: str) -> bool:
        entries = self._directory()
        if not entries or entries[0][66] != 5:  # the first entry is the root storage
            raise _Doubt
        # The root's children form a tree through their left and right siblings.
        pending, seen = [struct.unpack_from("<I", entries[0], 76)[0]], set[int]()
        while pending:
            index = pending.pop()
            if index == _NO_STREAM:
                continue
            if index in seen or index >= len(entries):
                raise _Doubt
            seen.add(index)
            entry = entries[index]
            length = struct.unpack_from("<H", entry, 64)[0]
            if 2 <= length <= 64 and length % 2 == 0:
                found = entry[: length - 2].decode("utf-16-le", "replace")
                if found == name and entry[66] == 2:  # a stream, not a storage
                    return True
            pending.extend(struct.unpack_from("<II", entry, 68))
        return False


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
