"""Work that must not grow faster than the files it handles (the 2026-11 scale study).

Each test counts the operation that grew (directory listings, transactions, lines
printed, imports), never wall time: a count is the same on a loaded machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from file_librarian import planner
from file_librarian.config import is_within
from file_librarian.models import Decision, FileContext, FileStatus
from file_librarian.naming import MAX_COUNTER
from file_librarian.planner import plan
from file_librarian.scanner import Candidate, Duplicate, SkipReason, scan
from tests._helpers import answer, fake_config, put


def _context(path: Path, n: int) -> FileContext:
    return FileContext(path=path, sha256=f"{n:064x}", size_bytes=1, extension=path.suffix)


@pytest.fixture
def listings(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """How many times the planner listed each folder, counted at its own two listing
    functions (names taken in a folder, sub-folders of a folder): a stdlib call can be
    built on another one (``Path.iterdir`` on ``os.scandir`` from Python 3.15), so
    counting those would count one listing twice."""
    seen: Counter[str] = Counter()
    real_names = planner._Names._on_disk
    real_folders = planner._real_folders

    def names(folder: Path) -> set[str]:
        seen[str(folder)] += 1
        return real_names(folder)

    def folders(parent: Path) -> list[str]:
        seen[str(parent)] += 1
        return real_folders(parent)

    monkeypatch.setattr(planner._Names, "_on_disk", staticmethod(names))
    monkeypatch.setattr(planner, "_real_folders", folders)
    return seen


def test_planning_lists_each_destination_folder_once(
    tmp_path: Path, listings: Counter[str]
) -> None:
    """Planning many files into a big folder lists it once, not once per file: listing
    it per file made a backlog against a large library quadratic (minutes at 50k)."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    cfg = fake_config(downloads, categories=[{"name": "Finance"}, {"name": "Other"}])
    finance = cfg.output_root / "Finance"
    finance.mkdir(parents=True)
    for n in range(300):
        (finance / f"old-{n}.pdf").write_bytes(b"x")
    (finance / "bill.pdf").write_bytes(b"x")
    files = 120
    decisions = [
        Decision(_context(downloads / f"in{n}" / "bill.pdf", n), answer("Finance"))
        for n in range(files)
    ]
    # And some to review, and duplicates of the first few: their folders too.
    decisions += [
        Decision(
            _context(downloads / f"r{n}" / "doubt.pdf", 1000 + n), answer("Finance", confidence=0.1)
        )
        for n in range(40)
    ]
    duplicates = [
        Duplicate(
            Candidate(downloads / f"d{n}" / "bill.pdf", f"{n:064x}", 1, 0.0, False, inode=n + 5000),
            downloads / f"in{n}" / "bill.pdf",
            in_library=False,
        )
        for n in range(30)
    ]
    listings.clear()
    planned = plan(decisions, cfg, duplicates=duplicates)

    moved = [i for i in planned.items if i.destination is not None]
    assert len(moved) == files + 40 + 30
    # Every name is still unique per folder, against the disk and the plan.
    names = [i.destination for i in moved]
    assert len(set(names)) == len(names)
    assert all(i.destination.name != "bill.pdf" for i in planned.items[:files] if i.destination)
    assert planned.items[0].destination == finance / "bill-2.pdf"
    assert planned.items[files - 1].destination == finance / f"bill-{files + 1}.pdf"
    review = cfg.output_root / cfg.review_folder
    dups = cfg.output_root / cfg.duplicates_folder
    assert {i.status for i in planned.items[files : files + 40]} == {FileStatus.REVIEW}
    assert {i.status for i in planned.items[files + 40 :]} == {FileStatus.DUPLICATE}
    for folder in (finance, review, dups):
        assert listings[str(folder)] <= 1, (folder, listings[str(folder)])
    assert sum(listings.values()) <= 5, listings


@pytest.mark.parametrize("layout", ["{year}", "{issuer}", "{issuer}/{year}"])
def test_planning_with_a_layout_lists_each_folder_once(
    tmp_path: Path, listings: Counter[str], layout: str
) -> None:
    """The layout's folders, and the category folder they are made in, are listed once
    per plan too, however many files go there."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    cfg = fake_config(
        downloads, categories=[{"name": "Finance", "layout": layout}, {"name": "Other"}]
    )
    finance = cfg.output_root / "Finance"
    (finance / "2025").mkdir(parents=True)
    (finance / "Power Co").mkdir()
    for n in range(200):
        (finance / f"loose-{n}.pdf").write_bytes(b"x")
    files = 120
    decisions = [
        Decision(
            _context(downloads / f"in{n}" / f"bill{n}.pdf", n),
            answer("Finance", issuer=["Power Co", "Water Ltd", "Gas SA"][n % 3]),
        )
        for n in range(files)
    ]
    listings.clear()
    planned = plan(decisions, cfg)
    assert {i.status for i in planned.items} == {FileStatus.ORGANIZED}
    destinations = [i.destination for i in planned.items]
    assert len(set(destinations)) == files
    assert all(
        d is not None and d.is_relative_to(finance) and d.parent != finance for d in destinations
    )
    # Once for its sub-folders (the layout), once for the names taken in it: never
    # once per file (240 times for the category folder before).
    assert max(listings.values()) <= 2, listings
    assert sum(listings.values()) <= 12, listings


# --- the thousandth file of one name ----------------------------------------------------


def _full_folder(tmp_path: Path, name: str = "photo.png") -> tuple[Any, Path]:
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    cfg = fake_config(downloads, categories=[{"name": "Images"}])
    images = cfg.output_root / "Images"
    images.mkdir(parents=True)
    stem, ext = Path(name).stem, Path(name).suffix
    (images / name).write_bytes(b"x")
    for n in range(2, MAX_COUNTER + 1):
        (images / f"{stem}-{n}{ext}").write_bytes(b"x")
    return cfg, images


HASH = f"{0xABCDEF12:08x}" + "0" * 56


def test_the_thousandth_file_of_one_name_is_filed_under_its_hash(tmp_path: Path) -> None:
    """``photo.png`` to ``photo-999.png`` are taken: the next one is named after the
    start of its content's hash, never failed nor written over."""
    cfg, images = _full_folder(tmp_path)
    downloads = tmp_path / "Downloads"
    one = FileContext(path=downloads / "photo.png", sha256=HASH, size_bytes=1, extension=".png")
    two = FileContext(
        path=downloads / "x" / "photo.png", sha256=HASH, size_bytes=1, extension=".png"
    )
    planned = plan([Decision(one, answer("Images")), Decision(two, answer("Images"))], cfg)
    assert [i.status for i in planned.items] == [FileStatus.ORGANIZED] * 2
    assert [i.destination for i in planned.items] == [
        images / "photo-abcdef12.png",
        images / "photo-abcdef12-2.png",
    ]


