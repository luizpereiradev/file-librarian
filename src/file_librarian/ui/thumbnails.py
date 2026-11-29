"""Small previews of the files in review (#155), made by macOS and never the file itself.

The Review page shows, at the left of each file, a picture of it: an image, or the first
page of a PDF. Everything else, and anything that goes wrong, gets a neutral icon drawn
by the stylesheet. The browser asks ``GET /review/thumbnail?id=<id>&v=<token>``:

- ``id`` is the file's index id and ``v`` a token keyed with the session's secret over
  the state the page showed (``actions.file_pin``: id, status, path, content). The file
  must be in review right now, inside the library, a regular file with an extension of
  ``EXTENSIONS``, and nothing flib calls sensitive (by status, by name, or by
  ``never_send``). Anything else is 404. Nothing in the request is a path or a name.
- What is served is never the file's bytes: Quick Look draws a picture of it, and this
  module takes that PNG apart and writes a new one (``clean_png``): at most ``SIZE``
  pixels a side, 8-bit, no metadata, no chunk but the image's. So an SVG, an HTML page
  or a polyglot named ``.png`` never reaches the browser as itself; it is refused before
  Quick Look sees it (``sniff``: its first bytes must say an allowed image or a PDF).

How a picture is made (``Thumbnails``). The file is copied, at most
``MAX_SOURCE_BYTES``, opened without following a link, into a private folder (0700,
inside the cache), and its SHA-256 must be the one the index holds: what is drawn is the
content the page describes, and the user's folder is never touched by anything but that
read. ``/usr/bin/qlmanage`` (a fixed argument list, no shell, the content type forced
from the first bytes, ``-x``: drawn by the Quick Look service rather than in the
process, with a minimal environment) writes the PNG into that folder; ``qlmanage`` is
killed after ``TIMEOUT`` seconds (Quick Look's extension may go on a while: see
``REST``). An image whose header says more than ``MAX_PIXELS`` is never drawn. One
picture is made at a time, on one worker thread; a request waits for it at most ``WAIT``
seconds, and at most ``MAX_WAITING`` requests wait at once (one more gets nothing at
once), so request threads stay free for pages; a job nobody waits for is cancelled.
What fails for good for a content (not a picture, too big, Quick Look made nothing) is
remembered on disk (``<key>.failed``) and never tried again; the page then asks for
nothing and shows the icon. A timeout is a try (``<key>.tries``), given up after
``MAX_TRIES``. A failure that may pass (the Mac is locked, iCloud holds the content) is
not remembered; a file changed since it was indexed is remembered in memory until it
changes again.

The cache is in the account's own cache folder (``confstr("CS_DARWIN_USER_CACHE_DIR")``,
``/var/folders/.../C``: 0700, on the boot volume, neither backed up nor indexed), in
``file-librarian/thumbnails/<index>`` (a folder per index; 0700, files 0600), keyed by
a digest of the content's SHA-256 and ``VERSION``; never next to the user's files.
Entries of files no longer in review are removed when the server starts and ends and
when the Review page lists them all (``keep_only``), entries older than ``MAX_AGE`` go,
there are never more than ``MAX_ENTRIES``, and what a crash left (work folders,
half-written files) goes on first use. Where that folder cannot be made private there
are no thumbnails at all.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import shutil
import signal
import sqlite3
import stat
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import BinaryIO, Protocol

from file_librarian import hashing
from file_librarian.config import Config
from file_librarian.db.store import FileRow
from file_librarian.models import FileStatus
from file_librarian.sensitive import sensitive_name, withheld_by_config
from file_librarian.ui import actions
from file_librarian.ui.views import Unreadable, read_index, real_location

QLMANAGE = "/usr/bin/qlmanage"
"""Draws the picture (Quick Look); tests swap in a fake."""
ROUTE = "/review/thumbnail"
VERSION = "1"
"""Part of every cache key: bump when what is drawn changes."""
SIZE = 256
"""Longest side in pixels: twice the 96-pixel box of the page, for a Retina screen."""
TIMEOUT = 8.0
"""Seconds ``qlmanage`` may take for one file before it is killed. (Quick Look's own
extension may go on with the file for a while: see ``REST``.)"""
REST = 10.0
"""Seconds the worker waits after a timeout before it starts the next file."""
QUIET = 30.0
"""A timeout this soon after another file's is not held against its file (one after the
same file's always is)."""
MAX_TRIES = 3
"""Counted timeouts, across runs, before a file is given up (``<key>.tries``)."""
TIMED_OUT = b"timed out"
"""What a ``.failed`` given for timeouts holds (others are empty)."""
TIMED_OUT_AGE = 24 * 3600.0
"""Seconds a file given up for timeouts stays given up; then it is tried again."""
WAIT = 4.0
"""Seconds a request waits for its picture; then it gets 404 (the icon shows)."""
MAX_WAITING = 6
"""Requests waiting for a picture at once, of the server's 8 request threads; one more
gets 404 at once, without waiting for a place. Six: what a browser opens to one host at
most, so a Review page's first pictures all get one place (with 4, the fifth and sixth
of a page showed the icon), and two threads stay free for pages."""
MAX_SOURCE_BYTES = 50 * 1024 * 1024
"""A larger file is never read: it gets the icon."""
MAX_PIXELS = 100_000_000
"""An image whose header says more pixels than this is never drawn: a small file can
say 26000 by 26000 and keep Quick Look busy past any timeout."""
HEAD_BYTES = 64 * 1024
"""Read first, for the kind (``sniff``)."""
MAX_AGE = 30 * 24 * 3600.0
"""Seconds an entry is kept, whatever happens to its file."""
LEFTOVER_SECONDS = 600.0
"""A work folder or half-written file older than this was left by a server that ended
badly (a work folder holds a whole copy of a file): removed."""
MAX_IN_REVIEW = 100_000
PASSED_ENV: tuple[str, ...] = ("HOME",)
"""What ``qlmanage`` gets of the environment, besides ``PATH`` and ``TMPDIR``."""
MAX_CHANGED = 1000
MAX_DRAWN_BYTES = 4 * 1024 * 1024
"""Quick Look's PNG of at most ``SIZE`` pixels a side is far smaller; more is refused."""
MAX_ENTRIES = 1000
"""Pictures and failures kept on disk; the oldest go first (the Review page lists 500)."""
TOKEN_CHARS = 24
MAX_ID_DIGITS = actions.MAX_ID_DIGITS

