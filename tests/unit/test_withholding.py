"""What is withheld from the provider, and how download URLs leave (security audit M2-M4).

Folder units and archives answer to the sensitive names like single files do,
``never_send`` holds for units, download URLs lose what makes them credentials,
and passwords written in other languages are found. Every name is invented.
"""

from __future__ import annotations

import io
import json
import plistlib
import zipfile
from pathlib import Path

import pytest

from file_librarian import pipeline
from file_librarian.db.store import URL_CLEANING_KEY, Store
from file_librarian.privacy import safe_url, url_origin
from file_librarian.providers.fake import FakeProvider
from file_librarian.providers.prompt import user_message
from file_librarian.sensitive import find_secrets
from tests._helpers import answer, context_for, fake_config, make_eml, put, write_xattr

WHERE_FROMS = "com.apple.metadata:kMDItemWhereFroms"
SIGNATURE = "ab" * 32
PRESIGNED = (
    "https://bucket.example-storage.com/statement.pdf?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-Credential=ASIAEXAMPLEEXAMPLE00%2F20261129%2Fus-east-1%2Fs3%2Faws4_request"
    "&X-Amz-Security-Token=FwoGZXIvYXdzEXAMPLETOKEN&X-Amz-Signature=" + SIGNATURE
)


def downloaded_from(path: Path, *urls: str) -> Path:
    write_xattr(path, WHERE_FROMS, plistlib.dumps(list(urls), fmt=plistlib.FMT_BINARY))
    return path


# --- Download URLs (M2) ----------------------------------------------------------------


def test_a_never_send_file_sends_the_host_of_its_url_only(downloads: Path) -> None:
    cfg = fake_config(downloads, never_send=["*.pdf"])
    path = downloaded_from(put(downloads, "statement.pdf", b"%PDF-1.4 not really"), PRESIGNED)
    ctx = context_for(path, cfg)
    assert not ctx.sensitive and ctx.text is None
    message = user_message(ctx)
    assert '"https://bucket.example-storage.com"' in message
    assert "statement.pdf?" not in message and SIGNATURE not in message
    assert "FwoGZXIvYXdzEXAMPLETOKEN" not in message


def test_every_url_loses_its_query_and_identifiers(downloads: Path) -> None:
    url = "https://mail.example/u/jane.doe%40example.com/attachment?token=s3cr3tvalue#part"
    path = downloaded_from(put(downloads, "ticket.pdf", b"%PDF-1.4"), url, PRESIGNED)
    message = user_message(context_for(path))
    assert "jane.doe" not in message and "s3cr3tvalue" not in message and "#part" not in message
    assert '"https://mail.example/u/[email]/attachment"' in message
    assert '"https://bucket.example-storage.com/statement.pdf"' in message


@pytest.mark.parametrize(
    ("url", "sent"),
    [
        (PRESIGNED, "https://bucket.example-storage.com/statement.pdf"),
        ("https://user:pw@files.example.org:8443/a.pdf", "https://files.example.org:8443/a.pdf"),
        (
            "https://drive.example/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz123/view",
            "https://drive.example/file/d/[token]/view",
        ),
        ("https://x.example/dl/" + "0f" * 20 + "/x.pdf", "https://x.example/dl/[token]/x.pdf"),
        (
            "https://bank.example/statement_2026_10.pdf",
            "https://bank.example/statement_2026_10.pdf",
        ),
        (
            "https://x.example/ghp_" + "a" * 36 + "/f.zip",  # a secret in the path: replaced
            "https://x.example/ghp_[token]/f.zip",
        ),
        # Share links: the path is the key, so only the site is kept.
        ("https://www.dropbox.com/s/a1b2c3d4e5f6g7h/report.pdf?dl=0", "https://www.dropbox.com"),
        ("https://app.box.com/s/" + "k" * 32, "https://app.box.com"),
        ("https://drive.google.com/file/d/abc/view", "https://drive.google.com"),
        # Single-case runs of 20 or more, mixed-case runs of 12 or more, parameters.
        (
            "https://files.example/s/abcdefghijklmnopqrstuvwxyz012345/x.pdf",
            "https://files.example/s/[token]/x.pdf",
        ),
        ("https://files.example/AbCdEf123456/f.pdf", "https://files.example/[token]/f.pdf"),
        ("https://files.example/d/token=abc123/f.pdf", "https://files.example/d/[token]/f.pdf"),
        # Nothing unprintable reaches the prompt or the index.
        ("https://files.example/a%1bb%0ac%E2%80%8Bd/f.pdf", "https://files.example/abcd/f.pdf"),
        ("data:text/plain,hello", None),
        ("blob:https://x.example/1234", None),
    ],
)
def test_safe_url(url: str, sent: str | None) -> None:
    assert safe_url(url) == sent
    if sent is not None:
        assert safe_url(sent) == sent  # cleaning twice changes nothing
    if sent is not None:
        assert url_origin(url) == sent.split("/", 3)[0] + "//" + sent.split("/", 3)[2]


