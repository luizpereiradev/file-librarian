"""The C library is loaded by its full path, never by a name dyld would search for.

``ctypes.util.find_library("c")`` answers ``libc.dylib``, a relative name dyld
tries in the current folder first, so a ``libc.dylib`` in the folder flib was
started from would be loaded instead of the system's.
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

from file_librarian import libc
from tests._helpers import REPO_ROOT

SOURCES = (REPO_ROOT / "src" / "file_librarian", REPO_ROOT / "scripts", REPO_ROOT / "tests")
LOADERS = frozenset({"CDLL", "PyDLL", "LoadLibrary", "dlopen"})
"""Calls that load a library: their argument must be a full path."""


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _offences(source: str, where: str) -> list[str]:
    tree = ast.parse(source, filename=where)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names]
            module = node.module if isinstance(node, ast.ImportFrom) else None
            if (
                "ctypes.util" in names
                or module == "ctypes.util"
                or (module == "ctypes" and "util" in names)
            ):
                found.append(f"{where}:{node.lineno} imports ctypes.util")
        elif isinstance(node, ast.Attribute) and node.attr in {"find_library", "cdll", "pydll"}:
            found.append(f"{where}:{node.lineno} uses {node.attr}")
        elif isinstance(node, ast.Call) and _call_name(node) in LOADERS:
            arg = node.args[0] if node.args else None
            absolute = (
                isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and arg.value.startswith("/")
            )
            # The one loader of the C library passes its own constant, checked below.
            own = where.endswith("/libc.py") and isinstance(arg, ast.Name) and arg.id == "PATH"
            if not (absolute or own):
                found.append(f"{where}:{node.lineno} loads a library not named by a full path")
    return found


def test_no_library_is_loaded_by_a_bare_name() -> None:
    offenders = [
        offence
        for folder in SOURCES
        for path in sorted(folder.rglob("*.py"))
        for offence in _offences(path.read_text(encoding="utf-8"), str(path.relative_to(REPO_ROOT)))
    ]
    assert offenders == [], (
        "Load libraries by their full path (the C library through file_librarian.libc): "
        "a bare name such as find_library's 'libc.dylib' is looked for in the current "
        "folder first. Found: " + ", ".join(offenders)
    )


def test_the_scan_catches_the_old_way() -> None:
    found = _offences(
        "import ctypes, ctypes.util\n"
        "a = ctypes.CDLL(ctypes.util.find_library('c'))\n"
        "b = ctypes.CDLL('libc.dylib')\n"
        "c = ctypes.cdll.LoadLibrary('/usr/lib/libc.dylib')\n"
        "d = ctypes.CDLL('/usr/lib/libc.dylib')\n"
        "e = ctypes.CDLL(PATH)\n",
        "src/file_librarian/sample.py",
    )
    lines = sorted(int(f.split(":")[1].split()[0]) for f in found)
    # import, find_library and CDLL of its answer, a bare name, cdll, PATH outside libc.py
    assert lines == [1, 2, 2, 3, 4, 6]


def test_the_path_is_the_system_library() -> None:
    assert libc.PATH == "/usr/lib/libc.dylib"
    handle = libc.load()
    assert handle._name == libc.PATH


def test_each_caller_gets_its_own_handle_so_prototypes_never_clash() -> None:
    one, two = libc.load(), libc.load()
    assert one is not two
    one.getpid.restype = None
    assert two.getpid.restype is not None


_DECOY = "int flib_decoy_marker(void) { return 4242; }\n"

_PROBE = """
import ctypes, os
from file_librarian import finder_tags, fsops, libc, protection
from file_librarian.extractors import origin
for module in (fsops, protection, finder_tags, origin):
    handle = module._libc()
    assert handle._name == libc.PATH, (module.__name__, handle._name)
    assert not hasattr(handle, "flib_decoy_marker"), module.__name__
    assert handle.getpid() == os.getpid(), module.__name__
print("system libc")
"""


def _plant_decoy(folder: Path) -> None:
    """A ``libc.dylib`` in ``folder``: a real one with a marker symbol when a compiler
    works, otherwise a file of that name that is no library at all."""
    decoy = folder / "libc.dylib"
    cc = shutil.which("cc")
    if cc is not None:
        source = folder / "decoy.c"
        source.write_text(_DECOY, encoding="utf-8")
        built = subprocess.run(  # noqa: S603 - fixed compiler and arguments
            [cc, "-dynamiclib", "-o", str(decoy), str(source)],
            capture_output=True,
            timeout=60,
            check=False,
        )
        source.unlink()
        if built.returncode == 0:
            return
    decoy.write_bytes(b"not a library\n")


def test_a_libc_dylib_in_the_working_folder_is_never_loaded(tmp_path: Path) -> None:
    _plant_decoy(tmp_path)
    done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-I", "-c", _PROBE],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "system libc"
