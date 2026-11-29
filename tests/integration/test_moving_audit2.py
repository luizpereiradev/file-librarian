"""Second security audit, moving: a folder swapped above an input, and a cross-volume
undo raced by another account (M8, L12). Synthetic data, offline fake provider,
temporary folders. Another account is simulated by permissions (a folder others can
write to) or by a stat that names another owner.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import fsops, pipeline, undo
from file_librarian.cli import app
from file_librarian.db.store import Store
from file_librarian.fsops import CrossVolumeError, changeable_above
from file_librarian.providers.fake import FakeProvider
from file_librarian.scanner import ScanError, input_folder_risk
from file_librarian.undo import undo_run
from tests._helpers import answer, fake_config, put, write_config

PLIST = b"<plist>from the other account</plist>"


# --- M8: a folder above an input that another account can swap --------------------------


def _team_layout(fake_home: Path, shared_mode: int) -> tuple[Path, Path, Path]:
    shared = fake_home / "Shared"
    team = shared / "team"
    (team / "Documents").mkdir(parents=True)
    shared.chmod(shared_mode)
    private = fake_home / "victim"
    (private / "Documents").mkdir(parents=True)
    put(private / "Documents", "tax-return.pdf", b"%PDF private")
    return shared, team, private


def test_an_input_reached_through_a_folder_others_can_swap_is_not_read(fake_home: Path) -> None:
    """The PoC: ``team`` sits in a folder every account can write to, so another one
    can replace it with a link to a private folder of yours. flib reads nothing there,
    before or after the swap, and says which folder is the trouble."""
    shared, team, private = _team_layout(fake_home, 0o777)
    try:
        cfg = fake_config(team / "Documents", output_root=str(fake_home / "Lib"))
        (team / "Documents").rmdir()
        team.rmdir()
        team.symlink_to(private)  # the other account's folder, now a link
        provider = FakeProvider(default=answer("Other"))
        with pytest.raises(ScanError, match=r"reached through .*team"):
            pipeline.run(cfg, provider, simulate=False)
        assert (private / "Documents" / "tax-return.pdf").exists()
        assert provider.calls == []
        assert changeable_above(team / "Documents") == team
        assert input_folder_risk(team / "Documents") == "above"
    finally:
        shared.chmod(0o755)


def test_a_sticky_shared_folder_above_an_input_is_fine(fake_home: Path) -> None:
    """``/Users/Shared`` is world-writable but sticky: others cannot rename what is not
    theirs, so a folder of yours in it cannot be swapped."""
    shared, team, _ = _team_layout(fake_home, 0o1777)
    try:
        put(team / "Documents", "notes.txt", b"shared notes")
        cfg = fake_config(team / "Documents", output_root=str(fake_home / "Lib"))
        assert changeable_above(team / "Documents") is None
        pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
        assert not (team / "Documents" / "notes.txt").exists()  # filed
    finally:
        shared.chmod(0o755)


def test_a_folder_above_owned_by_another_account_is_named(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    team = fake_home / "Volumes" / "Team" / "them"
    (team / "Documents").mkdir(parents=True)
    real_lstat = os.lstat

    def lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        st = real_lstat(path, *args, **kwargs)  # type: ignore[arg-type]
        if Path(str(path)) == team:
            fields = list(st)
            fields[4] = os.getuid() + 1  # st_uid: another account's
            return os.stat_result(fields)
        return st

    monkeypatch.setattr(os, "lstat", lstat)
    assert changeable_above(team / "Documents") == team


def test_the_temporary_and_home_folders_tests_use_are_fine(fake_home: Path) -> None:
    assert changeable_above(fake_home / "Downloads") is None


def test_on_a_volume_that_keeps_no_owners_the_modes_are_not_judged(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A FAT or exFAT drive shows every folder as 777 and yours: an input two levels down
    is read, since owners and modes there mean nothing (the docs say so)."""
    drive = fake_home / "USB"
    (drive / "scans" / "inbox").mkdir(parents=True)
    drive.chmod(0o777)
    (drive / "scans").chmod(0o777)
    try:
        inbox = drive / "scans" / "inbox"
        assert changeable_above(inbox) == drive / "scans"  # as a normal volume would say
        monkeypatch.setattr(
            fsops, "ignores_ownership", lambda path: Path(path).is_relative_to(drive)
        )
        assert fsops.check_above(inbox) is None
    finally:
        (drive / "scans").chmod(0o755)
        drive.chmod(0o755)


