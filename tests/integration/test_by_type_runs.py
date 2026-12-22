"""Runs with ``provider: by-type``: no AI, no network, names kept; and moving up to an AI."""

from __future__ import annotations

import json
import plistlib
import socket
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import executor, finder_tags, pipeline, scheduler, status
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config, load_config
from file_librarian.db.store import Store
from file_librarian.executor import write_comments
from file_librarian.fix import fix_file
from file_librarian.locales import KINDS, LOCALES
from file_librarian.models import FileContext, FileStatus, RunMode, RunTrigger
from file_librarian.providers.by_type import ByTypeProvider
from file_librarian.providers.fake import FakeProvider
from file_librarian.spotlight import FINDER_COMMENT, read_comment
from file_librarian.ui import suggested
from file_librarian.undo import undo_file, undo_run
from tests._helpers import (
    Crash,
    FakeClaude,
    answer,
    fake_config,
    library,
    make_old,
    make_scan,
    put,
    row_for,
    rows,
    write_config,
    write_xattr,
)

pytestmark = [pytest.mark.integration, pytest.mark.demo]  # demo: the real ``cli.demo_mode``

runner = CliRunner()

NAMES = [LOCALES["en"].kind_categories[kind].name for kind in KINDS]
CATEGORIES = [{"name": n} for n in [*NAMES, "Other"]]
CLAUDE = "{name: claude-code, model: haiku}"


def config(downloads: Path, **kw: object) -> Config:
    return fake_config(
        downloads, **({"provider": {"name": "by-type"}, "categories": CATEGORIES} | kw)
    )


def run(cfg: Config) -> pipeline.Outcome:
    return pipeline.run(cfg, ByTypeProvider(), simulate=False)


def write(folder: Path, downloads: Path, provider: str = "{name: by-type}") -> Path:
    return write_config(folder, downloads, provider, f"categories: {json.dumps(CATEGORIES)}\n")


def switch(path: Path, provider: str = CLAUDE) -> None:
    """What someone moving up does: another ``provider:``, the rest as it was."""
    text = path.read_text(encoding="utf-8")
    assert "{name: by-type}" in text
    path.write_text(text.replace("{name: by-type}", provider), encoding="utf-8")


def flib(*args: str, stdin: str = "") -> tuple[int, str]:
    result = runner.invoke(app, list(args), input=stdin)
    return result.exit_code, result.stdout + result.stderr


# --- a run ------------------------------------------------------------------------------------


def test_files_go_to_the_folder_of_their_type_with_their_names(downloads: Path) -> None:
    files = {
        "Document (1).pdf": "Documents",
        "Sums.XLSX": "Spreadsheets",
        "beach.jpg": "Images",
        "backup.tar.gz": "Archives",
        "setup.dmg": "Installers",
        "tool.py": "Code and data",
        "thing.qqq": "Other",
        "README": "Other",
    }
    for i, name in enumerate(files):
        put(downloads, name, f"content {i}".encode())
    put(downloads / "project", "main.py", b"x = 1")
    make_old(downloads / "project")
    cfg = config(downloads)
    run(cfg)
    lib = library(downloads)
    for name, category in files.items():
        assert (lib / category / name).is_file(), name
    assert (lib / "Other" / "project" / "main.py").is_file()
    assert not (lib / cfg.review_folder).exists()
    with Store.open(cfg.database) as store:
        for row in store.all_files():
            assert row.status is FileStatus.ORGANIZED
            # Nothing was invented, and the row says who filed it.
            assert (row.description, row.confidence, row.provider) == (None, None, "by-type")
            assert not row.filed_by_rule
    (cost,) = rows(cfg, "SELECT cost_usd FROM runs")
    assert not cost[0]


def test_a_run_and_a_search_open_no_socket(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a socket was used")

    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, refused)
    path = write(tmp_path, downloads)
    make_old(make_scan(downloads / "beach.png", "a day at the beach"))
    put(downloads, "notes.txt", b"notes")
    code, out = flib("run", "-c", str(path))
    assert code == 0 and "2 organized" in out, out
    code, out = flib("search", "beach", "-c", str(path))
    assert code == 0 and "beach.png" in out and "notes.txt" not in out, out


