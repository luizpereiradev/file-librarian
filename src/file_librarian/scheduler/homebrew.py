"""flib installed by Homebrew (``brew install luizpereiradev/tap/flib``): where its
dedicated interpreter lives, and how it is made.

The formula installs flib into ``<root>/Cellar/flib/<version>/libexec``, reached
through the ``opt`` link ``<root>/opt/flib``, on Homebrew's framework build of
Python. Two things about that build rule out the plain copy ``scheduler`` makes
for a uv install:

- ``bin/python3.x`` is a small launcher that re-executes the framework's shared
  ``Resources/Python.app/Contents/MacOS/Python``: the process macOS sees (and
  grants folder access to) would be that one, shared by every Homebrew Python
  program, whatever flib's copy is called.
- Both link the framework by its versioned path,
  ``<root>/Cellar/python@3.x/<patch>/…/Python``, which ``brew upgrade python@3.x``
  deletes.

And everything in the keg moves on each ``brew upgrade flib``. So the dedicated
interpreter is made outside the keg, in ``<root>/var/flib`` (``Homebrew.env``),
which upgrades keep:

- ``bin/flib-python``: a copy of the framework's real interpreter (the one in
  ``Python.app``), its framework load path changed to the ``opt`` path of
  ``python@3.x`` (which patch upgrades keep) and signed again, ad hoc. Run
  directly, it is the process: its own path, its own signature.
- ``pyvenv.cfg`` beside ``bin``, so Python takes that folder as an environment,
  and ``lib/python3.x/site-packages/flib.pth`` naming the keg's packages by
  their ``opt`` path.

The load path is rewritten here, inside the load command (the ``opt`` path is
always shorter than the versioned one, so it fits), and the copy is signed with
``/usr/bin/codesign``, part of macOS: nothing needs the developer tools. A copy
made from the same Python is the same bytes, so remaking it after an upgrade
does not change what macOS sees.
"""

from __future__ import annotations

import contextlib
import grp
import os
import platform
import pwd
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CODESIGN = "/usr/bin/codesign"
IDENTIFIER = "io.github.luizpereiradev.file-librarian.python"
"""The code signing identifier of the dedicated interpreter, whatever its file is called."""
PTH_NAME = "flib.pth"

_MH_MAGIC_64 = 0xFEEDFACF
# LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LOAD_UPWARD_DYLIB
_DYLIB_COMMANDS = {0xC, 0x80000018, 0x8000001F, 0x80000023}
_MACOS = ("/usr/lib/", "/System/")
_COMMANDS_LIMIT = 1 << 20
_READ_LIMIT = 64 << 20
"""Larger files are not read: no library Homebrew's Python loads comes near it."""
_LIBRARY_LIMIT = 64
_WALK_DEPTH = 24
_WALK_LIMIT = 20000
_OPENSSL_DIRS = ("OPENSSLDIR", "MODULESDIR", "ENGINESDIR")
"""How OpenSSL's library records its compiled-in folders (``OPENSSLDIR: "<path>"``)."""
_SPLIT_MODULES = ("tk", "gdbm")
"""Homebrew's separate formulae of standard library modules (``python-tk@3.x``), whose
``libexec`` its ``sitecustomize`` adds to ``sys.path``."""


class HomebrewError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Homebrew:
    libexec: Path
    """The keg's environment by its ``opt`` path: ``<root>/opt/<name>/libexec``."""
    env: Path
    """Where the dedicated interpreter lives: ``<root>/var/<name>``."""


def keg_libexec(prefix: Path) -> Path | None:
    """``<root>/opt/<name>/libexec`` when ``prefix`` is the environment of a Homebrew
    formula (``<root>/Cellar/<name>/<version>/libexec``) whose ``opt`` link points at
    that very version; ``None`` otherwise (an older version still in the Cellar keeps
    its own path)."""
    real = Path(os.path.realpath(prefix))
    keg = real.parent
    if real.name != "libexec" or keg.parent.parent.name != "Cellar":
        return None
    if not (keg / "INSTALL_RECEIPT.json").is_file():  # written by Homebrew in every keg
        return None
    opt = keg.parent.parent.parent / "opt" / keg.parent.name
    if os.path.realpath(opt) != str(keg):
        return None
    return opt / "libexec"


