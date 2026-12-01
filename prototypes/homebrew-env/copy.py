"""Copy Homebrew's python@3.x framework into a new folder and make it run from there.

Run with any Python 3.11+, isolated and without writing bytecode (with Homebrew's
own Python, `-B` keeps it from writing `__pycache__` into its keg):

    python3 -I -B copy.py FRAMEWORK DEST [--prefix PREFIX] [--bottles DIR]

FRAMEWORK is a framework version folder, either an installed keg's
(``/opt/homebrew/opt/python@3.15/Frameworks/Python.framework/Versions/3.15``)
or the same folder inside an extracted bottle. It is only read. With
``--bottles DIR``, every library of another formula is taken from the bottles
extracted in DIR (``DIR/<formula>/<version>/…``) instead of the installed kegs;
without it, from ``PREFIX`` (default ``/opt/homebrew``), only read. DEST must not
exist: it is made, filled and left for the caller (``measure.sh`` deletes it).
Nothing outside DEST is written; ``codesign`` signs only files inside DEST.

What it does, and prints:

1. copies the ``Python`` library, ``Resources`` (with ``Python.app``) and
   ``lib/python3.x`` without the ``test`` package, without the
   ``site-packages`` link Homebrew puts there (it points into the prefix) and
   without any ``__pycache__`` (bytecode is code too; a bottle has none, and a
   keg's is whatever its Python wrote while running as the person);
2. finds every library the copied Mach-O files load from outside macOS
   (``/usr/lib`` and ``/System`` are macOS's own), follows them through the
   libraries they load in turn, and copies each into ``DEST/lib``;
3. rewrites each of those load commands, in place (no ``install_name_tool``,
   so no developer tools), to an ``@loader_path`` name inside DEST, which is
   shorter than a Homebrew path or placeholder, and signs every changed file
   again, ad hoc, with ``/usr/bin/codesign``;
4. replaces Homebrew's ``sitecustomize.py`` (at every start it may add folders
   under the prefix to ``sys.path``) with one that points OpenSSL at a
   configuration, providers folder and certificates inside DEST, instead of
   the prefix's group-writable ``etc``;
5. makes an environment beside it, the way flib makes its own today:
   ``env/bin/flib-python`` (a copy of ``Python.app``'s interpreter, loading
   the copied library), ``env/pyvenv.cfg`` with ``home`` inside DEST, and an
   empty ``site-packages``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
from pathlib import Path

MH_MAGIC_64 = 0xFEEDFACF
DYLIB_COMMANDS = {0xC, 0x80000018, 0x8000001F, 0x80000023}
LC_RPATH = 0x8000001C
SYSTEM = ("/usr/lib/", "/System/")
IDENTIFIER = "io.example.flib-python-copy"

SITECUSTOMIZE = """\
# The copied framework reads nothing from Homebrew's prefix: OpenSSL's
# configuration, providers and certificates are the copy's own.
import os

_here = os.path.abspath(__file__)
for _ in range(4):  # DEST/framework/lib/python3.x/sitecustomize.py -> DEST
    _here = os.path.dirname(_here)
