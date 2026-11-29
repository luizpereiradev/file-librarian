"""Search inside files (``search.text``): what is indexed, what never is, and what the
database holds. Every name and word here is made up; the Keychain is the fake one."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import keychain, pipeline, textindex
from file_librarian.cli import app
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.models import Classification, FileStatus, RunTrigger
from file_librarian.providers.fake import FakeProvider
from file_librarian.providers.prompt import user_message
from file_librarian.search import search
from tests._helpers import (
    context_for,
    fake_config,
    make_docx,
    make_eml,
    make_old,
    make_pages_pdf,
    make_pptx,
    make_scan,
    plain_excerpt,
    put,
    row_for,
    write_config,
)

pytestmark = pytest.mark.integration

RARE = "zorvanquilt"
"""A made-up word found nowhere but in one document's text."""


def answer(category: str = "Finance", description: str = "A document.") -> Classification:
    return Classification(
        category=category, suggested_name="doc", description=description, confidence=0.6
    )


def text_config(downloads: Path, **text: Any) -> Config:
    settings = {"enabled": True, "backfill_seconds": 0} | text
    return fake_config(downloads, search={"text": settings})


def file_into(downloads: Path, cfg: Config, files: dict[str, bytes | Path], **kw: Any) -> Any:
    """Put ``files`` in Downloads (bytes, or a path already written there) and run."""
    for name, content in files.items():
        if isinstance(content, bytes):
            put(downloads, name, content)
    return pipeline.run(cfg, FakeProvider(default=answer()), simulate=False, **kw)


def pdf(downloads: Path, name: str, pages: list[str]) -> Path:
    return make_old(make_pages_pdf(downloads / name, pages))


def marker(cfg: Config) -> textindex.TextQuery:
    with Store.open(cfg.database) as store:
        inside, why = textindex.for_search(cfg, store)
    assert inside is not None, why
    return inside


def found(cfg: Config, query: str) -> list[str]:
    inside = marker(cfg)
    with Store.open(cfg.database) as store:
        return [h.original_name for h in search(store, query, inside=inside)]


def states(cfg: Config) -> dict[str, tuple[str, str | None]]:
    with Store.open(cfg.database) as store:
        rows = store.conn.execute(
            "SELECT f.original_name, s.state, s.why FROM text_state s "
            "JOIN files f ON f.id = s.file_id"
        )
        return {r[0]: (r[1], r[2]) for r in rows}


def db_bytes(cfg: Config) -> bytes:
    data = cfg.database.read_bytes()
    wal = Path(str(cfg.database) + "-wal")
    return data + (wal.read_bytes() if wal.exists() else b"")


# --- files found by their text ---------------------------------------------------------------


def test_a_word_on_page_three_is_found_with_its_page(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "scan-0042.pdf", ["Cover page", "Nothing here", f"Reference {RARE} invoice"])
    outcome = file_into(downloads, cfg, {})
    assert outcome.text is not None and outcome.text.indexed == 1
    inside = marker(cfg)
    with Store.open(cfg.database) as store:
        [hit] = search(store, RARE, inside=inside)
    assert hit.matched_in == ["text"]
    assert hit.text_where == {"locations": [{"kind": "page", "number": 3}], "count": 1}
    assert hit.text_state == {"state": "full", "parts_read": 3, "parts_total": 3}


