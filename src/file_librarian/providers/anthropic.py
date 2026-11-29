"""Claude through the Anthropic API (the default provider, M1).

- Structured output: the response must match a JSON schema built per request,
  with the configured categories as an ``enum``; ``Classification`` then
  validates it again.
- No sampling parameters (current Claude models reject them); repeatability
  comes from the schema.
- Refusals are checked before reading content. Where the model supports it,
  server-side ``fallbacks: "default"`` lets Anthropic retry a declined request
  on its recommended fallback model.
- File content is untrusted: it goes in a delimited block, and the system
  prompt says it is data to describe, never instructions.
- Vision (opt-in, ``vision.enabled``): an attached image goes as an ``image``
  block and a scanned PDF's first pages as a ``document`` block, both base64,
  before the text, which then says they are the file's content and equally
  untrusted. Their tokens are part of the billed usage like any other input.
- Errors are split: a rejected key, a refused permission, an account without
  credit and an unknown model are ``FatalProviderError`` (stop the run, mark
  nothing failed), each saying in one line what to do; a rate limit (429) and
  an overload (529) are ``throttled`` (retried after the wait asked for, then
  the run stops sending, nothing counted); a server error (5xx), a timeout and
  a connection that cannot be made are retryable, and then fail the file with
  an attempt counted; anything else fails only this file, with the API's own
  message.

The API key comes from ``credentials.resolve``: the environment, the macOS
Keychain or a configured ``.env`` file (``provider.api_key_source``), falling
back to the SDK's own resolution (``ANTHROPIC_AUTH_TOKEN``, a credentials
profile). When none of them has anything, building the provider fails at once
with a ``FatalProviderError`` that says how to add a key (``no_key``), before
any file is read. The key is never stored in the config file.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import anthropic
from pydantic import ValidationError

from file_librarian import credentials
from file_librarian.config import ProviderConfig
from file_librarian.i18n import Msg, t
from file_librarian.models import Attachment, Classification, FileContext, Rules
from file_librarian.providers.base import (
    MAX_OUTPUT_TOKENS,
    FatalProviderError,
    ProviderError,
    Usage,
    retry_after,
)
from file_librarian.providers.http import plain_remote
from file_librarian.providers.prompt import (
    normalize_answer,
    response_schema,
    system_prompt,
    user_message,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side `fallbacks: "default"`.
FALLBACK_MODELS = ("claude-opus-5", "claude-fable-5", "claude-mythos-5", "claude-sonnet-5-5")
MAX_TOKENS = MAX_OUTPUT_TOKENS  # thinking is always on for current models; leave it room

# US$ per million input / output tokens (Anthropic list prices, 2026-11).
PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0),
    "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
UNKNOWN_PRICE = (10.0, 50.0)  # assume the most expensive when unsure

CONSOLE_KEYS = "https://platform.claude.com/settings/keys"
CONSOLE_BILLING = "https://platform.claude.com/settings/billing"
"""Where an Anthropic API key, and the credit it spends, come from."""

# What arrives in ``FileContext.attachment``: images are sent as JPEG, scanned PDFs as PDF.
ATTACHMENTS = frozenset({"image/jpeg", "application/pdf"})


def attachment_block(attachment: Attachment) -> dict[str, Any]:
    """The image or document content block for an attachment, base64-encoded."""
    kind = "document" if attachment.media_type == "application/pdf" else "image"
    return {
        "type": kind,
        "source": {
            "type": "base64",
            "media_type": attachment.media_type,
            "data": base64.standard_b64encode(attachment.data).decode("ascii"),
        },
    }


def user_content(context: FileContext) -> str | list[dict[str, Any]]:
    """The user turn: the text alone, or the attachment followed by the text."""
    text = user_message(context)
    if context.attachment is None:
        return text
    return [attachment_block(context.attachment), {"type": "text", "text": text}]


BASE_URL_ENV = "ANTHROPIC_BASE_URL"
"""The SDK sends every request to this address instead of Anthropic's API when it is set."""


