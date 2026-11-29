"""Every run reuses the digests the last scan kept, and still never moves a file under a
stale one (the 2026-11 scale study: a daily run re-hashed the whole backlog, and a large
file left in Downloads cost seconds every day).

The cache is the watcher's (``scanner.HashCache``, in ``meta`` as ``watch.hashes``):
keyed by device, inode, size, mtime, ctime and birth time, so any write, even one that
puts the mtime back, gives a new key. Before a move the executor hashes a file up to
``RECHECK_HASH_MAX_BYTES`` again; a larger one going ahead on a cached digest is read
again by the scan.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from file_librarian import hashing, pipeline
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.models import FileStatus, RunTrigger
from file_librarian.providers.fake import FakeProvider
from file_librarian.scanner import HashCache
from file_librarian.scheduler import watch
from file_librarian.undo import undo_run
from tests._helpers import answer, fake_config, put, rows

pytestmark = pytest.mark.integration


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Files the scan read to hash them, by name."""
    seen: Counter[str] = Counter()
    real = hashing.file_sha256

    def counted(path: Path, *, limit: int | None = None) -> str:
        seen[path.name] += 1
        return real(path, limit=limit)

    monkeypatch.setattr("file_librarian.scanner.file_sha256", counted)
    return seen


def run(cfg: Config, provider: FakeProvider | None = None) -> pipeline.Outcome:
    provider = provider or FakeProvider(default=answer("Finance"))
    return pipeline.run(cfg, provider, simulate=False, trigger=RunTrigger.SCHEDULE)


def stored(cfg: Config) -> dict[str, str]:
    with Store.open(cfg.database) as store:
        value: dict[str, str] = json.loads(store.meta(watch.HASHES_KEY) or "{}")
    return value


def test_a_file_left_in_downloads_is_not_read_again_by_each_run(
    downloads: Path, reads: Counter[str]
) -> None:
    cfg = fake_config(downloads)
    put(downloads, "kept.pdf", b"a file undo put back" * 1000)
    run(cfg)
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)  # back in Downloads: later runs leave it there
    reads.clear()
    run(cfg)  # moved back, so a new ctime: read once
    run(cfg)
    run(cfg)
    assert reads["kept.pdf"] <= 1
    assert "kept.pdf" not in json.dumps(stored(cfg))  # device, inode, times: no names


def test_a_capped_run_does_not_read_the_backlog_again(downloads: Path, reads: Counter[str]) -> None:
    cfg = fake_config(downloads, limits={"max_files_per_run": 2})
    for n in range(6):
        put(downloads, f"b{n}.pdf", f"backlog {n}".encode())
    run(cfg)
    assert sum(reads.values()) == 6
    reads.clear()
    second = run(cfg)
    assert len(second.report.items if second.report else []) == 2
    assert sum(reads.values()) == 0  # the four waiting were hashed by the first run
    run(cfg)
    assert sorted(p.name for p in downloads.glob("b*.pdf")) == []


def test_a_file_rewritten_with_its_mtime_put_back_is_read_again(
    downloads: Path, reads: Counter[str]
) -> None:
    cfg = fake_config(downloads)
    path = put(downloads, "report.txt", b"A" * 64)
    failing = FakeProvider()  # no answer: it fails and stays where it is
    run(cfg, failing)
    st = path.stat()
    with path.open("r+b") as fh:
        fh.write(b"B" * 64)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)
    reads.clear()
    run(cfg, FakeProvider({"report.txt": answer("Finance")}))
    assert reads["report.txt"] == 1  # the ctime moved: the stored digest is not used
    [row] = rows(cfg, "SELECT sha256 FROM files WHERE status = 'organized'")
    assert row["sha256"] == hashlib.sha256(b"B" * 64).hexdigest()


def test_a_stale_digest_in_the_cache_never_moves_the_file(downloads: Path) -> None:
    """Even a cache that is wrong (a digest under the file's very key) moves nothing
    under it: the executor hashes the file again right before the move, refuses it,
    and the digest is forgotten, so the next run files it under its real one."""
    cfg = fake_config(downloads)
    path = put(downloads, "bill.pdf", b"what the file holds now")
    stale = hashlib.sha256(b"what it held once").hexdigest()
    with Store.open(cfg.database) as store:
        store.set_meta(watch.HASHES_KEY, json.dumps({HashCache.key(path.stat()): stale}))
    first = run(cfg)
    assert first.report is not None
    [item] = first.report.items
    assert item.status is FileStatus.SKIPPED and item.note.startswith("changed since")
    assert path.exists() and stale not in stored(cfg).values()
    run(cfg)
    [row] = rows(cfg, "SELECT sha256, status FROM files WHERE status = 'organized'")
    assert row["sha256"] == hashlib.sha256(b"what the file holds now").hexdigest()


def test_a_large_file_going_ahead_on_a_cached_digest_is_read_again(
    downloads: Path, reads: Counter[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Too large for the executor's re-hash: read once more before it goes ahead, and
    filed under what it holds, not what the cache said."""
    monkeypatch.setattr("file_librarian.pipeline.RECHECK_HASH_MAX_BYTES", 1)
    cfg = fake_config(downloads)
    path = put(downloads, "big.bin", b"Z" * 64)
    with Store.open(cfg.database) as store:
        store.set_meta(watch.HASHES_KEY, json.dumps({HashCache.key(path.stat()): "0" * 64}))
    run(cfg, FakeProvider(default=answer("Other")))
    assert reads["big.bin"] == 1
    [row] = rows(cfg, "SELECT sha256 FROM files")
    assert row["sha256"] == hashlib.sha256(b"Z" * 64).hexdigest()


def test_a_large_file_left_in_place_is_not_read_again(
    downloads: Path, reads: Counter[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 2 GB file put back by undo once cost seconds every daily run: while it is
    unchanged and stays, its cached digest is enough (it is never moved on it)."""
    monkeypatch.setattr("file_librarian.pipeline.RECHECK_HASH_MAX_BYTES", 1)
    cfg = fake_config(downloads)
    put(downloads, "huge.dmg", b"D" * 4096)
    run(cfg, FakeProvider(default=answer("Other")))
    with Store.open(cfg.database) as store:
        undo_run(store, config=cfg)
    run(cfg)  # back in Downloads: read once under its new ctime
    reads.clear()
    run(cfg)
    run(cfg)
    assert reads["huge.dmg"] == 0


def test_simulate_reads_the_cache_and_writes_nothing(downloads: Path) -> None:
    cfg = fake_config(downloads)
    put(downloads, "a.pdf", b"a")
    pipeline.run(cfg, FakeProvider(default=answer()), simulate=True)
    assert stored(cfg) == {}
