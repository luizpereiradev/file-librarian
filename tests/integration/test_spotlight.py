"""The description as a Spotlight comment through runs, reprocess, scrubbing and undo."""

from __future__ import annotations

import contextlib
import os
import plistlib
import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import executor, pipeline
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.executor import recover
from file_librarian.extractors.origin import read_xattr
from file_librarian.providers.fake import FakeProvider
from file_librarian.spotlight import FINDER_COMMENT, read_comment
from file_librarian.undo import NothingToUndoError, undo_file, undo_run
from tests._helpers import (
    OLD,
    Crash,
    answer,
    fake_config,
    library,
    make_old,
    make_scan,
    put,
    row_for,
    rows,
    write_xattr,
)

pytestmark = pytest.mark.integration

CATEGORIES = [{"name": "Finance"}, {"name": "Contracts"}, {"name": "Other"}]


# A real provider's name: in demo mode (provider ``fake``) flib writes no comment. The
# answers still come from the FakeProvider each test passes; nothing is sent anywhere.
REAL = {"name": "anthropic", "model": "claude-haiku-5-5"}


def config(downloads: Path, **kw: object) -> Config:
    return fake_config(downloads, categories=CATEGORIES, provider=REAL, **kw)


def own_comment(path: Path, text: str) -> None:
    write_xattr(path, FINDER_COMMENT, plistlib.dumps(text, fmt=plistlib.FMT_BINARY))


def comments(cfg: Config) -> dict[str, str | None]:
    return {
        Path(r["dst_path"]).name: r["spotlight_comment"]
        for r in rows(cfg, "SELECT dst_path, spotlight_comment FROM operations ORDER BY id")
    }


def test_a_run_writes_the_description_and_undo_removes_only_that(downloads: Path) -> None:
    cfg = config(downloads)
    put(downloads, "untitled.docx", b"A")
    own_comment(put(downloads, "notes.pdf", b"B"), "my own note")
    put(downloads, "unsure.pdf", b"U")
    provider = FakeProvider(
        {
            "untitled.docx": answer("Contracts", description="Lease renewal for the flat."),
            "notes.pdf": answer("Finance", description="Electricity bill."),
            "unsure.pdf": answer("Finance", confidence=0.3, description="Maybe a receipt."),
        }
    )
    outcome = pipeline.run(cfg, provider, simulate=False)
    assert outcome.report is not None
    assert all(i.warning is None for i in outcome.report.items)

    lib = library(downloads)
    assert read_comment(lib / "Contracts" / "untitled.docx") == "Lease renewal for the flat."
    assert read_comment(lib / "Finance" / "notes.pdf") == "my own note"
    assert read_comment(lib / "_Review" / "unsure.pdf") == "Maybe a receipt."
    assert comments(cfg) == {
        "untitled.docx": "Lease renewal for the flat.",
        "notes.pdf": None,
        "unsure.pdf": "Maybe a receipt.",
    }

    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert len(report.restored) == 3 and report.warnings == []
    assert read_comment(downloads / "untitled.docx") is None
    assert read_xattr(downloads / "unsure.pdf", FINDER_COMMENT) is None
    assert read_comment(downloads / "notes.pdf") == "my own note"


def test_undo_leaves_a_comment_the_user_changed_since(downloads: Path) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    pipeline.run(cfg, FakeProvider(default=answer("Finance", description="Bill.")), simulate=False)
    moved = library(downloads) / "Finance" / "a.pdf"
    own_comment(moved, "Bill. Paid on time.")
    with Store.open(cfg.database) as store:
        report = undo_file(store, moved, config=cfg)
    assert report.warnings == []
    assert read_comment(downloads / "a.pdf") == "Bill. Paid on time."


def test_turned_off_simulated_or_withheld_nothing_is_written(downloads: Path) -> None:
    off = config(downloads, spotlight={"comment": False})
    put(downloads, "a.pdf", b"A")
    pipeline.run(off, FakeProvider(default=answer("Finance", description="Bill.")), simulate=False)
    assert read_comment(library(downloads) / "Finance" / "a.pdf") is None
    assert comments(off) == {"a.pdf": None}

    cfg = config(downloads, never_send=["*.key"])
    simulated = put(downloads, "b.pdf", b"B")
    pipeline.run(cfg, FakeProvider(default=answer("Finance", description="Bill.")), simulate=True)
    assert read_comment(simulated) is None
    # Classified from its name only: what was said about it stays in the index.
    put(downloads, "server.key", b"K")
    pipeline.run(cfg, FakeProvider(default=answer("Other", description="A key.")), simulate=False)
    assert read_comment(library(downloads) / "Other" / "server.key") is None
    # A description the model did not give is nothing to find a file by.
    put(downloads, "c.pdf", b"C")
    blank = answer("Finance", description="No description.")
    pipeline.run(cfg, FakeProvider({"c.pdf": blank}), simulate=False)
    assert read_comment(library(downloads) / "Finance" / "c.pdf") is None


