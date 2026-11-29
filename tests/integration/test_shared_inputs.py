"""Input folders another account can change, and other attacker-chosen paths.

From a security review: an input folder owned by another account (a shared scans
folder they made) can be swapped, after a run, for a symlink to a private folder
of yours; a downloaded folder can be taken for an issuer folder; a model's issuer
can end in ``.app``; a huge file can hold every run; and a name flib set aside to
delete can be swapped for one of your folders. Each test asserts the safe outcome.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import executor, fsops, pipeline
from file_librarian.cli import app
from file_librarian.config import (
    Config,
    load_config,
    package_names,
    parse_config,
    plain_folder_name,
)
from file_librarian.db.store import Store
from file_librarian.doctor import Options, build_report
from file_librarian.executor import recover
from file_librarian.hashing import file_sha256
from file_librarian.models import CopyPhase, FileStatus, OperationStatus
from file_librarian.naming import issuer_folder_name
from file_librarian.providers.fake import FakeProvider
from file_librarian.scanner import (
    LINKS_KEY,
    LinkPins,
    ScanError,
    SkipReason,
    input_folder_risk,
    scan,
)
from file_librarian.ui.server import Ui
from file_librarian.undo import skip_reason, undo_run
from tests._helpers import UiClient, answer, fake_config, make_old, put, row_for

MAY = date(2024, 5, 1)


def _shared_run(home: Path) -> tuple[Path, Path, Config]:
    """A run that files a plist from a "shared" input folder, which then becomes a link."""
    shared = home / "Shared" / "Inbox"
    shared.mkdir(parents=True)
    private = home / "Library" / "LaunchAgents"
    private.mkdir(parents=True)
    cfg = fake_config(shared, output_root=str(home / "Lib"))
    put(shared, "com.example.agent.plist", b"<plist>attacker</plist>")
    pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
    assert not (shared / "com.example.agent.plist").exists()
    shared.rmdir()  # its owner (another account) may replace it with a link
    shared.symlink_to(private)
    return shared, private, cfg


# --- A1: undo never writes through an input folder swapped for a link -------------------


def test_undo_never_writes_through_an_input_folder_swapped_for_a_symlink(
    fake_home: Path,
) -> None:
    _shared, private, cfg = _shared_run(fake_home)
    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "symbolic link" in report.skipped[0][1]
    assert list(private.iterdir()) == []
    # The file stays in the library, and the move can still be undone later.
    assert row_for(cfg, "com.example.agent.plist").current_path.exists()


def test_undo_refuses_an_input_folder_replaced_by_another_folder(downloads: Path) -> None:
    cfg = fake_config(downloads, output_root=str(downloads.parent / "Lib"))
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    downloads.rename(downloads.with_name("Downloads-old"))
    downloads.mkdir()  # same path, another folder
    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "replaced since the move" in report.skipped[0][1]
    assert list(downloads.iterdir()) == []


def test_the_move_journals_the_folder_it_took_the_item_from(downloads: Path) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    with Store.open(cfg.database) as store:
        (op,) = store.operations()
    st = downloads.stat()
    assert op.src_parent == (st.st_dev, st.st_ino)


def test_an_old_journal_row_still_undoes_into_a_real_folder_of_yours(downloads: Path) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        report = undo_run(store, config=cfg)
    assert [src.name for _, src in report.restored] == ["a.pdf"]
    assert (downloads / "a.pdf").read_bytes() == b"mine"


def test_an_old_journal_row_refuses_a_symlinked_folder(fake_home: Path) -> None:
    _shared, private, cfg = _shared_run(fake_home)
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        (op,) = store.operations()
        assert "symbolic link" in (skip_reason(store, op, cfg) or "")
        report = undo_run(store, config=cfg)
    assert report.restored == [] and list(private.iterdir()) == []


def test_an_old_journal_row_refuses_a_folder_of_another_account(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    monkeypatch.setattr(os, "getuid", lambda: downloads.stat().st_uid + 1)
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "another account" in report.skipped[0][1]


def test_undo_goes_into_the_folder_it_checked_even_if_swapped_meanwhile(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The swap happens between the check and the rename: the rename goes through the
    descriptor of the folder that was checked, which refuses it, never the link."""
    shared = fake_home / "Shared" / "Inbox"
    shared.mkdir(parents=True)
    private = fake_home / "Private"
    private.mkdir()
    cfg = fake_config(shared, output_root=str(fake_home / "Lib"))
    put(shared, "a.pdf", b"theirs")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    real_open = fsops.open_folder

    def swapped(path: Path) -> int:
        shared.rename(fake_home / "Shared" / "Inbox-old")
        shared.symlink_to(private)
        return real_open(path)

    monkeypatch.setattr("file_librarian.undo.open_folder", swapped)
    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert list(private.iterdir()) == []