def find(prefix: Path) -> Homebrew | None:
    """The Homebrew install ``prefix`` belongs to: the keg's environment, or the
    dedicated interpreter's (``<root>/var/<name>``, what the agents run). ``None``
    for anything else."""
    real = Path(os.path.realpath(prefix))
    if real.parent.name == "var":
        root, name = real.parent.parent, real.name
        stable = root / "opt" / name / "libexec"
        if keg_libexec(stable) != stable:  # a keg of this very prefix
            return None
        return Homebrew(stable, real)
    libexec = keg_libexec(real)
    if libexec is None:
        return None
    root = libexec.parent.parent.parent
    return Homebrew(libexec, root / "var" / libexec.parent.name)


def opt_path(path: Path) -> Path:
    """``<root>/Cellar/<name>/<version>/rest`` as ``<root>/opt/<name>/rest``; any other
    path as it is."""
    parts = path.parts
    if "Cellar" not in parts:
        return path
    at = parts.index("Cellar")
    if len(parts) < at + 3:
        return path
    return Path(*parts[:at], "opt", parts[at + 1], *parts[at + 3 :])


def dylibs(data: bytes) -> list[tuple[int, int, str]]:
    """The libraries a thin 64-bit Mach-O file loads: (start of the name, end of its
    load command, name). Raises ``HomebrewError`` for anything else, and for load
    commands that do not fit in the bytes given or in the size the header declares."""
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != _MH_MAGIC_64:
        raise HomebrewError("not a 64-bit Mach-O executable")
    ncmds, sizeofcmds = struct.unpack_from("<2I", data, 16)
    limit = 32 + sizeofcmds
    if limit > len(data) or ncmds > sizeofcmds // 8:
        raise HomebrewError("a load command runs past the end of the file")
    found = []
    offset = 32
    for _ in range(ncmds):
        if offset + 8 > limit:
            raise HomebrewError("a load command runs past the end of the file")
        cmd, size = struct.unpack_from("<2I", data, offset)
        if size < 8 or offset + size > limit:
            raise HomebrewError("a load command runs past the end of the file")
        if cmd in _DYLIB_COMMANDS:
            # dylib_command: cmd, cmdsize, name offset, timestamp, two versions
            at = struct.unpack_from("<I", data, offset + 8)[0] if size >= 24 else 0
            if not 24 <= at < size:
                raise HomebrewError("a library's name is outside its load command")
            start, end = offset + at, offset + size
            stop = data.find(b"\0", start, end)
            name = data[start : end if stop < 0 else stop].decode("utf-8", "replace")
            found.append((start, end, name))
        offset += size
    return found


def relink(data: bytes, old: str, new: str) -> bytes:
    """``data`` loading ``new`` where it loaded ``old``. Raises ``HomebrewError`` when it
    does not load ``old`` or ``new`` does not fit in its load command."""
    out = bytearray(data)
    changed = False
    encoded = new.encode()
    for start, end, name in dylibs(data):
        if name != old:
            continue
        if len(encoded) + 1 > end - start:
            raise HomebrewError(f"{new} does not fit where {old} was")
        out[start:end] = encoded.ljust(end - start, b"\0")
        changed = True
    if not changed:
        raise HomebrewError(f"the interpreter does not load {old}")
    return bytes(out)


def _python_version() -> str:
    """The version of the Python flib runs on (``3.15.2``): the formula version the
    framework must belong to."""
    return platform.python_version()


def _framework() -> Path:
    """This Python's framework folder (``…/Python.framework/Versions/3.x``), real path,
    checked to be in the keg of the installed ``python@3.x`` of this very version: the
    ``opt`` link points at it, Homebrew's receipt is in it, and its folder is named
    after the version (``3.15.2``, or ``3.15.2_1`` for a rebuild). Raises
    ``HomebrewError`` otherwise (the ``opt`` link moved to some other folder)."""
    real = Path(os.path.realpath(sys.base_prefix))
    version = _python_version()
    formula = "python@" + ".".join(version.split(".")[:2])
    parts = real.parts
    at = parts.index("Cellar") if "Cellar" in parts else -1
    keg = Path(*parts[: at + 3]) if at >= 0 and len(parts) > at + 2 else None
    if (
        keg is None
        or parts[at + 1] != formula
        or not re.fullmatch(re.escape(version) + r"(_\d+)?", keg.name)
        or not (keg / "INSTALL_RECEIPT.json").is_file()
        or os.path.realpath(Path(*parts[:at], "opt", formula)) != str(keg)
    ):
        raise HomebrewError(f"{real} is not the framework of the installed {formula} {version}")
    return real


