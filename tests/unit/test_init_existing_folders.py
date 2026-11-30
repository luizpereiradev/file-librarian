"""``flib init`` offers the folders already in the output folder as the categories.

Only names are read, from one listing of a throwaway folder; the provider is always the
offline demo one (``demo`` answered, or ``provider: fake``), so nothing is sent.
"""

from __future__ import annotations

import contextlib
import io
import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from file_librarian import cli, onboarding
from file_librarian.cli import app
from file_librarian.config import folder_key, load_config, look_alike_key
from file_librarian.locales import LOCALES
from tests._helpers import put

runner = CliRunner()
SENT = "category names are sent to the AI with each file it classifies"
NEUTRAL = ("Letters", "Manuals", "Notes", "Photos")
"""Folders that look like none of flib's categories."""

pytestmark = pytest.mark.demo  # the demo provider: no schedule or menu bar questions


@pytest.fixture(autouse=True)
def _english_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")


@pytest.fixture
def library(fake_home: Path) -> Path:
    """An output folder that already holds the person's own folders, with a file in each."""
    root = fake_home / "Files"
    for name in NEUTRAL:
        put(root / name, "kept.txt", b"already filed")
    return root


def snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    seen: dict[str, tuple[int, int]] = {}
    for dirpath, dirnames, filenames in os.walk(folder):
        for name in [*dirnames, *filenames]:
            st = os.lstat(Path(dirpath, name))
            seen[str(Path(dirpath, name).relative_to(folder))] = (st.st_size, st.st_mtime_ns)
    return seen


def answers(root: Path, choice: str | None) -> str:
    """Language, folder to organize, output folder, review folder, [categories], provider."""
    lines = ["", "", str(root), ""]
    if choice is not None:
        lines.append(choice)
    lines.append("demo")
    return "\n".join(lines) + "\n"


def init(path: Path, *args: str, stdin: str | None = None) -> tuple[int, str, str]:
    result = runner.invoke(app, ["init", "-c", str(path), "--sample", "0", *args], input=stdin)
    return result.exit_code, result.stdout, result.stderr


