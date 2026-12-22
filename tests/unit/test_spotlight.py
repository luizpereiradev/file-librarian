"""The Spotlight comment: what is written, and that a comment flib did not write is kept."""

from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from file_librarian.context import withheld_by_names
from file_librarian.extractors.origin import read_xattr
from file_librarian.spotlight import (
    FINDER_COMMENT,
    MAX_CHARS,
    comment_filed,
    comment_text,
    due,
    follow,
    has_comment,
    may_comment,
    read_comment,
    uncomment_restored,
)
from tests._helpers import fake_config, write_xattr

REAL = {"name": "anthropic", "model": "claude-haiku-5-5"}


def made(folder: Path, name: str, comment: str | None = None) -> Path:
    path = folder / name
    path.write_bytes(b"synthetic")
    if comment is not None:
        write_xattr(path, FINDER_COMMENT, plistlib.dumps(comment, fmt=plistlib.FMT_BINARY))
    return path


def test_the_text_is_the_description_on_one_line() -> None:
    assert comment_text("Lease renewal\nfor  the flat.\t") == "Lease renewal for the flat."
    assert comment_text("Invoice\x1b[31m from\u202e Acme") == "Invoice[31m from Acme"
    assert comment_text("Resumo da fatura de março") == "Resumo da fatura de março"


@pytest.mark.parametrize("description", [None, "", "  \n ", "No description.", "\x00\u200b"])
def test_nothing_to_write_without_a_description(description: str | None) -> None:
    assert comment_text(description) is None


def test_a_long_description_is_capped() -> None:
    text = comment_text("word " * 400)
    assert text is not None and len(text) == MAX_CHARS and text.endswith("…")
    assert comment_text("a" * MAX_CHARS) == "a" * MAX_CHARS


def test_writes_a_binary_plist_string_where_there_is_no_comment(tmp_path: Path) -> None:
    path = made(tmp_path, "untitled.docx")
    assert comment_filed(path, "Lease renewal for the flat.") == (
        "Lease renewal for the flat.",
        None,
    )
    raw = read_xattr(path, FINDER_COMMENT)
    assert raw is not None and raw.startswith(b"bplist00")
    assert plistlib.loads(raw) == "Lease renewal for the flat."
    assert comment_filed(path, None) == (None, None)


def test_folders_get_a_comment_too(tmp_path: Path) -> None:
    folder = tmp_path / "Tool.app"
    folder.mkdir()
    assert comment_filed(folder, "An installer.") == ("An installer.", None)
    assert read_comment(folder) == "An installer."


def test_the_users_comment_is_never_overwritten(tmp_path: Path) -> None:
    real = fake_config(provider=REAL)
    path = made(tmp_path, "a.pdf", "my own note")
    assert comment_filed(path, "Lease renewal.") == (None, None)
    assert read_comment(path) == "my own note"
    # Nor changed or removed later: it is not what flib wrote.
    assert follow(path, "Lease renewal.", "Other.", config=real, withheld=False) is None
    assert uncomment_restored(path, ("Lease renewal.",)) is None
    assert read_comment(path) == "my own note"


def test_an_empty_comment_counts_as_none(tmp_path: Path) -> None:
    path = made(tmp_path, "a.pdf", "")
    assert read_comment(path) is None
    assert comment_filed(path, "Lease renewal.") == ("Lease renewal.", None)


def test_undo_removes_only_flibs_comment(tmp_path: Path) -> None:
    path = made(tmp_path, "a.pdf")
    comment_filed(path, "Lease renewal.")
    assert uncomment_restored(path, ("Other.", None)) is None
    assert read_comment(path) == "Lease renewal."
    assert uncomment_restored(path, ("Other.", "Lease renewal.")) is None
    assert read_xattr(path, FINDER_COMMENT) is None  # no empty attribute left behind
    assert uncomment_restored(path, ("Lease renewal.",)) is None  # already gone: fine


def test_a_new_description_replaces_only_flibs_comment(tmp_path: Path) -> None:
    real = fake_config(provider=REAL)
    path = made(tmp_path, "a.pdf")
    comment_filed(path, "Old text.")
    assert follow(path, "Old text.", "New text.", config=real, withheld=False) is None
    assert read_comment(path) == "New text."
    assert (
        follow(path, "Old text.", "Newer.", config=real, withheld=False) is None
    )  # no longer the old one
    assert read_comment(path) == "New text."
    assert (
        follow(path, "New text.", None, config=real, withheld=False) is None
    )  # no description now: removed
    assert read_comment(path) is None
    assert (
        follow(path, None, "Anything.", config=real, withheld=False) is None
    )  # flib wrote none: none is made
    assert read_comment(path) is None


