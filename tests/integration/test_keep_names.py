"""``naming.keep_original``: files are sorted into their categories, never renamed.

Every folder is a temporary one under the fake home and the provider is the
offline fake one; nothing real is touched.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import i18n, pipeline
from file_librarian import reprocess as rp
from file_librarian.cli import app
from file_librarian.config import Config, ConfigError, parse_config
from file_librarian.db.store import Store
from file_librarian.fix import fix_file
from file_librarian.i18n.core import detail
from file_librarian.models import FileStatus
from file_librarian.providers.fake import FakeProvider
from file_librarian.reconcile import reconcile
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


def reprocess_rename(cfg: Config, provider: FakeProvider) -> rp.ReprocessPlan:
    """``flib reprocess --rename`` as the command runs it, applied; its plan."""
    with Store.open(cfg.database) as store:
        store.conn.execute("DELETE FROM classification_cache")  # the provider's answers count
        selection = rp.select(cfg, store, rename=True)
        planned = rp.plan_reprocess(
            selection.targets, provider, cfg, store, restore=selection.restore
        )
        rp.apply(planned, cfg, store, provider="fake", model="x")
    return planned


def ai_named(downloads: Path, name: str, content: bytes, subject: str) -> tuple[Path, Any]:
    """``name`` filed into Finance and renamed by the AI (switch off); its path, its answer."""
    put(downloads, name, content)
    reply = bill(subject)
    pipeline.run(fake_config(downloads), FakeProvider({name: reply}), simulate=False)
    path = row_for(fake_config(downloads), name).current_path
    assert path.parent.name == "Finance" and path.name != name
    return path, reply


def in_other(reply: Any) -> Any:
    return reply.model_copy(update={"category": "Other"})


def test_a_corrected_name_numbered_by_a_later_fix_is_not_given_back(downloads: Path) -> None:
    path, reply = ai_named(downloads, "scan002.txt", b"Water bill", "water bill")
    plain = fake_config(downloads)
    other = library(downloads) / "Other"
    other.mkdir(parents=True)
    put(other, "water.txt", b"another file")  # taken there: the fix adds -2
    with Store.open(plain.database) as store:
        fixed = fix_file(plain, store, path, name="water")
        moved = fix_file(plain, store, fixed.destination, category="Other")
    assert moved.destination == other / "water-2.txt"
    with Store.open(plain.database) as store:  # still sent to the AI as an example
        named = [c.new_value for c in store.current_corrections() if c.field == "name"]
        assert named == ["water.txt"]
    cfg = keeping(downloads)
    reprocess_rename(cfg, FakeProvider({"water-2.txt": in_other(reply)}))
    assert sorted(p.name for p in other.iterdir()) == ["water-2.txt", "water.txt"]
    assert row_for(cfg, "scan002.txt").current_name == "water-2.txt"


def test_a_corrected_name_numbered_by_a_reprocess_move_is_not_given_back(
    downloads: Path,
) -> None:
    path, reply = ai_named(downloads, "scan002.txt", b"Water bill", "water bill")
    plain = fake_config(downloads)
    with Store.open(plain.database) as store:
        fix_file(plain, store, path, name="water")
    other = library(downloads) / "Other"
    other.mkdir(parents=True)
    put(other, "water.txt", b"another file")
    moving = FakeProvider({"water.txt": in_other(reply)})
    with Store.open(plain.database) as store:  # the category changes: Other/water-2.txt
        store.conn.execute("DELETE FROM classification_cache")
        selection = rp.select(plain, store)
        planned = rp.plan_reprocess(selection.targets, moving, plain, store)
        rp.apply(planned, plain, store, provider="fake", model="x")
    assert row_for(plain, "scan002.txt").current_path == other / "water-2.txt"
    reprocess_rename(keeping(downloads), FakeProvider({"water-2.txt": in_other(reply)}))
    assert row_for(plain, "scan002.txt").current_path == other / "water-2.txt"


def test_an_extension_changed_by_hand_is_never_undone(downloads: Path) -> None:
    path, reply = ai_named(downloads, "scan002.txt", b"Water bill", "water bill")
    plain = fake_config(downloads)
    by_hand = path.with_name("water.md")
    path.rename(by_hand)  # in Finder; reconcile records it as a name correction
    with Store.open(plain.database) as store:
        reconcile(plain, store)
    other = library(downloads) / "Other"
    other.mkdir(parents=True)
    put(other, "water.md", b"another file")
    with Store.open(plain.database) as store:
        moved = fix_file(plain, store, by_hand, category="Other")
    assert moved.destination == other / "water-2.md"
    cfg = keeping(downloads)
    reprocess_rename(cfg, FakeProvider({"water-2.md": in_other(reply)}))
    assert row_for(cfg, "scan002.txt").current_path == other / "water-2.md"


def test_the_arrival_name_keeps_the_current_extension(downloads: Path) -> None:
    put(downloads, "scan002.txt", b"Water bill")
    pipeline.run(fake_config(downloads), FakeProvider({"scan002.txt": bill()}), simulate=False)
    row = row_for(fake_config(downloads), "scan002.txt")
    assert rp.arrival_name(row) == "scan002.txt"
    assert rp.arrival_name(replace(row, current_name="power-bill.md")) == "scan002.md"


def test_files_an_inputs_rename_renamed_get_their_names_back_without_the_ai(
    downloads: Path, tmp_path: Path
) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    inputs = [str(downloads), {"path": str(desktop), "category": "Images", "rename": True}]
    put(desktop, "holiday beach.jpg", b"pixels")
    put(desktop, "city walk.jpg", b"more pixels")
    plain = fake_config(downloads, inputs=inputs)
    pipeline.run(plain, FakeProvider(), simulate=False)
    images = library(downloads) / "Images"
    renamed = sorted(p.name for p in images.iterdir())
    assert all(n[:4].isdigit() for n in renamed)  # the pattern's date in front
    walk = next(n for n in renamed if "city" in n)
    with Store.open(plain.database) as store:  # the user names one of them
        fix_file(plain, store, images / walk, name="walk")

    cfg = keeping(downloads, inputs=inputs)
    with Store.open(cfg.database) as store:
        assert rp.select(cfg, store).restore == []  # only --rename gives names back
    provider = FakeProvider({"walk.jpg": answer("Images", "walk", SURE)})
    planned = reprocess_rename(cfg, provider)
    # The renamed one is no longer filed by the rule alone; the other is never sent.
    assert [c.path.name for c in provider.calls] == ["walk.jpg"]
    assert sorted(p.name for p in images.iterdir()) == ["holiday beach.jpg", "walk.jpg"]
    reasons = [str(c.relocation.reason) for c in planned.changes if c.moves]
    assert reasons == ["original name restored"]
    row = row_for(cfg, "holiday beach.jpg")
    assert row.category == "Images" and row.filed_by_rule


def test_undo_of_a_restore_that_hit_a_collision(downloads: Path) -> None:
    path, reply = ai_named(downloads, "scan001.txt", b"Electricity bill", "power bill")
    put(path.parent, "scan001.txt", b"put there by hand")  # the arrival name is taken
    cfg = keeping(downloads)
    planned = reprocess_rename(cfg, FakeProvider({path.name: reply}))
    assert [str(c.relocation.reason) for c in planned.changes if c.moves] == [
        "category Finance, original name restored"
    ]
    assert finance(downloads) == ["scan001-2.txt", "scan001.txt"]
    [run] = rows(cfg, "SELECT id FROM runs WHERE trigger = 'reprocess'")
    with Store.open(cfg.database) as store:
        undo_run(store, run["id"], config=cfg)
    assert finance(downloads) == sorted([path.name, "scan001.txt"])
    assert (path.parent / "scan001.txt").read_bytes() == b"put there by hand"
    assert row_for(cfg, "scan001.txt").current_path == path


def test_the_reason_says_kept_for_rule_filed_files(downloads: Path, tmp_path: Path) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    cfg = keeping(downloads, inputs=[str(downloads), {"path": str(desktop), "category": "Images"}])
    put(desktop, "holiday beach.jpg", b"pixels")
    outcome = pipeline.run(cfg, FakeProvider(), simulate=False)
    assert outcome.report is not None
    [item] = outcome.report.items
    assert item.note == "category Images (input rule, no AI), original name kept"
    with i18n.using("pt-BR"):
        said = detail(item.note)
    assert said == "categoria Images (regra da entrada, sem IA), nome original mantido"


def test_a_rule_filed_file_gone_from_its_place_is_left_out(downloads: Path, tmp_path: Path) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    inputs = [str(downloads), {"path": str(desktop), "category": "Images", "rename": True}]
    put(desktop, "holiday beach.jpg", b"pixels")
    pipeline.run(fake_config(downloads, inputs=inputs), FakeProvider(), simulate=False)
    cfg = keeping(downloads, inputs=inputs)
    row = row_for(cfg, "holiday beach.jpg")
    row.current_path.unlink()
    with Store.open(cfg.database) as store:
        selection = rp.select(cfg, store, rename=True)
    assert selection.restore == []
    assert [path for path, _ in selection.left] == [row.current_path]


def test_a_rule_filed_name_given_back_goes_through_the_safety_rules(
    downloads: Path, tmp_path: Path
) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    inputs = [str(downloads), {"path": str(desktop), "category": "Images", "rename": True}]
    put(desktop, "a:b.jpg", b"pixels")
    put(desktop, "c\x01d.jpg", b"more pixels")
    pipeline.run(fake_config(downloads, inputs=inputs), FakeProvider(), simulate=False)
    images = library(downloads) / "Images"
    assert all(n[:4].isdigit() for n in (p.name for p in images.iterdir()))
    cfg = keeping(downloads, inputs=inputs)
    reprocess_rename(cfg, FakeProvider())
    # Each name is the one it arrived with, made safe as any destination is (":" and
    # control characters become "-"), never the raw one.
    assert sorted(p.name for p in images.iterdir()) == ["a-b.jpg", "c-d.jpg"]


def test_a_rule_filed_file_today_s_rules_call_sensitive_is_never_restored(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the switch on, ``reprocess --rename`` would give a rule-filed file its first
    name back; the sensitive check comes first: one today's rules catch stays where it
    is, under the name it has, marked sensitive."""
    import json

    from file_librarian import cli, sensitive
    from file_librarian.config import load_config

    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    put(desktop, "notas banco.txt", b"Lista\nsenha do banco: Hunter2Hunter2\n")
    inputs = [str(downloads), {"path": str(desktop), "category": "Docs", "rename": True}]
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: {json.dumps(inputs)}\nprovider: {{name: fake, model: x}}\n"
        "categories: [{name: Docs}, {name: Other}]\n",
        encoding="utf-8",
    )
    older = tuple(p for p in sensitive.SECRET_PATTERNS if "senha" not in p[1].pattern)
    with monkeypatch.context() as m:
        m.setattr(sensitive, "SECRET_PATTERNS", older)
        pipeline.run(load_config(path), FakeProvider(), simulate=False)
    cfg = load_config(path)
    ((filed, name),) = rows(cfg, "SELECT current_path, current_name FROM files")
    assert name != "notas banco.txt"  # the input's rule renamed it
    path.write_text(path.read_text(encoding="utf-8") + KEEP, encoding="utf-8")
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)
    provider = FakeProvider()
    monkeypatch.setattr(cli, "get_provider", lambda _config: provider)
    done = runner.invoke(app, ["reprocess", "--rename", "--yes", "-c", str(path)])
    assert done.exit_code == 0, done.output
    ((status, now, still),) = rows(cfg, "SELECT status, current_path, current_name FROM files")
    assert (status, now, still) == ("sensitive", filed, name)  # not restored, not moved
    assert Path(now).exists()
    assert provider.calls == []
