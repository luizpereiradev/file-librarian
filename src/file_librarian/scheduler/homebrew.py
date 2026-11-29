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

import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

CODESIGN = "/usr/bin/codesign"
IDENTIFIER = "io.github.luizpereiradev.file-librarian.python"
"""The code signing identifier of the dedicated interpreter, whatever its file is called."""
PTH_NAME = "flib.pth"

_MH_MAGIC_64 = 0xFEEDFACF
# LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LOAD_UPWARD_DYLIB
_DYLIB_COMMANDS = {0xC, 0x80000018, 0x8000001F, 0x80000023}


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
    load command, name). Raises ``HomebrewError`` for anything else."""
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != _MH_MAGIC_64:
        raise HomebrewError("not a 64-bit Mach-O executable")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    found = []
    offset = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<2I", data, offset)
        if size < 8 or offset + size > len(data):
            raise HomebrewError("a load command runs past the end of the file")
        if cmd in _DYLIB_COMMANDS:
            start = offset + struct.unpack_from("<I", data, offset + 8)[0]
            end = offset + size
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


def _framework() -> Path:
    """This Python's framework folder (``…/Python.framework/Versions/3.x``), real path."""
    return Path(os.path.realpath(sys.base_prefix))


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


def is_current(brew: Homebrew, name: str) -> bool:
    """The dedicated interpreter is there, loads this Python's framework by its stable
    path and nothing from the Cellar, and its environment points at this keg."""
    library, config, pth = expected(brew)
    target = interpreter(brew, name)
    try:
        if not target.is_file() or target.is_symlink() or not os.access(target, os.X_OK):
            return False
        names = [found for _, _, found in dylibs(target.read_bytes())]
        return (
            library in names
            and not any("/Cellar/" in found for found in names)
            and (brew.env / "pyvenv.cfg").read_text(encoding="utf-8") == config
            and (_site(brew.env) / PTH_NAME).read_text(encoding="utf-8") == pth
        )
    except (OSError, HomebrewError):
        return False


def _write(path: Path, data: bytes, mode: int = 0o644) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.chmod(mode)
    tmp.replace(path)


def prepare(brew: Homebrew, name: str) -> Path:
    """Make the dedicated interpreter and its environment unless they are current;
    returns its path. Raises ``HomebrewError``."""
    target = interpreter(brew, name)
    if is_current(brew, name):
        return target
    framework = _framework()
    source = framework / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    library, config, pth = expected(brew)
    try:
        data = relink(source.read_bytes(), str(framework / "Python"), library)
    except OSError as exc:
        raise HomebrewError(f"cannot read Homebrew's Python interpreter: {exc}") from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    site = _site(brew.env)
    site.mkdir(parents=True, exist_ok=True)
    signed = target.with_name(f".{name}.signing")
    _write(signed, data, 0o755)
    try:
        # Fixed binary; the argument is flib's own file.
        result = subprocess.run(  # noqa: S603
            [CODESIGN, "--force", "--sign", "-", "--identifier", IDENTIFIER, str(signed)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        signed.unlink(missing_ok=True)
        raise HomebrewError(f"cannot run {CODESIGN}: {exc}") from exc
    if result.returncode != 0:
        signed.unlink(missing_ok=True)
        raise HomebrewError(f"codesign could not sign flib's interpreter: {result.stderr.strip()}")
    _write(brew.env / "pyvenv.cfg", config.encode())
    _write(site / PTH_NAME, pth.encode())
    signed.replace(target)
    return target
