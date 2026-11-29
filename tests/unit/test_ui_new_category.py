"""Add the suggested category from Review, and move the file there (#155).

Driven through a real server on 127.0.0.1 as a browser sends it, over a real index
the fake provider filled and a commented configuration file in a temporary folder.
Every test checks the disk: the configuration file (parsed again, its comments kept,
one backup or none), where the files are, and the index; a refusal writes nothing, or
exactly what its page says.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from file_librarian import config_edit
from file_librarian.config import Category, Config, load_config
from file_librarian.db.store import FileRow, Store
from file_librarian.fix import BatchReport, FixError, FixItem
from file_librarian.lock import instance_lock
from file_librarian.models import FileStatus, ReviewReason
from file_librarian.ui import actions, settings, suggested
from file_librarian.ui.server import Ui
from tests._helpers import UiClient, UiResponse, answer, page_forms, put, text_of
from tests.unit.test_ui import (  # noqa: F401 - fixtures: every server is checked the same way
    _Collector,
    events,
    no_hang,
    nothing_left_behind,
)
from tests.unit.test_ui_pages import assert_safe, fill

FILE = """\
# file-librarian configuration, written for this test.
language: {language}  # the names of the folders

# Folders to keep organized.
inputs:
  - {downloads}  # the fake Downloads

provider:
  name: fake  # offline
  model: x
{extra}"""

CATEGORIES = """
categories:  # what the AI may choose
  - name: Finance
    hint: invoices and bills
  - name: Images
  - name: Other  # everything else
"""

FILES = {
    "pie-recipe.txt": answer("Recipes", confidence=0.9, description="a recipe for a pie"),
    "power-bill.pdf": answer("Finance", confidence=0.95, description="filed with confidence"),
}


@pytest.fixture
def serve(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


def write_file(fake_home: Path, downloads: Path, *, language: str = "en", extra: str = "") -> Path:
    folder = fake_home / ".config" / "file-librarian"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "config.yaml"
    text = FILE.format(language=language, downloads=json.dumps(str(downloads)), extra=extra)
    target.write_text(text, encoding="utf-8")
    target.chmod(0o600)
    return target


@pytest.fixture
def path(fake_home: Path, downloads: Path) -> Path:
    """A configuration file with no ``categories`` key: the language's defaults."""
    return write_file(fake_home, downloads)


@pytest.fixture
def cfg(path: Path) -> Config:
    return load_config(path)


def start(serve: list[Ui], cfg: Config, path: Path | None) -> UiClient:
    ui = Ui(cfg, poll_seconds=0.01, config_path=path)
    ui.start()
    serve.append(ui)
    c = UiClient(ui.port, ui.host_name)
    assert c.launch(ui.launch_url).status == 303
    return c


@pytest.fixture
def client(serve: list[Ui], cfg: Config, path: Path, downloads: Path) -> UiClient:
    fill(downloads, cfg, FILES)
    return start(serve, cfg, path)


def row(cfg: Config, original: str) -> FileRow:
    with Store.open_read_only(cfg.database) as store:
        return next(r for r in store.all_files() if r.original_name == original)


def backups(path: Path) -> list[Path]:
    return config_edit.backups(path)


def page(c: UiClient, address: str) -> str:
    reply = c.get(address)
    assert reply.status == 200, (reply.status, reply.text)
    assert_safe(reply.text)
    return reply.text


def confirm_form(c: UiClient, address: str) -> dict[str, str]:
    """The confirmation page's form as a browser sends it."""
    forms = [f for a, f in page_forms(page(c, address)) if a.get("action") == suggested.ROUTE]
    assert len(forms) == 1, address
    return dict(forms[0])


def post(c: UiClient, fields: dict[str, str]) -> UiResponse:
    reply = c.post_form(suggested.ROUTE, fields)
    assert reply.status == 303, (reply.status, reply.text)
    location = reply.headers["Location"]
    assert re.fullmatch(r"/review\?n=[A-Za-z0-9_-]{16}", location), location
    return reply


def follow(c: UiClient, reply: UiResponse) -> str:
    return text_of(page(c, reply.headers["Location"]))