def test_the_index_keeps_the_url_without_its_query(downloads: Path) -> None:
    cfg = fake_config(downloads)
    downloaded_from(put(downloads, "statement.pdf", b"%PDF-1.4"), PRESIGNED)
    pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
    with Store.open(cfg.database) as store:
        [stored] = [r[0] for r in store.conn.execute("SELECT source_url FROM files")]
    assert stored == "https://bucket.example-storage.com/statement.pdf"


# --- Folder units and archives (M3) ----------------------------------------------------


def test_a_folder_named_like_passwords_is_sensitive(downloads: Path) -> None:
    folder = downloads / "bank passwords"
    put(folder, "notes.txt", b"hello")
    put(folder, "photo.jpg", b"\xff\xd8")
    ctx = context_for(folder)
    assert ctx.sensitive and ctx.text is None
    assert ctx.metadata.sensitive_by == "name"


def test_never_send_holds_for_a_folder_unit(downloads: Path) -> None:
    folder = downloads / "bank statements"
    put(folder, "notes.txt", b"hello")
    ctx = context_for(folder, fake_config(downloads, never_send=["bank*"]))
    assert not ctx.sensitive
    assert ctx.text is None  # not even the names inside
    assert ctx.metadata.content == "withheld (never_send)"
    assert "notes.txt" not in user_message(ctx)


def test_every_name_in_a_folder_is_checked_not_only_those_sent(downloads: Path) -> None:
    folder = downloads / "project"
    for i in range(100):
        put(folder, f"a{i:03}.txt", b"x")
    put(folder, "zz/id_rsa", b"no key here")
    ctx = context_for(folder)
    assert ctx.sensitive
    assert ctx.metadata.sensitive == "content: holds a file named like a credential file"


def test_a_folder_inside_a_unit_counts_too(downloads: Path) -> None:
    folder = downloads / "backup"
    put(folder, "recovery codes/list.txt", b"x")
    assert context_for(folder).sensitive


def zip_of(*names: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name in names:
            zf.writestr(name, "x")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "member",
    [
        "backup/id_rsa",
        "backup/.env",
        "backup/client_secret_123456789-abcdefg.apps.googleusercontent.com.json",
        "old passwords/list.txt",
    ],
)
def test_an_archive_holding_a_credential_is_sensitive(downloads: Path, member: str) -> None:
    path = put(downloads, "backup.zip", zip_of("backup/readme.md", member))
    ctx = context_for(path)
    assert ctx.sensitive and ctx.text is None
    assert ctx.metadata.sensitive_by == "content"


def test_a_credential_past_the_names_sent_is_found(downloads: Path) -> None:
    names = [f"photos/{i:04}.jpg" for i in range(500)]
    path = put(downloads, "photos.zip", zip_of(*names, "photos/zz/.netrc"))
    assert context_for(path).sensitive


def test_an_ordinary_archive_is_listed_as_before(downloads: Path) -> None:
    path = put(downloads, "slides.zip", zip_of("deck/intro.pptx", "deck/notes.md"))
    ctx = context_for(path)
    assert not ctx.sensitive
    assert ctx.text is not None and "deck/notes.md" in ctx.text


def test_an_allowed_name_is_not_withheld_inside_an_archive(downloads: Path) -> None:
    path = put(downloads, "guide.zip", zip_of("password reset guide.pdf"))
    cfg = fake_config(downloads, sensitive={"allow_names": ["password reset guide.pdf"]})
    assert not context_for(path, cfg).sensitive


