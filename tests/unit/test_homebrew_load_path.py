"""What else can change what the Homebrew install's interpreter loads: the
folders on its load path, the framework the ``opt`` link resolves to, files added to
its environment, and agents written before ``-I``.

Reuses the fake Homebrew prefix of ``test_homebrew`` (fake codesign, fake Mach-O).
Nothing real is signed, loaded or run.
"""

from __future__ import annotations

import itertools
import os
import plistlib
import shutil
import struct
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import doctor, scheduler, status
from file_librarian.cli import app
from file_librarian.scheduler import homebrew
from tests.unit.test_homebrew import PY, SITE, Layout, link, macho, make_layout

runner = CliRunner()


@pytest.fixture
def brew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Layout:
    return make_layout(tmp_path, monkeypatch)


def _found(layout: Layout) -> list[homebrew.Exposure]:
    found = homebrew.find(layout.keg_libexec)
    assert found is not None
    return homebrew.exposure(found, scheduler.INTERPRETER_NAME)


def _agent(target: Path) -> None:
    """The daily agent, as `flib schedule` writes it, starting ``target``."""
    path = scheduler.plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "Label": scheduler.LABEL,
        "StartCalendarInterval": {"Hour": 9, "Minute": 0},
        "ProgramArguments": [str(target), "-I", "-m", "file_librarian", "run"],
    }
    path.write_bytes(plistlib.dumps(data))