def _site(root: Path) -> Path:
    return root / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "site-packages"


def interpreter(brew: Homebrew, name: str) -> Path:
    return brew.env / "bin" / name


def expected(brew: Homebrew) -> tuple[str, str, str]:
    """What a current dedicated interpreter has: the framework it loads, its
    ``pyvenv.cfg`` and its ``.pth`` file."""
    framework = opt_path(_framework())
    config = (
        f"home = {framework / 'bin'}\n"
        "include-system-site-packages = false\n"
        f"version = {sys.version_info[0]}.{sys.version_info[1]}\n"
    )
    return str(framework / "Python"), config, f"{_site(brew.libexec)}\n"


def missing_libraries(path: Path) -> list[str]:
    """The libraries outside macOS that the Mach-O file at ``path`` loads and that are
    not there (``python@3.x`` uninstalled, its ``opt`` link gone): it cannot start.
    Empty when it is not a Mach-O file this module reads."""
    try:
        names = [name for _, _, name in dylibs(path.read_bytes())]
    except (OSError, HomebrewError):
        return []
    return [
        name
        for name in names
        if name.startswith("/") and not name.startswith(_MACOS) and not Path(name).exists()
    ]


def _safe_dir(path: Path) -> Path:
    """``path`` as a folder of this user's that others cannot write, made if needed;
    never through a link. Raises ``HomebrewError``."""
    try:
        path.mkdir(mode=0o755, exist_ok=True)
        info = path.lstat()
    except OSError as exc:
        raise HomebrewError(f"cannot use {path}: {exc.strerror or exc}") from exc
    if not stat.S_ISDIR(info.st_mode):
        raise HomebrewError(f"{path} is not a folder")
    if info.st_uid != os.getuid():
        raise HomebrewError(f"{path} belongs to another user")
    if info.st_mode & 0o022:
        raise HomebrewError(f"{path} can be written by other users")
    return path


def _folders(brew: Homebrew) -> tuple[Path, Path]:
    """The environment's ``bin`` and ``site-packages``, checked (``_safe_dir``) and made
    one level at a time from ``env`` (Homebrew's ``var``, its parent, is Homebrew's)."""
    try:
        brew.env.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HomebrewError(f"cannot use {brew.env.parent}: {exc.strerror or exc}") from exc
    _safe_dir(brew.env)
    bin_dir = _safe_dir(brew.env / "bin")
    folder = brew.env
    for part in _site(brew.env).relative_to(brew.env).parts:
        folder = _safe_dir(folder / part)
    return bin_dir, folder