EXTENSIONS: dict[str, str] = {
    **dict.fromkeys(("png", "jpg", "jpeg", "gif", "webp", "heic", "heif"), "image"),
    **dict.fromkeys(("tif", "tiff", "bmp"), "image"),
    "pdf": "pdf",
}
"""What gets a picture, by extension: common images and PDF. Nothing else is read."""
UTIS: dict[str, str] = {
    "png": "public.png",
    "jpeg": "public.jpeg",
    "gif": "com.compuserve.gif",
    "webp": "org.webmproject.webp",
    "heic": "public.heic",
    "heif": "public.heif",
    "tiff": "public.tiff",
    "bmp": "com.microsoft.bmp",
    "pdf": "com.adobe.pdf",
}
"""The content type Quick Look is told (``-c``), from the first bytes, never the name."""
_HEIC_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis"})
_HEIF_BRANDS = frozenset({b"mif1", b"msf1"})
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
"""Samples per pixel of each PNG colour type."""


def sniff(head: bytes) -> str | None:
    """What the first bytes of a file say it is: a key of ``UTIS``, or ``None``."""
    if head.startswith(PNG_SIGNATURE):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "heic" if brand in _HEIC_BRANDS else "heif" if brand in _HEIF_BRANDS else None
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"BM") and len(head) >= 26:
        return "bmp"
    if head.startswith(b"%PDF-"):
        return "pdf"
    return None


def family(name: str) -> str | None:
    """``image``, ``pdf`` or ``None``: whether a file of this name may get a picture."""
    _, dot, extension = name.rpartition(".")
    return EXTENSIONS.get(extension.lower()) if dot else None


def label(name: str) -> str | None:
    """The extension the icon shows (``PDF``, ``ZIP``), or ``None``: up to 5 ASCII
    letters and digits, upper-cased; anything else is no label."""
    _, dot, extension = name.rpartition(".")
    if not dot or not 1 <= len(extension) <= 5 or not extension.isascii():
        return None
    return extension.upper() if extension.isalnum() else None


def token(secret: str, row: FileRow) -> str:
    """``v`` in a thumbnail's address: the state the page showed, keyed with the
    session's secret, so an address from another session or for another state is 404."""
    text = f"thumbnail\0{actions.file_pin(row)}".encode()
    return hmac.new(secret.encode(), text, hashlib.sha256).hexdigest()[:TOKEN_CHARS]


def address(secret: str, row: FileRow) -> str:
    return f"{ROUTE}?id={row.id}&v={token(secret, row)}"


def key(row: FileRow) -> str:
    """The cache's name for a content: what is drawn depends on nothing else."""
    return hashlib.sha256(f"{VERSION}\0{SIZE}\0{row.sha256}".encode()).hexdigest()