def test_secrets_stay_in_place_and_undo_puts_the_rest_back(tmp_path: Path, downloads: Path) -> None:
    path = write(tmp_path, downloads)
    secret = put(downloads, "id_rsa", b"a key")
    photo = put(downloads, "beach.jpg", b"a photo")
    code, out = flib("run", "-c", str(path))
    assert code == 0, out
    assert secret.exists() and not photo.exists()
    code, out = flib("undo", "-c", str(path))
    assert code == 0, out
    assert photo.exists()


@pytest.mark.parametrize("fixed", [False, True])
@pytest.mark.parametrize("name", ["shot.png", "scan.pdf"])
def test_a_picture_of_a_key_stays_where_it_is(name: str, fixed: bool, downloads: Path) -> None:
    shot = make_old(make_scan(downloads / name, "the key: sk-ant-api03-" + "q" * 40))
    plain = make_old(make_scan(downloads / f"plain-{name}", "a day at the beach, with friends"))
    rule = {"inputs": [{"path": str(downloads), "category": "Images"}]} if fixed else {}
    cfg = config(downloads, **rule)
    run(cfg)
    assert shot.exists() and row_for(cfg, name).status is FileStatus.SENSITIVE
    assert not plain.exists()
    assert row_for(cfg, plain.name).status is FileStatus.ORGANIZED


def test_with_no_category_for_the_rest_a_file_waits_in_review(
    tmp_path: Path, downloads: Path
) -> None:
    for name in ("beach.jpg", "thing.qqq", "song.mp3"):
        put(downloads, name, name.encode())
    path = write_config(
        tmp_path, downloads, "{name: by-type}", "categories: [{name: Images}, {name: Contracts}]\n"
    )
    code, out = flib("simulate", "-c", str(path))
    assert code == 0 and "no category for its type: Audio" in " ".join(out.split()), out
    assert flib("run", "-c", str(path))[0] == 0
    cfg = load_config(path)
    lib = library(downloads)
    assert (lib / "Images" / "beach.jpg").is_file() and not (lib / "Contracts").exists()
    for name, lacks in (("thing.qqq", "Other"), ("song.mp3", "Audio")):
        assert (lib / cfg.review_folder / name).is_file()
        row = row_for(cfg, name)
        assert (row.status, row.review_category) == (FileStatus.REVIEW, lacks)
        assert (row.description, row.confidence) == (None, None)
        # The Review page can add the category it lacks.
        assert isinstance(suggested.judge(cfg, path, lacks), suggested.Proposal)


@pytest.mark.parametrize("trigger", ["schedule", "watch"])
def test_automatic_runs_work_and_can_be_scheduled(
    trigger: str, tmp_path: Path, downloads: Path
) -> None:
    path = write(tmp_path, downloads)
    photo = put(downloads, "beach.jpg", b"a photo")
    code, out = flib("run", "--trigger", trigger, "-c", str(path))
    assert code == 0 and "paused" not in out, out
    assert not photo.exists()
    code, out = flib("schedule", "-c", str(path), "--no-check")
    assert code == 0, out
    assert scheduler.plist_path().exists()