# --- A2: a symlinked input folder is never read -------------------------------------------


def _untrusted_link(home: Path, target: Path) -> Path:
    """A link in a folder other accounts can write to: they could have made or changed it."""
    shared = home / "Shared"
    shared.mkdir(exist_ok=True)
    shared.chmod(0o777)
    link = shared / "Inbox"
    link.symlink_to(target)
    return link


def test_a_symlinked_input_folder_is_never_read(fake_home: Path) -> None:
    private = fake_home / "Private"
    put(private, "diary.txt", b"private")
    link = _untrusted_link(fake_home, private)
    other = fake_home / "Other"
    put(other, "a.pdf", b"one")
    cfg = fake_config(output_root=str(fake_home / "Lib"), inputs=[str(link), str(other)])
    result = scan(cfg, lambda _sha: None)
    assert [c.path.name for c in result.candidates] == ["a.pdf"]
    assert (link, SkipReason.INPUT_UNREADABLE) in result.skipped
    assert link not in result.inputs and other in result.inputs
    outcome = pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert outcome.report is not None
    assert (private / "diary.txt").read_bytes() == b"private"


def test_a_symlinked_only_input_says_what_to_configure(fake_home: Path) -> None:
    private = fake_home / "Private"
    put(private, "diary.txt", b"private")
    link = _untrusted_link(fake_home, private)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    with pytest.raises(Exception, match="symbolic link") as caught:
        scan(cfg, lambda _sha: None)
    assert str(private) in str(caught.value)


def test_a_move_is_refused_when_the_input_folder_changed_since_the_scan(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"mine")
    real = executor.execute

    def swap_then_execute(*args: object, **kwargs: object) -> object:
        old = downloads.with_name("Downloads-old")
        downloads.rename(old)
        downloads.mkdir()
        (old / "a.pdf").rename(downloads / "a.pdf")  # same file, another folder
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("file_librarian.pipeline.execute", swap_then_execute)
    outcome = pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert outcome.report is not None
    (item,) = outcome.report.items
    assert item.status is FileStatus.SKIPPED and "input folder was replaced" in item.note
    assert (downloads / "a.pdf").exists()


