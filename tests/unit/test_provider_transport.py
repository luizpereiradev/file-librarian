"""Where a provider's key may travel, and what counts as this Mac (security review).

Nothing is sent: a stand-in opener records each request instead.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from file_librarian.config import ProviderConfig, SemanticConfig, is_loopback_url
from file_librarian.embeddings import Embedder, EmbeddingError
from file_librarian.providers.base import FatalProviderError
from file_librarian.providers.http import build_opener
from file_librarian.providers.openai_compat import OpenAICompatProvider

KEY = "Q7zXv9KpL2mN4bR8tY6wE1uI3oA5sD0f"


class _Capture:
    """Stands in for the opener: records the request, sends nothing."""

    def __init__(self) -> None:
        self.seen: list[urllib.request.Request] = []

    def open(self, req: urllib.request.Request, timeout: float = 0) -> Any:
        self.seen.append(req)
        raise urllib.error.URLError("captured")


def _provider(url: str, **extra: Any) -> tuple[OpenAICompatProvider, _Capture]:
    cfg = ProviderConfig(name="openai-compat", model="m", base_url=url, **extra)
    capture = _Capture()
    return OpenAICompatProvider(cfg, opener=capture), capture  # type: ignore[arg-type]


def test_the_key_is_never_sent_over_plain_http_to_another_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLIB_OPENAI_COMPAT_API_KEY", KEY)
    provider, capture = _provider("http://llm.example.net/v1")
    with pytest.raises(FatalProviderError, match="allow_key_over_http"):
        provider.list_models()
    assert capture.seen == []


@pytest.mark.parametrize(
    ("url", "extra"),
    [
        ("https://llm.example.net/v1", {}),
        ("http://127.0.0.1:8000/v1", {}),
        ("http://localhost:8000/v1", {}),
        ("http://llm.example.net/v1", {"allow_key_over_http": True}),
    ],
)
def test_the_key_goes_where_it_is_safe_or_allowed(
    monkeypatch: pytest.MonkeyPatch, url: str, extra: dict[str, Any]
) -> None:
    monkeypatch.setenv("FLIB_OPENAI_COMPAT_API_KEY", KEY)
    provider, capture = _provider(url, **extra)
    with pytest.raises(Exception):  # noqa: B017 - the stand-in refuses every request
        provider.list_models()
    assert capture.seen[0].get_header("Authorization") == f"Bearer {KEY}"


def test_no_key_no_refusal_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLIB_OPENAI_COMPAT_API_KEY", raising=False)
    provider, capture = _provider("http://llm.example.net/v1")
    with pytest.raises(Exception):  # noqa: B017
        provider.list_models()
    assert capture.seen and capture.seen[0].get_header("Authorization") is None


def test_the_embeddings_key_is_never_sent_over_plain_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLIB_EMBEDDINGS_API_KEY", KEY)
    capture = _Capture()
    client = Embedder(
        SemanticConfig(enabled=True, base_url="http://embed.example.net/v1"),
        opener=capture,  # type: ignore[arg-type]
    )
    with pytest.raises(EmbeddingError, match=r"search\.semantic\.allow_key_over_http"):
        client.embed(["x"])
    assert capture.seen == []


def test_a_dot_localhost_name_is_not_this_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "http://gpu.localhost:8000/v1"
    assert not is_loopback_url(url)
    assert is_loopback_url("http://localhost:8000/v1")
    assert is_loopback_url("http://[::1]:8000/v1")
    monkeypatch.setenv("http_proxy", "http://proxy.example:3128")

    def proxied(u: str) -> bool:
        handlers = build_opener(u).handlers  # type: ignore[attr-defined]
        return any(
            isinstance(h, urllib.request.ProxyHandler) and getattr(h, "proxies", None)
            for h in handlers
        )

    assert proxied(url)  # like any other name
    assert not proxied("http://127.0.0.1:8000/v1")
    assert ProviderConfig(name="openai-compat", model="m", base_url=url).cost_unknown


def test_anthropic_base_url_over_plain_http_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from file_librarian.providers.anthropic import AnthropicProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://10.0.0.5:8080")
    cfg = ProviderConfig(name="anthropic", model="m")
    with pytest.raises(FatalProviderError, match="ANTHROPIC_BASE_URL"):
        AnthropicProvider(cfg)
    AnthropicProvider(cfg.model_copy(update={"allow_key_over_http": True}))  # opted in
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example")
    AnthropicProvider(cfg)


def test_check_config_says_when_anthropic_base_url_is_set(
    fake_home: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from file_librarian.cli import app

    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example")
    path = fake_home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: anthropic, model: m}}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert "ANTHROPIC_BASE_URL is set" in result.stderr
    assert "https://gateway.example" in result.stderr