def test_what_an_ai_spent_today_neither_caps_nor_is_shown(tmp_path: Path, downloads: Path) -> None:
    """Switched from an AI the same day, with the daily cap reached."""
    path = write(tmp_path, downloads)
    cfg = load_config(path)
    with Store.open(cfg.database) as store:
        spent = store.start_run(RunMode.RUN, RunTrigger.SCHEDULE)
        store.finish_run(spent, seen=1, moved=0, review=0, errors=0, cost_usd=50.0)
    put(downloads, "note.txt", b"note")
    outcome = pipeline.run(cfg, ByTypeProvider(), simulate=False, trigger=RunTrigger.SCHEDULE)
    assert not outcome.day_cap_reached
    assert row_for(cfg, "note.txt").status is FileStatus.ORGANIZED
    with Store.open(cfg.database) as store:  # what the AI's run noted when it stopped
        store.set_meta(status.DAY_CAP_KEY, datetime.now().astimezone().date().isoformat())
    assert not status.collect(cfg).day_cap_reached
    code, out = flib("schedule", "-c", str(path), "--no-check")
    assert code == 0, out
    code, out = flib("status", "-c", str(path))
    assert code == 0 and "Automatic runs today" not in out and "cap" not in out, out
    code, out = flib("status", "--json", "-c", str(path))
    assert json.loads(out)["today"] == {
        "automatic_cost_usd": 50.0,
        "max_cost_usd_per_day": None,
        "cap_reached": False,
    }
    switch(path)  # with an AI again, both count
    assert status.collect(load_config(path)).day_cap_reached
    assert "Automatic runs today: US$ 50.0000 of" in flib("status", "-c", str(path))[1]


def test_simulate_asks_nothing_and_says_why(tmp_path: Path, downloads: Path) -> None:
    path = write(tmp_path, downloads)
    photo = put(downloads, "beach.jpg", b"a photo")
    code, out = flib("simulate", "-c", str(path))
    assert code == 0, out
    assert "(by type, no AI)" in " ".join(out.split())
    assert "Send " not in out and photo.exists()


# --- moving up to an AI ----------------------------------------------------------------------


def reprocess(cfg: Config, provider: FakeProvider, *, rename: bool = False) -> rp.ReprocessPlan:
    with Store.open(cfg.database) as store:
        selection = rp.select(cfg, store, rename=rename)
        planned = rp.plan_reprocess(selection.targets, provider, cfg, store)
        rp.apply(planned, cfg, store, provider="fake", model="x")
    return planned


def test_an_ai_later_gives_names_descriptions_and_categories(downloads: Path) -> None:
    for name in ("scan1.txt", "scan2.txt", "mine.txt"):
        put(downloads, name, name.encode())
    cfg = config(downloads)
    run(cfg)
    lib = library(downloads)
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, lib / "Documents" / "mine.txt", category="Other")
    # The next step: an AI, and a finer category beside the types'.
    cfg = config(
        downloads,
        provider={"name": "fake", "model": "x"},
        categories=[{"name": "Manuals"}, *CATEGORIES],
    )
    provider = FakeProvider(
        {
            "scan1.txt": answer("Manuals", "printer-manual", 0.95, description="A printer manual."),
            "scan2.txt": answer("Documents", "garden-plan", 0.95, description="A garden plan."),
            "mine.txt": answer("Manuals", "x", 0.95, description="Mine."),
        }
    )
    reprocess(cfg, provider, rename=True)
    first = row_for(cfg, "scan1.txt")
    assert first.category == "Manuals" and "printer-manual" in first.current_path.name
    assert first.description == "A printer manual."
    second = row_for(cfg, "scan2.txt")
    assert second.category == "Documents" and "garden-plan" in second.current_path.name
    assert row_for(cfg, "mine.txt").category == "Other"  # a correction wins


def test_when_nothing_moves_only_files_with_no_description_get_one(
    tmp_path: Path, downloads: Path, fake_claude: FakeClaude
) -> None:
    path = write(tmp_path, downloads)
    put(downloads, "typed.txt", b"filed by type")
    assert flib("run", "-c", str(path))[0] == 0
    put(downloads, "read.txt", b"filed by an AI")
    said = answer("Documents", "x", 0.75, description="Read by an AI.")
    pipeline.run(load_config(path), FakeProvider({"read.txt": said}), simulate=False)
    cfg = load_config(path)
    with Store.open(cfg.database) as store, store.transaction():
        store.conn.execute(
            "UPDATE files SET description = 'Read by an AI.', confidence = 0.75, "
            "provider = 'fake', model = 'x' WHERE original_name = 'read.txt'"
        )
    before = row_for(cfg, "read.txt")
    switch(path)
    code, out = flib("reprocess", "-c", str(path), stdin="y\ny\n")
    assert code == 0 and "Record the description of 1 file that had none?" in out, out
    assert row_for(cfg, "typed.txt").description == "An electricity invoice."
    assert row_for(cfg, "read.txt") == before
    assert flib("undo", "-c", str(path))[0] == 0
    assert row_for(cfg, "typed.txt").description is None


