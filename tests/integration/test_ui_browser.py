"""``flib ui`` in a real browser (#114): a smoke test over Chrome's DevTools protocol.

Opt-in: ``FLIB_TEST_BROWSER=1 uv run pytest -m browser`` (CI runs it on macOS, whose
runner image has Chrome). It finds an installed Chrome or Chromium
(``FLIB_TEST_BROWSER_PATH`` names another), runs it headless with a throwaway
profile, and drives it like a person: the launch through the handoff file, a search
submitted by a real click (post, redirect, get; Back and Forward), the CSV export,
and End session, whose page must still get its stylesheet. Every form post goes
through the server's real origin checks, which is what unit tests with a hand-made
``Origin`` header could not show: a browser sends ``Origin: null`` under some
referrer policies. Nothing goes beyond 127.0.0.1.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import secrets
import shutil
import socket
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from file_librarian import config_edit, pipeline
from file_librarian.config import Category, Config, load_config
from file_librarian.db.store import Store
from file_librarian.providers.fake import FakeProvider
from file_librarian.ui import server as ui_server
from file_librarian.ui import settings as ui_settings
from file_librarian.ui.server import Running, Ui, write_opener
from tests._cdp import find_browser, headless
from tests._helpers import answer, put
from tests.fake_openai import LocalHTTPServer
from tests.unit.test_ui import nothing_left_behind  # noqa: F401 - no socket left behind

BROWSER = find_browser()

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        os.environ.get("FLIB_TEST_BROWSER") != "1" or BROWSER is None,
        reason="the real-browser test is opt-in: FLIB_TEST_BROWSER=1 and Chrome or Chromium",
    ),
]


def test_a_session_in_a_real_browser(
    loopback_network: None, downloads: Path, cfg: Config, tmp_path: Path
) -> None:
    assert BROWSER is not None
    put(downloads, "power bill.pdf", b"power")
    put(downloads, "water bill.pdf", b"water")
    pipeline.run(
        cfg,
        FakeProvider(
            {
                "power bill.pdf": answer(
                    "Finance", description="Power", amount="10", currency="USD"
                ),
                "water bill.pdf": answer("Finance", description="Water"),
            }
        ),
        simulate=False,
    )
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    profile = tmp_path / "profile"
    downloads_to = tmp_path / "downloaded"
    downloads_to.mkdir()
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, browser):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            browser(
                "Browser.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(downloads_to)},
            )
            # The launch: the browser opens the handoff file, which posts the token.
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            assert "Status" in tab.text()
            # A search, submitted by a click: a POST that must pass the origin checks.
            tab.goto(f"{ui.origin}/search")
            tab.evaluate("document.querySelector('input[name=q]').value = 'power'")
            tab.click("form.search button[type=submit]:not([formaction])")
            tab.wait_for(lambda: "/search?r=" in tab.url() and tab.ready())
            results = tab.url()
            assert "power" not in results  # the words stay out of the address
            assert "power bill.pdf" in tab.text() and "1 match" in tab.text()
            # Back and Forward: plain GETs, no "Confirm Form Resubmission".
            tab.back()
            tab.wait_for(lambda: tab.url().endswith("/search") and tab.ready())
            tab.forward()
            tab.wait_for(lambda: tab.url() == results and tab.ready())
            assert "power bill.pdf" in tab.text()
            # The export, from the results page.
            tab.click("button[formaction='/search/export']")
            csv = downloads_to / "flib-search.csv"
            tab.wait_for(lambda: csv.exists())
            assert "power bill.pdf" in csv.read_text(encoding="utf-8")
            # End session: the page says so, styled although the server is ending.
            tab.click("form.end button")
            tab.wait_for(lambda: "This session has ended" in tab.text() and tab.ready())
            tab.wait_for(
                lambda: bool(
                    tab.evaluate(
                        "getComputedStyle(document.body).backgroundColor !== 'rgba(0, 0, 0, 0)'"
                    )
                )
            )
        assert ui.wait(10) == "ended"
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def _opened(log: Path) -> list[list[str]]:
    """What the fake ``open`` was asked to open (conftest's ``fake_browser``)."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


DESKTOP = {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False}
"""A desktop window: the whole menu in the bar (below 960 px it folds into a disclosure)."""
WIDE = "Math.max(window.innerWidth, document.documentElement.scrollWidth) - 390"
"""How far a page reaches past a 390 px phone screen (a phone widens to fit)."""


def _history(tab: Any) -> list[str]:
    return [entry["url"] for entry in tab.call("Page.getNavigationHistory")["entries"]]


def test_a_refused_open_in_a_real_browser(
    loopback_network: None, downloads: Path, cfg: Config, tmp_path: Path, fake_browser: Path
) -> None:
    """#127: Open by a real click stays on the page and adds nothing to the history; a
    refused Open (the file went away after the page was shown) is a post, redirect,
    get, so Back and Forward reload GET pages: no "Confirm Form Resubmission", no
    entry for the form's reply, and nothing is opened, then or again."""
    assert BROWSER is not None
    put(downloads, "power bill.pdf", b"power")
    pipeline.run(cfg, FakeProvider({"power bill.pdf": answer("Finance")}), simulate=False)
    filed = cfg.output_root / "Finance" / "power bill.pdf"
    assert filed.exists()
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.goto(f"{ui.origin}/search")
            tab.evaluate("document.querySelector('input[name=q]').value = 'power'")
            tab.click("form.search button[type=submit]:not([formaction])")
            tab.wait_for(lambda: "/search?r=" in tab.url() and tab.ready())
            results = tab.url()
            before = _history(tab)
            # Open, asked: 204, the browser stays where it was.
            tab.click("form[action='/files/open'] button")
            tab.wait_for(lambda: len(_opened(fake_browser)) == 1)
            assert _opened(fake_browser) == [["--", str(filed)]]
            assert tab.url() == results and _history(tab) == before
            # The file goes away; the page still shows its button. Refused: the browser
            # lands on a GET of the same search, which says why.
            filed.unlink()
            tab.click("form[action='/files/open'] button")
            tab.wait_for(lambda: "&n=" in tab.url() and tab.ready())
            refused = tab.url()
            assert refused.startswith(results + "&n=")
            assert "no longer where the index says" in tab.text()
            assert "power bill.pdf" in tab.text()  # the same results, under the notice
            # Back and Forward: plain GETs of pages, never the form's reply.
            tab.back()
            tab.wait_for(lambda: tab.url() == results and tab.ready())
            assert "power bill.pdf" in tab.text()
            tab.forward()
            tab.wait_for(lambda: tab.url() == refused and tab.ready())
            assert "no longer where the index says" in tab.text()
            tab.reload()
            tab.wait_for(lambda: tab.url() == refused and tab.ready())
            assert "no longer where the index says" in tab.text()
            assert not any("/files/" in url for url in _history(tab))
            assert "Confirm Form Resubmission" not in tab.text()
        assert _opened(fake_browser) == [["--", str(filed)]]  # the first, asked one only
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def test_before_the_link_and_after_a_theft_in_a_real_browser(
    loopback_network: None, cfg: Config, tmp_path: Path
) -> None:
    """#127: a browser that reaches the server before the launch link was opened is told
    so (not "ended"). After a theft of the link, the rightful tab's next page says why
    the session ended, styled, instead of "connection refused"; the thief gets that page
    and no cookie."""
    assert BROWSER is not None
    ui = Ui(cfg, poll_seconds=0.05, stolen_linger=30.0)  # ended below; a failure bound
    ui.start()
    profile = tmp_path / "profile"
    styled = "getComputedStyle(document.body).backgroundColor !== 'rgba(0, 0, 0, 0)'"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            phone = {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True}
            tab.call("Emulation.setDeviceMetricsOverride", phone)
            tab.goto(f"{ui.origin}/status")
            assert "This session has not started yet" in tab.text()
            assert "has ended" not in tab.text()
            tab.wait_for(lambda: bool(tab.evaluate(styled)))
            assert tab.evaluate(WIDE) <= 0  # nothing scrolls sideways at 390 px
            # The launch still works: that visit used nothing.
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            # Someone else opens the used link: a client without the session.
            split = urlsplit(ui.launch_url)
            conn = http.client.HTTPConnection("127.0.0.1", ui.port, timeout=10)
            try:
                conn.request(
                    "GET",
                    f"{split.path}?{split.query}",
                    headers={"Host": f"{ui.host_name}:{ui.port}", "Accept": "text/html"},
                )
                reply = conn.getresponse()
                body = reply.read().decode()
            finally:
                conn.close()
            assert reply.status == 403 and reply.getheader("Set-Cookie") is None
            assert "ended because its link was opened twice" in body
            # The rightful tab, on its next click (on a phone, in the folded menu): told
            # why, styled.
            tab.click("details.menu > summary")
            tab.click("nav.pages-menu a[href='/search']")
            tab.wait_for(lambda: "opened twice" in tab.text() and tab.ready())
            tab.wait_for(lambda: bool(tab.evaluate(styled)))
            assert tab.evaluate(WIDE) <= 0
            assert "Search" not in tab.evaluate("document.title")
            assert ui.wait(0) is None and not ui.live()
        ui.stop("signal")
        assert ui.wait(10) == "stolen"
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def test_review_and_undo_in_a_real_browser(
    loopback_network: None, downloads: Path, cfg: Config, tmp_path: Path
) -> None:
    """Accept a file by a real click (#115): it moves on disk; Back and Forward are
    plain GETs that do nothing again; Undo, confirmed by a click, puts it back."""
    assert BROWSER is not None
    put(downloads, "shot.png", b"pixels")
    put(downloads, "other.png", b"more pixels")
    unsure = answer("Images", confidence=0.3)
    pipeline.run(cfg, FakeProvider({"shot.png": unsure, "other.png": unsure}), simulate=False)
    in_review = cfg.output_root / cfg.review_folder / "shot.png"
    filed = cfg.output_root / "Images" / "shot.png"
    assert in_review.exists()
    with Store.open(cfg.database) as store:
        shot = store.file_by_current_path(in_review).id  # type: ignore[union-attr]
    # A category with the longest name a configuration takes (64 characters): its chip
    # on Search must wrap, not widen the page (#117 browser testing).
    long_name = Category(name=("Householdstatements" * 4)[:64])  # one word: it must break
    assert len(long_name.name) == 64
    cfg = cfg.model_copy(update={"categories": [*cfg.categories, long_name]})
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.goto(f"{ui.origin}/review")
            assert "where these 2 files go" in tab.text()
            # Accept, by a click on the first file's button: post, redirect, get.
            tab.click(f"form[action='/review/file']:has(input[name=id][value='{shot}']) button")
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())
            after = tab.url()
            assert "is now in Images." in tab.text()
            assert filed.read_bytes() == b"pixels" and not in_review.exists()
            # Back and Forward: no resubmission, nothing moves again.
            tab.back()
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/review" and tab.ready())
            # (the page may come back as it was shown; its forms carry the pin, so a
            # second click on that old Accept would be refused, not repeated)
            assert "in review" in tab.text() and filed.read_bytes() == b"pixels"
            tab.forward()
            tab.wait_for(lambda: tab.url() == after and tab.ready())
            assert filed.read_bytes() == b"pixels"
            # Undo: the confirmation page (a GET), then a click.
            tab.click(".outcome a")
            tab.wait_for(lambda: "/undo?run=" in tab.url() and tab.ready())
            assert "shot.png" in tab.text() and filed.exists()  # nothing undone yet
            # The confirmation is a dialog over the page it came from: the focus is on
            # it; Tab never reaches the page underneath, nor does a click.
            # (autofocus runs after the page is drawn: wait for it, never race it)
            tab.wait_for(lambda: tab.evaluate("document.activeElement.className") == "dialog")
            assert tab.evaluate("document.querySelector('.behind h1').textContent") == "Review"
            for _ in range(8):
                for kind in ("keyDown", "keyUp"):
                    tab.call(
                        "Input.dispatchKeyEvent",
                        {"type": kind, "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9},
                    )
                assert tab.evaluate("!document.activeElement.closest('.behind')")
            hit = (
                "document.elementFromPoint(10, innerHeight - 10)"
                ".closest('.behind, .layer').className"
            )
            assert tab.evaluate(hit) == "layer"
            tab.click("form.confirm button")
            # back where it started, Review, with what it did on top
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())
            assert "shot.png is back in review." in tab.text()
            assert in_review.read_bytes() == b"pixels" and not filed.exists()
            tab.reload()
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())
            assert in_review.exists() and not filed.exists()
            # At 390 px no page scrolls sideways, and every menu item is in view.
            tab.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True},
            )
            for page in (
                "status",
                "review",
                "search",
                "activity",
                "settings",
                f"undo?file={shot}",
            ):
                tab.goto(f"{ui.origin}/{page}")
                # A phone widens its layout to fit what overflows: measure against 390.
                wide = tab.evaluate(
                    "Math.max(window.innerWidth, document.documentElement.scrollWidth) - 390"
                )
                assert wide <= 0, (page, wide)
                # One row of bar: the name, and the menu folded into a button.
                bar = tab.evaluate("document.querySelector('header.top').offsetHeight")
                assert bar <= 57, (page, bar)
                assert tab.evaluate("document.querySelector('.brand span').offsetWidth") > 0
                tab.click("details.menu > summary")
                items = tab.evaluate(
                    "[...document.querySelectorAll('nav.pages-menu > a, .menu-panel button')]"
                    ".map(e => e.getBoundingClientRect())"
                    ".map(r => [r.left, r.right, r.width])"
                )
                assert len(items) == 6, (page, items)  # five pages and End session
                assert all(w > 0 and left >= 0 and right <= 390 for left, right, w in items)
            # A page from the menu (still open from the last page), by a click.
            tab.click("nav.pages-menu a[href='/activity']")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/activity" and tab.ready())
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def test_settings_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path, fake_launchd: Path
) -> None:
    """One Save for the page (#117): two sections changed by real clicks, one Save, both
    in the file on disk (with their comments) in one write; Back and Forward change
    nothing again; Restore, confirmed by a click, puts both back byte for byte; Enter
    in a text field submits that one Save; at 390 px the Save bar covers no field."""
    assert BROWSER is not None
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider: {name: fake, model: x}\n"
        "vision:\n  enabled: false  # images stay here\n",
        encoding="utf-8",
    )
    original = path.read_bytes()
    ui = Ui(load_config(path), poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.click("nav a[href='/settings']")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/settings" and tab.ready())
            # Two sections changed by clicks, then the page's one Save.
            tab.click("#s-reading input[name=vision]")
            tab.click("#s-inputs input[name=duplicates][value=leave]")
            tab.click(".save-bar button[type=submit]")
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            after = tab.url()
            assert "Saved." in tab.text() and "off → on" in tab.text()
            text = path.read_text(encoding="utf-8")
            assert "  enabled: true  # images stay here" in text
            assert load_config(path).duplicates == "leave"
            changed = path.read_bytes()
            assert len(config_edit.backups(path)) == 1  # one write for both
            # Back and Forward: plain GETs, nothing written again.
            tab.back()
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/settings" and tab.ready())
            tab.forward()
            tab.wait_for(lambda: tab.url() == after and tab.ready())
            assert path.read_bytes() == changed and len(config_edit.backups(path)) == 1
            # Restore: the confirmation page (a GET), then a click: both changes go back.
            tab.click(".outcome a[href='/settings/restore']")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/settings/restore" and tab.ready())
            assert "on → off" in tab.text() and path.read_bytes() == changed
            tab.click("form.confirm button")
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert "The previous settings are back" in tab.text()
            assert path.read_bytes() == original
            tab.reload()
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert path.read_bytes() == original
            # Enter in a text field submits the one Save, never an action's form.
            tab.goto(f"{ui.origin}/settings")
            tab.evaluate(
                "(() => { const f = document.querySelector('input[name=per_run]');"
                " f.value = '2'; f.focus(); })()"
            )
            for kind in ("keyDown", "keyUp"):
                tab.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": kind,
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        **({"text": "\r"} if kind == "keyDown" else {}),
                    },
                )
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert "Saved." in tab.text()
            assert load_config(path).limits.max_cost_usd_per_run == 2.0
            assert load_config(path).duplicates == "move"  # nothing else changed
            # At 390 px neither page scrolls sideways, and at the end of the page the
            # Save bar sits below the last field instead of over it.
            tab.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True},
            )
            for page in ("settings", "settings/restore"):
                tab.goto(f"{ui.origin}/{page}")
                wide = tab.evaluate(
                    "Math.max(window.innerWidth, document.documentElement.scrollWidth) - 390"
                )
                assert wide <= 0, (page, wide)
            tab.goto(f"{ui.origin}/settings")
            tab.click("#s-reading input[name=vision]")  # the bar slides in
            tab.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            tab.settled()
            gap = tab.evaluate(
                "(() => { const form = document.getElementById('settings');"
                " const fields = [...form.querySelectorAll('input:not([type=hidden]), select')]"
                ".filter(e => e.getBoundingClientRect().height > 0);"
                " const last = fields[fields.length - 1].getBoundingClientRect();"
                " const bar = form.querySelector('.save-bar').getBoundingClientRect();"
                " return bar.top - last.bottom; })()"
            )
            assert gap >= 0, gap
            on_screen = tab.evaluate(
                "(() => { const r = document.querySelector('.save-bar button')"
                ".getBoundingClientRect(); return r.bottom <= window.innerHeight; })()"
            )
            assert on_screen  # the Save is reachable without scrolling to it
    finally:
        ui.close()