@contextlib.contextmanager
def capture() -> Iterator[io.StringIO]:
    """What ``typer.echo`` prints, outside a ``CliRunner``."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        yield out


def names(path: Path) -> list[str]:
    return [c.name for c in load_config(path).categories]


# --- the question ----------------------------------------------------------------------


def test_existing_folders_become_the_categories(
    downloads: Path, library: Path, tmp_path: Path
) -> None:
    before = snapshot(library)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, "existing"))
    assert code == 0, out + err
    assert "~/Files already holds 4 folders that can be categories:" in out
    assert "  Letters, Manuals, Notes, Photos" in out
    question = "Categories (existing, default, both) [existing]: existing"
    assert question in out
    # Said before the answer: the names go to the AI with each file it classifies.
    assert SENT in out and out.index(SENT) < out.index(question)
    assert "Making this list sent nothing anywhere." in out
    assert "New files filed there are renamed ({date}_{subject})" in out
    assert "`naming.keep_original: true` keeps their names" in out
    assert "flib does not read, index, rename or move them" in out
    assert names(path) == [*NEUTRAL, "Other"]
    cfg = load_config(path)
    assert cfg.category("Photos").hint == "files that belong in Photos"  # type: ignore[union-attr]
    assert cfg.category("Other").hint == LOCALES["en"].starters[-1].hint  # type: ignore[union-attr]
    # Nothing in the person's folders was read into, written or moved.
    assert snapshot(library) == before
    text = path.read_text(encoding="utf-8")
    assert "# Folders already in output_root are categories here" in text


def test_both_keeps_the_defaults_and_adds_the_folders(
    downloads: Path, library: Path, tmp_path: Path
) -> None:
    (library / "other").mkdir()  # the catch-all's own folder, spelled its way
    (library / "contracts").mkdir()
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, "both"))
    assert code == 0, out + err
    got = names(path)
    starters = [c.name for c in LOCALES["en"].starters]
    # A folder that looks like a starter takes its place: one category, its spelling.
    spelled = ["contracts" if n == "Contracts" else n for n in starters[:-1]]
    assert got[: len(starters) - 1] == spelled
    assert got[len(starters) - 1 : -1] == list(NEUTRAL)
    assert got[-1] == "other"
    cfg = load_config(path)
    assert cfg.category("contracts").hint == LOCALES["en"].starters[2].hint  # type: ignore[union-attr]
    assert cfg.category("other").hint == LOCALES["en"].starters[-1].hint  # type: ignore[union-attr]
    assert len({folder_key(n) for n in got}) == len(got)


def test_default_keeps_flibs_categories(downloads: Path, library: Path, tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, "default"))
    assert code == 0, out + err
    assert "Using flib's own categories." in out
    assert names(path) == [c.name for c in LOCALES["en"].starters]


def test_an_answer_not_offered_is_asked_again(
    downloads: Path, library: Path, tmp_path: Path
) -> None:
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, "mine\nexisting"))
    assert code == 0, out + err
    assert "choose one of existing, default, both" in err
    assert names(path) == [*NEUTRAL, "Other"]


def test_the_config_checks_and_simulates_right_after(
    downloads: Path, library: Path, tmp_path: Path
) -> None:
    put(downloads, "manual.txt", b"how to set up the printer")
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, "existing"))
    assert code == 0, out + err
    checked = runner.invoke(app, ["check-config", "-c", str(path)])
    assert checked.exit_code == 0, checked.stdout + checked.stderr
    before = snapshot(library)
    simulated = runner.invoke(app, ["simulate", "-c", str(path)])
    assert simulated.exit_code == 0, simulated.stdout + simulated.stderr
    assert "manual.txt" in simulated.stdout
    assert "Other" in simulated.stdout  # the demo provider's catch-all
    assert snapshot(library) == before
    assert (downloads / "manual.txt").exists()


# --- no keyboard, --yes and the flag ----------------------------------------------------


def test_without_a_keyboard_the_defaults_are_kept(
    downloads: Path, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("file_librarian.cli._at_terminal", lambda: False)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(library, None))
    assert code == 0, out + err
    assert "Categories: default (no keyboard to ask; --categories existing or both" in out
    assert SENT not in out
    assert "Categories (existing" not in out
    assert names(path) == [c.name for c in LOCALES["en"].starters]


def fake_answers(root: Path) -> onboarding.Answers:
    return onboarding.Answers("en", root.parent / "Downloads", root, "_Review", "fake")


def test_yes_keeps_the_defaults(library: Path) -> None:
    ask = cli._Asker(True)
    with capture() as out:
        got = cli._ask_categories(ask, fake_answers(library))
    assert got.categories is None
    assert "Categories: default (--yes never takes the folders there" in out.getvalue()
    assert SENT not in out.getvalue()


def test_the_default_flag_says_nothing_about_sending(library: Path) -> None:
    ask = cli._Asker(False, categories=cli.CategoriesFrom.DEFAULT)
    with capture() as out:
        got = cli._ask_categories(ask, fake_answers(library))
    assert got.categories is None
    assert SENT not in out.getvalue()


def test_yes_with_the_flag_takes_the_folders(library: Path) -> None:
    ask = cli._Asker(True, categories=cli.CategoriesFrom.BOTH)
    with capture() as out:
        got = cli._ask_categories(ask, fake_answers(library))
    assert got.categories is not None
    assert [c.name for c in got.categories][-4:] == ["Manuals", "Notes", "Photos", "Other"]
    assert "Categories: both (--categories)." in out.getvalue()


@pytest.mark.parametrize("keyboard", [True, False])
def test_the_flag_decides_without_asking(
    downloads: Path,
    library: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    keyboard: bool,
) -> None:
    monkeypatch.setattr("file_librarian.cli._at_terminal", lambda: keyboard)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, "--categories", "existing", stdin=answers(library, None))
    assert code == 0, out + err
    assert "Categories: existing (--categories)." in out
    assert SENT in out  # the flag takes the folders: their names go to the AI
    assert "Categories (existing" not in out
    assert names(path) == [*NEUTRAL, "Other"]


def test_the_flag_on_a_kept_config_says_it_does_nothing(downloads: Path, tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{str(downloads)!r}]\nprovider: {{name: fake, model: offline}}\n",
        encoding="utf-8",
    )
    result = runner.invoke(
        app, ["init", "--yes", "--categories", "existing", "-c", str(path), "--sample", "0"]
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "--categories has no effect" in result.stdout


# --- the output folder -----------------------------------------------------------------


def test_an_output_folder_that_does_not_exist_yet_asks_nothing(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Not yet"
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(root, None))
    assert code == 0, out + err
    assert "Categories" not in out
    assert not root.exists()
    assert names(path) == [c.name for c in LOCALES["en"].starters]


def test_an_empty_output_folder_asks_nothing(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Empty"
    root.mkdir()
    put(root, "loose.txt", b"a file, not a folder")
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(root, None))
    assert code == 0, out + err
    assert "Categories" not in out
    assert names(path) == [c.name for c in LOCALES["en"].starters]


def test_the_flag_on_an_empty_output_folder_says_so(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Empty"
    root.mkdir()
    path = tmp_path / "config.yaml"
    code, out, err = init(path, "--categories", "existing", stdin=answers(root, None))
    assert code == 0, out + err
    assert "~/Empty holds no folders to take as categories" in out
    assert names(path) == [c.name for c in LOCALES["en"].starters]


def test_portuguese_hints_and_catch_all(downloads: Path, library: Path, tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    stdin = "\n".join(["pt-BR", "", str(library), "", "existing", "demo"]) + "\n"
    code, out, err = init(path, stdin=stdin)
    assert code == 0, out + err
    cfg = load_config(path)
    assert [c.name for c in cfg.categories] == [*NEUTRAL, "Outros"]
    assert cfg.category("Notes").hint == "arquivos que pertencem a Notes"  # type: ignore[union-attr]
    assert "já tem 4 pastas que podem ser categorias" in out


def test_a_screenshots_folder_there_is_the_screenshots_category(
    downloads: Path, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shots = fake_home / "Pictures" / "Shots"
    shots.mkdir(parents=True)
    monkeypatch.setenv("FAKE_SCREENSHOT_LOCATION", "~/Pictures/Shots")
    root = fake_home / "Files"
    (root / "screenshots").mkdir(parents=True)
    (root / "Notes").mkdir()
    path = tmp_path / "config.yaml"
    stdin = "\n".join(["", "", str(root), "", "existing", "y", "demo"]) + "\n"
    code, out, err = init(path, stdin=stdin)
    assert code == 0, out + err
    cfg = load_config(path)
    assert [c.name for c in cfg.categories] == ["Notes", "screenshots", "Other"]
    assert cfg.inputs[1].category == "screenshots"


# --- hostile names -----------------------------------------------------------------------


def test_hostile_folder_names_are_skipped_with_the_reason(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Files"
    outside = tmp_path / "outside"
    outside.mkdir()
    for name in [
        "Photos",
        "photos\u00a0",  # a no-break space: not a plain name
        "Ph0tos",  # looks like Photos
        "Bad\x1b[31mName",  # an escape sequence
        "Line\nBreak",
        "Notes..old",
        "N" * 80,
        "Contrats\u202eexe",  # a right-to-left override
        "\u0421ontracts",  # a Cyrillic C
        "_Review",  # flib's own folder
        "_duplicados",
        ".hidden",
        "$RECYCLE.BIN",
        "Tool.app",
        "Pictures.photoslibrary",
        "node_modules",
    ]:
        (root / name).mkdir(parents=True)
    (root / "Linked").symlink_to(outside, target_is_directory=True)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, "--categories", "existing", stdin=answers(root, None))
    assert code == 0, out + err
    assert names(path) == ["Photos", "Other"]
    assert "~/Files already holds 1 folder that can be a category:" in out
    assert "not a category: Linked (a link, not a folder)" in out
    assert "not a category: Ph0tos (it looks like Photos)" in out
    assert "not a category: _Review (it looks like one of flib's own folders)" in out
    assert "(it holds invisible or control characters)" in out
    assert "Bad\\x1b[31mName" in out and "\x1b" not in out  # escaped, never acted on
    assert "longer than 64 characters" in out
    assert "and 1 more folder that cannot be a category" in out
    for quiet in (".hidden", "$RECYCLE", "Tool.app", "photoslibrary", "node_modules"):
        assert quiet not in out
    # Nothing was followed out of the root, and nothing was created there.
    assert list(outside.iterdir()) == []
    assert not (root / "Other").exists()


def test_existing_folders_reads_names_only(fake_home: Path, tmp_path: Path) -> None:
    root = fake_home / "Files"
    put(root / "Notes" / "deep" / "deeper", "secret.txt", b"never read")
    found = onboarding.existing_folders(root, "_Review")
    assert found.names == ("Notes",)
    assert found.skipped == ()


def test_five_hundred_folders_are_bounded(downloads: Path, fake_home: Path, tmp_path: Path) -> None:
    root = fake_home / "Files"
    for i in range(500):
        (root / f"Folder {i:03d}").mkdir(parents=True)
    found = onboarding.existing_folders(root, "_Review")
    assert len(found.names) == onboarding.MAX_OFFERED_FOLDERS
    assert found.names[0] == "Folder 000"
    assert found.left_out == 500 - onboarding.MAX_OFFERED_FOLDERS
    path = tmp_path / "config.yaml"
    code, out, err = init(path, "--categories", "existing", stdin=answers(root, None))
    assert code == 0, out + err
    assert "Only the first 40 are offered" in out
    assert len(names(path)) == onboarding.MAX_OFFERED_FOLDERS + 1


def test_a_listing_is_cut_after_its_limit(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onboarding, "MAX_LISTED_ENTRIES", 5)
    root = fake_home / "Files"
    for i in range(8):
        (root / f"Folder {i}").mkdir(parents=True)
    found = onboarding.existing_folders(root, "_Review")
    assert found.cut
    assert len(found.names) == 5


def test_look_alikes_of_one_folder_never_make_two_categories(fake_home: Path) -> None:
    """``Notes`` and ``notes`` are one folder on a volume that ignores case; spelled
    in another Unicode form, ``Café`` is one too. Whatever the volume lets coexist,
    each look-alike key is taken once."""
    root = fake_home / "Files"
    root.mkdir()
    (root / unicodedata.normalize("NFD", "Café")).mkdir()
    (root / "Notes").mkdir()
    for twin in ("NOTES", "N0tes", "Caf\u00e9 "):
        try:
            (root / twin).mkdir()
        except FileExistsError:  # a volume that ignores case
            continue
    found = onboarding.existing_folders(root, "_Review")
    keys = [look_alike_key(n) for n in found.names]
    assert len(keys) == len(set(keys))
    assert set(found.names) == {"Café", "Notes"}
    assert all(n == unicodedata.normalize("NFC", n) for n in found.names)
    categories = onboarding.existing_categories(found.names, "existing", "en")
    assert categories is not None
    data = {"provider": {"name": "fake", "model": "offline"}}
    data["categories"] = [c.as_dict() for c in categories]  # type: ignore[assignment]
    text = yaml.safe_dump(data, allow_unicode=True)
    assert yaml.safe_load(text)["categories"][0]["name"] == "Café"


def test_a_folder_like_the_catch_all_takes_its_place() -> None:
    got = onboarding.existing_categories(("Manuals", "0ther"), "existing", "en")
    assert got is not None
    assert [c.name for c in got] == ["Manuals", "0ther"]
    assert got[-1].hint == LOCALES["en"].starters[-1].hint
    assert onboarding.existing_categories(("Manuals",), "default", "en") is None
    assert onboarding.existing_categories((), "existing", "en") is None


# --- a library flib already filed --------------------------------------------------------


def test_init_again_over_a_flib_library_keeps_its_categories(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    """Some starter folders and the review folder: Enter answers both, so the starters
    without a folder yet stay, each with its own hint."""
    root = fake_home / "Files"
    for name in ("Finance", "Images", "Installers", "_Review", "Notes"):
        (root / name).mkdir(parents=True)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(root, ""))
    assert code == 0, out + err
    assert "This looks like a library flib already filed" in out
    assert "Categories (existing, default, both) [both]: " in out
    starters = LOCALES["en"].starters
    cfg = load_config(path)
    assert [c.name for c in cfg.categories] == [
        *(s.name for s in starters[:-1]),
        "Notes",
        starters[-1].name,
    ]
    for starter in starters:
        category = cfg.category(starter.name)
        assert category is not None
        assert (category.hint, category.rename) == (starter.hint, starter.rename)


def test_existing_keeps_a_starters_hint_and_rename(
    downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Files"
    for name in ("installers", "Notes"):
        (root / name).mkdir(parents=True)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, stdin=answers(root, "existing"))
    assert code == 0, out + err
    assert "[both]: existing" in out  # a folder looks like one of flib's categories
    cfg = load_config(path)
    assert [c.name for c in cfg.categories] == ["installers", "Notes", "Other"]
    installers = cfg.category("installers")
    assert installers is not None and installers.rename is False
    assert installers.hint == LOCALES["en"].starters[12].hint


def test_a_library_in_the_other_language_keeps_its_hints() -> None:
    """A starter's folder in the other language keeps its spelling and gets the hint in
    the configuration's own language."""
    got = onboarding.existing_categories(("Financeiro", "Notes"), "existing", "en")
    assert got is not None
    assert (got[0].name, got[0].hint) == ("Financeiro", LOCALES["en"].starters[0].hint)
    assert got[1].hint == "files that belong in Notes"
    pt = onboarding.existing_categories(("Finance", "Installers"), "existing", "pt-BR")
    assert pt is not None
    assert (pt[0].name, pt[0].hint) == ("Finance", LOCALES["pt-BR"].starters[0].hint)
    assert (pt[1].hint, pt[1].rename) == (LOCALES["pt-BR"].starters[12].hint, False)


