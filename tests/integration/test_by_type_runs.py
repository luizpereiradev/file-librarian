"""Runs with ``provider: by-type``: no AI, no network, names kept; and moving up to an AI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import pipeline, scheduler
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config, load_config
from file_librarian.db.store import Store
from file_librarian.fix import fix_file
from file_librarian.locales import KINDS, LOCALES
from file_librarian.models import FileStatus, RunTrigger
from file_librarian.providers.by_type import ByTypeProvider
from file_librarian.providers.fake import FakeProvider
from tests._helpers import (
    FakeClaude,
    answer,
    fake_config,
    library,
    make_image,
    make_old,
    put,
    row_for,
    rows,
    write_config,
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
    assert flib("search", "beach")[0] in (0, 1)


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


def test_text_in_images_is_read_only_for_search_inside_files(
    downloads: Path, fake_ocr: Path
) -> None:
    make_old(make_image(downloads / "one.png", 40, 30))
    run(config(downloads))
    assert not fake_ocr.exists()
    make_old(make_image(downloads / "two.png", 50, 30))
    run(config(downloads, search={"text": {"enabled": True}}))
    assert fake_ocr.exists()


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


def test_the_days_caps_do_not_hold_back_files_that_cost_nothing(downloads: Path) -> None:
    cfg = config(downloads, limits={"max_cost_usd_per_run": 0.01, "max_cost_usd_per_day": 0.01})
    for i in range(3):
        put(downloads, f"note-{i}.txt", f"note {i}".encode())
        pipeline.run(cfg, ByTypeProvider(), simulate=False, trigger=RunTrigger.SCHEDULE)
        assert row_for(cfg, f"note-{i}.txt").status is FileStatus.ORGANIZED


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