def test_no_free_name_says_what_happened_and_what_to_do(tmp_path: Path) -> None:
    cfg, images = _full_folder(tmp_path)
    (images / "photo-abcdef12.png").write_bytes(b"x")
    for n in range(2, MAX_COUNTER + 1):
        (images / f"photo-abcdef12-{n}.png").write_bytes(b"x")
    path = tmp_path / "Downloads" / "photo.png"
    ctx = FileContext(path=path, sha256=HASH, size_bytes=1, extension=".png")
    (item,) = plan([Decision(ctx, answer("Images"))], cfg).items
    assert item.status is FileStatus.FAILED and item.destination is None
    assert "no free name for photo.png" in item.reason
    assert "rename or move some of the 999 or more files of that name" in item.reason
    assert "then run flib again" in item.reason


# --- start-up ---------------------------------------------------------------------------

HEAVY = (
    "pypdf",
    "file_librarian.ui.server",
    "file_librarian.embeddings",
    "file_librarian.pipeline",
    "file_librarian.onboarding",
    "file_librarian.reprocess",
    "file_librarian.search",
    "file_librarian.context",
    "file_librarian.classifier",
    "file_librarian.mcp_server",
    "mcp",
)
"""Imported only by the commands that use them: `flib --version` and a run with
nothing to do start a fresh process every time (the daily agent, the watcher)."""

PROBE = """
import json, sys
sys.argv = ["flib", "--version"]
from file_librarian._entry import main
try:
    main()
except SystemExit:
    pass
print(json.dumps(sorted(m for m in sys.modules if m in HEAVY or m.startswith("pypdf."))))
"""


def test_flib_version_imports_none_of_the_heavy_modules() -> None:
    code = f"HEAVY = {HEAVY!r}\n" + PROBE
    done = subprocess.run(  # noqa: S603 - this interpreter, fixed code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    version, imported = done.stdout.splitlines()
    assert version.startswith("flib ")
    assert json.loads(imported) == []


def test_a_lazy_module_imports_on_first_use_and_forwards_writes() -> None:
    code = """
import sys
from file_librarian._lazy import lazy
m = lazy("file_librarian.naming")
assert "file_librarian.naming" not in sys.modules, "imported too early"
assert m.MAX_COUNTER == 999 and "file_librarian.naming" in sys.modules
m.SOMETHING = 1
assert sys.modules["file_librarian.naming"].SOMETHING == 1
del m.SOMETHING
assert not hasattr(sys.modules["file_librarian.naming"], "SOMETHING")
print(repr(m))
"""
    done = subprocess.run(  # noqa: S603 - this interpreter, fixed code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "<lazy module 'file_librarian.naming'>"


# --- the library among the inputs' entries ------------------------------------------------


REALPATH = os.path.realpath


def _managed(found: Any) -> set[str]:
    return {p.name for p, why in found.skipped if why is SkipReason.MANAGED}


@pytest.mark.parametrize(
    "spelling", ["Organized", "organized", "ORGANIZED", "Organizéd", "missing"]
)
def test_the_library_is_found_among_the_entries_as_is_within_finds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spelling: str
) -> None:
    """The scan names the library among an input's entries without resolving every
    entry's path (0.5 ms each, 10,000 in a backlog): the same answer as ``is_within``
    for each, in any spelling of it, through a link to the input, or none at all."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "Organizéd").mkdir() if spelling == "Organizéd" else None
    if spelling not in ("missing", "Organizéd"):
        (downloads / "Organized").mkdir()
    for n in range(100):
        put(downloads, f"f{n}.txt", f"{n}".encode())
    (tmp_path / "link").symlink_to(downloads)
    for root in (downloads, tmp_path / "link"):  # the library named through a link too
        output = root / ("Organized" if spelling == "missing" else spelling)
        cfg = fake_config(downloads, output_root=str(output))
        expected = {p.name for p in downloads.iterdir() if is_within(p, cfg.output_root)}
        calls: Counter[str] = Counter()

        def counted(path: Any, *args: Any, calls: Counter[str] = calls, **kwargs: Any) -> str:
            calls["realpath"] += 1
            return str(REALPATH(path, *args, **kwargs))

        with monkeypatch.context() as patch:
            patch.setattr(os.path, "realpath", counted)
            found = scan(cfg, lambda _sha: None)
        assert _managed(found) == expected, (spelling, root)
        assert calls["realpath"] < 20, calls  # not one per entry
    if spelling != "missing":
        assert expected  # the library is there, and was found