RECORD_VIOLATIONS = """
window.__violations = [];
document.addEventListener("securitypolicyviolation", (e) => {
  window.__violations.push(e.violatedDirective + " " + e.blockedURI);
});
"""
"""Injected by the test (DevTools), not by the page: what the CSP refused on the page."""


def _state(tab: Any) -> tuple[str, str, list[str]]:
    """The Save bar's words, its state class, and the sections marked as changed."""
    return (
        str(tab.evaluate("document.getElementById('save-state').textContent")),
        str(tab.evaluate("document.querySelector('.save-bar').className")),
        list(
            tab.evaluate(
                "[...document.querySelectorAll('nav.toc a')]"
                ".filter(a => a.querySelector('.changed-mark'))"
                ".map(a => a.getAttribute('href') + '|' + a.textContent)"
            )
        ),
    )


def test_unsaved_changes_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path, fake_launchd: Path
) -> None:
    """settings.js (#117): a changed field shows the unsaved state, in words and on its
    section; changing it back is clean; Discard is clean with the values restored;
    leaving asks first; Save leaves without asking and comes back clean. No CSP
    violation, no console error. With scripting disabled the page still saves two
    sections in one go."""
    assert BROWSER is not None
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider: {name: fake, model: x}\n"
        "vision:\n  enabled: false  # images stay here\n",
        encoding="utf-8",
    )
    ui = Ui(load_config(path), poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Log.enable")
            tab.call("Page.addScriptToEvaluateOnNewDocument", {"source": RECORD_VIOLATIONS})
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.goto(f"{ui.origin}/settings")
            clean, bar, marked = _state(tab)
            assert clean == "" and "is-clean" in bar  # nothing to say: the bar is hidden
            assert marked == []
            # A field changed: said, marked, Save filled.
            tab.click("#s-reading input[name=vision]")
            words, bar, marked = _state(tab)
            assert words == "1 unsaved change in What flib reads and sends" and "is-dirty" in bar
            assert marked == ["#s-reading|What flib reads and sends (changed)"]
            # Changed back: clean again.
            tab.click("#s-reading input[name=vision]")
            assert _state(tab)[0] == clean and _state(tab)[2] == []
            # Two sections, then Discard: clean, the values as served.
            tab.click("#s-reading input[name=vision]")
            tab.click("#s-inputs input[name=duplicates][value=leave]")
            assert _state(tab)[0] == "2 unsaved changes"
            tab.click(".save-bar button[type=reset]")
            tab.wait_for(lambda: _state(tab)[0] == clean)
            assert tab.evaluate("document.querySelector('input[name=vision]').checked") is False
            assert tab.evaluate(
                "document.querySelector('input[name=duplicates][value=move]').checked"
            )
            # Leaving with a change asks first; staying keeps the page and the change.
            tab.click("#s-reading input[name=vision]")
            before = len(tab.events)
            # The click waits for the dialog it opens: it runs beside the test.
            leaving = threading.Thread(target=tab.click, args=("nav.pages a[href='/status']",))
            leaving.start()
            tab.wait_for(
                lambda: any(
                    m == "Page.javascriptDialogOpening" and p.get("type") == "beforeunload"
                    for m, p in tab.events[before:]
                )
            )
            tab.call("Page.handleJavaScriptDialog", {"accept": False})
            leaving.join(10)
            assert tab.url() == f"{ui.origin}/settings"
            assert _state(tab)[0] == "1 unsaved change in What flib reads and sends"
            # Save: no question, and the page comes back clean.
            before = len(tab.events)
            tab.click(".save-bar button[type=submit]")
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert not any(m == "Page.javascriptDialogOpening" for m, _ in tab.events[before:])
            assert "Saved." in tab.text() and _state(tab)[0] == clean
            assert load_config(path).vision.enabled
            # Nothing refused by the CSP, nothing logged as an error.
            assert tab.evaluate("window.__violations") == []
            errors = [
                (m, p)
                for m, p in tab.events
                if m == "Runtime.exceptionThrown"
                or (m == "Runtime.consoleAPICalled" and p.get("type") == "error")
                or (m == "Log.entryAdded" and p.get("entry", {}).get("level") == "error")
            ]
            assert errors == [], errors
            # Scripting disabled: the page is the same form, and saves two sections at once.
            tab.call("Emulation.setScriptExecutionDisabled", {"value": True})
            tab.goto(f"{ui.origin}/settings")
            assert tab.evaluate("1 + 1") == 2  # DevTools still evaluates; the page does not
            tab.click("#s-reading input[name=ocr]")
            tab.click("#s-inputs input[name=duplicates][value=leave]")
            tab.click(".save-bar button[type=submit]")
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            saved = load_config(path)
            assert not saved.ocr.enabled and saved.duplicates == "leave"
            assert "Saved." in tab.text()
    finally:
        ui.close()


PHONE = {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True}


def test_a_refused_save_and_a_phone_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path, fake_launchd: Path
) -> None:
    """#158: a refused Save's page holds what was typed, not the file's values:
    it is unsaved (said in the bar, its sections marked, Save filled, leaving asks) and
    Discard goes back to the file. On a phone a marked section never widens the page,
    nor after the change is undone, and the bar keeps its words."""
    assert BROWSER is not None
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider: {name: fake, model: x}\n"
        "categories:\n  - name: Work\n",
        encoding="utf-8",
    )
    before = path.read_bytes()
    ui = Ui(load_config(path), poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.goto(f"{ui.origin}/settings")
            tab.evaluate(
                "(() => { const set = (name, value) => { const f = document.querySelector("
                "`input[name='${name}']`); f.value = value;"
                " f.dispatchEvent(new Event('input', {bubbles: true})); };"
                " set('per_run', 'abc'); set('cat.0.hint', 'work things'); })()"
            )
            tab.click(".save-bar button[type=submit]")
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert "Nothing was saved" in tab.text() and path.read_bytes() == before
            words, bar, marked = _state(tab)
            assert words == "2 unsaved changes" and "is-dirty" in bar
            assert [m.split("|")[0] for m in marked] == ["#s-categories", "#s-costs"]
            # Typed back to the file's value, a field is no longer unsaved (the script
            # compares with the file's values the page gives it, not with what was typed).
            tab.evaluate(
                "(() => { const f = document.querySelector('input[name=per_run]');"
                " f.value = JSON.parse(document.getElementById('settings').dataset.file)"
                ".per_run[0]; f.dispatchEvent(new Event('input', {bubbles: true})); })()"
            )
            words, _, marked = _state(tab)
            assert words == "1 unsaved change in Categories"  # one section: named
            assert [m.split("|")[0] for m in marked] == ["#s-categories"]
            # Leaving asks first: the typed work is not lost without a word.
            seen = len(tab.events)
            # The click waits for the dialog it opens: it runs beside the test.
            leaving = threading.Thread(target=tab.click, args=("nav.pages a[href='/review']",))
            leaving.start()
            tab.wait_for(
                lambda: any(
                    m == "Page.javascriptDialogOpening" and p.get("type") == "beforeunload"
                    for m, p in tab.events[seen:]
                )
            )
            tab.call("Page.handleJavaScriptDialog", {"accept": False})
            leaving.join(30)
            assert not leaving.is_alive()
            assert "/settings?n=" in tab.url()
            # Discard: back to the file's values, asking nothing.
            seen = len(tab.events)
            tab.click(".save-bar a.button")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/settings" and tab.ready())
            assert not any(m == "Page.javascriptDialogOpening" for m, _ in tab.events[seen:])
            assert tab.evaluate("document.querySelector('input[name=per_run]').value") != "abc"
            assert "is-clean" in _state(tab)[1]
            # A phone: a section marked, then unmarked, never widens the page; the bar
            # keeps its words (the live region) and its Save in view.
            tab.call("Emulation.setDeviceMetricsOverride", PHONE)
            tab.goto(f"{ui.origin}/settings")
            wide = "Math.max(window.innerWidth, document.documentElement.scrollWidth) - 390"
            tab.click("#s-reading input[name=semantic]")
            assert _state(tab)[2] and tab.evaluate(wide) <= 0
            tab.settled()  # the bar has slid in
            shown = tab.evaluate(
                "(() => { const p = document.getElementById('save-state').getBoundingClientRect();"
                " const b = document.querySelector('.save-bar button[type=submit]')"
                ".getBoundingClientRect(); return p.height > 0 && p.width > 0"
                " && b.right <= 390 && b.bottom <= window.innerHeight; })()"
            )
            assert shown
            tab.click("#s-reading input[name=semantic]")
            assert _state(tab)[2] == [] and tab.evaluate(wide) <= 0
            # A section reached by its chip: its heading below the sticky strip, in view.
            tab.click("nav.toc a[href='#s-costs']")
            tab.wait_for(lambda: tab.url().endswith("#s-costs"))
            clear = tab.evaluate(
                "(() => { const strip = document.querySelector('nav.toc').getBoundingClientRect();"
                " const h = document.getElementById('h-costs').getBoundingClientRect();"
                " return h.top >= strip.bottom && h.bottom <= window.innerHeight; })()"
            )
            assert clear
            # The bar takes little of the screen.
            height = tab.evaluate(
                "document.querySelector('.save-bar').getBoundingClientRect().height"
            )
            assert height <= 120, height
    finally:
        ui.close()


@pytest.mark.parametrize("script", [True, False], ids=["script", "no-script"])
def test_a_double_clicked_save_in_a_real_browser(
    loopback_network: None,
    downloads: Path,
    tmp_path: Path,
    fake_launchd: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: bool,
) -> None:
    """A real double click on Save, several times over, with scripting on and off: the
    file is written once each time and the page always says "Saved.", never "nothing
    changed" or "the file changed since" (the second click's request is the first's
    repeat, answered with its outcome). Both requests are in flight each time: the
    first Save is held, as a slow disk would hold it, until the second has reached the
    server."""
    assert BROWSER is not None
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n",
        encoding="utf-8",
    )
    real_save = ui_settings.save
    writing = threading.Event()  # a Save is writing the file, held there
    release = threading.Event()  # the test lets it go on

    def held_save(*args: Any) -> Any:
        writing.set()
        release.wait(120)  # a bound for a failed test, never reached when it passes
        return real_save(*args)

    monkeypatch.setattr(ui_settings, "save", held_save)
    arrived: list[int] = []  # one per Save request that reached its route
    real_route = ui_server.POST_ROUTES[ui_server.SAVE_ROUTE]

    def arriving(handler: Any, session: Any) -> None:
        arrived.append(1)
        real_route(handler, session)

    monkeypatch.setitem(ui_server.POST_ROUTES, ui_server.SAVE_ROUTE, arriving)
    seen: list[str | None] = []  # each Save request the server got: a repeat, or not
    real_again = Ui.saved_again

    def counted(self: Ui, *args: Any, **kwargs: Any) -> str | None:
        again = real_again(self, *args, **kwargs)
        seen.append(again)
        return again

    monkeypatch.setattr(Ui, "saved_again", counted)
    ui = Ui(load_config(path), poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            if not script:
                tab.call("Emulation.setScriptExecutionDisabled", {"value": True})
            for cap in ("4", "5", "6"):
                tab.goto(f"{ui.origin}/settings")
                tab.evaluate(
                    "(() => { const f = document.querySelector('input[name=per_run]');"
                    f" f.value = '{cap}'; f.dispatchEvent(new Event('input', {{bubbles: true}}));"
                    " })()"
                )
                # (with the script, the bar slides in once a field changed: pressed where
                # it stops)
                x, y = tab.point(".save-bar button[type=submit]")
                writing.clear()
                release.clear()
                first, asked = len(arrived), len(seen)
                # A double click: two presses at one spot, the second counted 2, and the
                # second while the first Save is still being written.
                tab.press(x, y)
                tab.wait_for(writing.is_set, what="the first Save writing the file")
                tab.press(x, y, count=2)
                both = first + 2

                def second_arrived(both: int = both) -> bool:
                    return len(arrived) == both

                tab.wait_for(
                    second_arrived,
                    what="the second click's Save at the server, the first still in flight",
                )
                release.set()
                tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
                words = tab.text()
                assert "Saved." in words, words[:400]
                assert "changed since" not in words and "Nothing changed" not in words
                assert load_config(path).limits.max_cost_usd_per_run == float(cap)
                # The first was a Save; the second, its repeat, sent to its outcome.
                assert len(arrived) == first + 2
                first_one, second_one = seen[asked:]
                assert first_one is None and second_one is not None
                assert second_one.startswith("/settings?n=")
            assert len(config_edit.backups(path)) == 3  # once per double click
    finally:
        release.set()
        ui.close()


# --- another server on loopback (#125) ----------------------------------------------------


@dataclass
class Seen:
    """One request the attacker's server got: where it was sent and what came with it."""

    host: str
    path: str
    method: str
    headers: dict[str, str]
    body: str


class Attacker:
    """A throwaway server of another program (or account) on loopback: on its own port,
    on 127.0.0.1 and ::1, it records every request the browser sends it and serves a page
    that makes the browser load more of it, every way a page can."""

    def __init__(self) -> None:
        self.seen: list[Seen] = []
        self._lock = threading.Lock()
        attacker = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _record(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("latin-1") if length else ""
                with attacker._lock:
                    attacker.seen.append(
                        Seen(
                            self.headers.get("Host", ""),
                            self.path,
                            self.command,
                            dict(self.headers.items()),
                            body,
                        )
                    )

            def do_GET(self) -> None:
                self._record()
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{attacker.port}/redirected")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                page = self.path.startswith("/page")
                body = attacker.page().encode() if page else b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if page else "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET

        class V6(LocalHTTPServer):
            address_family = socket.AF_INET6

            def server_bind(self) -> None:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                super().server_bind()

        self._v4 = LocalHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._v4.server_address[1]
        self._v6 = V6(("::1", self.port), Handler)
        for server in (self._v4, self._v6):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def page(self) -> str:
        """Every way a page makes the browser send a request: images, a redirect, fetch
        with credentials, and a form posted at once, to each host it can name."""
        other_name = f"flib-{secrets.token_hex(16)}.localhost"  # a name, not the session's
        hosts = ["127.0.0.1", "localhost", "[::1]", other_name]
        images = "".join(f'<img src="http://{h}:{self.port}/img">' for h in hosts)
        fetches = ",".join(
            f'fetch("http://{h}:{self.port}/fetch", {{credentials: "include", mode: "no-cors"}})'
            for h in hosts
        )
        return (
            "<!doctype html><html><body>"
            f'{images}<img src="/redirect-img">'
            f'<form id="f" method="post" action="http://127.0.0.1:{self.port}/form">'
            '<input name="x" value="1"></form>'
            f"<script>Promise.allSettled([{fetches}]).then(() => "
            'document.getElementById("f").submit());</script>'
            "</body></html>"
        )

    def paths(self) -> set[str]:
        with self._lock:
            return {seen.path for seen in self.seen}

    def close(self) -> None:
        for server in (self._v4, self._v6):
            server.shutdown()
            server.server_close()


def _plain(
    port: int, method: str, path: str, headers: dict[str, str], body: bytes = b""
) -> tuple[int, bytes]:
    """One request from a client outside the browser, to the interface's port."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body or None, headers=headers)
        reply = conn.getresponse()
        return reply.status, reply.read()
    finally:
        conn.close()


def test_another_server_on_loopback_gets_nothing_that_uses_the_session(
    loopback_network: None, downloads: Path, cfg: Config, tmp_path: Path
) -> None:
    """The acceptance test of #125. Browsers keep cookies per host, not per port: a
    server on another loopback port that gets the session's browser to load its pages,
    by a top-level navigation (a link in the interface itself, typed, redirected),
    images, ``fetch`` with credentials and a form post, must get nothing that lets a
    client outside the browser use the session."""
    assert BROWSER is not None
    put(downloads, "power bill.pdf", b"power")
    pipeline.run(cfg, FakeProvider({"power bill.pdf": answer("Finance")}), simulate=False)
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    attacker = Attacker()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, browser):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            [session] = browser("Storage.getCookies", {})["cookies"]
            tab.goto(f"{ui.origin}/search")
            csrf = tab.evaluate("document.querySelector('input[name=csrf]').value")
            hidden = {session["value"], csrf, urlsplit(ui.origin).hostname or ""} - {""}
            # 1. A link in the interface itself: a top-level navigation it starts.
            tab.evaluate(f"location.href = 'http://127.0.0.1:{attacker.port}/top'")
            tab.wait_for(lambda: "/top" in attacker.paths())
            # 2. Opened from elsewhere and redirected; then the attacker's own page.
            tab.call("Page.navigate", {"url": f"http://localhost:{attacker.port}/redirect-top"})
            tab.wait_for(lambda: "/redirected" in attacker.paths())
            tab.call("Page.navigate", {"url": f"http://127.0.0.1:{attacker.port}/page"})
            tab.wait_for(lambda: "/form" in attacker.paths(), timeout=20)
            tab.wait_for(lambda: {"/img", "/fetch", "/redirected"} <= attacker.paths())
            # The session itself is untouched: the interface still works in the browser.
            tab.goto(f"{ui.origin}/status")
            assert "Status" in tab.text()
        seen = list(attacker.seen)
        assert {s.path for s in seen} >= {"/top", "/redirect-top", "/page", "/img", "/form"}
        everything = "\n".join(
            f"{s.method} {s.host}{s.path}\n"
            + "\n".join(f"{k}: {v}" for k, v in s.headers.items())
            + f"\n{s.body}"
            for s in seen
        )
        # No cookie at all, no referrer naming the interface, nothing secret anywhere.
        assert [s.path for s in seen if "Cookie" in s.headers] == []
        for secret in hidden:
            assert secret not in everything
        # A client outside the browser, given all of it, can neither read a page nor act.
        cookies = {s.headers["Cookie"] for s in seen if "Cookie" in s.headers} or {""}
        hosts = {f"127.0.0.1:{ui.port}", f"localhost:{ui.port}"} | {
            f"{s.host.rsplit(':', 1)[0]}:{ui.port}" for s in seen
        }
        for cookie in cookies:
            for host in hosts:
                sent = {"Host": host, "Accept": "text/html"} | (
                    {"Cookie": cookie} if cookie else {}
                )
                status, body = _plain(ui.port, "GET", "/search", sent)
                assert status != 200 and b"power bill.pdf" not in body, host
                forged = sent | {
                    "Origin": ui.origin,
                    "Sec-Fetch-Site": "same-origin",
                    "Content-Type": "application/x-www-form-urlencoded",
                }
                status, _ = _plain(ui.port, "POST", "/session/end", forged, b"csrf=" + b"x" * 43)
                assert status != 200, host
        assert ui.wait(0.1) is None and ui.live()  # the session goes on
    finally:
        attacker.close()
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def test_only_the_sessions_own_name_gets_the_cookie(
    loopback_network: None, cfg: Config, tmp_path: Path
) -> None:
    """What the name protects, shown: the browser sends the cookie to the session's name
    on any port, and to nothing else. The name is the one host a server on another port
    cannot name; ``Referrer-Policy: same-origin`` keeps it from them (above)."""
    assert BROWSER is not None
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    attacker = Attacker()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, browser):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            [session] = browser("Storage.getCookies", {})["cookies"]
            assert session["domain"] == ui.host_name  # host-only, for this name
            assert session["httpOnly"] and session["sameSite"] == "Strict"
            tab.goto(f"http://{ui.host_name}:{attacker.port}/named")
            tab.wait_for(lambda: "/named" in attacker.paths())
        [named] = [s for s in attacker.seen if s.path == "/named"]
        assert named.headers.get("Cookie") == f"{ui.cookie_name}={session['value']}"
    finally:
        attacker.close()
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


def test_a_second_open_reaches_the_running_session(
    loopback_network: None, cfg: Config, tmp_path: Path
) -> None:
    """``flib ui --open review`` (the menu bar's Review) while the interface runs: the
    opener file sends the browser to ``/open``, which moves on to the page from the
    server's own origin, so the Strict cookie goes with it."""
    assert BROWSER is not None
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            opener = write_opener(Running(os.getpid(), ui.port, ui.host_name), "review")
            tab.call("Page.navigate", {"url": opener.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/review" and tab.ready())
            assert "Review" in tab.text() and "session has ended" not in tab.text()
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)
        shutil.rmtree(profile, ignore_errors=True)


SHOTS = os.environ.get("FLIB_TEST_SCREENSHOTS")
"""A folder to save each page's picture in (pt-BR, light, and a few dark): opt-in, for
looking at the layout with the longer Portuguese words (#126)."""
PAGES_PT = (
    "status",
    "review",
    "search",
    "activity",
    "settings",
    "settings/restore",
    "settings/input-remove?index=1",
)
OVERFLOW = """(() => {
  const width = WIDTH;
  const out = [];
  const seen = 'button, a.button, .chip, header nav a, input, select';
  for (const e of document.querySelectorAll(seen)) {
    const r = e.getBoundingClientRect();
    if (r.width === 0) continue;  // folded away in a <details>
    // inside a closed <details>, not shown: a browser may still lay it out, narrow
    if (e.closest('details:not([open])') && !e.closest('summary')) continue;
    if (r.right > width + 0.5 || r.left < -0.5) out.push(['outside', e.outerHTML.slice(0, 80)]);
    if (e.scrollWidth > e.clientWidth + 1 && e.tagName !== 'INPUT' && e.tagName !== 'SELECT')
      out.push(['clipped', e.outerHTML.slice(0, 80)]);
  }
  return out;
})()"""


WIDEST = """[...document.querySelectorAll('body *')]
  .filter(e => e.getBoundingClientRect().right > WIDTH + 0.5)
  .slice(-4).map(e => e.outerHTML.slice(0, 160))"""
"""What sticks out on the right, for the failure's message."""


def _shot(tab: Any, name: str) -> None:
    if not SHOTS:
        return
    size = tab.call("Page.getLayoutMetrics")["cssContentSize"]
    clip = {"x": 0, "y": 0, "width": size["width"], "height": size["height"], "scale": 1}
    data = tab.call(
        "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "clip": clip}
    )["data"]
    folder = Path(SHOTS)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.png").write_bytes(base64.b64decode(data))


def test_every_page_in_portuguese_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path, fake_launchd: Path
) -> None:
    """The interface in pt-BR (#126): every page at 390 and 1440 px, with nothing
    scrolling sideways, no button or chip cut off and no menu item out of view; the
    Status page's script in Portuguese; a review decision and a cost cap typed with a
    decimal comma, by real clicks."""
    assert BROWSER is not None
    desktop = downloads.parent / "Desktop"
    desktop.mkdir(exist_ok=True)
    path = tmp_path / "config.yaml"
    path.write_text(
        f"language: pt-BR\ninputs: [{json.dumps(str(downloads))}, {json.dumps(str(desktop))}]\n"
        f"output_root: {json.dumps(str(tmp_path / 'Organizado'))}\n"
        f"database: {json.dumps(str(tmp_path / 'index.db'))}\n"
        "provider: {name: fake, model: x}\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    soon = (date.today() + timedelta(days=3)).isoformat()
    late = (date.today() - timedelta(days=2)).isoformat()
    files = {
        "conta de luz.pdf": answer(
            "Financeiro", kind="bill", issuer="Companhia de Energia", amount="1234.56",
            currency="BRL", due_date=soon, description="Conta de luz",
        ),
        "conta de agua.pdf": answer(
            "Financeiro", kind="bill", issuer="Saneamento", amount="12.34", currency="USD",
            due_date=late, description="Conta de água",
        ),
        "recibo.pdf": answer("Compras", confidence=0.3, description="Recibo"),
        "foto.png": answer("Imagens", confidence=0.3, description="Foto"),
        "notas.txt": answer("Outros", confidence=0.95, description="Anotações"),
    }  # fmt: skip
    for name in files:
        put(downloads, name, name.encode())
    pipeline.run(cfg, FakeProvider(files), simulate=False)
    ui = Ui(cfg, poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.wait_for(lambda: "por você" in tab.text())  # the script's words
            assert "Execuções" in tab.text() and "Última execução" in tab.text()
            assert tab.evaluate("document.documentElement.lang") == "pt-BR"
            # A review decision by a click, said in Portuguese.
            tab.goto(f"{ui.origin}/review")
            assert "guardar estes 2 arquivos" in tab.text()
            tab.click("form[action='/review/file'] button")
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())
            assert "agora está em" in tab.text()
            # A cost cap typed with a decimal comma, as the page shows numbers.
            tab.goto(f"{ui.origin}/settings")
            tab.evaluate(
                "(() => { const f = document.querySelector('input[name=per_run]');"
                " f.value = '3,00'; f.dispatchEvent(new Event('input', {bubbles: true})); })()"
            )
            tab.click(".save-bar button[type=submit]")  # the page's one Save
            tab.wait_for(lambda: "/settings?n=" in tab.url() and tab.ready())
            assert "Salvo." in tab.text()
            assert load_config(path).limits.max_cost_usd_per_run == 3.0
            value = tab.evaluate("document.querySelector('input[name=per_run]').value")
            assert value == "3,00"  # an amount, with its two decimals
            light = [{"name": "prefers-color-scheme", "value": "light"}]
            tab.call("Emulation.setEmulatedMedia", {"features": light})
            for width, height, mobile in ((390, 844, True), (1440, 900, False)):
                metrics = {"width": width, "height": height, "deviceScaleFactor": 1}
                tab.call("Emulation.setDeviceMetricsOverride", {**metrics, "mobile": mobile})
                for page in PAGES_PT:
                    tab.goto(f"{ui.origin}/{page}")
                    if page == "status":
                        tab.wait_for(lambda: "por você" in tab.text())
                    assert tab.evaluate("document.documentElement.lang") == "pt-BR"
                    wide = tab.evaluate(
                        "Math.max(window.innerWidth, document.documentElement.scrollWidth)"
                    )
                    assert wide <= width, (
                        page,
                        width,
                        wide,
                        tab.evaluate(WIDEST.replace("WIDTH", str(width))),
                    )
                    assert tab.evaluate(OVERFLOW.replace("WIDTH", str(width))) == [], (page, width)
                    _shot(tab, f"{width}-{page.split('?')[0].replace('/', '-')}")
                    # Amounts line up: tabular figures, as the browser applies them.
                    figures = tab.evaluate(
                        "[...document.querySelectorAll('td.num, .number')]"
                        ".map(e => getComputedStyle(e).fontVariantNumeric)"
                    )
                    assert all("tabular-nums" in f for f in figures), (page, figures)
            # A few pages in dark mode, for the pictures.
            tab.call(
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-color-scheme", "value": "dark"}]},
            )
            for page in ("review", "search"):
                tab.goto(f"{ui.origin}/{page}")
                _shot(tab, f"1440-{page}-dark")
            tab.click("form.end button")
            tab.wait_for(lambda: "Esta sessão terminou" in tab.text() and tab.ready())
            _shot(tab, "1440-ended-dark")
        assert ui.wait(10) == "ended"
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


NEW_CATEGORY: dict[str, dict[str, Any]] = {
    "en": {
        "suggested": ("Recipes", "Gardening"),
        "link": "Add Recipes and move…",
        "title": "Add Recipes as a category and move 1 file there?",
        "done": "is now in Recipes.",
        "stays": "Recipes is now one of your categories",
        "restored": "is back in review.",
        "accept": "Accept: Recipes",
        "group": "Add Gardening and move all 2 files…",
        "refused": "It is the name of the Review folder.",
    },
    "pt-BR": {
        "suggested": ("Receitas", "Jardinagem"),
        "link": "Adicionar Receitas e mover…",
        "title": "Adicionar Receitas como categoria e mover 1 arquivo para lá?",
        "done": "agora está em Receitas.",
        "stays": "Receitas agora é uma das suas categorias",
        "restored": "voltou para a revisão.",
        "accept": "Aceitar: Receitas",
        "group": "Adicionar Jardinagem e mover os 2 arquivos…",
        "refused": "É o nome da pasta de revisão.",
    },
}


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_add_the_suggested_category_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path, fake_launchd: Path, language: str
) -> None:
    """A suggestion that is not set up (#155), by real clicks: the card's link, the
    confirmation, the category in the file and the file in its folder; Back and Forward
    do nothing again; Undo puts the file back and the category stays. At 390 and 1440
    px, light and dark, nothing scrolls sideways and no button is cut off."""
    assert BROWSER is not None
    words = NEW_CATEGORY[language]
    first, second = words["suggested"]
    path = tmp_path / "config.yaml"
    path.write_text(
        f"language: {language}  # the interface's\n"
        f"inputs: [{json.dumps(str(downloads))}]\n"
        f"output_root: {json.dumps(str(tmp_path / 'Library'))}\n"
        f"database: {json.dumps(str(tmp_path / 'index.db'))}\n"
        "provider: {name: fake, model: x}\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    files = {
        "pie.txt": answer(first, confidence=0.9, description="A pie"),
        "roses.txt": answer(second, confidence=0.9, description="Roses"),
        "tulips.txt": answer(second, confidence=0.9, description="Tulips"),
        # A suggestion that is never offered: the review folder's name, underscore dropped.
        "notes.txt": answer(cfg.review_folder.lstrip("_"), confidence=0.9, description="Notes"),
    }
    for name in files:
        put(downloads, name, name.encode())
    pipeline.run(cfg, FakeProvider(files), simulate=False)
    in_review = cfg.output_root / cfg.review_folder / "pie.txt"
    with Store.open(cfg.database) as store:
        pie = store.file_by_current_path(in_review).id  # type: ignore[union-attr]
    ui = Ui(cfg, poll_seconds=0.05, config_path=path)
    ui.start()
    profile = tmp_path / "profile"
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, profile) as (tab, _):
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            light = [{"name": "prefers-color-scheme", "value": "light"}]
            dark = [{"name": "prefers-color-scheme", "value": "dark"}]
            pages = ("review", f"review/new-category?file={pie}")
            for scheme in (light, dark):
                tab.call("Emulation.setEmulatedMedia", {"features": scheme})
                for width, height, mobile in ((390, 844, True), (1440, 900, False)):
                    metrics = {"width": width, "height": height, "deviceScaleFactor": 1}
                    tab.call("Emulation.setDeviceMetricsOverride", {**metrics, "mobile": mobile})
                    for page in pages:
                        tab.goto(f"{ui.origin}/{page}")
                        wide = tab.evaluate(
                            "Math.max(window.innerWidth, document.documentElement.scrollWidth)"
                        )
                        assert wide <= width, (page, width, wide)
                        assert tab.evaluate(OVERFLOW.replace("WIDTH", str(width))) == []
                        name = "dark" if scheme is dark else "light"
                        where = page.split("?")[0].replace("/", "-")
                        _shot(tab, f"new-category-{language}-{width}-{name}-{where}")
            tab.call("Emulation.setEmulatedMedia", {"features": light})
            tab.goto(f"{ui.origin}/review")
            assert words["link"] in tab.text()
            assert words["group"] in tab.text() and words["refused"] in tab.text()
            # The group's confirmation, for the pictures (nothing posted).
            tab.click("a.button.primary[href^='/review/new-category?g=']")
            tab.wait_for(lambda: "/review/new-category?g=" in tab.url() and tab.ready())
            _shot(tab, f"new-category-{language}-1440-light-group")
            tab.goto(f"{ui.origin}/review")
            # The card's link, then the confirmation's button: post, redirect, get.
            tab.click(f"a[href='/review/new-category?file={pie}']")
            tab.wait_for(lambda: "/review/new-category?file=" in tab.url() and tab.ready())
            assert words["title"] in tab.text()
            assert load_config(path).category(first) is None  # nothing yet
            tab.click("form.confirm button")
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())
            after = tab.url()
            assert words["done"] in tab.text() and words["stays"] in tab.text()
            _shot(tab, f"new-category-{language}-1440-light-done")
            filed = cfg.output_root / first / "pie.txt"
            assert filed.read_bytes() == b"pie.txt" and not in_review.exists()
            assert load_config(path).category(first) is not None
            assert "# the interface's" in path.read_text(encoding="utf-8")
            assert len(config_edit.backups(path)) == 1
            # Back and Forward: nothing is written or moved again.
            tab.back()
            tab.wait_for(lambda: "/review/new-category" in tab.url() and tab.ready())
            tab.forward()
            tab.wait_for(lambda: tab.url() == after and tab.ready())
            assert len(config_edit.backups(path)) == 1 and filed.exists()
            # Undo, confirmed by a click: the file is back, the category stays.
            tab.click(".outcome a.button")
            tab.wait_for(lambda: "/undo?run=" in tab.url() and tab.ready())
            tab.click("form.confirm button")
            tab.wait_for(lambda: "/review?n=" in tab.url() and tab.ready())  # back in Review
            assert words["restored"] in tab.text()
            _shot(tab, f"new-category-{language}-1440-light-undo-result")
            assert in_review.exists() and not filed.exists()
            assert load_config(path).category(first) is not None
            tab.goto(f"{ui.origin}/review")
            assert words["accept"] in tab.text()
            _shot(tab, f"new-category-{language}-1440-light-undone")
    finally:
        ui.close()
        shutil.rmtree(profile, ignore_errors=True)


# --- round 5 defects ------------------------------------------------------------------


def test_the_bar_status_cards_and_a_confirmation_in_a_real_browser(
    loopback_network: None, downloads: Path, cfg: Config, tmp_path: Path
) -> None:
    """Round 5: the top bar stays in view on a long page; every Status card has its label
    and count tops on one line and its link at the bottom; under a confirmation the bar
    is dimmed and a click on its links lands on the dim, while the phone menu still
    opens and works."""
    assert BROWSER is not None
    unsure = answer("Images", confidence=0.3)
    names = [f"shot-{i}.png" for i in range(12)]
    for name in names:
        put(downloads, name, name.encode())
    pipeline.run(cfg, FakeProvider(dict.fromkeys(names, unsure)), simulate=False)
    ui = Ui(cfg, poll_seconds=0.05)
    ui.start()
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, tmp_path / "profile") as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.wait_for(lambda: tab.evaluate("!document.getElementById('cards').hidden"))
            heads = tab.evaluate(
                "[...document.querySelectorAll('.card .card-head')].map(h => ["
                " h.querySelector('h2').getBoundingClientRect().top,"
                " h.querySelector('.number').getBoundingClientRect().top,"
                " getComputedStyle(h.querySelector('.number')).fontSize])"
            )
            assert len(heads) == 4  # Review, Failed, Left in place, Duplicates
            assert all(abs(label - number) <= 2 for label, number, _ in heads), heads
            assert len({size for _, _, size in heads}) == 1, heads  # one count size
            # the bar stays at the top of a long page
            tab.goto(f"{ui.origin}/review")
            tab.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            assert tab.evaluate("window.scrollY") > 200
            top = "document.querySelector('header.top').getBoundingClientRect().top"
            assert tab.evaluate(top) == 0
            # a confirmation: the bar is behind the dialog
            group = tab.evaluate(
                "document.querySelector('a.button.primary[href^=\"/review/accept\"]').href"
            )
            tab.goto(group)
            link = (
                "(() => { const r = document.querySelector('nav.pages a[href=\"/activity\"]')"
                ".getBoundingClientRect(); const e = document.elementFromPoint("
                "r.left + r.width / 2, r.top + r.height / 2);"
                " return e.closest('a') === null; })()"
            )
            assert tab.evaluate(link)  # the dim takes the click, not the link
            # on a phone the menu still opens over it, and its links work
            tab.call("Emulation.setDeviceMetricsOverride", PHONE)
            tab.goto(group)
            tab.click("details.menu > summary")
            tab.wait_for(lambda: tab.evaluate("document.querySelector('details.menu').open"))
            tab.click("nav.pages-menu a[href='/activity']")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/activity" and tab.ready())
    finally:
        ui.close()