def test_input_folder_risks(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mine = fake_home / "Mine"
    mine.mkdir(mode=0o700)
    assert input_folder_risk(mine) is None
    shared = fake_home / "Shared"
    shared.mkdir()
    shared.chmod(0o777)
    assert input_folder_risk(shared) == "others_write"
    link = fake_home / "Link"
    link.symlink_to(mine)
    assert input_folder_risk(link) is None  # your own link, in a folder of yours
    assert input_folder_risk(_untrusted_link(fake_home, mine)) == "link"
    assert input_folder_risk(fake_home / "missing") is None
    monkeypatch.setattr(os, "getuid", lambda: mine.stat().st_uid + 1)
    # Every folder on the way is now another account's too: that comes first (audit 2, M8).
    assert input_folder_risk(mine) == "above"
    monkeypatch.setattr("file_librarian.scanner.changeable_above", lambda _folder: None)
    assert input_folder_risk(mine) == "other_owner"


# --- A3: the trash is deleted only while it is what flib set aside ------------------------


@pytest.mark.usefixtures("cross_volume")
def test_a_folder_swapped_in_for_the_trash_is_never_deleted(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"attacker file")
    victim = downloads / ".owner-folder"  # hidden, so the scanner leaves it alone
    put(victim, "taxes.pdf", b"owner's only copy")
    real = fsops.remove_tree

    def racing(path: Path, expected: tuple[int, int] | None = None) -> None:
        if path.name.endswith(".delete") and victim.exists():
            path.rename(downloads / ".flib-moved-away")  # another account moves the trash
            victim.rename(path)  # and puts the owner's folder in its place
        real(path, expected)

    monkeypatch.setattr(fsops, "remove_tree", racing)
    outcome = pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert outcome.report is not None
    (item,) = outcome.report.items
    assert item.status is FileStatus.ORGANIZED  # the copy is in place
    assert item.warning is not None and "could not be removed" in item.warning
    assert next(downloads.rglob("taxes.pdf")).read_bytes() == b"owner's only copy"


@pytest.mark.usefixtures("cross_volume")
def test_recovery_deletes_a_trash_entry_only_with_its_journaled_identity(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"mine")
    real = fsops.remove_tree

    def crash(path: Path, expected: tuple[int, int] | None = None) -> None:
        if path.name.endswith(".delete"):
            raise KeyboardInterrupt  # cut off once the source is moved aside
        real(path, expected)

    with monkeypatch.context() as m:
        m.setattr(fsops, "remove_tree", crash)
        with pytest.raises(KeyboardInterrupt):
            pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    trash = downloads / ".flib-1-k.delete"
    assert trash.exists()
    with Store.open(cfg.database) as store:
        (op,) = store.operations()
        assert op.copy_phase is CopyPhase.PLACED and op.copy_item is not None
    # Someone puts another file in its place: recovery leaves it alone.
    trash.unlink()
    put(downloads, ".flib-1-k.delete", b"someone else's")
    with Store.open(cfg.database) as store:
        recover(store, cfg)
        (op,) = store.operations()
    assert op.status is OperationStatus.DONE
    assert trash.read_bytes() == b"someone else's"


def test_resume_keeps_a_trash_entry_with_no_journaled_identity(tmp_path: Path) -> None:
    done = put(tmp_path, "lib/a.pdf", b"mine")
    trash = put(tmp_path, ".flib-7-k.delete", b"mine")
    result = fsops.resume_copy(
        tmp_path / "a.pdf",
        done,
        key="7-k",
        phase=CopyPhase.PLACED,
        expected=file_sha256(done),
        journal=lambda _phase, _dst: None,
    )
    assert result == done and trash.read_bytes() == b"mine"


def test_remove_tree_refuses_another_entry_under_the_name(tmp_path: Path) -> None:
    first = put(tmp_path, "x/inside.txt", b"one").parent
    identity = fsops.entry_identity(first)
    assert identity is not None
    first.rename(tmp_path / "y")
    put(tmp_path, "x/other.txt", b"two")
    with pytest.raises(OSError, match="not the item"):
        fsops.remove_tree(tmp_path / "x", identity)
    assert (tmp_path / "x" / "other.txt").exists()


def test_a_stale_stage_with_something_else_in_it_is_left_alone(tmp_path: Path) -> None:
    stage = put(tmp_path, "lib/.flib-7-k.copy/item", b"copy").parent
    put(stage, "taxes.pdf", b"not flib's")
    source = put(tmp_path, "a.pdf", b"mine")
    result = fsops.resume_copy(
        source,
        tmp_path / "lib" / "a.pdf",
        key="7-k",
        phase=CopyPhase.COPYING,
        expected="0" * 64,
        journal=lambda _phase, _dst: None,
    )
    assert result is None and (stage / "taxes.pdf").exists()


# --- A4: a downloaded folder is never an issuer folder ------------------------------------


def test_later_files_are_never_filed_inside_a_downloaded_folder(downloads: Path) -> None:
    cfg = fake_config(downloads, categories=[{"name": "Finance", "layout": "{issuer}"}])
    unit = downloads / "Acme"
    unit.mkdir()
    put(unit, "x.txt", b"attacker")
    make_old(unit)
    pipeline.run(cfg, FakeProvider({"Acme": answer("Finance")}), simulate=False)
    lib = downloads / "Organized" / "Finance"
    assert (lib / "Acme").is_dir()
    with Store.open(cfg.database) as store:
        first_run = store.last_run_with_operations()

    put(downloads, "invoice.pdf", b"an invoice")
    pipeline.run(
        cfg, FakeProvider({"invoice.pdf": answer("Finance", issuer="Acme Inc.")}), simulate=False
    )
    where = row_for(cfg, "invoice.pdf").current_path
    assert not where.is_relative_to(lib / "Acme")
    assert sorted(p.name for p in (lib / "Acme").iterdir()) == ["x.txt"]
    with Store.open(cfg.database) as store:
        report = undo_run(store, first_run, config=cfg)
    assert [src.name for _, src in report.restored] == ["Acme"]


def test_a_unit_and_a_file_of_one_run_never_share_a_folder(downloads: Path) -> None:
    cfg = fake_config(downloads, categories=[{"name": "Finance", "layout": "{issuer}"}])
    unit = downloads / "Acme"
    unit.mkdir()
    put(unit, "x.txt", b"theirs")
    make_old(unit)
    put(downloads, "invoice.pdf", b"an invoice")
    replies = {"Acme": answer("Finance"), "invoice.pdf": answer("Finance", issuer="Acme")}
    pipeline.run(cfg, FakeProvider(replies), simulate=False)
    lib = downloads / "Organized" / "Finance"
    assert sorted(p.name for p in (lib / "Acme").iterdir()) == ["x.txt"]
    assert not row_for(cfg, "invoice.pdf").current_path.is_relative_to(lib / "Acme")


# --- A5: no folder flib makes ends like a package -----------------------------------------


def test_an_issuer_folder_never_ends_like_a_package(downloads: Path) -> None:
    cfg = fake_config(downloads, categories=[{"name": "Finance", "layout": "{issuer}"}])
    put(downloads, "a.pdf", b"one")
    reply = answer("Finance", issuer="Evil.app", document_date=MAY)
    pipeline.run(cfg, FakeProvider({"a.pdf": reply}), simulate=False)
    where = row_for(cfg, "a.pdf").current_path
    assert where.parent.name == "Evil app"
    assert where.parent.parent.name == "Finance"


@pytest.mark.parametrize(
    ("issuer", "folder"),
    [
        ("Evil.APP", "Evil APP"),
        ("Tools.framework", "Tools framework"),
        ("x.pkg.app", "x.pkg app"),  # ".pkg app" is no package ending
        ("Amazon.com", "Amazon.com"),
        ("Acme Inc.", "Acme Inc"),
    ],
)
def test_package_endings_are_made_plain(issuer: str, folder: str) -> None:
    assert issuer_folder_name(issuer) == folder
    assert plain_folder_name(folder) == folder


@pytest.mark.parametrize(
    ("overrides", "option"),
    [
        ({"categories": [{"name": "Apps.app"}]}, "categories.0.name"),
        ({"review_folder": "Review.bundle"}, "review_folder"),
        ({"categories": [{"name": "Finance", "layout": "{year}.pkg"}]}, "categories.0.layout"),
    ],
)
def test_a_package_name_already_configured_still_loads_with_a_warning(
    downloads: Path, overrides: dict[str, object], option: str
) -> None:
    raw: dict[str, object] = {"provider": {"name": "fake", "model": "x"}}
    raw["inputs"] = [str(downloads)]
    cfg = parse_config(raw | overrides)  # an upgrade never stops a configuration that ran
    assert [where for where, _ in package_names(cfg)] == [option]


@pytest.mark.parametrize("name", ["Mr.Service", "Keynote.key", "Work.pages", "Dr. Service"])
def test_ordinary_names_with_a_dot_are_not_packages(downloads: Path, name: str) -> None:
    cfg = fake_config(downloads, categories=[{"name": name}, {"name": "Other"}])
    assert package_names(cfg) == []


def test_check_config_and_doctor_warn_about_a_package_name(
    fake_home: Path, downloads: Path
) -> None:
    path = fake_home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "categories: [{name: Tools.app}, {name: Other}]\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0
    assert "ends in .app" in result.stderr and "'Tools app'" in result.stderr
    report = build_report(Options(config_path=path))
    assert "folder name ending like a package: categories.0.name" in report
    assert "Tools" not in report


def test_settings_refuses_a_package_name_being_added_but_keeps_one_there(
    fake_home: Path, downloads: Path
) -> None:
    from file_librarian.config_edit import Set
    from file_librarian.ui import settings

    path = fake_home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "categories: [{name: Tools.app}, {name: Other}]\n",
        encoding="utf-8",
    )
    running = load_config(path)
    snap = settings.read(path)
    kept = settings.prepare(snap, [Set(("limits", "max_files_per_run"), 50)], running)
    assert kept.config.limits.max_files_per_run == 50  # the old name stays allowed
    with pytest.raises(settings.Unsaved, match="Review app"):
        settings.prepare(snap, [Set(("review_folder",), "Review.app")], running)


