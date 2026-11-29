"""A request head the accepting thread and ``http.client`` could read two ways is
refused at once, never handed to a request thread (security review)."""

from __future__ import annotations

import socket
import time

import pytest

from file_librarian.config import Config
from file_librarian.ui.server import Ui, ambiguous_head
from tests._helpers import UiClient, wait_for

REFUSED = [
    b"Content-Length: 5\r\r\n",
    b"Content-Length : 5\r\n",
    b"Content-Length:\r\n 5\r\n",
    b"X-A: a\rContent-Length: 5\r\n",  # a lone CR: the email parser breaks the line there
    b"Content-Length: 5\r\nContent-Length: 5\r\n",
    b"Content-Length: +5\r\n",
    b"Content-Length: 5,5\r\n",
    b"Content-Length: 5\x0b\r\n",
    b"X-A: a\x0cContent-Length: 5\r\n",
    b"X-A: a\x1cContent-Length: 5\r\n",
    b"X-A: a\x85Content-Length: 5\r\n",
]
"""Each read differently by some parser: refused with 400 straight away."""
WAITED = [
    b"Content-Length: 5\n",
    b"Content-Length: 00005\r\n",
    b"Content-Length:\t5\t\r\n",
    b"Garbage\r\nContent-Length: 5\r\n",
]
"""Read the same way by both: the body is awaited in the accepting thread."""


def _head(port: int, lines: bytes) -> bytes:
    host = f"127.0.0.1:{port}".encode()
    return (
        b"POST /launch HTTP/1.0\r\nHost: " + host + b"\r\n"
        b"Content-Type: application/x-www-form-urlencoded\r\n" + lines + b"\r\n"
    )


@pytest.mark.parametrize("lines", REFUSED + WAITED)
def test_no_head_holds_a_request_thread(loopback_network: None, cfg: Config, lines: bytes) -> None:
    ui = Ui(cfg, poll_seconds=0.01, max_threads=1, named=False)
    ui.start()
    try:
        c = UiClient(ui.port, ui.host_name)
        assert c.launch(ui.launch_url).status == 303
        with socket.create_connection(("127.0.0.1", ui.port), timeout=5) as sock:
            sock.sendall(_head(ui.port, lines))  # and never the body
            if lines in REFUSED:
                assert sock.recv(4096).startswith(b"HTTP/1.0 400")
            else:
                time.sleep(0.3)
            # No request thread is held (one that refused a request ends at once).
            wait_for(lambda: len(ui._server._active) == 0)
            assert c.get("/api/v1/status").status == 200  # the session is served
    finally:
        ui.close()


# Two plain length lines are not ambiguous: the handler refuses them as two (400).
@pytest.mark.parametrize("lines", [line for line in REFUSED if line.count(b"Length") == 1])
def test_the_handler_refuses_the_same_heads(lines: bytes) -> None:
    assert ambiguous_head(_head(1, lines))


@pytest.mark.parametrize("lines", WAITED)
def test_plain_heads_are_not_ambiguous(lines: bytes) -> None:
    assert not ambiguous_head(_head(1, lines))