def test_portuguese_accents_and_plurals(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", ["Proposta de orçamento anual"])
    pdf(downloads, "b.pdf", ["Os contratos foram assinados"])
    pdf(downloads, "c.pdf", ["Segue o contrato revisado"])
    pdf(downloads, "d.pdf", ["Lista de ações da empresa"])
    file_into(downloads, cfg, {})
    assert found(cfg, "orcamento") == ["a.pdf"]
    assert found(cfg, "ORÇAMENTO") == ["a.pdf"]
    assert found(cfg, "orçamentos") == ["a.pdf"]  # a plural finds its singular
    assert sorted(found(cfg, "contrato")) == ["b.pdf", "c.pdf"]  # and the other way
    assert sorted(found(cfg, "contratos")) == ["b.pdf", "c.pdf"]
    assert found(cfg, "acao") == ["d.pdf"]
    assert found(cfg, "contrat") == []  # no prefix search inside files
    assert found(cfg, "orcam") == []
    assert found(cfg, "contratual") == []


def test_words_may_be_split_between_the_name_and_the_text(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "quilbyworks-notice.pdf", [f"Account {RARE}"])
    pdf(downloads, "other.pdf", [f"Account {RARE} other"])
    file_into(downloads, cfg, {})
    assert found(cfg, f"quilbyworks {RARE}") == ["quilbyworks-notice.pdf"]


def test_name_matches_rank_first_and_a_page_full_of_words_does_not_climb(
    downloads: Path,
) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "spam.pdf", [f"invoice {RARE} " * 50] * 12)
    pdf(downloads, f"{RARE}-invoice.pdf", ["Short letter."])
    pdf(downloads, "real.pdf", [f"Invoice {RARE} due soon"])
    file_into(downloads, cfg, {})
    hits = found(cfg, f"{RARE} invoice")
    assert hits[0] == f"{RARE}-invoice.pdf"
    assert set(hits[1:]) == {"spam.pdf", "real.pdf"}


