"""flib installed by Homebrew: the keg and ``var`` layouts, the dedicated interpreter
made outside the keg, and what survives ``brew upgrade`` (``scheduler.homebrew``)."""

from __future__ import annotations

import os
import plistlib
import shutil
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import poses, scheduler
from file_librarian.cli import app
from file_librarian.scheduler import homebrew

runner = CliRunner()
PY = "python@3.15"


def macho(*names: str, room: int = 400) -> bytes:
    """A thin arm64 Mach-O header whose load commands load ``names``."""
    size = 24 + room
    commands = b"".join(
        struct.pack("<6I", 0xC, size, 24, 2, 0, 0) + name.encode().ljust(room, b"\0")
        for name in names
    )
    header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, len(names), len(commands), 0, 0)
    return header + commands + b"rest of the program"


@dataclass
class Layout:
    root: Path
    log: Path

    def framework(self, version: str = "3.15.2") -> Path:
        return self.root / "Cellar" / PY / version / "Frameworks/Python.framework/Versions/3.15"

    @property
    def opt_framework(self) -> Path:
        return self.root / "opt" / PY / "Frameworks/Python.framework/Versions/3.15"

    @property
    def keg_libexec(self) -> Path:
        return self.root / "Cellar" / "flib" / "1.0" / "libexec"

    @property
    def env(self) -> Path:
        return self.root / "var" / "flib"

    def python(self, version: str) -> None:
        """Install (or patch-upgrade to) ``version`` of the fake python@3.15."""
        framework = self.framework(version)
        app = framework / "Resources/Python.app/Contents/MacOS"
        app.mkdir(parents=True)
        (framework / "Python").write_bytes(b"framework")
        (framework / "bin").mkdir()
        (app / "Python").write_bytes(macho("/usr/lib/libSystem.B.dylib", str(framework / "Python")))
        link(self.root / "opt" / PY, Path("..") / "Cellar" / PY / version)

    def flib(self, version: str = "1.0") -> Path:
        keg = self.root / "Cellar" / "flib" / version
        (keg / "libexec" / "bin").mkdir(parents=True)
        (keg / "INSTALL_RECEIPT.json").write_text("{}", encoding="utf-8")
        link(self.root / "opt" / "flib", Path("..") / "Cellar" / "flib" / version)
        return keg / "libexec"

    def signed(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


def link(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.symlink_to(target)


@pytest.fixture
def brew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Layout:
    """A Homebrew prefix with python@3.15 and flib, this process running from flib's
    keg, and a fake codesign that logs its arguments."""
    layout = Layout(Path(os.path.realpath(tmp_path)) / "brew", tmp_path / "codesign.log")
    layout.python("3.15.2")
    libexec = layout.flib()
    codesign = tmp_path / "codesign"
    codesign.write_text(f'#!/bin/sh\necho "$@" >> "{layout.log}"\n', encoding="utf-8")
    codesign.chmod(0o755)
    monkeypatch.setattr(homebrew, "CODESIGN", str(codesign))
    monkeypatch.setattr(scheduler, "ENV_ROOT", None)
    monkeypatch.setattr(sys, "prefix", str(libexec))
    monkeypatch.setattr(sys, "base_prefix", str(layout.opt_framework))
    return layout


def test_the_keg_and_var_layouts_are_recognised(brew: Layout) -> None:
    stable = brew.root / "opt" / "flib" / "libexec"
    expected = homebrew.Homebrew(stable, brew.env)
    assert homebrew.find(brew.keg_libexec) == expected
    assert homebrew.find(stable) == expected  # however Python names it
    brew.env.mkdir(parents=True)
    assert homebrew.find(brew.env) == expected  # what the agents run
    assert scheduler.install_method() == "Homebrew" and scheduler.is_installed_tool()
    assert scheduler.environment() == brew.env
    assert scheduler.dedicated_interpreter() == brew.env / "bin" / "flib-python"


def test_what_is_not_a_homebrew_install(brew: Layout, tmp_path: Path) -> None:
    other = Layout(Path(os.path.realpath(tmp_path)) / "other", brew.log)
    older = other.flib("0.9")
    (other.root / "opt" / "flib").unlink()
    assert homebrew.find(older) is None  # no opt link
    link(other.root / "opt" / "flib", brew.keg_libexec.parent)
    assert homebrew.find(older) is None  # the opt link is another version's
    (other.root / "var" / "flib").mkdir(parents=True)
    assert homebrew.find(other.root / "var" / "flib") is None
    (brew.keg_libexec.parent / "INSTALL_RECEIPT.json").unlink()
    assert homebrew.find(brew.keg_libexec) is None  # Homebrew writes it in every keg
    assert homebrew.find(brew.keg_libexec / "bin") is None
    assert homebrew.find(tmp_path / "venv") is None
    tool = tmp_path / "tools" / "file-librarian"
    tool.mkdir(parents=True)
    sys.prefix = str(tool)  # restored by the fixture's monkeypatch
    assert scheduler.install_method() is None and not scheduler.is_installed_tool()
    (tool / "uv-receipt.toml").write_text("", encoding="utf-8")
    assert scheduler.install_method() == "uv tool"
    assert scheduler.environment() == tool


def test_opt_path() -> None:
    cellar = Path("/opt/homebrew/Cellar/python@3.15/3.15.2/Frameworks/Python.framework")
    opt = Path("/opt/homebrew/opt/python@3.15/Frameworks/Python.framework")
    assert homebrew.opt_path(cellar) == opt
    assert homebrew.opt_path(Path("/usr/lib")) == Path("/usr/lib")
    assert homebrew.opt_path(Path("/x/Cellar/python@3.15")) == Path("/x/Cellar/python@3.15")


def test_relink_changes_one_load_command_in_place() -> None:
    old, new = "/b/Cellar/python@3.15/3.15.2/F/Python", "/b/opt/python@3.15/F/Python"
    data = macho("/usr/lib/libSystem.B.dylib", old)
    out = homebrew.relink(data, old, new)
    assert len(out) == len(data) and out.endswith(b"rest of the program")
    assert [name for _, _, name in homebrew.dylibs(out)] == ["/usr/lib/libSystem.B.dylib", new]
    with pytest.raises(homebrew.HomebrewError, match="does not load"):
        homebrew.relink(data, "/elsewhere/Python", new)
    with pytest.raises(homebrew.HomebrewError, match="does not fit"):
        homebrew.relink(macho(old, room=len(old) + 1), old, old + "-longer")
    with pytest.raises(homebrew.HomebrewError, match="Mach-O"):
        homebrew.dylibs(b"\xca\xfe\xba\xbe" + b"\0" * 40)  # a universal binary
    with pytest.raises(homebrew.HomebrewError, match="past the end"):
        homebrew.dylibs(macho(old)[:60])


def test_the_interpreter_is_made_outside_the_keg_and_survives_upgrades(brew: Layout) -> None:
    target = scheduler.prepare_interpreter()
    assert target == brew.env / "bin" / "flib-python"
    names = [name for _, _, name in homebrew.dylibs(target.read_bytes())]
    assert names == ["/usr/lib/libSystem.B.dylib", str(brew.opt_framework / "Python")]
    assert os.access(target, os.X_OK) and not target.is_symlink()
    assert brew.signed() == [
        f"--force --sign - --identifier {homebrew.IDENTIFIER} "
        + str(target.with_name(".flib-python.signing"))
    ]
    config = (brew.env / "pyvenv.cfg").read_text(encoding="utf-8")
    assert f"home = {brew.opt_framework / 'bin'}\n" in config
    site = f"python{sys.version_info[0]}.{sys.version_info[1]}"
    pth = brew.env / "lib" / site / "site-packages" / "flib.pth"
    packages = brew.root / "opt" / "flib" / "libexec" / "lib" / site / "site-packages"
    assert pth.read_text(encoding="utf-8") == f"{packages}\n"
    assert scheduler.interpreter_is_current()
    scheduler.prepare_interpreter()
    assert len(brew.signed()) == 1  # current: not made again

    # `brew upgrade flib`: a new keg, the opt link moved, the old keg deleted. The
    # interpreter, outside the keg, is untouched and still current.
    before = target.read_bytes()
    sys.prefix = str(brew.flib("1.1"))
    shutil.rmtree(brew.keg_libexec.parent)
    assert scheduler.dedicated_interpreter() == target and target.read_bytes() == before
    assert scheduler.interpreter_is_current()

    # `brew upgrade python@3.15` and cleanup: the versioned framework is deleted, but
    # the interpreter loads it through opt.
    brew.python("3.15.3")
    shutil.rmtree(brew.root / "Cellar" / PY / "3.15.2")
    assert scheduler.interpreter_is_current()
    assert len(brew.signed()) == 1


def test_another_python_or_a_damaged_copy_is_made_again(brew: Layout) -> None:
    target = scheduler.prepare_interpreter()
    target.write_bytes(macho(str(brew.framework() / "Python")))  # the versioned path
    assert not scheduler.interpreter_is_current()
    scheduler.prepare_interpreter()
    assert scheduler.interpreter_is_current() and len(brew.signed()) == 2
    (brew.env / "pyvenv.cfg").write_text("home = /elsewhere\n", encoding="utf-8")
    assert not scheduler.interpreter_is_current()


def test_a_failing_codesign_leaves_nothing_half_made(brew: Layout, tmp_path: Path) -> None:
    failing = tmp_path / "codesign-fails"
    failing.write_text("#!/bin/sh\necho 'no signing today' >&2\nexit 1\n", encoding="utf-8")
    failing.chmod(0o755)
    homebrew.CODESIGN = str(failing)  # restored by the fixture's monkeypatch
    with pytest.raises(scheduler.ScheduleError, match="no signing today"):
        scheduler.prepare_interpreter()
    assert not (brew.env / "bin" / "flib-python").exists()
    assert list((brew.env / "bin").iterdir()) == []


def test_status_sees_an_agent_whose_program_is_gone_or_another(
    fake_launchd: Path, tmp_path: Path
) -> None:
    program = scheduler.program()
    scheduler.prepare_interpreter()
    agent = {"Label": scheduler.LABEL, "StartCalendarInterval": {"Hour": 9, "Minute": 0}}
    path = scheduler.plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    def install(arguments: list[str]) -> None:
        path.write_bytes(plistlib.dumps({**agent, "ProgramArguments": arguments}))

    install([*program, "run", "--trigger", "schedule"])
    assert scheduler.status(probe=False).program_current
    assert program[1] == "-I"  # no PYTHON* variables, no current folder on the path
    install([program[0], "-m", "file_librarian", "run", "--trigger", "schedule"])
    assert scheduler.status(probe=False).program_current  # written before -I: still runs
    # Written by an earlier version (the Cellar path), or by another install of flib.
    for other in ("/opt/homebrew/Cellar/flib/0.1/libexec/bin/flib-python", str(tmp_path / "x")):
        install([other, "-m", "file_librarian", "run", "--trigger", "schedule"])
        assert not scheduler.status(probe=False).program_current
        shown = runner.invoke(app, ["schedule", "--status"])
        assert "is not this flib's" in shown.stderr and "--refresh" in shown.stderr
    # The right program, but it is gone.
    install([*program, "run", "--trigger", "schedule"])
    Path(program[0]).unlink()
    assert not scheduler.status(probe=False).program_current


def test_a_dead_schedule_is_trouble_in_the_menu_bar() -> None:
    from file_librarian import menubar_state, status

    broken = status.NextRun(True, True, "09:00", None, program_current=False)
    assert "cannot run" in menubar_state.next_line(broken)
    assert any("is not this flib's" in line for line in status._schedule_lines(broken))

    @dataclass
    class Counts:
        schedule: status.NextRun
        review_total: int = 0
        failed_total: int = 0
        due: None = None

    shown = poses.menu_state(Counts(broken), running=False, blocked=False)  # type: ignore[arg-type]
    assert shown.pose == poses.Pose.TROUBLE
