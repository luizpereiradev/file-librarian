"""The only code in flib that changes the file system.

``move_no_replace`` renames with macOS ``renamex_np(..., RENAME_EXCL)``: the
kernel checks that the destination does not exist and performs the rename in
one atomic step, so a file that appears at the destination meanwhile is never
overwritten. It works for files and whole folders on the same volume. Across
volumes it fails with ``CrossVolumeError``, and the caller moves the item with
``copy_move`` instead (RF-33), in three journaled phases:

1. ``copying``: the destination volume must support ``RENAME_EXCL`` (exFAT
   and FAT do not: nothing is copied there). The item is copied into a new
   staging folder next to the destination (``.flib-<key>.copy``, ``key``
   being the journal entry's id and a random suffix) with ``copyfile(3)`` and
   ``COPYFILE_ALL`` (a folder entry by entry), which keeps extended
   attributes (download origin, Finder tags), ACLs, permissions, flags and
   timestamps; flushed to the disk
   (``F_FULLFSYNC``); and verified: the copy's contents must match the
   source's, and the source must still be what the caller expects (its
   SHA-256, or its manifest digest for a folder unit) and must not have
   changed while it was copied.
2. ``copied``: the verified copy is renamed into place with ``RENAME_EXCL``,
   so it never overwrites anything (a taken name gets the next candidate).
3. ``placed``: the source, if it is still what was copied, is renamed to
   ``.flib-<key>.delete`` beside it and only then deleted (read-only folders
   included; locked items are refused before copying), so a crash mid-way
   leaves either the whole
   source under its own name or a half-deleted item under a name that is
   clearly flib's. A source that changed after it was copied is kept, with a
   warning.

The caller journals each phase before it starts, and ``resume_copy`` decides
after a crash, from the phase and what is on disk, whether to finish the move
or roll it back. When either folder cannot be listed (an unmounted volume),
it decides nothing and the entry waits. The only things ever deleted are the
source of a move whose verified copy is in place, and the staging folder of a
copy that never got there while its source is still in place. Each is deleted
only if the entry under that name is still the very one flib set aside (device
and inode): the trash by the source's identity (checked moments before, or,
after a crash, journaled when the copy started), the staging folder by the
identity it had when it was made, or, after a crash, only while it holds
nothing but flib's copy.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import errno
import fcntl
import logging
import os
import secrets
import stat
import unicodedata
import uuid
from collections.abc import Callable, Iterable
from functools import cache
from itertools import chain
from pathlib import Path
from typing import Any, ClassVar, Literal

from file_librarian.hashing import content_digest, file_sha256, same_content, unit_manifest
from file_librarian.models import CopyPhase

_RENAME_EXCL = 0x00000004
# <copyfile.h>: COPYFILE_METADATA is ACL | STAT | XATTR; COPYFILE_ALL adds DATA.
_COPYFILE_METADATA = 0x00000007
_COPYFILE_ALL = 0x0000000F
_COPYFILE_EXCL = 1 << 17
_COPYFILE_NOFOLLOW = (1 << 18) | (1 << 19)
_STAGED_NAME = "item"

_USER_LOCKS = stat.UF_IMMUTABLE | stat.UF_APPEND
_LOCKS = _USER_LOCKS | stat.SF_IMMUTABLE | stat.SF_APPEND
_NO_RENAME_EXCL = frozenset({errno.ENOTSUP, errno.EINVAL})

Journal = Callable[[CopyPhase, Path], None]
"""Records that a cross-volume move enters a phase, aiming at the given destination."""

log = logging.getLogger(__name__)


class DestinationExistsError(FileExistsError):
    pass


class CrossVolumeError(OSError):
    pass


class CopyMismatchError(OSError):
    """A copy did not match its source, or the source changed while it was copied."""


class UnsupportedVolumeError(OSError):
    """The destination volume cannot rename without replacing, so nothing is moved there."""


class UnavailableError(OSError):
    """The volume of an interrupted copy is not there (unmounted)."""


class LockedError(OSError):
    """The item, or something inside it, is locked (Finder's Locked, or an immutable flag)."""


@cache
def _libc() -> ctypes.CDLL:
    lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    lib.renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    lib.renamex_np.restype = ctypes.c_int
    lib.renameatx_np.argtypes = [
        ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
    ]  # fmt: skip
    lib.renameatx_np.restype = ctypes.c_int
    lib.getattrlist.argtypes = [
        ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong,
    ]  # fmt: skip
    lib.getattrlist.restype = ctypes.c_int
    lib.fgetattrlist.argtypes = [
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong,
    ]  # fmt: skip
    lib.fgetattrlist.restype = ctypes.c_int
    lib.copyfile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    lib.copyfile.restype = ctypes.c_int
    lib.fchflags.argtypes = [ctypes.c_int, ctypes.c_uint]
    lib.fchflags.restype = ctypes.c_int
    return lib


_AT_FDCWD = -2  # <sys/fcntl.h> on macOS


def move_into(src: Path, folder_fd: int, name: str) -> None:
    """Rename ``src`` to ``name`` inside the open folder ``folder_fd``; never overwrites.

    The item goes into the very folder that was opened (``open_folder``),
    whatever its path leads to by now: a folder swapped for a symlink
    meanwhile cannot send it elsewhere.
    """
    rc = _libc().renameatx_np(
        _AT_FDCWD, os.fsencode(src), folder_fd, os.fsencode(name), _RENAME_EXCL
    )
    if rc == 0:
        return
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise DestinationExistsError(err, "destination exists", name)
    if err == errno.EXDEV:
        raise CrossVolumeError(err, "source and destination are on different volumes", name)
    raise OSError(err, os.strerror(err), str(src))


def open_folder(path: Path) -> int:
    """A descriptor of the real folder ``path``; ``OSError`` if its last component is a
    symlink (``ELOOP``) or not a folder."""
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def folder_identity(path: Path) -> tuple[int, int] | None:
    """``path``'s (device, inode) when it is a real folder, not a symlink; else ``None``."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino) if stat.S_ISDIR(st.st_mode) else None


class _AttrList(ctypes.Structure):
    """``struct attrlist`` of ``getattrlist(2)``."""

    _fields_: ClassVar[list[tuple[str, Any]]] = [
        ("bitmapcount", ctypes.c_ushort),
        ("reserved", ctypes.c_uint16),
        ("commonattr", ctypes.c_uint32),
        ("volattr", ctypes.c_uint32),
        ("dirattr", ctypes.c_uint32),
        ("fileattr", ctypes.c_uint32),
        ("forkattr", ctypes.c_uint32),
    ]


_ATTR_VOL_INFO = 0x80000000
_ATTR_VOL_UUID = 0x00040000


def volume_uuid(folder: Path | int) -> str | None:
    """The UUID of the volume ``folder`` (a path, or an open descriptor) is on.

    Unlike ``st_dev``, which macOS hands out again each time a volume is mounted, it
    stays the same across remounts and restarts. ``None`` when the file system has none
    (some network shares) or it cannot be read.
    """
    attrs = _AttrList(5, 0, 0, _ATTR_VOL_INFO | _ATTR_VOL_UUID, 0, 0, 0)
    buf = ctypes.create_string_buffer(64)
    lib = _libc()
    if isinstance(folder, int):
        rc = lib.fgetattrlist(folder, ctypes.byref(attrs), buf, len(buf), 0)
    else:
        rc = lib.getattrlist(os.fsencode(folder), ctypes.byref(attrs), buf, len(buf), 0)
    if rc != 0 or int.from_bytes(buf.raw[:4], "little") < 20:
        return None
    raw = buf.raw[4:20]
    return None if raw == bytes(16) else str(uuid.UUID(bytes=raw))


def trusted_path(folder: Path) -> bool:
    """No other account can have swapped anything on the way to ``folder``: every
    folder and link on the way, as spelled and as resolved, is this account's or the
    system's (root's), none sits in a folder others can write to (unless it is sticky,
    where they cannot rename what is not theirs), and ``folder`` itself is a real folder
    of this account's."""
    me = os.getuid()
    real = Path(os.path.realpath(folder))
    for path in (folder, real):
        steps = [*reversed(path.parents[:-1]), path]
        for parent, step in zip([Path("/"), *steps], steps, strict=False):
            try:
                st, up = os.lstat(step), os.lstat(parent)
            except OSError:
                return False
            open_to_others = up.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            if st.st_uid not in (0, me) or (open_to_others and not up.st_mode & stat.S_ISVTX):
                return False
    try:
        st = os.lstat(real)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == me