def test_a_comment_failure_never_fails_the_move(downloads: Path) -> None:
    cfg = config(downloads)
    path = put(downloads, "a.pdf")
    write_xattr(path, FINDER_COMMENT, b"\x00not a plist")
    outcome = pipeline.run(cfg, FakeProvider(default=answer("Finance")), simulate=False)
    assert outcome.report is not None
    [item] = outcome.report.items
    assert item.destination == library(downloads) / "Finance" / "a.pdf"
    assert item.warning is not None and "Spotlight comment not set" in item.warning
    [op] = rows(cfg, "SELECT status, spotlight_comment FROM operations")
    assert (op["status"], op["spotlight_comment"]) == ("done", None)


def _reprocess(cfg: Config, provider: FakeProvider) -> int | None:
    with Store.open(cfg.database) as store:
        store.conn.execute("DELETE FROM classification_cache")
        selection = rp.select(cfg, store)
        planned = rp.plan_reprocess(selection.targets, provider, cfg, store)
        return rp.apply(planned, cfg, store, provider="fake", model="x").report.run_id


def test_a_new_description_follows_into_the_comment_and_undo_gives_it_back(
    downloads: Path,
) -> None:
    cfg = config(downloads)
    put(downloads, "stays.pdf", b"S")
    put(downloads, "moves.pdf", b"M")
    first = {
        "stays.pdf": answer("Finance", description="Old bill."),
        "moves.pdf": answer("Finance", description="Old lease."),
    }
    pipeline.run(cfg, FakeProvider(first), simulate=False)
    lib = library(downloads)
    second = {
        "stays.pdf": answer("Finance", description="New bill."),
        "moves.pdf": answer("Contracts", description="New lease."),
    }
    _reprocess(cfg, FakeProvider(second))
    assert read_comment(lib / "Finance" / "stays.pdf") == "New bill."
    assert read_comment(lib / "Contracts" / "moves.pdf") == "New lease."

    with Store.open(cfg.database) as store:
        report = undo_run(store, config=cfg)
    assert report.warnings == []
    assert read_comment(lib / "Finance" / "stays.pdf") == "Old bill."
    assert read_comment(lib / "Finance" / "moves.pdf") == "Old lease."
    assert row_for(cfg, "moves.pdf").description == "Old lease."


def test_a_reprocess_move_comments_a_file_that_had_none_until_it_leaves_the_library(
    downloads: Path,
) -> None:
    off = config(downloads, spotlight={"comment": False})
    put(downloads, "a.pdf")
    pipeline.run(off, FakeProvider(default=answer("Finance", description="Old.")), simulate=False)
    lib = library(downloads)
    assert read_comment(lib / "Finance" / "a.pdf") is None

    cfg = config(downloads)
    _reprocess(cfg, FakeProvider(default=answer("Contracts", description="New.")))
    moved = lib / "Contracts" / "a.pdf"
    assert read_comment(moved) == "New."
    journaled = rows(cfg, "SELECT spotlight_comment FROM operations ORDER BY id")
    assert [r[0] for r in journaled] == [None, "New."]  # the first move wrote none

    with Store.open(cfg.database) as store:
        report = undo_file(store, moved, config=cfg)
        assert report.warnings == []
        # Still in the library, with its earlier description.
        assert read_comment(lib / "Finance" / "a.pdf") == "Old."
        assert undo_run(store, 1, config=cfg).warnings == []
    assert read_comment(downloads / "a.pdf") is None