os.environ["OPENSSL_CONF"] = os.path.join(_here, "etc", "openssl.cnf")
os.environ["OPENSSL_MODULES"] = os.path.join(_here, "lib", "ossl-modules")
os.environ["SSL_CERT_FILE"] = os.path.join(_here, "etc", "cert.pem")
os.environ["SSL_CERT_DIR"] = os.path.join(_here, "etc", "certs")
"""


def dylibs(data: bytes, commands: set[int] = DYLIB_COMMANDS) -> list[tuple[int, int, str]]:
    """(start of the name, end of its load command, name) for each of ``commands``."""
    if struct.unpack_from("<I", data, 0)[0] != MH_MAGIC_64:
        raise ValueError("not a thin 64-bit Mach-O file")
    ncmds = struct.unpack_from("<I", data, 16)[0]
    found, offset = [], 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<2I", data, offset)
        if cmd in commands:
            start = offset + struct.unpack_from("<I", data, offset + 8)[0]
            end = offset + size
            stop = data.find(b"\0", start, end)
            found.append((start, end, data[start:stop].decode()))
        offset += size
    return found


def is_macho(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            head = fh.read(4)
    except OSError:
        return False
    return len(head) == 4 and struct.unpack("<I", head)[0] == MH_MAGIC_64


def machos(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and is_macho(p))


def rewrite(path: Path, names: dict[str, str], rpath: str | None = None) -> bool:
    """Rewrite load commands in place: each name in ``names``, and, with ``rpath``,
    every run-path search folder (``LC_RPATH``) that does not start with ``@``."""
    data = bytearray(path.read_bytes())
    done = False
    found = [(s, e, names.get(n)) for s, e, n in dylibs(bytes(data))]
    if rpath is not None:
        rpaths = dylibs(bytes(data), {LC_RPATH})
        found += [(s, e, rpath) for s, e, n in rpaths if not n.startswith("@")]
    for start, end, new in found:
        if new is None:
            continue
        encoded = new.encode()
        if len(encoded) + 1 > end - start:
            raise ValueError(f"{path}: {new} does not fit")
        data[start:end] = encoded.ljust(end - start, b"\0")
        done = True
    if done:
        path.chmod(0o755)
        path.write_bytes(bytes(data))
    return done


def sign(path: Path, identifier: str | None = None) -> None:
    args = ["/usr/bin/codesign", "--force", "--sign", "-"]
    if identifier:
        args += ["--identifier", identifier]
    # A fixed binary; the arguments are constants and a file inside DEST.
    subprocess.run([*args, str(path)], check=True, capture_output=True)  # noqa: S603


def size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


class Source:
    """Where a load name's file is: an installed keg, or an extracted bottle."""

    def __init__(self, prefix: Path, bottles: Path | None) -> None:
        self.prefix = prefix
        self.bottles = bottles

    def split(self, name: str) -> tuple[str, str] | None:
        """(formula, path inside its keg) for a name under the prefix; else None."""
        name = name.replace("@@HOMEBREW_PREFIX@@", str(self.prefix))
        name = name.replace("@@HOMEBREW_CELLAR@@", str(self.prefix / "Cellar"))
        parts = Path(name).parts
        root = len(self.prefix.parts)
        if parts[:root] != self.prefix.parts or len(parts) < root + 3:
            return None
        if parts[root] == "opt":
            return parts[root + 1], str(Path(*parts[root + 2 :]))
        if parts[root] == "Cellar" and len(parts) > root + 3:
            return parts[root + 1], str(Path(*parts[root + 3 :]))
        return None

    def keg(self, formula: str) -> Path:
        if self.bottles is None:
            return Path(os.path.realpath(self.prefix / "opt" / formula))
        versions = [p for p in (self.bottles / formula).iterdir() if p.is_dir()]
        if len(versions) != 1:
            raise SystemExit(f"need exactly one extracted bottle of {formula} in {self.bottles}")
        return versions[0]

    def file(self, name: str) -> Path:
        split = self.split(name)
        if split is None:
            raise SystemExit(f"{name} is neither macOS's nor under {self.prefix}")
        formula, rest = split
        return Path(os.path.realpath(self.keg(formula) / rest))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("framework", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--prefix", type=Path, default=Path("/opt/homebrew"))
    parser.add_argument("--bottles", type=Path)
    args = parser.parse_args()
    real = Path(os.path.realpath(args.framework))
    dest: Path = args.dest
    source = Source(args.prefix, args.bottles)
    version = real.name  # 3.15
    stdlib = f"python{version}"
    if dest.exists():
        raise SystemExit(f"{dest} exists")
    framework, lib, etc = dest / "framework", dest / "lib", dest / "etc"
    for folder in (framework, lib, etc / "certs"):
        folder.mkdir(parents=True)

    # 1. The framework, without the stdlib's tests, the prefix's site-packages, bytecode.
    shutil.copy2(real / "Python", framework / "Python")
    shutil.copytree(real / "Resources", framework / "Resources", symlinks=True)

    def skip(folder: str, names: list[str]) -> list[str]:
        top = Path(folder) == real / "lib" / stdlib
        return [n for n in names if n == "__pycache__" or (top and n in ("test", "site-packages"))]

    shutil.copytree(real / "lib" / stdlib, framework / "lib" / stdlib, symlinks=True, ignore=skip)
    (framework / "lib" / stdlib / "site-packages").mkdir()
    (framework / "lib" / stdlib / "sitecustomize.py").write_text(SITECUSTOMIZE)

    # 2. The closure: every library outside macOS the copy loads, followed through.
    own = framework / "Python"
    targets: dict[Path, Path] = {}  # real file of a keg or bottle -> its copy in DEST/lib
    names: dict[str, Path] = {}  # name as loaded -> copy inside DEST
    pending = machos(framework)
    while pending:
        item = pending.pop()
        for _, _, name in dylibs(item.read_bytes()):
            if name.startswith((*SYSTEM, "@loader_path", "@executable_path")) or name in names:
                continue
            split = source.split(name)
            if split and split[0].startswith("python@") and split[1].endswith(f"/{version}/Python"):
                names[name] = own  # the framework's own library, already copied
                continue
            real_file = source.file(name)
            if real_file not in targets:
                target = lib / Path(name).name
                shutil.copy2(real_file, target)
                target.chmod(0o755)
                targets[real_file] = target
                pending.append(target)
            names[name] = targets[real_file]
    # OpenSSL: its providers folder, an empty configuration, the certificates.
    crypto = next((f for f in targets if f.name.startswith("libcrypto.")), None)
    if crypto is not None:
        modules = crypto.parent / "ossl-modules"
        if modules.is_dir():
            shutil.copytree(modules, lib / "ossl-modules")
            pending = machos(lib / "ossl-modules")
            for item in pending:
                for _, _, name in dylibs(item.read_bytes()):
                    if not name.startswith(("@", *SYSTEM)) and name not in names:
                        names[name] = targets[source.file(name)]
        (etc / "openssl.cnf").write_text("# empty: no provider, no engine, nothing loaded\n")
        certs = source.keg("ca-certificates") / "share" / "ca-certificates" / "cacert.pem"
        shutil.copy2(certs, etc / "cert.pem")

    print("## Libraries outside macOS the framework loads, copied into DEST/lib")
    for real_file, target in sorted(targets.items()):
        loaded_as = sorted(n for n, t in names.items() if t == target)
        print(f"{size(target):>10}  {target.name}  from {real_file}")
        for name in loaded_as:
            print(f"{'':>12}loaded as {name}")

    # 3. Relink: each copied Mach-O loads only from inside DEST.
    for item in machos(dest):
        mapping = {
            name: "@loader_path/" + os.path.relpath(names[name], item.parent)
            for _, _, name in dylibs(item.read_bytes())
            if name in names
        }
        # Homebrew adds the prefix's lib folder as a run-path folder of nearly every
        # file; nothing here loads through @rpath, but dlopen("@rpath/...") would.
        if rewrite(item, mapping, rpath="@loader_path"):
            sign(item)

    # 5. The environment flib would run: interpreter, pyvenv.cfg, empty site-packages.
    env = dest / "env"
    (env / "bin").mkdir(parents=True)
    (env / "lib" / stdlib / "site-packages").mkdir(parents=True)
    (framework / "bin").mkdir()
    interp = env / "bin" / "flib-python"
    shutil.copy2(framework / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python", interp)
    relative = "@executable_path/" + os.path.relpath(own, interp.parent)
    for _, _, name in dylibs(interp.read_bytes()):
        if not name.startswith(SYSTEM):
            rewrite(interp, {name: relative}, rpath="@executable_path")
    sign(interp, IDENTIFIER)
    (env / "pyvenv.cfg").write_text(
        f"home = {framework / 'bin'}\ninclude-system-site-packages = false\nversion = {version}\n"
    )

    print()
    print("## Load commands and run-path folders left outside DEST and macOS (must be none)")
    left = [
        (item, name)
        for item in machos(dest)
        for _, _, name in dylibs(item.read_bytes(), DYLIB_COMMANDS | {LC_RPATH})
        if not name.startswith(("@", *SYSTEM))
    ]
    for item, name in left:
        print(f"  {item.relative_to(dest)} -> {name}")
    print(f"  {len(left)} left")
    print()
    print("## Sizes (bytes)")
    for label, path in [
        ("Python library", own),
        ("standard library without test and bytecode", framework / "lib" / stdlib),
        ("  of which lib-dynload", framework / "lib" / stdlib / "lib-dynload"),
        ("Resources (Python.app)", framework / "Resources"),
        ("libraries of other formulae (with OpenSSL's providers)", lib),
        ("OpenSSL configuration and certificates", etc),
        ("whole copy", dest),
    ]:
        print(f"{size(path):>12}  {label}")


if __name__ == "__main__":
    main()