class _StatFs(ctypes.Structure):
    """``struct statfs`` of ``statfs(2)`` (64-bit inodes, as on every supported Mac)."""

    _fields_ = [
        ("f_bsize", ctypes.c_uint32),
        ("f_iosize", ctypes.c_int32),
        ("f_blocks", ctypes.c_uint64),
        ("f_bfree", ctypes.c_uint64),
        ("f_bavail", ctypes.c_uint64),
        ("f_files", ctypes.c_uint64),
        ("f_ffree", ctypes.c_uint64),
        ("f_fsid", ctypes.c_int32 * 2),
        ("f_owner", ctypes.c_uint32),
        ("f_type", ctypes.c_uint32),
        ("f_flags", ctypes.c_uint32),
        ("f_fssubtype", ctypes.c_uint32),
        ("f_fstypename", ctypes.c_char * 16),
        ("f_mntonname", ctypes.c_char * 1024),
        ("f_mntfromname", ctypes.c_char * 1024),
        ("f_flags_ext", ctypes.c_uint32),
        ("f_reserved", ctypes.c_uint32 * 7),
    ]


_MNT_IGNORE_OWNERSHIP = 0x00200000
_NO_OWNERS = frozenset({b"msdos", b"exfat", b"ntfs", b"lifs"})
"""File systems that keep no owners or modes (FAT, exFAT, NTFS read through macOS)."""
_STATFS = "statfs$INODE64"
"""The 64-bit-inode ``statfs`` of an Intel Mac; Apple silicon has only ``statfs``."""