def withheld(row: FileRow, config: Config) -> bool:
    """A file flib calls sensitive, by its status or either of its names, or one the
    configuration says never to send anywhere: it never gets a picture. (A sensitive file
    never reaches review; this holds even if one did.)"""
    if row.status is FileStatus.SENSITIVE:
        return True
    allow = config.sensitive.allow_names
    names = (row.current_name, row.original_name)
    if any(sensitive_name(n, allow) for n in names):
        return True
    return any(withheld_by_config(n, config.never_send) for n in names)


def find(
    config: Config, value: str | None, given: str | None, secret: str
) -> tuple[FileRow, Path] | None:
    """The file a thumbnail's address names, and where it really is, or ``None`` for
    anything that must be 404: an id or token the pages never send, a file not in review
    now (or never indexed), one whose state changed since the page (``v``), a sensitive
    one, one outside the library or not a regular file, a type outside ``EXTENSIONS``."""
    if value is None or given is None:
        return None
    if not value.isascii() or not value.isdigit() or len(value) > MAX_ID_DIGITS:
        return None
    if len(given) != TOKEN_CHARS or not given.isascii():
        return None
    if not config.database.exists():
        return None
    try:
        with read_index(config) as store:
            row = store.file_by_id(int(value))
    except (LookupError, Unreadable):
        return None
    if not hmac.compare_digest(given, token(secret, row)):
        return None
    if row.status is not FileStatus.REVIEW or row.is_unit or withheld(row, config):
        return None
    if family(row.current_name) is None:
        return None
    real = real_location(row.current_path, config)
    if real is None:
        return None
    try:
        info = os.lstat(real)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return row, real


# --- the PNG that is served ------------------------------------------------------------


class BadPicture(Exception):
    """What Quick Look wrote is not a small, plain PNG."""


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def clean_png(data: bytes, size: int = SIZE) -> bytes:
    """A new PNG of the same pixels: ``data`` is read chunk by chunk (each CRC checked),
    its header must say at most ``size`` pixels a side, 8 bits, not interlaced, and its
    pixels must inflate to exactly the rows the header says. Only the header, the
    palette and its transparency, and the pixels go into the new file, compressed again,
    with an sRGB chunk; text, EXIF, ICC profiles and anything else are left out.
    Raises ``BadPicture``."""
    if len(data) > MAX_DRAWN_BYTES or not data.startswith(PNG_SIGNATURE):
        raise BadPicture("not a PNG")
    header: bytes | None = None
    palette = transparency = None
    pixels: list[bytes] = []
    at, ended = len(PNG_SIGNATURE), False
    while at < len(data) and not ended:
        if at + 8 > len(data):
            raise BadPicture("cut short")
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        end = at + 12 + length
        if end > len(data):
            raise BadPicture("cut short")
        body = data[at + 8 : at + 8 + length]
        if zlib.crc32(kind + body) != int.from_bytes(data[at + 8 + length : end], "big"):
            raise BadPicture("bad CRC")
        if header is None and kind != b"IHDR":
            raise BadPicture("no header first")
        if kind == b"IHDR":
            if header is not None or length != 13:
                raise BadPicture("bad header")
            header = body
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            transparency = body
        elif kind == b"IDAT":
            pixels.append(body)
        elif kind == b"IEND":
            ended = True
        elif not kind[0] & 0x20:  # an unknown critical chunk: nothing to guess at
            raise BadPicture("unknown critical chunk")
        at = end
    if header is None or not ended or not pixels:
        raise BadPicture("incomplete")
    width, height, depth, colour, method, filtering, interlace = struct.unpack(">IIBBBBB", header)
    if not (1 <= width <= size and 1 <= height <= size) or depth != 8:
        raise BadPicture("too large, or not 8 bits")
    if colour not in _CHANNELS or method or filtering or interlace:
        raise BadPicture("unsupported layout")
    if colour == 3 and (palette is None or not 3 <= len(palette) <= 768 or len(palette) % 3):
        raise BadPicture("bad palette")
    stride = 1 + width * _CHANNELS[colour]
    expected = stride * height
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(b"".join(pixels), expected + 1)
    except zlib.error as exc:
        raise BadPicture("bad pixels") from exc
    if len(raw) != expected or inflater.unconsumed_tail:
        raise BadPicture("pixels do not match the header")
    if any(raw[row * stride] > 4 for row in range(height)):
        raise BadPicture("bad filter")
    out = [PNG_SIGNATURE, _chunk(b"IHDR", header), _chunk(b"sRGB", b"\x00")]
    if colour == 3 and palette is not None:
        out.append(_chunk(b"PLTE", palette))
    if transparency is not None and colour in (0, 2, 3):
        if colour == 3:  # an alpha per palette entry, at most one per entry
            fits = palette is not None and len(transparency) <= len(palette) // 3
        else:  # one grey level, or one RGB colour, 16 bits per sample
            fits = len(transparency) == (2 if colour == 0 else 6)
        if not fits:
            raise BadPicture("bad transparency")
        out.append(_chunk(b"tRNS", transparency))
    out += [_chunk(b"IDAT", zlib.compress(raw, 6)), _chunk(b"IEND", b"")]
    return b"".join(out)