def test_folders_other_administrators_can_change_are_warned_about(
    brew: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Homebrew makes ``var``, ``opt`` and ``Cellar`` writable by group ``admin``. With
    this account the only administrator that is no one else: no warning. With
    another, every place that shows the schedule says so (the interpreter is still
    made: refusing would stop every Mac with two administrators)."""
    for name in ("var", "opt", "Cellar"):
        (brew.root / name).mkdir(exist_ok=True)
        (brew.root / name).chmod(0o775)
    target = scheduler.prepare_interpreter()
    assert scheduler.interpreter_is_current()
    assert scheduler.interpreter_exposure() is None
    assert _found(brew) == []
    monkeypatch.setattr(homebrew, "_other_members", lambda _gid: ["another"])
    found = _found(brew)
    assert {brew.root / "var", brew.root / "opt", brew.root / "Cellar"} <= {e.path for e in found}
    assert all(e.group and not e.anyone for e in found)
    warning = scheduler.interpreter_exposure()
    assert warning is not None and "Full Disk Access" in warning
    assert "another" not in warning  # no account names
    _agent(target)
    shown = runner.invoke(app, ["schedule", "--status"])
    assert "can be changed by the other members of the" in shown.stderr
    assert scheduler.status().exposed == warning
    lines = status._schedule_lines(status.next_run(datetime.now(UTC)))
    assert any("Full Disk Access" in line for line in lines)
    assert doctor._exposed(warning).startswith("YES")
    assert doctor._exposed(None) == "no"


def test_a_folder_owned_by_another_account_is_warned_about(
    brew: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduler.prepare_interpreter()
    real_lstat = Path.lstat
    opt = brew.root / "opt"

    class Info:
        def __init__(self, info: object) -> None:
            self._info = info

        def __getattr__(self, name: str) -> object:
            return 4242 if name == "st_uid" else getattr(self._info, name)

    def lstat(self: Path) -> object:
        info = real_lstat(self)
        return Info(info) if self == opt else info

    monkeypatch.setattr(Path, "lstat", lstat)
    (owned,) = _found(brew)
    assert owned.path == opt and owned.owner
    warning = scheduler.interpreter_exposure()
    assert warning is not None and "another account" in warning


def test_a_folder_every_account_can_write_is_refused(brew: Layout) -> None:
    (brew.root / "opt").chmod(0o777)
    with pytest.raises(scheduler.ScheduleError, match="every account on this Mac"):
        scheduler.prepare_interpreter()
    assert not (brew.env / "bin" / "flib-python").exists()
    (brew.root / "opt").chmod(0o1777)  # sticky: no one can replace another's link
    scheduler.prepare_interpreter()


def test_the_packages_and_the_standard_library_are_on_the_load_path(brew: Layout) -> None:
    package = brew.keg_libexec / "lib" / SITE / "site-packages" / "somepkg"
    package.mkdir(parents=True)
    scheduler.prepare_interpreter()
    package.chmod(0o777)
    assert [e.path for e in _found(brew) if e.anyone] == [package]
    package.chmod(0o755)
    stdlib = brew.framework() / "lib" / SITE / "json"
    stdlib.mkdir()
    stdlib.chmod(0o777)
    assert [e.path for e in _found(brew)] == [stdlib]
    stdlib.chmod(0o755)
    (brew.framework() / "Python").chmod(0o666)  # the library itself
    assert [e.path for e in _found(brew)] == [brew.framework() / "Python"]


def test_an_added_pth_or_sitecustomize_is_not_current_and_removed(brew: Layout) -> None:
    """``-I`` does not stop ``site``: every ``.pth`` and a ``sitecustomize`` in the
    environment's ``site-packages`` would run at each scheduled start."""
    target = scheduler.prepare_interpreter()
    site = brew.env / "lib" / SITE / "site-packages"
    (site / "zz-extra.pth").write_text("import os\n", encoding="utf-8")
    (site / "sitecustomize.py").write_text("print('runs')\n", encoding="utf-8")
    (site / "pkg").mkdir()
    (site / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (site / "planted.pth").symlink_to(site / "zz-extra.pth")
    agent = {"ProgramArguments": [str(target), "-I", "-m", "file_librarian"]}
    assert not scheduler.interpreter_is_current()
    assert scheduler.program_is_current([agent])  # the program is; its interpreter is not
    scheduler.prepare_interpreter()
    assert sorted(p.name for p in site.iterdir()) == ["flib.pth"]
    assert scheduler.interpreter_is_current()


def test_a_framework_the_opt_link_was_moved_to_is_refused(brew: Layout) -> None:
    """``flib-python`` loads the framework through ``opt/python@3.x``. Moved to a copy
    elsewhere in the Cellar (whose ``Python.app``, relinked, gives the same bytes),
    the framework is no longer the installed version's: not current, and nothing is
    built on it."""
    target = scheduler.prepare_interpreter()
    before = target.read_bytes()
    keg = brew.root / "Cellar" / PY
    original = brew.framework("3.15.2")
    planted = brew.framework("3.15.2-other")
    shutil.copytree(keg / "3.15.2", keg / "3.15.2-other", symlinks=True)
    (planted / "Python").write_bytes(b"another library")
    app_binary = planted / "Resources/Python.app/Contents/MacOS/Python"
    old, new = str(original / "Python"), str(planted / "Python")
    data = homebrew.relink(app_binary.read_bytes(), old, new)
    app_binary.write_bytes(data)
    link(brew.root / "opt" / PY, Path("..") / "Cellar" / PY / "3.15.2-other")
    assert target.read_bytes() == before
    assert not scheduler.interpreter_is_current()
    with pytest.raises(scheduler.ScheduleError, match="not the framework of the installed"):
        scheduler.prepare_interpreter()
    link(brew.root / "opt" / PY, Path("..") / "Cellar" / PY / "3.15.2")
    assert scheduler.interpreter_is_current()
    # A keg without Homebrew's receipt is not the installed one either.
    (keg / "3.15.2" / "INSTALL_RECEIPT.json").unlink()
    assert not scheduler.interpreter_is_current()


def test_a_rebuilt_keg_of_the_same_version_is_accepted(brew: Layout) -> None:
    brew.python("3.15.2_1")  # a formula revision of the same version
    shutil.rmtree(brew.root / "Cellar" / PY / "3.15.2")
    scheduler.prepare_interpreter()
    assert scheduler.interpreter_is_current()


def test_an_agent_written_before_isolation_is_not_current(brew: Layout) -> None:
    """Without ``-I`` the agent honours ``PYTHONPATH`` and the like, which
    ``launchctl setenv`` sets for every agent: status and doctor ask for a refresh."""
    target = scheduler.prepare_interpreter()
    legacy = {"ProgramArguments": [str(target), "-m", "file_librarian", "run"]}
    assert not scheduler.program_is_current([legacy])
    assert scheduler.program_runs([legacy])  # it still starts: only a refresh is due


VERSION = SITE.removeprefix("python")


def _keg(layout: Layout, formula: str, version: str, files: dict[str, bytes]) -> Path:
    """A fake keg of ``formula`` reached through ``opt``, with ``files`` under it."""
    keg = layout.root / "Cellar" / formula / version
    for name, data in files.items():
        (keg / name).parent.mkdir(parents=True, exist_ok=True)
        (keg / name).write_bytes(data)
    link(layout.root / "opt" / formula, Path("..") / "Cellar" / formula / version)
    return keg


def _module(layout: Layout, name: str, *libraries: str) -> None:
    """A fake extension module in the framework's ``lib-dynload`` loading ``libraries``."""
    dynload = layout.framework() / "lib" / SITE / "lib-dynload"
    dynload.mkdir(exist_ok=True)
    (dynload / f"{name}.cpython-315-darwin.so").write_bytes(
        macho("/usr/lib/libSystem.B.dylib", *libraries)
    )


def _rest_of_the_prefix(layout: Layout, records: str | None = None) -> dict[str, Path]:
    """What Homebrew's Python reads from outside its own keg, faked: an OpenSSL keg
    whose ``libssl`` loads ``libcrypto`` by its Cellar name, ``libcrypto`` recording
    its compiled-in folders, ``etc/openssl@4`` with its configuration and the link to
    the certificates, a ``sqlite`` keg, and the prefix's ``lib`` and ``Frameworks``."""
    root = layout.root
    cellar_lib = root / "Cellar" / "openssl@4" / "4.1.0" / "lib"
    if records is None:
        records = f'OPENSSLDIR: "{root}/etc/openssl@4"\0MODULESDIR: "{cellar_lib}/ossl-modules"'
    crypto = macho("/usr/lib/libSystem.B.dylib") + f"\0{records}\0".encode()
    _keg(
        layout,
        "openssl@4",
        "4.1.0",
        {
            "lib/libssl.4.dylib": macho(str(cellar_lib / "libcrypto.4.dylib")),
            "lib/libcrypto.4.dylib": crypto,
            "lib/ossl-modules/legacy.dylib": b"provider",
        },
    )
    _keg(layout, "sqlite", "3.54.1", {"lib/libsqlite3.dylib": macho()})
    _module(layout, "_ssl", f"{root}/opt/openssl@4/lib/libssl.4.dylib")
    _module(layout, "_sqlite3", f"{root}/opt/sqlite/lib/libsqlite3.dylib")
    certificates = root / "etc" / "ca-certificates"
    certificates.mkdir(parents=True)
    (certificates / "cert.pem").write_text("certificates", encoding="utf-8")
    config = root / "etc" / "openssl@4"
    (config / "certs").mkdir(parents=True)
    (config / "openssl.cnf").write_text("# configuration\n", encoding="utf-8")
    (config / "cert.pem").symlink_to(certificates / "cert.pem")
    for name in ("lib", "Frameworks"):
        (root / name).mkdir()
    return {
        "openssl keg": cellar_lib,
        "libssl": cellar_lib / "libssl.4.dylib",
        "libcrypto": cellar_lib / "libcrypto.4.dylib",
        "providers": cellar_lib / "ossl-modules",
        "sqlite keg": root / "Cellar" / "sqlite" / "3.54.1" / "lib",
        "etc": root / "etc",
        "openssl dir": config,
        "openssl.cnf": config / "openssl.cnf",
        "openssl certs": config / "certs",
        "certificates": certificates,
        "certificates file": certificates / "cert.pem",
        "lib": root / "lib",
        "Frameworks": root / "Frameworks",
    }


def _load_path(layout: Layout) -> list[Path]:
    found = homebrew.find(layout.keg_libexec)
    assert found is not None
    return homebrew.load_path(found, scheduler.INTERPRETER_NAME)


def test_what_homebrew_python_reads_from_the_rest_of_the_prefix_is_on_the_load_path(
    brew: Layout,
) -> None:
    """The libraries the extension modules load (and those they load), OpenSSL's
    configuration folder, its certificates and providers, and the folders ctypes
    searches first for a library asked for by name."""
    expected = _rest_of_the_prefix(brew)
    tk = _keg(brew, f"python-tk@{VERSION}", "3.15.2", {"libexec/_tkinter.so": b"module"})
    expected["python-tk keg"] = tk / "libexec"
    paths = _load_path(brew)
    missing = {kind: path for kind, path in expected.items() if path not in paths}
    assert missing == {}
    assert brew.root / "opt" in paths  # every opt link is looked up there


def test_the_libraries_are_read_from_the_load_commands(brew: Layout) -> None:
    """Not a list of names: an extension module loading another keg's library puts
    that keg's folder on the path."""
    _rest_of_the_prefix(brew)
    extra = _keg(brew, "libexample", "1.0", {"lib/libexample.1.dylib": macho()})
    assert extra / "lib" not in _load_path(brew)
    _module(brew, "_example", f"{brew.root}/opt/libexample/lib/libexample.1.dylib")
    paths = _load_path(brew)
    assert extra / "lib" in paths and extra / "lib" / "libexample.1.dylib" in paths


def test_what_is_absent_is_skipped(brew: Layout) -> None:
    """No OpenSSL configuration, no ``python-tk``: nothing under those names, but the
    folders they would be made in (``etc``, ``opt``) are on the path."""
    expected = _rest_of_the_prefix(brew)
    shutil.rmtree(expected["openssl dir"])
    paths = _load_path(brew)
    assert not [p for p in paths if p.is_relative_to(expected["openssl dir"])]
    assert expected["etc"] in paths
    assert not [p for p in paths if p.name.startswith("python-tk")]
    assert brew.root / "opt" in paths
    scheduler.prepare_interpreter()  # nothing to refuse
    assert _found(brew) == []


@pytest.mark.parametrize("kind", ["openssl dir", "openssl certs", "providers", "lib", "sqlite keg"])
def test_a_new_path_other_administrators_can_change_is_warned_about(
    brew: Layout, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    path = _rest_of_the_prefix(brew)[kind]
    scheduler.prepare_interpreter()
    path.chmod(0o775)
    assert _found(brew) == []  # this account the only administrator: nothing printed
    monkeypatch.setattr(homebrew, "_other_members", lambda _gid: ["another"])
    (found,) = [e for e in _found(brew) if e.path == path]
    assert found.group and not found.anyone
    warning = scheduler.interpreter_exposure()
    assert warning is not None and str(path) in warning


@pytest.mark.parametrize(
    "kind", ["openssl dir", "openssl.cnf", "certificates", "providers", "Frameworks", "libcrypto"]
)
def test_a_new_path_every_account_can_write_is_refused(brew: Layout, kind: str) -> None:
    path = _rest_of_the_prefix(brew)[kind]
    path.chmod(0o777 if path.is_dir() else 0o666)
    with pytest.raises(scheduler.ScheduleError, match="every account on this Mac") as raised:
        scheduler.prepare_interpreter()
    assert str(path) in str(raised.value)
    assert not (brew.env / "bin" / "flib-python").exists()


def test_a_python_tk_keg_every_account_can_write_is_refused(brew: Layout) -> None:
    """Homebrew's ``sitecustomize`` adds ``opt/python-tk@3.x/libexec`` to ``sys.path``."""
    keg = _keg(brew, f"python-tk@{VERSION}", "3.15.2", {"libexec/tkinter/__init__.py": b""})
    (keg / "libexec" / "tkinter").chmod(0o777)
    with pytest.raises(scheduler.ScheduleError, match="tkinter"):
        scheduler.prepare_interpreter()


_HEADER = 0xFEEDFACF, 0x0100000C, 0, 2


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(struct.pack("<8I", *_HEADER, 5, 0, 0, 0), id="commands-without-room"),
        pytest.param(macho("/opt/x/lib/libx.dylib")[:36], id="cut-inside-a-command"),
        pytest.param(
            struct.pack("<8I", *_HEADER, 1, 8, 0, 0) + struct.pack("<2I", 0xC, 8),
            id="library-command-of-eight-bytes",
        ),
        pytest.param(
            struct.pack("<8I", *_HEADER, 0xFFFFFFFF, 16, 0, 0) + b"\0" * 16,
            id="four-billion-commands",
        ),
    ],
)
def test_load_commands_that_do_not_hold_together_are_an_error_not_a_crash(
    tmp_path: Path, data: bytes
) -> None:
    """The strict reading flib's own interpreter needs raises ``HomebrewError``; the
    scan of the prefix leaves such a file out."""
    with pytest.raises(homebrew.HomebrewError):
        homebrew.dylibs(data)
    path = tmp_path / "odd.so"
    path.write_bytes(data)
    assert homebrew._loads(path) == []


def test_a_truncated_extension_module_is_left_out(brew: Layout) -> None:
    expected = _rest_of_the_prefix(brew)
    dynload = brew.framework() / "lib" / SITE / "lib-dynload"
    (dynload / "_cut.cpython-315-darwin.so").write_bytes(macho("/opt/x/lib/libx.dylib")[:36])
    paths = _load_path(brew)
    assert expected["openssl keg"] in paths and expected["sqlite keg"] in paths
    assert _found(brew) == []


def _in_time(call: Callable[[], object], seconds: float = 10) -> object:
    """``call``'s result, failing (not hanging) when it does not return in time."""
    result: list[object] = []
    worker = threading.Thread(target=lambda: result.append(call()), daemon=True)
    worker.start()
    worker.join(seconds)
    assert not worker.is_alive(), "blocked"
    return result[0]


def test_a_named_pipe_or_a_device_where_a_library_is_named_is_not_read(brew: Layout) -> None:
    expected = _rest_of_the_prefix(brew)
    library = brew.root / "Cellar" / "sqlite" / "3.54.1" / "lib" / "libsqlite3.dylib"
    library.unlink()
    os.mkfifo(library)
    crypto = expected["libcrypto"]
    crypto.unlink()
    crypto.symlink_to("/dev/zero")
    paths = _in_time(lambda: _load_path(brew))
    assert isinstance(paths, list)
    assert expected["sqlite keg"] in paths  # its folder is still on the path
    assert expected["openssl dir"] not in paths  # nothing read from the device


def test_a_library_larger_than_the_limit_is_not_read_in_full(brew: Layout) -> None:
    expected = _rest_of_the_prefix(brew)
    with expected["libcrypto"].open("r+b") as fh:
        fh.truncate(homebrew._READ_LIMIT + 1)  # sparse: nothing written to disk
    assert expected["openssl dir"] not in _load_path(brew)
    assert expected["libcrypto"] in _load_path(brew)


def test_openssl_folders_outside_the_prefix_are_not_walked(brew: Layout, tmp_path: Path) -> None:
    """``OPENSSLDIR: "/"`` would walk the whole disk: a folder outside the prefix is
    looked up, never walked."""
    elsewhere = Path(os.path.realpath(tmp_path)) / "elsewhere"
    (elsewhere / "below").mkdir(parents=True)
    _rest_of_the_prefix(brew, f'OPENSSLDIR: "/"\0MODULESDIR: "{elsewhere}"')
    paths = _in_time(lambda: _load_path(brew))
    assert isinstance(paths, list)
    assert elsewhere in paths and elsewhere / "below" not in paths
    assert Path("/Users") not in paths and Path("/usr") not in paths


def test_openssl_3_engines_folder_is_on_the_path(brew: Layout) -> None:
    engines = brew.root / "Cellar" / "openssl@4" / "4.1.0" / "lib" / "engines-3"
    _rest_of_the_prefix(brew, f'OPENSSLDIR: "{brew.root}/etc/openssl@4"\0ENGINESDIR: "{engines}"')
    (engines / "inner").mkdir(parents=True)
    paths = _load_path(brew)
    assert engines in paths and engines / "inner" in paths


def test_engines_not_built_is_skipped(brew: Layout) -> None:
    _rest_of_the_prefix(brew, f'OPENSSLDIR: "{brew.root}/etc/openssl@4"\0ENGINESDIR: "N/A"')
    paths = _load_path(brew)
    assert Path("N/A") not in paths and brew.root / "etc" / "openssl@4" in paths


def test_a_loop_of_links_on_an_optional_path_does_not_turn_the_check_off(
    brew: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python goes on without a ``python-tk`` folder or certificates it cannot reach:
    the rest is still checked, and the folders the loop's links are in stay listed."""
    expected = _rest_of_the_prefix(brew)
    tk = brew.root / "opt" / f"python-tk@{VERSION}"
    tk.symlink_to(tk.name)  # a link to itself
    shutil.rmtree(expected["certificates"])
    expected["certificates"].symlink_to(expected["certificates"].name)
    scheduler.prepare_interpreter()
    monkeypatch.setattr(homebrew, "_other_members", lambda _gid: ["another"])
    expected["openssl dir"].chmod(0o775)
    paths = _load_path(brew)
    assert brew.root / "opt" in paths and expected["etc"] in paths
    assert expected["openssl dir"] in [e.path for e in _found(brew)]


def test_the_library_scan_is_bounded_and_survives_a_cycle(tmp_path: Path) -> None:
    folder = Path(os.path.realpath(tmp_path))
    names = [folder / f"lib{n}.dylib" for n in range(100)]
    for name, following in itertools.pairwise(names):
        name.write_bytes(macho(str(following)))
    names[-1].write_bytes(macho())
    root = folder / "root.so"
    root.write_bytes(macho(str(names[0])))
    assert len(homebrew._libraries([root])) == homebrew._LIBRARY_LIMIT
    a, b = folder / "liba.dylib", folder / "libb.dylib"
    a.write_bytes(macho(str(b)))
    b.write_bytes(macho(str(a)))
    root.write_bytes(macho(str(a)))
    assert homebrew._libraries([root]) == [a, b]


def test_a_dangling_certificates_link_is_skipped(brew: Layout) -> None:
    expected = _rest_of_the_prefix(brew)
    shutil.rmtree(expected["certificates"])
    paths = _load_path(brew)
    assert expected["openssl dir"] in paths and expected["certificates"] not in paths
    scheduler.prepare_interpreter()
    assert _found(brew) == []


def test_a_python_tk_keg_other_administrators_can_change_is_warned_about(
    brew: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    keg = _keg(brew, f"python-tk@{VERSION}", "3.15.2", {"libexec/tkinter/__init__.py": b""})
    scheduler.prepare_interpreter()
    folder = keg / "libexec" / "tkinter"
    folder.chmod(0o775)
    assert _found(brew) == []
    monkeypatch.setattr(homebrew, "_other_members", lambda _gid: ["another"])
    assert [e.path for e in _found(brew)] == [folder]
    warning = scheduler.interpreter_exposure()
    assert warning is not None and str(folder) in warning


def test_a_homebrew_like_prefix_with_one_administrator_is_quiet(brew: Layout) -> None:
    """Homebrew's top folders writable by its group, everything present, this account
    the group's only member: no warning, no refusal."""
    _rest_of_the_prefix(brew)
    _keg(brew, f"python-tk@{VERSION}", "3.15.2", {"libexec/tkinter/__init__.py": b""})
    _keg(brew, f"python-gdbm@{VERSION}", "3.15.2", {"libexec/_gdbm.so": b"module"})
    for name in ("etc", "lib", "Frameworks", "opt", "Cellar", "var"):
        (brew.root / name).mkdir(exist_ok=True)
        (brew.root / name).chmod(0o775)
    scheduler.prepare_interpreter()
    assert scheduler.interpreter_is_current()
    assert _found(brew) == []
    assert scheduler.interpreter_exposure() is None
