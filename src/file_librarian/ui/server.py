"""The ``flib ui`` server: loopback only, one session, gone when idle (#113).

How a session starts. The server binds ``127.0.0.1`` on a free port (and holds
``::1`` on the same port), picks a random name for itself,
``flib-<32 hex>.localhost`` (#125), and makes a random *launch token*. Browsers
keep cookies per host, not per port: under the bare ``127.0.0.1`` every other
server on loopback would get the session cookie. Under a name nobody else knows,
the host-only cookie goes to this name only, so a page or server on another
loopback port never gets it. Current macOS (Safari's resolver), Chrome and
Firefox resolve ``*.localhost`` to loopback by themselves; ``names_resolve``
checks this Mac's resolver with a throwaway name, and when it does not resolve,
``flib ui`` serves at ``127.0.0.1`` and says, on stderr, what that leaves open.
The token never goes on a command line, where every
account on the Mac could read it with ``ps``: ``flib ui`` writes a *handoff
file*, an HTML page readable only by the user (0600, in a 0700 folder in the
account's own temporary folder), and asks macOS to open that file (``OPEN``,
swapped for a fake in every test). The page posts the token to ``/launch`` in
a form body, so it is never in a URL, a history entry or a ``Referer``, and
then clears it. A prefetch or prerender of ``/launch`` is refused. With
``--no-browser`` the user asked for a link: ``/launch?token=...`` is printed.

The first request with the token, compared in constant time, burns it,
deletes the handoff file and starts the only session there will be: it sets
an ``HttpOnly``, ``SameSite=Strict``, host-only cookie (renewed with each
request, so it expires soon after the server does), and
``flib ui`` says "session started". The token never works again. If it comes
back from a client without the session, someone else has it: the session is
dropped, the server ends and ``flib ui`` warns; for ``STOLEN_LINGER`` every page
then says why, so the rightful tab learns it too. A stale link, a missing or
wrong cookie or an ended session get the "session ended" page; before the link was
opened, a page that says the session has not started yet (#127).

Every request, before anything else:

- it is read by the accepting thread, without blocking, until it has fully
  arrived (line, headers and the body they declare), within a deadline and
  size caps; only then does it get one of the few request threads;
- ``Host`` must be exactly ``<name>:<port>`` (421 otherwise), which defeats
  DNS rebinding; ``127.0.0.1``, ``localhost`` and any other name are refused;
- an ``Origin``, when sent, must be exactly the server's; ``Upgrade`` is
  refused; ``Sec-Fetch-Site``, when sent, must say same-origin (or ``none``,
  a typed or opened address, for a GET);
- only GET and POST are served. Every POST route but ``/launch`` is in
  ``POST_ROUTES`` and gets the same checks: the exact origin (``Origin``, else
  ``Sec-Fetch-Site: same-origin``), a small body with a plain length, the
  session cookie and the session's CSRF token (form field ``csrf`` or header
  ``X-Flib-CSRF``). ``POST /launch`` alone may come from the handoff file,
  whose origin is ``null``: it carries the launch token instead.

Static files come from an in-memory map of packaged resources, looked up by
exact path, so no request can reach the file system. Every response carries
a strict Content-Security-Policy (no inline script or style), ``nosniff``,
``Referrer-Policy: same-origin``, ``no-store`` and framing and cross-origin isolation headers.
Error replies say only the status. Nothing is logged: a request line can hold
the launch token.

The server ends after ``ui.idle_minutes`` without a request from the session,
on "End session" (a POST) or on SIGINT/SIGTERM. One ``flib ui`` runs at a time
(``lock.ui_lock``). The one running records its pid, port and name next to the
database (``RUNNING_NAME``, 0600); a second ``flib ui --open PAGE`` then opens
that page in the default browser, which shows it if it holds the session's
cookie (the menu bar item's entries rely on it), and exits. The name never goes
on a command line: the second one writes an *opener file* (0600, in a 0700
folder, like the handoff file) that moves the browser to ``/open?page=PAGE``,
which moves on to the page from the server's own origin so the ``Strict``
cookie goes with it. No token is involved. Without the record (or with ``--no-browser``),
the second one says so and exits, since only the first knows its token. The
clock, the idle poll and the timeouts are injectable for tests.
"""

from __future__ import annotations

import dataclasses
import errno
import hashlib
import hmac
import html
import io
import ipaddress
import json
import os
import queue
import re
import secrets
import selectors
import shutil
import signal
import socket
import socketserver
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import resources
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from file_librarian import i18n
from file_librarian import status as status_mod
from file_librarian.config import Config
from file_librarian.i18n import Msg, t
from file_librarian.i18n.messages import status as status_messages
from file_librarian.lock import AlreadyRunningError, ui_holder, ui_lock
from file_librarian.ui import (
    actions,
    api,
    markup,
    organize,
    review,
    settings,
    suggested,
    thumbnails,
    views,
)
from file_librarian.ui.page_names import Page

OPEN = "/usr/bin/open"
"""Opens the handoff file in the default browser; tests swap in a fake."""
HOST = "127.0.0.1"
HOST6 = "::1"
"""Held on the session's port too: a browser may try ``::1`` first for a ``.localhost``
name (Chrome and macOS's resolver do), and another program must not be there."""
NAME = re.compile(r"flib-[0-9a-f]{32}\.localhost")
"""The session's host name: 128 random bits under ``.localhost``, all lower case (a
browser lower-cases the host it sends)."""
COOKIE = "flib_ui"
"""The session cookie's name under the session's own host name. At ``127.0.0.1`` (no
name) it is ``flib_ui_<port>``, so two servers on two ports keep theirs apart."""
BIND_ATTEMPTS = 8
"""Free ports tried until one is free on ``::1`` as well."""


def session_name() -> str:
    """A new host name for a session, nobody else's to name."""
    return f"flib-{secrets.token_hex(16)}.localhost"


def names_resolve() -> bool:
    """Whether this Mac's resolver (the one Safari uses) gives loopback, and only
    loopback, for a ``.localhost`` name. Asked with a throwaway name, never the
    session's: a Mac that sends such names to its DNS server learns nothing."""
    try:
        found = socket.getaddrinfo(session_name(), None, proto=socket.IPPROTO_TCP)
        addresses = {str(info[4][0]).split("%", 1)[0] for info in found}
        return bool(addresses) and all(ipaddress.ip_address(a).is_loopback for a in addresses)
    except Exception:  # no answer, or an answer that is no address: not resolved
        return False


PAGES = tuple(str(page) for page in Page)
PAGE_PATHS = {page: f"/{page}" for page in PAGES}
"""Each page's address on the server; an address is only ever taken from here."""
VIEWS: dict[str, Callable[[Config, str, str], views.Page]] = {
    "activity": views.activity_page,
}
"""Pages built on the server for each request (#114): config, CSRF token, query."""
LAUNCH = "/launch"
OPEN_ROUTE = "/open"
"""Where an opener file sends the browser (``?page=PAGE``): a page that moves on to
``PAGE`` from the server's own origin. Served only under the session's name."""

MAX_THREADS = 8
"""Requests handled at once; one more gets 503 and is closed."""
REQUEST_TIMEOUT = 10.0
"""Seconds a client may take on each read or write before it is dropped."""
REQUEST_DEADLINE = 5.0
"""Seconds a client has to send its whole request: line, headers and body."""
MAX_REQUEST_LINE = 4096
MAX_HEADER_BYTES = 16 * 1024
MAX_BODY = 96 * 1024
"""Bytes of a form body, except a Settings save (``SETTINGS_MAX_BODY``); read within
``REQUEST_DEADLINE``. The most the accepting thread reads of any body."""
SETTINGS_MAX_BODY = 768 * 1024
"""Bytes of a Settings save, which posts every setting at once: as many categories as
``MAX_FORM_FIELDS`` lets the form hold, each with a name of 64 and a hint of 300
characters that may all be four-byte ones (twelve bytes each once percent-encoded).
A ``Content-Length`` has at most six digits (``_CONTENT_LENGTH``). Past ``MAX_BODY``,
the request goes to a thread once its headers are in, and its body is read only once
``_guard`` passed and the request carries the session's cookie (``_Handler._body``),
within the same deadline: nobody without the session gets the larger allowance."""
MAX_BUFFERED = 4 * 1024 * 1024
"""Bytes the accepting thread holds for all the requests still arriving, none of them
checked yet: past it, the largest is dropped (of two as large, the newest), so a
client that keeps sending loses its own request first. Above what ``MAX_PENDING``
heads take (about 3 MiB), below the 12 MiB that 128 bodies of ``MAX_BODY`` could."""
MAX_FORM_FIELDS = 1000
"""Fields of a form body or a query: the search form has a chip per category; the
Settings page's one form has six per category, the kinds of document and its values."""
IDLE_POLL_SECONDS = 1.0
CLOSE_GRACE = 1.0
"""Seconds a request in progress may take to finish once the server ends."""

