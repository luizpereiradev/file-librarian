"""A copy taking over a ``missing`` row is never stuck for good (second audit, L4).

The filed file was deleted by hand (reconcile marks its row ``missing``) and the same
content is downloaded again while the provider fails the way a server can: the copy
gets the backoff every other file gets, comes back once it is due, and ``flib retry``
can let it go. Every provider is an offline fake.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import cli, pipeline
from file_librarian.config import Config, load_config
from file_librarian.db.store import Store
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.providers.base import ProviderError
from file_librarian.providers.fake import FakeProvider
from file_librarian.reconcile import reconcile
from tests._helpers import answer, put, rows, write_config

runner = CliRunner()
OLD = 1_700_000_000.0


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    from file_librarian import classifier

    defaults = classifier.classify_all.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)


class Flaky(FakeProvider):
    """Answers until ``broken``; then every call fails the way a server can (HTTP 500)."""

    def __init__(self) -> None:
        super().__init__(default=answer("Finance", confidence=0.99))
        self.broken = False
        self.made = 0

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        self.made += 1
        if self.broken:
            raise ProviderError("temporary API error: InternalServerError", retryable=True)
        return super().classify(context, rules)


def _missing_with_a_copy(
    tmp_path: Path, downloads: Path, duplicates: str = "move"
) -> tuple[Path, Config, Flaky]:
    path = write_config(tmp_path, downloads, extra=f"duplicates: {duplicates}\n")
    cfg = load_config(path)
    provider = Flaky()
    put(downloads, "report.txt", b"quarterly numbers", mtime=OLD)
    pipeline.run(cfg, provider, simulate=False)
    ((filed,),) = rows(cfg, "SELECT current_path FROM files")
    Path(filed).unlink()  # deleted by hand
    with Store.open(cfg.database) as store:
        reconcile(cfg, store)
        store.conn.execute("DELETE FROM classification_cache")  # a week later: expired
    put(downloads, "report.txt", b"quarterly numbers", mtime=OLD)  # downloaded again
    provider.broken = True
    for _ in range(cfg.limits.max_attempts):
        pipeline.run(cfg, provider, simulate=False)
    return path, cfg, provider


def test_the_copy_waits_then_comes_back(tmp_path: Path, downloads: Path) -> None:
    _, cfg, provider = _missing_with_a_copy(tmp_path, downloads)
    ((status, attempts, after),) = rows(cfg, "SELECT status, attempts, retry_after FROM files")
    assert (status, attempts) == ("missing", 3)
    assert after is not None  # it waits, like any file out of attempts on such an error
    provider.broken = False
    made = provider.made
    pipeline.run(cfg, provider, simulate=False)
    assert provider.made == made  # waiting: not asked
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE files SET retry_after = '2000-01-01T00:00:00+00:00'")
    pipeline.run(cfg, provider, simulate=False)
    assert provider.made == made + 1  # due: asked again, and filed
    ((status,),) = rows(cfg, "SELECT status FROM files")
    assert status == "organized"
    assert not (downloads / "report.txt").exists()


def test_flib_retry_lets_the_copy_go(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, cfg, provider = _missing_with_a_copy(tmp_path, downloads)
    with Store.open(cfg.database) as store:
        assert [r.status.value for r in store.left_alone(cfg.limits.max_attempts)] == ["missing"]
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)
    out = runner.invoke(cli.app, ["retry", "-c", str(path), "--yes"]).stdout
    assert "report.txt" in out
    provider.broken = False
    made = provider.made
    pipeline.run(cfg, provider, simulate=False)
    assert provider.made == made + 1
    ((status,),) = rows(cfg, "SELECT status FROM files")
    assert status == "organized"


def test_flib_retry_leaves_out_a_missing_row_with_no_copy(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _, _ = _missing_with_a_copy(tmp_path, downloads)
    (downloads / "report.txt").unlink()
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)
    out = runner.invoke(cli.app, ["retry", "-c", str(path), "--yes"]).stdout
    assert "report.txt" not in out


def test_with_duplicates_leave_the_copy_takes_over_too(tmp_path: Path, downloads: Path) -> None:
    """``duplicates: leave`` leaves copies of a filed file alone; a ``missing`` row's
    content is filed nowhere, so its copy duplicates nothing and takes the row over."""
    _, cfg, provider = _missing_with_a_copy(tmp_path, downloads, duplicates="leave")
    ((status, attempts, after),) = rows(cfg, "SELECT status, attempts, retry_after FROM files")
    assert (status, attempts) == ("missing", 3) and after is not None
    provider.broken = False
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE files SET retry_after = '2000-01-01T00:00:00+00:00'")
    pipeline.run(cfg, provider, simulate=False)
    ((status,),) = rows(cfg, "SELECT status FROM files")
    assert status == "organized"