def ignores_ownership(path: Path) -> bool:
    """``path``'s volume keeps no meaningful owners (FAT, exFAT, NTFS, or mounted with
    "Ignore ownership", as disk images are): every account sees its items as its own,
    with the same modes. ``False`` when it cannot be told."""
    fn = getattr(_libc(), _STATFS, None) or _libc().statfs
    info = _StatFs()
    if fn(os.fsencode(path), ctypes.byref(info)) != 0:
        return False
    return bool(info.f_flags & _MNT_IGNORE_OWNERSHIP) or info.f_fstypename in _NO_OWNERS


AboveProblem = Literal["changeable", "unverifiable"]


def check_above(folder: Path) -> tuple[Path, AboveProblem] | None:
    """The first folder (or link) on the way to ``folder``, not ``folder`` itself, that
    another account could replace (with a link to a private folder of yours, say):
    ``(it, "changeable")`` for one that is neither this account's nor the system's, or
    that sits in a folder others can write to (unless it is sticky); ``(it,
    "unverifiable")`` for one that cannot be looked at (missing, an unmounted volume);
    else ``None``. Checked as spelled and as resolved. Only owners and mode bits are
    read, not ACLs. On a volume that keeps no owners (``ignores_ownership``) nothing at
    or below its mount point is judged by them. ``folder`` itself is ``open_input``'s
    and ``input_folder_risk``'s to judge (audit 2, M8)."""
    me = os.getuid()
    resolved = Path(os.path.realpath(folder.parent)) / folder.name
    for path in (folder, resolved):
        steps = list(reversed(path.parents[:-1]))  # below "/", down to the parent
        for parent, step in zip([Path("/"), *steps], steps, strict=False):
            try:
                st, up = os.lstat(step), os.lstat(parent)
            except OSError:
                return step, "unverifiable"
            if ignores_ownership(parent):
                continue  # modes there are not what anyone can do
            open_to_others = up.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            if st.st_uid not in (0, me) or (open_to_others and not up.st_mode & stat.S_ISVTX):
                return step, "changeable"
    return None


def changeable_above(folder: Path) -> Path | None:
    """``check_above``'s folder when another account could replace it, else ``None``."""
    found = check_above(folder)
    return found[0] if found is not None and found[1] == "changeable" else None