def test_the_first_description_of_a_file_that_stays_is_its_spotlight_comment(
    tmp_path: Path, downloads: Path, fake_claude: FakeClaude
) -> None:
    path = write(tmp_path, downloads)
    put(downloads, "typed.txt", b"filed by type")
    assert flib("run", "-c", str(path))[0] == 0
    typed = library(downloads) / "Documents" / "typed.txt"
    assert typed.is_file() and read_comment(typed) is None
    assert flib("reprocess", "-c", str(path))[0] == 0  # still by type: still nothing to say
    assert read_comment(typed) is None

    switch(path)
    code, out = flib("reprocess", "-c", str(path), stdin="y\ny\n")
    assert code == 0, out
    assert read_comment(typed) == row_for(load_config(path), "typed.txt").description
    assert read_comment(typed) == "An electricity invoice."
    code, out = flib("undo", "-c", str(path))
    assert code == 0, out
    assert typed.is_file() and read_comment(typed) is None


@pytest.mark.parametrize("category", ["Documents", "Manuals"])
@pytest.mark.parametrize("newest_first", [True, False])
def test_undo_leaves_no_comment_of_a_first_description(
    category: str, newest_first: bool, downloads: Path
) -> None:
    source = put(downloads, "scan.txt", b"scan")
    cfg = config(downloads)
    run(cfg)
    filed = library(downloads) / "Documents" / "scan.txt"
    assert read_comment(filed) is None
    assert rows(cfg, "SELECT spotlight_comment FROM operations")[0][0] is None

    # A real provider's name (demo mode writes no comment); the answers are the fake's.
    ai = config(downloads, provider={"name": "anthropic", "model": "claude-haiku-5-5"},
                categories=[{"name": "Manuals"}, *CATEGORIES])  # fmt: skip
    said = answer(category, "x", 0.95, description="A printer manual.")
    reprocess(ai, FakeProvider({"scan.txt": said}))
    assert read_comment(library(downloads) / category / "scan.txt") == "A printer manual."

    with Store.open(ai.database) as store:
        if newest_first or category != "Documents":  # a later move is undone first
            assert undo_run(store, config=ai).warnings == []
            assert filed.is_file() and read_comment(filed) is None
        first = int(rows(ai, "SELECT min(id) FROM runs")[0][0])
        assert undo_run(store, first, config=ai).warnings == []
    assert source.is_file() and read_comment(source) is None


AI = {"name": "anthropic", "model": "claude-haiku-5-5"}
"""A real provider's name (demo mode writes no comment); the answers are the fake's."""


def moved_twice(downloads: Path, cfg: Config) -> Path:
    """``scan.txt`` filed by its type, moved to Other by a fix and back by another."""
    put(downloads, "scan.txt", b"scan")
    run(cfg)
    lib = library(downloads)
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, lib / "Documents" / "scan.txt", category="Other")
        fix_file(cfg, store, lib / "Other" / "scan.txt", category="Documents")
    filed = lib / "Documents" / "scan.txt"
    assert filed.is_file()
    return filed


def described(cfg: Config, category: str = "Documents") -> None:
    said = answer(category, "x", 0.95, description="A printer manual.")
    with Store.open(cfg.database) as store:
        targets = rp.select(cfg, store, override_corrections=True).targets
        planned = rp.plan_reprocess(targets, FakeProvider({"scan.txt": said}), cfg, store)
        rp.apply(planned, cfg, store, provider="anthropic", model="x")