REFERRER_POLICY = "same-origin"
CSRF_FIELD = "csrf"
CSRF_HEADER = "X-Flib-CSRF"
FORM = "application/x-www-form-urlencoded"
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "require-trusted-types-for 'script'"
)
SECURITY_HEADERS = (
    ("Content-Security-Policy", CSP),
    ("X-Content-Type-Options", "nosniff"),
    # Not "no-referrer": under it a browser sends ``Origin: null`` on a same-origin
    # form post, which ``_guard`` must refuse. "same-origin" sends a referrer (and the
    # origin) to this server only; nothing goes to another site.
    ("Referrer-Policy", REFERRER_POLICY),
    ("Cache-Control", "no-store"),
    ("X-Frame-Options", "DENY"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
)
ALLOWED_METHODS = "GET, POST"
_CONTENT_LENGTH = re.compile(r"[0-9]{1,6}")

_TEXT = "text/plain; charset=utf-8"
_HTML = "text/html; charset=utf-8"
_JSON = "application/json"
_PNG = "image/png"
_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}
ENDED = {
    "idle": "term.ui.ended.idle",
    "ended": "term.ui.ended.ended",
    "signal": "term.ui.ended.signal",
    "closed": "term.ui.ended.closed",
    "stolen": "term.ui.ended.stolen",
}
"""Why ``flib ui`` ended, as message ids (the terminal's words)."""
STOLEN_WARNING = "term.ui.stolen"
UNNAMED_WARNING = "term.ui.unnamed"
PRIVATE_ADDRESS = "term.ui.private_address"
UNCONFIRMED = "term.ui.unconfirmed"
"""What ``flib ui`` says in the terminal, as message ids: said in the language of
the moment (the command line's, set from the configuration)."""
HANDOFF_NAME = "open-file-librarian.html"
HANDOFF = """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<title>{title}</title>
</head>
<body>
<form id="launch" method="post" action="{action}">
<input type="hidden" name="token" value="{token}">
</form>
<p id="state">{opening}</p>
<noscript><p>{no_script}</p></noscript>
<script>
(function () {{
  // Posts the token once, then leaves nothing that could post it again: a
  // used token that comes back without the session ends flib ui as stolen.
  function spent() {{
    var form = document.getElementById("launch");
    if (form) {{
      form.elements.token.value = "";
      form.remove();
    }}
    document.getElementById("state").textContent = {done};
  }}
  window.addEventListener("pageshow", function (event) {{
    if (event.persisted) spent();  // shown again from the back/forward cache
  }});
  var form = document.getElementById("launch");
  if (form && form.elements.token.value) {{
    form.submit();  // the form data is taken now, before the field is cleared
    form.elements.token.value = "";
  }}
  window.setTimeout(spent, 0);  // the form goes once the post is on its way
}})();
</script>
</body>
</html>
"""
"""The handoff file: opened from disk (not served, so the server's CSP does not
apply), it posts the launch token to the server at once and then clears it,
so going back to it, a double submit or a bfcache restore cannot post it again. In
the configured language (#126); every text in it is escaped (``handoff_text``)."""
OPENER = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta http-equiv="refresh" content="0; url={url}">
<title>Opening file-librarian</title>
</head>
<body>
<p><a href="{url}">Open file-librarian</a></p>
</body>
</html>
"""
"""The opener file a second ``flib ui --open PAGE`` writes: the session's name and
port, kept off the command line of ``open``, where every account could read them."""
HANDOFF_PREFIX = "ui-launch-"
HANDOFF_STALE_SECONDS = 600.0
"""A handoff folder older than this is left over, whoever made it: a link is used
within seconds, and a ``flib ui`` whose link was never used is no loss."""
END_LINGER = 1.5
"""Seconds the server keeps serving its static files after End session, so the
"session ended" page it just sent gets its stylesheet and icon."""
STOLEN_LINGER = 60.0
"""Seconds the server keeps answering after a theft of the launch link (#127): every
page is the "ended because the link was opened twice" page, so the rightful tab is
told why instead of finding the server gone. No session, token or cookie is left to
take; a signal (Ctrl-C) ends it at once."""
MAX_SAVED_SEARCHES = 32
"""Searches kept for ``GET /search?r=<id>`` (post, redirect, get), per server."""


class UiError(Exception):
    """The server cannot start (port in use, unknown page, not a loopback address)."""


def handoff_text(language: str, action: str, token: str) -> str:
    """The handoff file in ``language``: the catalogue's words escaped like any value
    (``markup.render``), the one for the script as a JSON string literal."""
    with i18n.using(language) as lang:
        done = json.dumps(t("handoff.done").text(), ensure_ascii=True).replace("<", "\\u003c")
        return HANDOFF.format(
            lang=lang,
            title=markup.esc(t("handoff.title").text()),
            opening=markup.render(t("handoff.opening")),
            no_script=markup.render(t("handoff.no_script")),
            done=done,
            action=html.escape(action),
            token=html.escape(token),
        )


def check_bind(host: str) -> None:
    """Refuse any address but loopback: never ``0.0.0.0``, ``::`` or a LAN address."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise UiError(f"refusing to listen on {host!r}: not a loopback address") from exc
    if not address.is_loopback:
        raise UiError(f"refusing to listen on {host}: not a loopback address")


def _hold_v6(port: int) -> socket.socket | None:
    """A listening socket on ``[::1]:<port>`` (IPv6 only), or ``None`` when this Mac has
    no ``::1``, where then nobody can listen either. Raises ``OSError`` when another
    program holds it."""
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError:  # no IPv6 at all
        return None
    try:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((HOST6, port))
        check_bind(sock.getsockname()[0])
        sock.listen(MAX_PENDING)
    except OSError as exc:
        sock.close()
        if exc.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
            return None
        raise
    except BaseException:
        sock.close()
        raise
    return sock


def handoff_root() -> Path:
    """Where handoff folders go (tests point it at a temporary folder)."""
    return user_temp_dir()


def user_temp_dir() -> Path:
    """The per-user temporary folder macOS gives each account (``/var/folders/.../T``:
    mode 0700, on the boot volume, not backed up or indexed), never next to the
    database, which may sit on a volume where file modes mean nothing. Falls back
    to Python's temporary folder, where ``mkdtemp`` still makes a 0700 folder with
    a random name."""
    try:
        path = os.confstr("CS_DARWIN_USER_TEMP_DIR")
    except (ValueError, OSError):
        path = None
    if path:
        root = Path(path)
        with suppress(OSError):
            info = root.stat()
            if root.is_dir() and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                return root
    return Path(tempfile.gettempdir())


def sweep_handoffs(root: Path, *, now: float | None = None, mine: bool = False) -> None:
    """Remove handoff folders a ``flib ui`` that did not end cleanly left behind
    (and opener folders, named after the server they open).

    ``ui_lock`` is per database, but the folders share the account's temporary
    folder: another ``flib ui`` (another configuration) may be running. So only a
    folder that is provably stale goes: its owner (the process id in its name) is
    gone, or it is older than ``HANDOFF_STALE_SECONDS``. With ``mine``, a ``flib ui``
    that ends also removes every folder named after itself."""
    moment = time.time() if now is None else now
    with suppress(OSError):
        for entry in root.iterdir():
            if not entry.name.startswith(HANDOFF_PREFIX):
                continue
            with suppress(OSError):
                info = entry.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                    continue
                old = moment - info.st_mtime > HANDOFF_STALE_SECONDS
                owner = _handoff_owner(entry.name)
                ours = mine and owner == os.getpid()
                if ours or old or (owner is not None and not _alive(owner)):
                    shutil.rmtree(entry, ignore_errors=True)


def _handoff_owner(name: str) -> int | None:
    """The process id a handoff folder's name records (``ui-launch-<pid>-...``)."""
    head = name.removeprefix(HANDOFF_PREFIX).split("-", 1)[0]
    return int(head) if head.isdigit() and len(head) < 10 else None


def _alive(pid: int) -> bool:
    """Whether process ``pid`` exists (signal 0 checks without sending anything)."""
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # it exists but belongs to someone else
        return True
    return True


def load_assets() -> dict[str, tuple[bytes, str]]:
    """``/static/<name>`` -> (contents, type), read once from the package."""
    found: dict[str, tuple[bytes, str]] = {}
    for entry in (resources.files("file_librarian.ui") / "static").iterdir():
        kind = _TYPES.get("." + entry.name.rpartition(".")[2])
        if entry.is_file() and kind is not None:
            found[f"/static/{entry.name}"] = (entry.read_bytes(), kind)
    icon = resources.files("file_librarian") / "assets" / "icon-1024.png"
    found["/static/icon.png"] = (icon.read_bytes(), "image/png")
    found["/favicon.ico"] = found["/static/icon.png"]  # what a browser asks for anyway
    return found


def load_pages() -> dict[str, str]:
    """Page name -> its HTML, with ``{{csrf}}`` where the session's token goes."""
    folder = resources.files("file_librarian.ui") / "pages"
    return {
        entry.name.removesuffix(".html"): entry.read_text(encoding="utf-8")
        for entry in folder.iterdir()
        if entry.name.endswith(".html")
    }


def same(given: str, expected: str) -> bool:
    """Constant-time comparison of two tokens."""
    return hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode("utf-8"))


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    csrf: str
    secret: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    """Keys what pages name in addresses (a review group, #115): never sent anywhere."""


