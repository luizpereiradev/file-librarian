"""Guards for the test suite's own safety fixtures (``tests/conftest.py``).

The autouse fixtures there (temporary HOME, no network or DNS, fake Keychain,
launchctl, sips, osascript and ``claude``, no Ollama probe) patch through the same
function-scoped ``monkeypatch`` a test receives. ``monkeypatch.undo()`` reverts
every patch on it, theirs included, so for the rest of that test it could reach
the real home folder or the network. Temporary patches go in
``with monkeypatch.context() as m:`` instead, which reverts only its own.
"""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path

import pytest

from file_librarian import keychain, scheduler, status
from tests import _diagnostics
from tests._helpers import REPO_ROOT
from tests.conftest import NetworkBlockedError

TESTS = REPO_ROOT / "tests"
UNDO = re.compile(r"\bmonkeypatch\.undo\(")


def test_no_test_undoes_the_safety_fixtures() -> None:
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{number}"
        for path in sorted(TESTS.rglob("*.py"))
        if path != Path(__file__)
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if UNDO.search(line)
    ]
    assert offenders == [], (
        "monkeypatch.undo() also reverts the autouse safety fixtures in tests/conftest.py "
        "(temporary HOME, no network, fake Keychain, launchctl, sips and claude), so the "
        "rest of the test could reach the real home folder or the network. Put temporary "
        "patches in `with monkeypatch.context() as m:` instead. Found at: " + ", ".join(offenders)
    )


def test_the_safety_fixtures_outlive_a_monkeypatch_context(
    monkeypatch: pytest.MonkeyPatch,
    fake_home: Path,
    fake_keychain: Path,
    fake_launchd: Path,
    fake_osascript: Path,
    fake_tools: Path,
) -> None:
    with monkeypatch.context() as m:
        m.setenv("HOME", "/nowhere")
        m.setattr(socket, "getaddrinfo", lambda *_a, **_k: [])
        assert os.environ["HOME"] == "/nowhere"

    # Only the context's own patches were reverted; the guards are still in place.
    assert os.environ["HOME"] == str(fake_home) and Path.home() == fake_home
    with pytest.raises(NetworkBlockedError):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(NetworkBlockedError), socket.socket() as sock:
        sock.connect(("192.0.2.1", 443))
    assert os.environ["FAKE_KEYCHAIN"] == str(fake_keychain)
    assert Path(keychain.SECURITY) == fake_tools / "keychain" / "security"
    assert os.environ["FAKE_LAUNCHD"] == str(fake_launchd)
    assert Path(scheduler.LAUNCHCTL) == fake_tools / "launchd" / "launchctl"
    assert os.environ["FAKE_OSASCRIPT_LOG"] == str(fake_osascript)
    assert Path(status.OSASCRIPT) == fake_tools / "osascript" / "osascript"


# --- a test server never asks for its own host name (#148) -------------------------------


def test_the_stock_http_server_is_refused_because_it_looks_its_name_up() -> None:
    """``HTTPServer.server_bind`` calls ``socket.getfqdn``: instant on most machines, half
    a minute on others. Under the guard it fails at once instead of stalling a test."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    with pytest.raises(NetworkBlockedError):
        ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)


def test_the_test_server_binds_without_a_name_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    from http.server import BaseHTTPRequestHandler

    from tests.fake_openai import LocalHTTPServer

    asked: list[object] = []

    def name(*args: object) -> str:
        asked.append(args)
        return "x"

    def reverse(*args: object) -> tuple[str, list[str], list[str]]:
        asked.append(args)
        return ("x", [], [])

    monkeypatch.setattr(socket, "getfqdn", name)
    monkeypatch.setattr(socket, "gethostbyaddr", reverse)
    server = LocalHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        assert asked == []
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.server_address[1] != 0
    finally:
        server.server_close()


def test_no_test_starts_a_stock_http_server() -> None:
    """Every in-process server in the tests derives from ``LocalHTTPServer`` (or is flib's
    own, which skips the lookup too)."""
    root = Path(__file__).resolve().parents[1]
    stock = re.compile(r"\b(?:Threading)?HTTPServer\(\s*\(")
    found = [
        f"{path.relative_to(root)}:{n}"
        for path in sorted(root.rglob("*.py"))
        if path.name != Path(__file__).name
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if stock.search(line)
    ]
    assert found == []


def test_a_note_is_kept_only_when_diagnostics_are_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a test could only explain from outside (who held a disk image, #162) goes
    to the diagnostics folder CI uploads; without one, nowhere."""
    with monkeypatch.context() as m:
        m.delitem(_diagnostics._state, "notes", raising=False)
        assert _diagnostics.note("detach", "nobody") is None
    with monkeypatch.context() as m:
        m.setitem(_diagnostics._state, "notes", tmp_path / "main-1.notes")
        assert _diagnostics.note("detach", "mds held it\n") == tmp_path / "main-1.notes"
        _diagnostics.note("again", "fseventsd")
    text = (tmp_path / "main-1.notes").read_text(encoding="utf-8")
    assert re.fullmatch(r"=== \S+ detach\nmds held it\n\n=== \S+ again\nfseventsd\n\n", text)