def _write(path: Path, data: bytes, mode: int = 0o644) -> None:
    """Write ``data`` to a new file beside ``path`` (``mkstemp``: never through a
    planted link) and move it into place."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        Path(tmp).chmod(mode)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _codesign(*args: str) -> subprocess.CompletedProcess[str]:
    try:
        # Fixed binary; the arguments are flib's own file and constants.
        return subprocess.run(  # noqa: S603
            [CODESIGN, *args], capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HomebrewError(f"cannot run {CODESIGN}: {exc}") from exc


def _build(brew: Homebrew, name: str, bin_dir: Path) -> Path:
    """A freshly made and signed interpreter in a new temporary file in ``bin_dir``;
    the caller moves or deletes it. Raises ``HomebrewError``."""
    framework = _framework()
    source = framework / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    library, _, _ = expected(brew)
    try:
        data = relink(source.read_bytes(), str(framework / "Python"), library)
    except OSError as exc:
        raise HomebrewError(f"cannot read Homebrew's Python interpreter: {exc}") from exc
    fd, tmp = tempfile.mkstemp(dir=bin_dir, prefix=f".{name}.")
    candidate = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        candidate.chmod(0o755)
        result = _codesign("--force", "--sign", "-", "--identifier", IDENTIFIER, tmp)
        if result.returncode != 0:
            raise HomebrewError(
                f"codesign could not sign flib's interpreter: {result.stderr.strip()}"
            )
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return candidate


def is_current(brew: Homebrew, name: str) -> bool:
    """The dedicated interpreter is byte for byte what ``prepare`` would make now (it is
    deterministic: same Python, same bytes and signature), and its environment points
    at this keg. A changed byte, another Python or a damaged signature is not current."""
    target = interpreter(brew, name)
    try:
        _, config, pth = expected(brew)
        if target.is_symlink() or not target.is_file() or not os.access(target, os.X_OK):
            return False
        if (brew.env / "pyvenv.cfg").read_text(encoding="utf-8") != config:
            return False
        if (_site(brew.env) / PTH_NAME).read_text(encoding="utf-8") != pth:
            return False
        if _extras(_site(brew.env)):
            return False  # another .pth or a sitecustomize: run at every start
        bin_dir, _ = _folders(brew)
        candidate = _build(brew, name, bin_dir)
        try:
            return candidate.read_bytes() == target.read_bytes()
        finally:
            candidate.unlink(missing_ok=True)
    except (OSError, HomebrewError):
        return False


def prepare(brew: Homebrew, name: str) -> Path:
    """Make the dedicated interpreter and its environment unless they are current;
    returns its path. Raises ``HomebrewError``."""
    target = interpreter(brew, name)
    if is_current(brew, name):
        return target
    _, config, pth = expected(brew)
    bin_dir, site = _folders(brew)
    refused = [e for e in exposure(brew, name) if e.anyone]
    if refused:
        raise HomebrewError(f"{refused[0].path} can be changed by every account on this Mac")
    for extra in _extras(site):
        _remove(extra)
    candidate = _build(brew, name, bin_dir)
    try:
        verified = _codesign("--verify", "--strict", str(candidate))
        shown = _codesign("--display", "--verbose=1", str(candidate))
        if verified.returncode != 0 or f"Identifier={IDENTIFIER}" not in shown.stderr:
            raise HomebrewError("the signed interpreter does not verify as flib's")
        _write(brew.env / "pyvenv.cfg", config.encode())
        _write(site / PTH_NAME, pth.encode())
        candidate.replace(target)
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return target


def _extras(site: Path) -> list[Path]:
    """Whatever is in the environment's ``site-packages`` besides ``flib.pth``: Python
    runs every ``.pth`` file there and imports a ``sitecustomize`` at each start, even
    with ``-I``."""
    try:
        return sorted(entry for entry in site.iterdir() if entry.name != PTH_NAME)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise HomebrewError(f"cannot read {site}: {exc.strerror or exc}") from exc


def _remove(path: Path) -> None:
    """Delete ``path``, a folder with what is in it, never through a link."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as exc:
        raise HomebrewError(f"cannot remove {path}: {exc.strerror or exc}") from exc


@dataclass(frozen=True, slots=True)
class Exposure:
    """A folder or file on the dedicated interpreter's load path that an account other
    than this one (and root) can change."""

    path: Path
    anyone: bool = False
    """Every account can write it (no sticky bit): ``prepare`` refuses."""
    group: str | None = None
    """The group, with other members, that can write it."""
    owner: bool = False
    """Another account owns it."""


def _other_members(gid: int) -> list[str]:
    """The accounts in group ``gid``, as members or by their primary group, other than
    this one and root. An unknown group counts as having others."""
    try:
        group = grp.getgrgid(gid)
    except KeyError:
        return ["?"]
    names = set(group.gr_mem)
    with contextlib.suppress(OSError):
        names |= {entry.pw_name for entry in pwd.getpwall() if entry.pw_gid == gid}
    try:
        me = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        me = ""
    return sorted(names - {me, "root"})


def _group_name(gid: int) -> str:
    try:
        return grp.getgrgid(gid).gr_name
    except KeyError:
        return str(gid)


def _lookups(path: Path, limit: int = 40, *, partial: bool = False) -> list[Path]:
    """Every folder a name of ``path`` is looked up in on the way to what it names,
    following links as the system does: whoever can write one of them can make
    ``path`` name something else. Too many links (a loop) raise ``HomebrewError``,
    or, with ``partial``, end the list with the folders gone through so far: those
    the links of the loop are in."""
    folders: list[Path] = []
    current = Path("/")
    pending = list(path.parts[1:])
    hops = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent
            continue
        folders.append(current)
        nxt = current / part
        if nxt.is_symlink():
            hops += 1
            if hops > limit:
                if partial:
                    return list(dict.fromkeys(folders))
                raise HomebrewError(f"too many links on the way to {path}")
            target = nxt.readlink()
            if target.is_absolute():
                current = Path("/")
                pending = list(target.parts[1:]) + pending
            else:
                pending = list(target.parts) + pending
            continue
        current = nxt
    folders.append(current)
    return list(dict.fromkeys(folders))