class Ui:
    """One server, its one session and its idle timer. ``start`` serves in threads.

    ``on_event`` hears ``"started"`` when the launch token starts the session
    and ``"stolen"`` when a used token comes back without it (from a request
    thread; never with the token).
    """

    def __init__(
        self,
        config: Config,
        *,
        page: str = "status",
        port: int = 0,
        idle_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        poll_seconds: float = IDLE_POLL_SECONDS,
        max_threads: int = MAX_THREADS,
        request_timeout: float = REQUEST_TIMEOUT,
        request_deadline: float = REQUEST_DEADLINE,
        close_grace: float = CLOSE_GRACE,
        end_linger: float | None = None,
        stolen_linger: float | None = None,
        on_event: Callable[[str], None] = lambda event: None,
        config_path: Path | None = None,
        named: bool = True,
        pictures: thumbnails.Thumbnails | None = None,
        launcher: organize.Launcher | None = None,
    ) -> None:
        if page not in PAGES:
            raise UiError(f"no page {page!r}; one of: {', '.join(PAGES)}")
        self.config = config
        # Absolute: Organize now's run works in `/`, where a relative path names nothing.
        self.config_path = None if config_path is None else config_path.absolute()
        """The configuration file the Settings page reads and changes (#117); ``None``:
        it only says so."""
        self.page = page
        self.idle_seconds = config.ui.idle_minutes * 60.0 if idle_seconds is None else idle_seconds
        self.request_timeout = request_timeout
        self.request_deadline = request_deadline
        self._grace = min(close_grace, request_timeout)
        self.end_linger = END_LINGER if end_linger is None else end_linger
        self.stolen_linger = STOLEN_LINGER if stolen_linger is None else stolen_linger
        self._searches: OrderedDict[str, tuple[str, dict[str, list[str]]]] = OrderedDict()
        self._outcomes: OrderedDict[str, tuple[str, actions.Outcome]] = OrderedDict()
        self.saving = threading.Lock()
        """One Save of the settings at a time: a double-clicked Save waits for the first,
        then is recognised as its repeat (``saved_again``)."""
        self._last_save: tuple[str, bytes, str, str] | None = None
        self.assets = load_assets()
        self.pages = load_pages()
        self.thumbnails = (
            thumbnails.Thumbnails(index=config.database) if pictures is None else pictures
        )
        """The Review page's pictures (#155): made one at a time, kept by content."""
        self.organizer = organize.Organizer(launcher or organize.launch)
        """Organize now: the one ``flib run`` this server started, if any. The run is a
        process of its own that the server's end never stops (``organize``)."""
        self.text_key = views.TextKey()
        """The key of search inside files, read at the first search that needs it."""
        self.reason: str | None = None
        self.on_event = on_event
        self._clock = clock
        self._poll = poll_seconds
        self._lock = threading.Lock()
        self._launch: str | None = secrets.token_urlsafe(32)
        self._burned: str | None = None
        self._stolen = False
        self._session: Session | None = None
        self._handoff: Path | None = None
        self._last = clock()
        self._stops: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        self._heads: _Heads | None = None
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)
        self.named = named
        """Served under a random ``.localhost`` name (#125); ``False``: at ``127.0.0.1``,
        where every server on loopback gets the cookie (``names_resolve`` said no)."""
        try:
            self._server, self._listener6 = self._bind(port, max_threads)
        except BaseException as exc:
            self._wake_r.close()
            self._wake_w.close()
            if isinstance(exc, OSError):
                where = f"{HOST}:{port}" + (f" and [{HOST6}]:{port}" if named else "")
                raise UiError(f"cannot listen on {where}: {exc.strerror or exc}") from exc
            raise
        self.port: int = self._server.server_address[1]
        self.host_name = session_name() if named else HOST
        self.origin = f"http://{self.host_name}:{self.port}"
        self.url = f"{self.origin}/"
        self.launch_url = f"{self.origin}{LAUNCH}?token={self._launch}"
        self.hosts = frozenset({f"{self.host_name}:{self.port}"})
        self.cookie_name = COOKIE if named else f"flib_ui_{self.port}"
        self.cookie_seconds = int(self.idle_seconds) + 60
        """The cookie's ``Max-Age``, renewed by each request of the session: it outlives
        the idle timer by a minute, so a session's cookie does not outlast it for long."""

    def _bind(self, port: int, max_threads: int) -> tuple[_HttpServer, socket.socket | None]:
        """``127.0.0.1:<port>`` and, under a name, ``[::1]:<port>``: a free port is
        tried again until both are this server's."""
        for _ in range(BIND_ATTEMPTS if port == 0 else 1):
            server = _HttpServer(self, port, max_threads)
            if not self.named:
                return server, None
            try:
                return server, _hold_v6(server.server_address[1])
            except BaseException as exc:
                server.server_close()
                # Only a free port taken on ::1 is tried again (an asked-for one runs once).
                if not isinstance(exc, OSError) or exc.errno != errno.EADDRINUSE:
                    raise
        raise OSError(errno.EADDRINUSE, "no free port on both 127.0.0.1 and ::1")

    # --- lifecycle ---
    #
    # One thread, "flib-ui", accepts connections and reads each request (line,
    # headers and a body of the length it declares) without blocking; only a
    # whole request goes to a request thread, so a client that sends nothing, or
    # a byte at a time, never holds one. The same thread checks the idle timer
    # and the request deadline and, when asked to stop, closes everything and
    # joins every request thread before ``wait`` returns. ``stop`` takes no lock (a
    # reentrant queue and a byte on a socket pair), so it is safe from a signal
    # handler, even one that interrupts another; a handler that took a lock
    # could deadlock the main thread.

    def start(self) -> None:
        # Pictures of files no longer in review go now, and again when the server ends.
        self.thumbnails.keep_in_review(self.config)
        self._thread = threading.Thread(target=self._serve, name="flib-ui", daemon=True)
        self._thread.start()

    def _listeners(self) -> tuple[socket.socket, ...]:
        held = () if self._listener6 is None else (self._listener6,)
        return (self._server.socket, *held)

    def _close_listeners(self) -> None:
        self._server.server_close()
        if self._listener6 is not None:
            self._listener6.close()

    def _serve(self) -> None:
        listeners = self._listeners()
        tick = min(self._poll, self.request_deadline / 2)
        try:
            with selectors.DefaultSelector() as selector:
                self._heads = heads = _Heads(selector, self._server, self.request_deadline)
                for listener in listeners:
                    listener.setblocking(False)
                    selector.register(listener, selectors.EVENT_READ)
                selector.register(self._wake_r, selectors.EVENT_READ)
                try:
                    while (reason := self._next_reason()) is None:
                        self._turn(selector, listeners, heads, tick)
                    if reason in ("ended", "stolen"):
                        # The page that says so asks for its stylesheet next: serve
                        # it (there is no session any more) unless told to stop. After
                        # a theft, the rightful tab's next page says why, too.
                        linger = self.end_linger if reason == "ended" else self.stolen_linger
                        until = time.monotonic() + linger
                        while time.monotonic() < until and self._stops.empty():
                            self._turn(selector, listeners, heads, min(tick, 0.05))
                finally:
                    heads.close_all()
        except Exception:  # the server ends rather than hang
            reason = "closed"
        self.reason = reason
        try:
            self._close_listeners()
            # First, so a request waiting for a picture gets its answer within the grace.
            self.thumbnails.close()
            self._server.close_connections(self._grace)
            self.remove_handoff()
            self.thumbnails.keep_in_review(self.config)
        finally:
            self._done.set()

    def _turn(
        self,
        selector: selectors.BaseSelector,
        listeners: tuple[socket.socket, ...],
        heads: _Heads,
        tick: float,
    ) -> None:
        for key, _ in selector.select(tick):
            if key.fileobj in listeners:
                self._accept(heads, key.fileobj)
            elif key.fileobj is self._wake_r:
                self._drain_wake()
            else:
                heads.readable(key.fileobj)
        heads.expire()
        self._server.drop_late(self.request_deadline)

    def _next_reason(self) -> str | None:
        try:
            return self._stops.get_nowait()
        except queue.Empty:
            pass
        with self._lock:
            idle = self._clock() - self._last
        return "idle" if idle >= self.idle_seconds else None

    def _accept(self, heads: _Heads, listener: socket.socket) -> None:
        while True:
            try:
                request, address = listener.accept()
            except OSError:  # nothing more to accept, or gone before it was
                return
            heads.add(request, address)

    def _drain_wake(self) -> None:
        with suppress(OSError):
            while self._wake_r.recv(64):
                pass

    def stop(self, reason: str) -> None:
        """Ask the server to end; the first reason given is kept. Takes no lock."""
        self._stops.put(reason)
        # Full (a wake-up is already pending) or closed (the server has ended).
        with suppress(OSError):
            self._wake_w.send(b"\0")

    def wait(self, timeout: float | None = None) -> str | None:
        """Why the server ended, once it has; ``None`` while it still runs."""
        return self.reason if self._done.wait(timeout) else None

    def close(self) -> None:
        """End the server and wait until no thread, socket or handoff file of it is left."""
        if self._thread is None:
            self.reason = self.reason or "closed"
            self._close_listeners()
            self.remove_handoff()
            self.thumbnails.close()
            self._done.set()
        else:
            self.stop("closed")
            self._thread.join()
        self._wake_r.close()
        self._wake_w.close()

    # --- the handoff file ---

    def write_handoff(self) -> Path:
        """The page that hands the launch token to the browser, readable by the user only."""
        with self._lock:
            token = self._launch
        if token is None:
            raise UiError("the launch link is already used")
        # A random name, mode 0700; the file inside is new (O_EXCL) and never a
        # link someone planted (O_NOFOLLOW).
        prefix = f"{HANDOFF_PREFIX}{os.getpid()}-"  # so a sweep can tell it is ours
        folder = Path(tempfile.mkdtemp(prefix=prefix, dir=handoff_root()))
        path = folder / HANDOFF_NAME
        text = handoff_text(self.config.language, self.origin + LAUNCH, token)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self._handoff = path
        return path

    def remove_handoff(self) -> None:
        with self._lock:
            path, self._handoff = self._handoff, None
        if path is not None:
            shutil.rmtree(path.parent, ignore_errors=True)

    # --- session ---

    def cookie(self, value: str, *, seconds: int | None = None) -> str:
        """The ``Set-Cookie`` value for the session: host-only (no ``Domain``), so under
        the session's name no other host, and so no other server, ever gets it."""
        age = self.cookie_seconds if seconds is None else seconds
        return f"{self.cookie_name}={value}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict"

    def touch(self) -> None:
        with self._lock:
            self._last = self._clock()

    def redeem(self, token: str) -> Session | None:
        """The launch token, once: the session it starts, or ``None``."""
        with self._lock:
            if self._launch is None or not same(token, self._launch):
                return None
            self._burned, self._launch = self._launch, None
            self._session = Session(secrets.token_urlsafe(32), secrets.token_urlsafe(32))
            session = self._session
        self.remove_handoff()
        self.touch()
        self.on_event("started")
        return session

    def burned(self, token: str) -> bool:
        """Whether ``token`` is the launch token, already used."""
        with self._lock:
            used = self._burned
        return used is not None and same(token, used)

    def stolen(self) -> None:
        """The used token came back without the session: drop it and end (once: the
        token coming back again while the server ends changes nothing)."""
        with self._lock:
            again, self._stolen = self._stolen, True
        self.end_session()
        if not again:
            self.on_event("stolen")
            self.stop("stolen")

    def no_session_page(self) -> str:
        """The packaged page for a browser without the session (#127): the link was
        stolen; the session goes on elsewhere; it has not started yet (the launch link
        is still unused); or it ended. Says nothing a client without the token could
        use: no token, no cookie, nothing of the session."""
        with self._lock:
            if self._stolen:
                return "stolen"
            if self._session is not None:
                return "elsewhere"
            return "waiting" if self._launch is not None else "ended"

    def end_session(self) -> None:
        with self._lock:
            self._session = None
            self._searches.clear()
            self._outcomes.clear()
            self._last_save = None

    def live(self) -> bool:
        """Whether a session is going on (in some browser)."""
        with self._lock:
            return self._session is not None

    def save_search(self, session: Session, fields: dict[str, list[str]]) -> str:
        """Keep a search form for ``GET /search?r=<id>``; its random id."""
        key = secrets.token_urlsafe(12)
        with self._lock:
            self._searches[key] = (session.id, fields)
            while len(self._searches) > MAX_SAVED_SEARCHES:
                self._searches.popitem(last=False)
        return key

    def saved_search(self, session: Session, key: str) -> dict[str, list[str]] | None:
        """A search this session kept, or ``None`` (unknown, dropped, another session)."""
        with self._lock:
            found = self._searches.get(key)
            if found is None or not same(found[0], session.id):
                return None
            self._searches.move_to_end(key)
            return found[1]

    def keep_outcome(self, session: Session, outcome: actions.Outcome) -> str:
        """Keep what an action did for the page it redirects to (``?n=<id>``)."""
        key = secrets.token_urlsafe(12)
        with self._lock:
            self._outcomes[key] = (session.id, outcome)
            while len(self._outcomes) > MAX_SAVED_SEARCHES:
                self._outcomes.popitem(last=False)
        return key

    def note_save(
        self, session: Session, body: bytes, location: str, pin: str, *, route: str
    ) -> None:
        """The Save that just wrote the file: its request (a digest of its body: the
        token, the pin, every field), where its outcome is, and the file's pin as it
        left it. One, the last. ``route``: part of the digest, so a body sent to another
        route is never taken for its repeat."""
        digest = _request_digest(route, body)
        with self._lock:
            self._last_save = (session.id, digest, location, pin)

    def saved_again(self, session: Session, body: bytes, pin: str, *, route: str) -> str | None:
        """Where the outcome of the Save that just wrote the file is, when ``body`` is
        exactly that Save's request again from this session (a double click, a resent
        form) and the file is still as that Save left it (``pin``, now): it is answered
        with the same outcome, never refused as stale by the pin the first one changed.
        Any field different, or the file changed since (Restore, an edit by hand), is
        another Save."""
        digest = _request_digest(route, body)
        with self._lock:
            last = self._last_save
        if last is None or not same(last[0], session.id) or not same(last[3], pin):
            return None
        return last[2] if hmac.compare_digest(last[1], digest) else None

    def kept_outcome(self, session: Session, key: str) -> actions.Outcome | None:
        """An outcome this session kept, or ``None`` (unknown, dropped, another session)."""
        with self._lock:
            found = self._outcomes.get(key)
            if found is None or not same(found[0], session.id):
                return None
            return found[1]

    def session(self, session_id: str) -> Session | None:
        with self._lock:
            current = self._session
        if current is None or not same(session_id, current.id):
            return None
        return current


SAVE_ROUTE = "/settings/save"


def _request_digest(route: str, body: bytes) -> bytes:
    """A request as its repeat is recognised: the route and the exact body."""
    return hashlib.sha256(route.encode("ascii") + b"\0" + body).digest()


MAX_PENDING = 128
"""Connections whose request has not fully arrived; one more drops the oldest."""
MAX_HEAD = MAX_REQUEST_LINE + MAX_HEADER_BYTES + 4096
"""Bytes of request line and headers read before the request is refused (the
headers' own limits, plus their names, separators and line ends)."""
LINGER = 1.0
"""Seconds a refused connection is drained, so the client reads the refusal
instead of a reset."""
_HEAD_END = re.compile(rb"\r?\n\r?\n")
_LENGTH_HEADER = re.compile(rb"\ncontent-length:[ \t]*([0-9]{1,6})[ \t]*(?=\r?\n)", re.IGNORECASE)
# Any line that names the header at all, however it is spelled: one that
# ``_LENGTH_HEADER`` does not match exactly is refused, never left for
# ``http.client`` to read its own way.
_ANY_LENGTH_HEADER = re.compile(rb"\n[ \t]*content-length[ \t]*:", re.IGNORECASE)
# What some parser behind http.client takes for a line break where this one sees none:
# a CR not followed by LF, other control characters, NEL (0x85 as Latin-1).
_ODD_BREAK = re.compile(rb"\r(?!\n)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85]")


def body_limit(path: str) -> int:
    """The most bytes a POST to ``path`` may carry."""
    return SETTINGS_MAX_BODY if path == SAVE_ROUTE else MAX_BODY