def test_an_existing_package_folder_is_never_an_issuer_folder(downloads: Path) -> None:
    cfg = fake_config(downloads, categories=[{"name": "Finance", "layout": "{issuer}"}])
    bundle = downloads / "Organized" / "Finance" / "Acme.app"
    put(bundle, "Contents/Info.plist", b"<plist/>")
    put(downloads, "invoice.pdf", b"an invoice")
    pipeline.run(
        cfg, FakeProvider({"invoice.pdf": answer("Finance", issuer="Acme")}), simulate=False
    )
    assert not row_for(cfg, "invoice.pdf").current_path.is_relative_to(bundle)


# --- A6: a file too large to hash is left in place, never read ----------------------------


def test_a_file_over_the_hash_limit_is_left_in_place_unread(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads, limits={"max_hash_bytes": 1 << 20})
    big = downloads / "huge.bin"
    with big.open("wb") as fh:
        fh.truncate(1 << 30)  # 1 GiB of holes
    make_old(big)
    put(downloads, "small.pdf", b"small")
    reads: list[str] = []
    real = file_sha256

    def counting(path: Path, *, limit: int | None = None) -> str:
        reads.append(path.name)
        return real(path, limit=limit)

    monkeypatch.setattr("file_librarian.scanner.file_sha256", counting)
    result = scan(cfg, lambda _sha: None)
    assert reads == ["small.pdf"]
    assert [c.path.name for c in result.candidates] == ["small.pdf"]
    assert (big, SkipReason.TOO_LARGE) in result.skipped