# --- Passwords in other languages (M4) --------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "senha do banco: Hunter2Hunter2",
        "Sua senha provisória: Ab123456",
        "contraseña: Hunter2Hunter2",
        "contrasena del wifi = Hunter2Hunter2",
        "Passwort: Hunter2Hunter2",
        "mot de passe du compte = Hunter2Hunter2",
        "pwd = Hunter2Hunter2",
        "pass: Hunter2Hunter2",
        "export DB_PASS=Hunter2Hunter2",
        "- user.pwd: Hunter2Hunter2",
        "PIN: 4821",
        "pin code = 482199",
        '{"senha": "Hunter2Hunter2"}',
        '{"db_pass": "Hunter2Hunter2"}',
        '{"pin": "4821"}',
    ],
)
def test_plain_passwords_in_content_are_withheld(downloads: Path, line: str) -> None:
    path = put(downloads, "anotacoes.txt", f"Lista\n{line}\n".encode())
    ctx = context_for(path)
    assert ctx.sensitive and ctx.text is None
    assert find_secrets(line) == ["password or secret assignment"] or find_secrets(line) == [
        "password or secret in JSON"
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Boarding pass: ABCD1234XY",
        "passport_number: AB1234567",
        "compass: northnorth",
        "Redefinir senha: https://bank.example/reset",
        "Esqueceu sua senha? Clique aqui: https://bank.example/x",
        "Senhas: use uma senha forte",
        "Map pin: 40.1234,-73.1234",
        "Pin: 12",
        '{"passport": "AB1234567"}',
        "Bypass: route-66-highway",
        # Measured false positives of the first version (review of #173): environment
        # variables, paths, code, counters and Portuguese prose.
        "PWD=/Users/alice/projects/app",
        "export PWD=/Users/alice/projects",
        "OLDPWD=/tmp/build123",
        "pwd: /usr/local/share/app",
        "pass_rate: 0.987654",
        "pin_count = 12345678",
        "pass_loop = 12345678",
        "- pass: completed successfully",
        "    pin = run_pin(ops, item)",
        "pass = self.value1",
        "pwd = os.getcwd()",
        "password = auth[2]",
        "pass: $HOME/secret1",
        "A senha: confidencial e intransferível.",
        "Troque sua senha: periodicamente!",
        "Senhas: guardadas no cofre",
        "senha forte = combinação…",
        "Senha: ********",
        "Redefinir senha: https://bank.example/reset1",
        '{"senha": "confidencial"}',
        '{"pass": "completed"}',
        # Without an assignment, "pass" and "PIN" are ordinary words: left alone, as
        # a boarding pass or a "PIN 1234 on the box" would otherwise be withheld.
        "PIN 4821 / pass Hunter2Hunter2",
    ],
)
def test_ordinary_words_are_not_passwords(line: str) -> None:
    assert find_secrets(line) == []


def test_urls_stored_by_an_earlier_flib_are_cleaned_once(downloads: Path) -> None:
    """Old rows and the records the journal keeps for an undo to write back (review of
    #173): the same cleaning as new ones, once, idempotent."""
    cfg = fake_config(downloads)
    downloaded_from(put(downloads, "statement.pdf", b"%PDF-1.4"), "https://bank.example/a.pdf")
    pipeline.run(cfg, FakeProvider(default=answer("Other")), simulate=False)
    raw = "https://jane:pw@bank.example/u/jane.doe@example.com/" + "Q" * 24 + "/a.pdf"
    record = json.dumps({"source_url": raw, "status": "organized"})
    with Store.open(cfg.database) as store:
        store.conn.execute("UPDATE files SET source_url = ?", (raw,))
        store.conn.execute("UPDATE operations SET pending_record = ?", (record,))
        store.conn.execute("DELETE FROM meta WHERE key = ?", (URL_CLEANING_KEY,))
    with Store.open(cfg.database) as store:  # opening it cleans them
        [stored] = [r[0] for r in store.conn.execute("SELECT source_url FROM files")]
        [(_, kept)] = store.pending_records()
        assert store.clean_stored_urls() == 0  # once
    clean = "https://bank.example/u/[email]/[token]/a.pdf"
    assert stored == clean
    assert json.loads(kept)["source_url"] == clean


def test_a_member_named_the_windows_way_is_checked_too(downloads: Path) -> None:
    path = put(downloads, "backup.zip", zip_of("backup\\keys\\id_rsa"))
    assert context_for(path).sensitive


def test_a_message_with_a_credential_attached_is_withheld(downloads: Path) -> None:
    path = make_eml(
        downloads / "keys.eml",
        "Here you go.",
        subject="the files",
        attachments={"id_rsa": b"x", "notes.txt": b"y"},
    )
    ctx = context_for(path)
    assert ctx.sensitive and ctx.text is None
    plain = make_eml(downloads / "bill.eml", attachments={"bill.pdf": b"%PDF"})
    ctx = context_for(plain)
    assert not ctx.sensitive and ctx.text is not None and "bill.pdf" in ctx.text