# --- making and keeping pictures -------------------------------------------------------


class _Lasting(Exception):
    """This content cannot get a picture: remembered, never tried again."""


class _Passing(Exception):
    """Not now (changed since indexed, locked, in iCloud): not remembered."""


class _Slow(Exception):
    """Quick Look did not finish in time: tried again later, given up after
    ``MAX_TRIES`` such tries (see ``Thumbnails._timed_out``)."""


def pixel_size(fh: BinaryIO, kind: str) -> tuple[int, int] | None:
    """Width and height as an image's own headers say, read from ``fh`` in a few bounded
    reads: PNG, BMP and WebP from their header, a JPEG's first frame header (however far
    its other segments push it), a GIF's screen and first frame, a TIFF's first image
    (IFD). ``None`` when they cannot be found: the caller refuses the file. HEIC and PDF
    are not read here (``UNCHECKED``)."""
    try:
        fh.seek(0)
        if kind == "png":
            head = fh.read(24)
            width, height = struct.unpack(">II", head[16:24])
            return width, height
        if kind == "bmp":
            head = fh.read(26)
            width, height = struct.unpack("<ii", head[18:26])
            return abs(width), abs(height)
        if kind == "webp":
            return _webp_size(fh.read(30))
        if kind == "jpeg":
            return _jpeg_size(fh)
        if kind == "gif":
            return _gif_size(fh)
        if kind == "tiff":
            return _tiff_size(fh)
    except (struct.error, OSError, ValueError):
        return None
    return None


UNCHECKED = frozenset({"heic", "heif", "pdf"})
"""Kinds whose size is not read before Quick Look: only the timeout bounds them."""
MAX_SEGMENTS = 4096
"""Segments, blocks or entries walked to find a size before giving up (and refusing)."""


def _webp_size(head: bytes) -> tuple[int, int] | None:
    chunk = head[12:16]
    if chunk == b"VP8X" and len(head) >= 30:
        return 1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little")
    if chunk == b"VP8L" and len(head) >= 25:
        bits = int.from_bytes(head[21:25], "little")
        return 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
    if chunk == b"VP8 " and len(head) >= 30:
        width, height = struct.unpack("<HH", head[26:30])
        return width & 0x3FFF, height & 0x3FFF
    return None


_SOF = frozenset({*range(0xC0, 0xC4), *range(0xC5, 0xC8), *range(0xC9, 0xCC), *range(0xCD, 0xD0)})


def _jpeg_size(fh: BinaryIO) -> tuple[int, int] | None:
    """The first frame header's size, walking the segments (seeking over each)."""
    fh.seek(2)
    for _ in range(MAX_SEGMENTS):
        start = fh.read(2)
        if len(start) < 2 or start[0] != 0xFF:
            return None
        marker = start[1]
        while marker == 0xFF:  # fill bytes before a marker
            more = fh.read(1)
            if not more:
                return None
            marker = more[0]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker in (0xD9, 0xDA):  # end of image, or the image data: no frame header
            return None
        length = int.from_bytes(fh.read(2), "big")
        if length < 2:
            return None
        if marker in _SOF:
            body = fh.read(5)
            height, width = struct.unpack(">HH", body[1:5])
            return width, height
        fh.seek(length - 2, os.SEEK_CUR)
    return None


def _gif_size(fh: BinaryIO) -> tuple[int, int] | None:
    """The larger of the logical screen and the first frame, side by side."""
    head = fh.read(13)
    screen_w, screen_h = struct.unpack("<HH", head[6:10])
    flags = head[10]
    if flags & 0x80:  # a global colour table
        fh.seek(3 * (2 << (flags & 0x07)), os.SEEK_CUR)
    for _ in range(MAX_SEGMENTS):
        introducer = fh.read(1)
        if introducer == b"\x2c":  # the first image descriptor
            left, top, width, height = struct.unpack("<HHHH", fh.read(8))
            return max(screen_w, left + width), max(screen_h, top + height)
        if introducer != b"\x21":  # anything but an extension: no frame
            return None
        fh.read(1)  # the extension's label
        for _ in range(MAX_SEGMENTS):  # its sub-blocks, up to the empty one
            size = fh.read(1)
            if not size:
                return None
            if size == b"\x00":
                break
            fh.seek(size[0], os.SEEK_CUR)
        else:
            return None
    return None