def test_the_hash_limit_has_a_generous_default(downloads: Path) -> None:
    assert fake_config(downloads).limits.max_hash_bytes == 32 * 1024**3


# --- the warnings: check-config, doctor, the Settings page ------------------------------


def _linked_config(home: Path) -> tuple[Path, Path]:
    private = home / "Private"
    private.mkdir()
    link = _untrusted_link(home, private)
    path = home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(link))}]\nprovider: {{name: fake, model: x}}\n"
        f"output_root: {json.dumps(str(home / 'Lib'))}\n",
        encoding="utf-8",
    )
    return path, private


def test_check_config_says_a_linked_input_is_not_read_and_what_to_configure(
    fake_home: Path,
) -> None:
    path, private = _linked_config(fake_home)
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0
    assert "symbolic link" in result.stderr and str(private) in result.stderr


def test_doctor_names_a_risky_input_without_its_path(fake_home: Path) -> None:
    path, _private = _linked_config(fake_home)
    report = build_report(Options(config_path=path))
    assert "input-1: exists, A SYMBOLIC LINK (not read)" in report


def test_the_settings_page_warns_about_a_linked_input(
    loopback_network: None, fake_home: Path
) -> None:
    path, _private = _linked_config(fake_home)
    ui = Ui(load_config(path), poll_seconds=0.01, config_path=path)
    ui.start()
    try:
        c = UiClient(ui.port, ui.host_name)
        assert c.launch(ui.launch_url).status == 303
        assert "symbolic link flib doesn" in c.get("/settings").text
    finally:
        ui.close()


