"""What a provider's trouble becomes: one plain line, a stop, or an outage that fails no
file. Every client here is a fake; nothing reaches a network."""

from __future__ import annotations

import errno
import io
import socket
import ssl
import subprocess
import urllib.error
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest

from file_librarian import credentials
from file_librarian.config import ProviderConfig
from file_librarian.models import CategoryRule, FileContext, Rules
from file_librarian.providers import claude_code, http
from file_librarian.providers.anthropic import AnthropicProvider
from file_librarian.providers.base import FatalProviderError, ProviderError
from file_librarian.providers.openai_compat import OpenAICompatProvider
from tests._helpers import FakeClient

RULES = Rules(categories=(CategoryRule("Finance"), CategoryRule("Other")), language="en")
CTX = FileContext(path=Path("/in/a.txt"), sha256="0" * 64, size_bytes=1, extension=".txt")
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def provider(error: Exception) -> AnthropicProvider:
    return AnthropicProvider(ProviderConfig(name="anthropic", model="x"), client=FakeClient(error))


def status_error(
    cls: type[anthropic.APIStatusError], status: int, kind: str = "api_error", message: str = "x"
) -> anthropic.APIStatusError:
    body = {"type": "error", "error": {"type": kind, "message": message}}
    response = httpx2.Response(status, request=REQUEST)
    return cls(f"Error code: {status} - {body}", response=response, body=body)


@pytest.mark.parametrize(
    "error",
    [
        status_error(
            anthropic.BadRequestError, 400, "invalid_request_error",
            "Your credit balance is too low to access the Anthropic API.",
        ),
        status_error(anthropic.APIStatusError, 402, "billing_error", "Payment required."),
    ],
)  # fmt: skip
def test_no_credit_stops_the_run_with_one_line(error: Exception) -> None:
    with pytest.raises(FatalProviderError) as excinfo:
        provider(error).classify(CTX, RULES)
    said = str(excinfo.value)
    assert said.startswith("Your Anthropic account has no credit for this request")
    assert "https://platform.claude.com/settings/billing" in said
    assert "{'type'" not in said  # the API's own message, never the raw body


def test_another_bad_request_fails_the_file_with_the_api_message() -> None:
    error = status_error(anthropic.BadRequestError, 400, "invalid_request_error", "too long")
    with pytest.raises(ProviderError) as excinfo:
        provider(error).classify(CTX, RULES)
    assert type(excinfo.value) is ProviderError
    assert str(excinfo.value) == "API error 400: too long"


# The three groups (``ProviderError``): an account error stops the run (above);
# ``throttled`` is load, never the file's fault; any other retryable error can be the
# server's or the file's, and fails the file with an attempt counted.


def group(error: ProviderError) -> str:
    if isinstance(error, FatalProviderError):
        return "account"
    if error.throttled:
        return "throttled"
    if error.unreachable:
        return "no connection"
    return "server or file" if error.retryable else "file"


def caused(cls: type[anthropic.APIConnectionError], cause: Exception) -> Exception:
    """The SDK's connection error as it raises it: from httpx's own."""
    error = cls(request=REQUEST)
    error.__cause__ = cause
    return error