def ambiguous_head(head: bytes) -> bool:
    """The request line and headers could be read two ways: a byte some parser takes
    for a line break, or a ``Content-Length`` line not spelled exactly. Refused (400)
    in the accepting thread and again by the handler, never left for ``http.client``."""
    if _ODD_BREAK.search(head):
        return True
    return len(_LENGTH_HEADER.findall(head)) != len(_ANY_LENGTH_HEADER.findall(head))


@dataclass(slots=True)
class _Pending:
    address: Any
    started: float = field(default_factory=time.monotonic)
    data: bytearray = field(default_factory=bytearray)
    refused: bool = False


class _Heads:
    """Connections whose request is still arriving, read in the accepting thread.

    A request goes to a request thread once its line and headers have arrived,
    with the body when it declares one plain ``Content-Length`` (several are left
    to the handler to refuse; a length line spelled any other way is refused
    here), or once the client stops sending. One that
    takes longer than the deadline is dropped, one too long is refused, and past
    ``MAX_PENDING`` the oldest is dropped.
    """

    def __init__(
        self, selector: selectors.BaseSelector, server: _HttpServer, deadline: float
    ) -> None:
        self._selector = selector
        self._server = server
        self._deadline = deadline
        self.pending: dict[socket.socket, _Pending] = {}

    def add(self, sock: socket.socket, address: Any) -> None:
        while len(self.pending) >= MAX_PENDING:
            self._forget(next(iter(self.pending)))  # the oldest: dicts keep order
        sock.setblocking(False)
        self.pending[sock] = _Pending(address)
        self._selector.register(sock, selectors.EVENT_READ)
        self.readable(sock)  # a browser sends its request with the connection

    def readable(self, sock: Any) -> None:
        pending = self.pending.get(sock)
        if pending is None:
            return
        try:
            chunk = sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if pending.refused:  # draining until the client has read the refusal
            if not chunk:
                self._forget(sock)
            return
        if not chunk:  # the client stopped sending: the handler says what is wrong
            if pending.data:
                self._hand_off(sock)
            else:
                self._forget(sock)
            return
        pending.data += chunk
        self._bound(sock)
        if sock in self.pending:
            self._check(sock, pending)

    def _bound(self, newest: socket.socket) -> None:
        """While all the requests arriving hold more than ``MAX_BUFFERED`` bytes, drop
        the largest (of two as large, the newest)."""
        held = sum(len(p.data) for p in self.pending.values())
        while held > MAX_BUFFERED and self.pending:
            # Dicts keep order, oldest first: of two as large, the later one goes.
            _, sock = max(
                enumerate(self.pending), key=lambda e: (len(self.pending[e[1]].data), e[0])
            )
            held -= len(self.pending[sock].data)
            self._forget(sock)

    def _check(self, sock: socket.socket, pending: _Pending) -> None:
        data = pending.data
        line_end = data.find(b"\n")
        if (line_end == -1 and len(data) > MAX_REQUEST_LINE) or line_end > MAX_REQUEST_LINE:
            self._refuse(sock, pending, HTTPStatus.REQUEST_URI_TOO_LONG)
            return
        end = _HEAD_END.search(data)
        if end is None:
            if len(data) > MAX_HEAD:
                self._refuse(sock, pending, HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE)
            return
        head = bytes(data[: end.end()])
        lengths = _LENGTH_HEADER.findall(head)
        if ambiguous_head(head):
            # A length line read one way here and another by the handler (``5\r\r\n``)
            # would hand off a request whose body never comes, holding a thread.
            self._refuse(sock, pending, HTTPStatus.BAD_REQUEST)
            return
        wanted = int(lengths[0]) if len(lengths) == 1 else 0
        if wanted > MAX_BODY:
            # Never more than this here, whatever the path: the handler refuses it, or
            # (a Settings save) reads it once the request is checked (``_Handler._body``).
            wanted = 0
        if len(data) - end.end() >= wanted:
            self._hand_off(sock)

    def expire(self) -> None:
        now = time.monotonic()
        for sock, pending in list(self.pending.items()):
            if pending.refused:
                if now - pending.started > LINGER:
                    self._forget(sock)
            elif now - pending.started > self._deadline:
                if pending.data:  # it started a request: say why it ends
                    self._refuse(sock, pending, HTTPStatus.REQUEST_TIMEOUT)
                else:
                    self._forget(sock)

    def close_all(self) -> None:
        for sock in list(self.pending):
            self._forget(sock)

    def _refuse(self, sock: socket.socket, pending: _Pending, code: int) -> None:
        with suppress(OSError):
            sock.send(_plain_reply(code))
            sock.shutdown(socket.SHUT_WR)
        pending.refused = True
        pending.started = time.monotonic()
        pending.data = bytearray()

    def _hand_off(self, sock: socket.socket) -> None:
        pending = self.pending.pop(sock)
        self._selector.unregister(sock)
        self._server.hand_off(sock, pending.address, bytes(pending.data), pending.started)

    def _forget(self, sock: socket.socket) -> None:
        self.pending.pop(sock, None)
        with suppress(KeyError, ValueError):
            self._selector.unregister(sock)
        sock.close()


@dataclass(slots=True)
class _Connection:
    thread: threading.Thread
    head: bytes
    """What the accepting thread read of the request; the handler reads it first."""
    started: float
    read: bool = False
    """The whole request has arrived; the deadline no longer applies."""


def _plain_reply(code: int) -> bytes:
    """A whole reply with no body, for when there is no handler to send it."""
    phrase = HTTPStatus(code).phrase
    lines = [f"HTTP/1.0 {code} {phrase}", "Server: flib"]
    lines += [f"{name}: {value}" for name, value in SECURITY_HEADERS]
    lines += [f"Content-Type: {_TEXT}", "Content-Length: 0", "Connection: close"]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


class _HttpServer(HTTPServer):
    """Accepts nothing by itself: ``Ui._serve`` accepts, this runs each request in a
    thread of its own, at most ``max_threads`` at once, and keeps track of them."""

    allow_reuse_address = False
    allow_reuse_port = False
    request_queue_size = MAX_PENDING

    def __init__(self, ui: Ui, port: int, max_threads: int) -> None:
        check_bind(HOST)
        self.ui = ui
        self._slots = threading.BoundedSemaphore(max_threads)
        self._active: dict[socket.socket, _Connection] = {}
        self._active_lock = threading.Lock()
        super().__init__((HOST, port), _Handler)

    def server_bind(self) -> None:
        # Not HTTPServer.server_bind: it looks the host name up (DNS) for nothing.
        socketserver.TCPServer.server_bind(self)
        host, port = self.socket.getsockname()[:2]
        check_bind(host)
        self.server_name = host
        self.server_port = port

    def hand_off(self, request: socket.socket, address: Any, head: bytes, started: float) -> None:
        """Serve a request that has arrived (``head`` is what was read of it) in a
        request thread of its own, or turn it away when all are busy."""
        request.setblocking(True)
        if not self._slots.acquire(blocking=False):
            with suppress(OSError):
                # Never blocks the accepting thread: the reply fits the socket buffer.
                request.setblocking(False)
                request.send(_plain_reply(HTTPStatus.SERVICE_UNAVAILABLE))
            self.shutdown_request(request)
            return
        thread = threading.Thread(
            target=self._one,
            args=(request, address),
            name="flib-ui-request",
            daemon=True,
        )
        with self._active_lock:
            self._active[request] = _Connection(thread, head, started)
        thread.start()

    def take_head(self, request: socket.socket) -> bytes:
        """What the accepting thread already read of this request, once."""
        with self._active_lock:
            connection = self._active.get(request)
            if connection is None:
                return b""
            head, connection.head = connection.head, b""
            return head

    def _one(self, request: Any, client_address: Any) -> None:
        try:
            self.finish_request(request, client_address)
        except Exception:  # noqa: S110 - a dropped client; nothing is logged
            pass
        finally:
            # Under the lock, so drop_late and close_connections never shut a
            # socket whose descriptor was just closed and reused.
            with self._active_lock:
                del self._active[request]
                self.shutdown_request(request)
            self._slots.release()

    def request_read(self, request: socket.socket) -> None:
        """The handler has the whole request: no deadline from now on."""
        with self._active_lock:
            if (connection := self._active.get(request)) is not None:
                connection.read = True

    def drop_late(self, deadline: float) -> None:
        """Cut off every client that has not sent its whole request in ``deadline``
        seconds, however slowly it trickles bytes in."""
        now = time.monotonic()
        with self._active_lock:
            for request, connection in self._active.items():
                if not connection.read and now - connection.started > deadline:
                    with suppress(OSError):
                        request.shutdown(socket.SHUT_RDWR)

    def close_connections(self, grace: float) -> None:
        """Let requests in progress finish for up to ``grace`` seconds, then cut the
        rest off; returns once every request thread has ended."""
        deadline = time.monotonic() + grace
        for thread in self._threads():
            thread.join(max(0.0, deadline - time.monotonic()))
        with self._active_lock:
            for request in self._active:
                with suppress(OSError):
                    request.shutdown(socket.SHUT_RDWR)
        for thread in self._threads():
            thread.join()

    def _threads(self) -> list[threading.Thread]:
        with self._active_lock:
            return [connection.thread for connection in self._active.values()]


class _Prefixed(io.RawIOBase):
    """Reads ``head`` first, then the socket: what a request handler reads."""

    def __init__(self, head: bytes, sock: socket.socket) -> None:
        super().__init__()
        self._head = memoryview(head)
        self._sock = sock

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if self._head:
            n = min(len(buffer), len(self._head))
            buffer[:n] = self._head[:n]
            self._head = self._head[n:]
            return n
        return self._sock.recv_into(buffer)


