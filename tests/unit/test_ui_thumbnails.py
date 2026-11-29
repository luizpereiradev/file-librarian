"""The Review page's thumbnails (#155): a picture of each image or PDF in review.

The server is driven as a browser drives it (the session cookie, the exact host, the
``Sec-Fetch-*`` headers of an ``<img>``), over a real index the fake provider filled
with generated images and PDFs. Pictures are drawn by the fake qlmanage
(``tests/fake_qlmanage.py``), which writes a PNG with a text and an EXIF chunk that the
server must never pass on, and kept in a temporary folder.
"""

from __future__ import annotations

import contextlib
import dataclasses
import http.client
import io
import json
import os
import re
import struct
import subprocess
import threading
import time
import zlib
from collections.abc import Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from file_librarian import pipeline
from file_librarian.config import Config
from file_librarian.db.store import FileRow, Store
from file_librarian.evals.documents import make_png
from file_librarian.fix import fix_file
from file_librarian.models import FileStatus
from file_librarian.providers.fake import FakeProvider
from file_librarian.ui import thumbnails
from file_librarian.ui.server import CSP, Ui
from file_librarian.ui.thumbnails import BadPicture, clean_png, sniff
from tests._helpers import UiClient, UiResponse, answer, make_blank_pdf, put, wait_for
from tests.unit.test_ui import (  # noqa: F401 - fixtures: every server is checked the same way
    _Collector,
    events,
    no_hang,
    nothing_left_behind,
)
from tests.unit.test_ui_pages import assert_safe, start

UNSURE = 0.3
IMAGE_HEADERS = {
    "Accept": "image/avif,image/webp,image/png,image/*;q=0.8",
    "Sec-Fetch-Dest": "image",
    "Sec-Fetch-Mode": "no-cors",
    "Sec-Fetch-Site": "same-origin",
}
"""What a browser sends for an ``<img>`` of the page."""


