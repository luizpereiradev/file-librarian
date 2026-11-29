"""What else can change what the Homebrew install's interpreter loads (audit 2): the
folders on its load path, the framework the ``opt`` link resolves to, files added to
its environment, and agents written before ``-I``.

Reuses the fake Homebrew prefix of ``test_homebrew`` (fake codesign, fake Mach-O).
Nothing real is signed, loaded or run.
"""

from __future__ import annotations

import plistlib
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import doctor, scheduler, status
from file_librarian.cli import app
from file_librarian.scheduler import homebrew
from tests.unit.test_homebrew import PY, SITE, Layout, link, make_layout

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
