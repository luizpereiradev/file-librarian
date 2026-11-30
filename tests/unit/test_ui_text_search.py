"""The Search page with search inside files (``search.text``): the same query box also
matches the words flib indexed inside files, through the command line's ``search``.

Every name and word here is made up; the Keychain is the fake one of conftest.py, and its
lock state the fake Security framework's (``FAKE_KEYCHAIN_LOCKED``).
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import i18n, keychain, pipeline, textindex
from file_librarian.cli import app
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.models import Classification
from file_librarian.providers.fake import FakeProvider
from file_librarian.search import search as cli_search
from file_librarian.ui import views
from file_librarian.ui.server import Ui
from tests._helpers import (
    FakeSecurityFramework,
    fake_config,
    make_old,
    make_pages_pdf,
    put,
    write_config,
)
from tests.unit.test_ui import (  # noqa: F401 - fixtures: every server is checked the same way
    events,
    no_hang,
    nothing_left_behind,
)
from tests.unit.test_ui_pages import search, start

RARE = "zorvanquilt"
"""A made-up word: in one document's text, another's name, and a third's name and text."""


def text_config(downloads: Path, **text: Any) -> Config:
    return fake_config(downloads, search={"text": {"enabled": True, "backfill_seconds": 0} | text})


def pdf(downloads: Path, name: str, pages: list[str]) -> Path:
    return make_old(make_pages_pdf(downloads / name, pages))


def answer(description: str = "A document.") -> Classification:
    return Classification(
        category="Finance", suggested_name="doc", description=description, confidence=0.9
    )


def run(cfg: Config) -> None:
    put(cfg.input_paths[0], "id_rsa", b"key material")  # sensitive: never listed
    outcome = pipeline.run(cfg, FakeProvider(default=answer()), simulate=False)
    assert outcome.text is not None and outcome.text.indexed >= 1


@pytest.fixture
def indexed(downloads: Path) -> Config:
    """Three files with the rare word: inside one's text (page 3), in one's name only,
    in one's name and its text."""
    cfg = text_config(downloads)
    pdf(downloads, "scan-0042.pdf", ["Cover page", "Nothing here", f"Reference {RARE} terms"])
    put(downloads, f"{RARE}-notes.txt", b"plain words only")
    pdf(downloads, f"{RARE} summary.pdf", [f"Also {RARE} here"])
    run(cfg)
    return cfg