def png_bytes(width: int, height: int, shade: int = 90) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    rows = b"".join(b"\0" + bytes([shade]) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def tiff_bytes(width: int, height: int, order: str = "<") -> bytes:
    """A TIFF header and one image directory saying ``width`` by ``height``."""
    mark = b"II*\x00" if order == "<" else b"MM\x00*"
    entries = (
        struct.pack(order + "HHII", 256, 4, 1, width)
        + struct.pack(order + "HHI", 257, 3, 1)
        + struct.pack(order + "HH", height, 0)
    )
    return mark + struct.pack(order + "I", 8) + struct.pack(order + "H", 2) + entries + b"\0" * 64


def pdf_bytes(tmp: Path) -> bytes:
    return make_blank_pdf(tmp / "page.pdf", 1).read_bytes()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><script>alert(1)</script>"


@pytest.fixture
def files(tmp_path: Path) -> dict[str, bytes]:
    return {
        "whiteboard.png": png_bytes(640, 480),
        "board-photo.jpg": png_bytes(300, 400, 120),  # a PNG named .jpg: still an image
        "scan.pdf": pdf_bytes(tmp_path),
        "notes.txt": b"plain words",
        "bundle.zip": b"PK\x03\x04 not really",
        "drawing.png": SVG,  # an SVG named .png
        "page.png": HTML,  # an HTML page named .png
    }


@pytest.fixture
def serve(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


def seed(downloads: Path, cfg: Config, files: dict[str, bytes]) -> None:
    for name, content in files.items():
        put(downloads, name, content)
    answers = {n: answer("Images", confidence=UNSURE, description="a picture") for n in files}
    pipeline.run(cfg, FakeProvider(answers, default=answer()), simulate=False)


@pytest.fixture
def client(serve: list[Ui], downloads: Path, cfg: Config, files: dict[str, bytes]) -> UiClient:
    seed(downloads, cfg, files)
    return start(serve, cfg)


def row(cfg: Config, original: str) -> FileRow:
    with Store.open_read_only(cfg.database) as store:
        return next(r for r in store.all_files() if r.original_name == original)


def secret(serve: list[Ui]) -> str:
    session = serve[0]._session
    assert session is not None
    return session.secret


def sources(page: str) -> dict[int, str]:
    """Each thumbnail on the page, by file id: its address."""
    found = re.findall(r'<img src="(/review/thumbnail\?id=(\d+)&amp;v=[0-9a-f]{24})"', page)
    return {int(i): src.replace("&amp;", "&") for src, i in found}


def picture(c: UiClient, src: str, **headers: str) -> UiResponse:
    return c.get(src, headers=IMAGE_HEADERS | headers)


def drawn(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def chunks(data: bytes) -> list[bytes]:
    at, kinds = 8, []
    while at < len(data):
        length = struct.unpack(">I", data[at : at + 4])[0]
        kinds.append(data[at + 4 : at + 8])
        at += 12 + length
    return kinds


def cache(cfg: Config) -> Path:
    """The cache folder of ``cfg``'s index (one per index)."""
    root = thumbnails.cache_root()
    assert root is not None
    return root / thumbnails.index_folder(cfg.database)


# --- the page ---------------------------------------------------------------------------


def test_images_and_pdfs_get_a_picture_and_everything_else_an_icon(
    client: UiClient, cfg: Config
) -> None:
    page = client.get("/review").text
    assert_safe(page)
    shown = sources(page)
    pictured = {row(cfg, n).id for n in ("whiteboard.png", "board-photo.jpg", "scan.pdf")}
    # The SVG and the HTML named .png get an <img> until they are found out (below).
    assert pictured | {row(cfg, n).id for n in ("drawing.png", "page.png")} == set(shown)
    for name in ("notes.txt", "bundle.zip"):
        assert row(cfg, name).id not in shown
    assert page.count('aria-hidden="true">') >= 7
    assert len(re.findall(r'<div class="thumb( doc)?" aria-hidden="true">', page)) == 7
    assert '<span class="ext">ZIP</span>' in page and '<span class="ext">TXT</span>' in page
    images = re.findall(r"<img src=\"/review/thumbnail[^>]*>", page)
    for img in images:
        for attribute in ('alt=""', 'width="96"', 'height="96"', 'loading="lazy"'):
            assert attribute in img
    pages = [img for img in images if 'class="page"' in img]  # a PDF shows its top
    assert len(pages) == 1 and f"id={row(cfg, 'scan.pdf').id}&" in pages[0]


def test_the_picture_is_a_new_small_png_never_the_file(
    client: UiClient, cfg: Config, files: dict[str, bytes], fake_qlmanage: Path
) -> None:
    shown = sources(client.get("/review").text)
    reply = picture(client, shown[row(cfg, "whiteboard.png").id])
    assert reply.status == 200
    assert reply.headers["Content-Type"] == "image/png"
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    assert reply.headers["Cache-Control"] == "no-store"  # never in the browser's cache
    assert reply.headers["Content-Security-Policy"] == CSP  # as strict as ever
    assert reply.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "ETag" not in reply.headers
    assert reply.body != files["whiteboard.png"]
    assert chunks(reply.body) == [b"IHDR", b"sRGB", b"IDAT", b"IEND"]  # no text, no EXIF
    width, height = struct.unpack(">II", reply.body[16:24])
    assert (width, height) == (256, 192)
    (call,) = drawn(fake_qlmanage)
    assert call[:7] == ["-x", "-t", "-s", "256", "-c", "public.png", "-o"]
    assert Path(call[-1]).name == "source.png"  # a private copy, never the file itself
    assert not Path(call[-1]).parent.exists()  # and gone once drawn
    # A PNG named .jpg is drawn as what it is; the PDF's first page as a PDF.
    assert picture(client, shown[row(cfg, "board-photo.jpg").id]).status == 200
    assert picture(client, shown[row(cfg, "scan.pdf").id]).status == 200
    assert [c[5] for c in drawn(fake_qlmanage)][1:] == ["public.png", "com.adobe.pdf"]


def test_a_picture_is_drawn_once_and_kept(
    client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    first = picture(client, src)
    # No validator: a conditional request gets the picture again, from the server's cache.
    again = picture(client, src, **{"If-None-Match": "*"})
    assert again.status == 200 and again.body == first.body
    assert len(drawn(fake_qlmanage)) == 1
    folder = cache(cfg)
    (kept,) = folder.glob("*.png")
    assert kept.stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o700
    assert folder.parent.stat().st_mode & 0o777 == 0o700


def test_a_new_server_serves_the_kept_picture(
    serve: list[Ui], client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    assert picture(client, src).status == 200
    serve[0].close()
    again = start(serve, cfg)
    src = sources(again.get("/review").text)[row(cfg, "whiteboard.png").id]
    assert picture(again, src).status == 200
    assert len(drawn(fake_qlmanage)) == 1


# --- who may ask ------------------------------------------------------------------------


def test_only_the_sessions_own_page_gets_a_picture(
    serve: list[Ui], client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    stranger = UiClient(client.port, client.name)
    assert picture(stranger, src).status == 404  # no session cookie
    assert stranger.get(src, headers={"Accept": "text/html"}).body == b"Not Found\n"
    # Typed or opened as an address, or loaded as anything but an image: 404.
    for headers in (
        {"Sec-Fetch-Site": "none"},
        {"Sec-Fetch-Dest": "document"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Sec-Fetch-Dest": "script"},
    ):
        assert picture(client, src, **headers).status == 404, headers
    # From another site: refused before the route (and the Strict cookie stays home).
    assert picture(client, src, **{"Sec-Fetch-Site": "cross-site"}).status == 403
    assert picture(client, src, **{"Sec-Fetch-Site": "same-site"}).status == 403
    assert picture(client, src, Origin="http://evil.example").status == 403
    assert client.get(src, headers=IMAGE_HEADERS, host="127.0.0.1").status == 421
    # A client that sends no Sec-Fetch headers still needs the cookie and the token.
    assert client.get(src).status == 200
    assert client.request("POST", src).status in (403, 404)
    assert all(c[-1].endswith("source.png") for c in drawn(fake_qlmanage))


def test_an_address_the_page_never_made_is_404(
    serve: list[Ui], client: UiClient, cfg: Config
) -> None:
    whiteboard = row(cfg, "whiteboard.png")
    src = sources(client.get("/review").text)[whiteboard.id]
    good = src.split("v=", 1)[1]
    other = thumbnails.token("another session's secret", whiteboard)
    for query in (
        "",
        f"id={whiteboard.id}",
        f"v={good}",
        f"id={whiteboard.id}&v={other}",  # another session's address
        f"id={whiteboard.id}&v={good[:-1]}",
        f"id={whiteboard.id}&v={good}0",
        f"id={whiteboard.id}&v={good}&v={good}",
        f"id={whiteboard.id}&id={whiteboard.id}&v={good}",
        f"id={whiteboard.id}&v={good}&path=/etc/passwd",
        f"id=99999&v={good}",
        f"id=-1&v={good}",
        f"id={'9' * 19}&v={good}",
        f"id=%EF%BC%91&v={good}",  # a full-width digit
        f"id={row(cfg, 'scan.pdf').id}&v={good}",  # another file's token
    ):
        assert picture(client, f"/review/thumbnail?{query}").status == 404, query
    assert picture(client, "/review/thumbnail/1").status == 404


def test_a_file_that_left_review_or_changed_gets_no_picture(
    serve: list[Ui], client: UiClient, cfg: Config
) -> None:
    shown = sources(client.get("/review").text)
    whiteboard = row(cfg, "whiteboard.png")
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, whiteboard.current_path, category="Images")
    assert picture(client, shown[whiteboard.id]).status == 404  # filed: not in review
    assert whiteboard.id not in sources(client.get("/review").text)
    # Renamed in review: the page's old address is stale, the new one works.
    photo = row(cfg, "board-photo.jpg")
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, photo.current_path, name="board-photo-renamed.jpg")
    assert picture(client, shown[photo.id]).status == 404
    assert picture(client, sources(client.get("/review").text)[photo.id]).status == 200


def test_a_file_gone_or_swapped_for_a_link_gets_no_picture(
    serve: list[Ui], client: UiClient, cfg: Config, tmp_path: Path, fake_qlmanage: Path
) -> None:
    shown = sources(client.get("/review").text)
    scan = row(cfg, "scan.pdf")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(pdf_bytes(tmp_path))
    scan.current_path.unlink()
    scan.current_path.symlink_to(outside)
    assert picture(client, shown[scan.id]).status == 404
    scan.current_path.unlink()
    assert picture(client, shown[scan.id]).status == 404
    assert drawn(fake_qlmanage) == []


def test_a_file_changed_since_it_was_indexed_is_not_drawn_nor_given_up(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    whiteboard = row(cfg, "whiteboard.png")
    src = sources(client.get("/review").text)[whiteboard.id]
    original = whiteboard.current_path.read_bytes()
    whiteboard.current_path.write_bytes(png_bytes(20, 20, 7))
    assert picture(client, src).status == 404
    assert drawn(fake_qlmanage) == []
    assert list(cache(cfg).glob("*.failed")) == []  # it may pass: not remembered
    # Not copied and hashed again on every load while it stays as it is.
    copies: list[Path] = []
    real_copy = thumbnails._copy

    def counted(path: Path, work: Path, sha256: str) -> str:
        copies.append(path)
        return real_copy(path, work, sha256)

    monkeypatch.setattr(thumbnails, "_copy", counted)
    assert picture(client, src).status == 404
    assert copies == []
    whiteboard.current_path.write_bytes(original)
    assert picture(client, src).status == 200


# --- what is never drawn ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["drawing.png", "page.png"])
def test_an_svg_or_html_named_png_is_never_drawn_nor_served(
    client: UiClient, cfg: Config, files: dict[str, bytes], fake_qlmanage: Path, name: str
) -> None:
    hostile = row(cfg, name)
    src = sources(client.get("/review").text)[hostile.id]
    reply = picture(client, src)
    assert reply.status == 404 and reply.body == b"Not Found\n"
    assert reply.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert files[name] not in reply.body
    assert drawn(fake_qlmanage) == []
    assert (cache(cfg) / f"{thumbnails.key(hostile)}.failed").exists()
    # Remembered: the page asks for nothing more, and the route tries nothing more.
    assert hostile.id not in sources(client.get("/review").text)
    assert picture(client, src).status == 404
    assert drawn(fake_qlmanage) == []


def test_a_type_outside_the_allow_list_is_404_even_with_a_good_token(
    serve: list[Ui], client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    for name in ("notes.txt", "bundle.zip"):
        target = row(cfg, name)
        assert picture(client, thumbnails.address(secret(serve), target)).status == 404, name
    assert drawn(fake_qlmanage) == []


def test_an_oversized_file_is_never_read(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    monkeypatch.setattr(thumbnails, "MAX_SOURCE_BYTES", 1000)
    whiteboard = row(cfg, "whiteboard.png")
    assert whiteboard.current_path.stat().st_size > 1000
    src = sources(client.get("/review").text)[whiteboard.id]
    assert picture(client, src).status == 404
    assert drawn(fake_qlmanage) == []
    assert (cache(cfg) / f"{thumbnails.key(whiteboard)}.failed").exists()


def test_a_sensitive_file_is_refused_even_in_review(
    serve: list[Ui], client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    whiteboard = row(cfg, "whiteboard.png")
    assert not thumbnails.withheld(whiteboard, cfg)
    for changed in (
        dataclasses.replace(whiteboard, status=FileStatus.SENSITIVE),
        dataclasses.replace(whiteboard, current_name="passwords.png"),
        dataclasses.replace(whiteboard, original_name="recovery codes.png"),
    ):
        assert thumbnails.withheld(changed, cfg), changed
    withholding = cfg.model_copy(update={"never_send": ["white*"]})
    assert thumbnails.withheld(whiteboard, withholding)
    # Through the route: a name that became sensitive is refused, and so is never_send.
    serve[0].config = withholding
    src = thumbnails.address(secret(serve), whiteboard)
    assert picture(client, src).status == 404
    serve[0].config = cfg
    with Store.open(cfg.database) as store:
        store.conn.execute(
            "UPDATE files SET current_name = 'id_rsa.png' WHERE id = ?", (whiteboard.id,)
        )
        store.conn.commit()
    assert (
        picture(client, thumbnails.address(secret(serve), row(cfg, "whiteboard.png"))).status == 404
    )
    assert drawn(fake_qlmanage) == []


# --- when Quick Look misbehaves ---------------------------------------------------------


@pytest.mark.parametrize("mode", ["silent", "fail", "huge", "garbage"])
def test_whatever_quick_look_gets_wrong_ends_in_the_icon_and_is_remembered(
    monkeypatch: pytest.MonkeyPatch,
    client: UiClient,
    cfg: Config,
    fake_qlmanage: Path,
    mode: str,
) -> None:
    monkeypatch.setenv("FAKE_QL_MODE", mode)
    whiteboard = row(cfg, "whiteboard.png")
    src = sources(client.get("/review").text)[whiteboard.id]
    assert picture(client, src).status == 404
    assert picture(client, src).status == 404
    assert len(drawn(fake_qlmanage)) == 1
    assert (cache(cfg) / f"{thumbnails.key(whiteboard)}.failed").exists()
    assert whiteboard.id not in sources(client.get("/review").text)


class Clock:
    """A clock the test moves by hand: rests and the ``QUIET`` window in real seconds of
    the code, none of the test's."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class SlowQuickLook:
    """``thumbnails.start`` in-process, for what a real qlmanage does slowly: ``timeout``
    times out at once (no real seconds), ``block`` runs until killed (or its timeout),
    ``draw`` hands over to the fake qlmanage. Nothing depends on a process starting in
    time."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.mode = "timeout"
        self.started: list[str] = []
        self.killed: list[threading.Event] = []
        self.real = thumbnails.start
        monkeypatch.setattr(thumbnails, "start", self.start)

    def start(self, argv: list[str], cwd: Path, env: dict[str, str]) -> thumbnails.Process:
        if self.mode == "draw":
            return self.real(argv, cwd, env)
        self.started.append(Path(argv[-1]).parent.name)
        killed = threading.Event()
        self.killed.append(killed)
        mode = self.mode

        class Fake:
            def wait(self, timeout: float) -> object:
                if mode == "timeout" or not killed.wait(timeout):
                    raise subprocess.TimeoutExpired("qlmanage", timeout)
                return -9

            def kill(self) -> None:
                killed.set()

        return Fake()


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> SlowQuickLook:
    return SlowQuickLook(monkeypatch)


def tries(cfg: Config, target: FileRow) -> str | None:
    path = cache(cfg) / f"{thumbnails.key(target)}.tries"
    return path.read_text() if path.exists() else None


def idle(ui: Ui) -> bool:
    """No picture is being made or waits to be."""
    pictures = ui.thumbnails
    with pictures._lock:
        return not pictures._pending


def timed_server(serve: list[Ui], cfg: Config, clock: Clock) -> UiClient:
    """A server whose thumbnails keep time by ``clock``."""
    return start(serve, cfg, pictures=thumbnails.Thumbnails(index=cfg.database, clock=clock))


def ask(c: UiClient, ui: Ui, target: FileRow) -> int:
    """Ask for ``target``'s picture and wait until the worker is done with it."""
    status = picture(c, sources(c.get("/review").text)[target.id]).status
    wait_for(lambda: idle(ui))
    return status


def failed_file(cfg: Config, target: FileRow) -> Path:
    return cache(cfg) / f"{thumbnails.key(target)}.failed"


def test_a_slow_file_is_tried_again_and_given_up_after_three_timeouts(
    serve: list[Ui], downloads: Path, cfg: Config, files: dict[str, bytes], slow: SlowQuickLook
) -> None:
    seed(downloads, cfg, files)
    clock = Clock()
    c = timed_server(serve, cfg, clock)
    whiteboard = row(cfg, "whiteboard.png")
    for attempt in ("1", "2"):  # a timeout is a try, not a verdict
        assert ask(c, serve[0], whiteboard) == 404
        assert tries(cfg, whiteboard) == attempt
        assert not failed_file(cfg, whiteboard).exists()
        assert whiteboard.id in sources(c.get("/review").text)  # still asked for
        clock.advance(thumbnails.REST + 1)  # reloaded well within QUIET: still counted
    assert ask(c, serve[0], whiteboard) == 404
    assert failed_file(cfg, whiteboard).read_bytes() == thumbnails.TIMED_OUT
    assert tries(cfg, whiteboard) is None
    clock.advance(thumbnails.REST + 1)
    assert picture(c, thumbnails.address(secret(serve), whiteboard)).status == 404
    assert len(slow.started) == 3
    assert whiteboard.id not in sources(c.get("/review").text)


def test_only_a_file_that_ran_clean_is_held_to_its_timeout(
    serve: list[Ui], downloads: Path, cfg: Config, files: dict[str, bytes], slow: SlowQuickLook
) -> None:
    # Killing qlmanage does not stop Quick Look's extension, which may keep the next
    # file from drawing in time: that next file must not pay for it. With the real
    # QUIET, through the clock.
    seed(downloads, cfg, files)
    clock = Clock()
    c = timed_server(serve, cfg, clock)
    hostile, innocent = row(cfg, "whiteboard.png"), row(cfg, "scan.pdf")
    assert ask(c, serve[0], hostile) == 404
    assert tries(cfg, hostile) == "1"  # it ran clean
    clock.advance(thumbnails.REST + 1)  # the next file starts after the rest, in QUIET
    assert ask(c, serve[0], innocent) == 404
    assert tries(cfg, innocent) is None  # not held against it
    clock.advance(thumbnails.REST + 1)
    assert ask(c, serve[0], hostile) == 404  # within QUIET of the innocent one's
    assert tries(cfg, hostile) == "1"
    clock.advance(thumbnails.QUIET + 1)
    assert ask(c, serve[0], hostile) == 404  # clean again
    assert tries(cfg, hostile) == "2"
    clock.advance(thumbnails.REST + 1)
    assert ask(c, serve[0], hostile) == 404  # its own timeout never excuses it
    assert failed_file(cfg, hostile).exists()
    assert not failed_file(cfg, innocent).exists() and tries(cfg, innocent) is None


def test_tries_are_counted_across_servers(
    serve: list[Ui], downloads: Path, cfg: Config, files: dict[str, bytes], slow: SlowQuickLook
) -> None:
    seed(downloads, cfg, files)
    whiteboard = row(cfg, "whiteboard.png")
    c = timed_server(serve, cfg, Clock())
    assert ask(c, serve[0], whiteboard) == 404
    serve[0].close()
    again = timed_server(serve, cfg, Clock())
    assert ask(again, serve[1], whiteboard) == 404
    assert tries(cfg, whiteboard) == "2"


def test_a_file_that_draws_after_a_timeout_forgets_its_tries(
    serve: list[Ui], downloads: Path, cfg: Config, files: dict[str, bytes], slow: SlowQuickLook
) -> None:
    seed(downloads, cfg, files)
    clock = Clock()
    c = timed_server(serve, cfg, clock)
    whiteboard = row(cfg, "whiteboard.png")
    assert ask(c, serve[0], whiteboard) == 404
    assert tries(cfg, whiteboard) == "1"
    slow.mode = "draw"
    clock.advance(thumbnails.REST + 1)
    assert ask(c, serve[0], whiteboard) == 200
    assert tries(cfg, whiteboard) is None


def test_a_file_given_up_for_timeouts_is_tried_again_a_day_later(tmp_path: Path) -> None:
    pictures = thumbnails.Thumbnails(tmp_path / "cache")
    folder = pictures.folder()
    assert folder is not None
    slow_one, broken = folder / f"{'a' * 64}.failed", folder / f"{'b' * 64}.failed"
    slow_one.write_bytes(thumbnails.TIMED_OUT)
    broken.write_bytes(b"")  # not a picture at all: given up for good
    assert pictures._is_failed(folder, "a" * 64) and pictures._is_failed(folder, "b" * 64)
    old = time.time() - thumbnails.TIMED_OUT_AGE - 60
    for path in (slow_one, broken):
        os.utime(path, (old, old))
    assert not pictures._is_failed(folder, "a" * 64)
    assert not slow_one.exists()
    assert pictures._is_failed(folder, "b" * 64)
    pictures.close()


def test_the_worker_rests_after_a_timeout(tmp_path: Path) -> None:
    clock = Clock()
    pictures = thumbnails.Thumbnails(tmp_path / "cache", clock=clock)
    folder = pictures.folder()
    assert folder is not None
    pictures._timed_out(folder, "a" * 64, started=clock.now)
    assert pictures._resting_until == clock.now + thumbnails.REST
    # Resting, the next drawing waits; closing ends the rest at once, and nothing starts.
    pictures.close()
    assert pictures._make(folder, "b" * 64, "0" * 64, tmp_path / "x.png") is None
    assert not list(folder.glob(".work-*"))


def test_an_image_whose_header_says_too_many_pixels_is_never_drawn(
    serve: list[Ui], downloads: Path, cfg: Config, fake_qlmanage: Path
) -> None:
    # Small on disk, huge in pixels: Quick Look would work on them past any timeout.
    header = png_bytes(1, 1)[:16] + struct.pack(">II", 26000, 26000)
    seed(
        downloads,
        cfg,
        {
            "huge.png": header + png_bytes(1, 1)[24:],
            "huge.tif": tiff_bytes(40000, 40000),
            "nosize.jpg": b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64 + b"\xff\xd9",
        },
    )
    c = start(serve, cfg)
    for name in ("huge.png", "huge.tif", "nosize.jpg"):
        target = row(cfg, name)
        assert picture(c, sources(c.get("/review").text)[target.id]).status == 404, name
        assert failed_file(cfg, target).exists(), name
    assert drawn(fake_qlmanage) == []


def test_a_request_gives_up_after_a_bounded_wait(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config, slow: SlowQuickLook
) -> None:
    slow.mode = "block"
    monkeypatch.setattr(thumbnails, "WAIT", 0.05)
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    assert picture(client, src).status == 404  # not waited for past WAIT
    assert client.get("/status").status == 200  # the server answers meanwhile


def in_background(c: UiClient, src: str) -> threading.Thread:
    """Ask for a picture from another thread; the reply (or a connection the closing
    server cut) does not matter."""

    def ask_quietly() -> None:
        with contextlib.suppress(OSError, http.client.HTTPException):
            picture(c, src)

    thread = threading.Thread(target=ask_quietly, daemon=True)
    thread.start()
    return thread


def test_closing_the_server_kills_a_drawing_in_progress(
    serve: list[Ui], client: UiClient, cfg: Config, slow: SlowQuickLook
) -> None:
    slow.mode = "block"
    whiteboard = row(cfg, "whiteboard.png")
    waiting = in_background(client, sources(client.get("/review").text)[whiteboard.id])
    wait_for(lambda: serve[0].thumbnails._process is not None)
    serve[0].close()  # nothing_left_behind: the worker thread is joined too
    waiting.join(timeout=10)
    assert slow.killed[0].is_set()
    assert not failed_file(cfg, whiteboard).exists() and tries(cfg, whiteboard) is None


def test_requests_never_wait_for_a_place_to_wait(
    serve: list[Ui], client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    pictures = serve[0].thumbnails
    for _ in range(thumbnails.MAX_WAITING):  # every place taken by requests that wait
        assert pictures._waiting.acquire(timeout=1)
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    assert picture(client, src).status == 404  # turned away at once, nothing started
    assert drawn(fake_qlmanage) == []
    for _ in range(thumbnails.MAX_WAITING):
        pictures._waiting.release()
    assert picture(client, src).status == 200


def test_a_job_nobody_waits_for_is_cancelled_before_it_starts(
    monkeypatch: pytest.MonkeyPatch,
    serve: list[Ui],
    client: UiClient,
    cfg: Config,
    slow: SlowQuickLook,
) -> None:
    slow.mode = "block"
    monkeypatch.setattr(thumbnails, "WAIT", 0.05)
    shown = sources(client.get("/review").text)
    first, second = row(cfg, "whiteboard.png"), row(cfg, "scan.pdf")
    waiting = in_background(client, shown[first.id])
    wait_for(lambda: serve[0].thumbnails._process is not None)  # the worker is busy
    assert picture(client, shown[second.id]).status == 404  # queued, then given up
    waiting.join(timeout=10)
    serve[0].close()
    assert len(slow.started) == 1  # the second never started


def test_qlmanage_gets_a_minimal_environment(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config
) -> None:
    seen: list[dict[str, str]] = []
    real = subprocess.Popen

    def spy(*args: Any, **kwargs: Any) -> Any:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        seen.append(env)
        return real(*args, **kwargs)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-for-quick-look")
    monkeypatch.setattr(subprocess, "Popen", spy)
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    assert picture(client, src).status == 200
    (env,) = seen
    assert set(env) <= {"PATH", "HOME", "TMPDIR", "FAKE_QL_LOG", "FAKE_QL_MODE"}
    assert "ANTHROPIC_API_KEY" not in env


# --- the cache --------------------------------------------------------------------------


def test_pictures_of_files_no_longer_in_review_are_removed(client: UiClient, cfg: Config) -> None:
    shown = sources(client.get("/review").text)
    whiteboard, scan = row(cfg, "whiteboard.png"), row(cfg, "scan.pdf")
    for target in (whiteboard, scan):
        assert picture(client, shown[target.id]).status == 200
    assert picture(client, shown[row(cfg, "drawing.png").id]).status == 404
    folder = cache(cfg)
    assert len(list(folder.glob("*.png"))) == 2 and len(list(folder.glob("*.failed"))) == 1
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, whiteboard.current_path, category="Images")
    client.get("/review")
    assert {p.stem for p in folder.glob("*.png")} == {thumbnails.key(scan)}
    assert len(list(folder.glob("*.failed"))) == 1  # still in review: still remembered


def test_the_cache_never_holds_more_than_its_cap(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config
) -> None:
    monkeypatch.setattr(thumbnails, "MAX_ENTRIES", 2)
    shown = sources(client.get("/review").text)
    for name in ("whiteboard.png", "board-photo.jpg", "scan.pdf"):
        assert picture(client, shown[row(cfg, name).id]).status == 200
    assert len(list(cache(cfg).iterdir())) == 2


def test_a_cache_folder_others_can_read_means_no_pictures(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    folder = cache(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)
    page = client.get("/review").text
    assert sources(page) == {}
    assert len(re.findall(r'class="thumb( doc)?"', page)) == 7  # the icons stay
    assert picture(client, thumbnails.address("x", row(cfg, "whiteboard.png"))).status == 404
    assert drawn(fake_qlmanage) == []


def test_a_server_without_a_session_page_gets_no_picture_after_it_ended(
    serve: list[Ui], client: UiClient, cfg: Config
) -> None:
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    serve[0].end_session()
    assert picture(client, src).status == 404


# --- the PNG and the first bytes --------------------------------------------------------


def test_clean_png_keeps_the_pixels_and_nothing_else(tmp_path: Path) -> None:
    source = make_png(tmp_path / "a.png", 4, 3, 50).read_bytes()
    cleaned = clean_png(source)
    assert chunks(cleaned) == [b"IHDR", b"sRGB", b"IDAT", b"IEND"]
    raw = zlib.decompress(b"".join(_bodies(cleaned, b"IDAT")))
    assert raw == zlib.decompress(b"".join(_bodies(source, b"IDAT")))


def _bodies(data: bytes, kind: bytes) -> list[bytes]:
    at, found = 8, []
    while at < len(data):
        length = struct.unpack(">I", data[at : at + 4])[0]
        if data[at + 4 : at + 8] == kind:
            found.append(data[at + 8 : at + 8 + length])
        at += 12 + length
    return found


def _png(header: bytes, *extra: tuple[bytes, bytes], pixels: bytes | None = None) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    width, height, _, colour = struct.unpack(">IIBB", header[:10])
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour, 1)
    rows = b"".join(b"\0" + b"\x01" * width * channels for _ in range(height))
    body = zlib.compress(rows if pixels is None else pixels)
    parts = [chunk(b"IHDR", header), *(chunk(k, b) for k, b in extra)]
    return b"\x89PNG\r\n\x1a\n" + b"".join(parts) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def _header(
    width: int = 4, height: int = 4, depth: int = 8, colour: int = 2, interlace: int = 0
) -> bytes:
    return struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace)


def test_clean_png_keeps_a_palette_and_its_transparency() -> None:
    data = _png(_header(colour=3), (b"PLTE", b"\x00\x00\x00\xff\xff\xff"), (b"tRNS", b"\x00"))
    assert chunks(clean_png(data)) == [b"IHDR", b"sRGB", b"PLTE", b"tRNS", b"IDAT", b"IEND"]
    grey = _png(_header(colour=0), (b"tRNS", b"\x00\x01"), (b"tEXt", b"a\0b"))
    assert chunks(clean_png(grey)) == [b"IHDR", b"sRGB", b"tRNS", b"IDAT", b"IEND"]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        SVG,
        HTML,
        b"\x89PNG\r\n\x1a\n",
        _png(_header(width=257)),
        _png(_header(height=0)),
        _png(_header(depth=16)),
        _png(_header(colour=5)),
        _png(_header(interlace=1)),
        _png(_header(colour=3)),  # a palette image without a palette
        _png(_header(colour=3), (b"PLTE", b"\x00\x00")),
        _png(_header(colour=3), (b"PLTE", b"\x00\x00\x00"), (b"tRNS", b"\x00\x00")),
        _png(_header(colour=2), (b"tRNS", b"\x00")),
        _png(_header(), (b"ABCD", b"critical and unknown")),
        _png(_header(), pixels=b"\0" * 10),  # fewer pixels than the header says
        _png(_header(), pixels=b"\0\x01\x01\x01" * 100),  # more
        _png(_header(), pixels=b"\x09" + b"\0" * 51),  # a filter that does not exist
        _png(_header())[:-12],  # no end
        _png(_header())[:40],  # cut in a chunk
        _png(_header()).replace(b"IHDR", b"IHDR", 1)[:-4] + b"\0\0\0\0",  # a bad CRC
    ],
)
def test_clean_png_refuses_anything_but_a_small_plain_png(data: bytes) -> None:
    with pytest.raises(BadPicture):
        clean_png(data)


def test_clean_png_refuses_a_bad_crc_and_a_second_header() -> None:
    good = _png(_header())
    broken = bytearray(good)
    broken[30] ^= 0xFF  # inside the header chunk's CRC
    with pytest.raises(BadPicture):
        clean_png(bytes(broken))
    twice = good[:33] + good[8:33] + good[33:]
    with pytest.raises(BadPicture):
        clean_png(twice)
    no_header = b"\x89PNG\r\n\x1a\n" + good[33:]
    with pytest.raises(BadPicture):
        clean_png(no_header)
    corrupt = _png(_header(), pixels=b"")
    corrupt = corrupt.replace(zlib.compress(b""), b"\x78\x9c\xff\xff", 1)
    with pytest.raises(BadPicture):
        clean_png(corrupt)


@pytest.mark.parametrize(
    ("head", "kind"),
    [
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, "png"),
        (b"\xff\xd8\xff\xe0" + b"\0" * 20, "jpeg"),
        (b"GIF89a" + b"\0" * 20, "gif"),
        (b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 20, "webp"),
        (b"\0\0\0\x18ftypheic" + b"\0" * 20, "heic"),
        (b"\0\0\0\x18ftypmif1" + b"\0" * 20, "heif"),
        (b"\0\0\0\x18ftypavif" + b"\0" * 20, None),
        (b"II*\0" + b"\0" * 20, "tiff"),
        (b"MM\0*" + b"\0" * 20, "tiff"),
        (b"BM" + b"\0" * 40, "bmp"),
        (b"BM", None),
        (b"%PDF-1.7\n", "pdf"),
        (b"  %PDF-1.7\n", None),
        (SVG, None),
        (HTML, None),
        (b"", None),
    ],
)
def test_sniff_reads_only_the_first_bytes(head: bytes, kind: str | None) -> None:
    assert sniff(head) == kind


def test_names_say_what_may_be_drawn_and_what_the_icon_says() -> None:
    assert thumbnails.family("a.PNG") == "image"
    assert thumbnails.family("a.pdf") == "pdf"
    for name in ("a.svg", "a.html", "a.png.html", "png", "a.", "a.txt", "a.avif"):
        assert thumbnails.family(name) is None, name
    assert thumbnails.label("a.zip") == "ZIP"
    assert thumbnails.label("a.tar.gz") == "GZ"
    for name in ("noext", "a.toolong", "a.p-q", "a.\uff50\uff44\uff46", "a."):
        assert thumbnails.label(name) is None, name


def test_without_a_private_cache_folder_there_are_no_pictures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(os, "confstr", lambda name: "")
    assert _real_cache_root() is None
    open_folder = tmp_path / "open"
    open_folder.mkdir(mode=0o755)
    open_folder.chmod(0o755)
    monkeypatch.setattr(os, "confstr", lambda name: str(open_folder))
    assert _real_cache_root() is None
    mine = tmp_path / "mine"
    mine.mkdir(mode=0o700)
    monkeypatch.setattr(os, "confstr", lambda name: str(mine))
    assert _real_cache_root() == mine / "file-librarian" / "thumbnails"
    monkeypatch.setattr(os, "confstr", lambda name: str(tmp_path / "missing"))
    assert _real_cache_root() is None

    def refuse(name: str) -> str:
        raise ValueError(name)

    monkeypatch.setattr(os, "confstr", refuse)
    assert _real_cache_root() is None
    link = tmp_path / "link"
    link.symlink_to(mine)
    assert not thumbnails._private_folder(link / "x")
    assert thumbnails.Thumbnails(open_folder / "t").folder() is None


def _real_cache_root() -> Path | None:
    """The module's own ``cache_root`` (every test sees the guard's stub)."""
    return _CACHE_ROOT()


_CACHE_ROOT = thumbnails.cache_root


# --- what the cache leaves behind ---------------------------------------------------------


def test_leftovers_of_a_crash_and_old_entries_go_on_first_use(tmp_path: Path) -> None:
    folder = tmp_path / "cache" / "thumbnails"
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.chmod(0o700)
    old = time.time() - thumbnails.LEFTOVER_SECONDS - 60
    work = folder / ".work-crashed"
    work.mkdir()
    (work / "source.png").write_bytes(b"a whole copy of a private file")
    half = folder / ".new-abc"
    half.write_bytes(b"half")
    recent = folder / ".work-drawing-now"  # another flib ui may be drawing in it
    recent.mkdir()
    stale = folder / f"{'a' * 64}.png"
    stale.write_bytes(b"old")
    fresh = folder / f"{'b' * 64}.failed"
    fresh.write_bytes(b"")
    for path in (work, half):
        os.utime(path, (old, old))
    ancient = time.time() - thumbnails.MAX_AGE - 60
    os.utime(stale, (ancient, ancient))
    pictures = thumbnails.Thumbnails(folder)
    assert pictures.folder() == folder
    assert sorted(p.name for p in folder.iterdir()) == sorted([recent.name, fresh.name])
    pictures.close()


def test_the_server_prunes_pictures_when_it_starts_and_ends(
    serve: list[Ui], client: UiClient, cfg: Config
) -> None:
    shown = sources(client.get("/review").text)
    whiteboard, scan = row(cfg, "whiteboard.png"), row(cfg, "scan.pdf")
    assert picture(client, shown[whiteboard.id]).status == 200
    assert picture(client, shown[scan.id]).status == 200
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, whiteboard.current_path, category="Images")
    serve[0].close()  # Review was not opened again: the server's end prunes
    assert {p.stem for p in cache(cfg).glob("*.png")} == {thumbnails.key(scan)}
    with Store.open(cfg.database) as store:
        fix_file(cfg, store, row(cfg, "scan.pdf").current_path, category="Images")
    again = Ui(cfg, poll_seconds=0.01)  # and so does its start
    again.start()
    serve.append(again)
    assert list(cache(cfg).glob("*.png")) == []


def test_pruning_at_start_needs_an_index_that_lists_every_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cfg: Config
) -> None:
    pictures = thumbnails.Thumbnails(tmp_path / "cache")
    folder = pictures.folder()
    assert folder is not None
    kept = folder / f"{'c' * 64}.png"
    kept.write_bytes(b"x")
    pictures.keep_in_review(cfg)  # no index yet: nothing is removed
    assert kept.exists()
    cfg.database.parent.mkdir(parents=True, exist_ok=True)
    cfg.database.write_bytes(b"not a database")
    pictures.keep_in_review(cfg)  # unreadable: nothing is removed
    assert kept.exists()


def test_a_kept_picture_is_checked_again_when_read(
    client: UiClient, cfg: Config, fake_qlmanage: Path
) -> None:
    whiteboard = row(cfg, "whiteboard.png")
    src = sources(client.get("/review").text)[whiteboard.id]
    assert picture(client, src).status == 200
    kept = cache(cfg) / f"{thumbnails.key(whiteboard)}.png"
    kept.write_bytes(thumbnails.PNG_SIGNATURE + b"<svg onload=alert(1)>")
    reply = picture(client, src)
    assert reply.status == 200 and b"<svg" not in reply.body
    assert chunks(reply.body) == [b"IHDR", b"sRGB", b"IDAT", b"IEND"]
    assert len(drawn(fake_qlmanage)) == 2  # drawn again in its place


def _jpeg(*segments: bytes, frame: bool = True) -> bytes:
    sof = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 3000, 4000) + b"\0" * 12
    return b"\xff\xd8" + b"".join(segments) + (sof if frame else b"") + b"\xff\xda\x00\x02"


def _app(size: int) -> bytes:
    return b"\xff\xe1" + struct.pack(">H", size + 2) + b"\0" * size


def _gif(screen: tuple[int, int], frame: tuple[int, int], palette: bool = True) -> bytes:
    flags = 0x80 | 0x01 if palette else 0
    head = b"GIF89a" + struct.pack("<HHBBB", *screen, flags, 0, 0)
    table = b"\0" * 12 if palette else b""
    extension = b"\x21\xf9\x04" + b"\0" * 4 + b"\x00"  # graphic control
    descriptor = b"\x2c" + struct.pack("<HHHH", 0, 0, *frame) + b"\0"
    return head + table + extension + descriptor


@pytest.mark.parametrize(
    ("data", "kind", "size"),
    [
        (png_bytes(640, 480), "png", (640, 480)),
        (b"BM" + b"\0" * 16 + struct.pack("<ii", 120, -90) + b"\0" * 20, "bmp", (120, 90)),
        (b"RIFF\0\0\0\0WEBPVP8X" + b"\0" * 8 + (99).to_bytes(3, "little") * 2, "webp", (100, 100)),
        (
            b"RIFF\0\0\0\0WEBPVP8L" + b"\0" * 5 + ((49) | (29 << 14)).to_bytes(4, "little"),
            "webp",
            (50, 30),
        ),
        (b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 10 + struct.pack("<HH", 64, 48), "webp", (64, 48)),
        (b"RIFF\0\0\0\0WEBPVP8?" + b"\0" * 20, "webp", None),
        (_jpeg(_app(100)), "jpeg", (4000, 3000)),
        (_jpeg(_app(65000), _app(65000)), "jpeg", (4000, 3000)),  # past 64 KiB of APP data
        (_jpeg(b"\xff\xff\xd0" + _app(4)), "jpeg", (4000, 3000)),  # fill byte, a marker
        (_jpeg(_app(100), frame=False), "jpeg", None),  # no frame header: refused
        (b"\xff\xd8\x00" + b"\0" * 20, "jpeg", None),
        (b"\xff\xd8\xff\xe1\x00\x01", "jpeg", None),
        (b"\xff\xd8\xff\xd9", "jpeg", None),
        (_gif((300, 200), (300, 200)), "gif", (300, 200)),
        (_gif((10, 10), (40000, 40000), palette=False), "gif", (40000, 40000)),  # the frame
        (_gif((10, 10), (5, 5))[:-11] + b"\x3b", "gif", None),  # no frame at all
        (b"GIF89a", "gif", None),
        (tiff_bytes(40000, 30000), "tiff", (40000, 30000)),
        (tiff_bytes(640, 480, ">"), "tiff", (640, 480)),
        (b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 0) + b"\0" * 8, "tiff", None),
        (b"XX*\0" + b"\0" * 20, "tiff", None),
        (b"%PDF-1.7", "pdf", None),  # not read (UNCHECKED)
    ],
)
def test_pixel_size_reads_the_images_own_headers(
    data: bytes, kind: str, size: tuple[int, int] | None
) -> None:
    assert thumbnails.pixel_size(io.BytesIO(data), kind) == size


def test_a_tiff_whose_directory_is_far_into_the_file_is_still_read() -> None:
    far = 200_000
    data = b"II*\0" + struct.pack("<I", far) + b"\0" * (far - 8)
    data += struct.pack("<H", 2) + struct.pack("<HHII", 256, 4, 1, 50000)
    data += struct.pack("<HHII", 257, 4, 1, 50000)
    assert thumbnails.pixel_size(io.BytesIO(data), "tiff") == (50000, 50000)


def test_two_indexes_keep_their_pictures_apart(tmp_path: Path) -> None:
    one = thumbnails.Thumbnails(index=tmp_path / "one.db")
    two = thumbnails.Thumbnails(index=tmp_path / "two.db")
    first, second = one.folder(), two.folder()
    assert first is not None and second is not None and first != second
    assert first.parent == second.parent  # both in the account's cache folder
    kept = second / f"{'c' * 64}.png"
    kept.write_bytes(b"x")
    one.keep_only([])  # one configuration prunes its own folder only
    assert kept.exists()
    assert thumbnails.index_folder(tmp_path / "one.db") == first.name
    assert str(tmp_path) not in first.name
    one.close()
    two.close()


def test_a_job_done_before_its_callback_is_added_does_not_deadlock(
    monkeypatch: pytest.MonkeyPatch, client: UiClient, cfg: Config
) -> None:
    # The race that hung CI: a drawing that fails at once can be done before
    # add_done_callback, which then runs the callback in the asking thread.
    class AtOnce:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def submit(self, fn: Any, *args: Any) -> Future[Any]:
            future: Future[Any] = Future()  # done before anyone adds a callback
            future.set_result(None)
            return future

        def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
            pass

    monkeypatch.setattr(thumbnails, "ThreadPoolExecutor", AtOnce)
    src = sources(client.get("/review").text)[row(cfg, "whiteboard.png").id]
    reply: list[UiResponse] = []
    thread = threading.Thread(target=lambda: reply.append(picture(client, src)), daemon=True)
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive(), "the request deadlocked"
    assert reply[0].status == 404
    assert client.get("/review").status == 200  # and the server goes on
