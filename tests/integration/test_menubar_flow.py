"""The menu bar item end to end, with fakes (#116): ``flib menu`` installs it, every
place where flib's state changes writes the state file and nudges the applet,
``Organize now`` runs exactly what the schedule runs, and ``flib status`` and
``flib doctor`` say how it is."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import shutil
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import lock, menubar, menubar_state, notifier, pipeline, poses, scheduler
from file_librarian import status as st
from file_librarian.cli import app
from file_librarian.config import Config, load_config
from file_librarian.doctor import Options, build_report
from file_librarian.i18n import t
from file_librarian.lock import instance_lock, ui_lock
from file_librarian.providers.fake import FakeProvider
from file_librarian.ui import server as ui_server
from tests._helpers import answer, put, write_config

pytestmark = pytest.mark.integration

runner = CliRunner()
ELLIPSIS = chr(0x2026)


def calls(log: Path) -> list[list[Any]]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def shown() -> dict[str, Any]:
    raw = menubar.state_path().read_bytes()
    data: dict[str, Any] = json.loads(raw)
    assert menubar.sanitize(raw) == data, "flib wrote what the applet would refuse"
    return data


def loaded(fake_launchd: Path) -> dict[str, str]:
    data: dict[str, str] = json.loads(fake_launchd.read_text()) if fake_launchd.exists() else {}
    return data


def nudges(fake_notifier_tools: Path) -> list[list[Any]]:
    return [c for c in calls(fake_notifier_tools) if c[0] == "open"]


@pytest.fixture
def config_file(tmp_path: Path, downloads: Path) -> Path:
    return write_config(tmp_path, downloads)


@pytest.fixture
def installed(config_file: Path) -> Config:
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    return load_config(config_file)


def files_in_review(downloads: Path, cfg: Config) -> None:
    answers = {
        "unsure-one.pdf": answer("Finance", confidence=0.3),
        "unsure-two.pdf": answer("Finance", confidence=0.4),
    }
    for name in [*answers, "broken.pdf"]:
        put(downloads, name, name.encode())
    pipeline.run(cfg, FakeProvider(answers), simulate=False)


# --- installing and removing ------------------------------------------------------------


def test_flib_menu_builds_installs_and_starts_it(
    config_file: Path, fake_launchd: Path, fake_notifier_tools: Path
) -> None:
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 0, result.stderr
    assert "The cat is in the menu bar now" in result.stdout
    assert "`flib menu --remove` takes it away" in result.stdout
    assert scheduler.MENU_LABEL in loaded(fake_launchd)
    plist = scheduler.read_agent(scheduler.MENU_LABEL)
    assert plist == menubar.build_plist(config_file.resolve())
    assert menubar.problem(config_file.resolve()) is None
    target = menubar.read_target()
    assert target == menubar.Target(config_file.resolve(), load_config(config_file).database)
    # flib's own folder, owner only; the first state is there before the app starts.
    assert stat.S_IMODE(menubar.folder().stat().st_mode) == 0o700
    for name in (menubar.TARGET_NAME, menubar.STATE_NAME):
        assert stat.S_IMODE((menubar.folder() / name).stat().st_mode) == 0o600
    assert shown() == {
        "version": 1,
        "pose": "asleep",
        "count": 0,
        "line": "Demo mode: automatic runs paused",  # offline: said first
        "next": "Not scheduled",
        "review": 0,
        "running": False,
    }
    # The nudge is a distributed notification, never `open`: it cannot start the app.
    assert nudges(fake_notifier_tools) == []


def test_flib_menu_status_and_remove(installed: Config, fake_notifier_tools: Path) -> None:
    status = runner.invoke(app, ["menu", "--status"])
    assert "Menu bar: shown (`flib menu --remove` takes it away)." in status.stdout
    app_path = menubar.app_path()
    removed = runner.invoke(app, ["menu", "--remove"])
    assert removed.stdout.strip() == "Removed from the menu bar."
    assert not scheduler.plist_path(scheduler.MENU_LABEL).exists()
    assert not app_path.exists() and not menubar.folder().exists()
    assert calls(fake_notifier_tools)[-1] == ["lsregister", "-u", str(app_path)]
    again = runner.invoke(app, ["menu", "--remove"])
    assert again.stdout.strip() == "The menu bar item was not installed."
    status = runner.invoke(app, ["menu", "--status"])
    assert "not installed. `flib menu` puts flib in the menu bar." in status.stdout


def test_status_reports_what_the_applet_last_showed(installed: Config) -> None:
    menubar.write_private(
        menubar.folder() / menubar.SEEN_NAME, json.dumps({**shown(), "pid": 4242}).encode()
    )
    status = runner.invoke(app, ["menu", "--status"])
    assert "  it shows: asleep, 'Demo mode: automatic runs paused'" in status.stdout
    assert "  for: " in status.stdout


def test_flib_menu_again_after_quit_starts_it(
    installed: Config, config_file: Path, fake_launchd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_LAUNCHD_STOPPED", scheduler.MENU_LABEL)
    assert "installed, not running (Quit from its menu)" in (
        runner.invoke(app, ["menu", "--status"]).stdout
    )
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 0
    assert scheduler.MENU_LABEL in loaded(fake_launchd)  # loaded again: RunAtLoad starts it


def test_without_osacompile_it_says_so_and_installs_nothing(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notifier, "OSACOMPILE", "/nonexistent/osacompile")
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "the menu bar item cannot be built on this Mac (/nonexistent/osacompile missing)" in (
        result.stderr
    )
    assert "notifications keep working" in result.stderr
    assert not menubar.installed() and not menubar.folder().exists()
    report = build_report(Options(config_path=config_file))
    assert "cannot be built here: /nonexistent/osacompile missing" in report


def test_a_build_that_fails_is_reported(config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_NOTIFIER_FAIL", "codesign")
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "could not set up the menu bar item: codesign failed" in result.stderr
    assert not menubar.installed()


def test_a_launchd_refusal_is_reported(config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "bootstrap")
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "launchctl could not load" in result.stderr


def test_a_development_environment_is_warned_about(config_file: Path) -> None:
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert "warning: flib is running from a development environment" in result.stderr


def test_one_action_at_a_time(installed: Config) -> None:
    result = runner.invoke(app, ["menu", "--remove", "--status"])
    assert result.exit_code == 1
    assert "choose one of" in result.stderr
    assert menubar.installed()


def test_refresh_rebuilds_only_when_needed(
    installed: Config,
    config_file: Path,
    fake_launchd: Path,
    fake_notifier_tools: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = runner.invoke(app, ["menu", "--refresh"])
    assert result.stdout.strip() == "The menu bar item is up to date."
    builds = len([c for c in calls(fake_notifier_tools) if c[0] == "osacompile"])
    monkeypatch.setattr(menubar, "APP_VERSION", "test")
    result = runner.invoke(app, ["menu", "--refresh"])
    assert result.stdout.strip() == "Menu bar item rebuilt and restarted."
    assert len([c for c in calls(fake_notifier_tools) if c[0] == "osacompile"]) == builds + 1
    assert menubar.problem(config_file.resolve()) is None
    assert scheduler.MENU_LABEL in loaded(fake_launchd)
    # An update recreates the environment, and the app with it: `schedule --refresh`
    # (install.sh) rebuilds it even with nothing scheduled.
    shutil.rmtree(menubar.app_path())
    again = runner.invoke(app, ["schedule", "--refresh"])
    assert "Menu bar item rebuilt and restarted." in again.stdout
    assert "Nothing is scheduled; nothing to refresh." in again.stdout
    assert menubar.app_path().exists()


def test_an_applet_built_before_the_due_entry_went_is_rebuilt_with_a_new_state(
    installed: Config,
    config_file: Path,
    fake_launchd: Path,
    fake_notifier_tools: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the update that took the list of what is due away: the app's stamp no
    longer matches (its version, its script, its icons: no "due" pose), so `flib menu
    --refresh` rebuilds it, and writes the state as this flib writes it before the new
    build starts, never leaving it an earlier flib's "due" pose to show."""
    earlier = (
        b'{"version":1,"pose":"due","count":2,"line":"2 due soon","next":"",'
        b'"review":0,"due":2,"running":false}\n'
    )
    menubar.write_private(menubar.state_path(), earlier)
    stamp = menubar.app_path() / "Contents" / "Resources" / menubar.STAMP
    old = json.loads(stamp.read_text(encoding="utf-8")) | {"version": "2"}
    stamp.write_text(json.dumps(old), encoding="utf-8")  # as an earlier flib built it
    assert menubar.problem(config_file.resolve()) is not None
    result = runner.invoke(app, ["menu", "--refresh"])
    assert result.stdout.strip() == "Menu bar item rebuilt and restarted."
    assert shown()["pose"] == "asleep" and "due" not in shown()
    built = menubar.app_path() / "Contents" / "Resources"
    assert not (built / "due.svg").exists() and (built / "asleep.svg").exists()
    source = menubar.source_for(config_file.resolve())
    assert "openDue" not in source and "dueItem" not in source