# --- second review: links of your own, remounts, the way to an old row's folder -----------


def test_a_link_of_your_own_in_a_folder_of_yours_is_followed(fake_home: Path) -> None:
    """A Downloads folder linked to an external drive: read where it leads, pinned there."""
    real = fake_home / "External" / "Downloads"
    put(real, "a.pdf", b"mine")
    link = fake_home / "DL"
    link.symlink_to(real)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    result = scan(cfg, lambda _sha: None)
    assert [c.path for c in result.candidates] == [real / "a.pdf"]
    assert result.inputs[link] == (real.stat().st_dev, real.stat().st_ino)
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert not (real / "a.pdf").exists()
    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert [src for _, src in report.restored] == [real / "a.pdf"]


def test_undo_after_a_remount_goes_by_the_volume_uuid(downloads: Path) -> None:
    cfg = fake_config(downloads, output_root=str(downloads.parent / "Lib"))
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    with Store.open(cfg.database) as store:
        (op,) = store.operations()
        assert op.src_parent_volume is not None
        assert op.src_parent_volume == fsops.volume_uuid(downloads)
        # A remount hands the volume another device number; its UUID stays.
        store.conn.execute("UPDATE operations SET src_parent_dev = src_parent_dev + 4")
        report = undo_run(store, config=cfg)
    assert [src.name for _, src in report.restored] == ["a.pdf"]


