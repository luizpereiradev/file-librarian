"""JSON over HTTP to a configured server, shared by ``openai-compat`` and embeddings.

- Where it goes: only to the ``base_url`` the user configured. Redirects are
  refused, not followed, so a server cannot send the request on to another
  address; a loopback ``base_url`` (``localhost`` itself or a loopback
  address, never another ``.localhost`` name) also bypasses any HTTP proxy,
  so traffic meant for this Mac never leaves it.
- An API key is never sent over plain ``http://`` to another machine unless
  the configuration says so (``allow_key_over_http``): the request is refused
  before anything leaves.
- Answers are read up to ``MAX_RESPONSE_BYTES`` and must be a JSON object.
- An HTTP status error is raised as the ``urllib.error.HTTPError`` itself, for
  the caller to word (``status_error`` sorts the usual ones); transport
  failures become a retryable ``ProviderError`` naming ``label`` (``unreachable``
  when the connection could not be made). TLS certificate failures are fatal.

Only the standard library (``urllib``) is used, so this adds no dependency.
"""

from __future__ import annotations

import errno
import http.client
import json
import socket
import ssl
import urllib.error
import urllib.request
from functools import partial
from http.client import HTTPException
from typing import Any

from file_librarian import __version__
from file_librarian.config import is_loopback_url
from file_librarian.providers.base import FatalProviderError, ProviderError, retry_after

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: the request (and what is in it) goes to ``base_url`` only."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


CONNECTED = "flib_connected"
"""Set on a ``Request`` once its connection is made (TLS handshake included): an error
``urllib`` wraps in ``URLError`` after that came while sending, not connecting."""


class _TrackedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args: Any, flib_request: object = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._flib_request = flib_request

    def connect(self) -> None:
        super().connect()
        if self._flib_request is not None:
            setattr(self._flib_request, CONNECTED, True)


class _TrackedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: Any, flib_request: object = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._flib_request = flib_request

    def connect(self) -> None:
        super().connect()  # the TLS handshake too
        if self._flib_request is not None:
            setattr(self._flib_request, CONNECTED, True)


class _TrackedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(partial(_TrackedHTTPConnection, flib_request=req), req)


class _TrackedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> Any:
        kwargs: dict[str, Any] = {"context": getattr(self, "_context", None)}
        if hasattr(self, "_check_hostname"):  # Python 3.11
            kwargs["check_hostname"] = self._check_hostname
        return self.do_open(partial(_TrackedHTTPSConnection, flib_request=req), req, **kwargs)


def build_opener(base_url: str) -> urllib.request.OpenerDirector:
    """An opener that never follows redirects and never proxies loopback traffic, and
    marks each request once its connection is made (``CONNECTED``)."""
    handlers: list[urllib.request.BaseHandler] = [
        _NoRedirect(),
        _TrackedHTTPHandler(),
        _TrackedHTTPSHandler(),
    ]
    if is_loopback_url(base_url):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def plain_remote(base_url: str) -> bool:
    """``base_url`` is plain ``http://`` to another machine: nothing sent is encrypted."""
    return base_url.lower().startswith("http://") and not is_loopback_url(base_url)