def _tiff_size(fh: BinaryIO) -> tuple[int, int] | None:
    """ImageWidth (256) and ImageLength (257) of the first image directory."""
    head = fh.read(8)
    order = {b"II": "<", b"MM": ">"}.get(head[:2])
    if order is None:
        return None
    (offset,) = struct.unpack(order + "I", head[4:8])
    fh.seek(offset)
    (count,) = struct.unpack(order + "H", fh.read(2))
    found: dict[int, int] = {}
    for _ in range(min(count, MAX_SEGMENTS)):
        tag, kind, _n, value = struct.unpack(order + "HHI4s", fh.read(12))
        if tag in (256, 257):
            if kind == 3:  # SHORT
                found[tag] = struct.unpack(order + "H", value[:2])[0]
            elif kind == 4:  # LONG
                found[tag] = struct.unpack(order + "I", value)[0]
    if 256 in found and 257 in found:
        return found[256], found[257]
    return None


def cache_root() -> Path | None:
    """``file-librarian/thumbnails`` in the account's own cache folder, or ``None`` when
    macOS names none that is the user's alone (tests point it at a temporary folder)."""
    try:
        base = os.confstr("CS_DARWIN_USER_CACHE_DIR")
    except (ValueError, OSError):
        return None
    if not base:
        return None
    root = Path(base)
    try:
        info = root.stat()
    except OSError:
        return None
    if not root.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return root / "file-librarian" / "thumbnails"