def test_a_second_catch_all_folder_is_an_ordinary_category() -> None:
    got = onboarding.existing_categories(("Other", "Outros"), "existing", "pt-BR")
    assert got is not None
    assert [(c.name, c.hint) for c in got] == [
        ("Other", "arquivos que pertencem a Other"),
        ("Outros", LOCALES["pt-BR"].starters[-1].hint),
    ]


def test_one_catch_all_whatever_its_language() -> None:
    got = onboarding.existing_categories(("Notes", "Other"), "existing", "pt-BR")
    assert got is not None
    assert [c.name for c in got] == ["Notes", "Other"]
    assert got[-1].hint == LOCALES["pt-BR"].starters[-1].hint
    both = onboarding.existing_categories(("Other",), "both", "pt-BR")
    assert both is not None
    assert [c.name for c in both][-1] == "Other"
    assert "Outros" not in [c.name for c in both]


# --- the listing -------------------------------------------------------------------------


def test_a_cut_listing_says_so(
    downloads: Path, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "MAX_LISTED_ENTRIES", 5)
    root = fake_home / "Files"
    for i in range(8):
        (root / f"Folder {i}").mkdir(parents=True)
    path = tmp_path / "config.yaml"
    code, out, err = init(path, "--categories", "existing", stdin=answers(root, None))
    assert code == 0, out + err
    assert (
        "It holds more than 5 items; only some were looked at, so some folders may be missing."
        in out
    )
    assert "Only the first" not in out