@pytest.fixture
def serve(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


@pytest.fixture
def key_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each time the key of search inside files is read from the (fake) Keychain."""
    reads: list[str] = []
    real = keychain.read

    def counted(account: str = keychain.ACCOUNT, **kw: Any) -> str | None:
        if account == keychain.TEXT_KEY_ACCOUNT:
            reads.append(account)
        return real(account, **kw)

    monkeypatch.setattr(keychain, "read", counted)
    return reads


def find(cfg: Config, q: str, key: views.TextKey | None = None, **kw: Any) -> views.Found:
    return views.find(cfg, views.SearchForm(q=q, **kw), text_key=key or views.TextKey())


def names(found: views.Found) -> list[str]:
    return [hit.original_name for hit, _ in found.hits]


def page(cfg: Config, q: str, key: views.TextKey | None = None, **fields: str) -> str:
    form = {"q": [q]} | {k: [v] for k, v in fields.items()}
    return views.search_page(cfg, "t", form, text_key=key or views.TextKey())[1].decode()


# --- off: as before -------------------------------------------------------------------------


def test_off_the_page_is_as_before_and_reads_no_key(
    indexed: Config, key_reads: list[str], downloads: Path
) -> None:
    cfg = fake_config(downloads, database=str(indexed.database))  # search.text off
    found = find(cfg, RARE)
    assert sorted(names(found)) == [f"{RARE} summary.pdf", f"{RARE}-notes.txt"]
    assert not found.inside and found.text_note is None
    assert all(hit.matched_in == [] for hit, _ in found.hits)
    text = page(cfg, RARE)
    assert text == views.search_page(cfg, "t", {"q": [RARE]})[1].decode()  # no key at all
    assert "inside the file" not in text and "Found " not in text
    assert "scan-0042.pdf" not in text
    assert key_reads == []


def test_without_the_session_key_nothing_is_matched_inside(indexed: Config) -> None:
    found = views.find(indexed, views.SearchForm(q=RARE))
    assert "scan-0042.pdf" not in names(found) and not found.inside


# --- on: where it matched ------------------------------------------------------------------


def test_content_only_name_only_and_both_each_say_where(indexed: Config) -> None:
    found = find(indexed, RARE)
    assert found.inside and found.text_note is None and found.cut == []
    where = {hit.original_name: views.found_in(hit).text() for hit, _ in found.hits}
    assert where == {
        "scan-0042.pdf": "Found inside the file (page 3)",
        f"{RARE}-notes.txt": "Found in the name",
        f"{RARE} summary.pdf": "Found in the name and inside the file (page 1)",
    }
    text = page(indexed, RARE)
    assert "Found inside the file (page 3)" in text
    assert "Found in the name and inside the file (page 1)" in text
    assert "or inside it" in text and "words inside" in text  # the lede and the box say so
    assert "Search: 3 matches" in text
    assert "Totals include every match by name, description or tags (not inside files)" in text


def test_a_name_match_ranks_as_the_command_line_ranks_it(indexed: Config) -> None:
    found = names(find(indexed, RARE))
    with Store.open_read_only(indexed.database) as store:
        inside, why = textindex.for_search(indexed, store)
        assert inside is not None, why
        cli = [hit.original_name for hit in cli_search(store, RARE, inside=inside, limit=50)]
    assert found == cli
    assert found[-1] == "scan-0042.pdf"  # found by its text only: below the name matches


def test_a_word_split_between_the_name_and_the_text(indexed: Config) -> None:
    assert names(find(indexed, f"summary {RARE}")) == [f"{RARE} summary.pdf"]
    assert names(find(indexed, "reference")) == ["scan-0042.pdf"]


def test_no_partial_words_inside_files(indexed: Config) -> None:
    assert "scan-0042.pdf" not in names(find(indexed, RARE[:6]))


def test_more_pages_say_how_many_more(downloads: Path) -> None:
    cfg = text_config(downloads)
    pdf(downloads, "long.pdf", [f"{RARE} one", "none", f"{RARE} two", f"{RARE} three"])
    run(cfg)
    [(hit, _)] = find(cfg, RARE).hits
    assert views.found_in(hit).text() == "Found inside the file (page 1 and 2 more)"
    with i18n.using("pt-BR"):
        assert views.found_in(hit).text() == "Encontrado dentro do arquivo (página 1 e mais 2)"


def test_a_too_common_word_is_said(indexed: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(textindex, "MAX_PARTS_PER_MARK", 1)
    found = find(indexed, RARE)
    assert found.cut == [RARE]
    text = page(indexed, RARE)
    assert f"{RARE}: in too many pages to match them all" in text
    with i18n.using("pt-BR"):
        pt = page(indexed, RARE)
    assert f"{RARE}: aparece em páginas demais" in pt


# --- the key: never created, never waited for ------------------------------------------------


def test_the_key_is_read_once_per_session(indexed: Config, key_reads: list[str]) -> None:
    key = views.TextKey()
    find(indexed, RARE, key)
    find(indexed, "reference", key)
    page(indexed, RARE, key)
    assert key_reads == [keychain.TEXT_KEY_ACCOUNT]
    assert repr(key) == "<TextKey>"


def test_the_empty_form_and_filters_alone_never_read_the_key(
    indexed: Config, key_reads: list[str]
) -> None:
    key = views.TextKey()
    views.search_page(indexed, "t", None, text_key=key)
    find(indexed, "", key, categories=["Finance"])
    find(indexed, "of a", key)  # nothing that can match inside files
    assert key_reads == []


def test_a_missing_key_searches_names_and_is_never_created(
    indexed: Config, key_reads: list[str]
) -> None:
    assert keychain.delete(keychain.TEXT_KEY_ACCOUNT)
    found = find(indexed, RARE)
    assert not found.inside
    assert sorted(names(found)) == [f"{RARE} summary.pdf", f"{RARE}-notes.txt"]
    text = page(indexed, RARE)
    assert "Searched names, descriptions and tags only" in text
    assert "is not in the Keychain yet (<code>flib reindex</code> makes one)" in text
    assert "Found " not in text and "scan-0042.pdf" not in text
    assert keychain.exists(keychain.TEXT_KEY_ACCOUNT) is False  # never made by a search
    with i18n.using("pt-BR"):
        pt = page(indexed, RARE)
    assert "Busca só nos nomes, descrições e tags" in pt and "ainda não está nas Chaves" in pt


def test_a_locked_keychain_is_never_read(
    indexed: Config, key_reads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading a locked keychain would ask for its password in a dialog: the page asks
    first, with no dialog, and skips the text."""
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    key = views.TextKey()
    found = find(indexed, RARE, key)
    assert not found.inside and "scan-0042.pdf" not in names(found)
    assert "the Keychain is locked" in page(indexed, RARE, key)
    assert key_reads == []
    monkeypatch.setenv("FAKE_KEYCHAIN_STATUS", "unknown")
    monkeypatch.delenv("FAKE_KEYCHAIN_LOCKED")
    assert "without asking for its password" in page(indexed, RARE, key)
    assert key_reads == []
    monkeypatch.delenv("FAKE_KEYCHAIN_STATUS")  # unlocked: the next search reads it
    assert find(indexed, RARE, key).inside and key_reads == [keychain.TEXT_KEY_ACCOUNT]


def test_a_failed_read_is_not_tried_again(
    indexed: Config, key_reads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kw: Any) -> str | None:
        key_reads.append("refused")
        raise keychain.KeychainError("timed out")

    monkeypatch.setattr(keychain, "read", refuse)
    key = views.TextKey()
    assert "the Keychain could not be read" in page(indexed, RARE, key)
    assert "the Keychain could not be read" in page(indexed, RARE, key)
    assert key_reads == ["refused"]


def test_a_damaged_or_other_key_is_said(indexed: Config) -> None:
    keychain.write("not hex", keychain.TEXT_KEY_ACCOUNT)
    assert "is damaged" in page(indexed, RARE)
    keychain.write("ab" * textindex.KEY_BYTES, keychain.TEXT_KEY_ACCOUNT)
    key = views.TextKey()
    assert "made with another key" in page(indexed, RARE, key)
    assert key._key is None  # dropped: the next search reads the Keychain again


def test_the_key_is_read_with_a_short_timeout(
    indexed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[float] = []
    real = keychain._security

    def spy(*args: str, timeout: float = 10, **kw: Any) -> Any:
        seen.append(timeout)
        return real(*args, timeout=timeout, **kw)

    monkeypatch.setattr(keychain, "_security", spy)
    find(indexed, RARE)
    assert seen == [views.KEY_READ_TIMEOUT]


# --- read-only --------------------------------------------------------------------------------


def files_of(database: Path) -> dict[str, tuple[bytes, int] | None]:
    out: dict[str, tuple[bytes, int] | None] = {}
    for suffix in ("", "-wal"):
        path = Path(str(database) + suffix)
        out[suffix] = (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None
    return out


def test_a_search_never_writes_the_index_nor_sweeps_it(
    indexed: Config, serve: list[Ui], monkeypatch: pytest.MonkeyPatch, fake_keychain: Path
) -> None:
    """A part deleted since the last run waits in ``text_gone`` for a writer to sweep it:
    a search (page and export) leaves it there, and the files' bytes as they were."""
    with sqlite3.connect(indexed.database) as conn:
        conn.execute("INSERT INTO text_gone (part_id) VALUES (999999)")  # waits for a sweep
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c = start(serve, indexed)
    before = files_of(indexed.database)
    keys_before = fake_keychain.read_bytes()

    def no_writer(*args: Any, **kw: Any) -> Store:
        raise AssertionError("a search opened the index for writing")

    monkeypatch.setattr(Store, "open", classmethod(no_writer))
    opened: list[str] = []
    real = Store.open_read_only.__func__  # type: ignore[attr-defined]

    def read_only(cls: type[Store], path: Path) -> Store:
        store: Store = real(cls, path)
        opened.append(store.conn.execute("PRAGMA database_list").fetchone()[2])
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            store.conn.execute("DELETE FROM text_gone")  # mode=ro: no write can happen
        return store

    monkeypatch.setattr(Store, "open_read_only", classmethod(read_only))
    text = search(c, q=RARE).text
    assert "Found inside the file (page 3)" in text
    export = search(c, "/search/export", q=RARE)
    assert export.status == 200 and "scan-0042" in export.text
    assert opened and set(opened) == {str(indexed.database.resolve())}
    assert files_of(indexed.database) == before
    assert fake_keychain.read_bytes() == keys_before
    with sqlite3.connect(f"{indexed.database.resolve().as_uri()}?mode=ro", uri=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM text_gone").fetchone()[0] == 1


# --- never shown ------------------------------------------------------------------------------


def test_sensitive_and_excluded_files_never_appear(indexed: Config, downloads: Path) -> None:
    text = page(indexed, RARE)
    assert "id_rsa" not in text
    excluded = text_config(downloads, exclude=["scan-*"])  # the same index
    assert excluded.database == indexed.database
    assert "scan-0042.pdf" not in names(find(excluded, RARE))
    assert "scan-0042.pdf" not in names(find(excluded, "reference"))
    never = fake_config(
        downloads,
        database=str(indexed.database),
        search={"text": {"enabled": True}},
        never_send=["scan-*"],
    )
    assert "scan-0042.pdf" not in names(find(never, "reference"))
    with sqlite3.connect(indexed.database) as conn:
        conn.execute("UPDATE files SET status = 'sensitive' WHERE original_name = 'scan-0042.pdf'")
    found = find(indexed, "reference")
    assert found.hits == []
    assert "scan-0042" not in page(indexed, "reference")


# --- how many, and pages of results ---------------------------------------------------------


def test_content_matches_past_the_limit_list_the_best(downloads: Path, serve: list[Ui]) -> None:
    cfg = text_config(downloads)
    for i in range(23):
        pdf(downloads, f"scan-{i:04}.pdf", [f"Line {RARE} {i}"])
    run(cfg)
    found = find(cfg, RARE, limit=20)
    assert len(found.hits) == 20 and found.total is None and found.inside
    assert views._title(found, views.SearchForm(q=RARE, limit=20)) == "Search: the 20 best matches"
    with i18n.using("pt-BR"):
        title = views._title(found, views.SearchForm(q=RARE, limit=20)).text()
        assert title == "Busca: os 20 melhores resultados"
    everything = find(cfg, RARE, limit=50)
    assert len(everything.hits) == 23 and everything.total == 23
    assert names(everything)[:20] == names(found)  # the same order, the first page first
    c = start(serve, cfg)
    text = search(c, q=RARE, limit="20").text
    assert "20 matches (the most asked for)" in text
    assert len(re.findall(r"Found inside the file \(page 1\)", text)) == 20
    assert "23 matches" in search(c, q=RARE, limit="50").text


def test_the_page_in_portuguese(indexed: Config) -> None:
    with i18n.using("pt-BR"):
        pt = page(indexed, RARE)
    assert "Encontrado dentro do arquivo (página 3)" in pt
    assert "Encontrado no nome e dentro do arquivo (página 1)" in pt
    assert "Encontrado no nome</div>" in pt
    assert "ou de dentro dele" in pt and "texto do arquivo" in pt
    assert "não os de dentro dos arquivos" in pt


def test_semantic_search_also_matches_inside(downloads: Path, tmp_path: Path) -> None:
    """By meaning too, when it falls back to words: the text still matches."""
    cfg = fake_config(
        downloads,
        search={"text": {"enabled": True, "backfill_seconds": 0}, "semantic": {"enabled": True}},
    )
    pdf(downloads, "scan-0042.pdf", [f"Reference {RARE} terms"])
    run(cfg)
    found = find(cfg, RARE, semantic=True)
    assert names(found) == ["scan-0042.pdf"] and found.inside


# --- the key kept: dropped when it should be ------------------------------------------------


def reindex(downloads: Path, tmp_path: Path, *args: str) -> None:
    config_file = write_config(
        tmp_path, downloads, extra="search: {text: {enabled: true, backfill_seconds: 0}}\n"
    )
    result = CliRunner().invoke(app, ["reindex", *args, "-c", str(config_file)])
    assert result.exit_code == 0, result.output


def test_after_forget_text_and_reindex_the_next_search_works(
    indexed: Config, downloads: Path, tmp_path: Path, key_reads: list[str]
) -> None:
    """Another process forgets the index and makes it again with a new key: the key the
    page kept is no longer the index's; the same search reads the new one and matches."""
    key = views.TextKey()
    assert "scan-0042.pdf" in names(find(indexed, "reference", key))
    reindex(downloads, tmp_path, "--forget-text")
    reindex(downloads, tmp_path)
    key_reads.clear()
    text = page(indexed, "reference", key)
    assert "Found inside the file (page 3)" in text
    assert "another key" not in text
    assert key_reads == [keychain.TEXT_KEY_ACCOUNT]  # one more read, no more


def test_a_forgotten_index_stops_matching_and_drops_the_key(
    indexed: Config, downloads: Path, tmp_path: Path, serve: list[Ui]
) -> None:
    c = start(serve, indexed)
    assert "Found inside the file (page 3)" in search(c, q="reference").text
    ui = serve[-1]
    assert ui.text_key.held
    reindex(downloads, tmp_path, "--forget-text")
    text = search(c, q="reference").text
    assert "scan-0042" not in text and "Found " not in text
    assert "no file&#x27;s text is indexed yet" in text
    assert not ui.text_key.held


def test_turning_the_option_off_drops_the_key(indexed: Config, downloads: Path) -> None:
    key = views.TextKey()
    find(indexed, RARE, key)
    assert key.held
    off = fake_config(downloads)  # what Settings saves: search.text.enabled false
    assert "scan-0042.pdf" not in names(find(off, "reference", key))
    assert not key.held


def test_one_slow_failing_read_for_many_searches(
    indexed: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[float] = []

    def slow(*args: Any, **kw: Any) -> str | None:
        reads.append(time.monotonic())
        time.sleep(0.2)
        raise keychain.KeychainError("timed out")

    monkeypatch.setattr(keychain, "read", slow)
    key = views.TextKey()
    reasons: list[str] = []

    def ask() -> None:
        try:
            key()
        except textindex.KeyUnavailableError as exc:
            reasons.append(exc.reason)

    threads = [threading.Thread(target=ask) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(reads) == 1
    assert reasons == ["unreadable"] * 6


def test_only_the_keychain_whose_lock_was_checked_is_read(
    indexed: Config, monkeypatch: pytest.MonkeyPatch, fake_keychain: Path
) -> None:
    seen: list[tuple[str, ...]] = []
    real = keychain._security

    def spy(*args: str, **kw: Any) -> Any:
        seen.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(keychain, "_security", spy)
    assert find(indexed, RARE).inside
    assert seen[-1][-1] == str(fake_keychain)  # the default keychain's path, last
    monkeypatch.setenv("FAKE_KEYCHAIN_STATUS", "nopath")
    seen.clear()
    assert "without asking for its password" in page(indexed, RARE)
    assert seen == []


def test_the_default_keychain_is_released() -> None:
    FakeSecurityFramework.released.clear()
    assert keychain.default_keychain()[0] is True
    assert FakeSecurityFramework.released == [FakeSecurityFramework.REF]


def test_the_csv_says_a_word_was_cut(
    indexed: Config, serve: list[Ui], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(textindex, "MAX_PARTS_PER_MARK", 1)
    c = start(serve, indexed)
    export = search(c, "/search/export", q=RARE)
    assert export.status == 200
    last = export.text.strip().splitlines()[-1]
    assert (
        last == f"# cut: {RARE}: in too many pages to match them all; files with it may be missing."
    )


def test_duplicates_and_excluded_categories_never_match_inside(
    downloads: Path, serve: list[Ui]
) -> None:
    """A duplicate set aside is never indexed, nor a file of a category excluded from
    the index: neither matches by its text, with duplicates asked for or not."""
    cfg = text_config(downloads, exclude_categories=["Other"])
    original = pdf(downloads, "scan-0042.pdf", [f"Reference {RARE} terms"])
    put(downloads, "scan-0042 copy.pdf", original.read_bytes())
    run(cfg)
    pdf(downloads, "plan.pdf", [f"Secret {RARE} plan"])
    other = Classification(category="Other", suggested_name="p", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider({"plan.pdf": other}), simulate=False)
    with Store.open_read_only(cfg.database) as store:
        statuses = {r.original_name: r.status.value for r in store.all_files()}
    assert statuses["scan-0042 copy.pdf"] == "duplicate" and "plan.pdf" in statuses
    assert names(find(cfg, RARE, duplicates=True)) == ["scan-0042.pdf"]
    c = start(serve, cfg)
    text = search(c, q=RARE, duplicates="1").text
    assert "plan.pdf" not in text and "copy" not in text