def _response(status: int, headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(status, request=REQUEST, headers=headers or {})


@pytest.mark.parametrize(
    ("error", "expected", "unreachable", "timed_out"),
    [
        (status_error(anthropic.RateLimitError, 429), "throttled", False, False),
        (status_error(anthropic.InternalServerError, 529), "throttled", False, False),
        (status_error(anthropic.InternalServerError, 500), "server or file", False, False),
        (status_error(anthropic.InternalServerError, 503), "server or file", False, False),
        (
            caused(anthropic.APIConnectionError, httpx2.ConnectError("refused")),
            "no connection",
            True,
            False,
        ),
        (
            caused(anthropic.APITimeoutError, httpx2.ConnectTimeout("connect")),
            "no connection",
            True,
            False,
        ),
        (
            caused(anthropic.APIConnectionError, httpx2.ReadError("reset")),
            "server or file",
            False,
            False,
        ),
        (
            caused(anthropic.APITimeoutError, httpx2.ReadTimeout("read")),
            "server or file",
            False,
            True,
        ),
        (status_error(anthropic.BadRequestError, 400), "file", False, False),
        (status_error(anthropic.AuthenticationError, 401), "account", False, False),
    ],
)
def test_anthropic_errors_fall_in_their_group(
    error: Exception, expected: str, unreachable: bool, timed_out: bool
) -> None:
    with pytest.raises(ProviderError) as excinfo:
        provider(error).classify(CTX, RULES)
    assert group(excinfo.value) == expected
    assert excinfo.value.unreachable is unreachable
    assert excinfo.value.timed_out is timed_out


def test_anthropic_s_retry_after_is_kept() -> None:
    response = _response(429, {"retry-after": "7"})
    error = anthropic.RateLimitError("slow down", response=response, body=None)
    with pytest.raises(ProviderError) as excinfo:
        provider(error).classify(CTX, RULES)
    assert excinfo.value.retry_after == 7.0


def test_the_sdk_finding_no_credentials_is_a_guided_stop() -> None:
    error = TypeError('"Could not resolve authentication method."')
    with pytest.raises(FatalProviderError, match="No Anthropic API key yet"):
        provider(error).classify(CTX, RULES)


def test_no_key_anywhere_is_refused_before_any_file(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(FatalProviderError) as excinfo:
        AnthropicProvider(ProviderConfig(name="anthropic", model="x"))
    said = str(excinfo.value)
    for part in ("flib key set", "https://platform.claude.com/settings/keys", "init --local"):
        assert part in said
    assert "ant auth login" not in said


def test_the_sdk_s_own_credentials_still_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "a-token")
    assert AnthropicProvider(ProviderConfig(name="anthropic", model="x")).name == "anthropic"


def test_a_client_that_cannot_be_made_is_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**_kw: Any) -> Any:
        raise anthropic.AnthropicError("bad profile")

    monkeypatch.setattr(anthropic, "Anthropic", broken)
    with pytest.raises(FatalProviderError, match="Anthropic client error: bad profile"):
        AnthropicProvider(ProviderConfig(name="anthropic", model="x"))


@pytest.mark.parametrize(
    ("source", "value", "expected"),
    [
        ("keychain", "sk-ant-" + "k" * 20, "rejected the API key from the Keychain (…kkkk)"),
        ("env_file", "sk-ant-" + "k" * 20, "from provider.env_file"),
        ("environment", "sk-ant-" + "k" * 20, "in ANTHROPIC_API_KEY (…kkkk). Fix or unset"),
        ("none", None, "the credentials its SDK found"),
    ],
)
def test_a_rejected_key_says_which_and_how_to_replace_it(
    source: str, value: str | None, expected: str
) -> None:
    p = provider(status_error(anthropic.AuthenticationError, 401))
    p._key = credentials.ResolvedKey(value, source)
    with pytest.raises(FatalProviderError) as excinfo:
        p.classify(CTX, RULES)
    said = str(excinfo.value)
    assert expected in said and "ant auth login" not in said
    if source != "environment":
        assert "flib key set" in said


def _http_error(status: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    from email.message import Message

    found = Message()
    for name, value in (headers or {}).items():
        found[name] = value
    return urllib.error.HTTPError("http://h/v1", status, "x", found, io.BytesIO(b"{}"))


@pytest.mark.parametrize(
    ("status", "expected"),
    [(429, "throttled"), (529, "throttled"), (500, "server or file"),
     (502, "server or file"), (503, "server or file"), (408, "server or file"),
     (409, "server or file"), (401, "account"), (402, "account"), (400, "file")],
)  # fmt: skip
@pytest.mark.parametrize("name", ["openai-compat", "ollama"])
def test_http_errors_fall_in_their_group(name: str, status: int, expected: str) -> None:
    from file_librarian.providers.ollama import OllamaProvider

    if name == "ollama":
        server: OpenAICompatProvider = OllamaProvider(ProviderConfig(name="ollama", model="m"))
    else:
        server = OpenAICompatProvider(
            ProviderConfig(name="openai-compat", model="m", base_url="https://ai.example/v1")
        )
    assert group(server._status_error(_http_error(status))) == expected


def test_a_server_s_retry_after_is_kept() -> None:
    error = http.temporary("the server", _http_error(429, {"Retry-After": "12"}))
    assert error.throttled and error.retry_after == 12.0


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        (ConnectionRefusedError(), "no connection"),
        (socket.gaierror(8, "nodename nor servname provided"), "no connection"),
        (OSError(errno.EHOSTUNREACH, "No route to host"), "no connection"),
        (TimeoutError(), "no connection"),  # connecting timed out
        (ssl.SSLError("handshake failure"), "no connection"),
        ("unknown url type", "no connection"),
        (ConnectionResetError(), "server or file"),  # made, then lost
        (BrokenPipeError(), "server or file"),
    ],
)
def test_a_connection_never_made_is_never_the_file_s_fault(reason: object, expected: str) -> None:
    client = http.JsonClient("http://127.0.0.1:9/v1", label="Ollama", key=None, timeout=1)
    assert group(client._connection_error(reason)) == expected