def index_folder(index: Path | None) -> str:
    """The cache's folder for one index (one configuration's database): a digest of its
    path, so nothing of the path is in a folder name."""
    text = "" if index is None else str(index)
    return hashlib.sha256(f"index\0{text}".encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _private_folder(path: Path, depth: int = 2) -> bool:
    """``path`` and the ``depth - 1`` folders above it exist (made 0700 when missing) as
    this account's own folders that no one else may read or write, and none is a link."""
    for folder in reversed([path, *path.parents][:depth]):
        with contextlib.suppress(FileExistsError):
            folder.mkdir(mode=0o700)
        try:
            info = os.lstat(folder)
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return False
    return True


_ENTRY_SUFFIXES = ("png", "failed", "tries")
"""What the cache holds per content: the picture, a lasting failure, timed-out tries."""
_LEFTOVERS = (".work-", ".new-")
"""Work folders (a whole copy of a file) and files half written, by this module only."""


def _remove(path: str) -> None:
    with contextlib.suppress(OSError):
        if os.path.isdir(path) and not os.path.islink(path):  # noqa: PTH112, PTH114
            shutil.rmtree(path, ignore_errors=True)
        else:
            Path(path).unlink()


class Thumbnails:
    """The pictures of one ``flib ui``: made one at a time, kept on disk by content."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        index: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """``root``: the cache folder itself; else ``cache_root()`` and a folder of
        ``index`` (the database the server reads) inside it, so two ``flib ui`` of two
        configurations never prune each other's pictures. ``clock`` times rests and
        timeouts (tests give their own)."""
        self._root = root
        self._index = index
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, Future[bytes | None]] = {}
        self._waiters: dict[str, int] = {}
        self._waiting = threading.BoundedSemaphore(MAX_WAITING)
        self._pool: ThreadPoolExecutor | None = None
        self._process: Process | None = None
        self._closed = False
        self._closing = threading.Event()
        self._swept = False
        self._resting_until = 0.0
        """After a timeout, Quick Look's extension may still be busy with that file: the
        worker rests until then before it starts the next one."""
        self._last_timeout: tuple[str, float] | None = None
        """Which content timed out last, and when: another one that starts within
        ``QUIET`` seconds of it may have timed out because of it, and is not held against
        its file; the same one always is."""
        self._changed: dict[str, tuple[int, int, int]] = {}
        """Contents whose file was found changed since it was indexed, by the stat
        (inode, size, mtime) it had then: not copied and hashed again until it changes."""

    # --- the cache folder ---

    def folder(self) -> Path | None:
        """The private cache folder, made on first use; ``None``: no thumbnails. The
        first use removes what a server that did not end cleanly left behind."""
        if self._root is not None:
            root, depth = self._root, 2
        else:
            base = cache_root()
            if base is None:
                return None
            root, depth = base / index_folder(self._index), 3
        if not _private_folder(root, depth):
            return None
        if not self._swept:
            self._swept = True
            self._sweep(root)
        return root

    def _sweep(self, folder: Path) -> None:
        """Remove leftovers (work folders and half-written files) older than
        ``LEFTOVER_SECONDS`` (another ``flib ui``, for another configuration, may be
        drawing now), and pictures and failures older than ``MAX_AGE``."""
        now = time.time()
        with contextlib.suppress(OSError):
            for entry in os.scandir(folder):
                with contextlib.suppress(OSError):
                    age = now - entry.stat(follow_symlinks=False).st_mtime
                    if entry.name.startswith(_LEFTOVERS):
                        if age > LEFTOVER_SECONDS:
                            _remove(entry.path)
                    elif entry.name.rpartition(".")[2] in _ENTRY_SUFFIXES and age > MAX_AGE:
                        _remove(entry.path)

    def failed(self, row: FileRow) -> bool:
        """Whether this content is known to get no picture (the page shows the icon)."""
        folder = self.folder()
        return folder is None or self._is_failed(folder, key(row))

    def _read(self, folder: Path, name: str) -> bytes | None:
        """A kept picture, taken apart and written anew like Quick Look's (``clean_png``):
        anything else in its place is removed and drawn again."""
        try:
            fd = os.open(folder / f"{name}.png", os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return None
        with os.fdopen(fd, "rb") as fh:
            info = os.fstat(fh.fileno())
            data = fh.read(MAX_DRAWN_BYTES + 1) if stat.S_ISREG(info.st_mode) else b""
        try:
            return clean_png(data)
        except BadPicture:
            _remove(str(folder / f"{name}.png"))
            return None

    def _write(self, folder: Path, name: str, data: bytes) -> None:
        """A new 0600 file, renamed into place: a reader sees all of it or nothing."""
        fd, temporary = tempfile.mkstemp(prefix=".new-", dir=folder)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            Path(temporary).replace(folder / name)
        except BaseException:
            with contextlib.suppress(OSError):
                Path(temporary).unlink()
            raise
        self._trim(folder)

    def _trim(self, folder: Path) -> None:
        """At most ``MAX_ENTRIES`` entries: the least recently made go."""
        with contextlib.suppress(OSError):
            entries = [
                e for e in os.scandir(folder) if e.name.rpartition(".")[2] in _ENTRY_SUFFIXES
            ]
            if len(entries) <= MAX_ENTRIES:
                return
            entries.sort(key=lambda e: e.stat(follow_symlinks=False).st_mtime)
            for entry in entries[: len(entries) - MAX_ENTRIES]:
                _remove(entry.path)

    def keep_only(self, rows: list[FileRow]) -> None:
        """Remove every entry of a content not among ``rows``: the files in review, all of
        them (the Review page, and the server when it starts and ends)."""
        folder = self.folder()
        if folder is None:
            return
        keep = {key(r) for r in rows}
        with contextlib.suppress(OSError):
            for entry in os.scandir(folder):
                stem, _, suffix = entry.name.rpartition(".")
                if suffix in _ENTRY_SUFFIXES and stem not in keep:
                    _remove(entry.path)

    def keep_in_review(self, config: Config) -> None:
        """``keep_only`` the files in review now, as the index says (read-only); nothing
        when the index cannot be read."""
        if not config.database.exists():
            return
        try:
            with read_index(config) as store:
                rows = store.review_files(limit=MAX_IN_REVIEW)
                total = store.stats().by_status.get(FileStatus.REVIEW.value, 0)
        except (Unreadable, sqlite3.Error):
            return
        if total <= len(rows):
            self.keep_only(rows)

    # --- serving ---

    def get(self, row: FileRow, path: Path) -> bytes | None:
        """The picture of ``row`` (at ``path``, checked by ``find``), from the cache or
        made now; ``None`` when there is none, or not within ``WAIT`` seconds. A request
        never waits for a place to wait: past ``MAX_WAITING`` it gets ``None`` at once."""
        folder = self.folder()
        if folder is None:
            return None
        name = key(row)
        if (cached := self._read(folder, name)) is not None:
            return cached
        if self._is_failed(folder, name) or self._unchanged_since_found(name, path):
            return None
        if not self._waiting.acquire(blocking=False):
            return None
        future = None
        try:
            future = self._submit(folder, name, row, path)
            if future is None:
                return None
            return future.result(timeout=WAIT)
        except Exception:  # late (TimeoutError), cancelled at the end, or a bug: the icon
            return None
        finally:
            if future is not None:
                self._leave(name, future)
            self._waiting.release()

    def _unchanged_since_found(self, name: str, path: Path) -> bool:
        """The file was found changed since it was indexed and has not changed since."""
        with self._lock:
            seen = self._changed.get(name)
        if seen is None:
            return False
        try:
            info = os.lstat(path)
        except OSError:
            return True
        return seen == (info.st_ino, info.st_size, info.st_mtime_ns)

    def _submit(
        self, folder: Path, name: str, row: FileRow, path: Path
    ) -> Future[bytes | None] | None:
        with self._lock:
            if self._closed:
                return None
            future = self._pending.get(name)
            new = future is None
            if future is None:
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(1, thread_name_prefix="flib-ui-thumbnails")
                future = self._pool.submit(self._make, folder, name, row.sha256, path)
                self._pending[name] = future
            self._waiters[name] = self._waiters.get(name, 0) + 1
        if new:
            # Outside the lock: a job already done runs the callback here and now, and
            # ``_forget`` takes the lock (#159: a quick failure deadlocked the server).
            future.add_done_callback(lambda done: self._forget(name, done))
        return future

    def _leave(self, name: str, future: Future[bytes | None]) -> None:
        """A request stops waiting: a job nobody waits for any more and not started yet
        is cancelled, so given-up requests never pile up work."""
        with self._lock:
            left = self._waiters.get(name, 1) - 1
            if left > 0:
                self._waiters[name] = left
                return
            self._waiters.pop(name, None)
        future.cancel()  # does nothing once it runs

    def _forget(self, name: str, done: Future[bytes | None]) -> None:
        with self._lock:
            if self._pending.get(name) is done:
                del self._pending[name]

    def _make(self, folder: Path, name: str, sha256: str, path: Path) -> bytes | None:
        """On the worker: copy, check, draw, clean, keep. A lasting failure is kept as
        ``<name>.failed``; a timeout counts as a try; a passing failure leaves nothing."""
        rest = self._resting_until - self._clock()
        if rest > 0 and self._closing.wait(rest):
            return None
        try:
            work = Path(tempfile.mkdtemp(prefix=".work-", dir=folder))
        except OSError:
            return None
        started = self._clock()
        try:
            data = clean_png(self._draw(work, name, sha256, path))
        except (_Lasting, BadPicture):
            self._give_up(folder, name)
            return None
        except _Slow:
            self._timed_out(folder, name, started)
            return None
        except (_Passing, OSError):
            return None
        finally:
            shutil.rmtree(work, ignore_errors=True)
        with contextlib.suppress(OSError):
            self._write(folder, f"{name}.png", data)
        _remove(str(folder / f"{name}.tries"))
        return data

    def _give_up(self, folder: Path, name: str, why: bytes = b"") -> None:
        with contextlib.suppress(OSError):
            self._write(folder, f"{name}.failed", why)
        _remove(str(folder / f"{name}.tries"))

    def _is_failed(self, folder: Path, name: str) -> bool:
        """``<name>.failed`` is there; one written for timeouts lasts ``TIMED_OUT_AGE``
        (Quick Look may have been busy with something else all along)."""
        path = folder / f"{name}.failed"
        try:
            info = path.lstat()
            expired = time.time() - info.st_mtime > TIMED_OUT_AGE
            if expired and info.st_size == len(TIMED_OUT) and path.read_bytes() == TIMED_OUT:
                _remove(str(path))
                return False
        except OSError:
            return False
        return True

    def _timed_out(self, folder: Path, name: str, started: float) -> None:
        """A timeout is a try, not a verdict: Quick Look may be starting, or still busy
        with the file before (killing ``qlmanage`` does not stop its extension). It counts
        when the file ran clean: no *other* file timed out within ``QUIET`` seconds before
        it started (its own timeouts never excuse it). After ``MAX_TRIES`` counted ones
        (kept on disk, across runs) the file is given up, for ``TIMED_OUT_AGE`` only.
        Either way the worker rests ``REST`` seconds before the next file."""
        now = self._clock()
        last, self._last_timeout = self._last_timeout, (name, now)
        self._resting_until = now + REST
        if last is not None and last[0] != name and started - last[1] < QUIET:
            return
        tries_path = folder / f"{name}.tries"
        try:
            tries = int(tries_path.read_text(encoding="ascii") or "0")
        except (OSError, ValueError):
            tries = 0
        if tries + 1 >= MAX_TRIES:
            self._give_up(folder, name, TIMED_OUT)
            return
        with contextlib.suppress(OSError):
            self._write(folder, f"{name}.tries", str(tries + 1).encode())

    def _draw(self, work: Path, name: str, sha256: str, path: Path) -> bytes:
        try:
            kind = _copy(path, work, sha256)
        except _Changed as changed:
            with self._lock:
                self._changed[name] = changed.seen
                while len(self._changed) > MAX_CHANGED:
                    self._changed.pop(next(iter(self._changed)))
            raise _Passing("changed since it was indexed") from None
        source = work / f"source.{kind}"
        argv = [
            QLMANAGE,
            "-x",
            "-t",
            "-s",
            str(SIZE),
            "-c",
            UTIS[kind],
            "-o",
            str(work),
            str(source),
        ]
        # Nothing of flib's environment (API keys among it) but what Quick Look needs.
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(work)}
        env |= {k: os.environ[k] for k in PASSED_ENV if k in os.environ}
        with self._lock:
            if self._closed:
                raise _Passing("closing")
            process = start(argv, work, env)
            self._process = process
        try:
            process.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            raise _Slow from exc
        finally:
            with self._lock:
                self._process = None
                closed = self._closed
        if closed:
            raise _Passing("closing")
        drawn = work / f"{source.name}.png"
        try:
            fd = os.open(drawn, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as exc:
            raise _Lasting("Quick Look drew nothing") from exc
        with os.fdopen(fd, "rb") as fh:
            return fh.read(MAX_DRAWN_BYTES + 1)

    def close(self) -> None:
        """Stop: the picture being made is killed, waiting ones cancelled, the worker
        joined."""
        with self._lock:
            self._closed = True
            process, pool = self._process, self._pool
        self._closing.set()
        if process is not None:
            process.kill()
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)


class Process(Protocol):
    """What ``start`` returns: a running ``qlmanage`` (a fake one in tests)."""

    def wait(self, timeout: float) -> object:
        """Return once it ends; raise ``subprocess.TimeoutExpired`` after ``timeout``."""

    def kill(self) -> None:
        """Stop it, and everything it started, now."""


class _Quicklook:
    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    def wait(self, timeout: float) -> object:
        return self._process.wait(timeout=timeout)

    def kill(self) -> None:
        with contextlib.suppress(OSError):
            os.killpg(self._process.pid, signal.SIGKILL)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            self._process.wait(timeout=5)


def start(argv: list[str], cwd: Path, env: dict[str, str]) -> Process:
    """Start ``qlmanage``: no shell, nothing on stdin or out, in a process group of its
    own (a kill takes anything it started). Tests replace this with a fake in-process."""
    # A fixed program and arguments; the only path is our own copy's.
    process = subprocess.Popen(  # noqa: S603
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=cwd,
        env=env,
        start_new_session=True,
    )
    return _Quicklook(process)


class _Changed(Exception):
    def __init__(self, seen: tuple[int, int, int]) -> None:
        super().__init__("changed since it was indexed")
        self.seen = seen


def _copy(path: Path, work: Path, sha256: str) -> str:
    """Copy the file into ``work`` as ``source.<kind>``, reading it once, without following
    a link and without waiting on a pipe; the kind its first bytes say. Raises
    ``_Lasting`` (not a regular file, too large in bytes or pixels, not an allowed kind),
    ``_Passing`` (in iCloud only, unreadable now) or ``_Changed`` (not the indexed
    content)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise _Passing("unreadable") from exc
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise _Lasting("not a regular file")
        if hashing.is_dataless(info):
            raise _Passing("only in iCloud: reading it would download it")
        if info.st_size > MAX_SOURCE_BYTES:
            raise _Lasting("too large")
        head = fh.read(HEAD_BYTES)
        found = sniff(head)
        if found is None or (found == "pdf") != (family(path.name) == "pdf"):
            raise _Lasting("not what its name says")
        target = work / f"source.{found}"
        out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(out, "wb") as copy:
            total = 0
            chunk = head
            while chunk:
                total += len(chunk)
                if total > MAX_SOURCE_BYTES:
                    raise _Lasting("too large")
                digest.update(chunk)
                copy.write(chunk)
                chunk = fh.read(1 << 20)
    if digest.hexdigest() != sha256:
        raise _Changed((info.st_ino, info.st_size, info.st_mtime_ns))
    if found not in UNCHECKED:
        # A small file can say 40000 by 40000 and keep Quick Look busy past any timeout;
        # one whose size cannot be read is refused as well.
        with target.open("rb") as copy_read:
            size = pixel_size(copy_read, found)
        if size is None:
            raise _Lasting("no size to read")
        if size[0] * size[1] > MAX_PIXELS:
            raise _Lasting("too many pixels")
    return found