def test_a_root_that_is_a_link_is_listed(fake_home: Path, tmp_path: Path) -> None:
    real = tmp_path / "real"
    (real / "Notes").mkdir(parents=True)
    (real / "Inner").symlink_to(tmp_path, target_is_directory=True)
    root = fake_home / "Files"
    root.symlink_to(real, target_is_directory=True)
    found = onboarding.existing_folders(root, "_Review")
    assert found.names == ("Notes",)
    assert [name for name, _ in found.skipped] == ["Inner"]


def test_an_unreadable_root_offers_nothing(fake_home: Path) -> None:
    root = fake_home / "Files"
    (root / "Notes").mkdir(parents=True)
    root.chmod(0)
    try:
        assert onboarding.existing_folders(root, "_Review") == onboarding.ExistingFolders()
    finally:
        root.chmod(0o755)


def test_an_entry_that_cannot_say_if_it_is_a_link_is_left_out() -> None:
    class Refusing:
        name = "Notes"

        def is_symlink(self) -> bool:
            raise PermissionError("refused by the volume")

    assert onboarding._is_link(Refusing()) is None  # type: ignore[arg-type]


def test_the_home_folders_own_folders_are_never_offered(fake_home: Path) -> None:
    for name in ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public"):
        (fake_home / name).mkdir(exist_ok=True)
    (fake_home / "Recipes").mkdir()
    found = onboarding.existing_folders(fake_home, "_Review")
    assert found.names == ("Recipes",)
    assert found.skipped == ()


def test_the_disks_own_folders_are_never_offered() -> None:
    assert onboarding._places(Path("/")) == onboarding.DISK_FOLDERS
    assert {"users", "volumes", "private", "opt", "usr"} <= onboarding.DISK_FOLDERS