@pytest.mark.parametrize("described_before", [False, True])
def test_a_file_replaced_before_applying_gets_nothing_of_the_old_one(
    described_before: bool, downloads: Path
) -> None:
    filed = moved_twice(downloads, config(downloads))
    cfg = config(downloads, provider=AI)
    if described_before:  # only its comment is missing
        described(config(downloads, provider=AI, spotlight={"comment": False}))
    before = row_for(cfg, "scan.txt")
    said = answer("Documents", "x", 0.95, description="A garden plan.")
    with Store.open(cfg.database) as store:
        targets = rp.select(cfg, store, override_corrections=True).targets
        planned = rp.plan_reprocess(targets, FakeProvider({"scan.txt": said}), cfg, store)
        assert len(planned.changes) == 1 and planned.moves() == []
        assert len(planned.uncommented) == int(described_before)
        filed.unlink()
        filed.write_bytes(b"something else")
        report = rp.apply(planned, cfg, store, provider="anthropic", model="x").report
        [item] = report.items
        assert (item.status, item.note) == (FileStatus.SKIPPED, "changed since it was checked")
        written, problems = write_comments([c.relocation for c in planned.uncommented], cfg, store)
    assert written == 0 and len(problems) == int(described_before)
    assert read_comment(filed) is None
    after = row_for(cfg, "scan.txt")
    assert (after.description, after.provider) == (before.description, before.provider)


def test_undoing_the_first_move_alone_removes_a_comment_written_after_later_ones(
    downloads: Path,
) -> None:
    filed = moved_twice(downloads, config(downloads))
    cfg = config(downloads, provider=AI)
    described(cfg)
    assert read_comment(filed) == "A printer manual."
    with Store.open(cfg.database) as store:
        first = int(rows(cfg, "SELECT min(run_id) FROM operations")[0][0])
        report = undo_run(store, first, config=cfg)
    assert len(report.restored) == 1 and report.warnings == []
    assert read_comment(downloads / "scan.txt") is None


def test_undoing_a_move_within_the_library_keeps_the_comment(downloads: Path) -> None:
    filed = moved_twice(downloads, config(downloads))
    cfg = config(downloads, provider=AI)
    described(cfg)
    other = library(downloads) / "Other" / "scan.txt"
    with Store.open(cfg.database) as store:
        assert len(undo_file(store, filed, config=cfg).restored) == 1
        assert row_for(cfg, "scan.txt").description == "A printer manual."
        assert read_comment(other) == "A printer manual."
        assert len(undo_file(store, other, config=cfg).restored) == 1
        assert read_comment(filed) == "A printer manual."
        assert len(undo_file(store, filed, config=cfg).restored) == 1
    assert read_comment(downloads / "scan.txt") is None


