"""The Review page's thumbnails drawn by macOS's own Quick Look, for real (#155). Opt-in.

Every other test uses the fake qlmanage (tests/fake_qlmanage.py). This one runs the real
``/usr/bin/qlmanage`` on generated files in review (a PNG, a PNG named ``.jpg`` and a
one-page PDF) and checks what the server would serve: a PNG it wrote itself, at most 256
pixels a side, with no metadata; and that an SVG named ``.png`` is never handed to it.
Run it with ``FLIB_TEST_QUICKLOOK=1 uv run pytest -m quicklook -n 0``.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from file_librarian import pipeline
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.evals.documents import make_pdf, make_png
from file_librarian.providers.fake import FakeProvider
from file_librarian.ui import thumbnails
from tests._helpers import answer, make_old

pytestmark = [
    pytest.mark.integration,
    pytest.mark.quicklook,
    pytest.mark.skipif(
        os.environ.get("FLIB_TEST_QUICKLOOK") != "1" or not Path("/usr/bin/qlmanage").exists(),
        reason="real Quick Look thumbnails are opt-in: FLIB_TEST_QUICKLOOK=1 on macOS",
    ),
]


def test_quick_look_draws_what_the_server_serves(
    monkeypatch: pytest.MonkeyPatch, downloads: Path, cfg: Config, tmp_path: Path
) -> None:
    monkeypatch.setattr(thumbnails, "QLMANAGE", "/usr/bin/qlmanage")
    monkeypatch.setattr(thumbnails, "WAIT", 30.0)
    monkeypatch.setattr(thumbnails, "TIMEOUT", 30.0)
    make_png(downloads / "board.png", 800, 600, 120)
    make_png(downloads / "photo.jpg", 300, 500, 60)  # a PNG named .jpg
    make_pdf(downloads / "notes.pdf", "Meeting notes\nAgenda and decisions")
    (downloads / "drawing.png").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    names = ("board.png", "photo.jpg", "notes.pdf", "drawing.png")
    for name in names:
        make_old(downloads / name)
    answers = {n: answer("Images", confidence=0.3, description="a picture") for n in names}
    pipeline.run(cfg, FakeProvider(answers, default=answer()), simulate=False)
    with Store.open_read_only(cfg.database) as store:
        rows = {r.original_name: r for r in store.all_files()}
    pictures = thumbnails.Thumbnails(tmp_path / "cache")
    try:
        for name in ("board.png", "photo.jpg", "notes.pdf"):
            row = rows[name]
            data = pictures.get(row, row.current_path)
            assert data is not None, name
            assert data.startswith(thumbnails.PNG_SIGNATURE)
            width, height = struct.unpack(">II", data[16:24])
            assert max(width, height) <= thumbnails.SIZE and min(width, height) >= 1, name
            assert b"eXIf" not in data and b"tEXt" not in data and b"iCCP" not in data
        hostile = rows["drawing.png"]
        assert pictures.get(hostile, hostile.current_path) is None
        assert (tmp_path / "cache" / f"{thumbnails.key(hostile)}.failed").exists()
    finally:
        pictures.close()
    assert not list((tmp_path / "cache").glob(".work-*"))
