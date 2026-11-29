"""Any server that speaks the OpenAI Chat Completions API (M3, issue #34).

OpenAI itself, OpenRouter, Groq, LM Studio, llama.cpp's server, vLLM and
Ollama all accept ``POST {base_url}/chat/completions``. (The ``ollama``
provider, ``providers/ollama.py``, lists models here but classifies through
Ollama's own API.)

- Where it goes: only to ``provider.base_url``, which the user configured.
  Redirects are refused, not followed, so a server cannot send the file on to
  another address; a loopback ``base_url`` also bypasses any HTTP proxy, so
  traffic meant for this Mac never leaves it (``providers/http.py``, shared
  with semantic search's embeddings).
- Key: from ``credentials.resolve`` (``provider.api_key_env``, else
  ``FLIB_OPENAI_COMPAT_API_KEY``; the Keychain account
  ``openai-compat-api-key``; ``provider.env_file``). Optional: without one no
  ``Authorization`` header is sent, which is what local servers expect.
- Structured output: ``response_format`` ``json_schema`` with the schema from
  ``providers/prompt.py`` (categories as an ``enum``). A server that rejects it
  (HTTP 400 or 422) is asked again at once with ``json_object`` and the schema
  in the system prompt; if that is accepted, ``json_object`` is used for the
  rest of the run. Either way the answer is validated strictly: a category
  outside the list or a malformed answer fails the file.
- No sampling parameters. The answer is capped at ``MAX_OUTPUT_TOKENS`` (4096,
  reasoning included where the model reasons), sent as ``max_tokens``; a server
  that rejects that name (OpenAI's reasoning models want
  ``max_completion_tokens``) is asked again at once with the other one, and a
  server that finds the cap too large for its context (vLLM with a small
  ``--max-model-len`` counts prompt plus cap) is asked again without one. Either
  choice holds for the rest of the run.
- Errors: 401 and 403 (credentials), 402 (no credit), 404 (model or URL) and
  redirects are ``FatalProviderError``; 429, 529 and a 503 with ``Retry-After``
  are ``throttled``, and a connection that cannot be made is ``unreachable``
  (retried, then the run stops sending, nothing counted); 408, 409, other 5xx,
  timeouts and connections dropped once made are retryable, and then fail the
  file; anything else fails only this file. A 400 about the cap is handled
  before any of this (asked again with the other name, or without a cap) and
  never counts against the file.
- Cost: ``usage.prompt_tokens`` and ``completion_tokens`` times
  ``provider.price_input_per_mtok`` and ``price_output_per_mtok``. Both default
  to 0 (unknown): then every file costs US$ 0 and ``limits.max_cost_usd_per_run``
  cannot stop the run; ``flib check-config`` warns about it, and a run's cost is
  recorded as unknown (``prices_known``) unless the server is on this Mac.
- Vision: images go as a ``data:`` URL ``image_url`` part only with
  ``provider.vision: true`` (and ``vision.enabled``). Scanned PDFs are never
  sent: the Chat Completions API has no portable way to send a PDF, so they are
  classified from their metadata.
- ``local``: true when ``base_url`` is a loopback address and the model is not
  an Ollama cloud model (``*:cloud``, ``*-cloud``, which the local daemon sends
  on to ollama.com). That only drops the requests-per-minute spacing and makes
  the cost known to be 0, and lets ``flib simulate`` say nothing leaves this Mac;
  ``never_send`` and sensitive files are withheld exactly as with a remote
  provider.

HTTP goes through the standard library (``urllib``), so this provider adds no
dependency.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from typing import Any, Literal

from pydantic import ValidationError

from file_librarian import credentials
from file_librarian.config import ProviderConfig, stays_on_this_mac
from file_librarian.models import Attachment, Classification, FileContext, Rules
from file_librarian.providers.base import (
    MAX_OUTPUT_TOKENS,
    FatalProviderError,
    ProviderError,
    Usage,
)
from file_librarian.providers.http import RETRYABLE_STATUS, JsonClient, error_detail, temporary
from file_librarian.providers.prompt import (
    normalize_answer,
    response_schema,
    system_prompt,
    user_message,
)

IMAGE = "image/jpeg"

Mode = Literal["json_schema", "json_object"]
# What a server says when the answer cap is what it rejects.
CAP_SIGNS = (
    "max_tokens",
    "max_completion_tokens",
    "context length",
    "context_length",
    "maximum context",
    "context window",
)


class _FormatRejected(Exception):
    """The server answered 400/422 to a ``json_schema`` request."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(str(error))
        self.error = error


