"""Undo puts a run's index changes back in batches, and a crash mid-way loses nothing.

Undoing a ``flib reprocess`` of a large library reverts several index changes per
file; one transaction each made it wait on the disk for minutes. They are grouped
now (``undo.REVERT_BATCH``), each still conditional on its current value, and a
crash leaves every change of a batch reverted or none of them: undo again finishes.
"""

from __future__ import annotations

import sqlite3
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import cli, finder_tags, undo
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config, load_config
from file_librarian.db.store import IndexChange, Store
from file_librarian.executor import recover
from file_librarian.providers.fake import FakeProvider
from file_librarian.undo import undo_file, undo_run
from tests._helpers import Crash, answer, fake_config, library, organize, write_config

pytestmark = pytest.mark.integration

runner = CliRunner()

FILES = 24
BATCH = 7
SNAPSHOT = (
    "SELECT id, status, category, current_path, description, tags, confidence, "
    "processed_at, issuer FROM files ORDER BY id"
)


def _state(cfg: Config) -> list[tuple[Any, ...]]:
    with Store.open(cfg.database) as store:
        return [tuple(r) for r in store.conn.execute(SNAPSHOT)]


def _reprocessed(downloads: Path) -> tuple[Config, int, list[tuple[Any, ...]]]:
    """A library of FILES files, then a reprocess that gives each a new description,
    confidence and issuer (index changes) and moves one to another category."""
    cfg = fake_config(downloads, categories=[{"name": "Finance"}, {"name": "Other"}])
    organize(
        downloads, cfg, {f"f{n:02d}.txt": (f"bill {n}".encode(), "Finance") for n in range(FILES)}
    )
    before = _state(cfg)
    new = {
        f"f{n:02d}.txt": answer(
            "Other" if n == 0 else "Finance",
            confidence=0.8,
            description=f"fresh {n}",
            issuer=f"Issuer {n}",
        )
        for n in range(FILES)
    }
    with Store.open(cfg.database) as store:
        store.conn.execute("DELETE FROM classification_cache")
        selection = rp.select(cfg, store)
        planned = rp.plan_reprocess(selection.targets, FakeProvider(new), cfg, store)
        applied = rp.apply(planned, cfg, store, provider="fake", model="x")
    run_id = applied.report.run_id
    assert applied.report.moved == 1 and run_id is not None
    return cfg, run_id, before


def _changes(cfg: Config, run_id: int) -> list[tuple[str, int]]:
    with Store.open(cfg.database) as store:
        rows = store.conn.execute(
            "SELECT status, id FROM index_changes WHERE run_id = ? ORDER BY id", (run_id,)
        )
        return [(str(r[0]), int(r[1])) for r in rows]