class JsonClient:
    """JSON requests to one ``base_url``, with an optional bearer key."""

    def __init__(
        self,
        base_url: str,
        *,
        label: str,
        key: str | None,
        timeout: float,
        opener: urllib.request.OpenerDirector | None = None,
        allow_key_over_http: bool = False,
        option: str = "provider.allow_key_over_http",
    ) -> None:
        """``allow_key_over_http``: the key may go to ``base_url`` over plain ``http://``
        on another machine (the setting ``option`` says so); otherwise a request that
        would carry it there is refused before anything is sent."""
        self.base_url = base_url
        self.label = label
        self._key = key
        self._timeout = timeout
        self._custom = opener is not None
        self._opener = opener or build_opener(base_url)
        self._key_over_http = allow_key_over_http
        self._option = option

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float = 0
    ) -> dict[str, Any]:
        """One request to ``base_url + path``; raises ``HTTPError`` or ``ProviderError``."""
        headers = {
            "Accept": "application/json",
            "User-Agent": f"file-librarian/{__version__}",
        }
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self._key:
            if plain_remote(self.base_url) and not self._key_over_http:
                raise FatalProviderError(
                    f"not sending the API key to {self.label} over plain http:// on another "
                    "machine, where anyone on the network could read it: use https://, or "
                    f"set {self._option}: true if you trust every network on the way"
                )
            headers["Authorization"] = f"Bearer {self._key}"
        url = self.base_url + path
        request = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310 - http(s) only, checked by config
        try:
            with self._opener.open(request, timeout=timeout or self._timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError as exc:
            connected = getattr(request, CONNECTED, None if self._custom else False)
            raise self._connection_error(exc.reason, connected=connected) from None
        except TimeoutError as exc:
            raise ProviderError(f"{self.label} timed out", retryable=True, timed_out=True) from exc
        except (HTTPException, OSError) as exc:
            # The connection was made, then dropped or broke mid-request.
            raise ProviderError(
                f"connection to {self.label} failed: {type(exc).__name__}", retryable=True
            ) from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("the answer was too large")
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ProviderError(f"{self.label} did not answer with JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderError(f"{self.label} did not answer with a JSON object")
        return payload

    def _connection_error(self, reason: object, *, connected: bool | None = None) -> ProviderError:
        """``connected``: whether the connection had been made (``CONNECTED``); ``None``
        when not known (an opener flib did not build), judged from the error itself."""
        if isinstance(reason, ssl.SSLCertVerificationError):
            return FatalProviderError(
                f"{self.label}'s TLS certificate could not be verified: {reason.verify_message}"
            )
        message = (
            f"cannot reach {self.label} at {self.base_url}: {type(reason).__name__}"
            if isinstance(reason, BaseException)
            else f"cannot reach {self.label} at {self.base_url}"
        )
        made = not never_connected(reason) if connected is None else connected
        if not made:
            return ProviderError(message, unreachable=True)
        # Made, then reset, broken or timed out while the request was being sent.
        return ProviderError(message, retryable=True, timed_out=isinstance(reason, TimeoutError))


NO_CONNECTION_ERRNOS = frozenset(
    {
        errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN,
        errno.EHOSTDOWN, errno.EADDRNOTAVAIL,
    }
)  # fmt: skip


def never_connected(reason: object) -> bool:
    """``urllib``'s reason for a ``URLError``: the connection was never made (refused, a
    name that does not resolve, no route, a TLS handshake that failed, a connect
    timeout). A reset or a broken pipe means it was made and then lost."""
    if isinstance(reason, str):
        return True  # urllib's own words, before any connection
    if isinstance(reason, ConnectionResetError | BrokenPipeError | ConnectionAbortedError):
        return False
    if isinstance(reason, ConnectionRefusedError | socket.gaierror | TimeoutError | ssl.SSLError):
        return True
    return isinstance(reason, OSError) and reason.errno in NO_CONNECTION_ERRNOS


def temporary(label: str, exc: urllib.error.HTTPError) -> ProviderError:
    """The error for a status in ``RETRYABLE_STATUS``: 429, 529 and a 503 that says when
    to come back (``Retry-After``, Ollama's "server busy") are ``throttled`` (load, never
    the file's fault), the others (408, 409, 5xx) retryable, and then the file's
    failure (``ProviderError``)."""
    status = exc.code
    message = f"temporary error from {label}: HTTP {status}"
    wait = retry_after(exc.headers.get("Retry-After") if exc.headers else None)
    if status in (429, 529) or (status == 503 and wait is not None):
        return ProviderError(message, throttled=True, retry_after=wait)
    return ProviderError(message, retryable=True)


def error_detail(exc: urllib.error.HTTPError) -> str:
    """``: <message>`` from an OpenAI-style error body, short; empty when there is none."""
    try:
        body = json.loads(exc.read(64 * 1024) or b"null")
    except (ValueError, OSError):
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    message = error.get("message") if isinstance(error, dict) else error
    return f": {str(message)[:200]}" if message else ""
