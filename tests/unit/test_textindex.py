"""``textindex`` on its own: words, marks and singulars, the key's failure paths,
and what is recorded for a file with nothing to index. Made-up words; fake Keychain."""

from __future__ import annotations

from pathlib import Path

import pytest

from file_librarian import keychain, pipeline, textindex
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.models import Classification, FileContext, FileMetadata, RunTrigger
from file_librarian.providers.fake import FakeProvider
from file_librarian.search import search
from file_librarian.textindex import Marker
from tests._helpers import fake_config, make_old, make_pages_pdf, row_for

KEY = bytes(range(32))


def test_words_fold_drop_stopwords_short_and_long_words() -> None:
    text = "O Orçamento DE 2026: the contratos, para x " + "y" * 65
    assert textindex.words(text) == {"orcamento", "2026", "contratos"}
    assert textindex.query_words("Contrato contrato the de orçamento") == ["contrato", "orcamento"]
    assert len(textindex.query_words(" ".join(f"word{i}" for i in range(40)))) == 20


@pytest.mark.parametrize(
    ("word", "forms"),
    [
        ("contratos", ("contrato",)),
        ("acoes", ("acoe", "acao")),
        ("contratuais", ("contratuai", "contratual")),
        ("papeis", ("papei", "papel")),
        ("itens", ("iten", "item")),
        ("companies", ("companie", "company")),
        ("boxes", ("boxe", "box")),
        ("meses", ("mese", "mes")),
        ("flores", ("flore", "flor")),
        ("details", ("detail",)),
        ("emails", ("email",)),
        ("plans", ("plan", "plam")),  # a wrong form only adds a mark no word has
        ("crisis", ()),
        ("paes", ()),  # under 5 letters: its own
        ("status", ()),
        ("address", ()),
        ("analysis", ()),
        ("2026s", ()),
        ("contrato", ()),
    ],
)
def test_singulars(word: str, forms: tuple[str, ...]) -> None:
    assert textindex.singulars(word) == forms


def test_a_plural_and_its_singular_share_a_mark() -> None:
    marker = Marker(KEY)
    assert marker.marks(["contratos"]) == sorted(
        {marker.exact("contratos"), marker.exact("contrato")}
    )
    assert marker.variants("contratos") == [marker.exact("contrato")]
    assert marker.variants("contrato") == []
    assert marker.exact("contrato") in marker.marks(["contrato"])


