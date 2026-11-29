"""No English in the Portuguese interface (#126).

Every page a person can reach, rendered by the server for a library whose
configuration says ``language: pt-BR``: the pages of the menu, Search with results,
Due in each window, the confirmations (Accept all, Undo a run, Undo a file), what
each action did (an outcome after accepting, after an undo, after Mark done), the
error pages, and the same pages before the first run. What a person reads (the
text, and the ``aria-label``, ``title`` and ``placeholder`` a screen reader or a
tooltip says) must hold none of a list of common English interface words. User
data is left out first: file names (in ``<bdi>``), commands (in ``<code>``) and
the product's name. A message created at import in English and shown with
``str()`` rather than rendered in the request's language is the kind of slip this
catches (pass 1 showed "Daily run" on the Portuguese Activity page).
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from file_librarian import pipeline
from file_librarian.config import Config, load_config
from file_librarian.models import Classification
from file_librarian.providers.fake import FakeProvider
from file_librarian.ui.server import Ui
from tests._helpers import UiClient, answer, put
from tests.unit.test_ui_review import accept_all_form, act, undo_form

ENGLISH = re.compile(
    r"\b(?:Daily run|By hand|by hand|daily run|Undo|Open|Save|Search|Review|Settings|"
    r"Activity|Cancel|Back|Accept|Move|Rename|Show|Nothing|Go to|See|Filters|"
    r"Export|Local only|End session|The|the|and|with|of|to|run|runs|files|file|"
    r"organized|failed|overdue|today|days|matches|sensitive|duplicates|category|"
    r"not set up|done|Due|Kind|Issuer|Amount|Words|confidence|in review)\b"
)
"""Common English interface words. Portuguese shares none of them as a word."""

DROP = re.compile(r"<(bdi|code|script|style)\b[^>]*>.*?</\1>", re.S)
SPOKEN = re.compile(r'(?:aria-label|title|placeholder)="([^"]*)"')
SAME = ("file-librarian", "flib", "Status", "Finder", "Keychain", "Claude Code", "Ollama")
"""Words that are the same in both languages: names."""


def readable(page: str) -> str:
    """What a person reads or hears on ``page``, user data and names left out."""
    body = page.split("<body", 1)[-1]
    spoken = " ".join(SPOKEN.findall(body))
    body = DROP.sub(" ", body)
    text = re.sub(r"<[^>]+>", " ", body) + " " + spoken
    text = html.unescape(text)
    for name in SAME:
        text = text.replace(name, " ")
    return re.sub(r"\s+", " ", text)


def english_in(page: str) -> list[str]:
    return sorted(set(ENGLISH.findall(readable(page))))


def soon(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


FILES: dict[str, Classification] = {
    "conta de luz.pdf": answer(
        "Financeiro", kind="bill", issuer="Companhia de Energia", amount="1234.56",
        currency="BRL", due_date=soon(3), description="Conta de luz",
    ),
    "conta de agua.pdf": answer(
        "Financeiro", kind="bill", issuer="Saneamento", amount="12.34", currency="USD",
        due_date=soon(-2), description="Conta de água",
    ),
    "foto um.png": answer("Imagens", confidence=0.3, description="Uma foto"),
    "foto dois.png": answer("Imagens", confidence=0.3, description="Outra foto"),
    "receita.pdf": answer("Receitas", confidence=0.9, description="Uma receita"),
    "notas.txt": answer("Outros", confidence=0.95, description="Anotações"),
}  # fmt: skip


@pytest.fixture
def served(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


def portuguese(tmp_path: Path, downloads: Path) -> tuple[Config, Path]:
    path = tmp_path / "config.yaml"
    path.write_text(
        f"language: pt-BR\ninputs: [{json.dumps(str(downloads))}]\n"
        f"output_root: {json.dumps(str(tmp_path / 'Organizado'))}\n"
        f"database: {json.dumps(str(tmp_path / 'index.db'))}\n"
        "provider: {name: fake, model: x}\n",
        encoding="utf-8",
    )
    return load_config(path), path


def start(served: list[Ui], cfg: Config, path: Path) -> UiClient:
    ui = Ui(cfg, poll_seconds=0.01, config_path=path)
    ui.start()
    served.append(ui)
    c = UiClient(ui.port, ui.host_name)
    assert c.launch(ui.launch_url).status == 303
    return c


def search(c: UiClient, **fields: Any) -> str:
    reply = c.post_form("/search", {"csrf": c.csrf("/search"), **fields})
    assert reply.status == 303, reply.status
    return c.get(reply.headers["Location"]).text


HTML = {"Accept": "text/html"}


def test_every_portuguese_page_is_in_portuguese(
    served: list[Ui], tmp_path: Path, downloads: Path
) -> None:
    cfg, path = portuguese(tmp_path, downloads)
    for name in FILES:
        put(downloads, name, name.encode())
    pipeline.run(cfg, FakeProvider(FILES, default=answer()), simulate=False)
    c = start(served, cfg, path)
    pages: dict[str, str] = {}
    for where in (
        "/status", "/review", "/search", "/activity", "/activity?days=90", "/due",
        "/due?within=3m&all=1", "/due?overdue=1", "/settings", "/settings/restore",
    ):  # fmt: skip
        reply = c.get(where)
        assert reply.status == 200, where
        pages[where] = reply.text
    pages["search results"] = search(c, q="conta")
    pages["search by filters"] = search(c, kind=["bill"], by="issuer")
    # The Status page's own words reach its script in the page's language.
    meta = re.search(r'<meta name="flib-messages" content="([^"]*)">', pages["/status"])
    assert meta is not None
    bundle = json.loads(html.unescape(meta.group(1)))
    for msg_id, text in bundle["m"].items():
        words = " ".join(text.values()) if isinstance(text, dict) else text
        words = re.sub(r"\{[a-z_]+\}|`[^`]*`", " ", words)  # placeholders and commands
        assert not ENGLISH.findall(words), (msg_id, ENGLISH.findall(words))
    # Accept all: the confirmation, then what it did.
    form = accept_all_form(c)
    group = form["g"]
    pages["accept all"] = c.get(f"/review/accept?g={group}").text
    pages["accepted"] = act(c, "/review/accept", **form).text
    run = re.search(r'href="/undo\?(run=\d+)"', pages["accepted"])
    assert run is not None
    pages["undo a run"] = c.get(f"/undo?{run.group(1)}", headers={"Referer": "/review"}).text
    pages["undone"] = act(c, "/undo", **undo_form(c, run.group(1))).text
    file = re.search(r'href="/undo\?(file=\d+)"', c.get("/review").text)
    assert file is not None
    pages["undo a file"] = c.get(f"/undo?{file.group(1)}").text
    due = c.get("/due").text
    settle = re.search(
        r'name="id" value="(\d+)"><input type="hidden" name="pin" value="(\w+)"', due
    )
    assert settle is not None
    pages["marked done"] = act(
        c, "/due/settle", id=settle.group(1), pin=settle.group(2), done="1", within="7d"
    ).text
    pages["not found"] = c.get("/nada-aqui", headers=HTML).text
    pages["bad address"] = c.get("/due?within=9y", headers=HTML).text
    for where, page in pages.items():
        assert 'lang="pt-BR"' in page, where
        assert english_in(page) == [], (where, english_in(page))


def test_every_portuguese_page_before_the_first_run(
    served: list[Ui], tmp_path: Path, downloads: Path
) -> None:
    cfg, path = portuguese(tmp_path, downloads)
    c = start(served, cfg, path)
    for where in ("/status", "/review", "/search", "/activity", "/due", "/settings"):
        page = c.get(where).text
        assert english_in(page) == [], (where, english_in(page))
    assert not cfg.database.exists()


def test_the_check_catches_english() -> None:
    """The list finds what slipped through before, and leaves names and data alone."""
    page = (
        "<body><h3>12:30 · Daily run</h3><bdi>the file.pdf</bdi>"
        '<code>flib run</code><a aria-label="Open: x">Abrir</a></body>'
    )
    assert english_in(page) == ["Daily run", "Open"]
    assert english_in("<body><p>Mostrar no Finder</p><bdi>Review notes.txt</bdi></body>") == []