def test_scrubbing_descriptions_scrubs_flibs_comment_and_undo_puts_it_back(
    downloads: Path,
) -> None:
    raw = "Flyer, call (00) 90000-0000."
    verbatim = config(downloads, privacy={"descriptions": "verbatim"})
    put(downloads, "flyer.pdf", b"F")
    own_comment(put(downloads, "mine.pdf", b"M"), "kept as is")
    pipeline.run(verbatim, FakeProvider(default=answer("Other", description=raw)), simulate=False)
    flyer = library(downloads) / "Other" / "flyer.pdf"
    assert read_comment(flyer) == raw

    cfg = config(downloads)
    with Store.open(cfg.database) as store:
        rp.apply_scrub(store, cfg)
    clean = row_for(cfg, "flyer.pdf").description
    assert clean is not None and "90000" not in clean
    assert read_comment(flyer) == clean
    assert read_comment(library(downloads) / "Other" / "mine.pdf") == "kept as is"

    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    assert read_comment(flyer) == raw


def _undo_everything(cfg: Config) -> None:
    """Every run undone, newest first."""
    runs = [int(r[0]) for r in rows(cfg, "SELECT id FROM runs ORDER BY id DESC")]
    with Store.open(cfg.database) as store:
        for run_id in runs:
            with contextlib.suppress(NothingToUndoError):
                undo_run(store, run_id, config=cfg)


def _crash(*_args: object, **_kwargs: object) -> None:
    raise Crash