def test_organize_now_in_a_real_browser(
    loopback_network: None, downloads: Path, tmp_path: Path
) -> None:
    """Organize now: the button on Status opens the confirmation over it (the focus on
    the dialog), its button posts through the real origin checks, Status shows what the
    run did with Activity and Undo, and Undo puts the files back. No CSP violation, no
    console error. The run is the command's own function in a thread
    (``test_ui_organize.Launcher``): nothing outside the test's folders."""
    from tests.unit.test_ui_organize import Launcher

    assert BROWSER is not None
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n",
        encoding="utf-8",
    )
    files = [put(downloads, f"notes-{i}.txt", f"notes {i}".encode()) for i in range(2)]
    # An index already made: the page's script never reads one being created.
    Store.open(load_config(path).database).conn.close()
    launcher = Launcher()
    ui = Ui(load_config(path), poll_seconds=0.05, config_path=path, launcher=launcher)
    ui.start()
    try:
        handoff = ui.write_handoff()
        with headless(BROWSER, tmp_path / "profile") as (tab, _):
            tab.call("Emulation.setDeviceMetricsOverride", DESKTOP)
            tab.call("Log.enable")
            tab.call("Page.addScriptToEvaluateOnNewDocument", {"source": RECORD_VIOLATIONS})
            tab.call("Page.navigate", {"url": handoff.as_uri()})
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            tab.click(".title-acts a[href='/organize']")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/organize" and tab.ready())
            tab.wait_for(lambda: tab.evaluate("document.activeElement.className") == "dialog")
            assert "Organize 2 items" in tab.text()
            tab.click("form[action='/organize'] button[type=submit]")
            tab.wait_for(lambda: tab.url() == f"{ui.origin}/status" and tab.ready())
            launcher.finish()
            tab.goto(f"{ui.origin}/status")
            assert "Organized: 2 organized." in tab.text()
            assert not any(p.exists() for p in files)
            tab.click("#organize a[href^='/undo?run=']")
            tab.wait_for(lambda: "/undo?run=" in tab.url() and tab.ready())
            tab.click("form[action='/undo'] button[type=submit]")
            tab.wait_for(lambda: "?n=" in tab.url() and tab.ready())
            assert all(p.exists() for p in files)
            assert len(launcher.started) == 1
            assert tab.evaluate("window.__violations") == []
            errors = [
                (m, p)
                for m, p in tab.events
                if m == "Runtime.exceptionThrown"
                or (m == "Runtime.consoleAPICalled" and p.get("type") == "error")
                or (m == "Log.entryAdded" and p.get("entry", {}).get("level") == "error")
            ]
            assert errors == [], errors
    finally:
        ui.close()
