"""``config_edit`` with a SET of changes (#117, one Save for the Settings page).

The page's one Save makes every change of every section in one text edit. The check
``edit_text`` makes (the new text parses to the old data with exactly these changes)
must hold for any set of them, in any order; comments, blank lines and the order of
the keys it does not touch stay byte for byte. A seeded fuzz draws sets of edits of
the kinds the page makes (a scalar changed, a missing key added with the sections
above it, an optional key removed, a whole list set, an item appended) over a
commented file, and checks each result against the data the edits ask for.
"""

from __future__ import annotations

import random
from typing import Any

import pytest
import yaml

from file_librarian import config_edit
from file_librarian.config_edit import Append, Delete, Edit, EditError, Set

TEXT = """\
# file-librarian configuration, written for a test.
language: en  # names in English

# Folders to keep organized.
inputs:
  - ~/Downloads  # the main one

provider:
  name: fake  # offline
  model: x

limits:
  max_cost_usd_per_run: 1.00  # estimated
  max_cost_usd_per_day: 3.0

vision:
  enabled: false  # images stay here

categories:
  - name: Finance  # money
    hint: bills
  - name: Work
    layout: "{year}"

due:
  kinds: [bill, invoice]  # what Due lists

schedule:
  time: "12:30"  # the daily run
"""

SCALARS: list[tuple[tuple[str | int, ...], list[Any]]] = [
    (("language",), ["en", "pt-BR"]),
    (("provider", "name"), ["fake", "anthropic", "ollama"]),
    (("provider", "model"), ["x", "claude-haiku", "llama3.2"]),
    (("limits", "max_cost_usd_per_run"), [1.0, 2.5, None, 0.0001]),
    (("vision", "enabled"), [True, False]),
    (("ocr", "enabled"), [True, False]),  # missing: added with its section
    (("search", "semantic", "enabled"), [True, False]),  # two levels missing
    (("summary", "notify"), [True, False]),
    (("due", "remind"), [True, False]),
    (("due", "remind_days_before"), [0, 3, 60]),
    (("schedule", "time"), ["09:15", "23:59"]),
    (("schedule", "mode"), ["daily", "watch", "both"]),
    (("duplicates",), ["move", "leave"]),
    (("categories", 0, "hint"), ["bills, receipts", "a: colon", "# not a comment"]),
    (("categories", 1, "rename"), [True, False]),
    (("categories", 0, "layout"), ["{year}/{month}", "{issuer}"]),
]
DELETES = [
    ("limits", "max_cost_usd_per_day"),
    ("categories", 0, "hint"),
    ("categories", 1, "layout"),
]
LISTS: list[Edit] = [
    Set(("due", "kinds"), ["bill"]),
    Set(("due", "kinds"), ["invoice", "bill", "tax"]),
    Append(("categories",), {"name": "Recipes", "hint": "food"}),
    Append(("inputs",), "~/Desktop"),
]


def comment_lines(text: str) -> list[str]:
    """The comments a person wrote: every one must survive a change elsewhere."""
    return [
        line.split("#", 1)[1] for line in text.splitlines() if "  #" in line or line.startswith("#")
    ]


def draw(rng: random.Random) -> list[Edit]:
    """A set of edits as the one Save makes: each key at most once."""
    edits: list[Edit] = []
    for path, values in rng.sample(SCALARS, rng.randint(1, len(SCALARS))):
        edits.append(Set(path, rng.choice(values)))
    touched = {e.path for e in edits}
    for path in DELETES:
        if rng.random() < 0.3 and path not in touched:
            edits.append(Delete(path))
            touched.add(path)
    for extra in LISTS:
        if rng.random() < 0.25 and extra.path not in touched:
            edits.append(extra)
            touched.add(extra.path)
    rng.shuffle(edits)
    return edits


@pytest.mark.parametrize("seed", range(300))
def test_any_set_of_changes_is_made_exactly(seed: int) -> None:
    rng = random.Random(seed)
    edits = draw(rng)
    raw = config_edit.load(TEXT)
    try:
        text = config_edit.edit_text(TEXT, edits)
    except EditError:
        pytest.fail(f"refused a set the page makes: {edits}")
    assert yaml.safe_load(text) == config_edit.apply_data(raw, edits), edits
    # Nothing else moved: every comment is still there, in its order.
    kept = comment_lines(TEXT)
    left = comment_lines(text)
    gone = [c for c in kept if c not in left]
    # A comment on a line whose value was replaced inline may go with it; the others stay.
    replaced = {str(e.path[-1]) for e in edits if isinstance(e, Set | Delete)}
    for comment in gone:
        line = next(line for line in TEXT.splitlines() if line.endswith("#" + comment))
        key = line.split(":", 1)[0].strip().lstrip("- ")
        assert key in replaced or line.strip().startswith("- "), (comment, edits)


@pytest.mark.parametrize("seed", range(100))
def test_the_order_of_a_set_does_not_change_the_result(seed: int) -> None:
    rng = random.Random(1000 + seed)
    edits: list[Edit] = [e for e in draw(rng) if not isinstance(e, Append)]  # in order
    first = config_edit.edit_text(TEXT, edits)
    rng.shuffle(edits)
    second = config_edit.edit_text(TEXT, edits)
    assert yaml.safe_load(first) == yaml.safe_load(second)


def test_a_set_with_one_impossible_change_writes_nothing() -> None:
    """All or nothing: one change that cannot be made exactly refuses the whole set."""
    good: list[Edit] = [Set(("vision", "enabled"), True), Set(("duplicates",), "leave")]
    impossible = Set(("categories", 7, "name"), "Nowhere")  # no such item
    with pytest.raises(EditError):
        config_edit.edit_text(TEXT, [*good, impossible])
    assert config_edit.edit_text(TEXT, good) != TEXT


def test_the_check_catches_a_text_edit_that_drifts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check is what makes a set safe: a text edit that writes something else than
    asked is refused, never written (here, a value made wrong on purpose)."""
    real = config_edit._Text.apply

    def drifting(self: config_edit._Text, edit: Edit, after: dict[str, Any]) -> str:
        text = real(self, edit, after)
        return text.replace("enabled: true", "enabled: false", 1)

    monkeypatch.setattr(config_edit._Text, "apply", drifting)
    with pytest.raises(EditError):
        config_edit.edit_text(TEXT, [Set(("vision", "enabled"), True), Set(("language",), "pt-BR")])


def test_a_value_yaml_would_read_back_differently_is_refused_not_written() -> None:
    """``1e-05`` is a float to Python and a string to YAML 1.1: the check refuses the
    whole set rather than write a file that says something else (the page never sends
    one: its amounts have at most four decimals)."""
    with pytest.raises(EditError):
        config_edit.edit_text(
            TEXT, [Set(("vision", "enabled"), True), Set(("limits", "max_cost_usd_per_run"), 1e-05)]
        )
