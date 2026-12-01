"""flib fix: correcting one file, and learning from it (RF-29)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import pipeline
from file_librarian.cli import app
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.executor import recover
from file_librarian.finder_tags import USER_TAGS, read_tags
from file_librarian.fix import FixError, FixReport, extension_of, fix_file
from file_librarian.fsops import move_no_replace
from file_librarian.models import Classification, Correction, FileStatus, OperationStatus
from file_librarian.providers.fake import FakeProvider
from file_librarian.search import search
from file_librarian.undo import undo_file, undo_run
from tests._helpers import (
    Crash,
    case_insensitive,
    fake_config,
    library,
    make_old,
    names,
    organize,
    put,
    row_for,
    set_tags,
    write_xattr,
)

pytestmark = pytest.mark.integration


def answer(category: str, confidence: float = 0.75) -> Classification:
    return Classification(
        category=category,
        suggested_name="x",
        description=f"A {category.lower()} document.",
        confidence=confidence,
    )


def fix(cfg: Config, path: Path, **kwargs: Any) -> FixReport:
    with Store.open(cfg.database) as store:
        return fix_file(cfg, store, path, **kwargs)


def corrections(cfg: Config) -> list[tuple[str, str | None, str]]:
    with Store.open(cfg.database) as store:
        rows = store.conn.execute("SELECT field, old_value, new_value FROM corrections ORDER BY id")
        return [tuple(r) for r in rows]


def test_fix_category_moves_indexes_and_records(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"bill.txt": (b"electricity bill", answer("Other"))})
    report = fix(cfg, library(downloads) / "Other" / "bill.txt", category="Finance")
    target = library(downloads) / "Finance" / "bill.txt"
    assert report.destination == target and target.exists()
    assert not (library(downloads) / "Other" / "bill.txt").exists()
    assert report.category == ("Other", "Finance") and report.name is None
    row = row_for(cfg, "bill.txt")
    assert (row.status, row.category, row.current_path) == (FileStatus.ORGANIZED, "Finance", target)
    assert corrections(cfg) == [("category", "Other", "Finance")]
    with Store.open(cfg.database) as store:
        [hit] = search(store, "bill")
    assert (hit.path, hit.category) == (str(target), "Finance")


def test_fix_is_undone_like_a_run(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"bill.txt": (b"electricity bill", answer("Other"))})
    fix(cfg, library(downloads) / "Other" / "bill.txt", category="Finance", name="power")
    with Store.open(cfg.database) as store:
        assert len(store.current_corrections()) == 2
        report = undo_run(store, config=cfg)
        assert len(report.restored) == 1
        # Undone, the correction no longer teaches anything.
        assert store.current_corrections() == []
    row = row_for(cfg, "bill.txt")
    assert (row.status, row.category) == (FileStatus.ORGANIZED, "Other")
    assert row.current_path == library(downloads) / "Other" / "bill.txt"
    assert row.current_path.exists()


def test_undo_file_of_a_fix(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other", 0.5))})
    review = library(downloads) / "_Review" / "a.txt"
    assert row_for(cfg, "a.txt").status is FileStatus.REVIEW
    report = fix(cfg, review, category="images")  # case-insensitive match
    assert report.destination == library(downloads) / "Images" / "a.txt"
    assert report.category == (None, "Images")
    with Store.open(cfg.database) as store:
        undo_file(store, report.destination, config=cfg)
    row = row_for(cfg, "a.txt")
    assert (row.status, row.category, row.current_path) == (FileStatus.REVIEW, None, review)


def test_rename_keeps_the_extension_and_the_folder(downloads: Path, cfg: Config) -> None:
    organize(
        downloads, cfg, {"a.txt": (b"a", answer("Finance")), "b.txt": (b"b", answer("Other", 0.5))}
    )
    report = fix(cfg, library(downloads) / "Finance" / "a.txt", name="october invoice")
    assert report.destination == library(downloads) / "Finance" / "october invoice.txt"
    assert report.name == ("a.txt", "october invoice.txt") and report.category is None
    # A file in review can be renamed and stay there.
    review = fix(cfg, library(downloads) / "_Review" / "b.txt", name="b.md", change_extension=True)
    assert review.destination == library(downloads) / "_Review" / "b.md"
    assert row_for(cfg, "b.txt").status is FileStatus.REVIEW
    assert corrections(cfg) == [
        ("name", "a.txt", "october invoice.txt"),
        ("name", "b.txt", "b.md"),
    ]


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("invoice.command", r"\.txt to \.command"),
        ("invoice.TXT.app", r"\.txt to \.app"),
        ("notes.md", r"\.txt to \.md"),
    ],
)
def test_a_new_name_that_changes_the_extension_is_refused(
    downloads: Path, cfg: Config, name: str, message: str
) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Finance"))})
    path = library(downloads) / "Finance" / "a.txt"
    with pytest.raises(FixError, match=message) as refused:
        fix(cfg, path, name=name)
    assert "--change-extension" in str(refused.value)
    stem = name.rsplit(".", 1)[0]
    assert f"or name it {stem}.txt" in str(refused.value)  # the way to keep it
    assert names(library(downloads) / "Finance") == ["a.txt"] and corrections(cfg) == []
    # The same extension in another case is the same extension.
    assert fix(cfg, path, name="Invoice.TXT").destination.name == "Invoice.TXT"


def _units(downloads: Path, cfg: Config, *names: str) -> None:
    """Folders in Downloads, each filed whole (a unit) into Finance."""
    for name in names:
        put(downloads / name, "inside.txt", b"inside " + name.encode())
        make_old(downloads / name)
    answers = {name: answer("Finance") for name in names}
    pipeline.run(cfg, FakeProvider(answers), simulate=False)


@pytest.mark.parametrize(
    ("unit", "new", "kept"),
    [
        ("Dr. Smith letters", "Dr. Jones letters", "Dr. Jones letters"),
        ("Dr. Smith letters", "Letters", "Letters"),
        ("Taxes 2025.11", "Taxes 2025.12", "Taxes 2025.12"),
        ("Release v1.2", "Release v1.3", "Release v1.3"),
        ("Papers.app", "Notes.app", "Notes.app"),
        ("Papers.app", "Notes.APP", "Notes.APP"),
    ],
)
def test_a_unit_is_renamed_when_its_name_keeps_its_extension(
    downloads: Path, cfg: Config, unit: str, new: str, kept: str
) -> None:
    """A dot followed by words is part of a name, not an extension."""
    _units(downloads, cfg, unit)
    report = fix(cfg, library(downloads) / "Finance" / unit, name=new)
    assert report.destination == library(downloads) / "Finance" / kept
    assert (report.destination / "inside.txt").exists()


@pytest.mark.parametrize(("new", "message"), [("Papers", r"\.app to no extension"),
                                              ("Papers.zip", r"\.app to \.zip")])  # fmt: skip
def test_a_bundle_keeps_its_extension(downloads: Path, cfg: Config, new: str, message: str) -> None:
    _units(downloads, cfg, "Papers.app")
    with pytest.raises(FixError, match=message):
        fix(cfg, library(downloads) / "Finance" / "Papers.app", name=new)
    assert (library(downloads) / "Finance" / "Papers.app").is_dir()


def test_a_dot_followed_by_words_is_part_of_the_name(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"Meeting 10.30 notes": (b"m", answer("Finance"))})
    folder = library(downloads) / "Finance"
    report = fix(cfg, folder / "Meeting 10.30 notes", name="Meeting 11.45 notes")
    assert report.destination == folder / "Meeting 11.45 notes"
    organize(downloads, cfg, {"plan.txt": (b"p", answer("Finance"))})
    report = fix(cfg, folder / "plan.txt", name="Plan v2. final")  # keeps its .txt
    assert report.destination == folder / "Plan v2. final.txt"


@pytest.mark.parametrize(
    ("original", "new", "kept"),
    [
        ("Taxes 2025.11", "Taxes 2025.12", "Taxes 2025.12"),  # digits: not an extension
        ("Release v1.2", "Release v1.3", "Release v1.3"),
        ("a.txt", "notes 2026.11", "notes 2026.11.txt"),
        ("a.txt", "Release v1.3", "Release v1.3.txt"),
    ],
)
def test_a_dot_and_digits_are_part_of_the_name(
    downloads: Path, cfg: Config, original: str, new: str, kept: str
) -> None:
    organize(downloads, cfg, {original: (b"o", answer("Finance"))})
    folder = library(downloads) / "Finance"
    assert fix(cfg, folder / original, name=new).destination == folder / kept


@pytest.mark.parametrize(
    ("name", "plain", "numbered"),
    [
        ("archive.7z.001", "", ".7z.001"),
        ("archive.ZIP.002", "", ".ZIP.002"),
        ("archive.tar.gz.003", "", ".tar.gz.003"),
        ("backup.001", "", ".001"),
        ("film.part1.rar", ".rar", ".rar"),
        ("Taxes 2025.11", "", ""),
        ("Release v1.2", "", ""),
        ("Taxes.2025", "", ""),
        ("notes.10", "", ""),
        ("a.pdf", ".pdf", ".pdf"),
        ("Release.v1.10", "", ""),  # a part number has exactly three digits
        ("report.pdf.2025", "", ""),
        ("x.7z.0000000000001", "", ""),
        ("backup.\u0660\u0660\u0661", "", ""),  # Arabic-Indic digits: not a part
        ("backup.\uff10\uff10\uff11", "", ""),  # full-width digits: not a part
        ("IMG.123", "", ".123"),
        (".hidden.001", "", ".001"),
        ("Notes 2025.001", "", ""),  # after a digit, three digits are part of the name
        ("Version 1.0.001", "", ""),
        ("Chapter 1.100", "", ""),
        ("v2.000", "", ""),
    ],
)
def test_the_numbered_parts_of_a_split_file(name: str, plain: str, numbered: str) -> None:
    assert extension_of(name) == plain
    assert extension_of(name, numbered=True) == numbered


@pytest.mark.parametrize(
    ("original", "new", "kept"),
    [
        ("archive.7z.001", "x", "x.7z.001"),
        ("archive.7z.001", "x.7Z.001", "x.7Z.001"),  # the same extension in another case
        ("archive.7z.001", "x. .", "x.7z.001"),
        ("archive.7z.001", "Taxes 2025.11", "Taxes 2025.11.7z.001"),
        ("archive.tar.gz.003", "x", "x.tar.gz.003"),
        ("backup.001", "x", "x.001"),
        ("backup.001", "Release v1.2", "Release v1.2.001"),
        ("backup.001", "Notes 2025.002", "Notes 2025.002.001"),
        ("a.pdf", "Report 2025.001", "Report 2025.001.pdf"),  # typed digits: part of the name
        ("a.txt", "x.7z.001", "x.7z.001.txt"),
        ("IMG.123", "x", "x.123"),
        ("Release.v1.10", "Release.v1.11", "Release.v1.11"),
        ("Release.v1.10", "x", "x"),
        ("Meeting.Dec.10", "Meeting.Dec.11", "Meeting.Dec.11"),
        ("Notes.Nov.2025", "x", "x"),
        ("report.pdf.2025", "x", "x"),
        ("x.7z.0000000000001", "y", "y"),
        ("backup.\u0660\u0660\u0661", "x", "x"),
        ("backup.\uff10\uff10\uff11", "x", "x"),
        ("Notes 2025.001", "Notes 2025.002", "Notes 2025.002"),
        ("Notes 2025.001", "Notes 2026", "Notes 2026"),
        ("Version 1.0.001", "x", "x"),
        ("Chapter 1.100", "Chapter 1.101", "Chapter 1.101"),
        ("v2.000", "v3.001", "v3.001"),
    ],
)
def test_a_split_file_keeps_its_numbered_extension(
    downloads: Path, cfg: Config, original: str, new: str, kept: str
) -> None:
    organize(downloads, cfg, {original: (b"o", answer("Finance"))})
    folder = library(downloads) / "Finance"
    assert fix(cfg, folder / original, name=new).destination == folder / kept


@pytest.mark.parametrize(
    ("original", "new", "message", "hint"),
    [
        ("archive.7z.001", "x.7z.002", r"\.7z\.001 to \.7z\.002", "x.7z.001"),
        ("archive.7z.001", "x.002", r"\.7z\.001 to \.002", "x.7z.001"),
        ("archive.7z.001", "x.7z", r"\.7z\.001 to \.7z", "x.7z.001"),
        ("backup.001", "x.002", r"\.001 to \.002", "x.001"),
        ("backup.001", "x.zip", r"\.001 to \.zip", "x.001"),
        ("IMG.123", "x.124", r"\.123 to \.124", "x.123"),
    ],
)
def test_a_new_part_number_is_an_extension_change(
    downloads: Path, cfg: Config, original: str, new: str, message: str, hint: str
) -> None:
    organize(downloads, cfg, {original: (b"o", answer("Finance"))})
    folder = library(downloads) / "Finance"
    with pytest.raises(FixError, match=message) as refused:
        fix(cfg, folder / original, name=new)
    assert "--change-extension" in str(refused.value) and f"or name it {hint}" in str(refused.value)
    assert names(folder) == [original]
    changed = fix(cfg, folder / original, name=new, change_extension=True)
    assert changed.destination == folder / new


@pytest.mark.parametrize("name", ["a/b.7z.002", "..", ".hidden.001"])
def test_change_extension_on_a_split_file_keeps_the_name_rules(
    downloads: Path, cfg: Config, name: str
) -> None:
    organize(downloads, cfg, {"archive.7z.001": (b"o", answer("Finance"))})
    folder = library(downloads) / "Finance"
    with pytest.raises(FixError, match="not a plain file name"):
        fix(cfg, folder / "archive.7z.001", name=name, change_extension=True)
    assert names(folder) == ["archive.7z.001"]


def test_a_folder_with_a_numbered_name_has_no_extension(downloads: Path, cfg: Config) -> None:
    _units(downloads, cfg, "Backups 2025.001")
    report = fix(cfg, library(downloads) / "Finance" / "Backups 2025.001", name="Backups 2026")
    assert report.destination == library(downloads) / "Finance" / "Backups 2026"
    assert (report.destination / "inside.txt").exists()


def test_trailing_dots_never_double_the_extension(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.pdf": (b"a", answer("Finance"))})
    report = fix(cfg, library(downloads) / "Finance" / "a.pdf", name="invoice.")
    assert report.destination.name == "invoice.pdf"
    report = fix(cfg, report.destination, name="bill. . .")
    assert report.destination.name == "bill.pdf"
    with pytest.raises(FixError, match="not a plain file name"):
        fix(cfg, report.destination, name="..")


def test_change_extension_renames_on_purpose(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Finance"))})
    report = fix(
        cfg, library(downloads) / "Finance" / "a.txt", name="notes.md", change_extension=True
    )
    assert report.destination == library(downloads) / "Finance" / "notes.md"


def test_taken_names_get_a_counter(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other")), "b.txt": (b"b", answer("Finance"))})
    report = fix(cfg, library(downloads) / "Other" / "a.txt", category="Finance", name="b")
    assert report.destination == library(downloads) / "Finance" / "b-2.txt"
    assert (library(downloads) / "Finance" / "b.txt").read_bytes() == b"b"


def test_changing_only_the_case_renames_in_place(downloads: Path, cfg: Config) -> None:
    if not case_insensitive(downloads):
        pytest.skip("the temporary folder's volume is case-sensitive; there is no clash")
    organize(downloads, cfg, {"bill.txt": (b"bill", answer("Other"))})
    other = library(downloads) / "Other"
    report = fix(cfg, other / "bill.txt", name="Bill")
    assert report.destination == other / "Bill.txt"
    assert names(other) == ["Bill.txt"]
    assert corrections(cfg) == [("name", "bill.txt", "Bill.txt")]
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    assert names(other) == ["bill.txt"]
    assert row_for(cfg, "bill.txt").current_path == other / "bill.txt"


def test_refusals_change_nothing(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other")), "b.txt": (b"b", answer("Other"))})
    other = library(downloads) / "Other"
    cases: list[tuple[Path, dict[str, Any], str]] = [
        (other / "a.txt", {}, "say what to change"),
        (downloads / "nope.txt", {"category": "Finance"}, "not a file flib organized"),
        (other / "a.txt", {"category": "Nope"}, "unknown category"),
        (other / "a.txt", {"category": "Other"}, "already there"),
        (other / "a.txt", {"name": "../escape"}, "not a plain file name"),
        (other / "a.txt", {"name": ".hidden"}, "not a plain file name"),
        (other / "a.txt", {"name": "x" * 300}, "longer than macOS allows"),
    ]
    for path, kwargs, message in cases:
        with pytest.raises(FixError, match=message):
            fix(cfg, path, **kwargs)
    (other / "b.txt").write_bytes(b"edited")
    with pytest.raises(FixError, match="changed or moved"):
        fix(cfg, other / "b.txt", category="Finance")
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    with pytest.raises(FixError, match="is skipped"):
        fix(cfg, downloads / "a.txt", category="Finance")
    assert corrections(cfg) == []


def test_a_failed_move_is_journaled_as_failed(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    (library(downloads) / "Finance").write_text("not a folder", encoding="utf-8")
    with pytest.raises(FixError, match="could not move"):
        fix(cfg, library(downloads) / "Other" / "a.txt", category="Finance")
    with Store.open(cfg.database) as store:
        statuses = [r[0] for r in store.conn.execute("SELECT status FROM operations ORDER BY id")]
    assert statuses == ["done", "failed"]
    assert row_for(cfg, "a.txt").category == "Other" and corrections(cfg) == []


# --- learning: corrections become examples -----------------------------------------


def classify_new(downloads: Path, cfg: Config, name: str = "new.txt") -> FakeProvider:
    put(downloads, name, name.encode())
    provider = FakeProvider(default=answer("Other"))
    pipeline.run(cfg, provider, simulate=True)
    return provider


def test_a_later_request_carries_the_correction(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"bill.txt": (b"electricity bill", answer("Other"))})
    fix(cfg, library(downloads) / "Other" / "bill.txt", category="Finance", name="power")
    provider = classify_new(downloads, cfg)
    [rules] = provider.rules
    # The category correction only: a name correction's names, like the description,
    # came from the file or the model and never go into the instructions.
    assert rules.examples == (Correction("Other", "Finance", ".txt", False),)
    assert "electricity" not in repr(rules.examples)  # never file content


def test_a_new_correction_invalidates_cached_answers(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    put(downloads, "new.txt", b"new")
    provider = FakeProvider(default=answer("Other"))
    pipeline.run(cfg, provider, simulate=True)
    pipeline.run(cfg, provider, simulate=True)
    assert len(provider.calls) == 1  # cached
    fix(cfg, library(downloads) / "Other" / "a.txt", category="Finance")
    pipeline.run(cfg, provider, simulate=True)
    assert len(provider.calls) == 2


def test_examples_are_capped_newest_first(downloads: Path) -> None:
    cfg = fake_config(downloads, provider={"max_examples": 2})
    organize(downloads, cfg, {f"f{i}.txt": (f"{i}".encode(), answer("Other")) for i in range(3)})
    for i in range(3):
        fix(cfg, library(downloads) / "Other" / f"f{i}.txt", category="Finance")
    [rules] = classify_new(downloads, cfg).rules
    assert [e.new_value for e in rules.examples] == ["Finance", "Finance"]
    with Store.open(cfg.database) as store:
        newest = [r.current_name for r in store.current_corrections()]
    assert newest == ["f2.txt", "f1.txt", "f0.txt"]

    off = fake_config(downloads, provider={"max_examples": 0})
    assert all(r.examples == () for r in classify_new(downloads, off, "other.txt").rules)


def test_never_send_and_sensitive_files_are_never_examples(downloads: Path) -> None:
    # Secret detection off, so a credential-like name gets organized at all.
    cfg = fake_config(downloads, never_send=["*.secret"], sensitive={"detect_secrets": False})
    organize(
        downloads,
        cfg,
        {
            "plan.secret": (b"withheld", answer("Other")),
            "ok.txt": (b"fine", answer("Other")),
            "draft.txt": (b"draft", answer("Other")),
        },
    )
    fix(cfg, library(downloads) / "Other" / "plan.secret", category="Finance")
    fix(cfg, library(downloads) / "Other" / "ok.txt", category="Finance")
    # Renamed to a never_send name: neither name may teach anything.
    fix(cfg, library(downloads) / "Other" / "draft.txt", name="draft.secret", change_extension=True)
    with Store.open(cfg.database) as store:
        # A sensitive row (as reconcile may record a rename for) is left out too.
        row = next(r for r in store.all_files() if r.original_name == "ok.txt")
        store.add_correction(row.id, "name", "ok.txt", "ok.txt")
        store.set_file_status(row.id, FileStatus.SENSITIVE)
        assert "ok.txt" not in {r.current_name for r in store.current_corrections()}
    # Credential-like names never teach, whatever never_send says.
    organize(downloads, cfg, {"id_rsa_backup.txt": (b"k", answer("Other"))})
    fix(cfg, library(downloads) / "Other" / "id_rsa_backup.txt", category="Finance")
    [rules] = classify_new(downloads, cfg).rules
    assert rules.examples == ()


# --- the command ---------------------------------------------------------------------


def test_cli_fix(tmp_path: Path, downloads: Path, cfg: Config) -> None:
    config_file = tmp_path / "c.yaml"
    config_file.write_text(
        f"inputs: [{downloads}]\nprovider: {{name: fake, model: x}}\n", encoding="utf-8"
    )
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    runner = CliRunner()
    path = str(library(downloads) / "Other" / "a.txt")
    args = ["fix", path, "--category", "Finance", "--name", "receipt", "-c", str(config_file)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.stderr
    assert "moved   Other/a.txt  ->  Finance/receipt.txt" in result.stdout
    assert "learned category: Other -> Finance" in result.stdout
    assert "learned name: a.txt -> receipt.txt" in result.stdout
    undo = runner.invoke(app, ["undo", "-c", str(config_file)])
    assert undo.exit_code == 0, undo.stderr
    assert "1 restored" in undo.stdout
    assert row_for(cfg, "a.txt").category == "Other"
    failed = runner.invoke(app, ["fix", path, "-c", str(config_file)])
    assert failed.exit_code == 1 and "say what to change" in failed.stderr
    renamed = str(library(downloads) / "Other" / "a.txt")
    refused = runner.invoke(app, ["fix", renamed, "--name", "a.command", "-c", str(config_file)])
    assert refused.exit_code == 1 and "--change-extension" in refused.stderr
    assert (library(downloads) / "Other" / "a.txt").exists()
    args = ["fix", renamed, "--name", "a.md", "--change-extension", "-c", str(config_file)]
    changed = runner.invoke(app, args)
    assert changed.exit_code == 0, changed.stderr
    assert (library(downloads) / "Other" / "a.md").exists()


def _cli(tmp_path: Path, downloads: Path, cfg: Config, original: str) -> tuple[Path, Path]:
    """``original`` filed into Other, and a config file for ``flib``."""
    config_file = tmp_path / "c.yaml"
    config_file.write_text(
        f"inputs: [{downloads}]\nprovider: {{name: fake, model: x}}\n", encoding="utf-8"
    )
    organize(downloads, cfg, {original: (b"o", answer("Other"))})
    return library(downloads) / "Other", config_file


@pytest.mark.parametrize(
    ("original", "new", "kept"),
    [
        ("archive.7z.001", "x", "x.7z.001"),
        ("backup.001", "x", "x.001"),
        ("IMG.123", "x", "x.123"),
        ("a.pdf", "Report 2025.001", "Report 2025.001.pdf"),
        ("Notes 2025.001", "Notes 2025.002", "Notes 2025.002"),
        ("Release.v1.10", "Release.v1.11", "Release.v1.11"),
        ("Taxes 2025.11", "Taxes 2025.12", "Taxes 2025.12"),
    ],
)
def test_cli_fix_keeps_the_part_number_of_a_split_file(
    tmp_path: Path, downloads: Path, cfg: Config, original: str, new: str, kept: str
) -> None:
    folder, config_file = _cli(tmp_path, downloads, cfg, original)
    args = ["fix", str(folder / original), "--name", new, "-c", str(config_file)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.stderr
    assert names(folder) == [kept]


@pytest.mark.parametrize(
    ("original", "new", "hint"),
    [
        ("archive.7z.001", "x.7z.002", "x.7z.001"),
        ("backup.001", "x.002", "x.001"),
        ("backup.001", "x.zip", "x.001"),
    ],
)
def test_cli_fix_refuses_a_new_part_number(
    tmp_path: Path, downloads: Path, cfg: Config, original: str, new: str, hint: str
) -> None:
    folder, config_file = _cli(tmp_path, downloads, cfg, original)
    runner = CliRunner()
    args = ["fix", str(folder / original), "--name", new, "-c", str(config_file)]
    refused = runner.invoke(app, args)
    assert refused.exit_code == 1 and "--change-extension" in refused.stderr
    assert f"or name it {hint}" in refused.stderr
    assert names(folder) == [original]
    changed = runner.invoke(app, [*args, "--change-extension"])
    assert changed.exit_code == 0, changed.stderr
    assert names(folder) == [new]


# --- Finder tags (RF-36) --------------------------------------------------------------


def test_fix_swaps_the_tag_flib_added_and_undo_swaps_it_back(downloads: Path, cfg: Config) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    other = library(downloads) / "Other" / "a.txt"
    set_tags(other, ["Work\n4", "Other"])  # the user's tag, then flib's
    report = fix(cfg, other, category="Finance")
    assert report.warnings == []
    assert read_tags(report.destination) == ["Work\n4", "Finance"]
    report = fix(cfg, report.destination, category="Images")
    assert read_tags(report.destination) == ["Work\n4", "Images"]
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
        assert read_tags(library(downloads) / "Finance" / "a.txt") == ["Work\n4", "Finance"]
        undo_run(store, report.run_id - 1, config=cfg)  # the first fix
    assert read_tags(other) == ["Work\n4", "Other"]
    # A rename alone keeps the tags as they are.
    renamed = fix(cfg, other, name="b")
    assert read_tags(renamed.destination) == ["Work\n4", "Other"]


def test_fix_keeps_the_users_own_tag_and_honours_the_option(downloads: Path) -> None:
    cfg = fake_config(downloads, finder_tags={"enabled": False})
    put(downloads, "a.txt", b"a")
    set_tags(downloads / "a.txt", ["Other"])  # the user's, not flib's: no tag was recorded
    pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
    report = fix(cfg, library(downloads) / "Other" / "a.txt", category="Finance")
    assert read_tags(report.destination) == ["Other"]


def test_fix_tag_trouble_is_only_a_warning(tmp_path: Path, downloads: Path, cfg: Config) -> None:
    config_file = tmp_path / "c.yaml"
    config_file.write_text(
        f"inputs: [{downloads}]\nprovider: {{name: fake, model: x}}\n", encoding="utf-8"
    )
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    path = library(downloads) / "Other" / "a.txt"
    write_xattr(path, USER_TAGS, b"\x00not a plist")
    args = ["fix", str(path), "--category", "Finance", "-c", str(config_file)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.stderr
    assert (library(downloads) / "Finance" / "a.txt").exists()
    assert result.stdout.count("warning") == 2  # not removed, not set


# --- a crash in the middle of a fix (#47) --------------------------------------------


def crash_fix(
    cfg: Config, path: Path, patch: pytest.MonkeyPatch, where: str, crash: Any, **kwargs: Any
) -> None:
    with patch.context() as p, pytest.raises(Crash):
        p.setattr(where, crash)
        fix(cfg, path, **kwargs)
    with Store.open(cfg.database) as store:
        assert store.operations()[-1].status is OperationStatus.PLANNED


def raise_crash(*_args: Any, **_kwargs: Any) -> None:
    raise Crash


def move_then_crash(src: Path, dst: Path) -> None:
    move_no_replace(src, dst)
    raise Crash


def run_finished(cfg: Config, run_id: int) -> tuple[int, int]:
    with Store.open(cfg.database) as store:
        row = store.conn.execute(
            "SELECT finished_at IS NOT NULL, errors FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
    return int(row[0]), int(row[1])


@pytest.mark.parametrize(
    "where",
    ["file_librarian.fix.ensure_folder", "file_librarian.fix.move_no_replace"],
    ids=["before the folder", "before the rename"],
)
def test_recovery_fails_a_fix_that_never_moved(
    downloads: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    source = library(downloads) / "Other" / "a.txt"
    before = row_for(cfg, "a.txt")
    crash_fix(cfg, source, monkeypatch, where, raise_crash, category="Finance", name="b")
    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 1
        op = store.operations()[-1]
    assert op.status is OperationStatus.FAILED
    # The fix never happened: the file and its row are exactly as they were.
    assert row_for(cfg, "a.txt") == before and source.read_bytes() == b"a"
    assert corrections(cfg) == []
    assert run_finished(cfg, op.run_id) == (1, 1)
    assert read_tags(source) == ["Other"]


def test_recovery_finishes_a_fix_that_moved(
    downloads: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    source = library(downloads) / "Other" / "a.txt"
    where = "file_librarian.fix.move_no_replace"
    crash_fix(cfg, source, monkeypatch, where, move_then_crash, category="Finance", name="b")
    target = library(downloads) / "Finance" / "b.txt"
    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 1
        op = store.operations()[-1]
        [hit] = search(store, "b")
    assert (op.status, op.dst_path, op.finder_tag) == (OperationStatus.DONE, target, "Finance")
    row = row_for(cfg, "a.txt")
    assert (row.status, row.category, row.current_path) == (FileStatus.ORGANIZED, "Finance", target)
    assert (hit.path, hit.category) == (str(target), "Finance")
    assert corrections(cfg) == [("category", "Other", "Finance"), ("name", "a.txt", "b.txt")]
    assert read_tags(target) == ["Finance"]
    assert run_finished(cfg, op.run_id) == (1, 0)
    # And it is undone like any finished fix.
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    assert read_tags(source) == ["Other"]
    assert row_for(cfg, "a.txt").category == "Other"


def test_recovery_finishes_a_fix_cut_off_while_writing_the_index(
    downloads: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other"))})
    source = library(downloads) / "Other" / "a.txt"
    # The tags are already swapped; the transaction writing the index rolls back.
    where = "file_librarian.fix.Store.add_correction"
    crash_fix(cfg, source, monkeypatch, where, raise_crash, category="Finance")
    target = library(downloads) / "Finance" / "a.txt"
    assert read_tags(target) == ["Finance"]
    assert row_for(cfg, "a.txt").current_path == source
    with Store.open(cfg.database) as store:
        assert recover(store) == 1  # without the configuration, tags are left as they are
        op = store.operations()[-1]
    assert (op.status, op.finder_tag) == (OperationStatus.DONE, "Finance")
    assert row_for(cfg, "a.txt").current_path == target
    assert corrections(cfg) == [("category", "Other", "Finance")]
    assert read_tags(target) == ["Finance"]


def test_recovery_does_not_mistake_a_case_only_rename_for_done(
    downloads: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not case_insensitive(downloads):
        pytest.skip("the temporary folder's volume is case-sensitive; there is no clash")
    organize(downloads, cfg, {"bill.txt": (b"bill", answer("Other"))})
    source = library(downloads) / "Other" / "bill.txt"
    where = "file_librarian.fix.move_no_replace"
    crash_fix(cfg, source, monkeypatch, where, raise_crash, name="Bill")
    # "Bill.txt" opens "bill.txt" here, but the rename never happened.
    with Store.open(cfg.database) as store:
        assert recover(store, cfg) == 1
        assert store.operations()[-1].status is OperationStatus.FAILED
    assert row_for(cfg, "bill.txt").current_path == source
    assert names(source.parent) == ["bill.txt"]


def test_cli_fix_recovers_an_interrupted_fix_first(
    tmp_path: Path, downloads: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    organize(downloads, cfg, {"a.txt": (b"a", answer("Other")), "b.txt": (b"b", answer("Other"))})
    other = library(downloads) / "Other"
    where = "file_librarian.fix.move_no_replace"
    crash_fix(cfg, other / "a.txt", monkeypatch, where, move_then_crash, category="Finance")
    config_file = tmp_path / "c.yaml"
    config_file.write_text(
        f"inputs: [{downloads}]\nprovider: {{name: fake, model: x}}\n", encoding="utf-8"
    )
    args = ["fix", str(other / "b.txt"), "--category", "Finance", "-c", str(config_file)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.stderr
    assert row_for(cfg, "a.txt").category == "Finance"
    assert read_tags(library(downloads) / "Finance" / "a.txt") == ["Finance"]