def _filed(downloads: Path, cfg: Config) -> None:
    for name, text in (("a.pdf", "Os contratos assinados"), ("b.pdf", "Segue o contrato")):
        make_old(make_pages_pdf(downloads / name, [text]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False)


def test_singular_and_plural_find_each_other_and_no_prefix_matches(downloads: Path) -> None:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    with Store.open(cfg.database) as store:
        inside, why = textindex.for_search(cfg, store)
        assert inside is not None, why
        for query in ("contrato", "contratos", "CONTRATOS"):
            hits = search(store, query, inside=inside)
            assert sorted(h.original_name for h in hits) == ["a.pdf", "b.pdf"], query
        assert search(store, "contrat", inside=inside) == []
        [first, _] = search(store, "contratos", inside=inside)
    assert first.original_name == "a.pdf"  # the word itself ranks above its singular


def test_an_index_made_under_another_scheme_is_rebuilt(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app
    from tests._helpers import write_config

    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    monkeypatch.setattr(textindex, "SCHEME", "words+prefixes-0")  # as an earlier build made
    with Store.open(cfg.database) as store:
        assert textindex.for_search(cfg, store) == (None, "other_key")
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    result = CliRunner().invoke(app, ["reindex", "-c", str(config_file)])
    assert "Indexed the text of 2 files" in result.output, result.output
    with Store.open(cfg.database) as store:
        inside, why = textindex.for_search(cfg, store)
    assert inside is not None, why


# --- the key ---------------------------------------------------------------------------------


def test_a_locked_keychain_cannot_create_nor_report_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    with pytest.raises(textindex.KeyUnavailableError) as caught:
        textindex.load_key(create=True)
    assert caught.value.reason == "unreadable"
    assert textindex.key_state() == "unreachable"
    with pytest.raises(keychain.KeychainError):
        textindex.forget_key()  # never reported as deleted


def test_a_key_that_cannot_be_written_is_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object) -> None:
        raise keychain.KeychainError("write failed")

    monkeypatch.setattr(keychain, "write", refuse)
    with pytest.raises(textindex.KeyUnavailableError) as caught:
        textindex.load_key(create=True)
    assert caught.value.reason == "unreadable"


def test_a_key_of_the_wrong_length_is_malformed() -> None:
    keychain.write("ab" * 16, keychain.TEXT_KEY_ACCOUNT)
    with pytest.raises(textindex.KeyUnavailableError) as caught:
        textindex.load_key(create=False)
    assert caught.value.reason == "malformed"


def test_key_state_and_forgetting() -> None:
    assert textindex.key_state() == "missing"
    key = textindex.load_key(create=True)
    assert textindex.load_key(create=False) == key and textindex.key_state() == "found"
    assert textindex.forget_key() is True and textindex.key_state() == "missing"


# --- SQLite ----------------------------------------------------------------------------------


def test_an_old_sqlite_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    textindex.supported.cache_clear()
    monkeypatch.setattr("sqlite3.sqlite_version_info", (3, 37, 2))
    try:
        assert "too old" in (textindex.supported() or "")
    finally:
        textindex.supported.cache_clear()


def test_a_sqlite_without_contentless_delete_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    textindex.supported.cache_clear()
    monkeypatch.setattr(textindex, "_FTS", "CREATE VIRTUAL TABLE t USING nosuchmodule(m)")
    try:
        assert "cannot make the index" in (textindex.supported() or "")
    finally:
        textindex.supported.cache_clear()


def test_without_the_marks_table_sweep_only_forgets_and_search_has_nothing(
    tmp_path: Path,
) -> None:
    cfg = fake_config(tmp_path, search={"text": {"enabled": True}})
    with Store.open(cfg.database) as store:
        store.conn.execute("INSERT INTO text_gone (part_id) VALUES (7)")
        assert textindex.sweep(store) == 1  # the queue is emptied: no marks to remove
        assert store.conn.execute("SELECT COUNT(*) FROM text_gone").fetchone()[0] == 0
        assert textindex.for_search(cfg, store) == (None, "empty")
        assert textindex.file_state(store, 1) is None
        found = textindex.counts(store, cfg)
    assert found is not None and found.indexed == 0 and found.pending == 0


@pytest.mark.parametrize(("enabled", "reason"), [(False, "off"), (True, "sqlite")])
def test_for_search_says_why_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool, reason: str
) -> None:
    monkeypatch.setattr(textindex, "supported", lambda: "old")
    cfg = fake_config(tmp_path, search={"text": {"enabled": enabled}})
    with Store.open(cfg.database) as store:
        assert textindex.for_search(cfg, store) == (None, reason)


def test_a_missing_key_at_search_time(downloads: Path) -> None:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    textindex.forget_key()
    with Store.open(cfg.database) as store:
        assert textindex.for_search(cfg, store) == (None, "key_missing")


# --- what is recorded ------------------------------------------------------------------------


def _ctx(**kw: object) -> FileContext:
    return FileContext(Path("/x/y.bin"), "0" * 64, 1, ".bin", **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [
        (
            _ctx(sensitive=True, metadata=FileMetadata(sensitive_by="content")),
            ("excluded", None),  # nothing says a secret was found
        ),
        (_ctx(metadata=FileMetadata(content="withheld (never_send)")), ("excluded", None)),
        (_ctx(is_unit=True), ("none", "folder")),
        (
            _ctx(metadata=FileMetadata(extraction_error="reading it took longer than 15 s")),
            ("unreadable", "time_cap"),
        ),
        (
            _ctx(metadata=FileMetadata(extraction_error="password-protected PDF")),
            ("unreadable", "damaged"),
        ),
        (
            _ctx(metadata=FileMetadata(content="no extractor for this format")),
            ("none", "no_extractor"),
        ),
        (_ctx(), ("empty", None)),
    ],
)
def test_unindexed(ctx: FileContext, expected: tuple[str, str | None]) -> None:
    assert textindex.unindexed(ctx) == expected