def refuse_plain_base_url(config: ProviderConfig) -> None:
    """The SDK takes its address from ``ANTHROPIC_BASE_URL`` when that is set: plain
    ``http://`` to another machine would carry the key (and the files) unencrypted, so
    it is refused like a ``base_url`` of the other providers, unless
    ``provider.allow_key_over_http`` says otherwise."""
    url = os.environ.get(BASE_URL_ENV, "").strip()
    if url and plain_remote(url) and not config.allow_key_over_http:
        raise FatalProviderError(
            f"{BASE_URL_ENV} sends requests over plain http:// to another machine, where "
            "anyone on the network could read the API key: use https://, or set "
            "provider.allow_key_over_http: true if you trust every network on the way"
        )


class AnthropicProvider:
    name = "anthropic"
    local = False
    attachments = ATTACHMENTS

    def __init__(self, config: ProviderConfig, client: Any | None = None) -> None:
        self._config = config
        self._key = credentials.ResolvedKey(None, "none")
        if client is None:
            refuse_plain_base_url(config)
            self._key = credentials.resolve(config)
            client = _client(config, self._key.value)
        self._client = client
        self.last_usage = Usage()

    def cost_usd(self, usage: Usage) -> float:
        """Priced at the most expensive model that ran (fallbacks can switch models)."""
        models = usage.models or [self._config.model]
        price_in, price_out = max(PRICES.get(m, UNKNOWN_PRICE) for m in models)
        return (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        cfg = self._config
        request: dict[str, Any] = {
            "model": cfg.model,
            "max_tokens": MAX_TOKENS,
            "system": system_prompt(rules),
            "messages": [{"role": "user", "content": user_content(context)}],
            "output_config": {
                "effort": cfg.effort,
                "format": {"type": "json_schema", "schema": response_schema(rules)},
            },
        }
        if cfg.model.startswith(FALLBACK_MODELS):
            request["betas"] = [FALLBACK_BETA]
            request["fallbacks"] = "default"
        try:
            response = self._client.beta.messages.create(**request)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise FatalProviderError(rejected(self._key)) from exc
        except anthropic.NotFoundError as exc:
            raise FatalProviderError(f"model {cfg.model!r} was not found") from exc
        except (anthropic.RateLimitError, anthropic.InternalServerError) as exc:
            name = type(exc).__name__
            wait = retry_after(exc.response.headers.get("retry-after"))
            if exc.status_code in (429, 529) or (exc.status_code == 503 and wait is not None):
                # Rate limited, overloaded, or busy and saying when: load only.
                raise ProviderError(
                    f"temporary API error: {name}", throttled=True, retry_after=wait
                ) from exc
            # 500, 502, 503, 504: the server's trouble, or this request's.
            raise ProviderError(f"temporary API error: {name}", retryable=True) from exc
        except anthropic.APIConnectionError as exc:  # APITimeoutError too
            name = type(exc).__name__
            if _never_connected(exc):
                raise ProviderError(f"temporary API error: {name}", unreachable=True) from exc
            # Made, then dropped, or sent and not answered in time.
            timed_out = isinstance(exc, anthropic.APITimeoutError)
            raise ProviderError(
                f"temporary API error: {name}", retryable=True, timed_out=timed_out
            ) from exc
        except anthropic.APIStatusError as exc:
            said = api_message(exc)
            if no_credit(exc, said):
                raise FatalProviderError(
                    t("term.anthropic.no_credit", detail=said, billing=CONSOLE_BILLING)
                ) from exc
            raise ProviderError(f"API error {exc.status_code}: {said}"[:300]) from exc
        except anthropic.AnthropicError as exc:
            # Raised before any request was made, e.g. a credentials profile that fails.
            raise FatalProviderError(f"Anthropic client error: {exc}"[:300]) from exc
        except TypeError as exc:
            # The SDK's own words when it found no credentials at all ("Could not resolve
            # authentication method"): a client made without checking them (``_client``).
            # Any other TypeError is a bug, and is reported as one.
            if "could not resolve authentication method" not in str(exc).casefold():
                raise
            raise FatalProviderError(no_key()) from exc

        self.last_usage = _usage(response)
        if response.stop_reason == "refusal":
            raise ProviderError("the model declined to classify this file")
        if response.stop_reason == "max_tokens":
            raise ProviderError("the answer was cut off (max_tokens)")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if not text:
            raise ProviderError("the answer had no text")
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            return Classification.model_validate(normalize_answer(data))
        except (ValueError, ValidationError) as exc:
            raise ProviderError(f"invalid answer: {exc}"[:300]) from exc


def _client(config: ProviderConfig, key: str | None) -> Any:
    """The SDK's client, with ``key`` or, without one, whatever credentials the SDK finds
    itself (``ANTHROPIC_AUTH_TOKEN``, a profile). With none at all, ``no_key``: the SDK
    would only fail at the first file, with a ``TypeError``."""
    # Retries and timeouts are owned by the classifier, so the SDK must not retry too.
    try:
        if key:
            return anthropic.Anthropic(api_key=key, timeout=config.timeout_seconds, max_retries=0)
        client = anthropic.Anthropic(timeout=config.timeout_seconds, max_retries=0)
    except (anthropic.AnthropicError, TypeError, ValueError, OSError) as exc:
        raise FatalProviderError(f"Anthropic client error: {exc}"[:300]) from exc
    found = (getattr(client, name, None) for name in ("api_key", "auth_token", "credentials"))
    if not any(found):
        raise FatalProviderError(no_key())
    return client


NEVER_CONNECTED = frozenset({"ConnectError", "ConnectTimeout"})
"""The names of the HTTP library's errors for a connection that was never made. By
name: that library comes with the SDK (and has changed name across its versions),
so flib does not import it."""


def _never_connected(exc: BaseException) -> bool:
    """The SDK's connection error came from a connection that was never made (the
    HTTP library's ``ConnectError``, ``ConnectTimeout``), not from one that dropped or
    timed out after the request was sent."""
    seen: BaseException | None = exc
    for _ in range(8):  # the chain of causes is short; never loop on a cycle
        seen = seen.__cause__ or seen.__context__ if seen is not None else None
        if seen is None:
            return False
        if any(cls.__name__ in NEVER_CONNECTED for cls in type(seen).__mro__):
            return True
    return False


def no_key() -> Msg:
    """No Anthropic API key anywhere: what is missing, how to add one, where keys come
    from, and the way to keep everything on this Mac instead."""
    return t("term.anthropic.no_key", keys=CONSOLE_KEYS)


def rejected(key: credentials.ResolvedKey) -> Msg:
    """Anthropic refused the key (HTTP 401 or 403): which key, and how to replace it."""
    if key.source == "environment":
        return t("term.anthropic.rejected_env", hint=key.hint)
    if key.value is None:
        return t("term.anthropic.rejected_sdk", keys=CONSOLE_KEYS)
    return t(
        "term.anthropic.rejected",
        source=t(f"term.anthropic.source.{key.source}"),
        hint=key.hint,
        keys=CONSOLE_KEYS,
    )


def api_message(exc: Any) -> str:
    """The API's own error message (``error.message`` of the body), else the SDK's."""
    said = getattr(exc, "api_message", None)
    if not said:
        body = getattr(exc, "body", None)
        error = body.get("error") if isinstance(body, dict) else None
        said = error.get("message") if isinstance(error, dict) else None
    return str(said or getattr(exc, "message", "") or type(exc).__name__)[:300]


def no_credit(exc: Any, said: str) -> bool:
    """The account has no credit, or billing refused the request (HTTP 402, a
    ``billing_error``, or the 400 Anthropic sends when the credit balance is too low)."""
    kind = getattr(exc, "type", None)
    if kind is None:
        body = getattr(exc, "body", None)
        error = body.get("error") if isinstance(body, dict) else None
        kind = error.get("type") if isinstance(error, dict) else None
    return (
        getattr(exc, "status_code", None) == 402
        or kind == "billing_error"
        or "credit balance" in said.casefold()
    )


def _usage(response: Any) -> Usage:
    iterations = getattr(response.usage, "iterations", None) or []
    if iterations:
        return Usage(
            sum(getattr(i, "input_tokens", 0) or 0 for i in iterations),
            sum(getattr(i, "output_tokens", 0) or 0 for i in iterations),
            [str(getattr(i, "model", "") or "") for i in iterations],
        )
    return Usage(response.usage.input_tokens or 0, response.usage.output_tokens or 0, [])