class _Reject(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class _Handler(BaseHTTPRequestHandler):
    server: _HttpServer
    protocol_version = "HTTP/1.0"
    server_version = "flib"
    sys_version = ""
    _replied = False
    _posted = b""
    _guarded = False
    _renew: str | None = None
    """The session id of this request's cookie: the reply renews its ``Max-Age``."""
    _head = b""
    """The request as the accepting thread read it, before ``http.client`` parsed it."""

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(self.server.ui.request_timeout)
        # The accepting thread already read the request (or most of it).
        self.rfile.close()
        self._head = self.server.take_head(self.connection)
        raw = _Prefixed(self._head, self.connection)
        self.rfile = io.BufferedReader(raw)

    def log_message(self, format: str, *args: Any) -> None:
        """Never log: a request line can hold the launch token."""

    def version_string(self) -> str:
        return "flib"

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Every error says its status and nothing else, with a status line and
        the security headers even when the request line made no sense."""
        self.close_connection = True
        if self._replied:
            return
        if self.request_version in ("HTTP/0.9", ""):
            self.request_version = "HTTP/1.0"  # else http.server sends a bare body
        headers = [("Allow", ALLOWED_METHODS)] if code == HTTPStatus.METHOD_NOT_ALLOWED else []
        self._reply(code, f"{HTTPStatus(code).phrase}\n".encode(), _TEXT, headers)

    # --- methods ---

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _not_allowed(self) -> None:
        self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

    do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = _not_allowed

    def _handle(self) -> None:
        # The words of every page: the running configuration's language, read per
        # request, so a change on the Settings page applies from the next one (#126).
        i18n.use(self.server.ui.config.language)
        markup.DEMO.set(self.server.ui.config.provider.name == "fake")
        try:
            if self.command != "POST":  # a GET has no body: it has all arrived
                self.server.request_read(self.connection)
            path = urlsplit(self.path).path
            self._guard(path)
            self._guarded = True  # from here on, a refusal may be a page
            body = self._body(body_limit(path)) if self.command == "POST" else b""
            self.server.request_read(self.connection)
            # Only the session keeps the server alive (the launch exchange too,
            # in ``Ui.redeem``): anything else may knock on the port forever.
            if (session := self._session()) is not None:
                self.server.ui.touch()
                self._renew = session.id  # and the cookie's Max-Age with it
            if self.command != "POST":
                self._get(path)
            elif path == LAUNCH:
                self._launch_from_handoff(body)
            else:
                self._post(path, body)
        except _Reject as reject:
            if self._guarded and reject.code in PROBLEMS and self._wants_html():
                self._problem(reject.code)
            else:
                self.send_error(reject.code)
        except Exception:  # a bug must still get a reply, and never a traceback
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    def _guard(self, path: str) -> None:
        ui = self.server.ui
        if len(self.requestline) > MAX_REQUEST_LINE:
            raise _Reject(HTTPStatus.REQUEST_URI_TOO_LONG)
        if sum(len(k) + len(v) for k, v in self.headers.items()) > MAX_HEADER_BYTES:
            raise _Reject(HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE)
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in ui.hosts:
            raise _Reject(HTTPStatus.MISDIRECTED_REQUEST)
        # http.server already turns a leading "//" into "/".
        if not self.path.startswith("/"):
            raise _Reject(HTTPStatus.BAD_REQUEST)
        if self.headers.get("Upgrade") is not None:
            raise _Reject(HTTPStatus.BAD_REQUEST)
        origins = self.headers.get_all("Origin") or []
        sites = self.headers.get_all("Sec-Fetch-Site") or []
        if len(origins) > 1 or len(sites) > 1:
            raise _Reject(HTTPStatus.FORBIDDEN)
        origin = origins[0] if origins else None
        site = sites[0] if sites else None
        if path == LAUNCH and self._speculative():
            # A browser may prerender a typed address before Enter: that must
            # not use the token (nor count as its theft).
            raise _Reject(HTTPStatus.FORBIDDEN)
        if self.command == "POST" and path == LAUNCH:
            if urlsplit(self.path).query:
                raise _Reject(HTTPStatus.BAD_REQUEST)  # the token goes in the body only
            # The handoff file is a page on disk: its origin is "null", and a
            # browser may call its form post cross-site. The launch token in the
            # body is what is checked; it stays exact-origin otherwise.
            if origin not in (None, "null", ui.origin):
                raise _Reject(HTTPStatus.FORBIDDEN)
            if site == "same-site":
                raise _Reject(HTTPStatus.FORBIDDEN)
            return
        if self.command == "GET" and path == OPEN_ROUTE and ui.named:
            # An opener file is a page on disk too: its navigation is cross-site. The
            # page served here holds nothing and only moves on, from this origin, to
            # a page that then needs the cookie. Same-site would be this name on
            # another port: never.
            if origin is not None or site == "same-site":
                raise _Reject(HTTPStatus.FORBIDDEN)
            return
        if origin is not None and origin != ui.origin:
            raise _Reject(HTTPStatus.FORBIDDEN)
        allowed_sites = ("same-origin",) if self.command == "POST" else ("same-origin", "none")
        if site is not None and site not in allowed_sites:
            raise _Reject(HTTPStatus.FORBIDDEN)
        if self.command == "POST" and origin is None and site != "same-origin":
            raise _Reject(HTTPStatus.FORBIDDEN)

    def _speculative(self) -> bool:
        """A prefetch or prerender, not the user opening the page."""
        purposes = [*self.headers.get_all("Sec-Purpose", []), *self.headers.get_all("Purpose", [])]
        return any(
            word.strip().lower() in ("prefetch", "prerender")
            for value in purposes
            for word in value.split(";")
        )

    def _session(self) -> Session | None:
        """The session, if any cookie of that name holds it: a cookie another app
        on 127.0.0.1 set with the same name must not shadow the real one."""
        name = self.server.ui.cookie_name
        found: Session | None = None
        for header in self.headers.get_all("Cookie") or []:
            for part in header.split(";"):
                key, sep, value = part.strip().partition("=")
                if sep and key == name and (session := self.server.ui.session(value)):
                    found = session
        return found

    def _body(self, limit: int) -> bytes:
        """The body of a POST: one plain ``Content-Length`` of ASCII digits, no
        ``Transfer-Encoding``, at most ``limit`` bytes (``body_limit``); more than
        ``MAX_BODY`` only with the session's cookie. The length line is checked
        as it arrived, not only as ``http.client`` read it (which drops a stray
        ``\\r``)."""
        if self.headers.get_all("Transfer-Encoding"):
            raise _Reject(HTTPStatus.BAD_REQUEST)
        end = _HEAD_END.search(self._head)
        head = self._head[: end.end()] if end else self._head
        if ambiguous_head(head):
            raise _Reject(HTTPStatus.BAD_REQUEST)
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            raise _Reject(HTTPStatus.LENGTH_REQUIRED)
        if len(lengths) != 1 or not _CONTENT_LENGTH.fullmatch(lengths[0]):
            raise _Reject(HTTPStatus.BAD_REQUEST)
        length = int(lengths[0])
        if length > limit:
            raise _Reject(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if length > MAX_BODY and self._session() is None:
            # The larger allowance of a Settings save is for the session only: refused
            # before a byte of the body is read (``_guard`` has checked the rest).
            raise _Reject(HTTPStatus.FORBIDDEN)
        body = self.rfile.read(length)
        if len(body) != length:
            raise _Reject(HTTPStatus.BAD_REQUEST)
        return body

    def _form(self, body: bytes) -> dict[str, list[str]] | None:
        """The fields of a form body, or ``None`` when the body is not a form."""
        kind = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if kind != FORM:
            return None
        try:
            return parse_qs(body.decode("utf-8", "replace"), max_num_fields=MAX_FORM_FIELDS)
        except ValueError:
            return None

    def _wants_html(self) -> bool:
        """A browser opening a page (not a script asking for JSON or a file)."""
        return "text/html" in self.headers.get("Accept", "")

    def _problem(self, code: int) -> None:
        """A refusal as a page with the menu and one sentence on what to do. Never
        says why in detail: the status and a general hint only. Before the session
        started a refused form, and after a theft any refusal, gets that page (#127)."""
        session = self._session()
        state = None if session is not None else self.server.ui.no_session_page()
        # After a theft every refusal a browser gets is that page (a 404 too); before
        # the session started, a refused form gets the page that says so.
        if state == "stolen" or (code == HTTPStatus.FORBIDDEN and state == "waiting"):
            self._ended(code)
            return
        text = PROBLEMS[code]
        if code == HTTPStatus.FORBIDDEN:
            text = STALE_FORM if session is not None else STALE_SESSION
        csrf = None if session is None else session.csrf
        self._reply(*views.problem_page(code, text, csrf), _HTML)

    # --- GET ---

    def _get(self, path: str) -> None:
        ui = self.server.ui
        if path in ui.assets:
            body, kind = ui.assets[path]
            self._reply(HTTPStatus.OK, body, kind)
            return
        if path == LAUNCH:
            try:
                tokens = parse_qs(urlsplit(self.path).query, max_num_fields=4).get("token", [])
            except ValueError as exc:
                raise _Reject(HTTPStatus.BAD_REQUEST) from exc
            self._launch(tokens, from_handoff=False)
            return
        if path == OPEN_ROUTE and ui.named:
            self._opening(urlsplit(self.path).query)
            return
        session = self._session()
        if path == thumbnails.ROUTE:
            self._thumbnail(session)
            return
        if path.startswith("/api/"):
            if session is None:
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "no session"})
            elif path == "/api/v1/status":
                self._status()
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if path in SETTINGS_PAGES:
            if session is None:
                self._ended(HTTPStatus.FORBIDDEN)
                return
            try:
                code, body = SETTINGS_PAGES[path](
                    ui.config_path, session.csrf, urlsplit(self.path).query
                )
            except views.BadRequest as exc:
                raise _Reject(HTTPStatus.BAD_REQUEST) from exc
            self._reply(code, self._over(session, code, body, "settings"), _HTML)
            return
        if path in ACTION_PAGES:
            if session is None:
                self._ended(HTTPStatus.FORBIDDEN)
            else:
                self._action_page(session, path, urlsplit(self.path).query)
            return
        if path == organize.ROUTE:
            if session is None:
                self._ended(HTTPStatus.FORBIDDEN)
                return
            try:
                code, body = organize.confirm_page(
                    ui.config_path,
                    session.csrf,
                    urlsplit(self.path).query,
                    ui.organizer.issue(session.id),
                )
            except views.BadRequest as exc:
                raise _Reject(HTTPStatus.BAD_REQUEST) from exc
            self._reply(code, self._over(session, code, body, "status"), _HTML)
            return
        if path == "/" or path[1:] in PAGES:
            query = urlsplit(self.path).query
            if session is None:
                self._ended(HTTPStatus.FORBIDDEN)
            elif path == "/":
                self._redirect(f"/{ui.page}")
            elif path == "/search":
                self._search_page(session, query)
            elif path == "/activity":
                self._activity_page(session, query)
            elif path == "/settings":
                self._settings_page(session, query)
            elif path == "/status":
                self._status_page(session, query)
            elif path[1:] in VIEWS:
                try:
                    code, body = VIEWS[path[1:]](ui.config, session.csrf, urlsplit(self.path).query)
                except views.BadRequest as exc:
                    raise _Reject(HTTPStatus.BAD_REQUEST) from exc
                self._reply(code, body, _HTML)
            else:
                if query:
                    raise _Reject(HTTPStatus.BAD_REQUEST)  # a static page takes nothing
                bundle = status_messages.bundle(i18n.current())
                page = markup.page(ui.pages[path[1:]], session.csrf, bundle, current="status")
                self._reply(HTTPStatus.OK, page.encode(), _HTML)
            return
        raise _Reject(HTTPStatus.NOT_FOUND)

    def _opening(self, query: str) -> None:
        """``GET /open?page=PAGE``, where an opener file sends the browser: a page whose
        script goes on to ``PAGE`` from this origin. It needs no session and shows
        nothing; ``PAGE`` is a fixed choice."""
        try:
            page = views.one_choice(views.query_params(query, frozenset({"page"})), "page")
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        if page is None or page not in PAGE_PATHS:
            raise _Reject(HTTPStatus.BAD_REQUEST)
        template = self.server.ui.pages["open"].replace("{{next}}", PAGE_PATHS[page])
        body = markup.page(template)
        self._reply(HTTPStatus.OK, body.encode(), _HTML)

    def _search_page(self, session: Session, query: str) -> None:
        """``GET /search``: the empty form, or a search kept by ``POST /search``
        (``?r=<id>``): the words never go in the address."""
        ui = self.server.ui
        try:
            params = views.query_params(query, frozenset({"r", "n"}))
            key = views.one_choice(params, "r")
            fields = None if key is None else ui.saved_search(session, key)
            notice = views.SEARCH_GONE if key is not None and fields is None else None
            # ``?n=<id>``: what an Open or Show in Finder from this page refused (#127).
            done = views.one_choice(params, "n")
            outcome = None if done is None else ui.kept_outcome(session, done)
            shown = review.outcome_notice(outcome, done is not None and outcome is None)
            code, body = views.search_page(
                ui.config,
                session.csrf,
                fields,
                notice=notice,
                key=key if fields is not None else None,
                outcome=shown,
                text_key=ui.text_key,
            )
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        self._reply(code, body, _HTML)

    def _activity_page(self, session: Session, query: str) -> None:
        """``GET /activity``, and with ``?n=<id>`` what an undo started here did."""
        ui = self.server.ui
        try:
            params = views.query_params(query, frozenset({"days", "n"}))
            key = views.one_choice(params, "n")
            params.pop("n", None)
            outcome = None if key is None else ui.kept_outcome(session, key)
            notice = review.outcome_notice(outcome, key is not None and outcome is None)
            rest = urlencode(params, doseq=True)
            code, body = views.activity_page(ui.config, session.csrf, rest, notice=notice)
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        self._reply(code, body, _HTML)

    def _settings_page(self, session: Session, query: str) -> None:
        """``GET /settings``, and with ``?n=<id>`` what the last change did."""
        ui = self.server.ui
        try:
            key = views.one_choice(views.query_params(query, frozenset({"n"})), "n")
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        outcome = None if key is None else ui.kept_outcome(session, key)
        gone = key is not None and outcome is None
        code, body = settings.settings_page(
            ui.config_path, session.csrf, outcome, gone=gone, running=ui.config
        )
        self._reply(code, body, _HTML)

    def _status_page(self, session: Session, query: str) -> None:
        """``GET /status``: the packaged page, its counts read by its script, with Organize
        now built here (its button, the run going on, what it did); ``?n=<id>``: why
        Organize now refused."""
        ui = self.server.ui
        try:
            key = views.one_choice(views.query_params(query, frozenset({"n"})), "n")
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        outcome = None if key is None else ui.kept_outcome(session, key)
        notice = review.outcome_notice(outcome, key is not None and outcome is None)
        self._reply(HTTPStatus.OK, self._status_html(session.csrf, notice), _HTML)

    def _status_html(self, csrf: str, notice: markup.Markup | None = None) -> bytes:
        ui = self.server.ui
        state = ui.organizer.state(ui.config)
        shown = organize.section(state)
        parts = {
            "organize": markup.join(notice, shown) if notice is not None else shown,
            "organize_action": organize.action(state),
            "refresh": organize.refresh(state),
        }
        bundle = status_messages.bundle(i18n.current())
        text = markup.page(ui.pages["status"], csrf, bundle, current="status", parts=parts)
        return text.encode()

    def _action_page(self, session: Session, path: str, query: str) -> None:
        """Review, Accept all and Undo: pages that read only, whose forms post the
        actions. ``?n=<id>`` shows what the last one did (kept on the server)."""
        ui = self.server.ui
        try:
            if path == "/review/accept":
                code, body = review.accept_page(
                    ui.config, session.csrf, query, secret=session.secret
                )
                body = self._over(session, code, body, "review")
            elif path == suggested.ROUTE:
                code, body = suggested.confirm_page(
                    ui.config, ui.config_path, session.csrf, query, secret=session.secret
                )
                body = self._over(session, code, body, "review")
            else:
                known = (
                    frozenset({"n", "page"})
                    if path == "/review"
                    else frozenset({"run", "file", "n"})
                )
                params = views.query_params(query, known)
                key = views.one_choice(params, "n")
                outcome = None if key is None else ui.kept_outcome(session, key)
                gone = key is not None and outcome is None
                if path == "/review":
                    code, body = review.review_page(
                        ui.config,
                        session.csrf,
                        outcome,
                        gone=gone,
                        secret=session.secret,
                        config_path=ui.config_path,
                        pictures=ui.thumbnails,
                        page=review.page_number(views.one_choice(params, "page")),
                    )
                else:
                    origin = self._origin()
                    code, body = review.undo_page(
                        ui.config, session.csrf, query, outcome, gone=gone, origin=origin
                    )
                    if key is None:  # the confirmation, not what an undo did
                        body = self._over(session, code, body, origin)
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        self._reply(code, body, _HTML)

    def _thumbnail(self, session: Session | None) -> None:
        """``GET /review/thumbnail?id=<id>&v=<token>``: the picture of a file in review
        (#155), always a PNG this server wrote (``thumbnails.clean_png``), never the file.

        Only an image the session's own Review page asks for: the cookie, and, when the
        browser says (``Sec-Fetch-*``), an image (``Sec-Fetch-Dest: image``) for a page of
        this origin (``same-origin``, never ``none``: not an address typed or opened). Any
        other request, a stale or unknown address, a file not in review now and any type
        or file that gets no picture is a plain 404, whatever the client accepts."""
        ui = self.server.ui
        dests = self.headers.get_all("Sec-Fetch-Dest") or []
        sites = self.headers.get_all("Sec-Fetch-Site") or []
        if (
            session is None
            or len(dests) > 1
            or (dests and dests[0] != "image")
            or (sites and sites[0] != "same-origin")
        ):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            params = views.query_params(urlsplit(self.path).query, frozenset({"id", "v"}))
            value, given = views.one_choice(params, "id"), views.one_choice(params, "v")
        except views.BadRequest:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        found = thumbnails.find(ui.config, value, given, session.secret)
        if found is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = ui.thumbnails.get(*found)
        if data is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        # ``no-store`` like every reply: the browser never keeps a picture of a file on
        # its disk, where flib could not remove it (the cache on the server is enough).
        self._reply(HTTPStatus.OK, data, _PNG)

    def _over(self, session: Session, code: int, body: bytes, origin: str) -> bytes:
        """A confirmation (200) drawn over the page it came from (``markup.over``).
        ``origin`` is one of a fixed list (Review, Activity, Settings: the one the
        confirmation belongs to, or for Undo the referring page the undo redirect also
        uses), never a value from the request. The page underneath is built with an
        empty CSRF token: no form in it could be posted, even outside ``inert``."""
        if code != HTTPStatus.OK:
            return body
        ui = self.server.ui
        behind: bytes | None = None
        shown = 0
        try:
            if origin == "review":
                shown, behind = review.review_page(
                    ui.config,
                    "",
                    None,
                    gone=False,
                    secret=session.secret,
                    config_path=ui.config_path,
                    pictures=ui.thumbnails,
                )
            elif origin == "activity":
                shown, behind = views.activity_page(ui.config, "", "")
            elif origin == "settings":
                shown, behind = settings.settings_page(
                    ui.config_path, "", None, gone=False, running=ui.config
                )
            elif origin == "status":
                shown, behind = HTTPStatus.OK, self._status_html("")
        except (views.BadRequest, views.Unreadable, OSError, sqlite3.Error):
            behind = None  # the confirmation alone: it says all it needs to
        if shown != HTTPStatus.OK:
            behind = None  # nor over a page that could not be shown as it is
        return markup.over(body, behind)

    def _origin(self) -> str:
        """The page a link to Undo was followed from, by the path of the referrer this
        server's own pages send (``Referrer-Policy: same-origin``): Review or Activity.
        Only that choice is kept; nothing of the address is shown or stored."""
        path = urlsplit(self.headers.get("Referer", "")).path
        return "review" if path == "/review" else "activity"

    def _status(self) -> None:
        try:
            data = api.status(self.server.ui.config)
        except status_mod.StatusError as exc:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
        except sqlite3.Error:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "cannot read the index"})
        else:
            self._json(HTTPStatus.OK, data)

    # --- the launch exchange ---

    def _launch_from_handoff(self, body: bytes) -> None:
        fields = self._form(body)
        if fields is None:
            raise _Reject(HTTPStatus.BAD_REQUEST)
        self._launch(fields.get("token", []), from_handoff=True)

    def _launch(self, tokens: list[str], *, from_handoff: bool) -> None:
        ui = self.server.ui
        if self._session() is not None:  # the same browser, opening the link again
            self._redirect(f"/{ui.page}")
            return
        token = tokens[0] if len(tokens) == 1 else None
        session = ui.redeem(token) if token is not None else None
        if session is None:
            if token is not None and ui.burned(token):
                ui.stolen()
            self._ended(HTTPStatus.FORBIDDEN)
            return
        cookie = ui.cookie(session.id)
        if from_handoff:
            # The post came from a page on disk, so a redirect would be a
            # cross-site chain and the SameSite=Strict cookie would not go with
            # it. This page moves on from the server's own origin instead.
            page = markup.page(ui.pages["opening"]).encode()
            self._reply(HTTPStatus.OK, page, _HTML, [("Set-Cookie", cookie)])
        else:
            self._redirect(f"/{ui.page}", [("Set-Cookie", cookie)])

    # --- POST ---

    def _post(self, path: str, body: bytes) -> None:
        """Every POST route but the launch exchange: the session cookie and the
        CSRF token (the exact origin was checked by ``_guard``), then the route."""
        session = self._session()
        if session is None:
            raise _Reject(HTTPStatus.FORBIDDEN)
        token = self._csrf_token(body)
        if token is None or not same(token, session.csrf):
            raise _Reject(HTTPStatus.FORBIDDEN)
        route = POST_ROUTES.get(path)
        if route is None:
            raise _Reject(HTTPStatus.NOT_FOUND)
        self._posted = body
        route(self, session)

    def _csrf_token(self, body: bytes) -> str | None:
        headers = self.headers.get_all(CSRF_HEADER) or []
        if headers:
            return headers[0] if len(headers) == 1 else None
        fields = self._form(body)
        values = [] if fields is None else fields.get(CSRF_FIELD, [])
        return values[0] if len(values) == 1 else None

    def _search(self, session: Session) -> None:
        """Keep the form and send the browser to ``GET /search?r=<id>`` (post, redirect,
        get): Back and Forward then work, and the words stay out of the address."""
        fields = self._fields()
        try:
            views.SearchForm.parse(fields)  # its fixed choices, before keeping it
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        fields.pop(CSRF_FIELD, None)
        self._redirect(f"/search?r={self.server.ui.save_search(session, fields)}")

    def _export(self, session: Session) -> None:
        try:
            ui = self.server.ui
            code, body, kind = views.search_csv(ui.config, self._fields(), text_key=ui.text_key)
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        if code != HTTPStatus.OK:  # a page saying why, not a file
            message = body.decode("utf-8").strip()
            self._reply(*views.problem_page(code, message, session.csrf), _HTML)
            return
        headers = [("Content-Disposition", 'attachment; filename="flib-search.csv"')]
        self._reply(code, body, kind, headers)

    def _open(self, session: Session) -> None:
        self._ask_macos(session, reveal=False)

    def _reveal(self, session: Session) -> None:
        self._ask_macos(session, reveal=True)

    def _ask_macos(self, session: Session, *, reveal: bool) -> None:
        """Ask macOS to open (or show) the file the form names by id. Asked: 204, and the
        browser stays where it was (no history entry). Refused: a browser is sent (303)
        to the page the form came from, which says why (post, redirect, get, #127), so
        Back and Forward never land on a form's reply; a script gets the status."""
        fields = self._fields()
        try:
            back = views.back_to(fields)  # checked before anything is opened
        except views.BadRequest as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        ui = self.server.ui
        code, text = views.open_by_id(ui.config, fields, reveal=reveal, program=OPEN)
        if text is None:  # asked: the browser stays on the page it was on
            self._reply(code, b"", _TEXT)
        elif back is not None and self._wants_html():
            key = ui.keep_outcome(session, actions.Outcome(text, error=True))
            self._redirect(f"{back}{'&' if '?' in back else '?'}n={key}")
        else:
            self._reply(*views.problem_page(code, text, session.csrf), _HTML)

    # --- actions (#115): each one ends in a redirect to a page that says what it did ---

    def _act(
        self,
        session: Session,
        back: str,
        do: Callable[[], actions.Outcome],
        *,
        prefix: str = "g-",
        kept: Callable[[str], None] | None = None,
    ) -> None:
        """Run one action and send the browser to ``back`` with what happened (post,
        redirect, get): reload, Back and Forward never do it again. A form the pages
        never send is a 400; a refusal is an outcome like any other."""
        try:
            outcome = do()
        except actions.Malformed as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        except actions.Refused as exc:
            outcome = exc.outcome
        key = self.server.ui.keep_outcome(session, outcome)
        anchor = f"#{prefix}{outcome.anchor}" if outcome.anchor else ""
        location = f"{back}{'&' if '?' in back else '?'}n={key}{anchor}"
        if kept is not None:  # before the reply: the browser may have gone (a 2nd click)
            kept(location)
        self._redirect(location)

    def _review_file(self, session: Session) -> None:
        fields = self._fields()

        def do() -> actions.Outcome:
            file_id, pin = actions.an_id(fields), actions.a_pin(fields)
            category = actions.one(fields, "category", required=False) or None
            name = (actions.one(fields, "name", required=False) or "").strip() or None
            if name is not None and len(name) > actions.MAX_NAME_CHARS:
                raise actions.Malformed("name")
            if category is None and name is None:
                raise actions.Refused("Pick a category or type a new name; nothing was done.")
            ui = self.server.ui
            return actions.fix_one(
                ui.config, file_id, pin, category=category, name=name, secret=session.secret
            )

        self._act(session, "/review", do)

    def _review_accept(self, session: Session) -> None:
        fields = self._fields()

        def do() -> actions.Outcome:
            key = actions.a_group(actions.one(fields, "g"))
            confirmed = actions.ids(actions.one(fields, "ids") or "")
            pin = actions.a_pin(fields)
            config = self.server.ui.config
            outcome = actions.accept_group(config, session.secret, key, confirmed, pin)
            return dataclasses.replace(outcome, anchor=key)

        self._act(session, "/review", do)

    def _review_new_category(self, session: Session) -> None:
        """Add the suggested category and move the file(s) there (#155): two writes, the
        configuration file first. One at a time with the Settings page's Saves
        (``Ui.saving``), and the exact repeat of the one that just wrote the file (a
        double click: same session, same body, the file and the files as it left them)
        is sent to its outcome, never refused as stale by its own first click. Once the
        file is written the server goes on with it, whatever the move then says."""
        ui = self.server.ui
        fields = self._fields()
        path = ui.config_path
        with ui.saving:
            now = suggested.state(ui.config, path, fields)
            again = (
                ui.saved_again(session, self._posted, now, route=suggested.ROUTE) if now else None
            )
            if again is not None:
                self._redirect(again)
                return
            wrote = False

            def do() -> actions.Outcome:
                nonlocal wrote
                outcome, saved = suggested.add_and_move(
                    ui.config, path, fields, secret=session.secret
                )
                if saved is not None and path is not None:
                    wrote = True
                    old, ui.config = ui.config, saved
                    notes = settings.after_change(old, saved, path)
                    if notes:
                        outcome = dataclasses.replace(outcome, items=(*outcome.items, *notes))
                return outcome

            def kept(location: str) -> None:
                if wrote:  # before the reply: a double click's second request may wait
                    now = suggested.state(ui.config, path, fields)
                    ui.note_save(session, self._posted, location, now, route=suggested.ROUTE)

            self._act(session, "/review", do, kept=kept)

    def _undo(self, session: Session) -> None:
        fields = self._fields()

        def do() -> actions.Outcome:
            run, file = fields.get("run"), fields.get("file")
            if (run is None) == (file is None):
                raise actions.Malformed("run or file")
            pin = actions.a_pin(fields)
            origin = actions.an_origin(fields)
            config = self.server.ui.config
            try:
                if run is not None:
                    done = actions.undo_one_run(config, actions.an_id(fields, "run"), pin)
                else:
                    done = actions.undo_one_file(config, actions.an_id(fields, "file"), pin)
            except actions.Refused as exc:
                exc.outcome = dataclasses.replace(exc.outcome, origin=origin)
                raise
            return dataclasses.replace(done, origin=origin)

        # Back where the undo started (Review or Activity), with what it did on top.
        origin = actions.an_origin(fields)
        self._act(session, f"/{origin if origin in review.ORIGINS else 'activity'}", do)

    def _organize(self, session: Session) -> None:
        """Organize now: start ``flib run`` for the saved configuration (``organize``).

        The form carries the CSRF token, a pin and a nonce, nothing else (any other
        field is a 400): no request chooses a folder, a provider or a limit. Posts are
        taken one at a time. While this server's run goes on, and for a nonce that already
        started a run (a double click, a resent form, Back then the button), the post is
        sent to the Status page, which shows that run: never a second one. A nonce this
        session was not given is refused as changed. Otherwise what a run would do is
        read again (an Ollama elsewhere is asked only now) and must match the pin of the
        page the person confirmed; a run or a simulation holding the lock refuses, as
        every refusal does, with its words on the Status page (post, redirect, get).
        Started: 303 to the Status page."""
        ui = self.server.ui
        try:
            pin, nonce = organize.a_form(self._fields())
        except actions.Malformed as exc:
            raise _Reject(HTTPStatus.BAD_REQUEST) from exc
        with ui.organizer.lock:
            given = ui.organizer.nonce(session.id, nonce)
            if ui.organizer.running() or given == "used":
                self._redirect("/status")
                return
            if given != "fresh":
                found = organize.Preview()
                refused: str | None = organize.CHANGED
            else:
                found = organize.preview(ui.config_path, posted=True)
                refused = found.refusal
                if refused is None and not same(found.pin, pin):
                    refused = organize.CHANGED
                if refused is None:
                    refused = ui.organizer.start(found, session.id, nonce)
        if refused is None:
            self._redirect("/status")
            return
        key = ui.keep_outcome(session, actions.Outcome(refused, error=not found.quiet))
        self._redirect(f"/status?n={key}")

    # --- settings (#117): each change ends in a redirect to the page, like the actions ---

    def _change_settings(
        self,
        session: Session,
        change: settings.Change,
        wrote_to: Callable[[str], None] | None = None,
    ) -> None:
        """Run one settings change; the server goes on with the configuration it saved.
        ``wrote_to``: told where the outcome is when the change wrote the file, before
        the reply is sent."""
        ui = self.server.ui
        fields = self._fields()
        wrote = False

        def do() -> actions.Outcome:
            nonlocal wrote
            if ui.config_path is None:
                raise actions.Refused(settings.NO_PATH)
            outcome, saved = change(ui.config, ui.config_path, fields)
            wrote = saved is not None
            if saved is not None:
                # The server goes on with what is saved before anything else happens.
                old, ui.config = ui.config, saved
                notes = settings.after_change(old, saved, ui.config_path)
                if notes:
                    outcome = dataclasses.replace(outcome, items=(*outcome.items, *notes))
            return outcome

        def kept(location: str) -> None:
            if wrote and wrote_to is not None:
                wrote_to(location)

        self._act(session, "/settings", do, prefix="o-", kept=kept)

    def _settings_save(self, session: Session) -> None:
        """The page's one Save. One at a time; the exact repeat of the Save that just
        wrote the file (a double click: same session, same pin, same fields) is sent to
        that Save's outcome, decided while no other Save runs: the page says "Saved.",
        not "the file changed since" because of the first click's own write."""
        ui = self.server.ui
        path = ui.config_path
        with ui.saving:
            now = settings.read(path).pin if path is not None else ""
            again = ui.saved_again(session, self._posted, now, route=SAVE_ROUTE)
            if again is not None:
                self._redirect(again)
                return
            if path is None:
                self._change_settings(session, settings.save)
                return

            # Noted before the reply is written: a double click's first request may have
            # no browser left to answer (it went on with the second), and the second must
            # still find it.
            def wrote_to(location: str) -> None:
                ui.note_save(
                    session, self._posted, location, settings.read(path).pin, route=SAVE_ROUTE
                )

            self._change_settings(session, settings.save, wrote_to)

    def _settings_category_remove(self, session: Session) -> None:
        self._change_settings(session, settings.action("category-remove"))

    def _settings_input_add(self, session: Session) -> None:
        self._change_settings(session, settings.action("input-add"))

    def _settings_input_remove(self, session: Session) -> None:
        self._change_settings(session, settings.action("input-remove"))

    def _settings_restore(self, session: Session) -> None:
        self._change_settings(session, settings.restore)

    def _settings_open(self, session: Session) -> None:
        """Open the configuration file in the default text editor: the server's own path,
        never one from the form. The page says it did (or why not)."""
        path = self.server.ui.config_path
        self._act(
            session,
            "/settings",
            lambda: settings.open_in_editor(path, OPEN, views.run_open),
            prefix="o-",
        )

    def _fields(self) -> dict[str, list[str]]:
        """The form ``_post`` already read (and found the CSRF token in)."""
        return self._form(self._posted) or {}

    def _end_session(self, session: Session) -> None:
        ui = self.server.ui
        ui.end_session()
        # Asked to stop before the reply goes (#134): once the browser has the "ended"
        # page, "ended" is the reason the server gives, whatever stops it next. The
        # reply still goes: the loop serves on for ``end_linger`` and then gives
        # requests in progress their grace.
        ui.stop("ended")
        expired = ui.cookie("", seconds=0)
        self._ended(HTTPStatus.OK, [("Set-Cookie", expired)])  # never "elsewhere": ended

    # --- replies ---

    def _ended(self, code: int, headers: Iterable[tuple[str, str]] = ()) -> None:
        """The "session ended" page, or, while a session goes on in another browser
        or window, the page that says so (and how to move it here); before the launch
        link was opened, or after it was stolen, the page that says that (#127)."""
        ui = self.server.ui
        page = markup.page(ui.pages[ui.no_session_page()])
        self._reply(code, page.encode(), _HTML, headers)

    def _redirect(self, location: str, headers: Iterable[tuple[str, str]] = ()) -> None:
        self._reply(HTTPStatus.SEE_OTHER, b"", _TEXT, [("Location", location), *headers])

    def _json(self, code: int, data: object) -> None:
        self._reply(code, json.dumps(data, ensure_ascii=False).encode(), _JSON)

    def _reply(
        self, code: int, body: bytes, kind: str, headers: Iterable[tuple[str, str]] = ()
    ) -> None:
        self._replied = True
        headers = list(headers)
        if self._renew is not None and not any(name == "Set-Cookie" for name, _ in headers):
            headers.append(("Set-Cookie", self.server.ui.cookie(self._renew)))
        self.send_response(code)
        for name, value in (*SECURITY_HEADERS, ("Content-Type", kind), *headers):
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