def entry_identity(path: Path) -> tuple[int, int] | None:
    """``path``'s own (device, inode), never following a symlink; ``None`` if absent."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def move_no_replace(src: Path, dst: Path) -> None:
    """Rename ``src`` to ``dst``; fail if ``dst`` exists. Never overwrites.

    On a case-insensitive volume, ``a.pdf`` -> ``A.pdf`` finds the source
    itself at the destination; when it is provably the same directory entry,
    the rename only changes the name's case and goes ahead.
    """
    rc = _libc().renamex_np(os.fsencode(src), os.fsencode(dst), _RENAME_EXCL)
    if rc == 0:
        return
    err = ctypes.get_errno()
    if err == errno.EEXIST and _same_entry(src, dst):
        if _libc().renamex_np(os.fsencode(src), os.fsencode(dst), 0) == 0:
            return
        err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise DestinationExistsError(err, "destination exists", str(dst))
    if err == errno.EXDEV:
        raise CrossVolumeError(err, "source and destination are on different volumes", str(dst))
    raise OSError(err, os.strerror(err), str(src))


def _fold(name: str) -> str:
    return unicodedata.normalize("NFD", name).casefold()


def _same_entry(src: Path, dst: Path) -> bool:
    """Whether ``dst`` is just another spelling of ``src``'s own directory entry.

    Same folder, names equal but for case, same inode, and no
    entry spelled exactly like ``dst`` (a hard link with that name on a
    case-sensitive volume is a different entry and must not be replaced).
    """
    if src.parent != dst.parent or src.name == dst.name or _fold(src.name) != _fold(dst.name):
        return False
    try:
        a, b = os.lstat(src), os.lstat(dst)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) and not has_exact_name(dst)


def has_exact_name(path: Path) -> bool:
    """Whether ``path``'s folder holds an entry spelled exactly like ``path`` (up to NFC).

    On a case-insensitive volume ``A.pdf`` opens ``a.pdf``, so existing is not enough.
    """
    try:
        names = [entry.name for entry in path.parent.iterdir()]
    except OSError:
        return False
    wanted = unicodedata.normalize("NFC", path.name)
    return any(unicodedata.normalize("NFC", n) == wanted for n in names)


def ensure_folder(path: Path, *, inside: Path) -> list[Path]:
    """Create ``path`` (a folder under ``inside``) refusing symlinks on the way.

    A symlinked category folder could send files anywhere on disk, so every
    existing component from ``inside`` down must be a real directory.
    Returns the folders it created, outermost first.
    """
    if not (path == inside or path.is_relative_to(inside)):
        raise ValueError(f"{path} is outside {inside}")
    created: list[Path] = []
    current = inside.parent
    for part in path.relative_to(inside.parent).parts:
        current = current / part
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            current.mkdir()
            created.append(current)
            continue
        if not stat.S_ISDIR(st.st_mode):
            raise NotADirectoryError(f"{current} exists and is not a real folder (symlink or file)")
    return created


# --- moving across volumes (RF-33) ---------------------------------------------------------


def new_copy_key(op_id: int) -> str:
    """The journal entry's id and a random suffix, so a reset database never reuses names."""
    return f"{op_id}-{secrets.token_hex(4)}"


def staging_folder(folder: Path, key: str) -> Path:
    """Where the cross-volume move ``key`` stages its copy before it goes into ``folder``."""
    return folder / f".flib-{key}.copy"


def trash_path(source: Path, key: str) -> Path:
    """Where the cross-volume move ``key`` puts its source just before deleting it."""
    return source.parent / f".flib-{key}.delete"


def copy_move(
    src: Path, candidates: Iterable[Path], *, key: str, expected: str, journal: Journal
) -> tuple[Path, str | None]:
    """Move ``src`` to the first free name in ``candidates`` by copy, verify, delete.

    The candidates share one folder. ``key`` (see ``new_copy_key``) names
    the staging and trash paths, so recovery finds them; ``expected`` is what
    the source must still be (see ``hashing.same_content``). Until the copy
    is in place, any error removes the staging folder and leaves the source
    untouched. Returns the new path, and a warning if something went wrong
    after that (the move stands: the verified copy is in place).
    """
    names = iter(candidates)
    first = next(names)
    stage = staging_folder(first.parent, key)
    journal(CopyPhase.COPYING, first)
    item, before = copy_verified(src, stage, expected)
    staged = entry_identity(stage)
    journal(CopyPhase.COPIED, first)
    try:
        final = _place(item, chain([first], names), lambda c: journal(CopyPhase.COPIED, c))
    except OSError:
        _remove_quietly(stage, staged)  # the source is still there
        raise
    journal(CopyPhase.PLACED, final)
    warnings = [_sync_warning(final.parent), _discard(src, trash_path(src, key), expected, before)]
    return final, "; ".join(w for w in warnings if w) or None