def _walk(top: Path) -> list[Path]:
    """``top`` and every folder under it (links not followed), at most
    ``_WALK_DEPTH`` levels down and ``_WALK_LIMIT`` folders: no folder can make the
    check slow."""
    found = [top]
    depth = len(top.parts)
    for root, dirs, _ in os.walk(top):
        if len(Path(root).parts) - depth >= _WALK_DEPTH:
            dirs.clear()
            continue
        dirs[:] = [name for name in dirs if not (Path(root) / name).is_symlink()]
        found += [Path(root) / name for name in dirs]
        if len(found) >= _WALK_LIMIT:
            return found[:_WALK_LIMIT]
    return found


def _reach(path: Path) -> list[Path]:
    """``_lookups`` of a path that may be absent, without what does not exist: an
    absent folder is skipped, and whoever can write the folder it would be made in
    is still on the list. A loop of links (Python would just go on without the
    path) keeps the folders its links are in, and the rest of the check runs."""
    try:
        found = _lookups(path, partial=True)
    except OSError:
        return []
    return [folder for folder in found if os.path.lexists(folder)]


def _regular(path: Path, most: int) -> bytes | None:
    """The first ``most`` bytes of the regular file at ``path`` (followed through
    links), or ``None``: anything but a regular file (a named pipe would block the
    read, a device would never end) and anything larger than ``_READ_LIMIT``."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)  # a pipe swapped in: no wait
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _READ_LIMIT:
            return None
        chunks: list[bytes] = []
        left = min(most, info.st_size)
        while left > 0:
            chunk = os.read(fd, left)
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def _loads(path: Path) -> list[str]:
    """The libraries the Mach-O file at ``path`` loads, from its header and load
    commands only (never the whole file). Empty when it is not a file this module
    reads, or its load commands do not hold together: that file is left out."""
    data = _regular(path, 1 << 16)  # the load commands of a library fit, as a rule
    if data is None or len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != _MH_MAGIC_64:
        return []
    size = 32 + min(struct.unpack_from("<I", data, 20)[0], _COMMANDS_LIMIT)
    if size > len(data):
        data = _regular(path, size) or b""
    try:
        return [name for _, _, name in dylibs(data)]
    except HomebrewError:
        return []


def _libraries(roots: list[Path]) -> list[Path]:
    """The libraries outside macOS that the files in ``roots`` load, and those they
    load in turn, by the names they are loaded by (a name through ``opt`` is a link
    another administrator can move), at most ``_LIBRARY_LIMIT``. Read from their
    load commands, never run."""
    found: dict[str, None] = {}
    pending = [name for path in roots for name in _loads(path)]
    while pending and len(found) < _LIBRARY_LIMIT:
        name = pending.pop(0)
        if not name.startswith("/") or name.startswith(_MACOS) or name in found:
            continue  # @rpath and the like: nothing flib-python loads is named so
        found[name] = None
        pending += _loads(Path(name))
    return [Path(name) for name in found]


def _openssl(libraries: list[Path]) -> dict[str, Path]:
    """The folders compiled into OpenSSL's ``libcrypto`` among ``libraries``:
    ``OPENSSLDIR``, where it reads ``openssl.cnf`` (which can name a provider library
    to load) and finds the certificates; ``MODULESDIR``, where its providers are;
    and, in OpenSSL 3, ``ENGINESDIR`` (``N/A`` when built without engines)."""
    found: dict[str, Path] = {}
    read: set[str] = set()
    for library in libraries:
        real = os.path.realpath(library)
        if not library.name.startswith("libcrypto") or real in read:
            continue  # one file by several names (opt and Cellar) is read once
        read.add(real)
        data = _regular(library, _READ_LIMIT)
        if data is not None:
            _compiled_in(data, found)
        if "OPENSSLDIR" in found:
            break
    return found


def _compiled_in(data: bytes, found: dict[str, Path]) -> None:
    """Add to ``found`` the ``OPENSSLDIR: "<path>"`` records in ``data``."""
    for key in _OPENSSL_DIRS:
        marker = f'{key}: "'.encode()
        start = data.find(marker)  # a plain search: a pattern is many times slower here
        if start < 0 or key in found:
            continue
        start += len(marker)
        stop = data.find(b'"', start, start + 1024)
        value = data[start:stop].decode("utf-8", "replace") if stop > start else ""
        if value.startswith("/") and "\0" not in value:
            found[key] = Path(value)


def _inside(path: Path, root: Path) -> bool:
    """``path``, followed through its links, is in ``root``."""
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(root))


def load_path(brew: Homebrew, name: str) -> list[Path]:
    """What the dedicated interpreter's process loads its code through: the folders on
    the way to its own files, to the framework library and standard library it loads
    by the ``opt`` path of ``python@3.x``, and to the keg's packages ``flib.pth``
    names; every folder below the standard library and those packages; and the files
    themselves. Folders only, below them: a file is replaced by writing its folder.

    And what Homebrew's Python reads from the rest of the prefix:

    - the libraries outside macOS that the framework and its extension modules
      (``lib-dynload``) load, and those they load, by the names they are loaded by
      (most through ``opt``): read from their load commands;
    - OpenSSL's ``OPENSSLDIR`` (``<root>/etc/openssl@N``): ``openssl.cnf``, read
      whenever a TLS context is made, can name a provider library to load, and the
      folder holds the link to the certificates; and its providers' (and
      engines') folders. Walked only when inside the prefix;
    - ``opt/python-tk@3.x/libexec`` and ``opt/python-gdbm@3.x/libexec``, which
      Homebrew's ``sitecustomize`` (in the standard library, imported even with
      ``-I``) adds to ``sys.path`` when they exist. When they do not, ``opt``, where
      they would be made, is already on the path;
    - ``<root>/lib`` and ``<root>/Frameworks``: Homebrew's ``ctypes.macholib.dyld``
      searches them first for a library asked for by name. flib loads its libraries
      by their full paths (``libc``), but a package it uses may ask by name."""
    library, _, _ = expected(brew)
    framework = Path(library).parent
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    stdlib = framework / "lib" / f"python{version}"
    site = _site(brew.libexec)
    parts = _framework().parts
    root = Path(*parts[: parts.index("Cellar")])  # the prefix Homebrew's Python is in
    files = [
        interpreter(brew, name),
        brew.env / "pyvenv.cfg",
        _site(brew.env) / PTH_NAME,
        Path(library),
    ]
    paths: list[Path] = []
    for item in [*files, stdlib, site]:
        paths += _lookups(item)
    others: list[Path] = []  # folders that may be absent: walked when present
    modules = sorted(Path(os.path.realpath(stdlib / "lib-dynload")).glob("*.so"))
    libraries = _libraries([Path(library), *modules])
    for item in libraries:
        paths += _reach(item)
    openssl = _openssl(libraries)
    if "OPENSSLDIR" in openssl:
        config = openssl["OPENSSLDIR"]
        for item in (config / "openssl.cnf", config / "cert.pem"):
            paths += _reach(item)
    others += openssl.values()
    for split in _SPLIT_MODULES:
        others.append(root / "opt" / f"python-{split}@{version}" / "libexec")
    for item in (root / "lib", root / "Frameworks"):
        paths += _reach(item)
    for top in others:
        paths += _reach(top)
    # Walked only inside the prefix: a folder compiled in elsewhere ("/") is
    # checked by its own lookup above, never walked.
    for top in (stdlib, site, *[top for top in others if _inside(top, root)]):
        real = Path(os.path.realpath(top))
        if real.is_dir():
            paths += _walk(real)
    return list(dict.fromkeys(paths))


def exposure(brew: Homebrew, name: str) -> list[Exposure]:
    """The parts of ``load_path`` an account other than this one and root can change.
    Homebrew makes its own top folders (``var``, ``opt``, ``Cellar`` and more)
    writable by the ``admin`` group: on a Mac with one administrator that is no one
    else; with two, the other can swap what the interpreter given Full Disk Access
    loads. Missing paths are left out (``is_current`` sees those)."""
    me = os.getuid()
    found: list[Exposure] = []
    members: dict[int, list[str]] = {}
    try:
        paths = load_path(brew, name)
    except (OSError, HomebrewError):
        return []
    for path in paths:
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(info.st_mode):
            continue
        sticky = stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX
        anyone = bool(info.st_mode & 0o002) and not sticky
        group = None
        if info.st_mode & 0o020:
            if info.st_gid not in members:
                members[info.st_gid] = _other_members(info.st_gid)
            if members[info.st_gid]:
                group = _group_name(info.st_gid)
        owner = info.st_uid not in (me, 0)
        if anyone or group or owner:
            found.append(Exposure(path, anyone=anyone, group=group, owner=owner))
    return found