def test_refresh_without_the_item(fake_notifier_tools: Path) -> None:
    result = runner.invoke(app, ["menu", "--refresh"])
    assert result.stdout.strip() == "The menu bar item is not installed; nothing to refresh."
    assert calls(fake_notifier_tools) == []


def test_a_failed_refresh_is_a_warning(installed: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(menubar, "APP_VERSION", "test")
    monkeypatch.setenv("FAKE_NOTIFIER_FAIL", "osacompile")
    result = runner.invoke(app, ["menu", "--refresh"])
    assert result.exit_code == 0
    assert "warning: could not rebuild the menu bar item: osacompile failed" in result.stderr


# --- flib init ----------------------------------------------------------------------------


def test_init_adds_it_with_menu_never_with_yes_alone(tmp_path: Path, downloads: Path) -> None:
    path = tmp_path / "config.yaml"
    result = runner.invoke(app, ["init", "-c", str(path), "--yes", "--sample", "0"])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "No menu bar item: --yes never adds one" in result.stdout
    assert not menubar.installed()
    result = runner.invoke(app, ["init", "-c", str(path), "--yes", "--menu", "--sample", "0"])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert menubar.installed()
    again = runner.invoke(app, ["init", "-c", str(path), "--yes", "--sample", "0"])
    assert "flib is already in the menu bar" in again.stdout


def test_init_with_no_keyboard_installs_nothing_unless_asked_by_flag(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enter presses piped in are nobody's yes: without a keyboard (and without --yes),
    neither the daily run nor the menu bar item is installed, as the trial sends nothing;
    --schedule and --menu still ask for them explicitly."""
    monkeypatch.setattr("file_librarian.cli._at_terminal", lambda: False)
    path = tmp_path / "config.yaml"
    result = runner.invoke(app, ["init", "-c", str(path), "--sample", "0"], input="\n" * 20)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Not scheduled: with no keyboard to answer" in result.stdout
    assert "No menu bar item: with no keyboard to answer" in result.stdout
    assert not scheduler.plist_path().exists()
    assert not menubar.installed()
    flags = ["init", "-c", str(path), "--sample", "0", "--schedule", "--menu"]
    result = runner.invoke(app, flags, input="\n" * 20)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert scheduler.plist_path().exists()
    assert menubar.installed()


def test_init_says_nothing_about_it_where_it_cannot_be_built(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notifier, "OSACOMPILE", "/nonexistent/osacompile")
    path = tmp_path / "config.yaml"
    result = runner.invoke(app, ["init", "-c", str(path), "--yes", "--sample", "0"])
    assert result.exit_code == 0
    assert "menu bar" not in result.stdout
    assert not menubar.installed()


def test_init_declined(tmp_path: Path, downloads: Path) -> None:
    path = tmp_path / "config.yaml"
    answers = "\n" * 5 + "n\n" + "n\n" + "n\n"  # defaults, no trial, no schedule, no menu
    result = runner.invoke(app, ["init", "-c", str(path), "--sample", "0"], input=answers)
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "You can add it later with `flib menu`." in result.stdout
    assert not menubar.installed()


# --- the state, where it changes ----------------------------------------------------------


def test_a_run_shows_busy_then_what_waits(
    installed: Config, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[dict[str, Any]] = []
    real = menubar.write_private

    def spy(path: Path, data: bytes) -> None:
        if path == menubar.state_path():
            written.append(json.loads(data))
        real(path, data)

    monkeypatch.setattr(menubar, "write_private", spy)
    files_in_review(downloads, installed)
    assert written[0]["pose"] == "busy" and written[0]["running"] is True
    assert written[0]["line"] == "Organizing" + ELLIPSIS
    assert shown() == {
        "version": 1,
        "pose": "attention",
        "count": 3,
        "line": "Demo mode: automatic runs paused, 2 files to review, 1 failed",
        "next": "Not scheduled",
        "review": 2,
        "running": False,
    }
    # Counts only: no file name reaches the menu bar.
    raw = menubar.state_path().read_text(encoding="utf-8")
    assert "unsure" not in raw and "broken" not in raw


def test_undo_from_the_command_line_updates_it(
    installed: Config, config_file: Path, downloads: Path
) -> None:
    files_in_review(downloads, installed)
    assert shown()["review"] == 2
    result = runner.invoke(app, ["undo", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert shown()["review"] == 0


def test_every_release_of_the_lock_updates_it(installed: Config) -> None:
    menubar.state_path().unlink()
    with instance_lock(installed.database):
        assert not menubar.state_path().exists()
    assert shown()["pose"] == "asleep"


def test_another_librarys_lock_is_ignored(installed: Config, tmp_path: Path) -> None:
    menubar.state_path().unlink()
    with instance_lock(tmp_path / "other" / "library.db"):
        pass
    assert not menubar.state_path().exists()


def test_a_lock_that_was_never_held_writes_nothing(installed: Config) -> None:
    menubar.state_path().unlink()
    with instance_lock(installed.database), pytest.raises(lock.AlreadyRunningError):  # noqa: SIM117
        with instance_lock(installed.database):
            pass
    assert shown()["pose"] == "asleep"  # only the outer one, once released


def test_nothing_is_written_without_the_item(cfg: Config, downloads: Path) -> None:
    files_in_review(downloads, cfg)
    assert not menubar.folder().exists()


def test_a_broken_hook_never_breaks_flib(
    installed: Config,
    config_file: Path,
    downloads: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    config_file.write_text("inputs: [", encoding="utf-8")  # the item's configuration is broken
    with caplog.at_level(logging.DEBUG, logger="file_librarian.menubar_state"):
        menubar_state.changed()
    assert "menu bar state not written" in caplog.text
    assert shown()["pose"] == "asleep"  # the last good state stays


def test_an_unexpected_error_is_swallowed(
    installed: Config, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("surprise")

    monkeypatch.setattr(menubar_state, "view", boom)
    with caplog.at_level(logging.DEBUG, logger="file_librarian.menubar_state"):
        menubar_state.changed()
    assert "RuntimeError: surprise" in caplog.text


def test_nudged_only_when_the_state_changed(
    installed: Config, menu_nudges: list[str], fake_notifier_tools: Path
) -> None:
    menu_nudges.clear()
    menubar_state.changed()  # nothing changed: no write, no nudge
    assert menu_nudges == []
    menubar.state_path().unlink()
    menubar_state.changed()
    assert menu_nudges == [menubar.NOTE_NAME]
    assert nudges(fake_notifier_tools) == []  # never `open`, which could start the app


def test_a_nudge_that_cannot_be_posted_is_ignored(
    installed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(name: str) -> bool:
        raise OSError("no CoreFoundation")

    monkeypatch.setattr(menubar_state, "POST", broken)
    assert menubar_state.nudge() is False


def test_the_real_nudge_is_a_distributed_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    calls_made: list[tuple[str, tuple[object, ...]]] = []

    class FakeCF:
        def __getattr__(self, name: str) -> Any:
            def call(*args: object) -> int:
                calls_made.append((name, args))
                return 7

            return type("F", (), {"__call__": staticmethod(call)})()

    monkeypatch.setattr("ctypes.CDLL", lambda path: FakeCF())
    assert menubar_state._post_distributed(menubar.NOTE_NAME) is True
    names = [name for name, _ in calls_made]
    assert names == [
        "CFStringCreateWithCString",
        "CFNotificationCenterGetDistributedCenter",
        "CFNotificationCenterPostNotification",
        "CFRelease",
    ]
    assert calls_made[0][1][1] == menubar.NOTE_NAME.encode()
    assert calls_made[2][1][1:] == (7, None, None, True)


def test_no_launchctl_and_no_subprocess_on_the_hot_path(
    installed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("a subprocess on the hot path")

    monkeypatch.setattr(subprocess, "run", forbidden)
    menubar.state_path().unlink()
    with instance_lock(installed.database):
        pass
    assert shown()["pose"] == "asleep"


def test_a_ctrl_c_in_the_hook_never_replaces_the_callers_exception(
    installed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(database: Path | None = None) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(menubar_state, "changed", interrupted)
    with pytest.raises(ValueError, match="the caller's"), instance_lock(installed.database):
        raise ValueError("the caller's")
    with pytest.raises(KeyboardInterrupt), instance_lock(installed.database):
        pass  # with nothing else on its way, a Ctrl-C is a Ctrl-C


def test_the_schedule_shows_as_the_next_run(installed: Config, config_file: Path) -> None:
    result = runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"])
    assert result.exit_code == 0, result.stderr
    assert shown()["next"].startswith("Next run ")
    runner.invoke(app, ["schedule", "--remove"])
    assert shown()["next"] == "Not scheduled"


def test_a_run_that_cannot_work_shows_trouble_until_one_works(
    installed: Config, config_file: Path, downloads: Path
) -> None:
    gone = downloads.rename(downloads.with_name("Downloads-elsewhere"))  # no input to read
    result = runner.invoke(app, ["run", "-c", str(config_file)])
    assert result.exit_code == 1, result.stdout + result.stderr
    assert shown()["pose"] == "trouble"
    assert shown()["line"].startswith("Demo mode: automatic runs paused, flib could not run")
    gone.rename(downloads)
    result = runner.invoke(app, ["run", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert shown()["pose"] == "asleep"
    assert menubar_state.read_problem() is None


def test_a_problem_is_noted_only_for_the_items_library(installed: Config, tmp_path: Path) -> None:
    menubar_state.note_problem(tmp_path / "other.db", "run_failed")
    assert menubar_state.read_problem() is None
    menubar_state.note_problem(installed.database, "no_access")
    assert menubar_state.read_problem() == "no_access"
    assert shown()["line"].startswith("Demo mode: automatic runs paused, macOS denied a folder")
    menubar_state.note_problem(installed.database, None)
    assert menubar_state.read_problem() is None


# --- the words -----------------------------------------------------------------------------


def _status(cfg: Config, **changes: Any) -> st.Status:
    return dataclasses.replace(st.collect(cfg, menu_bar=False), **changes)


def test_describe(cfg: Config) -> None:
    base = _status(cfg)
    assert menubar_state.describe(base, running=True, problem=None)[0] == "Organizing" + ELLIPSIS
    assert menubar_state.describe(None, running=False, problem=None)[0].startswith(
        "Cannot read flib's index"
    )
    assert menubar_state.describe(base, running=False, problem=None)[0] == "Nothing pending"
    assert (
        menubar_state.describe(base, running=False, problem="nonsense")[0]
        == (menubar_state.PROBLEMS["run_failed"])
    )


def test_next_line() -> None:
    at = datetime(2026, 11, 26, 12, 30, tzinfo=UTC)
    run = st.NextRun(True, True, "12:30", at, mode="daily")
    assert menubar_state.next_line(run) == f"Next run {at.strftime('%a')} 12:30"
    assert menubar_state.next_line(dataclasses.replace(run, mode="both")).endswith(
        ", and as files arrive"
    )
    watch = st.NextRun(True, True, None, None, mode="watch")
    assert menubar_state.next_line(watch) == "Runs as files arrive"
    assert menubar_state.next_line(dataclasses.replace(watch, loaded=False)).startswith(
        "Schedule not active"
    )
    assert menubar_state.next_line(st.NextRun(False, False, None, None)) == "Not scheduled"
    assert menubar_state.next_line(st.NextRun(False, False, None, None, "launchctl")) == ""
    assert menubar_state.next_line(st.NextRun(True, True, None, None, mode="daily")) == ""


def test_a_state_an_earlier_flib_wrote_is_written_again(
    installed: Config, config_file: Path
) -> None:
    """A state.json from before the list of what is due went (its "due" pose and count)
    is replaced by the next write: the content differs, so it is never kept."""
    earlier = (
        b'{"version":1,"pose":"due","count":2,"line":"2 due soon","next":"",'
        b'"review":0,"due":2,"running":false}\n'
    )
    menubar.write_private(menubar.state_path(), earlier)
    assert menubar.sanitize(earlier)["pose"] == str(menubar.DEFAULT_POSE)  # not a pose now
    assert menubar_state.write_state(installed.database, config_file) is True
    assert "due" not in shown() and shown()["pose"] == "asleep"


def test_the_state_is_bounded(installed: Config) -> None:
    view = menubar_state.View(poses.Pose.ATTENTION, 123456, "x" * 200, "", -4, False)
    data = json.loads(view.to_json())
    assert data["count"] == menubar.MAX_COUNT and data["review"] == 0
    assert len(data["line"]) == menubar.MAX_TEXT and data["line"].endswith(ELLIPSIS)
    assert menubar.sanitize(view.to_json()) == data


def test_an_unreadable_index_is_trouble(
    installed: Config, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> st.Status:
        raise st.StatusError("the index is newer than this flib")

    monkeypatch.setattr(st, "collect", broken)
    view = menubar_state.view(installed.database, config_file)
    assert view.pose is poses.Pose.TROUBLE and view.next == ""


# --- the lock's holder ------------------------------------------------------------------


def test_holder_reads_the_lock_without_taking_it(cfg: Config) -> None:
    assert lock.holder(cfg.database) is None
    with instance_lock(cfg.database):
        assert lock.holder(cfg.database) == os.getpid()
        # Asking did not take it: another taker still gets "already running".
        with pytest.raises(lock.AlreadyRunningError):  # noqa: SIM117
            with instance_lock(cfg.database):
                pass
    assert lock.holder(cfg.database) is None


@pytest.mark.parametrize("content", [b"", b"abc", b"0", b"-5", b"99999999", b"1" * 40])
def test_holder_ignores_what_is_not_a_live_pid(cfg: Config, content: bytes) -> None:
    path = lock.lock_path(cfg.database)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    assert lock.holder(cfg.database) is None


def test_holder_of_another_account(cfg: Config) -> None:
    path = lock.lock_path(cfg.database)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"1")  # launchd: alive, not ours
    assert lock.holder(cfg.database) == 1


# --- Organize now ---------------------------------------------------------------------------


def test_organize_now_says_so_when_a_run_is_going_on(
    installed: Config, config_file: Path, downloads: Path
) -> None:
    put(downloads, "a.pdf", b"a")
    with instance_lock(installed.database):
        result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
        assert shown()["running"] is True
    assert result.exit_code == 0
    assert "A run is in progress" in result.stdout
    assert (downloads / "a.pdf").exists()


def test_organize_now_starts_the_daily_agent_of_this_configuration(
    installed: Config, config_file: Path, fake_launchd: Path
) -> None:
    runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"])
    result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Started the daily run now" in result.stdout
    assert calls(fake_launchd.with_name("kicks.jsonl")) == [[scheduler.LABEL, False]]


@pytest.mark.parametrize("with_schedule", [True, False])
def test_organize_now_in_demo_mode_runs_by_hand(
    installed: Config,
    config_file: Path,
    fake_launchd: Path,
    downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
    with_schedule: bool,
) -> None:
    """A click is a manual act: in demo mode it is a run by hand whether or not a daily
    agent is installed (whose run would only exit as paused), never a kick-start."""
    if with_schedule:
        runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"])
    monkeypatch.setattr("file_librarian.cli.demo_mode", lambda _cfg: True)
    put(downloads, "a.pdf", b"a")
    result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Started the daily run" not in result.stdout
    assert calls(fake_launchd.with_name("kicks.jsonl")) == []
    assert not (downloads / "a.pdf").exists()  # organized here


def test_organize_now_when_launchd_refuses(
    installed: Config, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"])
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "kickstart")
    result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "launchctl could not start" in result.stderr


def test_organize_now_without_a_schedule_runs_here(
    installed: Config, config_file: Path, downloads: Path, fake_launchd: Path, tmp_path: Path
) -> None:
    other = write_config(tmp_path, downloads)
    runner.invoke(app, ["schedule", "-c", str(other), "--no-check"])  # another configuration
    put(downloads, "a.pdf", b"a")
    result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert not (downloads / "a.pdf").exists()
    assert calls(fake_launchd.with_name("kicks.jsonl")) == []


# --- flib status, flib doctor -----------------------------------------------------------


def test_status_and_doctor_say_how_it_is(
    installed: Config, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = runner.invoke(app, ["status", "-c", str(config_file)])
    assert "Menu bar: shown (`flib menu --remove` takes it away)." in status.stdout
    report = build_report(Options(config_path=config_file))
    section = report.split("== Menu bar ==", 1)[1].split("==", 1)[0]
    assert "installed: yes" in section and "running: yes" in section
    assert "app: built and current" in section
    assert "uses this configuration: yes" in section
    assert "last shown: nothing reported by the app yet" in section
    menubar.write_private(
        menubar.folder() / menubar.SEEN_NAME, json.dumps({**shown(), "pid": 4242}).encode()
    )
    report = build_report(Options(config_path=config_file))
    assert "last shown: asleep (count 0, review 0), " in report
    monkeypatch.setattr(menubar, "APP_VERSION", "9")
    # flib status stays cheap (the source is not regenerated); doctor and --status check.
    status = runner.invoke(app, ["status", "-c", str(config_file)])
    assert "Menu bar: shown" in status.stdout
    shown_status = runner.invoke(app, ["menu", "--status"])
    assert "the menu bar app is out of date; `flib menu` fixes it." in shown_status.stdout
    assert "app: the menu bar app is out of date" in build_report(Options(config_path=config_file))
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "print")
    found = menubar.summary()
    assert found.installed and not found.loaded and not found.running


def test_status_without_the_item_says_nothing_about_it(config_file: Path) -> None:
    status = runner.invoke(app, ["status", "-c", str(config_file)])
    assert "Menu bar" not in status.stdout
    report = build_report(Options(config_path=config_file))
    assert "== Menu bar ==\ninstalled: no\n" in report


def test_status_lines_for_every_state() -> None:
    assert menubar.status_line(menubar.Summary(False)) is None
    assert "not loaded" in (menubar.status_line(menubar.Summary(True)) or "")
    unset = menubar.Summary(True, True, True, "flib menu was not set up completely")
    assert "not set up completely" in (menubar.status_line(unset) or "")


def test_an_install_without_its_record_is_reported(installed: Config) -> None:
    (menubar.folder() / menubar.TARGET_NAME).unlink()
    assert menubar.summary().problem == "flib menu was not set up completely"
    assert menubar.refresh() is None


# --- the interface when it already runs ---------------------------------------------------


def test_open_goes_to_the_page_of_the_interface_already_running(
    cfg: Config, fake_browser: Path
) -> None:
    lines: list[str] = []
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 54321)
        assert ui_server.running_port(cfg.database) == 54321
        reason = ui_server.run(cfg, page="review", echo=lines.append)
        assert reason == "running"
        assert calls(fake_browser)[-1] == ["http://127.0.0.1:54321/review"]
        assert "opened its review page in the browser where it runs" in lines[-1]
        # With --no-browser it only says so, as before.
        lines.clear()
        assert ui_server.run(cfg, page="activity", browser=False, echo=lines.append) == "running"
        assert "flib ui is already running" in lines[-1] and len(calls(fake_browser)) == 1
        ui_server.remove_running(cfg.database)
    assert not ui_server.running_path(cfg.database).exists()


@pytest.mark.parametrize(
    "record",
    [
        b"not json",
        b"[]",
        json.dumps({"pid": 1, "port": 54321}).encode(),  # not the holder
        json.dumps({"pid": "me", "port": 54321}).encode(),
        json.dumps({"pid": None, "port": True}).encode(),
    ],
)
def test_a_record_that_does_not_match_the_holder_is_not_believed(
    cfg: Config, fake_browser: Path, record: bytes
) -> None:
    with ui_lock(cfg.database):
        ui_server.running_path(cfg.database).write_bytes(record)
        assert ui_server.running_port(cfg.database) is None
        lines: list[str] = []
        assert ui_server.run(cfg, page="review", echo=lines.append) == "running"
        assert "Use the browser tab it opened" in lines[-1]
    assert calls(fake_browser) == []


def test_open_under_a_name_goes_through_an_opener_file(cfg: Config, fake_browser: Path) -> None:
    """The session's name keeps other servers on loopback from its cookie (#125): it
    never goes on ``open``'s command line, which every account can read with ``ps``."""
    name = ui_server.session_name()
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 54321, name)
        assert ui_server.running(cfg.database) == ui_server.Running(os.getpid(), 54321, name)
        lines: list[str] = []
        assert ui_server.run(cfg, page="review", echo=lines.append) == "running"
        assert "opened its review page in the browser where it runs" in lines[-1]
    [[argument]] = calls(fake_browser)
    assert name not in argument and "http" not in argument
    opener = Path(argument)
    assert opener.name == ui_server.HANDOFF_NAME
    assert opener.parent.parent == ui_server.handoff_root()
    # Named after the server it opens, which removes it when it ends.
    assert opener.parent.name.startswith(f"{ui_server.HANDOFF_PREFIX}{os.getpid()}-")
    assert stat.S_IMODE(opener.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(opener.stat().st_mode) == 0o600
    text = opener.read_text(encoding="utf-8")
    url = f"http://{name}:54321/open?page=review"
    assert f'<meta http-equiv="refresh" content="0; url={url}">' in text
    assert '<meta name="referrer" content="no-referrer">' in text
    assert text.count("http://") == 2  # the refresh and the link, nothing else
    ui_server.sweep_handoffs(ui_server.handoff_root(), mine=True)
    assert not opener.parent.exists()


def test_an_opener_that_cannot_be_opened_is_removed(
    cfg: Config, fake_browser: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_OPEN_FAIL", "1")
    where = ui_server.Running(os.getpid(), 54321, ui_server.session_name())
    assert ui_server.open_running(where, "activity") is not None
    assert list(ui_server.handoff_root().iterdir()) == []
    # One that cannot be written: said, and nothing opened.
    monkeypatch.delenv("FAKE_OPEN_FAIL")
    monkeypatch.setattr(ui_server, "handoff_root", lambda: Path("/nonexistent/T"))
    assert ui_server.open_running(where, "activity") == "FileNotFoundError"
    assert len(calls(fake_browser)) == 1  # the first, failed attempt only


def test_an_opener_is_never_written_through_a_link(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A link planted where the opener goes (``O_EXCL | O_NOFOLLOW``) is refused: nothing
    is written through it, and the folder is removed."""
    victim = tmp_path / "victim"
    victim.write_text("keep", encoding="utf-8")
    real = tempfile.mkdtemp

    def planted(*args: Any, **kwargs: Any) -> str:
        folder = str(real(*args, **kwargs))
        (Path(folder) / ui_server.HANDOFF_NAME).symlink_to(victim)
        return folder

    monkeypatch.setattr(tempfile, "mkdtemp", planted)
    where = ui_server.Running(os.getpid(), 54321, ui_server.session_name())
    with pytest.raises(FileExistsError):
        ui_server.write_opener(where, "review")
    assert victim.read_text(encoding="utf-8") == "keep"
    assert list(ui_server.handoff_root().iterdir()) == []


def test_an_opener_that_cannot_be_written_leaves_no_folder(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> int:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "fdopen", refuse)  # rmtree itself needs os.open
    where = ui_server.Running(os.getpid(), 54321, ui_server.session_name())
    with pytest.raises(PermissionError):
        ui_server.write_opener(where, "activity")
    assert list(ui_server.handoff_root().iterdir()) == []


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        "localhost",
        "x.localhost",
        "flib-" + "A" * 32 + ".localhost",
        "flib-" + "a" * 32 + ".localhost.evil.example",
        "127.0.0.1:80",
        "",
        5,
        None,
    ],
)
def test_a_host_that_is_no_sessions_name_is_not_believed(cfg: Config, host: object) -> None:
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 5)
        private = ui_server.name_path(cfg.database)
        private.write_text(json.dumps({"pid": os.getpid(), "port": 5, "host": host}))
        assert ui_server.running(cfg.database) is None
        ui_server.write_running(cfg.database, 5, "127.0.0.1")
        assert ui_server.running(cfg.database) == ui_server.Running(os.getpid(), 5, "127.0.0.1")


def test_the_name_is_kept_out_of_the_database_folder(cfg: Config) -> None:
    """The database may sit on a volume that ignores ownership (FAT, exFAT,
    ``noowners``), where a 0600 file is every account's: only pid and port go there. The
    name goes in a private record in the account's own 0700 temporary folder, keyed by
    the database's path."""
    name = ui_server.session_name()
    cfg.database.parent.mkdir(parents=True, exist_ok=True)
    ui_server.write_running(cfg.database, 4242, name)
    beside = ui_server.running_path(cfg.database).read_text(encoding="utf-8")
    assert json.loads(beside) == {"pid": os.getpid(), "port": 4242}
    assert name not in beside
    assert all(
        name not in p.read_text("utf-8") for p in cfg.database.parent.iterdir() if p.is_file()
    )
    private = ui_server.name_path(cfg.database)
    assert private.parent == ui_server.handoff_root()
    assert private.name.startswith(ui_server.NAME_PREFIX) and private.suffix == ".json"
    assert str(cfg.database) not in private.name  # a hash, not the path
    assert stat.S_IMODE(private.stat().st_mode) == 0o600
    assert json.loads(private.read_text("utf-8")) == {
        "pid": os.getpid(),
        "port": 4242,
        "host": name,
    }
    other = cfg.database.with_name("other.db")
    assert ui_server.name_path(other) != private
    ui_server.remove_running(cfg.database)
    assert not private.exists() and not ui_server.running_path(cfg.database).exists()


def test_a_host_next_to_the_database_is_never_taken(cfg: Config, fake_browser: Path) -> None:
    """Another account that takes the lock on such a volume could write the record next
    to the database: a host there never steers the browser. Without this account's own
    private record nothing is opened, and flib ui says why."""
    planted = ui_server.session_name()
    with ui_lock(cfg.database):
        record = {"pid": os.getpid(), "port": 54321, "host": planted}
        ui_server.running_path(cfg.database).write_text(json.dumps(record))
        assert ui_server.running_port(cfg.database) == 54321  # the port is believed
        assert ui_server.running(cfg.database) is None  # but no address
        lines: list[str] = []
        assert ui_server.run(cfg, page="review", echo=lines.append) == "running"
        assert lines[0] == t(ui_server.UNCONFIRMED)
        assert "Use the browser tab it opened" in lines[-1]
    assert calls(fake_browser) == []


@pytest.mark.parametrize("problem", ["other pid", "other port", "readable", "link", "large"])
def test_a_private_record_that_does_not_match_is_not_believed(
    cfg: Config, tmp_path: Path, problem: str
) -> None:
    name = ui_server.session_name()
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 54321, name)
        assert ui_server.running(cfg.database) == ui_server.Running(os.getpid(), 54321, name)
        private = ui_server.name_path(cfg.database)
        data = {"pid": os.getpid(), "port": 54321, "host": name}
        if problem == "other pid":
            private.write_text(json.dumps(data | {"pid": os.getppid()}))
        elif problem == "other port":
            private.write_text(json.dumps(data | {"port": 54322}))
        elif problem == "readable":
            private.chmod(0o644)
        elif problem == "link":
            target = tmp_path / "elsewhere.json"
            target.write_text(json.dumps(data))
            target.chmod(0o600)
            private.unlink()
            private.symlink_to(target)
        else:  # valid JSON, one byte past the limit (a longer one would not parse cut)
            text = json.dumps(data | {"pad": ""})
            text = json.dumps(data | {"pad": "x" * (ui_server.MAX_RECORD + 1 - len(text))})
            assert len(text) == ui_server.MAX_RECORD + 1
            private.write_text(text)
        assert ui_server.running(cfg.database) is None


def test_private_records_of_a_flib_ui_that_is_gone_are_swept(
    loopback_network: None, cfg: Config, tmp_path: Path
) -> None:
    root = ui_server.handoff_root()
    gone = 2**22 + 12345  # a process id no process has
    stale = root / f"{ui_server.NAME_PREFIX}{'0' * 32}.json"
    stale.write_text(json.dumps({"pid": gone, "port": 5, "host": "127.0.0.1"}))
    broken = root / f"{ui_server.NAME_PREFIX}{'1' * 32}.json"
    broken.write_text("not json")
    alive = root / f"{ui_server.NAME_PREFIX}{'2' * 32}.json"
    alive.write_text(json.dumps({"pid": os.getppid(), "port": 5, "host": "127.0.0.1"}))
    for path in (stale, broken, alive):
        path.chmod(0o600)
    other = root / "something-else.json"
    other.write_text("{}")
    ui_server.sweep_names(root)
    assert not stale.exists() and not broken.exists()
    assert alive.exists() and other.exists()


def test_a_port_out_of_range_is_not_believed(cfg: Config) -> None:
    with ui_lock(cfg.database):
        record = {"pid": os.getpid(), "port": 70000}
        ui_server.running_path(cfg.database).write_text(json.dumps(record))
        assert ui_server.running_port(cfg.database) is None


def test_a_browser_that_cannot_be_opened_falls_back_to_the_message(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_OPEN_FAIL", "1")
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 54321)
        lines: list[str] = []
        assert ui_server.run(cfg, page="review", echo=lines.append) == "running"
        assert "Use the browser tab it opened" in lines[-1]


def test_another_servers_record_is_left_alone(cfg: Config) -> None:
    path = ui_server.running_path(cfg.database)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": 1, "port": 5}))
    ui_server.remove_running(cfg.database)
    assert path.exists()


def test_install_script_refreshes_the_item() -> None:
    script = (Path(__file__).parents[2] / "scripts" / "install.sh").read_text(encoding="utf-8")
    assert '"$agents.menu.plist"' in script and "menu --refresh" in script
    assert scheduler.MENU_LABEL == scheduler.LABEL + ".menu"  # what "$agents.menu" names


# --- more of #132 ---------------------------------------------------------------


def test_a_failed_install_leaves_no_target_and_no_writes(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, cfg: Config
) -> None:
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "bootstrap")
    result = runner.invoke(app, ["menu", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "the menu bar item is not installed" in result.stderr
    assert not menubar.installed() and menubar.read_target() is None
    monkeypatch.delenv("FAKE_LAUNCHD_FAIL")
    if menubar.state_path().exists():
        menubar.state_path().unlink()
    with instance_lock(cfg.database):
        pass
    assert not menubar.state_path().exists()  # nothing installed: nothing written


def test_a_failed_reinstall_never_mixes_two_configurations(
    installed: Config, tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = menubar.read_target()
    other = write_config(tmp_path, downloads)
    monkeypatch.setenv("FAKE_NOTIFIER_FAIL", "osacompile")  # B's build fails
    result = runner.invoke(app, ["menu", "-c", str(other)])
    assert result.exit_code == 1
    assert first is not None
    assert menubar.read_target() == first and menubar.installed()
    assert menubar.problem(first.config) is None  # A's app untouched


def test_a_reinstall_launchd_refuses_puts_the_working_item_back(
    installed: Config,
    config_file: Path,
    tmp_path: Path,
    downloads: Path,
    fake_launchd: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = menubar.read_target()
    assert first is not None
    plist_before = scheduler.read_agent(scheduler.MENU_LABEL)
    other = write_config(tmp_path, downloads)
    real = scheduler.install_agent
    calls_made: list[dict[str, object]] = []

    def refuse_b(label: str, data: dict[str, object]) -> Path:
        calls_made.append(data)
        if len(calls_made) == 1:
            raise scheduler.ScheduleError("launchctl could not load it: simulated")
        return real(label, data)

    monkeypatch.setattr(scheduler, "install_agent", refuse_b)
    result = runner.invoke(app, ["menu", "-c", str(other)])
    assert result.exit_code == 1
    assert f"the menu bar item for {first.config} is back as it was" in result.stderr
    # A again: its record, its agent (loaded), its app (built for A, not B).
    assert menubar.read_target() == first
    assert scheduler.read_agent(scheduler.MENU_LABEL) == plist_before
    assert scheduler.MENU_LABEL in loaded(fake_launchd)
    assert menubar.problem(first.config) is None
    assert menubar.problem(other.resolve()) == "the menu bar app is out of date"
    leftovers = [p.name for p in menubar.app_path().parent.iterdir() if p.name.startswith(".")]
    assert leftovers == []


def test_a_reinstall_that_cannot_reload_the_old_item_says_so(
    installed: Config, tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = write_config(tmp_path, downloads)
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "bootstrap")  # B and then A refused
    result = runner.invoke(app, ["menu", "-c", str(other)])
    assert result.exit_code == 1
    assert "the menu bar item that was there could not be loaded again" in result.stderr
    assert menubar.problem(menubar.read_target().config) is None  # type: ignore[union-attr]


def test_a_record_without_the_agent_writes_nothing(config_file: Path, cfg: Config) -> None:
    menubar.write_private(
        menubar.folder() / menubar.TARGET_NAME,
        json.dumps({"config": str(config_file), "database": str(cfg.database)}).encode(),
    )
    menubar_state.note_problem(cfg.database, "run_failed")
    assert menubar_state.read_problem() is None  # no agent: not installed
    with instance_lock(cfg.database):
        pass
    menubar_state.changed()
    assert not menubar.state_path().exists()


def test_summary_never_raises_on_a_hostile_seen_file(installed: Config) -> None:
    seen = menubar.folder() / menubar.SEEN_NAME
    for raw in (b"[" * 3000 + b"]" * 3000, b'{"pid": 1e999}', b"\xff\xfe", b"{" * 5000):
        menubar.write_private(seen, raw)
        assert menubar.read_seen() is None
        found = menubar.summary(full=True)
        assert found.installed and found.seen is None and found.problem is None
    big = json.dumps({"pid": 5, "line": "x" * 20000}).encode()
    menubar.write_private(seen, big)
    assert menubar.read_seen() is None  # more than it ever reads
    (menubar.folder() / menubar.TARGET_NAME).write_bytes(b"[" * 5000)
    assert menubar.summary().problem == "flib menu was not set up completely"


def test_summary_never_raises_at_all(installed: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> None:
        raise RecursionError

    monkeypatch.setattr(menubar, "read_target", boom)
    found = menubar.summary()
    assert found.installed and found.problem == "its state cannot be read (RecursionError)"
    status = runner.invoke(app, ["menu", "--status"])
    assert status.exit_code == 0


def test_status_asks_launchd_once(installed: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, ...]] = []
    real = scheduler._launchctl

    def counting(*args: str) -> Any:
        asked.append(args)
        return real(*args)

    monkeypatch.setattr(scheduler, "_launchctl", counting)
    monkeypatch.setattr(menubar, "source_for", lambda config: pytest.fail("regenerated"))
    menubar.summary()
    assert len(asked) == 1


def test_a_linked_menu_folder_is_never_written_through(installed: Config, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.rmtree(menubar.folder())
    menubar.folder().symlink_to(elsewhere)
    with pytest.raises(OSError, match="not a folder of this user's"):
        menubar.write_private(menubar.state_path(), b"x")
    menubar_state.changed()  # swallowed
    assert list(elsewhere.iterdir()) == []
    assert runner.invoke(app, ["menu", "--remove"]).exit_code == 0
    assert not menubar.folder().is_symlink() and not menubar.folder().exists()
    assert elsewhere.is_dir()  # the link went, not what it points to


def test_a_partial_removal_says_what_is_left(
    installed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = menubar._delete

    def stuck(path: Path) -> bool:
        if path == menubar.folder():
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(menubar, "_delete", stuck)
    result = runner.invoke(app, ["menu", "--remove"])
    assert result.exit_code == 1 and result.exception is not None
    assert isinstance(result.exception, SystemExit)  # said, not a traceback
    assert "could not remove" in result.stderr and "Permission denied" in result.stderr
    assert not menubar.installed() and not menubar.app_path().exists()  # the rest went


def test_an_app_path_that_is_a_link_is_unlinked(installed: Config, tmp_path: Path) -> None:
    elsewhere = tmp_path / "real.app"
    elsewhere.mkdir()
    shutil.rmtree(menubar.app_path())
    menubar.app_path().symlink_to(elsewhere)
    assert menubar.remove() is True
    assert elsewhere.is_dir() and not menubar.app_path().is_symlink()


def test_the_settings_page_says_whether_it_is_installed(config_file: Path) -> None:
    from file_librarian.ui import settings

    assert "`flib menu` puts the cat in the menu bar" in settings.menu_bar_note()
    assert runner.invoke(app, ["menu", "-c", str(config_file)]).exit_code == 0
    assert "`flib menu --remove` takes the cat out" in settings.menu_bar_note()


def test_a_page_not_in_the_table_never_reaches_an_address(cfg: Config, fake_browser: Path) -> None:
    with ui_lock(cfg.database):
        ui_server.write_running(cfg.database, 54321)
        for page in ("../../etc", "launch?token=abc", "review/accept?id=1", "Review"):
            with pytest.raises(ui_server.UiError, match="no page"):
                ui_server.run(cfg, page=page, echo=lambda line: None)
    assert calls(fake_browser) == []
    assert {page: f"/{page}" for page in ui_server.PAGES} == ui_server.PAGE_PATHS


def test_flib_ui_open_is_a_fixed_choice(config_file: Path, fake_browser: Path) -> None:
    result = runner.invoke(app, ["ui", "--open", "../../etc", "-c", str(config_file)])
    assert result.exit_code == 2
    assert calls(fake_browser) == []


def test_a_boolean_port_is_not_believed_even_from_the_holder(cfg: Config) -> None:
    with ui_lock(cfg.database):
        record = {"pid": os.getpid(), "port": True}
        ui_server.running_path(cfg.database).write_text(json.dumps(record))
        assert ui_server.running_port(cfg.database) is None
        record = {"pid": os.getpid(), "port": 5}
        ui_server.running_path(cfg.database).write_text(json.dumps(record))
        assert ui_server.running_port(cfg.database) == 5


def test_the_running_record_is_private_and_never_follows_a_link(
    cfg: Config, tmp_path: Path
) -> None:
    cfg.database.parent.mkdir(parents=True, exist_ok=True)
    ui_server.write_running(cfg.database, 4242)
    path = ui_server.running_path(cfg.database)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.unlink()
    victim = tmp_path / "victim"
    victim.write_text("keep")
    tmp = path.with_name(f".{ui_server.RUNNING_NAME}.{os.getpid()}")
    tmp.symlink_to(victim)
    ui_server.write_running(cfg.database, 4242)
    assert victim.read_text() == "keep"
    assert not path.exists()


def test_a_removal_goes_on_after_a_step_that_failed(
    installed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = menubar._delete

    def stuck(path: Path) -> bool:
        if path == menubar.app_path():
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(menubar, "_delete", stuck)
    with pytest.raises(menubar.MenuError, match=r"file-librarian-menu\.app"):
        menubar.remove()
    assert not menubar.installed() and not menubar.folder().exists()


# --- and more of #132 -------------------------------------------------------


def test_a_killed_run_is_healed_by_a_look(
    installed: Config, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A run that died under SIGKILL: its pid is in the lock file, its "running" in the state.
    lock_file = lock.lock_path(installed.database)
    lock_file.write_text("99999999")
    view = menubar_state.View(poses.Pose.BUSY, 0, "Organizing" + ELLIPSIS, "", 0, True)
    menubar.write_private(menubar.state_path(), view.to_json())
    assert shown()["running"] is True
    result = runner.invoke(app, ["status", "-c", str(config_file)])
    assert result.exit_code == 0
    assert shown()["running"] is False and shown()["pose"] == "asleep"
    # The interface's status asks the same way.
    menubar.write_private(menubar.state_path(), view.to_json())
    from file_librarian.ui import api

    api.status(installed)
    assert shown()["running"] is False


def test_organize_now_heals_a_killed_run(installed: Config, config_file: Path) -> None:
    view = menubar_state.View(poses.Pose.BUSY, 0, "Organizing" + ELLIPSIS, "", 0, True)
    menubar.write_private(menubar.state_path(), view.to_json())
    result = runner.invoke(app, ["menu", "--organize", "-c", str(config_file)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert shown()["running"] is False


def test_a_look_shows_an_agent_that_is_not_loaded(
    installed: Config, config_file: Path, fake_launchd: Path
) -> None:
    assert runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"]).exit_code == 0
    assert shown()["next"].startswith("Next run ")
    agents = loaded(fake_launchd)
    del agents[scheduler.LABEL]  # launchd lost it (a reboot, a bootout by hand)
    fake_launchd.write_text(json.dumps(agents))
    with instance_lock(installed.database):
        pass
    assert shown()["next"].startswith("Next run ")  # the hot path does not ask launchd
    runner.invoke(app, ["status", "-c", str(config_file)])
    assert shown()["next"] == "Schedule not active (`flib schedule`)"
    runner.invoke(app, ["schedule", "-c", str(config_file), "--no-check"])
    assert shown()["next"].startswith("Next run ")


def test_a_look_at_another_library_leaves_the_item_alone(installed: Config, tmp_path: Path) -> None:
    from tests._helpers import fake_config

    before = menubar.state_path().read_bytes()
    other = fake_config(tmp_path / "elsewhere", database=str(tmp_path / "other.db"))
    from file_librarian import status as st_mod

    st_mod.collect(other)
    assert menubar.state_path().read_bytes() == before


def test_texts_lose_quotes_backslashes_and_what_is_not_printable() -> None:
    line = 'a"b\\c\x07d' + chr(0x200E) + "e" + chr(0xD800) + "f"
    data = json.loads(menubar_state.View(poses.Pose.ASLEEP, 0, line, "", 0, False).to_json())
    assert data["line"] == "a'b'cdef"
    raw = menubar_state.View(poses.Pose.ASLEEP, 0, line, "", 0, False).to_json()
    assert menubar.sanitize(raw)["line"] == "a'b'cdef"
