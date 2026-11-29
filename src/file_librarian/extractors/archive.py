"""Archives: the list of contained file names, never their contents (RF-06).

Nothing is extracted to disk. ZIP listings come from the central directory,
which is never decompressed. TAR listings walk the headers, which for a
compressed tarball means decompressing the stream: only tarballs up to
``MAX_TAR_BYTES`` on disk are listed, and the walk stops after
``MAX_TAR_READ`` decompressed bytes, counted as they are read (a tiny
``.tar.bz2`` can expand a thousandfold); the names found by then are listed,
marked as more. Larger tarballs are classified from their name and size alone.

``listing`` returns every name found (``MAX_CHECKED`` at most), so that
``context.py`` can check them all against the sensitive names (``id_rsa``,
``.env``, ``client_secret_*.json``...): an archive holding one is withheld
like a folder holding one. ``extract`` sends at most ``MAX_ENTRIES`` names.
"""

from __future__ import annotations

import bz2
import gzip
import io
import lzma
import tarfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from file_librarian.extractors import register
from file_librarian.extractors.base import ExtractionError, check_time

MAX_ENTRIES = 200
"""Names sent to the provider."""
MAX_CHECKED = 100_000
"""Names checked against the sensitive names."""
MAX_TAR_BYTES = 512 * 1024 * 1024
MAX_TAR_READ = 64 * 1024 * 1024
"""Decompressed bytes a tarball's walk may read before it stops."""

_GZIP = b"\x1f\x8b"
_BZIP2 = b"BZh"
_XZ = b"\xfd7zXZ\x00"


@dataclass(frozen=True, slots=True)
class Listing:
    names: list[str]
    """Every name found, in archive order (``MAX_CHECKED`` at most)."""
    more: bool = False
    """The walk stopped before the end (too many entries, or ``MAX_TAR_READ``)."""

    def text(self, max_chars: int) -> str | None:
        if not self.names:
            return None
        shown = self.names[:MAX_ENTRIES]
        more = self.more or len(self.names) > MAX_ENTRIES
        suffix = "\n…" if more else ""
        text = f"Archive contents ({len(shown)}{'+' if more else ''} entries):\n"
        return (text + "\n".join(shown) + suffix)[:max_chars]


class ArchiveListing:
    """An extractor whose text is a list of names (``listing`` gives all of them)."""

    extensions: frozenset[str] = frozenset()

    def listing(self, path: Path) -> Listing | None:
        raise NotImplementedError

    def extract(self, path: Path, max_chars: int) -> str | None:
        found = self.listing(path)
        return None if found is None else found.text(max_chars)


class ZipListing(ArchiveListing):
    extensions = frozenset({".zip"})

    def listing(self, path: Path) -> Listing:
        try:
            with zipfile.ZipFile(path) as zf:
                infos = zf.infolist()
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as exc:
            raise ExtractionError(f"cannot read ZIP archive: {exc}") from exc
        names = [i.filename for i in infos[:MAX_CHECKED]]
        return Listing(names, len(infos) > MAX_CHECKED)


class _Exhausted(Exception):
    """``MAX_TAR_READ`` decompressed bytes were read."""


class _Counted(io.RawIOBase):
    """A read-only stream that stops with ``_Exhausted`` after ``limit`` bytes."""

    def __init__(self, inner: io.BufferedIOBase, limit: int) -> None:
        self._inner = inner
        self._left = limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: memoryview) -> int:  # type: ignore[override]
        if self._left <= 0:
            raise _Exhausted
        check_time()
        view = memoryview(buffer)
        data = self._inner.read(min(len(view), self._left))
        self._left -= len(data)
        view[: len(data)] = data
        return len(data)


def _decompressed(raw: IO[bytes]) -> io.BufferedIOBase | None:
    """The decompressing reader for ``raw``'s format, or ``None`` for a plain tar."""
    magic = raw.read(6)
    raw.seek(0)
    if magic.startswith(_GZIP):
        return gzip.GzipFile(fileobj=raw, mode="rb")
    if magic.startswith(_BZIP2):
        return bz2.BZ2File(raw, mode="rb")
    if magic.startswith(_XZ):
        return lzma.LZMAFile(raw, mode="rb")
    return None


def _open_tar(raw: IO[bytes]) -> tarfile.TarFile:
    """A plain tar opened for seeking (headers are found without reading the data); a
    compressed one as a stream through ``_Counted``, so its walk inflates at most
    ``MAX_TAR_READ`` bytes."""
    inner = _decompressed(raw)
    if inner is None:
        return tarfile.open(fileobj=raw, mode="r:")
    return tarfile.open(fileobj=io.BufferedReader(_Counted(inner, MAX_TAR_READ)), mode="r|")


class TarListing(ArchiveListing):
    extensions = frozenset({".tar", ".tgz", ".gz", ".bz2", ".xz", ".tbz2", ".txz"})

    def listing(self, path: Path) -> Listing | None:
        name = path.name.lower()
        if path.suffix.lower() in {".gz", ".bz2", ".xz"} and ".tar." not in name:
            return None  # a single compressed file, not a tarball
        if path.stat().st_size > MAX_TAR_BYTES:
            return None
        names: list[str] = []
        more = False
        try:
            with path.open("rb") as raw, _open_tar(raw) as tf:
                for member in tf:
                    if len(names) == MAX_CHECKED:
                        more = True
                        break
                    names.append(member.name)
        except _Exhausted:
            more = True
        except (tarfile.TarError, zlib.error, lzma.LZMAError, OSError, EOFError, ValueError) as exc:
            raise ExtractionError(f"cannot read tar archive: {exc}") from exc
        return Listing(names, more)


register(ZipListing())
register(TarListing())