def copy_move_into(
    src: Path, folder_fd: int, dst: Path, *, key: str, expected: str, journal: Journal
) -> str | None:
    """``copy_move`` of ``src`` to ``dst``, anchored to ``folder_fd``, an open descriptor
    of the very folder ``dst`` goes into (``open_folder``, its identity checked by the
    caller): a folder swapped for a link once checked cannot send the item elsewhere
    (audit 2, L12).

    The staging folder is made inside ``folder_fd`` and opened without following a
    link; the copy is written into it by path only while that path still leads to it,
    then checked to be in it, and renamed into ``folder_fd`` relative to descriptors.
    Staging and trash names are ``copy_move``'s, so a crash is recovered the same way.
    Returns a warning if something went wrong once the copy was in place."""
    stage = staging_folder(dst.parent, key)
    journal(CopyPhase.COPYING, dst)
    before = os.lstat(src)
    _refuse_locked(src)
    os.mkdir(stage.name, mode=0o700, dir_fd=folder_fd)
    stage_fd = os.open(stage.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder_fd)
    try:
        made = os.fstat(stage_fd)
        made_id = (made.st_dev, made.st_ino)
        try:
            _require_rename_excl_at(stage_fd, stage)
            if entry_identity(stage) != made_id:
                raise OSError(errno.EAGAIN, "the original folder changed meanwhile", str(stage))
            item = stage / _STAGED_NAME
            _copyfile(src, item)
            _sync_tree(item)
            os.fsync(stage_fd)
            _verify(src, item, before, expected)
            staged = os.stat(_STAGED_NAME, dir_fd=stage_fd, follow_symlinks=False)
            if entry_identity(item) != (staged.st_dev, staged.st_ino):
                raise OSError(errno.EAGAIN, "the original folder changed meanwhile", str(stage))
            journal(CopyPhase.COPIED, dst)
            _rename_at(stage_fd, _STAGED_NAME, folder_fd, dst.name)
        except BaseException:
            _remove_at_quietly(folder_fd, stage.name, made_id)
            raise
    finally:
        os.close(stage_fd)
    with contextlib.suppress(OSError):
        os.rmdir(stage.name, dir_fd=folder_fd)
    journal(CopyPhase.PLACED, dst)
    try:
        fcntl.fcntl(folder_fd, fcntl.F_FULLFSYNC)
        flushed = None
    except OSError as exc:
        flushed = f"could not flush {dst.parent} to disk: {exc.strerror or exc}"
    warnings = [flushed, _discard(src, trash_path(src, key), expected, before)]
    return "; ".join(w for w in warnings if w) or None


def _rename_at(from_fd: int, from_name: str, to_fd: int, to_name: str) -> None:
    """Rename ``from_name`` in ``from_fd`` to ``to_name`` in ``to_fd``; never overwrites."""
    rc = _libc().renameatx_np(
        from_fd, os.fsencode(from_name), to_fd, os.fsencode(to_name), _RENAME_EXCL
    )
    if rc == 0:
        return
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise DestinationExistsError(err, "destination exists", to_name)
    if err in _NO_RENAME_EXCL:
        raise UnsupportedVolumeError(
            err,
            "the destination volume cannot rename without replacing, "
            "so flib does not move items there",
            to_name,
        )
    raise OSError(err, os.strerror(err), to_name)


def _require_rename_excl_at(folder_fd: int, where: Path) -> None:
    """``require_rename_excl`` inside the open folder ``folder_fd``."""
    token = secrets.token_hex(4)
    probe, probed = f".flib-probe-{token}", f".flib-probed-{token}"
    os.mkdir(probe, dir_fd=folder_fd)
    try:
        _rename_at(folder_fd, probe, folder_fd, probed)
    except UnsupportedVolumeError as exc:
        raise UnsupportedVolumeError(exc.errno, exc.strerror, str(where)) from exc
    finally:
        for name in (probe, probed):
            with contextlib.suppress(FileNotFoundError):
                os.rmdir(name, dir_fd=folder_fd)


def _remove_at_quietly(dir_fd: int, name: str, expected: tuple[int, int]) -> None:
    """Remove the staging folder ``name`` made in ``dir_fd``, if it is still that one."""
    try:
        _remove_at(dir_fd, name, expected)
    except OSError as exc:
        log.warning("could not remove %s: %s", name, exc.strerror or exc)


def copy_verified(src: Path, stage: Path, expected: str) -> tuple[Path, os.stat_result]:
    """Copy ``src`` into the new folder ``stage``, flush and verify it.

    Returns the copy and the source's ``lstat`` from before the copy. A
    locked item (or a folder with anything locked inside) is refused before
    anything is written, as a rename on one volume would refuse it. On any
    other failure (a volume without ``RENAME_EXCL``, a full disk, a mismatch,
    a source that changed meanwhile) ``stage`` is removed again and the error
    raised; ``src`` is never touched.
    """
    before = os.lstat(src)
    _refuse_locked(src)
    stage.mkdir()  # fails if a stale one is there: nothing of ours is overwritten
    made = entry_identity(stage)
    item = stage / _STAGED_NAME
    try:
        require_rename_excl(stage)
        _copyfile(src, item)
        _sync_tree(item)
        _sync(stage)
        _verify(src, item, before, expected)
    except Exception:
        _remove_quietly(stage, made)  # never hide the error that matters behind a cleanup error
        raise
    return item, before


def volume_of(folder: Path) -> int:
    """The device of ``folder``, recorded when a copy starts (see ``resume_copy``)."""
    return folder.stat().st_dev