def test_an_unreadable_comment_is_left_alone_with_a_warning(tmp_path: Path) -> None:
    real = fake_config(provider=REAL)
    garbage = made(tmp_path, "a.pdf")
    write_xattr(garbage, FINDER_COMMENT, b"\x00not a plist")
    wrong = made(tmp_path, "b.pdf")
    write_xattr(wrong, FINDER_COMMENT, plistlib.dumps(["a"], fmt=plistlib.FMT_BINARY))
    for path in (garbage, wrong):
        before = read_xattr(path, FINDER_COMMENT)
        with pytest.raises(ValueError, match=r"^un\w+ Spotlight comment$"):  # no path in it
            read_comment(path)
        assert has_comment(path)[0] is True
        written, warning = comment_filed(path, "Text.")
        assert written is None and warning is not None
        assert warning.startswith("Spotlight comment not set:")
        assert uncomment_restored(path, ("Text.",)) is not None
        assert follow(path, "Text.", "Other.", config=real, withheld=False) is not None
        assert read_xattr(path, FINDER_COMMENT) == before


def test_a_missing_file_gives_warnings_never_errors(tmp_path: Path) -> None:
    real = fake_config(provider=REAL)
    gone = tmp_path / "gone.pdf"
    written, warning = comment_filed(gone, "Text.")
    assert written is None and warning is not None and "No such file" in warning
    removed = uncomment_restored(gone, ("Text.",))
    assert removed is not None and removed.startswith("Spotlight comment not removed:")
    updated = follow(gone, "Text.", "Other.", config=real, withheld=False)
    assert updated is not None and updated.startswith("Spotlight comment not updated:")


def test_the_option_is_on_by_default_and_can_be_turned_off() -> None:
    assert fake_config().spotlight.comment is True
    assert fake_config(spotlight={"comment": False}).spotlight.comment is False


def test_may_comment_needs_the_option_a_real_ai_and_nothing_withheld() -> None:
    real = fake_config(provider=REAL)
    assert may_comment(real, withheld=False) is True
    assert may_comment(real, withheld=True) is False
    assert may_comment(fake_config(), withheld=False) is False  # demo mode
    off = fake_config(provider=REAL, spotlight={"comment": False})
    assert may_comment(off, withheld=False) is False
    assert may_comment(None, withheld=False) is False


def test_follow_updates_or_removes_only_flibs_comment(tmp_path: Path) -> None:
    real = fake_config(provider=REAL)
    off = fake_config(provider=REAL, spotlight={"comment": False})
    path = made(tmp_path, "a.pdf")
    comment_filed(path, "Old.")
    assert follow(path, "Old.", "New.", config=real, withheld=False) is None
    assert read_comment(path) == "New."
    # Off, an unchanged description stays; a changed one takes flib's stale text away.
    assert follow(path, "New.", "New.", config=off, withheld=False) is None
    assert read_comment(path) == "New."
    assert follow(path, "New.", "Newer.", config=off, withheld=False) is None
    assert read_comment(path) is None
    # Withheld now: flib's comment goes even when the description did not change.
    comment_filed(path, "Same.")
    assert follow(path, "Same.", "Same.", config=real, withheld=True) is None
    assert read_comment(path) is None
    mine = made(tmp_path, "b.pdf", "my own note")
    assert follow(mine, "Old.", "New.", config=off, withheld=True) is None
    assert read_comment(mine) == "my own note"


def test_follow_knows_an_earlier_text_of_flibs_and_due_says_what_it_would_do(
    tmp_path: Path,
) -> None:
    real = fake_config(provider=REAL)
    off = fake_config(provider=REAL, spotlight={"comment": False})
    path = made(tmp_path, "a.pdf", "Old.")
    ours = {"Old.", "New."}
    assert not due(path, "New.", "Newer.", config=real, withheld=False)  # not known as flib's
    assert due(path, "New.", "Newer.", ours=ours, config=real, withheld=False)
    assert follow(path, "New.", "Newer.", ours=ours, config=real, withheld=False) is None
    assert read_comment(path) == "Newer."
    assert not due(path, "Newer.", "Newer.", ours=ours, config=real, withheld=False)
    assert not due(path, "Newer.", "Newer.", ours=ours, config=off, withheld=False)
    assert due(path, "Newer.", "Newer.", ours=ours, config=real, withheld=True)
    mine = made(tmp_path, "b.pdf", "my own note")
    assert not due(mine, "New.", "Newer.", ours=ours, config=real, withheld=True)
    none = made(tmp_path, "c.pdf")
    assert due(none, "New.", "New.", config=real, withheld=False)
    assert not due(none, "New.", None, config=real, withheld=False)
    assert not due(none, "New.", "New.", config=off, withheld=False)


def test_withheld_by_names_looks_at_names_and_inside_folder_units(tmp_path: Path) -> None:
    cfg = fake_config(provider=REAL, never_send=["*.key"])
    plain = made(tmp_path, "a.pdf")
    assert withheld_by_names(plain, ("a.pdf",), cfg, is_unit=False) is False
    assert withheld_by_names(plain, ("a.pdf", "server.key"), cfg, is_unit=False) is True
    assert withheld_by_names(plain, ("id_rsa",), cfg, is_unit=False) is True
    folder = tmp_path / "project"
    (folder / "sub").mkdir(parents=True)
    (folder / "readme.txt").write_bytes(b"r")
    assert withheld_by_names(folder, ("project",), cfg, is_unit=True) is False
    (folder / "sub" / "server.key").write_bytes(b"k")
    assert withheld_by_names(folder, ("project",), cfg, is_unit=True) is True