def test_a_503_that_says_when_to_come_back_is_throttling() -> None:
    busy = http.temporary("Ollama", _http_error(503, {"Retry-After": "2"}))
    assert busy.throttled and busy.retry_after == 2.0
    assert group(http.temporary("Ollama", _http_error(503))) == "server or file"
    response = _response(503, {"retry-after": "3"})
    error = anthropic.InternalServerError("busy", response=response, body=None)
    with pytest.raises(ProviderError) as excinfo:
        provider(error).classify(CTX, RULES)
    assert excinfo.value.throttled


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"api_error_status": 429, "result": "rate limited"}, "throttled"),
        ({"api_error_status": 529, "result": "busy"}, "throttled"),
        ({"result": "API Error: Overloaded"}, "throttled"),
        ({"api_error_status": 500, "result": "internal"}, "server or file"),
        ({"result": "the request timed out"}, "server or file"),
        ({"api_error_status": 401, "result": "invalid key"}, "account"),
        ({"result": "something else"}, "file"),
    ],
)
def test_claude_code_errors_fall_in_their_group(result: dict[str, Any], expected: str) -> None:
    silent = {"usage": {"output_tokens": 0}}  # the CLI's own words: the model wrote none
    assert group(claude_code._error({"is_error": True, **silent, **result})) == expected


def test_claude_code_timing_out_is_the_server_s_or_the_file_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*_a: Any, **_kw: Any) -> Any:
        raise subprocess.TimeoutExpired("claude", 1)

    claude = tmp_path / "claude"
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    monkeypatch.setattr("file_librarian.providers.claude_code.subprocess.run", slow)
    p = claude_code.ClaudeCodeProvider(ProviderConfig(name="claude-code", model="x"), claude)
    with pytest.raises(ProviderError) as excinfo:
        p.classify(CTX, RULES)
    assert group(excinfo.value) == "server or file" and excinfo.value.timed_out


def test_claude_code_output_that_is_not_utf8_is_never_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def run(*_a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kw)
        return subprocess.CompletedProcess([], 1, stdout="", stderr="�")

    claude = tmp_path / "claude"
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    monkeypatch.setattr("file_librarian.providers.claude_code.subprocess.run", run)
    p = claude_code.ClaudeCodeProvider(ProviderConfig(name="claude-code", model="x"), claude)
    with pytest.raises(ProviderError):
        p.classify(CTX, RULES)
    assert seen["errors"] == "replace"


def test_any_other_type_error_is_a_bug_not_a_missing_key() -> None:
    with pytest.raises(TypeError, match="unexpected keyword"):
        provider(TypeError("create() got an unexpected keyword argument 'x'")).classify(CTX, RULES)


# --- connecting, or sending (third-review lows) ---------------------------------------


@pytest.mark.parametrize(
    ("reason", "connected", "expected", "timed_out"),
    [
        (TimeoutError(), False, "no connection", False),  # connecting timed out
        (TimeoutError(), True, "server or file", True),  # sending timed out
        (ssl.SSLError("bad record"), False, "no connection", False),  # the handshake
        (ssl.SSLError("bad record"), True, "server or file", False),  # after it
        (ConnectionRefusedError(), False, "no connection", False),
    ],
)
def test_an_error_while_sending_counts_one_while_connecting_does_not(
    reason: object, connected: bool, expected: str, timed_out: bool
) -> None:
    client = http.JsonClient("http://127.0.0.1:9/v1", label="Ollama", key=None, timeout=1)
    error = client._connection_error(reason, connected=connected)
    assert group(error) == expected and error.timed_out is timed_out


def test_flib_s_opener_marks_a_request_once_connected(loopback_network: None) -> None:
    import threading
    import urllib.request

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    def answer() -> None:
        conn, _ = listener.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: 2\r\nconnection: close\r\n\r\n{}")

    threading.Thread(target=answer, daemon=True).start()
    url = f"http://127.0.0.1:{port}/v1"
    try:
        made = urllib.request.Request(url + "/models")  # noqa: S310 - http on loopback
        http.build_opener(url).open(made, timeout=5).read()
        assert getattr(made, http.CONNECTED, False) is True
    finally:
        listener.close()
    client = http.JsonClient(url, label="x", key=None, timeout=2)  # nothing listens now
    with pytest.raises(ProviderError) as excinfo:
        client.request("GET", "/models")
    assert group(excinfo.value) == "no connection"


def test_the_sdk_s_connect_errors_are_known_by_name() -> None:
    class ConnectError(Exception):  # not httpx's, but named as its is
        pass

    with pytest.raises(ProviderError) as excinfo:
        provider(caused(anthropic.APIConnectionError, ConnectError())).classify(CTX, RULES)
    assert group(excinfo.value) == "no connection"
