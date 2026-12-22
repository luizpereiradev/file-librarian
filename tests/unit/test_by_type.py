"""The ``by-type`` provider: files sorted by extension, with no AI (``providers/by_type.py``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import onboarding
from file_librarian.cli import app
from file_librarian.config import (
    BY_TYPE,
    Config,
    ConfigError,
    ProviderConfig,
    load_config,
    parse_config,
)
from file_librarian.locales import KINDS, LOCALES, Language
from file_librarian.models import CategoryRule, Rules
from file_librarian.providers import Provider, get_provider
from file_librarian.providers.by_type import (
    EXTENSIONS,
    KIND_OF,
    ByTypeProvider,
    category_of,
    kind_of,
    unplaced_kinds,
)
from file_librarian.ui import settings
from tests._helpers import context_for, put, write_config

runner = CliRunner()


def kinds(language: Language = "en") -> list[str]:
    return [LOCALES[language].kind_categories[kind].name for kind in KINDS]


def by_type(**overrides: object) -> Config:
    return parse_config({"provider": {"name": BY_TYPE}} | overrides)


# --- the table --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("report.pdf", "documents"),
        ("REPORT.PDF", "documents"),
        ("budget.xlsx", "spreadsheets"),
        ("data.csv", "spreadsheets"),
        ("talk.pptx", "presentations"),
        ("photo.HEIC", "images"),
        ("clip.mov", "video"),
        ("song.mp3", "audio"),
        ("backup.zip", "archives"),
        ("backup.tar.gz", "archives"),
        ("backup.tgz", "archives"),
        ("setup.dmg", "installers"),
        ("script.py", "code"),
        ("settings.json", "code"),
        ("report.pdf.zip", "archives"),  # only the last extension counts
        ("v1.2 notes", None),
        ("README", None),
        (".hidden", None),
        (".pdf", None),  # a dotfile, not an extension
        ("ends-with-a-dot.", None),
        ("thing.qqq", None),
    ],
)
def test_the_kind_comes_from_the_last_extension_in_any_case(
    name: str, kind: str | None, tmp_path: Path
) -> None:
    assert kind_of(context_for(put(tmp_path, name))) == kind


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Notes.app", "installers"),
        ("Plan.pages", "documents"),
        ("Sums.numbers", "spreadsheets"),
        ("Talk.key", "presentations"),
        ("site.js", None),  # a folder's dot means nothing
        ("photos 2026.zip", None),
        ("project", None),
    ],
)
def test_a_folder_has_a_kind_only_when_macos_shows_it_as_one_item(
    name: str, kind: str | None, tmp_path: Path
) -> None:
    put(tmp_path / name, "inside.txt")
    assert kind_of(context_for(tmp_path / name)) == kind


def test_each_extension_is_listed_once_and_each_kind_has_a_category() -> None:
    listed = [e for group in EXTENSIONS.values() for e in group.split()]
    assert len(listed) == len(set(listed)) == len(KIND_OF)
    assert all(e == e.lower() and not e.startswith(".") for e in listed)
    assert set(EXTENSIONS) == set(KINDS)
    for locale in LOCALES.values():
        assert set(locale.kind_categories) == set(KINDS)
        assert len(set(kinds(locale.language))) == len(KINDS)


# --- the category of a kind ---------------------------------------------------------------


def test_the_category_is_found_by_name_in_any_language_then_the_wider_one() -> None:
    assert category_of("images", ["images", "Other"], "en") == "images"  # as spelled
    assert category_of("images", ["Imagens", "Other"], "en") == "Imagens"
    assert category_of("images", ["Imagens", "Images"], "en") == "Images"  # its language first
    assert category_of("audio", ["Video and audio", "Other"], "en") == "Video and audio"
    assert category_of("audio", ["Audio", "Video and audio"], "en") == "Audio"
    assert category_of("code", ["Images", "Other"], "en") is None


def test_the_answer_is_a_category_and_nothing_made_up(tmp_path: Path) -> None:
    provider = get_provider(by_type().provider)
    assert isinstance(provider, ByTypeProvider) and isinstance(provider, Provider)
    assert provider.local and not provider.attachments
    rules = Rules(
        categories=(CategoryRule("Images"), CategoryRule("Other"), CategoryRule("Trips")),
        language="en",
    )
    photo = provider.classify(context_for(put(tmp_path, "beach.jpg")), rules)
    assert (photo.category, photo.suggested_name, photo.name_choice) == (
        "Images",
        "beach",
        "original",
    )
    # A kind with no category and an unknown extension both go to the catch-all one.
    for name in ("song.mp3", "thing.qqq", "README"):
        assert provider.classify(context_for(put(tmp_path, name)), rules).category == "Other"
    assert provider.cost_usd(provider.last_usage) == 0.0


# --- the configuration --------------------------------------------------------------------


def test_no_model_is_needed_and_only_by_type_asks_no_ai() -> None:
    cfg = by_type()
    assert cfg.provider.model == "none" and not cfg.provider.asks_ai
    assert ProviderConfig(name="fake", model="x").asks_ai
    with pytest.raises(ConfigError, match=r"provider\.model"):
        parse_config({"provider": {"name": "anthropic"}})


def test_text_is_recognised_only_when_search_inside_files_needs_it() -> None:
    assert not by_type().recognizes_text
    assert by_type(search={"text": {"enabled": True}}).recognizes_text
    assert not by_type(search={"text": {"enabled": True}}, ocr={"enabled": False}).recognizes_text


# --- what is said about it ----------------------------------------------------------------


def test_check_config_says_no_ai_and_fully_local(tmp_path: Path, downloads: Path) -> None:
    names = json.dumps([{"name": n} for n in [*kinds(), "Other"]])
    path = write_config(tmp_path, downloads, "{name: by-type}", f"categories: {names}\n")
    result = runner.invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "provider: by-type (no AI" in result.stdout
    assert "fully local: yes" in result.stdout
    assert "ocr: on, but not used" in result.stdout
    assert "no category for these types" not in result.stdout + result.stderr
    assert "cost" not in result.stdout.replace("no cost", "")


def test_check_config_lists_the_types_with_no_category(tmp_path: Path, downloads: Path) -> None:
    extra = "categories: [{name: Images}, {name: Video and audio}, {name: Other}]\n"
    path = write_config(tmp_path, downloads, "{name: by-type}", extra)
    assert unplaced_kinds(load_config(path)) == [
        n for n in kinds() if n not in {"Images", "Video", "Audio"}
    ]
    result = runner.invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0
    said = result.stdout + result.stderr
    assert "no category for these types of file: Documents, Spreadsheets" in said
    assert "They go to Other" in said


def test_doctor_and_status_say_it_too(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads, "{name: by-type}")
    doctor = runner.invoke(app, ["doctor", "--stdout", "-c", str(path)])
    assert "by-type" in doctor.stdout and "<model>" not in doctor.stdout
    assert "on, not used (no AI, and search.text is off)" in doctor.stdout
    status = runner.invoke(app, ["status", "-c", str(path)])
    assert "no AI: files are sorted by type and keep their names" in status.stdout
    assert "demo mode" not in status.stdout


def test_settings_offer_it_and_say_nothing_leaves() -> None:
    ai = parse_config({"provider": {"name": "anthropic", "model": "claude-haiku-5-5"}})
    last = settings.provider_choices(ai)[-1]
    assert (last.name, last.label) == (BY_TYPE, "By type (no AI)")
    mine = by_type(categories=[{"name": n} for n in [*kinds(), "Other"]])
    choices = settings.provider_choices(mine)
    assert choices[0].name == BY_TYPE and [c.name for c in choices].count(BY_TYPE) == 1
    assert "anthropic" in [c.name for c in choices]  # the way up
    assert "nothing leaves this Mac" in str(settings.leaves(mine))
    partly = by_type(categories=[{"name": "Images"}, {"name": "Other"}])
    assert "go to Other: Documents" in str(settings.leaves(partly))


def test_it_has_no_quality_to_measure(tmp_path: Path) -> None:
    result = runner.invoke(app, ["eval", "--provider", BY_TYPE, "--model", "none"])
    assert result.exit_code != 0
    assert "by-type uses no AI" in result.stdout + result.stderr


# --- flib init ------------------------------------------------------------------------------


def init(path: Path, *args: str, stdin: str | None = None) -> tuple[str, Config]:
    result = runner.invoke(app, ["init", "-c", str(path), *args], input=stdin)
    assert result.exit_code == 0, result.stdout + result.stderr
    return result.stdout, load_config(path)


@pytest.mark.parametrize(("language", "last"), [("en", "Other"), ("pt-BR", "Outros")])
def test_init_offers_it_and_writes_a_category_per_type(
    language: Language, last: str, downloads: Path, tmp_path: Path
) -> None:
    put(downloads, "beach.jpg", b"a photo")
    path = tmp_path / "config.yaml"
    # language, folder, output, review, provider; then no daily run and no menu bar item.
    out, cfg = init(path, stdin=f"{language}\n\n\n\nby-type\nn\nn\n")
    assert "  by-type " in out
    assert (cfg.provider.name, cfg.language) == (BY_TYPE, language)
    assert [c.name for c in cfg.categories] == [*kinds(language), last]
    text = path.read_text(encoding="utf-8")
    assert "name: by-type" in text and "\n  model:" not in text
    # The trial runs without a question: nothing is sent.
    if language == "en":
        assert "No AI reads them, nothing leaves this Mac and it costs nothing" in out
        assert "Trial on 1 copy" in out and "Nothing left this Mac" in out
        assert "demo mode" not in out.lower()
    assert unplaced_kinds(cfg) == []


def test_init_by_type_answers_without_a_keyboard(downloads: Path, tmp_path: Path) -> None:
    put(downloads, "beach.jpg", b"a photo")
    out, cfg = init(tmp_path / "config.yaml", "--by-type", "--yes")
    assert cfg.provider.name == BY_TYPE
    assert [c.name for c in cfg.categories] == [*kinds(), "Other"]
    assert "Trial on 1 copy" in out  # nothing is sent, so --yes runs it
    assert (downloads / "beach.jpg").exists()


def test_init_refuses_by_type_with_local(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    result = runner.invoke(app, ["init", "-c", str(path), "--by-type", "--local", "--yes"])
    assert result.exit_code == 1 and "not both" in result.stderr
    assert not path.exists()


@pytest.mark.parametrize("choice", ["existing", "both"])
def test_folders_already_there_stay_beside_the_types_categories(
    choice: str, downloads: Path, fake_home: Path, tmp_path: Path
) -> None:
    root = fake_home / "Files"
    for name in ("imagens", "Trips", "other"):
        put(root / name, "kept.txt", b"already filed")
    out, cfg = init(
        tmp_path / "config.yaml",
        *("--by-type", "--categories", choice, "--sample", "0"),
        stdin=f"\n\n{root}\n\nn\nn\n",
    )
    names = [c.name for c in cfg.categories]
    # The folder that is a type's category takes its place, as spelled; the catch-all is last.
    assert names == [("imagens" if n == "Images" else n) for n in kinds()] + ["Trips", "other"]
    assert "sent to the AI" not in out
    assert unplaced_kinds(cfg) == []


def test_a_screenshots_folder_keeps_its_names() -> None:
    answers = onboarding.Answers(
        "en", Path("/in"), Path("/out"), "_Review", BY_TYPE,
        screenshots=Path("/shots"), screenshot_names=True,
    )  # fmt: skip
    assert not answers.content_names