PROBLEMS: dict[int, str] = {
    HTTPStatus.BAD_REQUEST: t("problem.bad_request"),
    HTTPStatus.FORBIDDEN: "",  # STALE_FORM or STALE_SESSION
    HTTPStatus.NOT_FOUND: t("problem.not_found"),
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: t("problem.too_large"),
}
"""Refusals a browser gets as a page (``Accept: text/html``), with one sentence each."""
STALE_FORM = t("problem.stale_form")
STALE_SESSION = t("problem.stale_session")

ACTION_PAGES = frozenset({"/review", "/review/accept", suggested.ROUTE, "/undo"})
SETTINGS_PAGES: dict[str, Callable[[Path | None, str, str], views.Page]] = {
    "/settings/restore": settings.restore_page,
    "/settings/input-remove": settings.input_remove_page,
}
"""Confirmation pages of Settings (#117): they only read; their buttons post."""
"""Pages whose forms post actions (#115); built per request, they only read."""

PostRoute = Callable[[_Handler, Session], None]
POST_ROUTES: dict[str, PostRoute] = {
    "/session/end": _Handler._end_session,
    "/search": _Handler._search,
    "/search/export": _Handler._export,
    "/files/open": _Handler._open,
    "/files/reveal": _Handler._reveal,
    "/review/file": _Handler._review_file,
    "/review/accept": _Handler._review_accept,
    suggested.ROUTE: _Handler._review_new_category,
    "/undo": _Handler._undo,
    organize.ROUTE: _Handler._organize,
    SAVE_ROUTE: _Handler._settings_save,
    "/settings/category-remove": _Handler._settings_category_remove,
    "/settings/input-add": _Handler._settings_input_add,
    "/settings/input-remove": _Handler._settings_input_remove,
    "/settings/restore": _Handler._settings_restore,
    "/settings/open": _Handler._settings_open,
}
"""Every POST route. Each one is reached only through ``_Handler._post``, after
the exact origin, the session cookie and the CSRF token; ``POST /launch`` is the
one exception, and is not in this table."""