def image_part(attachment: Attachment) -> dict[str, Any]:
    data = base64.standard_b64encode(attachment.data).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{attachment.media_type};base64,{data}"},
    }


def user_content(context: FileContext) -> str | list[dict[str, Any]]:
    """The user turn: the text alone, or the image followed by the text."""
    text = user_message(context)
    if context.attachment is None:
        return text
    return [image_part(context.attachment), {"type": "text", "text": text}]


def json_object_instructions(rules: Rules) -> str:
    """Appended to the system prompt when the server only takes ``json_object``."""
    schema = json.dumps(response_schema(rules), ensure_ascii=False)
    return (
        "\n\nAnswer with a single JSON object and nothing else, matching this JSON "
        f"schema exactly (every field required, no other fields):\n{schema}"
    )


def response_format(rules: Rules, mode: Mode) -> dict[str, Any]:
    if mode == "json_object":
        return {"type": "json_object"}
    return {
        "type": "json_schema",
        "json_schema": {"name": "classification", "strict": True, "schema": response_schema(rules)},
    }


class OpenAICompatProvider:
    name = "openai-compat"
    label = "the server"

    def __init__(
        self, config: ProviderConfig, opener: urllib.request.OpenerDirector | None = None
    ) -> None:
        if config.base_url is None:  # the configuration requires it; guard direct use
            raise FatalProviderError(f"{self.name} needs provider.base_url")
        self._config = config
        self._base_url = config.base_url
        self._key = self._resolve_key()
        self._http = JsonClient(
            self._base_url,
            label=self.label,
            key=self._key,
            timeout=config.timeout_seconds,
            opener=opener,
            allow_key_over_http=config.allow_key_over_http,
        )
        self._mode: Mode = "json_schema"
        self._limit_key: str | None = "max_tokens"
        self.local = stays_on_this_mac(self._base_url, config.model)
        self.attachments: frozenset[str] = frozenset({IMAGE}) if config.vision else frozenset()
        self.last_usage = Usage()

    def _resolve_key(self) -> str | None:
        return credentials.resolve(self._config).value

    @property
    def mode(self) -> Mode:
        """``json_schema`` until the server rejects it once, then ``json_object``."""
        return self._mode

    @property
    def prices_known(self) -> bool:
        """False when no price is configured for a remote server: its cost is unknown,
        not zero. A server on this Mac costs nothing."""
        cfg = self._config
        return self.local or cfg.price_input_per_mtok > 0 or cfg.price_output_per_mtok > 0

    def cost_usd(self, usage: Usage) -> float:
        if usage.cost_usd is not None:
            return usage.cost_usd
        cfg = self._config
        return (
            usage.input_tokens * cfg.price_input_per_mtok
            + usage.output_tokens * cfg.price_output_per_mtok
        ) / 1_000_000

    # --- classify ----------------------------------------------------------------------

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        self.last_usage = Usage()
        if self._mode == "json_object":
            return self._answer(self._complete(context, rules, "json_object"), rules)
        try:
            payload = self._complete(context, rules, "json_schema")
        except _FormatRejected as rejected:
            try:
                payload = self._complete(context, rules, "json_object")
            except ProviderError as exc:
                if exc.retryable or isinstance(exc, FatalProviderError):
                    raise
                # Rejected both ways: the request itself is the problem, not the format.
                raise rejected.error from exc
            self._mode = "json_object"  # accepted: keep it for the rest of the run
        return self._answer(payload, rules)

    def _complete(self, context: FileContext, rules: Rules, mode: Mode) -> dict[str, Any]:
        system = system_prompt(rules)
        if mode == "json_object":
            system += json_object_instructions(rules)
        body: dict[str, Any] = {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content(context)},
            ],
            "response_format": response_format(rules, mode),
        }
        for _ in range(3):  # at most a rename and a drop of the cap
            body.pop("max_tokens", None)
            body.pop("max_completion_tokens", None)
            if self._limit_key is not None:
                body[self._limit_key] = MAX_OUTPUT_TOKENS
            try:
                payload = self._request(
                    "POST", "/chat/completions", body, reject_format=mode == "json_schema"
                )
                break
            except (_FormatRejected, ProviderError) as exc:
                if not self._adapt_cap(str(exc).lower()):
                    raise
        usage = _dict(payload.get("usage"))
        self.last_usage.input_tokens += _int(usage.get("prompt_tokens"))
        self.last_usage.output_tokens += _int(usage.get("completion_tokens"))
        self.last_usage.models.append(str(payload.get("model") or self._config.model))
        return payload

    def _adapt_cap(self, message: str) -> bool:
        """Whether a rejection was about the answer cap, adapting it for the rest of the
        run: the other name (``max_completion_tokens``, OpenAI's reasoning models), or no
        cap at all when the server finds it too large for its context (a small
        ``--max-model-len`` in vLLM counts prompt plus cap)."""
        if self._limit_key is None:
            return False
        if self._limit_key == "max_tokens" and "max_completion_tokens" in message:
            self._limit_key = "max_completion_tokens"
            return True
        if any(sign in message for sign in CAP_SIGNS):
            self._limit_key = None
            return True
        return False

    def _answer(self, payload: dict[str, Any], rules: Rules) -> Classification:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError("the answer had no choices")
        choice = _dict(choices[0])
        message = _dict(choice.get("message"))
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise ProviderError("the model declined to classify this file")
        if choice.get("finish_reason") == "length":
            raise ProviderError("the answer was cut off (length)")
        text = _text(message.get("content"))
        if not text:
            raise ProviderError("the answer had no text")
        try:
            data = json.loads(strip_wrapping(text))
            if not isinstance(data, dict):
                raise ValueError("not an object")
            allowed = [c.name for c in rules.categories]
            if data.get("category") not in allowed:
                raise ValueError(f"category {data.get('category')!r} is not one of {allowed}")
            return Classification.model_validate(normalize_answer(data))
        except (ValueError, TypeError, ValidationError) as exc:
            raise ProviderError(f"invalid answer: {exc}"[:300]) from exc

    # --- HTTP ----------------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 0,
        reject_format: bool = False,
    ) -> dict[str, Any]:
        """One JSON request to ``base_url + path``; errors become ``ProviderError``.

        With ``reject_format``, HTTP 400 and 422 raise ``_FormatRejected`` instead.
        """
        try:
            return self._http.request(method, path, body, timeout=timeout)
        except urllib.error.HTTPError as exc:
            error = self._status_error(exc)
            if reject_format and exc.code in (400, 422):
                raise _FormatRejected(error) from None
            raise error from None

    def _status_error(self, exc: urllib.error.HTTPError) -> ProviderError:
        status = exc.code
        detail = error_detail(exc)
        if 300 <= status < 400:
            error: ProviderError = FatalProviderError(
                f"{self.label} redirected the request (HTTP {status}); redirects are not "
                "followed. Set provider.base_url to the final address."
            )
        elif status in (401, 403):
            error = FatalProviderError(
                f"{self.label} rejected the credentials (HTTP {status}); {self._key_hint()}"
            )
        elif status == 404:
            error = FatalProviderError(
                f"{self.label} answered 404: check provider.base_url ({self._base_url}) and "
                f"that model {self._config.model!r} exists{detail}"
            )
        elif status == 402:
            error = FatalProviderError(
                f"{self.label} refused the request: payment required (HTTP 402){detail}; "
                "add credit to the account this key belongs to"
            )
        elif status in RETRYABLE_STATUS:
            error = temporary(self.label, exc)
        else:
            error = ProviderError(f"{self.label} answered HTTP {status}{detail}"[:300])
        return error

    def _key_hint(self) -> str:
        spec = credentials.key_spec(self._config)
        if spec is None:
            return "this provider sends no key"
        return f"run `flib key set --provider {spec.provider}`, or set {spec.env_var}"

    def reachable(self) -> bool:
        """Whether the server answers at all (its model list, no file content): tells a
        file the server cannot handle from the server being down (``classifier``)."""
        try:
            self.list_models()
        except ProviderError:
            return False
        return True

    def list_models(self, *, timeout: float = 5.0) -> list[str]:
        """The model ids ``GET {base_url}/models`` lists. Sends no file content."""
        payload = self._request("GET", "/models", timeout=timeout)
        entries = payload.get("data")
        if not isinstance(entries, list):
            raise ProviderError(f"{self.label} did not list its models")
        return [str(e["id"]) for e in entries if isinstance(e, dict) and e.get("id")]


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _int(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def _text(content: object) -> str:
    """The message text; some servers send a list of ``{"type": "text"}`` parts."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            str(p.get("text", ""))
            for p in content
            if isinstance(p, dict) and p.get("type") == "text"
        ).strip()
    return ""


_THINK = re.compile(r"\A\s*<think>.*?</think>\s*", re.DOTALL)
_FENCE = re.compile(r"\A```(?:json)?\s*(.*?)\s*```\Z", re.DOTALL)


def strip_wrapping(text: str) -> str:
    """Drop a leading ``<think>`` block and a Markdown code fence some local models add."""
    text = _THINK.sub("", text).strip()
    match = _FENCE.match(text)
    return match.group(1) if match else text