@pytest.mark.parametrize("own", [False, True])
def test_a_comment_a_crash_left_out_is_written_by_the_next_reprocess(
    own: bool,
    tmp_path: Path,
    downloads: Path,
    fake_claude: FakeClaude,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = write(tmp_path, downloads)
    filed = moved_twice(downloads, load_config(path))
    switch(path)
    cfg = load_config(path)
    again = ["reprocess", "--override-corrections", "-c", str(path)]

    def crash(*_args: object, **_kwargs: object) -> None:
        raise Crash

    with monkeypatch.context() as patch:
        patch.setattr(executor, "_comment", crash)
        with pytest.raises(Crash):
            runner.invoke(app, [*again, "--yes"])
    before = row_for(cfg, "scan.txt")
    assert before.description == "An electricity invoice." and read_comment(filed) is None
    if own:
        text = plistlib.dumps("my own note", fmt=plistlib.FMT_BINARY)
        write_xattr(filed, FINDER_COMMENT, text)

    runs = rows(cfg, "SELECT count(*) FROM runs")[0][0]
    code, out = flib(*again, stdin="y\ny\n")
    assert code == 0, out
    if own:
        assert "Spotlight" not in out
        assert read_comment(filed) == "my own note"
        return
    assert "Write the missing Spotlight comments?" in out, out
    assert "1 Spotlight comment written." in out
    assert read_comment(filed) == "An electricity invoice."
    assert row_for(cfg, "scan.txt") == before
    assert rows(cfg, "SELECT count(*) FROM runs")[0][0] == runs  # not a run: undo is as it was
    with Store.open(cfg.database) as store:
        first = int(rows(cfg, "SELECT min(run_id) FROM operations")[0][0])
        assert undo_run(store, first, config=cfg).warnings == []
    assert read_comment(downloads / "scan.txt") is None


def uncommented(downloads: Path, path: Path) -> Path:
    """A file an AI described while ``spotlight.comment`` was off."""
    filed = moved_twice(downloads, load_config(path))
    described(config(downloads, provider=AI, spotlight={"comment": False}))
    assert row_for(load_config(path), "scan.txt").description and read_comment(filed) is None
    return filed


def test_only_comments_missing_without_a_keyboard_is_no_failure(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path, downloads)
    # By type: nothing to send, and what an AI said earlier is still the description.
    filed = uncommented(downloads, path)
    args = ("reprocess", "--override-corrections", "-c", str(path))
    with monkeypatch.context() as patch:
        patch.setattr("file_librarian.cli._at_terminal", lambda: False)
        code, out = flib(*args)
        assert code == 0, out
        assert "1 file that stays where it is gets its description" in " ".join(out.split())
        assert "nothing was written" in out and "--yes" in out
        assert read_comment(filed) is None
        code, out = flib(*args, "--yes")
    assert code == 0 and "1 Spotlight comment written." in out, out
    assert read_comment(filed) == "A printer manual."
    code, out = flib(*args)
    assert code == 0 and "Spotlight" not in out, out


@pytest.mark.parametrize("comment", [True, False])
def test_comments_on_files_that_stay_are_announced_when_others_move(
    comment: bool, tmp_path: Path, downloads: Path
) -> None:
    path = write(tmp_path, downloads)
    filed = uncommented(downloads, path)
    # Filed while its type had no category: with one, it moves.
    put(downloads, "sums.csv", b"1,2")
    run(config(downloads, categories=[c for c in CATEGORIES if c["name"] != "Spreadsheets"]))
    if not comment:
        text = path.read_text(encoding="utf-8")
        path.write_text(text + "spotlight: {comment: false}\n", encoding="utf-8")
    code, out = flib("reprocess", "--override-corrections", "-c", str(path), stdin="y\n")
    assert code == 0 and "Move 1 file" in out, out
    assert (library(downloads) / "Spreadsheets" / "sums.csv").is_file()
    announced = "1 file that stays where it is gets its description" in " ".join(out.split())
    assert announced is comment
    assert read_comment(filed) == ("A printer manual." if comment else None)


def test_a_comment_a_crash_left_out_of_date_follows_the_next_description(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    filed = moved_twice(downloads, config(downloads))
    cfg = config(downloads, provider=AI)

    def says(text: str) -> None:
        said = FakeProvider({"scan.txt": answer("Documents", "x", 0.95, description=text)})
        with Store.open(cfg.database) as store:
            store.conn.execute("DELETE FROM classification_cache")
            targets = rp.select(cfg, store, override_corrections=True).targets
            planned = rp.plan_reprocess(targets, said, cfg, store)
            rp.apply(planned, cfg, store, provider="anthropic", model="x")

    def crash(*_args: object, **_kwargs: object) -> None:
        raise Crash

    says("Old.")
    with monkeypatch.context() as patch:
        patch.setattr(executor, "follow", crash)
        with pytest.raises(Crash):
            says("New.")
    assert row_for(cfg, "scan.txt").description == "New." and read_comment(filed) == "Old."
    says("Newer.")
    assert read_comment(filed) == "Newer."


def test_a_file_whose_category_is_gone_loses_the_comment_with_the_description(
    downloads: Path,
) -> None:
    cfg = config(downloads)
    put(downloads, "scan.txt", b"scan")
    run(cfg)
    lib = library(downloads)
    ai = config(downloads, provider=AI)
    described(ai)
    with Store.open(ai.database) as store:
        fix_file(ai, store, lib / "Documents" / "scan.txt", category="Other")
        # Its folder is no longer a category's when the fix is undone.
        fewer = config(
            downloads, provider=AI, categories=[c for c in CATEGORIES if c["name"] != "Documents"]
        )
        undo_file(store, lib / "Other" / "scan.txt", config=fewer)
        assert row_for(ai, "scan.txt").status is FileStatus.SKIPPED
        assert read_comment(lib / "Documents" / "scan.txt") == "A printer manual."
        reprocessed = int(rows(ai, "SELECT id FROM runs WHERE trigger = 'reprocess'")[0][0])
        assert undo_run(store, reprocessed, config=fewer).warnings == []
    assert row_for(ai, "scan.txt").description is None
    assert read_comment(lib / "Documents" / "scan.txt") is None


def test_a_file_that_stays_with_nothing_to_write_is_not_read_again(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    filed = moved_twice(downloads, config(downloads))
    cfg = config(downloads, provider=AI)
    checked: list[Path] = []
    check = executor._unchanged

    def counted(ctx: FileContext) -> tuple[int, int] | None:
        checked.append(ctx.path)
        return check(ctx)

    monkeypatch.setattr(executor, "_unchanged", counted)
    described(cfg)
    assert checked == [filed]  # a first description and its comment
    described(cfg)
    assert checked == [filed]  # the same answer again
    finder_tags.write_xattr(filed, FINDER_COMMENT, None)
    described(cfg)
    assert checked == [filed, filed]  # its comment alone
    assert read_comment(filed) == "A printer manual."


def test_going_back_to_by_type_keeps_what_an_ai_said(downloads: Path) -> None:
    put(downloads, "scan.pdf", b"scan")
    ai = config(downloads, provider={"name": "fake", "model": "x"},
                categories=[{"name": "Manuals"}, *CATEGORIES])  # fmt: skip
    said = answer("Manuals", "x", 0.95, description="A printer manual.")
    pipeline.run(ai, FakeProvider({"scan.pdf": said}), simulate=False)
    cfg = config(downloads, categories=[{"name": "Manuals"}, *CATEGORIES])
    with Store.open(cfg.database) as store:
        planned = rp.plan_reprocess(rp.select(cfg, store).targets, ByTypeProvider(), cfg, store)
        rp.apply(planned, cfg, store, provider="by-type", model="none")
    row = row_for(cfg, "scan.pdf")
    assert (row.category, row.description) == ("Documents", "A printer manual.")


def test_reprocess_says_the_cost_and_asks_before_sending(
    tmp_path: Path, downloads: Path, fake_claude: FakeClaude
) -> None:
    path = write(tmp_path, downloads)
    put(downloads, "scan.pdf", b"a manual for the printer")
    assert flib("run", "-c", str(path))[0] == 0
    code, out = flib("reprocess", "-c", str(path))  # still by type: nothing to ask or send
    assert code == 0 and "no AI, nothing sent, no cost" in out, out
    code, out = flib("reprocess", "--fill-fields", "-c", str(path))
    assert code == 1 and "by-type, which has none" in out

    switch(path)
    code, out = flib("reprocess", "-c", str(path), stdin="n\n")
    assert "US$ 0.0" in out and "Send 1 file to claude-code?" in out, out
    assert asked(fake_claude) == []
    assert row_for(load_config(path), "scan.pdf").description is None
    # Without a keyboard to answer, --yes says so on purpose.
    code, out = flib("reprocess", "--yes", "-c", str(path))
    assert code == 0, out
    assert len(asked(fake_claude)) == 1
    assert row_for(load_config(path), "scan.pdf").description is not None


def asked(fake_claude: FakeClaude) -> list[object]:
    """The files sent to the fake ``claude``."""
    return [c for c in fake_claude.calls() if c["argv"][:2] != ["auth", "status"]]