def names(path: Path) -> list[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [c.name for c in load_config(path).categories] if data else []


def set_suggestion(cfg: Config, file_id: int, value: str) -> None:
    """What a hostile document could have steered the model into answering."""
    with sqlite3.connect(cfg.database) as conn:
        conn.execute("UPDATE files SET review_category = ? WHERE id = ?", (value, file_id))


def recipe_link(text: str, file_id: int) -> bool:
    return f'href="{suggested.ROUTE}?file={file_id}"' in text


# --- the card and the confirmation -----------------------------------------------------


def test_the_card_offers_to_add_the_suggestion(client: UiClient, cfg: Config) -> None:
    text = page(client, "/review")
    recipe = row(cfg, "pie-recipe.txt")
    assert "Category not set up: suggested Recipes" in text
    assert recipe_link(text, recipe.id)
    assert "Add Recipes and move…" in text
    assert 'class="button small accept"' in text  # secondary, like a file's Accept
    assert "Accept: Recipes" not in text
    # The Move form folds: the offer is the way.
    assert '<details class="fold other" open' not in text


def test_the_confirmation_says_exactly_what_will_happen(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    before = (path.read_bytes(), cfg.database.read_bytes())
    text = text_of(page(client, f"{suggested.ROUTE}?file={recipe.id}"))
    assert "Add Recipes as a category and move 1 file there?" in text
    assert "~/.config/file-librarian/config.yaml (the old version is kept as a backup)" in text
    assert "~/Downloads/Organized/Recipes, created when the first file goes there" in text
    assert "All in the category's folder" in text
    assert "Files filed here later get the naming pattern." in text
    assert "None yet. A hint helps flib choose this category." in text
    assert "change or remove it in Settings" in text
    assert "Category name" in text and "Details" in text  # the name in view; the rest folded
    assert "pie-recipe.txt" in text
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    assert set(form) == {"csrf", "file", "pin", "config"}  # no name: it is the index's
    assert form["file"] == str(recipe.id)
    assert form["pin"] == actions.file_pin(recipe)
    assert form["config"] == settings.read(path).pin
    assert (path.read_bytes(), cfg.database.read_bytes()) == before  # a GET changes nothing
    assert not backups(path)


def test_add_and_move_then_undo(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    old = path.read_bytes()
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    outcome = page(client, post(client, form).headers["Location"])
    text = text_of(outcome)
    assert "pie-recipe.txt is now in Recipes." in text
    assert "Recipes is now one of your categories, and stays one if you undo the move." in text
    assert "Change or remove it in Settings" in text
    # The configuration: the language's categories written out, Recipes added with the
    # defaults of the Settings page; comments kept; one backup of the old bytes.
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["categories"][-1] == {"name": "Recipes"}
    added = load_config(path).category("Recipes")
    assert added is not None and added.hint is None and added.rename and added.layout is None
    assert [c.name for c in load_config(path).categories][:-1] == [c.name for c in cfg.categories]
    assert "# Folders to keep organized." in path.read_text(encoding="utf-8")
    assert [b.read_bytes() for b in backups(path)] == [old]
    assert path.stat().st_mode & 0o777 == 0o600
    # The file is in the new folder; the index says so.
    moved = row(cfg, "pie-recipe.txt")
    assert moved.status is FileStatus.ORGANIZED and moved.category == "Recipes"
    assert moved.current_path.parent == cfg.output_root / "Recipes"
    assert moved.current_path.read_bytes() == b"pie-recipe.txt"
    # The server goes on with the new configuration, as after a Save on Settings.
    assert "Recipes" in text_of(page(client, "/settings"))
    # Undo puts the file back in review; the category stays, and is now Accept's.
    assert 'href="/settings#s-categories"' in outcome
    undo = re.search(r'href="(/undo\?run=\d+)"', outcome)
    assert undo is not None
    fields = {
        k: v
        for a, f in page_forms(page(client, undo.group(1)))
        if a.get("action") == "/undo"
        for k, v in f
    }
    reply = client.post_form("/undo", fields)
    assert reply.status == 303
    assert "1 file is back in review." in text_of(page(client, reply.headers["Location"]))
    back = row(cfg, "pie-recipe.txt")
    assert back.status is FileStatus.REVIEW and back.current_path == recipe.current_path
    assert names(path)[-1] == "Recipes"
    review = text_of(page(client, "/review"))
    assert "Category set up since: suggested Recipes" in review
    assert "Accept: Recipes" in review
    assert "Add Recipes" not in review
    assert len(backups(path)) == 1


def test_a_categories_list_gets_one_more_item_in_its_style(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    path = write_file(fake_home, downloads, extra=CATEGORIES)
    cfg = load_config(path)
    fill(downloads, cfg, FILES)
    c = start(serve, cfg, path)
    old = path.read_text(encoding="utf-8")
    recipe = row(cfg, "pie-recipe.txt")
    post(c, confirm_form(c, f"{suggested.ROUTE}?file={recipe.id}"))
    new = path.read_text(encoding="utf-8")
    assert new.startswith(old.rstrip("\n"))  # every byte before stays, comments too
    added = new[len(old.rstrip("\n")) :]
    assert added.startswith("\n  - name: ") and yaml.safe_load(added) == [{"name": "Recipes"}]
    assert names(path) == ["Finance", "Images", "Other", "Recipes"]
    assert row(cfg, "pie-recipe.txt").category == "Recipes"


def test_a_group_is_added_and_moved_as_one_run(
    serve: list[Ui], cfg: Config, path: Path, downloads: Path
) -> None:
    cooking = {f"dish-{i}.txt": answer("Cooking", confidence=0.9) for i in range(3)}
    fill(downloads, cfg, cooking)
    c = start(serve, cfg, path)
    text = page(c, "/review")
    key = re.search(rf'href="{suggested.ROUTE}\?g=([0-9a-f]{{16}})"', text)
    assert key is not None
    assert "Add Cooking and move all 3 files…" in text  # the section's one primary
    assert text.count('class="button small accept"') == 3  # each file's: secondary
    shown = text_of(page(c, f"{suggested.ROUTE}?g={key.group(1)}"))
    assert "Add Cooking as a category and move 3 files there?" in shown
    assert "Undo puts them back in review. The category stays" in shown
    form = confirm_form(c, f"{suggested.ROUTE}?g={key.group(1)}")
    assert set(form) == {"csrf", "g", "ids", "pin", "config"}
    done = follow(c, post(c, form))
    assert "Moved 3 files to Cooking." in done
    assert "Cooking is now one of your categories" in done
    rows = [row(cfg, n) for n in cooking]
    assert {r.category for r in rows} == {"Cooking"}
    with Store.open_read_only(cfg.database) as store:
        ids = {r.id for r in rows}
        runs = {op.run_id for op in store.operations() if op.file_id in ids}
    assert len(runs) == 2  # the first run filed them in review; one more moved all three
    assert len(backups(path)) == 1


# --- hostile suggestions ---------------------------------------------------------------


CHARS = "holds letters from a to z (with accents or not)"
"""Why a name with anything else is refused (#155 review: an allow-list)."""

HOSTILE = {
    "a/b": CHARS,
    "../Escape": CHARS,
    "..": CHARS,
    ".hidden": CHARS,
    "C:drive": CHARS,
    "back\\slash": CHARS,
    "Re\u202ecipes": "invisible or control characters",
    "Rec\x07ipes": "invisible or control characters",
    "Recipes\n- name: Evil": "invisible or control characters",
    "Line\u2028break": "invisible or control characters",
    " Recipes": CHARS,
    "Recipes ": CHARS,
    "Two  spaces": CHARS,
    "x" * 65: "at most 64 characters",
    "_Review": CHARS,
    "_Duplicates": CHARS,
    "_Revisar": CHARS,  # the other language's folders, with or without the underscore
    "Revisar": "the name of the Review folder",
    "Duplicados": "the name of the duplicates folder",
    "Review": "the name of the Review folder",
    "Fínance": "looks too much like your category Finance",
    "Fin ance": "looks too much like your category Finance",
    "Fin-ance": "looks too much like your category Finance",
    "\uff26\uff49\uff4e\uff41\uff4e\uff43\uff45": CHARS,  # full width
    "Financ\u0435": CHARS,  # a Cyrillic small ie
    "\u0424inance": CHARS,  # another script
    "Finance\u3164": CHARS,  # a Hangul filler (Lo): blank
    "Fin\u3164ance": CHARS,
    "Finance\u2800": CHARS,  # a Braille blank (So)
    "Finance\uffa0": CHARS,  # a half-width Hangul filler
    "Other\u3164": CHARS,
    "\u1d00pples": CHARS,  # a Latin small capital: outside the plain Latin blocks
    "Finance.": CHARS,
    "Finance: {rename: false}": CHARS,
    "#Recipes": CHARS,
    "&anchor *alias": CHARS,
    "[x]": CHARS,
    "- x": CHARS,
    "'q'": CHARS,
    "!x": CHARS,
    "F\u0131nance": CHARS,  # dotless i
    "Fi\u017fcal": CHARS,  # long s
    "\u0196nvoices": CHARS,  # Latin iota
    "\u0185ills": CHARS,  # tone six
    "Wor\u0138": CHARS,  # kra
    "\u0192inance": CHARS,  # f with hook
    "\u0110ocuments": CHARS,  # D with stroke
    "Ph\u00f8tos": CHARS,  # o with stroke
    "Stra\u00dfe": CHARS,  # sharp s: no ASCII base
    "\u0152uvre": CHARS,  # oe ligature
    "q\u0301": CHARS,  # a mark with no composed letter
    "lmages": "looks too much like your category Images",
    "1mages": "looks too much like your category Images",
    "0ther": "looks too much like your category Other",
    "F1nance": "looks too much like your category Finance",
    "\U000e0041bc": "invisible or control characters",  # a tag character
}


@pytest.mark.parametrize("value", list(HOSTILE), ids=[repr(v)[:24] for v in HOSTILE])
def test_a_hostile_suggestion_is_never_offered_nor_written(
    client: UiClient, cfg: Config, path: Path, value: str
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    set_suggestion(cfg, recipe.id, value)
    text = page(client, "/review")
    assert not recipe_link(text, recipe.id)
    said = text_of(text)
    assert "This suggestion cannot be added as a category from here." in said
    assert HOSTILE[value] in said
    # Its confirmation page refuses too, with no form.
    confirm = page(client, f"{suggested.ROUTE}?file={recipe.id}")
    assert not [a for a, _ in page_forms(confirm) if a.get("action") == suggested.ROUTE]
    assert "Nothing was done." in text_of(confirm)
    # And a post with every pin right (as only the page could have) writes nothing.
    old = path.read_bytes()
    pinned = row(cfg, "pie-recipe.txt")
    fields = {
        "csrf": client.csrf("/review"),
        "file": str(pinned.id),
        "pin": actions.file_pin(pinned),
        "config": settings.read(path).pin,
    }
    said = follow(client, post(client, fields))
    assert "Nothing was done." in said and HOSTILE[value] in said
    assert path.read_bytes() == old and not backups(path)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


@pytest.mark.parametrize(
    "value", ["Tom & Jerry", "Kids' toys", "Copy +1 (two)", "Bills, receipts", "Year-end"]
)
def test_the_punctuation_a_name_may_hold_is_written_as_text(
    client: UiClient, cfg: Config, path: Path, value: str
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    set_suggestion(cfg, recipe.id, value)
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    post(client, form)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["categories"][-1] == {"name": value}  # one string, nothing more
    assert row(cfg, "pie-recipe.txt").current_path.parent == cfg.output_root / value


@pytest.mark.parametrize(
    "value",
    [
        "Sa\u00fade",
        "Educa\u00e7\u00e3o",
        "Caf\u00e9",
        "V\u00eddeos e \u00e1udio",
        "2026 taxes",
    ],
)
def test_names_in_the_languages_flib_speaks_pass(cfg: Config, path: Path, value: str) -> None:
    assert suggested.plain(value)
    assert isinstance(suggested.judge(cfg, path, value), suggested.Proposal)


def test_the_judgement_is_the_settings_pages_and_stricter(cfg: Config, path: Path) -> None:
    judged = suggested.judge(cfg, path, "Recipes")
    assert isinstance(judged, suggested.Proposal) and judged.name == "Recipes"
    assert judged.holds is None
    decomposed = suggested.judge(cfg, path, "Cafe\u0301")  # a decomposed accent
    assert isinstance(decomposed, suggested.Proposal) and decomposed.name == "Café"
    assert isinstance(suggested.judge(cfg, None, "Recipes"), suggested.NotOffered)
    assert isinstance(suggested.judge(cfg, path, ""), suggested.NotOffered)
    assert isinstance(suggested.judge(cfg, path, "x" * 64), suggested.Proposal)
    # Accents, spaces and punctuation are folded away when names are compared.
    financa = cfg.model_copy(update={"categories": [*cfg.categories, Category(name="Financa")]})
    twin = suggested.judge(financa, path, "Finan\u00e7a")
    assert isinstance(twin, suggested.NotOffered) and "Financa" in twin.why


def test_something_in_the_library_that_is_not_a_folder_is_never_used(
    client: UiClient, cfg: Config, path: Path, tmp_path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (cfg.output_root / "Recipes").symlink_to(elsewhere)
    text = text_of(page(client, "/review"))
    assert "not a plain folder already has that name" in text
    assert not recipe_link(page(client, "/review"), recipe.id)
    (cfg.output_root / "Recipes").unlink()
    (cfg.output_root / "Recipes").write_text("a file", encoding="utf-8")
    assert "not a plain folder already has that name" in text_of(page(client, "/review"))
    assert not backups(path)


def test_a_folder_of_that_name_already_there_is_said(
    client: UiClient, cfg: Config, path: Path
) -> None:
    folder = cfg.output_root / "Recipes"
    folder.mkdir()
    put(folder, "mine.txt", b"mine")
    put(folder, "also-mine.txt", b"mine too")
    (folder / ".DS_Store").write_bytes(b"")
    recipe = row(cfg, "pie-recipe.txt")
    text = text_of(page(client, f"{suggested.ROUTE}?file={recipe.id}"))
    assert "Recipes, already there with 2 items; the files go in beside them" in text
    post(client, confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}"))
    assert (folder / "mine.txt").read_bytes() == b"mine"
    assert row(cfg, "pie-recipe.txt").current_path.parent == folder


# --- refusals: nothing written, or exactly what the page says --------------------------


def test_a_run_holding_the_lock_holds_everything(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    old = path.read_bytes()
    with instance_lock(cfg.database):
        said = follow(client, post(client, form))
    assert "is going on now. Nothing was done" in said
    assert path.read_bytes() == old and not backups(path)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


def test_a_configuration_changed_since_the_page_is_never_written(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    with path.open("a", encoding="utf-8") as fh:
        fh.write("# edited by hand\n")
    edited = path.read_bytes()
    said = follow(client, post(client, form))
    assert "The configuration file changed since this page was shown" in said
    assert path.read_bytes() == edited and not backups(path)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


def test_a_file_handled_since_the_page_is_refused(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    # Moved to Finance from another tab.
    reply = client.post_form(
        "/review/file",
        {
            "csrf": form["csrf"],
            "id": str(recipe.id),
            "pin": form["pin"],
            "category": "Finance",
        },
    )
    assert reply.status == 303
    filed = row(cfg, "pie-recipe.txt")
    old = path.read_bytes()
    said = follow(client, post(client, form))
    assert "changed since the page was shown" in said
    assert path.read_bytes() == old and not backups(path)
    assert row(cfg, "pie-recipe.txt") == filed


def test_a_file_changed_on_disk_refuses_before_anything_is_written(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    recipe.current_path.write_bytes(b"edited since it was indexed")
    old = path.read_bytes()
    said = follow(client, post(client, form))
    assert "Nothing was done." in said and "changed or moved since it was indexed" in said
    assert path.read_bytes() == old and not backups(path)


def test_a_move_that_fails_after_the_write_is_said_and_the_category_stays(
    client: UiClient, cfg: Config, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")

    def refuse(*args: object, **kwargs: object) -> None:
        raise FixError("could not move it: denied")

    monkeypatch.setattr(suggested, "fix_file", refuse)
    said = follow(client, post(client, form))
    assert "pie-recipe.txt was not moved:" in said and "It is still in review." in said
    assert "Recipes is now one of your categories, and stays one." in said
    assert names(path)[-1] == "Recipes" and len(backups(path)) == 1
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW
    # The server uses the file it wrote: the file can now be accepted there.
    review = text_of(page(client, "/review"))
    assert "Accept: Recipes" in review


def test_an_index_error_after_the_write_is_said(
    client: UiClient, cfg: Config, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")

    def broken(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(suggested, "fix_file", broken)
    said = follow(client, post(client, form))
    assert "Then this went wrong:" in said and "index could not be written" in said
    assert "Recipes is now one of your categories" in said
    assert names(path)[-1] == "Recipes" and len(backups(path)) == 1


def test_a_write_that_fails_changes_nothing(
    client: UiClient, cfg: Config, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    old = path.read_bytes()

    def full(*args: object, **kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config_edit, "write", full)
    said = follow(client, post(client, form))
    assert "could not be written. Nothing changed." in said
    assert path.read_bytes() == old and not backups(path)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


def test_a_category_added_since_in_settings_refuses(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    from tests.unit.test_ui_settings import change

    change(client, "category-add", name="Recipes", rename="1", layout="none")
    old = path.read_bytes()
    said = follow(client, post(client, form))
    assert "Nothing was done" in said
    assert path.read_bytes() == old and len(backups(path)) == 1  # the Settings save's
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW
    gone = text_of(page(client, f"{suggested.ROUTE}?file={recipe.id}"))
    assert "Recipes is a category now: accept it on the Review page." in gone


# --- forged requests -------------------------------------------------------------------


def test_a_name_in_the_request_is_ignored(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    post(client, form | {"name": "Evil", "category": "../Evil", "new.name": "Evil"})
    assert names(path)[-1] == "Recipes" and "Evil" not in path.read_text(encoding="utf-8")
    assert row(cfg, "pie-recipe.txt").category == "Recipes"


def test_forged_forms_are_refused_and_write_nothing(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe, bill = row(cfg, "pie-recipe.txt"), row(cfg, "power-bill.pdf")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    old = path.read_bytes()
    # A form the pages never send: 400.
    for bad in (
        form | {"g": "0123456789abcdef"},  # both a file and a group
        {k: v for k, v in form.items() if k != "config"},
        form | {"pin": "not a pin"},
        form | {"config": "0" * 19},
        form | {"file": "-1"},
    ):
        assert client.post_form(suggested.ROUTE, bad).status == 400
    # A filed file, a file that does not exist, a stale pin: refused as stale.
    for wrong, why in (
        (
            form | {"file": str(bill.id), "pin": actions.file_pin(bill)},
            "changed since the page was shown",
        ),
        (form | {"file": "999999"}, "not in the index any more"),
        (form | {"pin": "0" * 20}, "changed since the page was shown"),
        (form | {"config": "0" * 20}, "configuration file changed since"),
    ):
        assert why in follow(client, post(client, wrong))
    group = form | {"g": "0123456789abcdef", "ids": str(recipe.id)}
    del group["file"]
    assert "This group changed since" in follow(client, post(client, group))
    assert path.read_bytes() == old and not backups(path)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


def test_a_get_changes_nothing(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    old = (path.read_bytes(), cfg.database.read_bytes())
    for address in (
        f"{suggested.ROUTE}?file={recipe.id}&pin={form['pin']}&config={form['config']}",
        f"{suggested.ROUTE}?file={recipe.id}&g=0123456789abcdef",
        f"{suggested.ROUTE}",
        f"{suggested.ROUTE}?file=abc",
    ):
        assert client.get(address).status == 400
    assert client.get(f"{suggested.ROUTE}?g=0123456789abcdef").status == 200
    assert client.get(f"{suggested.ROUTE}?file=999999").status == 200
    assert (path.read_bytes(), cfg.database.read_bytes()) == old and not backups(path)


def test_a_double_submit_adds_once_and_says_what_was_done(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    first = post(client, form)
    again = post(client, form)
    assert again.headers["Location"] == first.headers["Location"]  # its outcome, again
    assert "is now in Recipes." in follow(client, again)
    assert names(path).count("Recipes") == 1 and len(backups(path)) == 1


def test_two_clicks_at_once_add_once(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    replies: list[UiResponse] = []

    def click() -> None:
        replies.append(client.post_form(suggested.ROUTE, form))

    threads = [threading.Thread(target=click) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [r.status for r in replies] == [303, 303]
    assert len({r.headers["Location"] for r in replies}) == 1
    assert names(path).count("Recipes") == 1 and len(backups(path)) == 1
    assert row(cfg, "pie-recipe.txt").category == "Recipes"


def test_an_undone_move_and_the_same_form_again_is_not_the_old_outcome(
    client: UiClient, cfg: Config, path: Path
) -> None:
    """The repeat is judged on the state the first one left: after an undo, the same
    form is another request, refused (the configuration changed since that page)."""
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    first = post(client, form)
    with Store.open(cfg.database) as store:
        from file_librarian.undo import undo_run

        run = [op for op in store.operations() if op.file_id == recipe.id][-1].run_id
        undo_run(store, run, config=load_config(path))
    again = post(client, form)
    assert again.headers["Location"] != first.headers["Location"]
    assert "configuration file changed since" in follow(client, again)
    assert row(cfg, "pie-recipe.txt").status is FileStatus.REVIEW


# --- other configurations ----------------------------------------------------------------


def test_without_its_configuration_file_nothing_is_offered(
    serve: list[Ui], cfg: Config, downloads: Path
) -> None:
    fill(downloads, cfg, FILES)
    c = start(serve, cfg, None)
    recipe = row(cfg, "pie-recipe.txt")
    text = page(c, "/review")
    assert not recipe_link(text, recipe.id)
    assert "does not know its configuration file" in text_of(text)
    fields = {
        "csrf": c.csrf("/review"),
        "file": str(recipe.id),
        "pin": actions.file_pin(recipe),
        "config": "0" * 20,
    }
    assert "does not know its configuration file" in follow(c, post(c, fields))


def test_a_broken_configuration_file_is_said(client: UiClient, cfg: Config, path: Path) -> None:
    path.write_text("inputs: [\n", encoding="utf-8")
    text = text_of(page(client, "/review"))
    assert "The configuration file cannot be changed from here" in text
    assert not (cfg.output_root / "Recipes").exists()


def test_in_portuguese(serve: list[Ui], fake_home: Path, downloads: Path) -> None:
    path = write_file(fake_home, downloads, language="pt-BR")
    cfg = load_config(path)
    fill(downloads, cfg, {"torta.txt": answer("Receitas", confidence=0.9)})
    c = start(serve, cfg, path)
    torta = row(cfg, "torta.txt")
    text = text_of(page(c, "/review"))
    assert "Adicionar Receitas e mover…" in text
    shown = text_of(page(c, f"{suggested.ROUTE}?file={torta.id}"))
    assert "Adicionar Receitas como categoria e mover 1 arquivo para lá?" in shown
    assert "Tudo na pasta da categoria" in shown
    done = follow(c, post(c, confirm_form(c, f"{suggested.ROUTE}?file={torta.id}")))
    assert "torta.txt agora está em Receitas." in done
    assert "Receitas agora é uma das suas categorias" in done
    assert row(cfg, "torta.txt").category == "Receitas"


def test_only_a_category_that_is_not_set_up_is_offered(client: UiClient, cfg: Config) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    for reason in (ReviewReason.LOW_CONFIDENCE, ReviewReason.CATEGORY_REMOVED):
        with sqlite3.connect(cfg.database) as conn:
            conn.execute(
                "UPDATE files SET review_reason = ? WHERE id = ?", (reason.value, recipe.id)
            )
        assert not recipe_link(page(client, "/review"), recipe.id)
        assert "This file no longer waits" in text_of(
            page(client, f"{suggested.ROUTE}?file={recipe.id}")
        )


def test_a_file_laid_out_in_a_way_the_page_cannot_change_is_said(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    extra = """
categories:
  - name: Finance
    hint: &bills invoices and bills
  - name: Bills
    hint: *bills
"""
    path = write_file(fake_home, downloads, extra=extra)
    cfg = load_config(path)
    fill(downloads, cfg, FILES)
    c = start(serve, cfg, path)
    text = text_of(page(c, "/review"))
    assert "laid out in a way this page cannot change safely" in text
    assert not backups(path)


def test_a_folder_of_that_name_that_cannot_be_read_is_never_used(
    client: UiClient, cfg: Config, path: Path
) -> None:
    folder = cfg.output_root / "Recipes"
    folder.mkdir()
    folder.chmod(0)
    try:
        assert "cannot be read" in text_of(page(client, "/review"))
    finally:
        folder.chmod(0o700)
    assert not backups(path)


def cooking_group(
    serve: list[Ui], cfg: Config, path: Path, downloads: Path, count: int
) -> tuple[UiClient, str]:
    """``count`` files in review for Cooking, a category that is not set up; the group's
    key on the page."""
    fill(downloads, cfg, {f"dish-{i}.txt": answer("Cooking", confidence=0.9) for i in range(count)})
    c = start(serve, cfg, path)
    key = re.search(rf'href="{suggested.ROUTE}\?g=([0-9a-f]{{16}})"', page(c, "/review"))
    assert key is not None
    return c, key.group(1)


def test_a_group_with_a_file_that_cannot_move(
    serve: list[Ui], cfg: Config, path: Path, downloads: Path
) -> None:
    """A file changed on disk is skipped and said; a missing one is left out and said;
    the others go, as one run, and the category is added once."""
    c, key = cooking_group(serve, cfg, path, downloads, 4)
    row(cfg, "dish-3.txt").current_path.unlink()  # gone by hand
    shown = text_of(page(c, f"{suggested.ROUTE}?g={key}"))
    assert "1 file of this group is missing on disk and left out." in shown
    form = confirm_form(c, f"{suggested.ROUTE}?g={key}")
    row(cfg, "dish-0.txt").current_path.write_bytes(b"edited since")
    said = follow(c, post(c, form))
    assert "Moved 2 files to Cooking. 1 file could not be moved" in said
    assert "Cooking is now one of your categories" in said
    assert row(cfg, "dish-0.txt").status is FileStatus.REVIEW
    assert {row(cfg, f"dish-{i}.txt").category for i in (1, 2)} == {"Cooking"}
    assert names(path).count("Cooking") == 1 and len(backups(path)) == 1


def test_a_group_that_cannot_move_at_all_writes_nothing(
    serve: list[Ui], cfg: Config, path: Path, downloads: Path
) -> None:
    c, key = cooking_group(serve, cfg, path, downloads, 2)
    form = confirm_form(c, f"{suggested.ROUTE}?g={key}")
    for i in range(2):
        row(cfg, f"dish-{i}.txt").current_path.write_bytes(b"edited since")
    old = path.read_bytes()
    said = follow(c, post(c, form))
    assert "Nothing was done." in said
    assert path.read_bytes() == old and not backups(path)


@pytest.mark.parametrize("failure", ["index", "skipped", "bug"])
def test_a_group_whose_move_fails_after_the_write_is_said(
    serve: list[Ui],
    cfg: Config,
    path: Path,
    downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    c, key = cooking_group(serve, cfg, path, downloads, 2)
    form = confirm_form(c, f"{suggested.ROUTE}?g={key}")

    def fails(config: Config, store: Store, items: list[FixItem]) -> BatchReport:
        if failure == "index":
            raise sqlite3.OperationalError("disk I/O error")
        if failure == "bug":
            raise RuntimeError("a bug")
        report = BatchReport(1)
        report.skipped += [(item.path, "could not move it: denied") for item in items]
        return report

    monkeypatch.setattr(suggested, "fix_files", fails)
    said = follow(c, post(c, form))
    expected = {
        "index": "Then this went wrong: The index could not be written",
        "skipped": "No file was moved; they are all still in review.",
        "bug": "Then this went wrong: It could not be moved",
    }
    assert expected[failure] in said
    assert "Cooking is now one of your categories, and stays one." in said
    assert names(path).count("Cooking") == 1 and len(backups(path)) == 1
    assert "Accept Cooking for all 2" in text_of(page(c, "/review"))  # the server switched


def test_a_sensitive_file_is_never_acted_on(client: UiClient, cfg: Config, path: Path) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    with sqlite3.connect(cfg.database) as conn:
        conn.execute("UPDATE files SET status = 'sensitive' WHERE id = ?", (recipe.id,))
    said = follow(client, post(client, form))
    assert "does not act on sensitive files" in said
    assert "pie-recipe" not in said
    assert not backups(path)


def test_a_decomposed_suggestion_is_accepted_once_its_category_is_added(
    serve: list[Ui], cfg: Config, path: Path, downloads: Path
) -> None:
    """Two files whose suggestion is written decomposed (NFD): once the category is
    added from one card, the other's suggestion names it (as macOS compares names)."""
    fill(downloads, cfg, {**FILES, "pie-2.txt": FILES["pie-recipe.txt"]})
    c = start(serve, cfg, path)
    a, b = row(cfg, "pie-recipe.txt"), row(cfg, "pie-2.txt")
    for file in (a, b):
        set_suggestion(cfg, file.id, "Cafe\u0301")
    post(c, confirm_form(c, f"{suggested.ROUTE}?file={a.id}"))
    assert names(path)[-1] == "Caf\u00e9"
    review = text_of(page(c, "/review"))
    assert "Accept: Caf\u00e9" in review and "looks too much like" not in review


def test_the_exact_name_and_the_folder_on_disk_are_shown(
    client: UiClient, cfg: Config, path: Path
) -> None:
    (cfg.output_root / "recipes").mkdir()  # the same folder on a volume that ignores case
    recipe = row(cfg, "pie-recipe.txt")
    shown = page(client, f"{suggested.ROUTE}?file={recipe.id}")
    assert '<span class="chip-name">Recipes</span>' in shown
    said = text_of(shown)
    assert "~/Downloads/Organized/recipes, already there and empty" in said
    assert "Files filed here later get the naming pattern. This move keeps" in said


def test_a_repeat_is_never_answered_across_routes(
    client: UiClient, cfg: Config, path: Path
) -> None:
    recipe = row(cfg, "pie-recipe.txt")
    form = confirm_form(client, f"{suggested.ROUTE}?file={recipe.id}")
    first = post(client, form)
    elsewhere = client.post_form("/settings/save", form)
    assert elsewhere.headers.get("Location") != first.headers["Location"]
    assert elsewhere.headers.get("Location", "/settings").startswith("/settings")  # its own