def test_a_folder_on_the_way_that_is_missing_cannot_be_checked(fake_home: Path) -> None:
    gone = fake_home / "Volumes" / "Unplugged" / "Inbox"
    assert fsops.check_above(gone) == (fake_home / "Volumes", "unverifiable")
    cfg = fake_config(gone, output_root=str(fake_home / "Lib"))
    with pytest.raises(ScanError, match="cannot be checked"):
        pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)


def test_this_mac_s_own_volume_keeps_owners() -> None:
    assert not fsops.ignores_ownership(Path("/"))


def test_check_config_names_the_folder(fake_home: Path) -> None:
    shared, team, _ = _team_layout(fake_home, 0o777)
    try:
        path = write_config(fake_home, team / "Documents")
        result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
        assert "is reached through" in result.output
        assert str(team) in result.output
    finally:
        shared.chmod(0o755)


# --- L12: a cross-volume undo goes into the folder it checked --------------------------


def _filed_from_shared(fake_home: Path) -> tuple[Path, Path, object]:
    shared = fake_home / "Shared" / "Inbox"
    shared.mkdir(parents=True)
    private = fake_home / "Library" / "LaunchAgents"
    private.mkdir(parents=True)
    cfg = fake_config(shared, output_root=str(fake_home / "Lib"))
    put(shared, "com.example.agent.plist", PLIST)
    pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
    assert not (shared / "com.example.agent.plist").exists()
    return shared, private, cfg


def _exdev(*_a: object, **_k: object) -> None:  # the library on another volume
    raise CrossVolumeError(18, "cross-device", "x")


def test_a_swap_right_after_the_check_sends_nothing_to_the_link(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PoC: the other account wins the race just after the re-check. The copy goes
    only through a descriptor of the checked folder, which is now a link: refused."""
    shared, private, cfg = _filed_from_shared(fake_home)
    real_check = undo.folder_problem
    calls = {"n": 0}

    def check_then_swap(op):  # type: ignore[no-untyped-def]
        result = real_check(op)
        calls["n"] += 1
        if calls["n"] == 2:  # the re-check after EXDEV
            shared.rename(shared.with_name("Inbox.real"))
            shared.symlink_to(private)
        return result

    monkeypatch.setattr(undo, "move_into", _exdev)
    monkeypatch.setattr(undo, "folder_problem", check_then_swap)
    with Store.open(cfg.database) as store:  # type: ignore[attr-defined]
        report = undo_run(store, config=cfg)  # type: ignore[arg-type]
    assert not report.restored
    assert list(private.iterdir()) == []


def test_a_swap_while_the_copy_is_made_leaves_the_private_folder_alone(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Swapped once the folder was opened and the staging folder made in it: the copy
    written by path cannot reach the private folder, and nothing is placed there."""
    shared, private, cfg = _filed_from_shared(fake_home)
    real_copy = fsops._copyfile

    def swap_then_copy(src: Path, dst: Path) -> None:
        shared.rename(shared.with_name("Inbox.real"))
        shared.symlink_to(private)
        real_copy(src, dst)

    monkeypatch.setattr(undo, "move_into", _exdev)
    monkeypatch.setattr(fsops, "_copyfile", swap_then_copy)
    with Store.open(cfg.database) as store:  # type: ignore[attr-defined]
        report = undo_run(store, config=cfg)  # type: ignore[arg-type]
    assert not report.restored
    assert list(private.iterdir()) == []
    assert [p.name for p in shared.with_name("Inbox.real").iterdir()] == []  # stage removed


def test_a_cross_volume_undo_with_no_swap_puts_the_file_back(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared, _, cfg = _filed_from_shared(fake_home)
    monkeypatch.setattr(undo, "move_into", _exdev)
    with Store.open(cfg.database) as store:  # type: ignore[attr-defined]
        report = undo_run(store, config=cfg)  # type: ignore[arg-type]
    assert report.restored
    assert (shared / "com.example.agent.plist").read_bytes() == PLIST
    assert sorted(p.name for p in shared.iterdir()) == ["com.example.agent.plist"]
