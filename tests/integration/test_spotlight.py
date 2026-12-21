"""The description as a Spotlight comment through runs, reprocess, scrubbing and undo."""

from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from file_librarian import pipeline
from file_librarian import reprocess as rp
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.extractors.origin import read_xattr
from file_librarian.providers.fake import FakeProvider
from file_librarian.spotlight import FINDER_COMMENT, read_comment
from file_librarian.undo import undo_file, undo_run
from tests._helpers import answer, fake_config, library, put, row_for, rows, write_xattr

pytestmark = pytest.mark.integration

CATEGORIES = [{"name": "Finance"}, {"name": "Contracts"}, {"name": "Other"}]


def config(downloads: Path, **kw: object) -> Config:
    return fake_config(downloads, categories=CATEGORIES, **kw)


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


def test_a_reprocess_move_comments_a_file_that_had_none_and_undo_removes_it(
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
    assert read_comment(lib / "Finance" / "a.pdf") is None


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
        rp.apply_scrub(store)
    clean = row_for(cfg, "flyer.pdf").description
    assert clean is not None and "90000" not in clean
    assert read_comment(flyer) == clean
    assert read_comment(library(downloads) / "Other" / "mine.pdf") == "kept as is"

    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    assert read_comment(flyer) == raw