def resume_copy(
    src: Path,
    dst: Path,
    *,
    key: str,
    phase: CopyPhase,
    expected: str,
    journal: Journal,
    volumes: tuple[int | None, int | None] = (None, None),
    item_identity: tuple[int, int] | None = None,
) -> Path | None:
    """Finish or roll back a ``copy_move`` that a crash cut off in ``phase``.

    Returns where the item now is when the move was completed, or ``None``
    when it was rolled back, the source left as it is. A copy is deleted only
    while its source is still in place, and a staging folder only while it
    holds nothing but flib's copy. ``volumes`` are the devices of the
    source's and the destination's folders when the copy started. If either
    volume is gone (unmounted) it raises ``UnavailableError``, having changed
    nothing: an unmounted volume must not look like a vanished copy. A folder
    removed from a volume that is still there is simply absent.
    ``item_identity``: the source's (device, inode) journaled when the copy
    started. A source already moved aside (``.flib-<key>.delete``) is deleted
    only if it is still that entry; with none journaled it is kept, and logged.
    """
    for folder, volume in zip((src.parent, dst.parent), volumes, strict=True):
        if _volume_missing(folder, volume):
            raise UnavailableError(errno.ENOENT, "volume not available", str(folder))
    stage = staging_folder(dst.parent, key)
    item = stage / _STAGED_NAME
    if phase is CopyPhase.COPYING:
        if os.path.lexists(src):
            _remove_stage(stage)  # never verified, and the source is still there
            return None
        # The source is gone: a later phase may have been lost, or it was deleted by hand.
        if not (_holds(dst, expected) or _holds(item, expected)):
            return None  # nothing verifiable: leave whatever is there alone
        phase = CopyPhase.COPIED
    if phase is CopyPhase.COPIED and os.path.lexists(item):
        try:
            dst = _place(item, [dst], lambda c: journal(CopyPhase.COPIED, c))
        except OSError:
            if os.path.lexists(src):
                _remove_stage_quietly(stage)
            return None
        journal(CopyPhase.PLACED, dst)
    source = src if os.path.lexists(src) else None
    if not _holds(dst, expected, source, trusted=True):
        # The copy never reached its destination, or is not ours, or is gone from there.
        trash = trash_path(src, key)
        if os.path.lexists(trash) and not os.path.lexists(src):
            move_no_replace(trash, src)
        if os.path.lexists(src):
            _remove_stage_quietly(stage)
        return None
    _remove_stage_quietly(stage)
    if warning := _discard(src, trash_path(src, key), expected, trashed=item_identity):
        log.warning("%s: %s", src, warning)
    return dst


def remove_tree(path: Path, expected: tuple[int, int] | None = None) -> None:
    """Delete ``path`` (a file, symlink or folder) if it exists, never following symlinks.

    Only flib's own staging and trash paths are removed this way. The walk
    goes through open folder descriptors (``O_NOFOLLOW``, names relative to
    them), so a folder swapped for a symlink meanwhile cannot lead it
    elsewhere. With ``expected`` (a device and inode), the entry at ``path``
    must be that one, checked before anything is removed and again once a
    folder is open: another entry put under flib's name is never touched
    (``OSError`` ``EAGAIN``). Read-only folders and ``uchg`` entries of
    flib's own copies are unlocked first; entries that vanish meanwhile
    (such as the ``._`` files some volumes keep beside each file) are skipped.
    """
    try:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        return
    try:
        _remove_at(parent, path.name, expected)
    finally:
        os.close(parent)


def _remove_at(dir_fd: int, name: str, expected: tuple[int, int] | None = None) -> None:
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if expected is not None and (st.st_dev, st.st_ino) != expected:
        raise OSError(errno.EAGAIN, "not the item flib set aside, so it was left alone", name)
    if stat.S_ISDIR(st.st_mode):
        _empty_folder_at(dir_fd, name, st)
        with contextlib.suppress(FileNotFoundError):
            os.rmdir(name, dir_fd=dir_fd)
        return
    if stat.S_ISREG(st.st_mode) and st.st_flags & _USER_LOCKS:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        try:
            _unlock(fd, st)
        finally:
            os.close(fd)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name, dir_fd=dir_fd)


def _empty_folder_at(dir_fd: int, name: str, st: os.stat_result) -> None:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(name, flags, dir_fd=dir_fd)
    except PermissionError:  # a folder without read permission at all
        os.chmod(name, 0o700, dir_fd=dir_fd, follow_symlinks=False)
        fd = os.open(name, flags, dir_fd=dir_fd)
    try:
        _unlock(fd, st)
        mode = os.fstat(fd).st_mode
        if mode & 0o700 != 0o700:
            os.fchmod(fd, stat.S_IMODE(mode) | 0o700)
        with os.scandir(fd) as entries:
            names = [entry.name for entry in entries]
        for child in names:
            _remove_at(fd, child)
    finally:
        os.close(fd)