# --- flib ui ---------------------------------------------------------------------------


RUNNING_NAME = "flib-ui.json"
"""Next to the database while a ``flib ui`` serves: its pid and port, never its name.
The database may be on a volume that ignores ownership (FAT, exFAT, ``noowners``),
where a 0600 file is every account's to read."""
NAME_PREFIX = "ui-name-"
"""The private record of the session's name: ``ui-name-<hash of the database>.json`` in
the account's own 0700 temporary folder (``handoff_root``), never next to the database."""
MAX_RECORD = 4096


@dataclass(frozen=True, slots=True)
class Running:
    """Where the ``flib ui`` that holds the lock serves, as its record says."""

    pid: int
    port: int
    host: str
    """The session's name, or ``127.0.0.1`` for a server without one."""

    def url(self, path: str) -> str:
        return f"http://{self.host}:{self.port}{path}"


def running_path(database: Path) -> Path:
    return database.parent / RUNNING_NAME


def name_path(database: Path) -> Path:
    """The private record of the name of the ``flib ui`` serving ``database``."""
    key = hashlib.sha256(str(database.resolve()).encode("utf-8", "surrogateescape"))
    return handoff_root() / f"{NAME_PREFIX}{key.hexdigest()[:32]}.json"


def _write_private(path: Path, data: dict[str, Any]) -> None:
    """``data`` as JSON in ``path``, atomically: 0600, never written through a link."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    with suppress(OSError):
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        tmp.replace(path)


def _read_record(path: Path, *, private: bool) -> dict[str, Any] | None:
    """A record's JSON object, read without following a link, at most ``MAX_RECORD``
    bytes; ``private``: only a regular file of this account that no one else may read
    or write."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            return None
        with os.fdopen(os.dup(fd), "rb") as fh:
            raw = fh.read(MAX_RECORD + 1)
        if len(raw) > MAX_RECORD:
            return None
        data = json.loads(raw)
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    return data if isinstance(data, dict) else None