def test_stopwords_and_short_words_are_never_indexed(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", ["the para que de to of with"])
    file_into(downloads, cfg, {})
    assert states(cfg)["a.pdf"][0] == "empty"
    with Store.open(cfg.database) as store:
        assert textindex.for_search(cfg, store) == (None, "empty")
        assert store.conn.execute("SELECT COUNT(*) FROM text_parts").fetchone()[0] == 0


def test_stopwords_absent_from_the_marks(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [f"para the {RARE}"])
    file_into(downloads, cfg, {})
    inside = marker(cfg)
    with Store.open(cfg.database) as store:
        for word in ("para", "the"):
            assert textindex._token_parts(store, inside.marker.exact(word)) == []
        assert textindex._token_parts(store, inside.marker.exact(RARE)) != []


# --- what is never indexed -------------------------------------------------------------------


def _index_of(downloads: Path, cfg: Config) -> dict[str, tuple[str, str | None]]:
    file_into(downloads, cfg, {})
    return states(cfg)


def test_never_send_and_exclude_patterns_and_categories(downloads: Path) -> None:
    cfg = fake_config(
        downloads,
        never_send=["private-*"],
        search={
            "text": {
                "enabled": True,
                "backfill_seconds": 0,
                "exclude": ["*-diary.pdf"],
                "exclude_categories": ["finance"],
            }
        },
    )
    pdf(downloads, "private-notes.pdf", [f"{RARE} one"])
    pdf(downloads, "my-diary.pdf", [f"{RARE} two"])
    pdf(downloads, "bill.pdf", [f"{RARE} three"])
    found_states = _index_of(downloads, cfg)
    for name in ("private-notes.pdf", "my-diary.pdf", "bill.pdf"):
        assert found_states[name] == ("excluded", None), name
    with Store.open(cfg.database) as store:
        assert store.conn.execute("SELECT COUNT(*) FROM text_parts").fetchone()[0] == 0
    assert RARE.encode() not in db_bytes(cfg)


@pytest.mark.parametrize(
    "case",
    ["sensitive_name", "secret_in_text", "folder_with_key", "archive_with_env", "sniffed"],
)
def test_context_offers_nothing_to_index(downloads: Path, case: str) -> None:
    cfg = text_config(downloads)
    if case == "sensitive_name":
        path = pdf(downloads, "passwords.pdf", [RARE])
    elif case == "secret_in_text":
        path = put(downloads, "notes.txt", f"{RARE}\nAKIAABCDEFGHIJKLMNOP\n".encode())
    elif case == "folder_with_key":
        path = downloads / "project"
        put(path, "id_rsa", b"x")
        put(path, "readme.txt", RARE.encode())
    elif case == "archive_with_env":
        path = downloads / "bundle.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(".env", "X=1")
            zf.writestr(f"{RARE}.txt", RARE)
        make_old(path)
    else:
        path = put(downloads, "blob.bin", f"{RARE} words in a file of no known format".encode())
    ctx = context_for(path, cfg)
    assert ctx.indexable is None


def test_the_secret_scan_runs_for_the_index_even_when_detection_is_off(downloads: Path) -> None:
    cfg = fake_config(
        downloads,
        sensitive={"detect_secrets": False},
        search={"text": {"enabled": True}},
    )
    path = put(downloads, "notes.txt", f"{RARE}\nAKIAABCDEFGHIJKLMNOP\n".encode())
    assert context_for(path, cfg).indexable is None


def test_a_sensitive_file_is_never_in_the_index(downloads: Path) -> None:
    cfg = text_config(downloads)
    put(downloads, "notes.txt", f"{RARE}\n-----BEGIN RSA PRIVATE KEY-----\nabc\n".encode())
    file_into(downloads, cfg, {})
    assert states(cfg) == {}
    assert RARE.encode() not in db_bytes(cfg)


# --- the provider gets exactly the same ------------------------------------------------------


def _documents(folder: Path) -> list[Path]:
    folder.mkdir(exist_ok=True)
    zip_path = folder / "names.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("fatura-quilby.pdf", "x")
    return [
        make_pages_pdf(folder / "report.pdf", ["Página um do relatório", "Second page text"]),
        make_docx(folder / "letter.docx", ["Dear reader", "Second paragraph " * 400]),
        make_pptx(folder / "deck.pptx", ["Slide one", "Slide two"]),
        put(folder, "notes.md", ("line of notes\n" * 120).encode()),
        make_eml(folder / "mail.eml"),
        zip_path,
        make_scan(folder / "photo.png", "Recibo de compra número 42\n" * 20),
    ]


def test_the_provider_request_is_byte_identical_with_the_feature_on_and_off(
    tmp_path: Path,
) -> None:
    off = fake_config()
    on = fake_config(search={"text": {"enabled": True}})
    for path in _documents(tmp_path):
        a, b = context_for(path, off), context_for(path, on)
        assert a.indexable is None
        assert b.indexable is not None, path.name
        assert plain_excerpt(user_message(a)) == plain_excerpt(user_message(b)), path.name
        assert a.text == b.text and a.metadata == b.metadata and a.visual == b.visual


# --- what the database holds -----------------------------------------------------------------


def test_the_database_holds_no_word_of_the_text(downloads: Path) -> None:
    cfg = text_config(downloads)
    words = [RARE, "quilbyworth", "marzipanova", "Zélindra"]
    pdf(downloads, "scan-7.pdf", [" ".join(words), "orçamento contratual"])
    file_into(downloads, cfg, {})
    assert states(cfg)["scan-7.pdf"][0] == "full"
    data = db_bytes(cfg)
    for word in [*words, "zelindra", "orcamento", "contratual", "orcam"]:
        assert word.encode() not in data, word
        assert word.encode("utf-16-le") not in data, word


def test_marks_depend_on_the_key_and_repeat_across_files_under_one(tmp_path: Path) -> None:
    one, two = bytes(32), bytes([1] * 32)
    assert textindex.mark(one, b"w", RARE) != textindex.mark(two, b"w", RARE)
    a, b = textindex.Marker(one), textindex.Marker(one)
    assert a.marks([RARE]) == b.marks([RARE])
    assert len(textindex.mark(one, b"w", RARE)) == 13


def test_the_same_word_in_two_files_has_the_same_mark(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    pdf(downloads, "b.pdf", [f"{RARE} again"])
    file_into(downloads, cfg, {})
    inside = marker(cfg)
    with Store.open(cfg.database) as store:
        files = {f for f, _, _ in textindex._token_parts(store, inside.marker.exact(RARE))}
    assert len(files) == 2


def test_a_word_has_its_own_mark_and_its_singulars_only() -> None:
    key = bytes(range(32))
    marker = textindex.Marker(key)
    marks = marker.marks(["contratos"])
    assert marks == sorted({marker.exact("contratos"), marker.exact("contrato")})
    # No mark for a prefix: nothing to link from the database, nothing to walk with the key.
    for prefix in ("cont", "contr", "contra", "contrat"):
        assert marker.exact(prefix) not in marks
        assert textindex.mark(key, b"p", prefix) not in marks
    assert marker.marks(["12345678"]) == [marker.exact("12345678")]  # numbers: whole only


def test_the_key_never_reaches_the_database_or_the_config(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    file_into(downloads, cfg, {})
    key = keychain.read(keychain.TEXT_KEY_ACCOUNT)
    assert key is not None and len(bytes.fromhex(key)) == 32
    data = db_bytes(cfg)
    assert key.encode() not in data and bytes.fromhex(key) not in data
    assert keychain.read() is None  # the API key's item is another account


# --- cleanup ---------------------------------------------------------------------------------


@pytest.mark.parametrize("change", ["missing", "sensitive", "skipped", "content"])
def test_text_goes_when_the_file_leaves_the_library_or_changes(
    downloads: Path, change: str
) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    file_into(downloads, cfg, {})
    row = row_for(cfg, "a.pdf")
    with Store.open(cfg.database) as store:
        if change == "content":
            store.conn.execute("UPDATE files SET sha256 = ? WHERE id = ?", ("0" * 64, row.id))
        else:
            store.set_file_status(row.id, FileStatus(change))
        assert store.conn.execute("SELECT COUNT(*) FROM text_state").fetchone()[0] == 0
        assert store.conn.execute("SELECT COUNT(*) FROM text_gone").fetchone()[0] == 1
        with store.transaction():
            assert textindex.sweep(store) == 1
        inside = textindex.Marker(bytes.fromhex(keychain.read(keychain.TEXT_KEY_ACCOUNT) or ""))
        rows = store.conn.execute(
            "SELECT rowid FROM text_marks WHERE text_marks MATCH ?",
            (f'"{inside.exact(RARE)}"',),
        ).fetchall()
        assert rows == []


def test_undo_takes_the_text_away(downloads: Path, tmp_path: Path) -> None:
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    file_into(downloads, cfg, {})
    assert "a.pdf" in states(cfg)
    result = CliRunner().invoke(app, ["undo", "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert states(cfg) == {}


def test_a_pattern_added_later_purges_the_text(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "my-diary.pdf", [RARE])
    file_into(downloads, cfg, {})
    assert states(cfg)["my-diary.pdf"][0] == "full"
    later = text_config(downloads, exclude=["*diary*"])
    file_into(downloads, later, {})
    assert states(cfg)["my-diary.pdf"] == ("excluded", None)


# --- the key ---------------------------------------------------------------------------------


def test_a_locked_keychain_skips_indexing_and_the_run_succeeds(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    outcome = file_into(downloads, cfg, {}, trigger=RunTrigger.SCHEDULE)
    assert outcome.report is not None and outcome.report.moved == 1
    assert outcome.text is not None and outcome.text.skipped == "key_unreadable"
    with Store.open(cfg.database) as store:
        assert textindex.last_skip(store) == "key_unreadable"
        assert store.conn.execute("SELECT COUNT(*) FROM text_state").fetchone()[0] == 0


def test_a_scheduled_run_never_creates_the_key(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    outcome = file_into(downloads, cfg, {}, trigger=RunTrigger.SCHEDULE)
    assert outcome.text is not None and outcome.text.skipped == "key_missing"
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) is None


def test_another_key_means_the_index_is_rebuilt(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    file_into(downloads, cfg, {})
    keychain.write(bytes([7] * 32).hex(), keychain.TEXT_KEY_ACCOUNT)
    with Store.open(cfg.database) as store:
        assert textindex.for_search(cfg, store) == (None, "other_key")
        marker_now, _ = textindex.open_index(store, create_key=False)
        assert marker_now is not None
        assert store.conn.execute("SELECT COUNT(*) FROM text_state").fetchone()[0] == 0


def test_a_damaged_key_is_reported_not_replaced(downloads: Path) -> None:
    keychain.write("not-hex", keychain.TEXT_KEY_ACCOUNT)
    with pytest.raises(textindex.KeyUnavailableError) as caught:
        textindex.load_key(create=True)
    assert caught.value.reason == "malformed"
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) == "not-hex"


# --- flib search -------------------------------------------------------------------------------


def _cli_world(downloads: Path, tmp_path: Path, extra: str = "") -> tuple[Config, Path]:
    config_file = write_config(
        tmp_path,
        downloads,
        extra=f"search: {{text: {{enabled: true, backfill_seconds: 0}}}}\n{extra}",
    )
    cfg = text_config(downloads)
    pages = ["Cover", "Summary", f"{RARE} here", "Annex", f"{RARE} again", RARE]
    pdf(downloads, "scan-0042.pdf", pages)
    file_into(downloads, cfg, {})
    return cfg, config_file


def test_flib_search_says_where_in_the_text(downloads: Path, tmp_path: Path) -> None:
    _, config_file = _cli_world(downloads, tmp_path)
    result = CliRunner().invoke(app, ["search", RARE, "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert "found in the text: page 3 (and 2 more)" in result.output
    as_json = CliRunner().invoke(app, ["search", RARE, "--json", "-c", str(config_file)])
    [hit] = json.loads(as_json.stdout)
    assert hit["matched_in"] == ["text"]
    assert hit["text_where"]["count"] == 3
    assert hit["text_state"]["state"] == "full"
    none = CliRunner().invoke(app, ["search", RARE, "--no-text", "-c", str(config_file)])
    assert "No matches" in none.output or "no matches" in none.output.lower()


def test_flib_search_without_the_key_says_so_and_searches_names(
    downloads: Path, tmp_path: Path
) -> None:
    _, config_file = _cli_world(downloads, tmp_path)
    keychain.delete(keychain.TEXT_KEY_ACCOUNT)
    result = CliRunner().invoke(app, ["search", "scan", "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert "searched names and descriptions only" in result.output
    assert "scan-0042.pdf" in result.output


def test_the_mcp_search_never_matches_the_text(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "a.pdf", [RARE])
    file_into(downloads, cfg, {})
    with Store.open(cfg.database) as store:
        assert search(store, RARE) == []  # what the MCP tools call: no ``inside``


def test_inspect_status_and_check_config_give_numbers_only(downloads: Path, tmp_path: Path) -> None:
    cfg, config_file = _cli_world(downloads, tmp_path)
    path = row_for(cfg, "scan-0042.pdf").current_path
    shown = CliRunner().invoke(app, ["inspect", str(path), "-c", str(config_file)])
    assert "text index: 6 of 6 pages" in shown.output, shown.output
    status = CliRunner().invoke(app, ["status", "-c", str(config_file)])
    assert "Search inside files: 1 file indexed" in status.output, status.output
    check = CliRunner().invoke(app, ["check-config", "-c", str(config_file)])
    assert "search inside files: on" in check.output and "in the Keychain" in check.output
    for output in (shown.output, status.output, check.output):
        assert RARE not in output


# --- flib reindex ------------------------------------------------------------------------------


class NoProvider(FakeProvider):
    def classify(self, context: Any, rules: Any) -> Classification:
        raise AssertionError("flib reindex must never call a provider")


def test_reindex_reads_filed_files_resumably_without_a_provider(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = fake_config(downloads)
    for i in range(3):
        pdf(downloads, f"old-{i}.pdf", [f"{RARE} number {i}"])
    file_into(downloads, plain, {})
    monkeypatch.setattr("file_librarian.cli.get_provider", lambda *a, **k: NoProvider())
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    runner = CliRunner()
    sim = runner.invoke(app, ["reindex", "--simulate", "-c", str(config_file)])
    assert "3 files to read" in sim.output, sim.output
    first = runner.invoke(app, ["reindex", "--limit", "1", "-c", str(config_file)])
    assert first.exit_code == 0, first.output
    assert "Indexed the text of 1 file" in first.output
    assert "2 files are left for later" in first.output
    second = runner.invoke(app, ["reindex", "-c", str(config_file)])
    assert "Indexed the text of 2 files" in second.output, second.output
    again = runner.invoke(app, ["reindex", "-c", str(config_file)])
    assert "Indexed the text of 0 files" in again.output
    cfg = text_config(downloads)
    assert len(found(cfg, RARE)) == 3


def test_reindex_never_reads_a_file_only_in_icloud_nor_a_changed_one(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests._helpers import mark_cloud_only

    plain = fake_config(downloads)
    pdf(downloads, "cloud.pdf", [RARE])
    pdf(downloads, "changed.pdf", [f"{RARE} changed"])
    file_into(downloads, plain, {})
    changed = row_for(plain, "changed.pdf").current_path
    make_pages_pdf(changed, ["different now"])
    mark_cloud_only(monkeypatch, row_for(plain, "cloud.pdf").current_path)
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    result = CliRunner().invoke(app, ["reindex", "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert "1 file exists only in iCloud" in result.output
    assert "1 file changed since it was filed" in result.output
    assert states(plain) == {"changed.pdf": ("unreadable", "changed")}


def test_forget_text_leaves_nothing(downloads: Path, tmp_path: Path) -> None:
    cfg, config_file = _cli_world(downloads, tmp_path)
    token = marker(cfg).marker.exact(RARE)
    # FTS5 may store a term after the leading characters it shares with the one before.
    assert token[2:].encode() in db_bytes(cfg)
    result = CliRunner().invoke(app, ["reindex", "--forget-text", "-c", str(config_file)])
    assert result.exit_code == 0, result.output
    assert "Deleted the text index (1 file)" in result.output
    assert keychain.read(keychain.TEXT_KEY_ACCOUNT) is None
    data = db_bytes(cfg)
    assert token[2:].encode() not in data
    with sqlite3.connect(cfg.database) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert "text_marks" not in tables
    wal = Path(str(cfg.database) + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0


def test_a_run_also_reads_older_files_for_backfill_seconds(downloads: Path) -> None:
    pdf(downloads, "old.pdf", [f"{RARE} old"])
    file_into(downloads, fake_config(downloads), {})
    pdf(downloads, "new.pdf", [f"{RARE} new"])
    outcome = file_into(downloads, text_config(downloads, backfill_seconds=60), {})
    assert outcome.text is not None and outcome.text.indexed == 2 and outcome.text.pending == 0
    assert sorted(found(text_config(downloads), RARE)) == ["new.pdf", "old.pdf"]


def test_an_old_sqlite_skips_indexing_and_check_config_says_so(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(textindex, "supported", lambda: "SQLite 3.31.1 is too old")
    pdf(downloads, "a.pdf", [RARE])
    outcome = file_into(downloads, text_config(downloads), {})
    assert outcome.report is not None and outcome.report.moved == 1
    assert outcome.text is not None and outcome.text.skipped == "sqlite"
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    check = CliRunner().invoke(app, ["check-config", "-c", str(config_file)])
    assert "search inside files cannot work here: SQLite 3.31.1 is too old" in check.output


def test_reindex_without_ocr_leaves_images_for_later_and_minutes_stop_it(
    downloads: Path, tmp_path: Path
) -> None:
    make_old(make_scan(downloads / "receipt.png", f"Recibo {RARE} pago\n" * 30))
    pdf(downloads, "a.pdf", [f"{RARE} a"])
    file_into(downloads, fake_config(downloads), {})
    config_file = write_config(tmp_path, downloads, extra="search: {text: {enabled: true}}\n")
    runner = CliRunner()
    first = runner.invoke(app, ["reindex", "--no-ocr", "-c", str(config_file)])
    assert "Indexed the text of 1 file" in first.output, first.output
    assert "1 file is left for later" in first.output
    stopped = runner.invoke(app, ["reindex", "--minutes", "0.1", "-c", str(config_file)])
    assert stopped.exit_code == 0, stopped.output
    assert sorted(found(text_config(downloads), RARE)) == ["a.pdf", "receipt.png"]


def test_reindex_refuses_when_text_search_is_off(downloads: Path, tmp_path: Path) -> None:
    config_file = write_config(tmp_path, downloads)
    result = CliRunner().invoke(app, ["reindex", "-c", str(config_file)])
    assert result.exit_code == 1
    assert "search inside files is off" in result.output


def test_the_parts_of_each_format(tmp_path: Path) -> None:
    on = fake_config(search={"text": {"enabled": True}})
    deck = make_pptx(tmp_path / "deck.pptx", ["Alpha slide", "Bravo slide", "Charlie slide"])
    notes = put(tmp_path, "notes.md", ("\n\n" + "plain line\n" * 120).encode())
    paper = make_docx(tmp_path / "paper.docx", ["Paragraph " * 400, "Closing words"])
    parts: dict[str, list[tuple[str, int]]] = {}
    for path in (deck, notes, paper):
        found_parts = context_for(path, on).indexable
        assert found_parts is not None
        parts[path.name] = [(k, n) for k, n, _ in textindex.unpack(found_parts)]
    assert parts["deck.pptx"] == [("slide", 1), ("slide", 2), ("slide", 3)]
    assert parts["notes.md"] == [("line", 3), ("line", 53), ("line", 103)]
    assert parts["paper.docx"] == [("part", 1), ("part", 2)]