def test_pack_and_unpack_keep_words_not_text() -> None:
    packed = textindex.pack([("page", 2, "The Orçamento, the orçamento!")], total=3, complete=False)
    assert textindex.unpack(packed) == [("page", 2, ["orcamento"])]
    assert packed.chars == 29 and packed.total == 3 and not packed.complete
    assert b"Or" not in packed.blob


def test_a_failure_while_indexing_never_fails_the_run(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kw: object) -> object:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(textindex, "_after_run", broken)
    cfg = fake_config(downloads, search={"text": {"enabled": True}})
    make_old(make_pages_pdf(downloads / "a.pdf", ["contrato"]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    outcome = pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    assert outcome.report is not None and outcome.report.moved == 1
    assert outcome.text is not None and outcome.text.skipped == "error"
    assert "disk on fire" in (outcome.text.detail or "")
    with Store.open(cfg.database) as store:
        assert textindex.last_skip(store) == "error"
        store.set_meta(textindex.SKIPPED, "not json")
        assert textindex.last_skip(store) is None


def test_backfill_needs_the_key_and_simulate_estimates(downloads: Path) -> None:
    plain = fake_config(downloads)
    _filed(downloads, plain)
    cfg = fake_config(downloads, search={"text": {"enabled": True}})
    with Store.open(cfg.database) as store:
        found = textindex.backfill(cfg, store, None, simulate=True)
        assert found.pending == 2 and found.estimate_seconds == pytest.approx(0.4)
        with pytest.raises(ValueError):
            textindex.backfill(cfg, store, None)
        marker, _ = textindex.open_index(store, create_key=True)
        seen: list[tuple[int, int]] = []
        done = textindex.backfill(cfg, store, marker, progress=lambda a, b: seen.append((a, b)))
    assert done.indexed == 2 and seen == [(2, 2)]
    assert row_for(cfg, "a.pdf").status.value == "organized"


def test_a_scheduled_run_with_backfill_reports_what_is_pending(downloads: Path) -> None:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    textindex.load_key(create=True)
    make_old(make_pages_pdf(downloads / "a.pdf", ["contrato"]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    outcome = pipeline.run(
        cfg, FakeProvider(default=answer), simulate=False, trigger=RunTrigger.SCHEDULE
    )
    assert outcome.text is not None and outcome.text.indexed == 1 and outcome.text.pending == 0


def test_the_cleanup_triggers_are_on_the_files_table_migrations_left(tmp_path: Path) -> None:
    """An earlier migration rebuilds ``files`` (0013); 0024 comes after, so its
    triggers belong to the table as it is now, and fire."""
    cfg = fake_config(tmp_path)
    with Store.open(cfg.database) as store:
        rows = store.conn.execute(
            "SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'text_%'"
        ).fetchall()
    assert sorted((r[0], r[1]) for r in rows) == [
        ("text_off_content", "files"),
        ("text_off_duplicate", "files"),
        ("text_off_status", "files"),
        ("text_parts_gone", "text_parts"),
    ]


def test_backfill_records_each_kind_of_file_and_finds_a_secret_past_page_20(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian import hashing
    from tests._helpers import put

    pages = [f"page {i} of the quilbyworth annual report" for i in range(1, 25)]
    pages.append("access key AKIAABCDEFGHIJKLMNOP")
    make_old(make_pages_pdf(downloads / "long.pdf", pages))
    make_old(make_pages_pdf(downloads / "private-note.pdf", ["zorvanquilt"]))
    make_old(make_pages_pdf(downloads / "gone.pdf", ["marzipanova"]))
    make_old(make_pages_pdf(downloads / "held.pdf", ["periwinklode"]))
    put(downloads, "disk.dmg", b"\x00" * 64)
    put(downloads, "broken.docx", b"not a zip at all")
    put(downloads / "project", "readme.txt", b"notes")
    make_old(downloads / "project")
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    plain = fake_config(downloads)
    pipeline.run(plain, FakeProvider(default=answer), simulate=False)
    row_for(plain, "gone.pdf").current_path.unlink()
    held = row_for(plain, "held.pdf").current_path
    real = hashing.check_content
    monkeypatch.setattr(
        hashing, "check_content", lambda path, sha: None if path == held else real(path, sha)
    )
    monkeypatch.setattr(textindex, "BATCH_FILES", 2)
    cfg = fake_config(
        downloads, never_send=["private-*"], search={"text": {"enabled": True, "max_pages": 50}}
    )
    with Store.open(cfg.database) as store:
        marker, _ = textindex.open_index(store, create_key=True)
        report = textindex.backfill(cfg, store, marker)
        states = dict(
            store.conn.execute(
                "SELECT f.original_name, s.state || ':' || COALESCE(s.why, '') FROM text_state s "
                "JOIN files f ON f.id = s.file_id"
            ).fetchall()
        )
        stopped = textindex.backfill(cfg, store, marker, seconds=0)
    assert states == {
        "long.pdf": "excluded:",  # a secret on page 25; not said which
        "private-note.pdf": "excluded:",
        "disk.dmg": "none:no_extractor",
        "broken.docx": "unreadable:damaged",
        "project": "none:folder",
    }
    assert (report.secret, report.missing, report.locked) == (1, 1, 1)
    assert stopped.timed_out and stopped.indexed == 0


def test_excluded_reasons(downloads: Path) -> None:
    from dataclasses import replace

    from file_librarian.models import FileStatus

    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    row = row_for(cfg, "a.pdf")
    assert textindex.excluded(row, cfg) is None
    assert textindex.excluded(replace(row, status=FileStatus.SKIPPED), cfg) == "not_filed"
    assert textindex.excluded(replace(row, current_name="id_rsa"), cfg) == "sensitive_name"


def test_a_watch_run_reads_older_files_for_10_seconds_at_most(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[object] = []
    real = textindex.backfill

    def spy(*args: object, **kw: object) -> textindex.TextReport:
        seen.append(kw.get("seconds"))
        return real(*args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(textindex, "backfill", spy)
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 600}})
    textindex.load_key(create=True)
    make_old(make_pages_pdf(downloads / "a.pdf", ["contrato"]))
    disk = downloads / "disk.dmg"
    disk.write_bytes(b"\x00" * 8)
    make_old(disk)
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False, trigger=RunTrigger.WATCH)
    assert seen == [10]


def test_estimates_by_kind() -> None:
    from types import SimpleNamespace

    rows: list[object] = [
        SimpleNamespace(current_path=Path(f"/x/a{e}")) for e in (".pdf", ".png", ".docx", ".zip")
    ]
    assert textindex._estimate(rows, ocr=True) == pytest.approx(0.76)  # type: ignore[arg-type]
    assert textindex._estimate(rows, ocr=False) == pytest.approx(0.26)  # type: ignore[arg-type]


def test_the_marker_forgets_when_it_has_seen_too_much() -> None:
    marker = Marker(KEY)
    marker._seen = {str(i): "x" for i in range(textindex.SEEN_MAX)}
    assert marker.exact("contrato") == textindex.mark(KEY, b"w", "contrato")
    assert len(marker._seen) == 1
    assert repr(marker) == "<Marker>"  # never the key nor a word in a traceback


# --- removal leaves nothing in the file ------------------------------------------------------


def _bytes(database: Path) -> bytes:
    wal = Path(str(database) + "-wal")
    return database.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


RARE = "zorvanquilt"


def _one_indexed(downloads: Path) -> tuple[Config, str]:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    make_old(make_pages_pdf(downloads / "a.pdf", [f"{RARE} quilbyworth marzipanova"]))
    make_old(make_pages_pdf(downloads / "b.pdf", ["another letter entirely"]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    token = Marker(textindex.load_key(create=False)).exact(RARE)
    return cfg, token


@pytest.mark.parametrize("status", ["skipped", "missing", "sensitive"])
def test_a_file_leaving_the_library_leaves_no_mark_in_the_file_even_with_the_option_off(
    downloads: Path, status: str
) -> None:
    from file_librarian.models import FileStatus

    cfg, token = _one_indexed(downloads)
    with Store.open(cfg.database) as store:
        textindex.checkpoint(store)
    # FTS5 may store a term after the characters it shares with the one before.
    assert token[3:].encode() in _bytes(cfg.database)
    row = row_for(cfg, "a.pdf")
    with Store.open(cfg.database) as store:  # no configuration at all: as undo, reconcile...
        store.set_file_status(row.id, FileStatus(status))
    data = _bytes(cfg.database)
    assert token[3:].encode() not in data
    with Store.open(cfg.database) as store:
        assert store.conn.execute("SELECT COUNT(*) FROM text_gone").fetchone()[0] == 0
        other = row_for(cfg, "b.pdf")
        assert textindex.file_state(store, other.id) is not None  # the other file stays


def test_tidy_is_a_no_op_with_nothing_queued(downloads: Path) -> None:
    cfg, _ = _one_indexed(downloads)
    with Store.open(cfg.database) as store:
        assert textindex.tidy(store) == 0
        store.conn.execute("BEGIN")
        assert textindex.tidy(store) == 0  # never inside someone else's transaction
        store.conn.execute("ROLLBACK")


# --- a reindex racing with --forget-text ------------------------------------------------------


@pytest.mark.parametrize("new_index", [False, True])
def test_a_batch_read_for_a_forgotten_index_is_not_written(
    downloads: Path, monkeypatch: pytest.MonkeyPatch, new_index: bool
) -> None:
    plain = fake_config(downloads)
    for i in range(3):
        make_old(make_pages_pdf(downloads / f"f{i}.pdf", [f"{RARE} number {i}"]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(plain, FakeProvider(default=answer), simulate=False)
    cfg = fake_config(downloads, search={"text": {"enabled": True}})
    monkeypatch.setattr(textindex, "BATCH_FILES", 1)

    def forget_meanwhile(done: int, total: int) -> None:
        if done == 1:
            with Store.open(cfg.database) as other:
                textindex.forget(other)
                if new_index:  # a run in between makes a new key and table
                    textindex.open_index(other, create_key=True)

    with Store.open(cfg.database) as store:
        marker, _ = textindex.open_index(store, create_key=True)
        assert marker is not None
        old = marker.exact(RARE)
        report = textindex.backfill(cfg, store, marker, progress=forget_meanwhile)
        written = store.conn.execute("SELECT COUNT(*) FROM text_state").fetchone()[0]
    assert report.stopped and report.indexed == 1
    assert written == 0
    assert old[3:].encode() not in _bytes(cfg.database)


def test_reindex_says_when_the_index_changed_under_it(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app
    from tests._helpers import write_config

    _filed(downloads, fake_config(downloads))
    real = textindex._write

    def gone(store: Store, *args: object) -> None:
        textindex.forget(store)
        real(store, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(textindex, "_write", gone)
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    result = CliRunner().invoke(app, ["reindex", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "deleted or made again while this ran" in result.output


# --- forget tells the truth ------------------------------------------------------------------


def test_forget_says_so_when_a_reader_keeps_the_log(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    cfg, _ = _one_indexed(downloads)
    monkeypatch.setattr(textindex, "CHECKPOINT_SECONDS", 0.3)
    reader = sqlite3.connect(cfg.database)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM files").fetchone()
    try:
        with Store.open(cfg.database) as store:
            done = textindex.forget(store)
    finally:
        reader.close()
    assert done.files == 2 and done.key == "deleted" and not done.log_emptied


def test_forget_text_fails_loudly_when_the_keychain_is_locked(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app
    from tests._helpers import write_config

    _one_indexed(downloads)
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    result = CliRunner().invoke(app, ["reindex", "--forget-text", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "still in the Keychain" in result.output
    monkeypatch.delenv("FAKE_KEYCHAIN_LOCKED")
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) is not None
    nothing = CliRunner().invoke(app, ["reindex", "--forget-text", "-c", str(config_file)])
    assert nothing.exit_code == 0, nothing.output
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) is None


def test_forget_text_without_a_database_only_deletes_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app
    from tests._helpers import write_config

    textindex.load_key(create=True)
    config_file = write_config(tmp_path, tmp_path, extra="search: {text: {enabled: true}}\n")
    assert (
        CliRunner().invoke(app, ["reindex", "--forget-text", "-c", str(config_file)]).exit_code == 0
    )
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) is None
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    locked = CliRunner().invoke(app, ["reindex", "--forget-text", "-c", str(config_file)])
    assert locked.exit_code == 1


# --- cost -------------------------------------------------------------------------------------


def test_unchanged_rules_are_not_checked_again(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)

    def refuse(*_args: object) -> int:
        raise AssertionError("purge ran with the same rules")

    monkeypatch.setattr(textindex, "purge", refuse)
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    outcome = pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    assert outcome.text is not None and outcome.text.skipped is None


def test_older_files_are_read_with_the_lock_released(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.lock import instance_lock

    _filed(downloads, fake_config(downloads))
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 60}})
    textindex.load_key(create=True)
    real = textindex._read
    free: list[bool] = []

    def read(*args: object, **kw: object) -> object:
        with instance_lock(cfg.database):  # raises if the run still held it
            free.append(True)
        return real(*args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(textindex, "_read", read)
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    outcome = pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    assert free == [True, True]
    assert outcome.text is not None and outcome.text.indexed == 2


def test_a_mark_on_too_many_parts_is_cut_short(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    monkeypatch.setattr(textindex, "MAX_PARTS_PER_MARK", 1)
    with Store.open(cfg.database) as store:
        inside, _ = textindex.for_search(cfg, store)
        assert inside is not None
        assert len(textindex.match(store, inside.marker, ["contrato"])) == 1


# --- a file that left the library while it was read ------------------------------------------


def test_nothing_is_recorded_for_a_file_undone_while_it_was_read(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.models import FileStatus

    _filed(downloads, fake_config(downloads))
    cfg = fake_config(downloads, search={"text": {"enabled": True}})
    undone = row_for(cfg, "a.pdf")

    def read(row: object, *_args: object, **_kw: object) -> object:
        with Store.open(cfg.database) as other:
            other.set_file_status(undone.id, FileStatus.SKIPPED)
        return textindex._Read("changed")

    monkeypatch.setattr(textindex, "_read", read)
    with Store.open(cfg.database) as store:
        marker, _ = textindex.open_index(store, create_key=True)
        textindex.backfill(cfg, store, marker)
        assert textindex.file_state(store, undone.id) is None


# --- files that become sensitive later, or cannot be read -------------------------------------


def test_a_file_reprocess_now_calls_sensitive_loses_its_marks(downloads: Path) -> None:
    from file_librarian import reprocess

    text = {"enabled": True, "backfill_seconds": 0}
    then = fake_config(downloads, sensitive={"allow_names": ["password*"]}, search={"text": text})
    make_old(make_pages_pdf(downloads / "password-reset-guide.pdf", [f"{RARE} steps"]))
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(then, FakeProvider(default=answer), simulate=False)
    row = row_for(then, "password-reset-guide.pdf")
    token = Marker(textindex.load_key(create=False)).exact(RARE)
    with Store.open(then.database) as store:
        assert textindex.file_state(store, row.id) is not None
        textindex.checkpoint(store)
    assert token[3:].encode() in _bytes(then.database)
    now = fake_config(downloads, search={"text": text})  # the name rule applies again
    with Store.open(now.database) as store:
        selection = reprocess.select(now, store)
        assert reprocess.flag_sensitive(store, selection) == 1  # as `flib reprocess` does
    assert row_for(now, "password-reset-guide.pdf").status.value == "sensitive"
    with Store.open(now.database) as store:
        assert textindex.file_state(store, row.id) is None
    assert token[3:].encode() not in _bytes(now.database)


def test_a_file_flib_could_not_read_is_never_recorded_as_indexed(downloads: Path) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("a-password-nobody-knows")
    locked = downloads / "statement.pdf"
    with locked.open("wb") as fh:
        writer.write(fh)
    make_old(locked)
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    row = row_for(cfg, "statement.pdf")
    with Store.open(cfg.database) as store:
        found = textindex.file_state(store, row.id)
        parts = store.conn.execute("SELECT COUNT(*) FROM text_parts").fetchone()[0]
    assert found is not None and found["state"] == "unreadable", found
    assert parts == 0


# --- a failed read is tried again, a few times -----------------------------------------------


def test_an_image_whose_text_recognition_failed_is_read_again_later(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests._helpers import make_scan

    make_old(make_scan(downloads / "receipt.png", f"Recibo {RARE} pago\n" * 20))
    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    monkeypatch.setenv("FAKE_OCR_MODE", "fail")
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    row = row_for(cfg, "receipt.png")

    def state() -> tuple[str, str | None, int]:
        with Store.open(cfg.database) as store:
            found = store.conn.execute(
                "SELECT state, why, attempts FROM text_state WHERE file_id = ?", (row.id,)
            ).fetchone()
        return found[0], found[1], found[2]

    def days_later(days: int) -> None:
        with Store.open(cfg.database) as store:
            store.conn.execute(
                "UPDATE text_state SET indexed_at = datetime('now', ?) WHERE file_id = ?",
                (f"-{days} days", row.id),
            )

    assert state() == ("unreadable", "ocr_failed", 1)
    with Store.open(cfg.database) as store:
        assert textindex.pending_count(store) == 0  # not on the same day
    days_later(1)
    with Store.open(cfg.database) as store:
        assert [r.id for r in textindex.pending_rows(store)] == [row.id]
        marker, _ = textindex.open_index(store, create_key=False)
        assert marker is not None
        textindex.backfill(cfg, store, marker)  # it fails again: one more attempt
    assert state() == ("unreadable", "ocr_failed", 2)
    for attempt, wait in ((3, 3), (4, 7)):
        days_later(wait)
        with Store.open(cfg.database) as store:
            textindex.backfill(cfg, store, marker)
        assert state() == ("unreadable", "ocr_failed", attempt)
    days_later(365)
    with Store.open(cfg.database) as store:
        assert textindex.pending_count(store) == 0  # out of attempts: left alone
    # A retry once text recognition works again indexes it.
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE text_state SET attempts = 1 WHERE file_id = ?", (row.id,))
    days_later(1)
    monkeypatch.delenv("FAKE_OCR_MODE")
    with Store.open(cfg.database) as store:
        textindex.backfill(cfg, store, marker)
    assert state()[0] == "full"


# --- a word on too many parts says so -----------------------------------------------------------


def test_a_word_on_too_many_parts_is_cut_in_order_and_reported(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app
    from tests._helpers import write_config

    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    monkeypatch.setattr(textindex, "MAX_PARTS_PER_MARK", 1)
    with Store.open(cfg.database) as store:
        inside, _ = textindex.for_search(cfg, store)
        assert inside is not None
        cut: list[str] = []
        found = textindex.match(store, inside.marker, ["contrato", "segue"], cut)
        first = store.conn.execute("SELECT MIN(file_id) FROM text_parts").fetchone()[0]
    assert cut == ["contrato"]
    assert first in found  # the oldest part kept, never an arbitrary one
    config_file = write_config(
        tmp_path, downloads, extra="search: {text: {enabled: true, backfill_seconds: 0}}\n"
    )
    result = CliRunner().invoke(app, ["search", "contrato", "-c", str(config_file)])
    assert "contrato: in too many pages to match them all" in result.output, result.output


# --- built-in sensitive names added by a newer flib ---------------------------------------------


def test_a_newer_set_of_built_in_sensitive_names_takes_text_out(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian import sensitive

    cfg = fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0}})
    _filed(downloads, cfg)
    row = row_for(cfg, "a.pdf")
    with Store.open(cfg.database) as store:
        assert textindex.file_state(store, row.id) is not None
    before = textindex.rules_print(cfg)
    real = sensitive.sensitive_name

    def newer(name: str, allow: object = ()) -> bool:
        return name == "a.pdf" or real(name, allow)  # type: ignore[arg-type]

    monkeypatch.setattr("file_librarian.textindex.sensitive_name", newer)
    monkeypatch.setattr(sensitive, "RULES_VERSION", sensitive.RULES_VERSION + "-next")
    assert textindex.rules_print(cfg) != before
    with Store.open(cfg.database) as store:
        with store.transaction():
            assert textindex.follow_rules(store, cfg) == 1
        found = textindex.file_state(store, row.id)
    assert found is not None and found["state"] == "excluded"