def _unlock(fd: int, expected: os.stat_result) -> None:
    """Clear the user lock flags of the open ``fd``, which must be the entry ``expected``."""
    st = os.fstat(fd)
    if (st.st_dev, st.st_ino) != (expected.st_dev, expected.st_ino):
        raise OSError(errno.EAGAIN, "changed while it was being removed")
    if st.st_flags & _USER_LOCKS and _libc().fchflags(fd, st.st_flags & ~_USER_LOCKS) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def _refuse_locked(src: Path) -> None:
    """Raise ``LockedError`` if ``src`` or anything inside it is locked.

    A locked item cannot be renamed on its own volume either, so it is not
    moved to another one, where flib would have to delete the locked original.
    """
    inside = (Path(d, n) for d, ds, fs in os.walk(src) for n in [*ds, *fs])
    for path in chain([src], inside):
        if os.lstat(path).st_flags & _LOCKS:
            raise LockedError(
                errno.EPERM, "locked (Finder's Locked); unlock it to let flib move it", str(path)
            )


def _remove_quietly(path: Path, expected: tuple[int, int] | None) -> None:
    """Remove a staging folder made moments ago, if it is still the one made."""
    if expected is None:  # never even seen after it was made: leave whatever is there
        return
    try:
        remove_tree(path, expected)
    except OSError as exc:
        log.warning("could not remove %s: %s", path, exc.strerror or exc)


def _remove_stage(stage: Path) -> None:
    """Remove a staging folder found after a crash, if it holds only flib's copy.

    Its identity was not journaled: a real folder with nothing in it but
    ``item`` (or a probe folder of ``require_rename_excl``) is taken for
    flib's, and anything else under that name is left alone, logged.
    """
    try:
        st = os.lstat(stage)
    except FileNotFoundError:
        return
    names: list[str] = []
    if stat.S_ISDIR(st.st_mode):
        with os.scandir(stage) as entries:
            names = [entry.name for entry in entries]
    ours = all(n == _STAGED_NAME or n.startswith(".flib-probe") for n in names)
    if not stat.S_ISDIR(st.st_mode) or not ours:
        log.warning("left %s alone: it does not hold only flib's copy", stage)
        return
    remove_tree(stage, (st.st_dev, st.st_ino))


def _remove_stage_quietly(stage: Path) -> None:
    try:
        _remove_stage(stage)
    except OSError as exc:
        log.warning("could not remove %s: %s", stage, exc.strerror or exc)


def _volume_missing(folder: Path, volume: int | None) -> bool:
    """``folder`` cannot be listed, and its volume is not mounted (as far as can be told).

    The nearest existing ancestor tells: on another device than ``volume``,
    the volume is gone; on the same one, only the folder is. Without a
    recorded ``volume``, any folder that cannot be listed counts as missing.
    """
    try:
        with os.scandir(folder):
            return False
    except OSError:
        pass
    if volume is None:
        return True
    ancestor = folder
    while not os.path.lexists(ancestor) and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    try:
        return ancestor.stat().st_dev != volume
    except OSError:
        return True


def _holds(path: Path, expected: str, source: Path | None = None, *, trusted: bool = False) -> bool:
    """``path``, spelled exactly, holds the item that was copied.

    A file must hash to ``expected``. A folder must have the same contents as
    ``source`` while it exists; without it, its manifest must equal
    ``expected``, unless the journal already said the copy was verified
    (``trusted``): its own manifest differs on a volume with coarser times.
    """
    try:
        if not has_exact_name(path) or path.is_symlink():
            return False
        if not path.is_dir():
            return file_sha256(path) == expected
        if source is not None and source.is_dir():
            return content_digest(path) == content_digest(source)
        return trusted or unit_manifest(path).digest == expected
    except OSError:
        return False


def require_rename_excl(folder: Path) -> None:
    """Fail unless the volume of ``folder`` can rename without replacing (exFAT cannot).

    Renames an empty probe folder inside ``folder`` with ``RENAME_EXCL``.
    """
    token = secrets.token_hex(4)
    probe, probed = folder / f".flib-probe-{token}", folder / f".flib-probed-{token}"
    probe.mkdir()
    try:
        move_no_replace(probe, probed)
    except OSError as exc:
        if exc.errno in _NO_RENAME_EXCL:
            raise UnsupportedVolumeError(
                exc.errno,
                "the destination volume cannot rename without replacing, "
                "so flib does not move items there",
                str(folder),
            ) from exc
        raise
    finally:
        for path in (probe, probed):
            with contextlib.suppress(FileNotFoundError):
                path.rmdir()


