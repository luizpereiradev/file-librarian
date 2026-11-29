"""A file flib could not read goes to review, never filed unchecked (audit 2, M6).

Its secret scan never ran (reading took longer than the time allowed, or its reader
failed), so "files with secrets in their content are never moved" could not hold if
it were filed: it waits in the review folder with a plain reason. A file read only in
part (a secret past the scan window) is filed as before; the docs say what the scan
covers. Synthetic data; offline fake provider; temporary folders.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path
from typing import Any

import pytest

from file_librarian import pipeline
from file_librarian.config import Config
from file_librarian.context import SCAN_WINDOW, build_context_safely
from file_librarian.extractors import base
from file_librarian.models import FileStatus, ReviewReason, explain_review
from file_librarian.providers.fake import FakeProvider
from tests._helpers import answer, candidate, fake_config, put, row_for, rows

SECRET_LINE = "senha do banco: Hunter2!x9"  # noqa: S105 - synthetic


def _docx(path: Path, text: str) -> Path:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", xml)
    return path


def _cfg(tmp_path: Path, downloads: Path, **extra: Any) -> Config:
    return fake_config(
        downloads,
        output_root=str(tmp_path / "Library"),
        categories=[{"name": "Work"}, {"name": "Other"}],
        **extra,
    )


def _run(cfg: Config, name: str) -> None:
    pipeline.run(cfg, FakeProvider({name: answer("Work", confidence=0.95)}), simulate=False)


def test_a_docx_with_a_password_is_sensitive(tmp_path: Path, downloads: Path) -> None:
    path = _docx(downloads / "notes.docx", SECRET_LINE)
    assert build_context_safely(candidate(path), _cfg(tmp_path, downloads)).sensitive


def test_a_read_that_times_out_goes_to_review(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _docx(downloads / "notes.docx", SECRET_LINE)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    monkeypatch.setattr(base, "READ_SECONDS", -1.0)  # the time already spent
    cfg = _cfg(tmp_path, downloads)
    ctx = build_context_safely(candidate(path), cfg)
    assert not ctx.sensitive and ctx.text is None  # not sent
    _run(cfg, "notes.docx")
    row = row_for(cfg, "notes.docx")
    assert row.status is FileStatus.REVIEW  # not filed in Work
    ((reason,),) = rows(cfg, "SELECT review_reason FROM files")
    assert reason == ReviewReason.UNREAD.value
    assert row.current_path.parent.name == cfg.review_folder
    assert "could not check it for secrets" in explain_review(ReviewReason.UNREAD, None, None)


def test_a_damaged_file_of_a_type_flib_reads_goes_to_review(
    tmp_path: Path, downloads: Path
) -> None:
    put(downloads, "contract.docx", b"PK\x03\x04\x00\x00 damaged")
    cfg = _cfg(tmp_path, downloads)
    _run(cfg, "contract.docx")
    assert row_for(cfg, "contract.docx").status is FileStatus.REVIEW


def test_with_detect_secrets_off_nothing_changes(tmp_path: Path, downloads: Path) -> None:
    put(downloads, "contract.docx", b"PK\x03\x04\x00\x00 damaged")
    cfg = _cfg(tmp_path, downloads, sensitive={"detect_secrets": False})
    _run(cfg, "contract.docx")
    assert row_for(cfg, "contract.docx").status is FileStatus.ORGANIZED


def test_a_secret_past_the_scan_window_is_filed_as_documented(
    tmp_path: Path, downloads: Path
) -> None:
    """Read in part: filed as before. The docs name the window (SCAN_WINDOW characters)."""
    body = ("lorem ipsum dolor sit amet\n" * (SCAN_WINDOW // 27 + 10)) + SECRET_LINE + "\n"
    path = put(downloads, "notes.txt", body.encode())
    cfg = _cfg(tmp_path, downloads)
    assert not build_context_safely(candidate(path), cfg).sensitive
    _run(cfg, "notes.txt")
    assert row_for(cfg, "notes.txt").status is FileStatus.ORGANIZED
    assert SCAN_WINDOW == 256_000  # the number the docs give


def test_a_file_its_reader_fails_on_is_still_scanned_as_raw_text(
    tmp_path: Path, downloads: Path
) -> None:
    """Not what its extension says, but text: the secret scan reads it raw (never sent)."""
    path = put(downloads, "statement.pdf", f"notes\n{SECRET_LINE}\n".encode())
    cfg = _cfg(tmp_path, downloads)
    ctx = build_context_safely(candidate(path), cfg)
    assert ctx.sensitive
    plain = put(downloads, "plain.pdf", b"just some words, no secret")
    ctx = build_context_safely(candidate(plain), cfg)
    assert not ctx.sensitive and not ctx.metadata.unscanned and ctx.text is None
