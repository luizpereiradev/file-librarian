"""scripts/install.sh checks every file against the lock's hashes (SECURITY.md).

`uv tool install` checks no hashes, even given hashed requirements, so the script
must install the dependencies with `uv pip install --require-hashes` and build
with the hashed backends of build-constraints.txt. These tests run the script
with a fake `uv` that records what it is asked, and fail if that stops."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from tests._helpers import REPO_ROOT

FAKE_UV = """#!{python}
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ["FAKE_UV_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["tool", "dir"]:
    root = pathlib.Path(os.environ["FAKE_UV_ROOT"])
    print(root / ("bin" if "--bin" in args else "tools"))
elif args[:2] == ["tool", "install"]:
    env = pathlib.Path(os.environ["FAKE_UV_ROOT"]) / "tools" / "file-librarian"
    import shutil
    shutil.rmtree(env, ignore_errors=True)
    (env / "bin").mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("new")
elif args[:2] == ["pip", "install"] and "/tools/" in " ".join(args):
    if os.environ.get("FAKE_UV_FAIL"):
        sys.exit("simulated failure")
elif args[0] == "export":
    out = pathlib.Path(args[args.index("-o") + 1])
    out.write_text(
        "anthropic==2.8.0 \\\\\\n    --hash=sha256:" + "a" * 64 + "\\n"
        "pywin32==312 ; sys_platform == 'win32' \\\\\\n    --hash=sha256:" + "b" * 64 + "\\n"
    )
"""


def run_install(
    tmp_path: Path, *flags: str, path: str = "", fail: bool = False, cp_fails: bool = False
) -> tuple[list[list[str]], str]:
    fake = tmp_path / "fakebin"
    fake.mkdir()
    if cp_fails:  # a full disk: the copy starts, writes part of it, and fails
        cp = fake / "cp"
        cp.write_text('#!/bin/sh\nfor last; do :; done\nmkdir -p "$last/bin"\nexit 1\n', "utf-8")
        cp.chmod(0o755)
    uv = fake / "uv"
    uv.write_text(FAKE_UV.format(python=sys.executable), encoding="utf-8")
    uv.chmod(0o755)
    log = tmp_path / "uv.log"
    env = {
        "PATH": f"{fake}:{path}/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "FAKE_UV_LOG": str(log),
        "FAKE_UV_ROOT": str(tmp_path / "uv"),
        **({"FAKE_UV_FAIL": "1"} if fail else {}),
    }
    result = subprocess.run(  # noqa: S603
        ["/bin/sh", str(REPO_ROOT / "scripts" / "install.sh"), *flags],
        env=env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    assert (result.returncode != 0) is fail, result.stderr
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return calls, result.stdout + result.stderr


def value(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


@pytest.mark.parametrize("flag", ["--with-mcp", "--without-mcp"])
def test_dependencies_are_installed_only_with_their_hashes(tmp_path: Path, flag: str) -> None:
    calls, _ = run_install(tmp_path, flag)
    installs = [c for c in calls if c[:2] == ["pip", "install"]]
    assert len(installs) == 2  # the throwaway check, then the tool environment
    for args in installs:
        assert "--require-hashes" in args and "--require-build-hashes" in args
        assert value(args, "--build-constraints") == "build-constraints.txt"
        assert "--no-deps" not in args  # every dependency comes from the hashed list
    exports = [c for c in calls if c[0] == "export"]
    assert all("--frozen" in c and "--no-dev" in c for c in exports)
    assert ("--extra" in exports[-1]) is (flag == "--with-mcp")

    builds = [c for c in calls if c[0] == "build"]
    assert len(builds) == 1 and "--require-build-hashes" in builds[0]
    assert value(builds[0], "--build-constraints") == "build-constraints.txt"

    # The tool environment resolves nothing: no index, and every locked dependency
    # overridden away (they come from the hashed `pip install` after it).
    (tool,) = [c for c in calls if c[:2] == ["tool", "install"]]
    assert "--no-index" in tool and "--find-links" in tool
    assert not any(a.startswith(("--with", "--constraint")) for a in tool)
    order = [calls.index(c) for c in (installs[0], builds[0], tool, installs[1])]
    assert order == sorted(order)  # checked before the installed flib is touched


def test_the_overrides_only_drop_dependencies(tmp_path: Path) -> None:
    script = (REPO_ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    line = next(x for x in script.splitlines() if '> "$drop"' in x)
    # The same pipeline on the fake export's lines.
    exported = (
        "anthropic==2.8.0 \\\n    --hash=sha256:aa\npywin32==312 ; sys_platform == 'win32' \\\n"
    )
    command = line.split(" > ")[0].replace('"$locked"', "-")
    out = subprocess.run(  # noqa: S603
        ["/bin/sh", "-c", command], input=exported, capture_output=True, text=True, check=True
    ).stdout
    assert out.splitlines() == [
        "anthropic ; sys_platform == 'never'",
        "pywin32 ; sys_platform == 'never'",
    ]
    assert shlex.split(line)  # still one shell line


def test_build_constraints_cover_the_build_backends_with_hashes() -> None:
    text = (REPO_ROOT / "build-constraints.txt").read_text(encoding="utf-8")
    pinned = r"^([a-z0-9][a-z0-9._-]*)==\S+ \\\n((?:\s+--hash=sha256:[0-9a-f]{64}.*\n)+)"
    pins = re.findall(pinned, text, re.M)
    names = {name for name, _ in pins}
    assert len(pins) == len(re.findall(r"^[a-z0-9]", text, re.M))  # every pin is hashed
    backend = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for requirement in backend["build-system"]["requires"]:
        assert re.split(r"[<>=!~ ;\[]", requirement)[0].lower() in names
    assert {"setuptools", "cython"} <= names  # PyYAML's sdist (no wheel for Python 3.15)
    assert os.access(REPO_ROOT / "scripts" / "install.sh", os.X_OK)


def test_it_ends_with_what_to_do_now(tmp_path: Path) -> None:
    _, shown = run_install(tmp_path, "--without-mcp")
    last = shown.strip().splitlines()
    bin_dir = tmp_path / "uv" / "bin"
    assert last[-1].startswith("Next: flib init, then flib simulate")
    assert "  uv tool update-shell" in last[-6:]
    assert any("open a new terminal" in line for line in last[-5:])
    assert f"Until then, run flib by its full path: {bin_dir}/flib" in last

    on_path = tmp_path / "again"
    on_path.mkdir()
    _, shown = run_install(on_path, "--without-mcp", path=f"{on_path / 'uv' / 'bin'}:")
    assert "update-shell" not in shown
    assert shown.strip().splitlines()[-1].startswith("Next: flib init")


def test_an_interrupted_update_puts_the_installed_flib_back(tmp_path: Path) -> None:
    env = tmp_path / "uv" / "tools" / "file-librarian"
    (env / "bin").mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("old", encoding="utf-8")
    _, shown = run_install(tmp_path, "--without-mcp", fail=True)
    assert "Nothing changed: the flib that was installed is back." in shown
    assert "run ./scripts/install.sh again" in shown
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "old"
    assert [p.name for p in env.parent.iterdir()] == ["file-librarian"]  # no copy left

    again = tmp_path / "first"
    again.mkdir()
    _, shown = run_install(again, "--without-mcp", fail=True)  # nothing to put back
    assert "The install did not finish: run ./scripts/install.sh again." in shown


def test_flib_says_when_its_installation_is_incomplete(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import builtins

    from file_librarian import _entry

    real = builtins.__import__

    def without_typer(name: str, *args: object, **kwargs: object) -> object:
        if name == "file_librarian.cli":
            raise ModuleNotFoundError("No module named 'typer'", name="typer")
        return real(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", without_typer)
    with pytest.raises(SystemExit) as exit_:
        _entry.main()
    assert exit_.value.code == 1
    err = capsys.readouterr().err
    assert "installation is incomplete" in err and "'typer'" in err
    assert "./scripts/install.sh" in err


def test_a_failing_backup_copy_leaves_the_installed_flib_untouched(tmp_path: Path) -> None:
    env = tmp_path / "uv" / "tools" / "file-librarian"
    (env / "bin").mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("old", encoding="utf-8")
    calls, shown = run_install(tmp_path, "--without-mcp", fail=True, cp_fails=True)
    assert "Could not keep a copy of the installed flib" in shown
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "old"
    assert [p.name for p in env.parent.iterdir()] == ["file-librarian"]
    assert not any(c[:2] == ["tool", "install"] for c in calls)  # never replaced


def test_what_an_interrupted_run_left_is_cleaned_up_or_put_back(tmp_path: Path) -> None:
    tools = tmp_path / "uv" / "tools"
    kept = tools / "file-librarian.previous-99999999"
    (kept / "bin").mkdir(parents=True)
    (kept / "uv-receipt.toml").write_text("kept", encoding="utf-8")
    (tools / "file-librarian.copying-99999998").mkdir()
    # The installed environment is gone (killed between removing it and putting the
    # kept one back): the kept one is put back before anything else, then updated.
    run_install(tmp_path, "--without-mcp", fail=True)
    assert (tools / "file-librarian" / "uv-receipt.toml").read_text(encoding="utf-8") == "kept"
    assert [p.name for p in tools.iterdir()] == ["file-librarian"]


MARKER = ".flib-install-complete"


def test_a_finished_install_is_marked_complete(tmp_path: Path) -> None:
    run_install(tmp_path, "--without-mcp")
    tools = tmp_path / "uv" / "tools"
    assert (tools / "file-librarian" / MARKER).is_file()
    assert [p.name for p in tools.iterdir()] == ["file-librarian"]  # no lock left


def test_after_a_kill_the_complete_backup_wins_over_a_half_made_environment(
    tmp_path: Path,
) -> None:
    """Killed (SIGKILL, power loss) during steps 3-4: the whole old environment is in
    ``.previous-<pid>``, ``file-librarian`` is half-made (no marker). The next run puts
    the backup back first, so what a failure of that run restores is the whole one."""
    tools = tmp_path / "uv" / "tools"
    (tools / "file-librarian" / "bin").mkdir(parents=True)
    (tools / "file-librarian" / "uv-receipt.toml").write_text("half-made", encoding="utf-8")
    dead = tools / "file-librarian.previous-99999999"
    (dead / "bin").mkdir(parents=True)
    (dead / "uv-receipt.toml").write_text("complete", encoding="utf-8")
    (dead / MARKER).touch()
    _, shown = run_install(tmp_path, "--without-mcp", fail=True)
    assert "the flib that was installed is back" in shown
    env = tools / "file-librarian"
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "complete"
    assert [p.name for p in tools.iterdir()] == ["file-librarian"]


def test_a_complete_environment_is_kept_over_a_stale_backup(tmp_path: Path) -> None:
    tools = tmp_path / "uv" / "tools"
    (tools / "file-librarian" / "bin").mkdir(parents=True)
    (tools / "file-librarian" / "uv-receipt.toml").write_text("current", encoding="utf-8")
    (tools / "file-librarian" / MARKER).touch()
    stale = tools / "file-librarian.previous-99999999"
    (stale / "bin").mkdir(parents=True)
    (stale / "uv-receipt.toml").write_text("older", encoding="utf-8")
    run_install(tmp_path, "--without-mcp", fail=True)
    env = tools / "file-librarian"
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "current"
    assert [p.name for p in tools.iterdir()] == ["file-librarian"]


def test_a_live_runs_backup_is_left_alone(tmp_path: Path) -> None:
    """A run of an older install.sh (no lock) in another terminal: its backup is its
    only copy of the old flib, and its process is alive."""
    tools = tmp_path / "uv" / "tools"
    (tools / "file-librarian" / "bin").mkdir(parents=True)
    (tools / "file-librarian" / MARKER).touch()
    live = tools / f"file-librarian.previous-{os.getpid()}"
    (live / "bin").mkdir(parents=True)
    (live / "uv-receipt.toml").write_text("the other run's copy", encoding="utf-8")
    run_install(tmp_path, "--without-mcp")
    assert (live / "uv-receipt.toml").read_text(encoding="utf-8") == "the other run's copy"


def test_one_run_at_a_time(tmp_path: Path) -> None:
    tools = tmp_path / "uv" / "tools"
    env = tools / "file-librarian"
    (env / "bin").mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("old", encoding="utf-8")
    lock = tools / "file-librarian.install-lock"
    lock.mkdir()
    (lock / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")  # a live run
    calls, shown = run_install(tmp_path, "--without-mcp", fail=True)
    assert "Another ./scripts/install.sh is running" in shown
    assert not any(c[0] in ("export", "build", "venv", "pip") for c in calls)
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "old"
    assert lock.is_dir()  # still the other run's
    # Left by a killed run: taken over, then removed.
    (lock / "pid").write_text("99999999\n", encoding="utf-8")
    again = tmp_path / "again"
    again.mkdir()
    (again / "uv").symlink_to(tmp_path / "uv")
    run_install(again, "--without-mcp")
    assert not lock.exists()
    assert (env / MARKER).is_file()


def _locked_tools(tmp_path: Path) -> tuple[Path, Path]:
    tools = tmp_path / "uv" / "tools"
    env = tools / "file-librarian"
    (env / "bin").mkdir(parents=True)
    (env / "uv-receipt.toml").write_text("old", encoding="utf-8")
    lock = tools / "file-librarian.install-lock"
    lock.mkdir()
    return env, lock


def test_a_lock_with_no_pid_is_stale_only_after_a_minute(tmp_path: Path) -> None:
    """A run killed between making the lock and writing its pid leaves a lock with no
    pid: a fresh one may be a run just starting, one over a minute old is a dead one's."""
    env, lock = _locked_tools(tmp_path)
    _, shown = run_install(tmp_path, "--without-mcp", fail=True)
    assert "Another ./scripts/install.sh is running" in shown
    assert lock.is_dir()
    old = time.time() - 120
    os.utime(lock, (old, old))
    again = tmp_path / "again"
    again.mkdir()
    (again / "uv").symlink_to(tmp_path / "uv")
    run_install(again, "--without-mcp")
    assert not lock.exists()
    assert (env / MARKER).is_file()


def test_two_runs_never_both_take_over_a_stale_lock(tmp_path: Path) -> None:
    """Taking over is itself one at a time: a run that finds another taking over says so
    and touches nothing."""
    env, lock = _locked_tools(tmp_path)
    (lock / "pid").write_text("99999999\n", encoding="utf-8")  # a dead run's
    (lock.parent / "file-librarian.install-lock.takeover").mkdir()  # another run, mid-way
    calls, shown = run_install(tmp_path, "--without-mcp", fail=True)
    assert "taking over a stale lock" in shown
    assert not any(c[0] in ("export", "build", "venv", "pip") for c in calls)
    assert (env / "uv-receipt.toml").read_text(encoding="utf-8") == "old"
    assert (lock / "pid").read_text(encoding="utf-8") == "99999999\n"


def test_a_tool_folder_that_cannot_be_written_is_said_plainly(tmp_path: Path) -> None:
    tools = tmp_path / "uv" / "tools"
    tools.mkdir(parents=True)
    tools.chmod(0o555)
    try:
        _, shown = run_install(tmp_path, "--without-mcp", fail=True)
    finally:
        tools.chmod(0o755)
    assert "Cannot write to uv's tool folder" in shown
    assert "Another ./scripts/install.sh" not in shown
    assert "unbound variable" not in shown  # the cleanup runs under set -u too


def test_ctrl_c_before_the_lock_keeps_its_exit_status(tmp_path: Path) -> None:
    """Interrupted as it starts (a Ctrl-C while uv answers): the cleanup runs with
    every variable it reads defined, and the run ends with 130, not 1."""
    fake = tmp_path / "fakebin"
    fake.mkdir()
    uv = fake / "uv"
    uv.write_text('#!/bin/sh\nkill -INT "$PPID"\nsleep 1\necho /nonexistent\n', "utf-8")
    uv.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    result = subprocess.run(  # noqa: S603
        ["/bin/sh", str(REPO_ROOT / "scripts" / "install.sh"), "--without-mcp"],
        env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(home)},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    assert result.returncode == 130, result.stderr
    assert "unbound variable" not in result.stderr


def test_only_a_missing_dependency_is_called_an_incomplete_installation() -> None:
    from file_librarian import _entry

    assert _entry.is_dependency("typer")  # direct
    assert _entry.is_dependency("pydantic_core._pydantic_core")  # through pydantic
    assert _entry.is_dependency("yaml")  # PyYAML
    assert not _entry.is_dependency("file_librarian.nowhere")  # a bug of ours
    assert not _entry.is_dependency("not_a_dependency_of_flib")  # a typo, say
    assert not _entry.is_dependency("")
    assert not _entry.is_dependency("mcp")  # an optional extra, absent by choice


def test_a_complete_installation_has_nothing_missing() -> None:
    from file_librarian import _entry

    assert _entry.missing() == []


def _refuse_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if the CLI is imported: the check comes first."""
    import builtins

    real = builtins.__import__

    def guarded(name: str, *args: object, **kwargs: object) -> object:
        assert name != "file_librarian.cli", "the CLI was imported before the check"
        return real(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", guarded)


def test_a_missing_direct_dependency_stops_flib_before_anything_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """pypdf is imported only when a PDF is read: without it, flib must still refuse to
    start rather than file PDFs it cannot read."""
    import importlib.util

    from file_librarian import _entry

    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda n, *a: None if n == "pypdf" else real(n, *a)
    )
    _refuse_cli(monkeypatch)
    with pytest.raises(SystemExit) as exit_:
        _entry.main()
    assert exit_.value.code == 1
    assert "installation is incomplete" in capsys.readouterr().err


@pytest.mark.parametrize("gone", ["pydantic-core", "markdown-it-py"])
def test_a_missing_indirect_dependency_stops_flib(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], gone: str
) -> None:
    from file_librarian import _entry

    real = _entry._requirements
    monkeypatch.setattr(_entry, "_requirements", lambda n: None if n == gone else real(n))
    assert _entry.missing() == [gone]
    _refuse_cli(monkeypatch)
    with pytest.raises(SystemExit):
        _entry.main()
    assert f"{gone!r}" in capsys.readouterr().err


def test_an_optional_extra_that_is_absent_is_not_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib import metadata

    from file_librarian import _entry

    real = metadata.requires

    def without_mcp(name: str) -> list[str] | None:
        if _entry._normal(name) in {"mcp", "mcp-types"}:
            raise metadata.PackageNotFoundError(name)
        return real(name)

    monkeypatch.setattr(metadata, "requires", without_mcp)
    assert _entry.missing() == []


def test_a_dependency_missing_while_a_file_is_read_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, downloads: Path
) -> None:
    """Past the start-up check (removed while flib runs): a PDF is never classified
    from its name alone, unread and unchecked for secrets; the run stops instead."""
    from file_librarian import _entry, extractors, pipeline
    from file_librarian.providers.fake import FakeProvider
    from tests._helpers import answer, fake_config, make_blank_pdf, make_old

    pdf = make_old(make_blank_pdf(downloads / "statement.pdf", 1))
    monkeypatch.setitem(sys.modules, "pypdf", None)  # import pypdf: ModuleNotFoundError
    monkeypatch.delitem(sys.modules, "file_librarian.extractors.pdf", raising=False)
    monkeypatch.setattr(extractors, "_loaded", False)
    monkeypatch.setattr(extractors, "_BY_EXTENSION", {})
    cfg = fake_config(downloads)
    provider = FakeProvider(default=answer())
    with pytest.raises(_entry.IncompleteInstallError) as stopped:
        pipeline.run(cfg, provider, simulate=False)
    assert stopped.value.name == "pypdf"
    assert pdf.exists() and provider.calls == []  # nothing sent, nothing moved


def test_pypdf_missing_while_a_pdf_is_prepared_to_be_seen_stops_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from file_librarian import _entry

    exc = ModuleNotFoundError("No module named 'pypdf'", name="pypdf")
    with pytest.raises(_entry.IncompleteInstallError):
        _entry.incomplete(exc)
    _entry.incomplete(ModuleNotFoundError("x", name="not_a_dependency_of_flib"))  # passes
    _entry.incomplete(ValueError("damaged"))  # passes


def test_the_message_is_printed_when_a_run_finds_a_dependency_gone(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from file_librarian import _entry, cli

    def run() -> None:
        raise _entry.IncompleteInstallError("pypdf")

    monkeypatch.setattr(cli, "main", run)
    with pytest.raises(SystemExit) as exit_:
        _entry.main()
    assert exit_.value.code == 1
    err = capsys.readouterr().err
    assert "installation is incomplete" in err and "'pypdf'" in err