def _copyfile(src: Path, dst: Path) -> None:
    """Copy ``src`` (a file, symlink or whole folder) to the new path ``dst``, metadata included.

    A folder is walked here rather than with ``COPYFILE_RECURSIVE``, which
    fails on a symlink inside a read-only folder: each folder is created
    writable, filled, and only then given its own permissions, flags, dates,
    extended attributes and ACLs.
    """
    _copy_entry(src, dst)


def _copy_entry(src: Path, dst: Path) -> None:
    if not stat.S_ISDIR(os.lstat(src).st_mode):
        _copyfile_call(src, dst, _COPYFILE_ALL | _COPYFILE_EXCL | _COPYFILE_NOFOLLOW)
        return
    dst.mkdir(mode=0o700)
    with os.scandir(src) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        _copy_entry(src / name, dst / name)
    _copyfile_call(src, dst, _COPYFILE_METADATA | _COPYFILE_NOFOLLOW)


def _copyfile_call(src: Path, dst: Path, flags: int) -> None:
    if _libc().copyfile(os.fsencode(src), os.fsencode(dst), None, flags) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(dst))


def _sync(path: Path) -> None:
    """Flush ``path`` to the disk itself, not only to the drive's cache, where supported."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        except OSError:
            os.fsync(fd)  # some file systems (network shares) only offer fsync
    finally:
        os.close(fd)


def _sync_warning(path: Path) -> str | None:
    """Flush a folder whose entries changed; once the item is in place, failing is a warning."""
    try:
        _sync(path)
    except OSError as exc:
        return f"could not flush {path} to disk: {exc.strerror or exc}"
    return None


def _sync_tree(root: Path) -> None:
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            path = Path(dirpath, name)
            if stat.S_ISREG(os.lstat(path).st_mode):
                _sync(path)
        _sync(Path(dirpath))
    if not stat.S_ISDIR(os.lstat(root).st_mode):
        _sync(root)


def _identity(st: os.stat_result) -> tuple[int, int, int]:
    return st.st_ino, st.st_size, st.st_mtime_ns


def _verify(src: Path, copy: Path, before: os.stat_result, expected: str) -> None:
    """The copy matches the source, which is still ``expected`` and did not change meanwhile."""
    after = os.lstat(src)
    if _identity(after) != _identity(before):
        raise CopyMismatchError(errno.EAGAIN, "changed while it was copied", str(src))
    if stat.S_ISDIR(after.st_mode):
        same = unit_manifest(src).digest == expected and content_digest(copy) == content_digest(src)
    else:
        same = file_sha256(copy) == expected
    if not same:
        raise CopyMismatchError(errno.EIO, "the copy does not match the original", str(src))


def _place(item: Path, candidates: Iterable[Path], trying: Callable[[Path], None]) -> Path:
    """Rename the staged ``item`` to the first free candidate, then drop its staging folder."""
    for candidate in candidates:
        trying(candidate)
        try:
            move_no_replace(item, candidate)
        except DestinationExistsError:
            continue
        with contextlib.suppress(OSError):
            item.parent.rmdir()
        return candidate
    raise DestinationExistsError(errno.EEXIST, "no free name", str(item))


def _discard(
    src: Path,
    trash: Path,
    expected: str,
    before: os.stat_result | None = None,
    *,
    trashed: tuple[int, int] | None = None,
) -> str | None:
    """Delete the source of a copy now in place, if it is still what was copied.

    A file checked moments ago (``before``, its ``lstat`` from before the
    copy) is compared by inode, size and modification time; otherwise, and
    for a folder always (its manifest is cheap), by content. It is renamed
    aside first, so its own name never holds a half-deleted item, and put
    back if what was renamed is not what was checked. Then the trash path is
    deleted only while it is still that entry (device and inode). A source
    found already moved aside (recovery) is deleted only if it is
    ``trashed``, the identity journaled for it; without one it is kept.
    Returns a warning instead of raising: by now the move itself stands.
    """
    try:
        if os.path.lexists(src):
            st = os.lstat(src)
            if before is not None and not stat.S_ISDIR(st.st_mode):
                same = _identity(st) == _identity(before)
            else:
                same = same_content(src, expected)
            if not same:
                return "the original changed after it was copied, so it was kept"
            move_no_replace(src, trash)
            if os.lstat(trash).st_ino != st.st_ino:
                move_no_replace(trash, src)
                return "the original changed while it was being removed, so it was kept"
            trashed = (st.st_dev, st.st_ino)
        elif not os.path.lexists(trash):
            return _sync_warning(src.parent)
        if trashed is None:
            return f"copied; the original was kept, moved aside as {trash.name}"
        remove_tree(trash, trashed)
    except OSError as exc:
        return f"copied, but the original could not be removed: {exc.strerror or exc}"
    return _sync_warning(src.parent)
