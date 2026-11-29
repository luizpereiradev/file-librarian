"""The interface every AI provider implements.

A new provider is a module with a class satisfying ``Provider``, registered
in ``providers/__init__.py`` and named in ``config.PROVIDER_NAMES``; a key or
settings of its own touch ``credentials.py`` and ``config.py``. See
docs/adding-a-provider.md for the full list.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from file_librarian.models import Classification, FileContext, Rules

MAX_OUTPUT_TOKENS = 4096
"""The most an answer may use (``max_tokens``); thinking models need room beyond the
~300 tokens of the answer itself. Also what a timed-out call is assumed to have cost."""

Outage = Literal["throttled", "unreachable", "failing", "failing_down"]
"""Why a run stopped sending (``classifier``): the provider kept refusing for load
(``throttled``) or no connection to it could be made (``unreachable``), neither of
which is a file's fault; or several files in a row failed in a way that is the
server's or the file's (``failing``; ``failing_down`` when its probe says it no
longer answers)."""


class ProviderError(Exception):
    """The provider failed to produce a usable answer for one file.

    Three groups, which the classifier treats differently:

    - account errors (a rejected key, no credit) are ``FatalProviderError``: the
      run stops at once;
    - ``throttled``: the provider refuses for load (HTTP 429, Anthropic's 529,
      a 503 with ``Retry-After``), and ``unreachable``: no connection could be made
      at all (refused, a name that does not resolve, no route, a TLS handshake that
      failed, a connect timeout). Never the file's fault: retried, and if that
      persists the run stops sending, with no attempt counted;
    - ``retryable`` and neither: what can be the server's fault or the file's
      (HTTP 5xx, a connection that dropped once made, a timeout after the request
      was sent). Retried; then the file fails with an attempt counted, as any
      failure does.

    Anything else fails only this file. ``timed_out``: no answer came in time; the
    request may still have been billed.
    """

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        throttled: bool = False,
        unreachable: bool = False,
        timed_out: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.throttled = throttled
        self.unreachable = unreachable
        self.retryable = retryable or throttled or unreachable or timed_out
        self.timed_out = timed_out
        self.retry_after = retry_after
        """Seconds the provider asked to wait before the next request, if it said."""


def retry_after(value: object) -> float | None:
    """A ``Retry-After`` header's seconds (a number; an HTTP date is not used)."""
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


MAX_TOKENS_REPORTED = 100_000_000
"""More tokens than one call can bill: a count above it is not a count (``tokens``)."""


def tokens(value: object) -> int:
    """A token count a provider reported: a non-negative integer up to
    ``MAX_TOKENS_REPORTED`` (or a whole float, or digits), else 0. Never raises, whatever
    the answer holds (a 400-digit number, a string, a list)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        value = int(value)
    elif isinstance(value, str) and value.strip().isdigit() and len(value.strip()) <= 12:
        value = int(value.strip())
    return value if isinstance(value, int) and 0 < value <= MAX_TOKENS_REPORTED else 0


def reported_cost(value: object) -> float | None:
    """A cost in US$ a provider reported, or ``None``: finite, not negative, at most a
    thousand dollars for one call. Never raises."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        cost = float(value)
    except OverflowError:
        return None
    return cost if math.isfinite(cost) and 0 <= cost <= 1000 else None


class FatalProviderError(ProviderError):
    """The provider cannot work at all (no or a rejected key, no credit, an unknown
    model): stop the run before anything moves. ``untouched`` is set by the run to the
    number of items it left where they were."""

    untouched: int | None = None


@dataclass(slots=True)
class Usage:
    """Tokens billed for the last call, summed over fallback attempts."""

    input_tokens: int = 0
    output_tokens: int = 0
    models: list[str] = field(default_factory=list)
    cost_usd: float | None = None
    """The cost the backend itself reported for the call, when it reports one
    (``claude-code`` does); ``None`` means price the tokens."""


@runtime_checkable
class Provider(Protocol):
    name: str
    local: bool
    """True when no remote API is behind it: no requests-per-minute spacing."""
    attachments: frozenset[str]
    """Media types ``classify`` can read from ``context.attachment``: ``"image/jpeg"``
    for images, ``"application/pdf"`` for scanned PDFs. Empty when the provider
    reads text only; images and scanned PDFs then fall back to metadata."""
    last_usage: Usage
    """Set after every ``classify`` call, failed ones included; the classifier resets it."""

    def cost_usd(self, usage: Usage) -> float:
        """What ``usage`` cost in US dollars, for ``limits.max_cost_usd_per_run``.

        A provider that cannot price its calls may also have a ``prices_known``
        attribute that is false: the run's cost is then recorded as unknown, not
        as the 0 this returns. Without the attribute, prices count as known.
        """
        ...

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        """Return a schema-valid classification for one file.

        ``context.attachment``, when set, is an image or PDF of a media type
        listed in ``attachments``: send it along as the file's content.

        Implementations return data only. They never touch the file system and
        never decide paths. Raise ``ProviderError`` on failure; the classifier
        handles retries, rate limits and the ``failed`` status.
        """
        ...