def write_running(database: Path, port: int, host: str = HOST) -> None:
    """Say where this ``flib ui`` serves, for a second ``flib ui --open PAGE`` (the menu
    bar's entries) to open that page in it. Next to the database: pid and port only.
    The name goes in the private record (``name_path``). Best effort; 0600, never
    written through a link."""
    _write_private(running_path(database), {"pid": os.getpid(), "port": port})
    _write_private(name_path(database), {"pid": os.getpid(), "port": port, "host": host})


def remove_running(database: Path, port: int | None = None, host: str | None = None) -> None:
    """Remove the records of this ``flib ui``: only those it wrote (its pid and, when
    given, its port and name), never those of a ``flib ui`` that started after it."""
    for path, private in ((running_path(database), False), (name_path(database), True)):
        data = _read_record(path, private=private)
        if data is None or data.get("pid") != os.getpid():
            continue
        if port is not None and data.get("port") != port:
            continue
        if private and host is not None and data.get("host") != host:
            continue
        with suppress(OSError):
            path.unlink()


def sweep_names(root: Path) -> None:
    """Remove private name records whose ``flib ui`` is gone (its pid no longer runs)."""
    with suppress(OSError):
        for entry in root.iterdir():
            if entry.name.startswith(NAME_PREFIX) and entry.name.endswith(".json"):
                data = _read_record(entry, private=True)
                pid = None if data is None else data.get("pid")
                if not isinstance(pid, int) or isinstance(pid, bool) or not _alive(pid):
                    with suppress(OSError):
                        entry.unlink()


def _holder_record(database: Path) -> tuple[int, int] | None:
    """The pid and port next to the database, when the pid holds the interface's lock."""
    data = _read_record(running_path(database), private=False)
    if data is None:
        return None
    pid, port = data.get("pid"), data.get("port")
    if not isinstance(pid, int) or not isinstance(port, int) or isinstance(port, bool):
        return None
    if pid != ui_holder(database) or not 0 < port < 65536:
        return None
    return pid, port


def running(database: Path) -> Running | None:
    """Where the ``flib ui`` that holds the lock serves; ``None`` when that cannot be
    confirmed. The pid and port next to the database must name the live lock holder;
    the host comes only from the private record, of this account, for that same pid
    and port, and is a session's name or ``127.0.0.1``. A host next to the database is
    never taken: on a volume that ignores ownership, another account could write it
    and steer the browser to a server of its own."""
    found = _holder_record(database)
    if found is None:
        return None
    pid, port = found
    data = _read_record(name_path(database), private=True)
    if data is None or data.get("pid") != pid or data.get("port") != port:
        return None
    host = data.get("host")
    if not isinstance(host, str) or not (host == HOST or NAME.fullmatch(host)):
        return None
    return Running(pid, port, host)


def running_port(database: Path) -> int | None:
    """The port next to the database, when its pid holds the interface's lock."""
    found = _holder_record(database)
    return None if found is None else found[1]


def write_opener(where: Running, page: str) -> Path:
    """The opener file for ``page`` of the ``flib ui`` running at ``where``: 0600, new,
    never a link, in a 0700 folder named after that server, which removes it when it
    ends (as does a later ``flib ui`` once that server is gone)."""
    folder = Path(tempfile.mkdtemp(prefix=f"{HANDOFF_PREFIX}{where.pid}-", dir=handoff_root()))
    path = folder / HANDOFF_NAME
    url = where.url(f"{OPEN_ROUTE}?{urlencode({'page': page})}")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(OPENER.format(url=html.escape(url)))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return path


def open_running(where: Running, page: str) -> str | None:
    """Open ``page`` of the ``flib ui`` running at ``where`` in the default browser; why
    it failed, or ``None``. Under a name, through an opener file: the name never goes
    on ``open``'s command line, where every account can read it with ``ps``. At
    ``127.0.0.1`` the address holds nothing secret and goes as it is."""
    if where.host == HOST:
        return open_file(where.url(PAGE_PATHS[page]))
    try:
        opener = write_opener(where, page)
    except OSError as exc:
        return type(exc).__name__
    problem = open_file(opener)
    if problem is not None:
        shutil.rmtree(opener.parent, ignore_errors=True)
    return problem


def open_file(path: Path | str) -> str | None:
    """Ask macOS to open ``path`` (a file, or a loopback address) in the default browser;
    why it failed, or ``None``."""
    try:
        # A fixed binary; the path is one argument, never parsed by a shell.
        result = subprocess.run(  # noqa: S603
            [OPEN, str(path)], capture_output=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return type(exc).__name__
    return None if result.returncode == 0 else f"open exited with {result.returncode}"


def run(
    config: Config,
    *,
    page: str = "status",
    port: int = 0,
    browser: bool = True,
    echo: Callable[[str], None] = print,
    warn: Callable[[str], None] = print,
    config_path: Path | None = None,
) -> str:
    """``flib ui``: serve until idle, ended or interrupted; why it ended.

    ``warn`` gets what belongs on stderr. Raises ``UiError`` when it cannot
    start. Returns ``"running"`` without serving when another ``flib ui`` holds
    the lock.
    """

    serving: list[Ui] = []
    releases: list[Callable[[], None]] = []

    def on_event(event: str) -> None:
        if event == "started":
            echo(t("term.ui.started"))
        elif event == "stolen":
            # The stolen page says "run `flib ui` again": make that true at once (#127).
            # This server keeps no session and serves only that page now, so it gives
            # up its records (its own only) and the lock; a new ``flib ui`` starts a
            # fresh session on a port and name of its own while this one ends.
            for server in serving:
                remove_running(config.database, server.port, server.host_name)
            for release in releases:
                release()
            warn(t("term.warning", text=t(STOLEN_WARNING)))

    if page not in PAGES:
        raise UiError(f"no page {page!r}; one of: {', '.join(PAGES)}")
    minutes = _minutes(config.ui.idle_minutes)
    ending = t("term.ui.ending", minutes=minutes, end=t("frame.end_session"))
    try:
        with ui_lock(config.database) as release_lock:
            releases.append(release_lock)
            sweep_handoffs(handoff_root())
            sweep_names(handoff_root())
            named = names_resolve()
            if not named:
                warn(t("term.warning", text=t(UNNAMED_WARNING)))
            ui = Ui(
                config,
                page=page,
                port=port,
                on_event=on_event,
                config_path=config_path,
                named=named,
            )
            serving.append(ui)
            try:
                with _signals(ui):
                    ui.start()
                    write_running(config.database, ui.port, ui.host_name)
                    if browser:
                        handoff = ui.write_handoff()
                        # Not the address: under a name, it is what keeps the cookie
                        # from other servers, and a terminal is often on screen.
                        echo(t("term.ui.opening", port=str(ui.port), ending=ending))
                        if (problem := open_file(handoff)) is not None:
                            warn(
                                t(
                                    "term.warning",
                                    text=t(
                                        "term.ui.no_browser",
                                        problem=problem,
                                        handoff=str(handoff),
                                    ),
                                )
                            )
                    else:
                        echo(f"flib ui: {ui.launch_url}")
                        echo(t("term.ui.link_once", ending=ending))
                        if ui.named:
                            echo(t(PRIVATE_ADDRESS))
                    while ui.wait(0.5) is None:
                        pass
            finally:
                # Only its own: after a theft a new flib ui may hold the records by now.
                remove_running(config.database, ui.port, ui.host_name)
                ui.close()
                sweep_handoffs(handoff_root(), mine=True)  # the opener files of its pages
            reason = ui.reason or "closed"
            echo(t("term.ui.ended", why=t(ENDED[reason], minutes=minutes)))
            return reason
    except AlreadyRunningError as exc:
        where = running(config.database) if browser else None
        if where is not None and open_running(where, page) is None:
            # The page of the session already open (the menu bar's "Review", say), in
            # the browser that holds the cookie; no token involved.
            echo(t("term.ui.opened_running", page=page))
            return "running"
        if where is None and browser and running_port(config.database) is not None:
            # Its port is known, but not that its name is this account's own: nothing
            # is opened rather than an address someone else may have chosen.
            echo(t(UNCONFIRMED))
        echo(
            t(
                "term.ui.already_running",
                error=exc.args[0],
                end=t("frame.end_session"),
                minutes=minutes,
            )
        )
        return "running"


def _minutes(count: int) -> Msg:
    return t("term.minutes", count=count)


@contextmanager
def _signals(ui: Ui) -> Iterator[None]:
    """SIGINT and SIGTERM end the server cleanly while the block runs (main thread only)."""

    def handler(signum: int, frame: FrameType | None) -> None:
        ui.stop("signal")

    previous: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, handler)
    try:
        yield
    finally:
        for number, old in previous.items():
            signal.signal(number, old)
