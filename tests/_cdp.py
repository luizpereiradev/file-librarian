"""A minimal Chrome DevTools Protocol client, standard library only, for the browser
smoke test of ``flib ui`` (``tests/integration/test_ui_browser.py``).

It drives an installed Chrome or Chromium, run headless with a throwaway profile,
over its loopback DevTools socket: one tab, its page events, script evaluation and
real mouse clicks. Nothing here reaches the network beyond 127.0.0.1.
"""

from __future__ import annotations

import base64
import inspect
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tests import _diagnostics

WAIT_SECONDS = 30.0
"""How long a wait gives the page: room for a runner busy with other jobs, still a
bound that ends a real hang, with a report of where the page was."""
CALL_SECONDS = 30.0
"""How long one DevTools command may take to answer."""
PROBE_SECONDS = 5.0
"""How long each look at the page may take while a timeout is reported."""

BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def find_browser() -> Path | None:
    """``FLIB_TEST_BROWSER_PATH``, else the first Chrome or Chromium installed."""
    named = os.environ.get("FLIB_TEST_BROWSER_PATH")
    for candidate in ([named] if named else []) + list(BROWSERS):
        if Path(candidate).is_file():
            return Path(candidate)
    found = shutil.which("chromium")
    return None if found is None else Path(found)