def test_index_changes_are_put_back_a_batch_per_transaction(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, run_id, before = _reprocessed(downloads)
    changes = len(_changes(cfg, run_id))
    assert changes > 3 * FILES  # several per file
    monkeypatch.setattr(undo, "REVERT_BATCH", BATCH)
    commits = 0
    real = Store.transaction

    def counted(self: Store) -> AbstractContextManager[None]:
        nonlocal commits
        commits += 1
        return real(self)

    monkeypatch.setattr(Store, "transaction", counted)
    with Store.open(cfg.database) as store:
        report = undo_run(store, run_id, config=cfg)
    assert report.reverted == changes and len(report.restored) == 1
    batches = -(-changes // BATCH)
    # One transaction per batch of changes, plus the few the single move back takes.
    assert commits <= batches + 3, (commits, batches)
    assert _state(cfg) == before
    assert {status for status, _ in _changes(cfg, run_id)} == {"undone"}


@pytest.mark.parametrize("crash_at", [1, BATCH, BATCH + 1, 3 * BATCH + 2, -1])
def test_a_crash_while_putting_changes_back_is_finished_by_undo_again(
    downloads: Path, monkeypatch: pytest.MonkeyPatch, crash_at: int
) -> None:
    """Cut off at the first change, at a batch's last or next one, mid-batch, or at the
    very last: every batch is all reverted or not at all, never a value put back with
    its change still marked done (or the reverse), and ``flib undo`` again finishes it."""
    cfg, run_id, before = _reprocessed(downloads)
    total = len(_changes(cfg, run_id))
    at = total if crash_at == -1 else crash_at
    monkeypatch.setattr(undo, "REVERT_BATCH", BATCH)
    calls = 0
    real = Store.revert_index_change

    def cut(self: Store, change: IndexChange) -> bool:
        nonlocal calls
        calls += 1
        if calls == at:
            raise Crash
        return real(self, change)

    with monkeypatch.context() as patch:
        patch.setattr(Store, "revert_index_change", cut)
        with Store.open(cfg.database) as store, pytest.raises(Crash):
            undo_run(store, run_id, config=cfg)

    statuses = _changes(cfg, run_id)
    undone = sum(1 for status, _ in statuses if status == "undone")
    assert undone == (at - 1) // BATCH * BATCH  # whole batches only
    _check_consistent(cfg, run_id)

    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 0  # nothing of the journal was left half done
        report = undo_run(store, config=cfg)  # plain `flib undo` picks it up again
    assert report.reverted == total - undone
    assert report.restored == []  # the move went back before the crash
    assert _state(cfg) == before
    assert {status for status, _ in _changes(cfg, run_id)} == {"undone"}
    with Store.open(cfg.database) as store, pytest.raises(undo.NothingToUndoError):
        undo_run(store, run_id, config=cfg)


def test_a_crash_between_moves_back_leaves_each_file_done_or_not(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The moves back are still journaled one file at a time: cut off after one, the
    next undo restores the rest and the index changes."""
    cfg = fake_config(downloads, categories=[{"name": "Finance"}, {"name": "Other"}])
    organize(downloads, cfg, {f"g{n}.txt": (f"g {n}".encode(), "Finance") for n in range(5)})
    lib = library(downloads)
    calls = 0
    real = undo.skip_reason

    def cut(*args: Any, **kwargs: Any) -> str | None:
        # Just before the third file is looked at, so before it is moved back.
        nonlocal calls
        calls += 1
        if calls == 3:
            raise Crash
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(undo, "skip_reason", cut)
        with Store.open(cfg.database) as store, pytest.raises(Crash):
            undo_run(store, config=cfg)
    with sqlite3.connect(cfg.database) as conn:
        done = conn.execute("SELECT COUNT(*) FROM operations WHERE status = 'done'").fetchone()
    assert done[0] == 3  # two moved back and recorded; the third never left
    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 0
        report = undo_run(store, config=cfg)
    assert len(report.restored) == 3 and report.skipped == []
    assert sorted(p.name for p in downloads.iterdir() if p.is_file()) == [
        f"g{n}.txt" for n in range(5)
    ]
    assert not list((lib / "Finance").iterdir())


def _check_consistent(cfg: Config, run_id: int) -> None:
    """A change marked undone has its old value back; one still done, its new value."""
    with Store.open(cfg.database) as store:
        for status in ("done", "undone"):
            rows = store.conn.execute(
                "SELECT target, row_id, old_value, new_value FROM index_changes "
                "WHERE run_id = ? AND status = ? AND target LIKE 'files.%'",
                (run_id, status),
            ).fetchall()
            for target, row_id, old, new in rows:
                column = target.split(".", 1)[1]
                value = store.conn.execute(
                    f"SELECT {column} FROM files WHERE id = ?",  # noqa: S608 - fixed names
                    (row_id,),
                ).fetchone()[0]
                text = None if value is None else str(value)
                assert text == (new if status == "done" else old), (status, target, row_id)


def test_undo_file_reverts_only_its_own_changes(downloads: Path) -> None:
    cfg, _, before = _reprocessed(downloads)
    with Store.open(cfg.database) as store:
        moved = next(r for r in store.all_files() if r.category == "Other")
        report = undo_file(store, moved.current_path, config=cfg)
    assert len(report.restored) == 1 and report.reverted >= 3
    after = {row[0]: row for row in _state(cfg)}
    first = {row[0]: row for row in before}
    assert after[moved.id] == first[moved.id]
    others = [i for i in first if i != moved.id]
    assert all(after[i] != first[i] for i in others)  # still reprocessed


# --- what the terminal shows of a large run ------------------------------------------------


def test_reprocess_and_undo_print_the_first_rows_and_count_the_rest(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tens of thousands of rows help no one in a terminal: the first ``LISTED_ROWS``,
    then how many more and where they are (the run's log, ``--all``)."""
    monkeypatch.setattr(cli, "LISTED_ROWS", 3)
    cfg = fake_config(downloads, categories=[{"name": "Docs"}, {"name": "Other"}])
    organize(downloads, cfg, {f"d{n}.txt": (f"doc {n}".encode(), "Docs") for n in range(9)})
    path = write_config(tmp_path, downloads, extra="categories: [{name: Documents}]\n")
    moved = runner.invoke(
        app, ["reprocess", "-c", str(path), "--rename-category", "Docs", "Documents", "--yes"]
    )
    assert moved.exit_code == 0, moved.output
    out = moved.stdout
    assert out.count("->") == 6  # 3 in the plan, 3 in the report
    assert "... and 6 more (--all lists every one)" in out
    assert "... and 6 more (every one is in the log below, or use --all)" in out
    log = Path(out.split("Log: ", 1)[1].splitlines()[0])
    assert log.read_text(encoding="utf-8").count("->") == 9  # the log keeps every row

    undone = runner.invoke(app, ["undo", "-c", str(path)])
    assert undone.exit_code == 0, undone.output
    out = undone.stdout
    assert out.count("->") == 3 and "... and 6 more (every one is in the log below)" in out
    assert "--all" not in out  # nothing to follow after the undo: the log has it all
    undo_log = Path(out.split("Log: ", 1)[1].splitlines()[0])
    assert undo_log.name.startswith("undo-") and undo_log.read_text().count("->") == 9

    again = runner.invoke(
        app,
        ["reprocess", "-c", str(path), "--rename-category", "Docs", "Documents", "--yes", "--all"],
    )
    assert again.stdout.count("->") == 18 and "more" not in again.stdout
    every = runner.invoke(app, ["undo", "-c", str(path), "--all"])
    assert every.stdout.count("->") == 9 and "more" not in every.stdout


def test_undo_always_says_every_file_it_left_and_why(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the files put back are counted past the first rows: a file left as it was
    is one the person has to look at, so each is named with its reason."""
    monkeypatch.setattr(cli, "LISTED_ROWS", 2)
    cfg = fake_config(downloads, categories=[{"name": "Docs"}, {"name": "Other"}])
    organize(downloads, cfg, {f"s{n}.txt": (f"s {n}".encode(), "Docs") for n in range(6)})
    for n in range(5):
        (downloads / f"s{n}.txt").write_bytes(b"someone else's")  # the old place is taken
    path = write_config(tmp_path, downloads, extra="categories: [{name: Docs}, {name: Other}]\n")
    undone = runner.invoke(app, ["undo", "-c", str(path)])
    assert undone.exit_code == 0, undone.output
    assert undone.stdout.count("original path is taken") == 5
    assert "more" not in undone.stdout


def test_a_crash_while_finder_tags_go_back_leaves_at_most_one_behind(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Finder tag change is committed alone and its file's tag put back right after,
    never left for after a batch: a crash between the two leaves at most one tag
    marked undone and not put back, as before the batching."""
    monkeypatch.setattr(undo, "REVERT_BATCH", 50)
    cfg = fake_config(downloads, categories=[{"name": "Docs"}, {"name": "Other"}])
    organize(downloads, cfg, {f"t{n}.txt": (f"t {n}".encode(), "Docs") for n in range(8)})
    # Renamed only in case: the files stay, and each one's Finder tag follows (journaled).
    path = write_config(tmp_path, downloads, extra="categories: [{name: DOCS}, {name: Other}]\n")
    moved = runner.invoke(
        app, ["reprocess", "-c", str(path), "--rename-category", "Docs", "DOCS", "--yes"]
    )
    assert moved.exit_code == 0, moved.output
    with Store.open(cfg.database) as store:
        run_id = store.last_run_with_operations()
        tags = store.conn.execute(
            "SELECT COUNT(*) FROM index_changes WHERE run_id = ? AND target = ?",
            (run_id, "operations.finder_tag"),
        ).fetchone()[0]
    assert run_id is not None and tags == 8
    behind: list[int] = []
    put_back = 0
    real = finder_tags.tag_moved

    def tagging(where: Path, tag: str) -> Any:
        nonlocal put_back
        with sqlite3.connect(cfg.database) as conn:  # what a crash now would leave
            undone = conn.execute(
                "SELECT COUNT(*) FROM index_changes WHERE run_id = ? AND target = ? "
                "AND status = 'undone'",
                (run_id, "operations.finder_tag"),
            ).fetchone()[0]
        behind.append(undone - put_back)
        put_back += 1
        return real(where, tag)

    monkeypatch.setattr("file_librarian.undo.tag_moved", tagging)
    with Store.open(cfg.database) as store:
        undo_run(store, run_id, config=load_config(path))
    assert len(behind) == 8 and max(behind) <= 1, behind