def test_undo_without_a_volume_uuid_says_what_to_do_when_the_device_changed(
    downloads: Path,
) -> None:
    cfg = fake_config(downloads, output_root=str(downloads.parent / "Lib"))
    put(downloads, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    where = row_for(cfg, "a.pdf").current_path
    with Store.open(cfg.database) as store:
        store.conn.execute(
            "UPDATE operations SET src_parent_dev = src_parent_dev + 4, src_parent_volume = NULL"
        )
        report = undo_run(store, config=cfg)
    assert report.restored == []
    ((_, why),) = report.skipped
    assert "cannot be confirmed" in why
    assert f"move the file back by hand from {where}" in why


def test_every_undo_refusal_says_what_to_do_in_both_languages() -> None:
    from file_librarian import i18n
    from file_librarian.i18n.core import detail
    from file_librarian.undo import REPLACED, UNCONFIRMED, UNTRUSTED

    tail = "; if this folder is yours, move the file back by hand from /lib/a.pdf"
    for why in (
        "original folder is now a symbolic link, which flib does not follow",
        "original folder cannot be read (Permission denied)",
        REPLACED,
        UNCONFIRMED,
        UNTRUSTED,
    ):
        text = f"{why}: /in{tail}"
        with i18n.using("pt-BR"):
            said = str(detail(text))
        assert "devolva o arquivo à mão, a partir de /lib/a.pdf" in said, why


def test_an_old_row_is_refused_through_a_swapped_folder_above_its_own(fake_home: Path) -> None:
    team = fake_home / "Shared" / "Team"
    inbox = team / "Inbox"
    inbox.mkdir(parents=True)
    private = fake_home / "Private"
    (private / "Inbox").mkdir(parents=True)
    cfg = fake_config(inbox, output_root=str(fake_home / "Lib"))
    put(inbox, "a.pdf", b"theirs")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    team.rename(fake_home / "Shared" / "Team-old")
    team.symlink_to(private)
    (fake_home / "Shared").chmod(0o777)  # a shared folder: anyone could have done that
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "another account" in report.skipped[0][1]
    assert list((private / "Inbox").iterdir()) == []


def test_an_old_row_through_a_folder_of_another_account_is_refused(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = fake_home / "Team" / "Inbox"
    inbox.mkdir(parents=True)
    cfg = fake_config(inbox, output_root=str(fake_home / "Lib"))
    put(inbox, "a.pdf", b"mine")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    real_lstat = os.lstat
    team = fake_home / "Team"

    def theirs(path: object, *args: object, **kwargs: object) -> os.stat_result:
        st = real_lstat(path, *args, **kwargs)  # type: ignore[arg-type]
        if Path(str(path)) == team:
            values = list(st)
            values[4] = os.getuid() + 1  # st_uid
            return os.stat_result(values)
        return st

    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        monkeypatch.setattr(os, "lstat", theirs)
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "another account" in report.skipped[0][1]


@pytest.mark.parametrize("old_row", [False, True])
def test_an_input_spelled_through_a_system_link_undoes(tmp_path: Path, old_row: bool) -> None:
    """``/var`` is the system's link to ``/private/var``: a spelling, not a swap."""
    real = tmp_path / "in"
    real.mkdir()
    spelled = Path(str(real).replace("/private/var/", "/var/", 1))
    assert spelled != real and spelled.exists()
    cfg = fake_config(spelled, output_root=str(tmp_path / "Lib"))
    put(real, "a.pdf", b"x")
    pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    with Store.open(cfg.database) as store:
        if old_row:
            store.conn.execute("UPDATE operations SET src_parent_dev = NULL, src_parent_ino = NULL")
        report = undo_run(store, config=cfg)
    assert [s.name for _, s in report.restored] == ["a.pdf"]


# --- hashing and copying, capped while reading ---------------------------------------


def test_hashing_stops_past_the_limit_whatever_the_size_said(tmp_path: Path) -> None:
    from file_librarian.hashing import TooLargeError

    path = put(tmp_path, "grown.bin", b"x" * 3000)
    with pytest.raises(TooLargeError):
        file_sha256(path, limit=2000)
    assert file_sha256(path, limit=3000) == file_sha256(path)
    link = tmp_path / "link.bin"
    link.symlink_to(path)
    with pytest.raises(OSError):
        file_sha256(link, limit=3000)  # never through a link put in its place


def test_a_file_that_grows_while_it_is_read_is_left_as_too_large(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads, limits={"max_hash_bytes": 1000})
    path = put(downloads, "a.bin", b"x" * 500)
    real = file_sha256

    def growing(p: Path, *, limit: int | None = None) -> str:
        with p.open("ab") as fh:
            fh.write(b"y" * 1000)
        return real(p, limit=limit)

    monkeypatch.setattr("file_librarian.scanner.file_sha256", growing)
    result = scan(cfg, lambda _sha: None)
    assert (path, SkipReason.TOO_LARGE) in result.skipped


@pytest.mark.usefixtures("cross_volume")
def test_a_unit_too_large_to_copy_stays(downloads: Path) -> None:
    cfg = fake_config(downloads, limits={"max_hash_bytes": 100})
    unit = downloads / "Project"
    put(unit, "a.txt", b"x" * 80)
    put(unit, "b.txt", b"y" * 80)
    make_old(unit)
    outcome = pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert outcome.report is not None
    (item,) = outcome.report.items
    assert item.status is FileStatus.FAILED and "too large to copy" in item.note
    assert sorted(p.name for p in unit.iterdir()) == ["a.txt", "b.txt"]


# --- final review: one link, to a folder no one else can change, pinned ------------------


def _link_run(cfg: Config) -> pipeline.Outcome:
    return pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)


def _pins(cfg: Config) -> dict[str, dict[str, object]]:
    with Store.open(cfg.database) as store:
        return LinkPins.loads(store.meta(LINKS_KEY)).entries


def test_a_link_into_a_folder_of_another_account_is_refused(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's scenario: your own link to another account's shared folder."""
    inbox = fake_home / "Shared" / "Inbox"
    put(inbox, "a.pdf", b"theirs")
    link = fake_home / "DL"
    link.symlink_to(inbox)
    real_lstat = os.lstat

    def theirs(path: object, *args: object, **kwargs: object) -> os.stat_result:
        st = real_lstat(path, *args, **kwargs)  # type: ignore[arg-type]
        if Path(str(path)) == inbox:
            values = list(st)
            values[4] = os.getuid() + 1  # st_uid: another account's
            return os.stat_result(values)
        return st

    monkeypatch.setattr(os, "lstat", theirs)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    with pytest.raises(ScanError, match="which another account owns or can change") as caught:
        scan(cfg, lambda _sha: None, links=LinkPins())
    assert str(inbox) in str(caught.value)
    assert input_folder_risk(link) == "link"


def test_a_followed_link_whose_folder_becomes_a_link_is_refused(fake_home: Path) -> None:
    """The folder a link of yours led to is swapped for a link to a private folder."""
    inbox = fake_home / "Shared" / "Inbox"
    put(inbox, "a.pdf", b"first")
    private = fake_home / "Private"
    put(private, "diary.txt", b"private")
    link = fake_home / "DL"
    link.symlink_to(inbox)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    _link_run(cfg)
    assert str(link) in _pins(cfg)
    inbox.rename(fake_home / "Shared" / "Inbox-old")
    inbox.symlink_to(private)
    with pytest.raises(ScanError, match="another symbolic link"):
        _link_run(cfg)
    assert (private / "diary.txt").read_bytes() == b"private"


def test_a_chain_of_two_links_is_refused(fake_home: Path) -> None:
    real = fake_home / "Real"
    put(real, "a.pdf", b"x")
    second = fake_home / "Second"
    second.symlink_to(real)
    first = fake_home / "First"
    first.symlink_to(second)
    cfg = fake_config(first, output_root=str(fake_home / "Lib"))
    with pytest.raises(ScanError, match="follows one link only") as caught:
        scan(cfg, lambda _sha: None, links=LinkPins())
    assert str(real) in str(caught.value)
    assert (real / "a.pdf").exists()


def test_a_followed_folder_replaced_by_another_is_refused_until_the_link_is_made_again(
    fake_home: Path,
) -> None:
    target = fake_home / "External" / "Downloads"
    put(target, "a.pdf", b"one")
    link = fake_home / "DL"
    link.symlink_to(target)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    _link_run(cfg)
    target.rename(fake_home / "External" / "Downloads-old")
    put(target, "b.pdf", b"two")  # the same path, another folder
    with pytest.raises(ScanError, match="not the folder it led to") as caught:
        _link_run(cfg)
    assert f"ln -sfn {target} {link}" in str(caught.value)
    assert (target / "b.pdf").exists()
    link.unlink()
    link.symlink_to(target)  # made again by you: the new folder is accepted
    outcome = _link_run(cfg)
    assert outcome.report is not None and not (target / "b.pdf").exists()


def test_a_followed_link_to_an_external_volume_survives_a_remount(fake_home: Path) -> None:
    target = fake_home / "Volumes" / "Drive" / "Downloads"
    put(target, "a.pdf", b"one")
    link = fake_home / "DL"
    link.symlink_to(target)
    cfg = fake_config(link, output_root=str(fake_home / "Lib"))
    _link_run(cfg)
    pins = _pins(cfg)
    assert pins[str(link)]["volume"] is not None
    # A remount hands the volume another device number; its UUID and the inode stay.
    pins[str(link)]["dev"] = int(str(pins[str(link)]["dev"])) + 4
    with Store.open(cfg.database) as store:
        store.set_meta(LINKS_KEY, LinkPins(pins).dumps())
    put(target, "b.pdf", b"two")
    outcome = _link_run(cfg)
    assert outcome.report is not None and not (target / "b.pdf").exists()


def test_a_copy_of_a_volume_in_its_place_is_not_undone_onto_through_a_shared_folder(
    fake_home: Path,
) -> None:
    """Same volume UUID, another device (a cloned image mounted where the volume was):
    only a folder no other account can have arranged is taken for the original."""
    shared = fake_home / "Shared"
    inbox = shared / "Inbox"
    inbox.mkdir(parents=True)
    cfg = fake_config(inbox, output_root=str(fake_home / "Lib"))
    put(inbox, "a.pdf", b"mine")
    _link_run(cfg)
    shared.chmod(0o777)
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE operations SET src_parent_dev = src_parent_dev + 4")
        report = undo_run(store, config=cfg)
    assert report.restored == []
    assert "cannot be confirmed" in report.skipped[0][1]