class _Socket:
    """A WebSocket client: text frames, client-masked, as DevTools speaks it."""

    def __init__(self, url: str) -> None:
        hostport, path = url.removeprefix("ws://").split("/", 1)
        host, port = hostport.split(":")
        self._sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self._sock.sendall(
            (
                f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        data = b""
        while b"\r\n\r\n" not in data:
            data += self._sock.recv(4096)
        head, self._rest = data.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.decode("latin-1"))
        self._lock = threading.Lock()

    def _read(self, n: int) -> bytes:
        while len(self._rest) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise EOFError
            self._rest += chunk
        out, self._rest = self._rest[:n], self._rest[n:]
        return out

    def recv(self) -> str:
        message = b""
        while True:
            first, second = self._read(2)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            data = self._read(length)
            opcode = first & 0x0F
            if opcode == 8:
                raise EOFError
            if opcode in (9, 10):  # ping, pong
                continue
            message += data
            if first & 0x80:
                return message.decode()

    def send(self, text: str) -> None:
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            head = bytes([0x81, 0x80 | n])
        elif n < 65536:
            head = bytes([0x81, 0x80 | 126]) + struct.pack(">H", n)
        else:
            head = bytes([0x81, 0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        with self._lock:
            self._sock.sendall(head + mask + masked)

    def close(self) -> None:
        self._sock.close()


class Tab:
    """One page of the browser: navigate, evaluate, click, wait."""

    def __init__(self, ws: _Socket, domains: tuple[str, ...] = ("Page", "Runtime")) -> None:
        self._ws = ws
        self._next = 0
        self._replies: dict[int, dict[str, Any]] = {}
        self.events: list[tuple[str, dict[str, Any]]] = []
        self._cv = threading.Condition()
        self._scripts = True  # the page's own scripts run (DevTools' always do)
        threading.Thread(target=self._loop, name="cdp-reader", daemon=True).start()
        for domain in domains:
            self.call(f"{domain}.enable")

    def _loop(self) -> None:
        try:
            while True:
                message = json.loads(self._ws.recv())
                with self._cv:
                    if "id" in message:
                        self._replies[message["id"]] = message
                    else:
                        self.events.append((message["method"], message.get("params", {})))
                    self._cv.notify_all()
        except (EOFError, OSError):
            pass

    def call(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float = CALL_SECONDS
    ) -> dict[str, Any]:
        with self._cv:
            self._next += 1
            ident = self._next
        self._ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
        with self._cv:
            if not self._cv.wait_for(lambda: ident in self._replies, timeout=timeout):
                raise TimeoutError(method)
            reply = self._replies.pop(ident)
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        if method == "Emulation.setScriptExecutionDisabled":
            self._scripts = not (params or {}).get("value", False)
        result: dict[str, Any] = reply.get("result", {})
        return result

    def evaluate(self, expression: str, *, timeout: float = CALL_SECONDS) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("text", "script failed"))
        return result["result"].get("value")

    def wait_for(
        self,
        condition: Callable[[], object],
        timeout: float = WAIT_SECONDS,
        *,
        what: str | None = None,
    ) -> None:
        """Until ``condition`` holds. A script run while the tab is between two documents
        fails ("Inspected target navigated or closed"): that is "not yet", not an error.
        On timeout the error says what was awaited (``what``, else the condition's own
        source line), where the page was and what it showed; with diagnostics on
        (``FLIB_TEST_DIAGNOSTICS``) the page's picture and markup are kept there too."""
        last: list[BaseException] = []

        def holds() -> bool:
            try:
                return bool(condition())
            except RuntimeError as exc:
                last[:] = [exc]
                return False

        deadline = time.monotonic() + timeout
        while not holds():
            if time.monotonic() > deadline:
                failed = last[0] if last else None
                raise TimeoutError(self._report(what or _described(condition), timeout, failed))
            time.sleep(0.05)

    def _probe(self, expression: str) -> str:
        try:
            return str(self.evaluate(expression, timeout=PROBE_SECONDS))
        except (RuntimeError, TimeoutError, OSError) as exc:
            return f"(not read: {exc})"

    def _report(self, what: str, timeout: float, error: BaseException | None) -> str:
        """Where the page is, for a wait that gave up: its address and state, the start
        of its words, the element in focus, what the console said, the last page events."""
        lines = [
            f"the page never got there, after {timeout:.0f} s",
            f"  waiting for: {what}",
            f"  url: {self._probe('location.href')}",
            f"  readyState: {self._probe('document.readyState')}",
            f"  title: {self._probe('document.title')}",
            f"  focus: {self._probe(FOCUSED)}",
            f"  scroll and viewport: {self._probe(VIEW)}",
        ]
        if error is not None:
            lines.append(f"  the condition last failed with: {error}")
        text = self._probe("document.body ? document.body.innerText : ''")
        lines.append("  text: " + text[:800].replace("\n", " | "))
        events = list(self.events)
        said = [_said(params) for method, params in events if method in SAID][-8:]
        lines += [f"  console: {line}" for line in said] or ["  console: (nothing)"]
        moves = [_moved(method, params) for method, params in events if method in MOVES][-10:]
        lines += [f"  event: {line}" for line in moves]
        report = "\n".join(lines)
        self._keep(report)
        return report

    def _keep(self, report: str) -> None:
        """The report, the page's markup and its picture, when diagnostics are on."""
        if _diagnostics.note("browser wait timed out", report) is None:
            return
        test = os.environ.get("PYTEST_CURRENT_TEST", "browser").split(" ")[0]
        stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in test)[-120:]
        stem = f"browser/{stem}-{time.strftime('%H%M%S')}"
        _diagnostics.save(f"{stem}.txt", report.encode())
        markup = self._probe("document.documentElement.outerHTML")
        _diagnostics.save(f"{stem}.html", markup.encode())
        try:
            shot = self.call("Page.captureScreenshot", {"format": "png"}, timeout=PROBE_SECONDS)
            _diagnostics.save(f"{stem}.png", base64.b64decode(shot["data"]))
        except (RuntimeError, TimeoutError, OSError, KeyError):
            pass

    def url(self) -> str:
        return str(self.evaluate("location.href"))

    def text(self) -> str:
        return str(self.evaluate("document.body ? document.body.innerText : ''"))

    def ready(self) -> bool:
        try:
            return bool(self.evaluate("document.readyState") == "complete")
        except RuntimeError:  # between two documents
            return False

    def goto(self, url: str) -> None:
        """Navigate, and wait for the new document: never the one being left, even when
        its address already starts the same (``/settings?n=...``, then ``/settings``)."""
        self._leave(lambda: self.call("Page.navigate", {"url": url}), f"a new document at {url}")
        self.wait_for(
            lambda: self.url().startswith(url.split("#", 1)[0]) and self.ready(),
            what=f"the page at {url}",
        )

    def back(self) -> None:
        """The browser's Back: the previous history entry, until its document is shown."""
        self._step(-1)

    def forward(self) -> None:
        """The browser's Forward."""
        self._step(1)

    def reload(self) -> None:
        """The browser's Reload, until the reloaded document is the one shown."""
        self._leave(lambda: self.call("Page.reload"), "the reloaded document")

    def _step(self, by: int) -> None:
        history = self.call("Page.getNavigationHistory")
        entry = history["entries"][history["currentIndex"] + by]
        self._leave(
            lambda: self.call("Page.navigateToHistoryEntry", {"entryId": entry["id"]}),
            f"the history entry {entry['url']}",
        )

    def _leave(self, start: Callable[[], object], what: str) -> None:
        """Mark the document shown, ``start`` a navigation, and wait until another
        document (a new one, or one shown again from the history) is shown and loaded.
        Started by DevTools, not by a script on the page: its reply never races it."""
        mark = json.dumps(secrets.token_hex(8))
        self.evaluate(f"document.flibLeft = {mark}")
        start()
        self.wait_for(
            lambda: self.evaluate(
                f"document.flibLeft !== {mark} && document.readyState === 'complete'"
            ),
            what=what,
        )

    def point(self, selector: str) -> tuple[float, float]:
        """Where a person would press on ``selector``: its centre, once it is in view, on
        top there (nothing covers it) and still. It is scrolled into view only when it
        is not there already. Still: the same box before and after a few frames, so the
        page's own scripts have answered the scroll (on a phone, the Settings chip strip
        scrolls when the page does) and a press and its release land on one element.
        Without scripts no frame callback runs: two looks in a row must agree instead."""
        self.settled()
        seen: list[tuple[float, float]] = []
        script = POINT.replace("SELECTOR", json.dumps(selector))
        script = script.replace("ASYNC", "async" if self._scripts else "")
        script = script.replace("FRAMES", FRAMES if self._scripts else "")

        def still() -> bool:
            box = self.evaluate(script)
            if not isinstance(box, list):
                seen.clear()  # missing, moving or covered: look again
                return False
            seen.append((float(box[0]), float(box[1])))
            return self._scripts or (len(seen) >= 2 and seen[-1] == seen[-2])

        self.wait_for(still, what=f"{selector} in view, uncovered and still")
        return seen[-1]

    def click(self, selector: str) -> None:
        """A real click: the mouse pressed and released at the element's centre, once
        nothing on the page is moving (a bar that slides in is clicked where it stops)."""
        x, y = self.point(selector)
        self.press(x, y)

    def press(self, x: float, y: float, count: int = 1) -> None:
        """The left button pressed and released at ``x, y``; ``count`` 2 is the second
        press of a double click."""
        for kind in ("mousePressed", "mouseReleased"):
            self.call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": x, "y": y, "button": "left", "clickCount": count},
            )

    def settled(self) -> None:
        """Until no transition or animation runs on the page."""
        self.wait_for(
            lambda: (
                self.evaluate("document.getAnimations().every(a => a.playState !== 'running')")
                is True
            ),
            what="no transition or animation running on the page",
        )