def test_a_crash_before_the_index_takes_a_new_description_leaves_no_text_behind(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    pipeline.run(cfg, FakeProvider(default=answer("Finance", description="Old.")), simulate=False)
    lib = library(downloads)
    with monkeypatch.context() as patch:
        # The reprocess move is done; the transaction recording it dies.
        patch.setattr(Store, "relocate_file", _crash)
        with pytest.raises(Crash):
            _reprocess(cfg, FakeProvider(default=answer("Contracts", description="New.")))
    moved = lib / "Contracts" / "a.pdf"
    assert read_comment(moved) == "Old."  # the file never got ahead of the index
    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 1
    _undo_everything(cfg)
    assert read_comment(downloads / "a.pdf") is None


def test_a_crash_while_journaling_a_comment_leaves_no_text_behind(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    with monkeypatch.context() as patch:
        patch.setattr(Store, "set_operation_comment", _crash)
        with pytest.raises(Crash):
            pipeline.run(cfg, FakeProvider(default=answer(description="Bill.")), simulate=False)
    assert read_comment(library(downloads) / "Finance" / "a.pdf") is None
    with Store.open(cfg.database) as store:
        recover(store, cfg)
    _undo_everything(cfg)
    assert read_comment(downloads / "a.pdf") is None


def test_a_crash_between_journal_and_write_is_harmless(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    with monkeypatch.context() as patch:
        patch.setattr(executor, "comment_filed", _crash)
        with pytest.raises(Crash):
            pipeline.run(cfg, FakeProvider(default=answer(description="Bill.")), simulate=False)
    assert comments(cfg) == {"a.pdf": "Bill."}  # journaled, never written
    own_comment(library(downloads) / "Finance" / "a.pdf", "my own note")
    _undo_everything(cfg)
    assert read_comment(downloads / "a.pdf") == "my own note"


@pytest.mark.parametrize("move", [False, True])
def test_a_file_that_may_no_longer_carry_a_description_loses_flibs_comment(
    downloads: Path, move: bool
) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    pipeline.run(cfg, FakeProvider(default=answer("Finance", description="Old.")), simulate=False)
    withheld = config(downloads, never_send=["a.pdf"])
    _reprocess(
        withheld,
        FakeProvider(default=answer("Contracts" if move else "Finance", description="New.")),
    )
    path = library(downloads) / ("Contracts" if move else "Finance") / "a.pdf"
    assert path.exists()
    assert read_comment(path) is None
    # Undoing the reprocess gives back no description either: it is still withheld.
    with Store.open(withheld.database) as store:
        undo_run(store, config=withheld)
    assert read_comment(library(downloads) / "Finance" / "a.pdf") is None


@pytest.mark.parametrize("move", [False, True])
def test_with_the_option_off_a_new_description_removes_flibs_stale_comment(
    downloads: Path, move: bool
) -> None:
    cfg = config(downloads)
    put(downloads, "a.pdf")
    put(downloads, "same.pdf", b"S")
    first = FakeProvider(default=answer("Finance", description="Old."))
    pipeline.run(cfg, first, simulate=False)
    off = config(downloads, spotlight={"comment": False})
    _reprocess(
        off,
        FakeProvider(
            {
                "a.pdf": answer("Contracts" if move else "Finance", description="New."),
                "same.pdf": answer("Finance", description="Old."),
            }
        ),
    )
    lib = library(downloads)
    assert read_comment(lib / ("Contracts" if move else "Finance") / "a.pdf") is None
    assert read_comment(lib / "Finance" / "same.pdf") == "Old."  # still true: it stays


def test_with_the_option_off_scrubbing_removes_flibs_comment(downloads: Path) -> None:
    raw = "Flyer, call (00) 90000-0000."
    verbatim = config(downloads, privacy={"descriptions": "verbatim"})
    put(downloads, "flyer.pdf", b"F")
    pipeline.run(verbatim, FakeProvider(default=answer("Other", description=raw)), simulate=False)
    off = config(downloads, spotlight={"comment": False})
    with Store.open(off.database) as store:
        rp.apply_scrub(store, off)
    assert read_comment(library(downloads) / "Other" / "flyer.pdf") is None


def test_scrubbing_cleans_the_journaled_comment_and_undo_still_removes_it(
    downloads: Path,
) -> None:
    raw = "Flyer, call (00) 90000-0000."
    verbatim = config(downloads, privacy={"descriptions": "verbatim"})
    put(downloads, "flyer.pdf", b"F")
    pipeline.run(verbatim, FakeProvider(default=answer("Other", description=raw)), simulate=False)
    cfg = config(downloads)
    with Store.open(cfg.database) as store:
        rp.apply_scrub(store, cfg)
    [journaled] = comments(cfg).values()
    assert journaled is not None and "90000" not in journaled
    _undo_everything(cfg)
    assert read_comment(downloads / "flyer.pdf") is None


def test_a_folder_holding_a_withheld_entry_gets_no_comment(downloads: Path) -> None:
    cfg = config(downloads, never_send=["*.key"])
    put(downloads, "project/server.key", b"K")
    put(downloads, "project/readme.txt", b"R")
    make_old(downloads / "project")
    pipeline.run(
        cfg, FakeProvider(default=answer("Other", description="A project.")), simulate=False
    )
    folder = library(downloads) / "Other" / "project"
    assert folder.is_dir()
    assert read_comment(folder) is None
    assert comments(cfg) == {"project": None}


def test_demo_mode_writes_no_comment(downloads: Path) -> None:
    demo = fake_config(downloads, categories=CATEGORIES)  # provider: fake
    put(downloads, "a.pdf")
    pipeline.run(demo, FakeProvider(echo=True), simulate=False)
    [filed] = [p for p in library(downloads).rglob("*.pdf")]
    assert row_for(demo, "a.pdf").description is not None
    assert read_comment(filed) is None


def test_a_comment_scrubbing_could_not_reach_is_reported_and_undo_still_removes_it(
    downloads: Path, tmp_path: Path
) -> None:
    raw = "Flyer, call (00) 90000-0000."
    verbatim = config(downloads, privacy={"descriptions": "verbatim"})
    put(downloads, "flyer.pdf", b"F")
    pipeline.run(verbatim, FakeProvider(default=answer("Other", description=raw)), simulate=False)
    flyer = library(downloads) / "Other" / "flyer.pdf"
    cfg = config(downloads)
    os.chflags(flyer, stat.UF_IMMUTABLE)  # chflags uchg: the comment cannot change
    try:
        with Store.open(cfg.database) as store:
            report = rp.apply_scrub(store, cfg)
    finally:
        os.chflags(flyer, 0)
    [(path, warning)] = report.warnings
    assert path == flyer and warning.startswith("Spotlight comment not updated:")
    assert read_comment(flyer) == raw  # the index and the journal hold the scrubbed text
    # Undo the first run only: the move it made still removes the stranded raw text.
    first = int(rows(cfg, "SELECT min(id) FROM runs")[0][0])
    with Store.open(cfg.database) as store:
        undone = undo_run(store, first, config=cfg)
    assert undone.warnings == []
    assert read_comment(downloads / "flyer.pdf") is None


def test_the_cli_prints_a_comment_scrubbing_could_not_reach(
    downloads: Path, tmp_path: Path
) -> None:
    raw = "Flyer, call (00) 90000-0000."
    verbatim = config(downloads, privacy={"descriptions": "verbatim"})
    put(downloads, "flyer.pdf", b"F")
    pipeline.run(verbatim, FakeProvider(default=answer("Other", description=raw)), simulate=False)
    flyer = library(downloads) / "Other" / "flyer.pdf"
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        f"inputs: [{downloads}]\n"
        "provider: {name: anthropic, model: claude-haiku-5-5}\n"
        "categories: [{name: Finance}, {name: Contracts}, {name: Other}]\n",
        encoding="utf-8",
    )
    os.chflags(flyer, stat.UF_IMMUTABLE)
    try:
        result = CliRunner().invoke(
            app, ["reprocess", "--scrub-descriptions", "-y", "-c", str(config_file)]
        )
    finally:
        os.chflags(flyer, 0)
    assert result.exit_code == 0, result.output
    assert "Spotlight comment not updated" in result.output


def test_a_sensitive_name_gets_no_comment_even_with_detection_off(downloads: Path) -> None:
    cfg = config(downloads, sensitive={"detect_secrets": False})
    put(downloads, "id_rsa.txt", b"K")
    put(downloads, "plain.txt", b"P")
    pipeline.run(cfg, FakeProvider(default=answer("Other", description="Text.")), simulate=False)
    lib = library(downloads)
    [secret] = [p for p in lib.rglob("id_rsa*")]
    assert read_comment(secret) is None
    assert read_comment(lib / "Other" / "plain.txt") == "Text."
    # Scrubbing and undo apply the same rule: neither writes it either.
    raw = config(
        downloads, sensitive={"detect_secrets": False}, privacy={"descriptions": "verbatim"}
    )
    put(downloads, "id_rsa_backup.txt", b"B")
    put(downloads, "flyer.txt", b"F")
    pipeline.run(
        raw,
        FakeProvider(default=answer("Other", description="Call (00) 90000-0000.")),
        simulate=False,
    )
    with Store.open(cfg.database) as store:
        rp.apply_scrub(store, cfg)
    [backup] = [p for p in lib.rglob("id_rsa_backup*")]
    assert read_comment(backup) is None
    assert read_comment(lib / "Other" / "flyer.txt") == row_for(cfg, "flyer.txt").description
    _undo_everything(cfg)
    assert read_comment(downloads / "flyer.txt") is None
    assert read_comment(downloads / "plain.txt") is None


# --- screenshots named by content (an input with a fixed category) -----------------------

SHOT = "Screenshot 2026-12-20 at 14.32.11.png"
SHOT_TEXT = "Sign in failed\nThe admin panel could not verify your account. Try again later."


def _screenshots(downloads: Path, fake_home: Path, name: str) -> tuple[Config, Path]:
    shots = fake_home / "Pictures" / "Screenshots"
    shots.mkdir(parents=True)
    shot = make_scan(shots / SHOT, SHOT_TEXT)
    os.utime(shot, (OLD, OLD))
    entry = {"path": str(shots), "category": "Screenshots", "name": name}
    cfg = fake_config(
        inputs=[str(downloads), entry],
        output_root=str(downloads.parent / "Organized"),
        categories=[{"name": "Screenshots", "rename": False}, {"name": "Other"}],
        provider=REAL,
    )
    return cfg, shots


def _filed_shot(cfg: Config) -> Path:
    [path] = [p for p in (cfg.output_root / "Screenshots").rglob("*.png")]
    return path


def test_a_screenshot_named_by_content_carries_its_description(
    downloads: Path, fake_home: Path
) -> None:
    cfg, shots = _screenshots(downloads, fake_home, "content")
    named = answer("Other", "Login error on the admin panel", 0.95, description="A sign-in error.")
    pipeline.run(cfg, FakeProvider({SHOT: named}), simulate=False)
    filed = _filed_shot(cfg)
    assert row_for(cfg, SHOT).filed_by_rule is True
    assert read_comment(filed) == "A sign-in error."
    assert comments(cfg) == {filed.name: "A sign-in error."}

    # Asked again for its name, the comment follows the new description.
    again = FakeProvider(default=answer("Other", "a new name", 0.95, description="Login failed."))
    _reprocess(cfg, again)
    assert read_comment(_filed_shot(cfg)) == "Login failed."

    _undo_everything(cfg)
    assert read_comment(shots / SHOT) is None


def test_a_screenshot_keeping_its_name_gets_no_comment(downloads: Path, fake_home: Path) -> None:
    cfg, _ = _screenshots(downloads, fake_home, "original")
    pipeline.run(cfg, FakeProvider(), simulate=False)
    filed = _filed_shot(cfg)
    assert row_for(cfg, SHOT).description is None
    assert read_comment(filed) is None
