"""The interface every AI provider implements.

A new provider is a module with a class satisfying ``Provider``, registered
in ``providers/__init__.py`` and named in ``config.PROVIDER_NAMES``; a key or
settings of its own touch ``credentials.py`` and ``config.py``. See
docs/adding-a-provider.md for the full list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from file_librarian.models import Classification, FileContext, Rules

MAX_OUTPUT_TOKENS = 4096
"""The most an answer may use (``max_tokens``); thinking models need room beyond the
~300 tokens of the answer itself. Also what a timed-out call is assumed to have cost."""


class ProviderError(Exception):
    """The provider failed to produce a usable answer for one file.

    ``timed_out``: no answer came in time. The request may still have been billed,
    so the classifier counts it at an estimate (``classifier.timed_out_usage``).
    """

    def __init__(self, message: str, *, retryable: bool = False, timed_out: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.timed_out = timed_out


class FatalProviderError(ProviderError):
    """The provider cannot work at all (credentials, unknown model): stop the run."""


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