POINT = """(ASYNC () => {
  const e = document.querySelector(SELECTOR);
  if (e === null) return "missing";
  const centre = () => {
    const r = e.getBoundingClientRect();
    return [r.x + r.width / 2, r.y + r.height / 2];
  };
  const onTop = ([x, y]) => {
    const hit = document.elementFromPoint(x, y);
    return hit !== null && (hit === e || e.contains(hit));
  };
  if (!onTop(centre())) e.scrollIntoView({block: "center"});
  const before = centre();
  FRAMES
  const after = centre();
  if (before[0] !== after[0] || before[1] !== after[1]) return "moving";
  return onTop(after) ? after : "covered";
})()"""
"""An element's centre: in view, uncovered, and the same after a few frames (``FRAMES``)."""
FRAMES = "for (let i = 0; i < 3; i++) await new Promise((done) => requestAnimationFrame(done));"
"""Three frames: the scroll is drawn, and what the page's scripts did in answer too."""

FOCUSED = "document.activeElement ? document.activeElement.outerHTML.slice(0, 160) : ''"
VIEW = "[scrollX, scrollY, innerWidth, innerHeight].join(' ')"
SAID = ("Runtime.consoleAPICalled", "Runtime.exceptionThrown", "Log.entryAdded")
MOVES = (
    "Page.frameNavigated",
    "Page.navigatedWithinDocument",
    "Page.loadEventFired",
    "Page.javascriptDialogOpening",
    "Page.javascriptDialogClosed",
)


def _described(condition: Callable[[], object]) -> str:
    """A condition as the test wrote it: its source line."""
    try:
        return " ".join(inspect.getsource(condition).split())[:300]
    except (OSError, TypeError):
        return repr(condition)


def _said(params: dict[str, Any]) -> str:
    if "exceptionDetails" in params:
        details = params["exceptionDetails"]
        thrown = details.get("exception", {}).get("description") or details.get("text")
        return f"exception: {thrown}"
    if "entry" in params:
        return f"{params['entry'].get('level')}: {params['entry'].get('text')}"
    words = " ".join(str(a.get("value", a.get("description", ""))) for a in params.get("args", []))
    return f"{params.get('type')}: {words}"


def _moved(method: str, params: dict[str, Any]) -> str:
    where = params.get("frame", {}).get("url") or params.get("url") or params.get("message") or ""
    return f"{method.removeprefix('Page.')} {where}".strip()


@contextmanager
def headless(binary: Path, profile: Path) -> Iterator[tuple[Tab, Callable[[str, Any], Any]]]:
    """A headless browser with a throwaway profile; its one tab, and a caller for
    browser-wide commands. The browser is ended whatever happens."""
    process = subprocess.Popen(  # noqa: S603 - a fixed browser binary, our own flags
        [
            str(binary),
            "--headless=new",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--metrics-recording-only",
            "--password-store=basic",
            "--use-mock-keychain",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    sockets: list[_Socket] = []
    try:
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 30
        while not port_file.exists() or not port_file.read_text().strip():
            if time.monotonic() > deadline or process.poll() is not None:
                raise RuntimeError("the browser did not start")
            time.sleep(0.05)
        port = int(port_file.read_text().split()[0])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as reply:
            pages = [t for t in json.load(reply) if t.get("type") == "page"]
        page = _Socket(pages[0]["webSocketDebuggerUrl"])
        sockets.append(page)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=10) as reply:
            browser_socket = _Socket(json.load(reply)["webSocketDebuggerUrl"])
        sockets.append(browser_socket)
        browser = Tab(browser_socket, domains=())
        yield Tab(page), browser.call
    finally:
        for ws in sockets:
            ws.close()
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
