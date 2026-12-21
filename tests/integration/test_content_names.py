"""Screenshots named by what they show: an input with a fixed category and
``name: content``, end to end with the fake provider and the fake OCR helper.

Every folder is a temporary one under the fake home; nothing real is touched and
no model is called.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import pipeline
from file_librarian import reprocess as rp
from file_librarian.classifier import estimate_contexts, rule_decisions
from file_librarian.cli import app
from file_librarian.config import Config, ConfigError
from file_librarian.context import build_context
from file_librarian.db.store import Store
from file_librarian.doctor import redacted_config, redactor_for
from file_librarian.fix import fix_file
from file_librarian.models import FileStatus
from file_librarian.pipeline import rules_for
from file_librarian.providers.base import Usage
from file_librarian.providers.fake import FakeProvider
from file_librarian.scanner import scan
from file_librarian.ui.organize import _at_most_sent
from tests._helpers import OLD, answer, fake_config, make_image, make_scan, put, row_for

TEXT = "Sign in failed\nThe admin panel could not verify your account. Try again later."
"""What the fake OCR "reads" in a synthetic screenshot: enough to be sent."""
SHOT = "Screenshot 2026-12-20 at 14.32.11.png"
NAMED = answer(
    "Other",  # the model names another category: the input's wins
    "Login error on the admin panel",
    0.95,
    description="An error message on an admin panel's sign-in page.",
)


@pytest.fixture
def shots(fake_home: Path) -> Path:
    folder = fake_home / "Pictures" / "Screenshots"
    folder.mkdir(parents=True)
    return folder


def config(downloads: Path, shots: Path, **rules: Any) -> Config:
    overrides = rules.pop("overrides", {})
    entry: dict[str, Any] = {
        "path": str(shots),
        "category": "Screenshots",
        "name": "content",
        "layout": "{year}/{month}",
        **rules,
    }
    return fake_config(
        inputs=[str(downloads), entry],
        output_root=str(downloads.parent / "Organized"),
        categories=[{"name": "Screenshots", "rename": False}, {"name": "Other"}],
        **overrides,
    )


def scan_shot(folder: Path, text: str, name: str = SHOT) -> Path:
    """A screenshot whose text only the fake OCR reads, old enough to be taken."""
    return aged(make_scan(folder / name, text))


def picture(folder: Path, name: str, width: int = 800, height: int = 600) -> Path:
    """A screenshot with no text in it."""
    return aged(make_image(folder / name, width, height))


def aged(path: Path) -> Path:
    os.utime(path, (OLD, OLD))
    return path


def born(path: Path) -> date:
    return date.fromtimestamp(path.stat().st_birthtime)


def month_folder(cfg: Config, when: date) -> Path:
    return cfg.output_root / "Screenshots" / f"{when.year:04d}" / f"{when.month:02d}"


def test_without_the_option_a_fixed_category_asks_no_ai(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots, name="original")
    shot = scan_shot(shots, TEXT)
    when = born(shot)
    provider = FakeProvider()  # no answers: any call would fail the file

    outcome = pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    assert outcome.sent == 0
    assert (month_folder(cfg, when) / SHOT).exists()
    assert row_for(cfg, SHOT).description is None


def test_with_the_option_the_ai_names_it_and_the_category_stays(
    downloads: Path, shots: Path
) -> None:
    cfg = config(downloads, shots)
    shot = scan_shot(shots, TEXT)
    when = born(shot)
    provider = FakeProvider({SHOT: NAMED})

    outcome = pipeline.run(cfg, provider, simulate=False)

    [sent] = provider.calls
    assert sent.text == TEXT and sent.attachment is None
    # Only the input's category is offered, and no correction examples.
    [rules] = provider.rules
    assert [c.name for c in rules.categories] == ["Screenshots"] and rules.examples == ()
    # The capture date (the file's own) is in the name and the layout, as for any
    # file of a fixed category.
    name = f"{when.isoformat()}_login-error-on-the-admin-panel.png"
    assert (month_folder(cfg, when) / name).exists()
    assert not shot.exists()
    row = row_for(cfg, SHOT)
    assert (row.status, row.category) == (FileStatus.ORGANIZED, "Screenshots")
    assert row.description == NAMED.description
    # Marked filed by its input's rule (its category is the input's), with the AI's answer.
    assert row.filed_by_rule and row.confidence == NAMED.confidence
    [item] = outcome.plan.items
    assert item.renamed and not item.by_rule
    assert item.classification is not None and item.classification.category == "Screenshots"
    with Store.open(cfg.database) as store:
        assert len(store.cached_answers()) == 1  # cached like any answer


def test_low_confidence_keeps_the_category_and_the_name(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    when = born(scan_shot(shots, TEXT))
    unsure = answer("Other", "something", 0.2)

    outcome = pipeline.run(cfg, FakeProvider({SHOT: unsure}), simulate=False)

    [item] = outcome.plan.items
    assert item.status is FileStatus.ORGANIZED  # never to review: the input chose
    assert (month_folder(cfg, when) / SHOT).exists()


def test_nothing_to_send_keeps_the_original_name_with_no_call(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    photo = picture(shots, "Screenshot 2026-12-20 at 09.00.00.png")  # no text
    recording = put(shots, "Screen Recording 2026-12-20 at 10.00.00.mov", b"video")
    dates = {photo.name: born(photo), recording.name: born(recording)}
    provider = FakeProvider()

    outcome = pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    for name, when in dates.items():
        assert (month_folder(cfg, when) / name).exists()
    assert all(item.by_rule for item in outcome.plan.items)


def test_never_send_is_respected(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots, overrides={"never_send": ["Screenshot*"]})
    when = born(scan_shot(shots, TEXT))
    provider = FakeProvider({SHOT: NAMED})

    pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    assert (month_folder(cfg, when) / SHOT).exists()


def test_a_secret_on_screen_stays_where_it_is(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    shot = scan_shot(shots, "api key: sk-ant-api03-" + "a" * 90)
    provider = FakeProvider({SHOT: NAMED})

    pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    assert shot.exists()
    assert row_for(cfg, SHOT).status is FileStatus.SENSITIVE


def test_with_vision_a_picture_without_text_is_sent_as_an_image(
    downloads: Path, shots: Path
) -> None:
    cfg = config(downloads, shots, overrides={"vision": {"enabled": True}})
    when = born(picture(shots, SHOT, 1600, 1000))
    provider = FakeProvider({SHOT: NAMED}, attachments=frozenset({"image/jpeg"}))

    pipeline.run(cfg, provider, simulate=False)

    [sent] = provider.calls
    assert sent.text is None and sent.attachment is not None
    name = f"{when.isoformat()}_login-error-on-the-admin-panel.png"
    assert (month_folder(cfg, when) / name).exists()


def test_keep_original_turns_it_off(downloads: Path, shots: Path, tmp_path: Path) -> None:
    cfg = config(downloads, shots, overrides={"naming": {"keep_original": True}})
    when = born(scan_shot(shots, TEXT))
    provider = FakeProvider({SHOT: NAMED})

    pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    assert (month_folder(cfg, when) / SHOT).exists()
    # check-config says why.
    path = tmp_path / "c.yaml"
    path.write_text(
        "provider: {name: fake, model: x}\n"
        f"inputs:\n  - {json.dumps(str(downloads))}\n"
        f"  - path: {json.dumps(str(shots))}\n    category: Other\n    name: content\n"
        '    only: ["Screenshot*"]\n'
        "naming: {keep_original: true}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "has `name: content`, which does nothing while naming.keep_original" in result.stderr


def test_the_option_needs_a_fixed_category(downloads: Path, shots: Path) -> None:
    with pytest.raises(ConfigError, match="name applies only with a fixed category"):
        fake_config(inputs=[str(downloads), {"path": str(shots), "name": "content"}])
    with pytest.raises(ConfigError):
        config(downloads, shots, name="by content")


class Priced(FakeProvider):
    """Every call costs more than the cap in these tests."""

    def cost_usd(self, usage: Usage) -> float:
        return 0.01


def test_the_cost_cap_defers_it_like_any_file(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots, overrides={"limits": {"max_cost_usd_per_run": 0.0001}})
    shot = scan_shot(shots, TEXT)
    put(downloads, "first.txt", b"text of a download")
    provider = Priced({SHOT: NAMED, "first.txt": answer("Other")})

    outcome = pipeline.run(cfg, provider, simulate=False)

    assert [c.path.name for c in provider.calls] == ["first.txt"]
    assert outcome.deferred == 1
    assert shot.exists()


def test_estimates_count_it_as_sent(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    scan_shot(shots, TEXT)
    picture(shots, "Screenshot 2026-12-20 at 09.00.00.png")
    provider = FakeProvider({SHOT: NAMED})

    found = scan(cfg, lambda _sha: None)
    contexts = [build_context(c, cfg) for c in found.candidates]
    ruled, rest = rule_decisions(contexts, cfg, provider)
    assert [c.path.name for c in rest] == [SHOT]
    assert len(ruled) == 1
    estimate = estimate_contexts(rest, provider, rules_for(cfg), cfg, None)
    assert estimate.to_ask == 1
    # The interface's "Organize now" counts both as items that may be sent (an upper
    # bound, known without reading them); without the option, none.
    assert _at_most_sent(cfg, found) == 2
    plain = config(downloads, shots, name="original")
    assert _at_most_sent(plain, scan(plain, lambda _sha: None)) == 0


def test_reprocess_keeps_the_inputs_category(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    scan_shot(shots, TEXT)
    pipeline.run(cfg, FakeProvider({SHOT: NAMED}), simulate=False)

    renamed = row_for(cfg, SHOT).current_name
    again = FakeProvider(default=answer("Other", "a new name", 0.95))
    with Store.open(cfg.database) as store:
        store.conn.execute("DELETE FROM classification_cache")  # asked again, not reused
        selection = rp.select(cfg, store)
        [target] = selection.targets
        assert target.context.input == shots
        planned = rp.plan_reprocess(selection.targets, again, cfg, store)

    [rules] = again.rules
    assert [c.name for c in rules.categories] == ["Screenshots"]
    [change] = planned.changes
    assert change.relocation.category == "Screenshots"
    assert change.relocation.status is FileStatus.ORGANIZED
    assert renamed.endswith("_login-error-on-the-admin-panel.png")


def test_settings_and_doctor_say_how_its_files_are_named(downloads: Path, shots: Path) -> None:
    cfg = config(downloads, shots)
    entry = cfg.inputs[1]
    summary = cfg.input_summary(entry)
    assert "named by the AI from what it shows; one with nothing to send keeps its name" in summary
    assert "without AI" not in summary
    dumped = "\n".join(redacted_config(cfg, redactor_for(cfg)))
    assert "name: content" in dumped


# --- reprocess, layouts and turning the option off ------------------------------------------


def named_shot(downloads: Path, shots: Path, **rules: Any) -> tuple[Config, Path]:
    """A screenshot named by content in a run; the configuration and where it is now."""
    cfg = config(downloads, shots, **rules)
    scan_shot(shots, TEXT)
    pipeline.run(cfg, FakeProvider({SHOT: NAMED}), simulate=False)
    return cfg, row_for(cfg, SHOT).current_path


def test_a_corrected_category_wins_over_the_input_with_rename(downloads: Path, shots: Path) -> None:
    cfg, path = named_shot(downloads, shots)
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, path, category="Other")
    moved = row_for(cfg, SHOT).current_path
    assert moved.parent == cfg.output_root / "Other"

    again = FakeProvider(default=answer("Screenshots", "a better name", 0.95))
    with Store.open(cfg.database) as store:
        selection = rp.select(cfg, store, rename=True)
        [target] = selection.targets
        assert target.context.input is None  # not pinned back to the input's category
        planned = rp.plan_reprocess(selection.targets, again, cfg, store)
        rp.apply(planned, cfg, store, provider="fake", model="x")

    row = row_for(cfg, SHOT)
    assert row.category == "Other"
    assert row.current_path.parent == cfg.output_root / "Other"  # the index and the disk agree
    assert row.current_path.exists()


def test_apply_layout_keeps_files_in_the_inputs_layout(downloads: Path, shots: Path) -> None:
    """The configuration `flib init` writes: the layout is the input's, not the category's."""
    cfg, path = named_shot(downloads, shots)
    assert path.parent.parent.parent == cfg.output_root / "Screenshots"
    for name in ("content", "original"):  # also once the option is turned off
        now = config(downloads, shots, name=name)
        with Store.open(now.database) as store:
            selection = rp.select_layout(now, store)
            planned = rp.plan_layout(selection, now, store)
        assert selection.ready == [] and [p for p, _ in selection.left] == [path]
        assert planned.moves() == []


def test_with_the_option_turned_off_reprocess_asks_nothing(downloads: Path, shots: Path) -> None:
    _, path = named_shot(downloads, shots)
    for now in (
        config(downloads, shots, name="original"),
        config(downloads, shots, overrides={"naming": {"keep_original": True}}),
    ):
        provider = FakeProvider(default=answer("Other", "x", 0.95))
        with Store.open(now.database) as store:
            for selection in (
                rp.select(now, store),
                rp.select(now, store, rename=True),
                rp.select_fields(now, store),
            ):
                assert selection.targets == []
                # Left out; with keep_original, --rename gives back its first name, no AI.
                restored = [t.context.path for t in selection.restore]
                assert [p for p, _ in selection.left] + restored == [path]
                rp.plan_reprocess(
                    selection.targets, provider, now, store, restore=selection.restore
                )
        assert provider.calls == []


def test_an_image_that_cannot_be_prepared_is_filed_by_rule_with_no_call(
    downloads: Path, shots: Path
) -> None:
    cfg = config(downloads, shots, overrides={"vision": {"enabled": True}})
    # No text, and an image the (fake) sips cannot convert.
    when = born(put(shots, SHOT, b"not an image sips can read"))
    provider = FakeProvider({SHOT: NAMED}, attachments=frozenset({"image/jpeg"}))

    outcome = pipeline.run(cfg, provider, simulate=False)

    assert provider.calls == []
    assert outcome.sent == 0
    [item] = outcome.plan.items
    assert item.by_rule
    assert (month_folder(cfg, when) / SHOT).exists()
    row = row_for(cfg, SHOT)
    assert row.description is None and row.filed_by_rule
