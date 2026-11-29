"""``naming.keep_original``: files are sorted into their categories, never renamed.

Every folder is a temporary one under the fake home and the provider is the
offline fake one; nothing real is touched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import pipeline
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config, ConfigError, parse_config
from file_librarian.db.store import Store
from file_librarian.fix import fix_file
from file_librarian.models import FileStatus
from file_librarian.providers.fake import FakeProvider
from file_librarian.search import search
from file_librarian.undo import undo_run
from tests._helpers import answer, fake_config, library, put, row_for, rows, write_config

pytestmark = pytest.mark.integration
runner = CliRunner()

KEEP = "naming: {keep_original: true}\n"
SURE = 0.95  # above the rename threshold: without the switch, these files are renamed


def keeping(downloads: Path, **kw: Any) -> Config:
    return fake_config(downloads, naming={"keep_original": True}, **kw)


def bill(name: str = "power bill", description: str = "Electricity bill from Acme") -> Any:
    return answer("Finance", name, SURE, description=description, tags=["electricity"])


def finance(downloads: Path) -> list[str]:
    return sorted(p.name for p in (library(downloads) / "Finance").iterdir())


# --- the setting ---------------------------------------------------------------------


def test_it_is_off_by_default_and_must_be_a_yes_or_no(downloads: Path) -> None:
    assert not fake_config(downloads).naming.keep_original
    assert keeping(downloads).naming.keep_original
    with pytest.raises(ConfigError, match="keep_original"):
        parse_config({"provider": {"name": "fake", "model": "x"}, "naming": {"keep_original": []}})
    with pytest.raises(ConfigError, match="keep_orignal"):  # a typo is refused, not ignored
        parse_config({"provider": {"name": "fake", "model": "x"}, "naming": {"keep_orignal": 1}})


def test_check_config_says_names_are_kept_and_warns_about_an_inputs_rename(
    tmp_path: Path, downloads: Path
) -> None:
    plain = write_config(tmp_path, downloads)
    result = runner.invoke(app, ["check-config", "-c", str(plain)])
    assert result.exit_code == 0, result.output
    assert "keep_original" not in result.output

    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    extra = KEEP + (
        f"inputs:\n  - {downloads}\n"
        f"  - {{path: {desktop}, category: Other, only: ['*.png'], rename: true}}\n"
    )
    path = tmp_path / "keep.yaml"
    path.write_text(f"provider: {{name: fake, model: x}}\n{extra}", encoding="utf-8")
    result = runner.invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0, result.output
    assert "names: kept as they arrive (naming.keep_original)" in result.stdout
    assert f"input {desktop} has `rename: true`, which does nothing" in result.stderr


# --- run and simulate ----------------------------------------------------------------


def test_a_run_files_under_the_original_name_and_search_still_finds_it(downloads: Path) -> None:
    cfg = keeping(downloads)
    put(downloads, "scan001.txt", b"Electricity bill, November")
    outcome = pipeline.run(cfg, FakeProvider({"scan001.txt": bill()}), simulate=False)

    assert finance(downloads) == ["scan001.txt"]  # no AI name, no date in front
    assert outcome.report is not None
    [item] = outcome.report.items
    assert item.note == "category Finance, original name kept"
    row = row_for(cfg, "scan001.txt")
    assert row.status is FileStatus.ORGANIZED and row.current_name == "scan001.txt"
    assert row.name_choice is None  # no rename was considered
    # What the AI read is indexed all the same: the description and tags find the file.
    assert row.description == "Electricity bill from Acme" and row.tags == ["electricity"]
    with Store.open(cfg.database) as store:
        for words in ("electricity bill", "acme"):
            hits = search(store, words)
            assert [Path(h.path).name for h in hits] == ["scan001.txt"], words


def test_without_the_switch_the_same_file_is_renamed(downloads: Path, cfg: Config) -> None:
    put(downloads, "scan001.txt", b"Electricity bill, November")
    pipeline.run(cfg, FakeProvider({"scan001.txt": bill()}), simulate=False)
    [name] = finance(downloads)
    assert name.endswith("_power-bill.txt")


def test_only_the_safety_rules_and_a_collision_change_a_kept_name(downloads: Path) -> None:
    cfg = keeping(downloads)
    finance_folder = library(downloads) / "Finance"
    finance_folder.mkdir(parents=True)
    put(finance_folder, "Report.TXT", b"already here")  # taken: the new one gets -2
    put(downloads, "Report.TXT", b"Quarterly report")
    put(downloads, "Budget: draft 2.Final.txt", b"Budget")
    put(downloads, "Ångstrom notes.txt", b"Notes")  # decomposed: stored composed
    long = "a" * 200 + ".txt"  # longer than naming.max_length: kept whole all the same
    put(downloads, long, b"Long")
    provider = FakeProvider(default=answer("Finance", "something else", SURE))
    pipeline.run(cfg, provider, simulate=False)

    assert finance(downloads) == sorted(
        [
            "Budget- draft 2.Final.txt",  # ':' is not a safe name character on macOS
            "Report-2.TXT",  # the extension and its case are kept
            "Report.TXT",
            "Ångstrom notes.txt",
            long,
        ]
    )


def test_a_fixed_category_inputs_rename_is_overruled(downloads: Path, tmp_path: Path) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    cfg = keeping(
        downloads,
        inputs=[str(downloads), {"path": str(desktop), "category": "Images", "rename": True}],
    )
    put(desktop, "holiday beach.jpg", b"pixels")
    pipeline.run(cfg, FakeProvider(), simulate=False)
    assert [p.name for p in (library(downloads) / "Images").iterdir()] == ["holiday beach.jpg"]
    entry = cfg.inputs[1]
    assert not cfg.renames_by_rule(entry)
    assert "without AI, and keeps its name." in cfg.input_summary(entry)


def test_simulate_shows_the_kept_name_and_moves_nothing(tmp_path: Path, downloads: Path) -> None:
    config_file = write_config(tmp_path, downloads, "{name: fake, model: offline}", KEEP)
    put(downloads, "scan001.txt", b"Electricity bill, November")
    result = runner.invoke(app, ["simulate", "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert "scan001.txt" in result.stdout and "original name kept" in result.stdout
    assert "_scan001" not in result.stdout
    assert (downloads / "scan001.txt").exists()
    assert not library(downloads).exists() or not any(library(downloads).rglob("*.txt"))


# --- undo, fix, reprocess --------------------------------------------------------------


def test_undo_puts_the_file_back(downloads: Path) -> None:
    cfg = keeping(downloads)
    put(downloads, "scan001.txt", b"Electricity bill")
    outcome = pipeline.run(cfg, FakeProvider({"scan001.txt": bill()}), simulate=False)
    assert outcome.report is not None and outcome.report.run_id is not None
    with Store.open(cfg.database) as store:
        undo_run(store, outcome.report.run_id, config=cfg)
    assert (downloads / "scan001.txt").read_bytes() == b"Electricity bill"
    assert finance(downloads) == []


def test_a_name_set_by_hand_wins_and_a_category_fix_keeps_the_name(downloads: Path) -> None:
    cfg = keeping(downloads)
    put(downloads, "scan001.txt", b"Electricity bill")
    put(downloads, "scan002.txt", b"Water bill")
    provider = FakeProvider({"scan001.txt": bill(), "scan002.txt": bill("water bill")})
    pipeline.run(cfg, provider, simulate=False)
    with Store.open(cfg.database) as store:
        report = fix_file(cfg, store, library(downloads) / "Finance" / "scan001.txt", name="power")
        assert report.destination == library(downloads) / "Finance" / "power.txt"
        moved = fix_file(
            cfg, store, library(downloads) / "Finance" / "scan002.txt", category="Other"
        )
        assert moved.destination == library(downloads) / "Other" / "scan002.txt"


def test_reprocess_keeps_names_and_rename_gives_back_the_first_one(downloads: Path) -> None:
    plain = fake_config(downloads)
    put(downloads, "scan001.txt", b"Electricity bill")
    put(downloads, "scan002.txt", b"Water bill")
    provider = FakeProvider({"scan001.txt": bill(), "scan002.txt": bill("water bill")})
    pipeline.run(plain, provider, simulate=False)  # renamed by the AI, switch off
    renamed = finance(downloads)
    assert all(not n.startswith("scan") for n in renamed)
    water = next(n for n in renamed if "water" in n)
    with Store.open(plain.database) as store:  # the user names one file by hand
        fix_file(plain, store, library(downloads) / "Finance" / water, name="water")

    cfg = keeping(downloads)
    with Store.open(cfg.database) as store:
        selection = rp.select(cfg, store)  # names kept unless --rename
        planned = rp.plan_reprocess(selection.targets, provider, cfg, store)
        assert planned.moves() == []
        selection = rp.select(cfg, store, rename=True)
        planned = rp.plan_reprocess(selection.targets, provider, cfg, store)
        rp.apply(planned, cfg, store, provider="fake", model="x")
    # The AI's name goes, the user's stays.
    assert finance(downloads) == ["scan001.txt", "water.txt"]
    assert row_for(cfg, "scan001.txt").current_name == "scan001.txt"
    [run] = rows(cfg, "SELECT id FROM runs WHERE trigger = 'reprocess'")
    with Store.open(cfg.database) as store:
        undo_run(store, run["id"], config=cfg)
    assert finance(downloads) == sorted([n for n in renamed if n != water] + ["water.txt"])
