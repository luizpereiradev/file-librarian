"""Stage 3: classify contexts with a provider (RF-07, RF-08, RF-29, RF-30).

Wraps any ``Provider`` with what the provider itself should not decide:

- sensitive contexts are never sent;
- at most ``requests_per_minute`` calls, spaced evenly;
- retryable errors are retried up to ``max_retries`` times with exponential
  backoff; other errors fail only that file;
- a ``FatalProviderError`` stops the run before anything moves;
- answers are cached for ``CACHE_DAYS`` per content hash and rules, so a
  ``flib run`` right after ``flib simulate`` reuses them instead of paying again;
  the rules include the correction examples, so a new correction means fresh
  answers;
- anything else a provider's ``classify`` raises (it should raise only
  ``ProviderError``) fails that one file as an invalid answer, logged with the
  exception's type, with the backoff: one file's answer never ends the run
  (``RAISE_UNEXPECTED`` raises it instead, for the test suite);
- provider errors fall in three groups (``ProviderError``): account errors
  stop the run (above); throttling (429, 529, ``Retry-After``) is retried after
  the wait asked for, at most ``MAX_WAIT``, and if it persists the sending stops
  for this run with no attempt counted (``Classified.outage``, ``throttled``);
  an error that can be the server's or the file's (5xx, a dropped connection, a
  timeout) is retried, then fails that file with an attempt counted
  (``Decision.backoff``: once out of attempts it waits days, not forever) and
  the run goes on. Only ``OUTAGE_STREAK`` such files in a row, with no answer
  between them, stop the sending (``unreachable`` or ``failing``), leaving the
  files not sent yet untouched. One or two files the provider cannot handle
  never hold up the others;
- with no AI (``provider.name: by-type``) each file gets the category of its kind at
  once (``Decision.by_type``): no cache, no cap, no rate limit and nothing sent, but
  a sensitive file stays in place all the same;
- ``progress``, when given, hears of each file before it is looked at (the
  command line's progress line on a terminal);
- the estimated cost of what was actually billed is tracked, and once it
  reaches ``limits.max_cost_usd_per_run`` the remaining files are deferred to
  the next run (not counted as failures). The cap is checked before every
  attempt, retries included; a file whose retries reach it was sent and billed
  already, so it fails with an attempt counted and the backoff instead of being
  deferred (it would be billed first again in every later run). A call that
  timed out without reporting its usage counts at an estimate (its prompt's
  length and ``MAX_OUTPUT_TOKENS``), since it may have been billed anyway. A
  provider whose prices are not known (``prices_known`` false: an
  ``openai-compat`` server with no prices configured) makes the cost unknown rather than zero;
- a ``visual`` context (``vision.enabled``: an image or a scanned PDF) gets
  its image or first pages attached only when the provider lists that media
  type in ``attachments``, and only right before the call; otherwise, or when
  preparing it fails, it is classified from its text (an image's recognised
  text, #100) or its metadata, as with vision off. Answers that saw an
  attachment are cached under their own key, which also covers the vision
  limits, so turning vision on or off never reuses an answer given with the
  other setting. Answers given from text recognised by OCR, alone or with the
  image, are cached under a key that also covers the OCR settings that shape
  that text (languages, pages, the helper's version);
- under ``privacy.descriptions: redact`` (the default) every answer, from the
  provider or the cache, has its description, tags, proposed name and reason
  scrubbed (``privacy.scrub_answer``) before anything else sees it: this is the
  one place answers come through, so the cache, the index, full-text search,
  embeddings and the MCP tools only ever get the scrubbed text.

The provider's answer is only data; the planner decides what it means.

``estimate_contexts`` says, before anything is sent, how many files the cache
answers and roughly what asking for the rest costs (``flib simulate`` and
``flib reprocess`` show it before they ask).

``rule_decisions`` sets apart the files of inputs with a fixed ``category``
(#89): they get that category with no provider call at all, so no cost, no
cache entry and no content sent anywhere. Their answer carries no
description; its tags are words of the file's name. A sensitive file among
them stays in place like any other.

An input with a fixed category and ``name: content`` (screenshots named by what
they show) is the exception: a file of it with something to send (its text,
recognised text included, or an image the provider reads with
``vision.enabled``) goes through ``classify_all`` like any other, so the cost
caps, the cache, ``privacy`` and the secret scan all apply, but the provider is
offered that one category (``pinned_rules``, no correction examples) and the
answer's category is replaced by it whatever the model wrote (``pinned_category``).
A file of it with nothing to send (a screen recording, a picture with no text
and vision off, a ``never_send`` match) is filed by rule, with no call: a name
made from its old name alone is worse than the one it has.

``correction_examples`` picks the corrections sent along as examples: the
most recent ``provider.max_examples`` category corrections still in effect,
never from a sensitive file or one matching ``never_send``. An example carries
the file's kind and extension and the categories before and after, nothing
the file or the model wrote: it goes into the system prompt of every later
classification, where a hostile file's description must never reach.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import traceback
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from file_librarian._entry import incomplete
from file_librarian.config import Config, VisionConfig
from file_librarian.db.store import CorrectionRow
from file_librarian.extractors import ocr, visual
from file_librarian.models import (
    VISUAL_MEDIA_TYPES,
    Attachment,
    CategoryRule,
    Classification,
    Correction,
    Decision,
    FileContext,
    Rules,
)
from file_librarian.privacy import scrubber
from file_librarian.providers.base import (
    MAX_OUTPUT_TOKENS,
    FatalProviderError,
    Outage,
    Provider,
    ProviderError,
    Usage,
)
from file_librarian.providers.prompt import system_prompt, user_message
from file_librarian.sensitive import sensitive_name, withheld_by_config

log = logging.getLogger(__name__)

RAISE_UNEXPECTED = "FLIB_RAISE_UNEXPECTED"
"""Set (to anything) in the environment, an exception other than ``ProviderError`` from
a provider's ``classify`` is raised as it is, not counted as that file's invalid answer:
the test suite sets it, so a programming error fails a test instead of a file."""

CACHE_DAYS = 7
PROMPT_VERSION = "9"  # bump when the prompt or answer schema changes, to invalidate the cache

# A rough price of one request: about four characters per token, and the
# answer with its thinking. An image costs about (pixels / 750) tokens at its
# largest size (``vision.max_image_px`` on both sides, the worst case), and a
# scanned PDF that many per page sent.
CHARS_PER_TOKEN = 4
ANSWER_TOKENS = 600
PIXELS_PER_TOKEN = 750

Progress = Callable[[int, int, FileContext], None]
"""Told ``(done, total, context)`` before each file the provider may be asked about:
``done`` files of ``total`` were looked at already."""


class AnswerCache(Protocol):
    def cached_answer(self, sha256: str, rules_key: str, *, max_age_days: int) -> str | None: ...

    def cache_answer(self, sha256: str, rules_key: str, answer_json: str) -> None: ...


def rules_key(provider: Provider, rules: Rules, config: Config) -> str:
    """Identify everything that shapes an answer; any change means a fresh one."""
    p = config.provider
    shape: dict[str, object] = {
        "v": PROMPT_VERSION,
        "provider": provider.name,
        "model": p.model,
        "effort": p.effort,
        "max_chars": p.max_chars_per_file,
        "privacy": config.privacy.descriptions,
        "language": rules.language,
        "date_order": rules.date_order,
        "categories": [[c.name, c.hint] for c in rules.categories],
        "examples": [[e.old_value, e.new_value, e.extension, e.is_unit] for e in rules.examples],
    }
    if p.base_url is not None:
        # Two servers can serve models with the same name; their answers differ.
        # Added only when set, so keys for providers without a URL don't change.
        shape["base_url"] = _server(p.base_url)
    material = json.dumps(
        shape,
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()


def _server(url: str) -> str:
    """The URL with its scheme and host in lower case (they ignore case)."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, "", ""))


def vision_key(text_key: str, config: Config) -> str:
    """The cache key for answers given with an attachment: the rules plus the vision limits."""
    v = config.vision
    material = f"{text_key}|vision|{v.max_image_px}|{v.max_pdf_pages}"
    return hashlib.sha256(material.encode()).hexdigest()


def ocr_key(text_key: str, config: Config) -> str:
    """The cache key for answers given from OCR text: the rules plus what shapes that text."""
    o = config.ocr
    material = json.dumps(
        [text_key, "ocr", ocr.HELPER_VERSION, o.languages, o.max_pages, ocr.MAX_PX],
        ensure_ascii=False,
    )
    return hashlib.sha256(material.encode()).hexdigest()


def answer_key(ctx: FileContext, text_key: str, config: Config, *, vision: bool) -> str:
    """The cache key ``ctx``'s answer is kept under: the rules, plus what shapes OCR text
    when it came from OCR, plus the vision limits when an attachment went along (an image
    sent with its recognised text depends on both)."""
    key = text_key
    if ctx.metadata.text_source == "ocr":
        key = ocr_key(key, config)
    if vision:
        key = vision_key(key, config)
    return key


def wants_attachment(ctx: FileContext, provider: Provider, config: Config) -> bool:
    """Vision is on, ``ctx`` is an image or scanned PDF, and the provider reads that type."""
    return (
        config.vision.enabled
        and ctx.visual is not None
        and VISUAL_MEDIA_TYPES[ctx.visual] in provider.attachments
    )


def pinned_category(ctx: FileContext, config: Config) -> str | None:
    """The category of ``ctx``'s input when that input has a fixed category and names its
    files by content (``Config.names_by_content``): the AI is asked for a name and a
    description, never for a category. ``None`` for any other file."""
    if ctx.input is None:
        return None
    rules = config.input_rules(ctx.input)
    return rules.category if config.names_by_content(rules) else None


def pinned_rules(rules: Rules, category: str, config: Config) -> Rules:
    """``rules`` with ``category`` as the only one to choose from: corrections are about
    choosing a category, so none go along."""
    found = config.category(category)
    hint = found.hint if found is not None else None
    return replace(rules, categories=(CategoryRule(category, hint),), examples=())


def _pinned(answer: Classification, category: str | None) -> Classification:
    """``answer`` with the input's fixed category, whatever the model wrote."""
    if category is None or answer.category == category:
        return answer
    return answer.model_copy(update={"category": category})


def correction_examples(rows: Iterable[CorrectionRow], config: Config) -> tuple[Correction, ...]:
    """The newest category corrections to send as examples, at most
    ``provider.max_examples``.

    A file whose name is sensitive or matches ``never_send``, under its original
    or its current name, is never used: its content was withheld, and so is
    what was learned from it. Name corrections are never sent: both names are
    text from the file or the model.
    """
    limit = config.provider.max_examples
    chosen: list[Correction] = []
    batches: set[tuple[object, ...]] = set()
    for row in rows:
        if len(chosen) >= limit:
            break
        if row.field != "category":
            continue
        # One run that fixed many files the same way ("accept all" in the interface)
        # teaches one thing: one example, not a window full of it. Keyed once the
        # row may be sent, so a withheld one never hides the rest of its batch.
        same = (row.run_id, row.field, row.old_value, row.new_value, row.extension)
        if row.run_id is not None and same in batches:
            continue
        names = {row.original_name, row.current_name}
        if any(
            sensitive_name(n, config.sensitive.allow_names)
            or withheld_by_config(n, config.never_send)
            for n in names
        ):
            continue
        if row.run_id is not None:
            batches.add(same)
        chosen.append(
            Correction(
                old_value=row.old_value,
                new_value=row.new_value,
                extension=row.extension,
                is_unit=row.is_unit,
            )
        )
    return tuple(chosen)


@dataclass(slots=True)
class Classified:
    decisions: list[Decision] = field(default_factory=list)
    deferred: list[FileContext] = field(default_factory=list)
    """Not sent because the cost cap was reached; retried next run."""
    cost_usd: float = 0.0
    cost_known: bool = True
    """False once a call was billed at prices the provider does not know (``prices_known``):
    ``cost_usd`` then leaves those calls out."""
    cached: int = 0
    """Answers reused from the cache, at no cost."""
    outage: tuple[Outage, str] | None = None
    """Why the sending stopped (``Outage``), and the last error; the files it left are in
    ``deferred``."""
    answered: int = 0
    """Files the provider classified in this run (not from the cache)."""
    sent: int = 0
    """Files sent to the provider (at least one call each)."""
    internal_errors: list[str] = field(default_factory=list)
    """The tracebacks of what providers raised that they should not have (``_Unexpected``),
    for the run's log: such a failure is flib's to fix, not the model's."""

    @property
    def run_cost(self) -> float | None:
        """What the run records in ``runs.cost_usd``: ``None`` when the cost is unknown."""
        return self.cost_usd if self.cost_known else None


OUTAGE_STREAK = 3
"""Files in a row whose last try failed in a way that may be the server's (a 5xx, a
dropped connection, a timeout), with no answer in between, after which a run stops
sending: one file's trouble is never enough to stop it (``classify_all``)."""
MAX_WAIT = 60.0
"""The longest a run waits before a retry, even when the provider asks for more."""


class _Unexpected(str):
    """Why a file failed when its provider raised something it should not have (not a
    ``ProviderError``): an invalid answer for that file, which may be flib's own fault,
    so it waits and is tried again later (``Decision.backoff``) rather than never."""

    __slots__ = ()


class _CapAfterFailure(str):
    """Why a file failed when the cost cap was reached between its retries, after at
    least one billed try: an attempt counted, and the backoff, like any failure that may
    be the server's (deferring it would bill it again first in every later run)."""

    __slots__ = ()


def classify_all(
    contexts: list[FileContext],
    provider: Provider,
    rules: Rules,
    config: Config,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    cache: AnswerCache | None = None,
    prepare: Callable[[FileContext, VisionConfig], Attachment] = visual.prepare,
    progress: Progress | None = None,
    returning: Collection[str] = (),
) -> Classified:
    """``returning``: content hashes of files back from a wait (``Candidate.returning``);
    their failures never count toward ``OUTAGE_STREAK``."""
    settings = config.provider
    cap = config.limits.max_cost_usd_per_run
    # Local providers (no API behind them) need no rate limit.
    interval = 0.0 if provider.local else 60.0 / settings.requests_per_minute
    result = Classified()
    last_call: float | None = None
    text_key = rules_key(provider, rules, config) if cache is not None else ""
    clean = scrubber(config.privacy.descriptions)
    streak: list[int] = []  # where in ``decisions`` the files failing in a row are
    per_input = _PerInput(provider, rules, config, text_key)

    def ask(sent: FileContext, rules: Rules) -> Classification | ProviderError | str:
        """One file, with its retries: the answer, the provider's last error when it
        was retryable (throttled, or the server's or the file's), or why it failed
        (``_CapAfterFailure`` when its retries reached the cost cap)."""
        nonlocal last_call
        error = "not classified"
        for attempt in range(settings.max_retries + 1):
            if attempt and cap is not None and result.cost_usd >= cap:
                # The retries spent the cap. The file was sent and billed already: it
                # fails with an attempt counted, never deferred to be billed first again.
                return _CapAfterFailure(f"{error}; the cost cap was reached before a retry")
            if last_call is not None:
                wait = interval - (clock() - last_call)
                if wait > 0:
                    sleep(wait)
            last_call = clock()
            try:
                answer = clean(provider.classify(sent, rules))
            except FatalProviderError as exc:
                # What was billed before it stopped still counts (the daily cap, #90).
                _bill(result, provider)
                exc.spent = result.run_cost  # type: ignore[attr-defined]
                raise
            except ProviderError as exc:
                if exc.timed_out:
                    timed_out_usage(provider, sent, rules)
                _bill(result, provider)
                error = f"classification failed: {exc}"[:500]
                if not exc.retryable:
                    return error
                if attempt < settings.max_retries:
                    sleep(min(exc.retry_after or 2.0**attempt, MAX_WAIT))
                    continue
                return exc
            except ValidationError as exc:
                _bill(result, provider)
                return f"invalid answer: {exc}"[:500]
            except Exception as exc:
                # A provider must turn whatever an answer holds into a ProviderError; one
                # that did not (an OverflowError from a number a file steered the model
                # into) fails this file, never the run: one file must not stop them all.
                if os.environ.get(RAISE_UNEXPECTED):
                    raise
                _bill(result, provider)
                log.warning(
                    "%s raised %s for one file; counted as a failed answer",
                    provider.name,
                    type(exc).__name__,
                    exc_info=exc,
                )
                trace = "".join(traceback.format_exception(exc)).rstrip()
                result.internal_errors.append(f"{sent.path.name}: {trace}"[:20_000])
                return _Unexpected(
                    f"flib could not use the answer (internal error: {type(exc).__name__})"
                )
            _bill(result, provider)
            return answer
        return error  # pragma: no cover - the loop always returns

    total = sum(1 for ctx in contexts if not (ctx.sensitive or ctx.metadata.too_slow))
    done = 0
    for ctx in contexts:
        if ctx.sensitive:
            result.decisions.append(Decision(ctx))
            continue
        if ctx.metadata.too_slow:
            result.decisions.append(slow_decision(ctx))
            continue
        if progress is not None:
            progress(done, total, ctx)
        done += 1
        if not config.provider.asks_ai:
            result.decisions.append(Decision(ctx, provider.classify(ctx, rules), by_type=True))
            result.answered += 1
            continue
        pin, asked, base_key = per_input.of(ctx)
        if pin is not None and not shows_content(ctx, config, provider):
            # Nothing to name it from (``flib reprocess`` does not set such files apart
            # first): filed by its input's rule, with no call.
            result.decisions.append(rule_decision(ctx, pin))
            continue
        vision = wants_attachment(ctx, provider, config)
        key = answer_key(ctx, base_key, config, vision=vision) if cache is not None else ""
        if cache is not None:
            hit = cache.cached_answer(ctx.sha256, key, max_age_days=CACHE_DAYS)
            if hit is not None:
                try:
                    answer = _pinned(clean(Classification.model_validate_json(hit)), pin)
                    result.decisions.append(Decision(replace(ctx, vision_used=vision), answer))
                    result.cached += 1
                    continue
                except ValidationError:
                    pass  # stale format: ask again
        if result.outage is not None or (cap is not None and result.cost_usd >= cap):
            result.deferred.append(ctx)
            continue
        sent = ctx
        if vision:
            try:
                sent = replace(ctx, attachment=prepare(ctx, config.vision))
            except Exception as exc:
                incomplete(exc)  # pypdf missing is no trouble with the PDF
                if pin is not None and not ctx.text:
                    # Named by content, and nothing left to send: its name would come
                    # from its old name alone. Filed by its input's rule, with no call.
                    result.decisions.append(rule_decision(ctx, pin))
                    continue
                # Any trouble with the image or PDF: classify from metadata (RF-27).
                vision = False
                key = answer_key(ctx, base_key, config, vision=False) if cache is not None else ""
        result.sent += 1
        got = ask(sent, asked)
        if isinstance(got, Classification):
            got = _pinned(got, pin)
            streak.clear()
            result.answered += 1
            # The decision keeps no attachment: the bytes are needed for the call only.
            result.decisions.append(Decision(replace(ctx, vision_used=vision), got))
            if cache is not None:
                cache.cache_answer(ctx.sha256, key, got.model_dump_json())
        elif isinstance(got, _CapAfterFailure):
            # Counted and backed off, but no sign of the server's state: the streak
            # neither grows nor resets.
            result.decisions.append(Decision(ctx, error=got[:500], backoff=True))
        elif isinstance(got, _Unexpected):
            # flib's own trouble with the answer: the file fails with the backoff, and the
            # same trouble three times in a row stops the run like a failing server.
            streak.append(len(result.decisions))
            result.decisions.append(Decision(ctx, error=got[:500], backoff=True))
            if len(streak) >= OUTAGE_STREAK:
                result.outage = ("failing", str(got))
                for at in streak:
                    result.decisions[at] = replace(result.decisions[at], pause=True)
        elif isinstance(got, str):
            streak.clear()  # the provider answered: the file's own failure
            result.decisions.append(Decision(ctx, error=got))
        elif got.throttled or got.unreachable:
            # Load, or no connection at all: never this file's fault. Stop sending for
            # this run and count nothing.
            if got.unreachable:
                result.sent -= 1  # it never got there
            result.outage = ("throttled" if got.throttled else "unreachable", str(got))
            result.deferred.append(ctx)
        elif ctx.sha256 in returning:
            # Back from a wait, and failed again: it fails, waits longer, and never
            # counts toward stopping the run (it would stop every run it came back to).
            error = f"classification failed: {got}"[:500]
            result.decisions.append(Decision(ctx, error=error, backoff=True, pause=True))
        else:
            # The server's trouble or this file's: the file fails, with an attempt
            # counted, and waits longer and longer once out of attempts (``backoff``).
            error = f"classification failed: {got}"[:500]
            streak.append(len(result.decisions))
            result.decisions.append(Decision(ctx, error=error, backoff=True))
            if len(streak) >= OUTAGE_STREAK:
                result.outage = (_stopped(provider, got), str(got))
                # Those files step aside for a while, so the next run starts with others.
                # Only they: a sensitive file or a cache hit between them is no failure.
                for at in streak:
                    result.decisions[at] = replace(result.decisions[at], pause=True)
    return result


class _PerInput:
    """The rules and cache key a file is classified under: those of the run, or, for a
    file of an input that names its files by content, its pinned category's (one key
    per category, worked out once)."""

    def __init__(self, provider: Provider, rules: Rules, config: Config, text_key: str) -> None:
        self._provider = provider
        self._rules = rules
        self._config = config
        self._text_key = text_key
        self._pinned: dict[str, tuple[Rules, str]] = {}

    def of(self, ctx: FileContext) -> tuple[str | None, Rules, str]:
        """``(pinned category or None, rules, cache key of the rules)`` for ``ctx``."""
        pin = pinned_category(ctx, self._config)
        if pin is None:
            return None, self._rules, self._text_key
        if pin not in self._pinned:
            asked = pinned_rules(self._rules, pin, self._config)
            key = rules_key(self._provider, asked, self._config) if self._text_key else ""
            self._pinned[pin] = (asked, key)
        asked, key = self._pinned[pin]
        return pin, asked, key


def slow_decision(ctx: FileContext) -> Decision:
    """A file whose reading took longer than allowed, with attempts left: never sent (its
    secret scan did not run), it fails with an attempt counted and is tried again, often
    on a Mac less busy. Its last attempt sends it to review instead (``planner.unread``)."""
    error = f"{ctx.metadata.extraction_error or 'reading it took too long'}; tried again later"
    return Decision(ctx, error=error[:500], backoff=True)


def _stopped(provider: Provider, last: ProviderError) -> Outage:
    """How a stop after ``OUTAGE_STREAK`` failures is worded: the provider's probe, when
    it has one (``reachable``: a server's model list), says whether it still answers.
    It decides nothing about attempts."""
    del last
    probe = getattr(provider, "reachable", None)
    answers = probe() if callable(probe) else None
    return "failing_down" if answers is False else "failing"


@dataclass(frozen=True, slots=True)
class Estimate:
    files: int
    cached: int
    """Answered by the classification cache, at no cost."""
    to_ask: int
    cost_usd: float
    """What asking for the ``to_ask`` files typically costs (``estimated_usage``)."""
    cost_max: float = 0.0
    """The most it can cost (``bound_usage``): every answer as long as allowed, every
    retry billed again."""
    others: int = 0
    """Items of the run that need no AI at all (duplicates, inputs with a fixed
    category), counted by the caller so the numbers a person reads add up."""

    @property
    def sensitive(self) -> int:
        """Of ``files``, the sensitive ones: never sent."""
        return self.files - self.cached - self.to_ask

    @property
    def items(self) -> int:
        """Every item of the run: ``files`` and ``others``."""
        return self.files + self.others


def estimate_contexts(
    contexts: Iterable[FileContext],
    provider: Provider,
    rules: Rules,
    config: Config,
    cache: AnswerCache | None,
) -> Estimate:
    """How many answers the cache has, and roughly what asking for the rest costs.
    Sensitive files are never sent: they count in ``files`` only."""
    text_key = rules_key(provider, rules, config)
    per_input = _PerInput(provider, rules, config, text_key)
    files = cached = to_ask = 0
    cost = most = 0.0
    for ctx in contexts:
        pin, asked, base_key = per_input.of(ctx)
        unsent = ctx.sensitive or ctx.metadata.too_slow
        if pin is not None and not unsent and not shows_content(ctx, config, provider):
            continue  # filed by its input's rule, with no call (``classify_all``)
        files += 1
        if ctx.sensitive or ctx.metadata.too_slow or not config.provider.asks_ai:
            continue  # never sent
        vision = wants_attachment(ctx, provider, config)
        key = answer_key(ctx, base_key, config, vision=vision)
        if cache is not None and cache.cached_answer(ctx.sha256, key, max_age_days=CACHE_DAYS):
            cached += 1
            continue
        to_ask += 1
        cost += provider.cost_usd(estimated_usage(ctx, asked, config, vision))
        most += provider.cost_usd(bound_usage(ctx, asked, config, vision))
    return Estimate(files, cached, to_ask, cost, most)


def estimated_usage(ctx: FileContext, rules: Rules, config: Config, vision: bool) -> Usage:
    """Roughly what one request for ``ctx`` bills, before it is sent."""
    chars = len(system_prompt(rules)) + len(user_message(ctx))
    tokens = chars // CHARS_PER_TOKEN + (attachment_tokens(ctx, config) if vision else 0)
    return Usage(input_tokens=tokens, output_tokens=ANSWER_TOKENS)


def bound_usage(ctx: FileContext, rules: Rules, config: Config, vision: bool) -> Usage:
    """The most one file's requests can bill: the prompt at one token per byte (a token
    is never shorter than a byte, whatever the script or the escaping), the answer at
    ``MAX_OUTPUT_TOKENS`` (thinking included), and that for every attempt, retries
    being billed again."""
    size = len(system_prompt(rules).encode()) + len(user_message(ctx).encode())
    tokens = size + (attachment_tokens(ctx, config) if vision else 0)
    calls = config.provider.max_retries + 1
    return Usage(input_tokens=tokens * calls, output_tokens=MAX_OUTPUT_TOKENS * calls)


def attachment_tokens(ctx: FileContext, config: Config) -> int:
    """At most what an image, or a scanned PDF's first pages, adds to a request."""
    side = config.vision.max_image_px
    pages = config.vision.max_pdf_pages if ctx.visual == "pdf" else 1
    return side * side // PIXELS_PER_TOKEN * pages


RULE_DESCRIPTION = "filed by its input's fixed category"
"""The answer's description for a file filed by rule; never stored (``by_rule``)."""
MAX_NAME_TAGS = 5
_WORD = re.compile(r"[^\W\d_]{3,}")


def name_tags(name: str) -> list[str]:
    """Up to ``MAX_NAME_TAGS`` words of a file name (letters only, three or more), lower case."""
    stem = name.rsplit(".", 1)[0] if "." in name.lstrip(".") else name
    tags: list[str] = []
    for word in _WORD.findall(stem):
        tag = word.casefold()[:40]
        if tag not in tags:
            tags.append(tag)
        if len(tags) >= MAX_NAME_TAGS:
            break
    return tags


def rule_decisions(
    contexts: Iterable[FileContext], config: Config, provider: Provider | None = None
) -> tuple[list[Decision], list[FileContext]]:
    """The decisions for files of inputs with a fixed category, and the other contexts.

    No provider is involved: the category is the input's, the confidence 1, the
    name the file's own (``rename`` on the input applies the naming pattern to it).
    A file of an input with ``name: content`` that has something to send is one of the
    other contexts (``shows_content``; ``provider``: whether it reads the file's image):
    ``classify_all`` asks for its name with the category pinned.
    """
    decided: list[Decision] = []
    rest: list[FileContext] = []
    for ctx in contexts:
        rules = config.input_rules(ctx.input) if ctx.input is not None else None
        if rules is None or rules.category is None:
            rest.append(ctx)
            continue
        if config.names_by_content(rules) and shows_content(ctx, config, provider):
            rest.append(ctx)
            continue
        if ctx.sensitive:
            decided.append(Decision(ctx))  # stays where it is, like any sensitive file
            continue
        if ctx.metadata.too_slow:
            decided.append(slow_decision(ctx))
            continue
        decided.append(rule_decision(ctx, rules.category))
    return decided, rest


def rule_decision(ctx: FileContext, category: str) -> Decision:
    """``ctx`` filed into its input's ``category`` with no AI: confidence 1, its own
    name, tags from the words of its name, a description that is never stored."""
    stem = ctx.path.stem if not ctx.is_unit else ctx.path.name
    answer = Classification(
        category=category,
        suggested_name=(stem.strip() or "unnamed")[:200],
        description=RULE_DESCRIPTION,
        tags=name_tags(ctx.path.name),
        confidence=1.0,
        name_choice="original",
    )
    return Decision(ctx, answer, by_rule=True)


def shows_content(ctx: FileContext, config: Config, provider: Provider | None) -> bool:
    """``ctx`` has something the AI can name it from: text to send (recognised text
    included), or an image the provider reads (``vision.enabled``). Never a sensitive file,
    one whose reading took too long, or a folder unit (never renamed)."""
    if ctx.sensitive or ctx.metadata.too_slow or ctx.is_unit:
        return False
    if ctx.text:
        return True
    return provider is not None and wants_attachment(ctx, provider, config)


CHARS_PER_TOKEN = 3
"""For an estimate only: fewer characters per token than most text has, so more tokens."""
ATTACHMENT_TOKENS = 1600
"""For an estimate only: about what a downscaled image or a page costs."""


def timed_out_usage(provider: Provider, sent: FileContext, rules: Rules) -> None:
    """A call that timed out reported nothing, but may have been billed: count it as
    its whole prompt in and ``MAX_OUTPUT_TOKENS`` out, unless it reported more."""
    usage = provider.last_usage
    if usage.cost_usd is not None or usage.input_tokens or usage.output_tokens:
        return
    chars = len(system_prompt(rules)) + len(user_message(sent))
    tokens = chars // CHARS_PER_TOKEN + 1
    if sent.attachment is not None:
        tokens += ATTACHMENT_TOKENS
    provider.last_usage = Usage(tokens, MAX_OUTPUT_TOKENS, usage.models)


def _bill(result: Classified, provider: Provider) -> None:
    """Add the cost of the provider's last call; resets it so nothing is counted twice."""
    usage = provider.last_usage
    result.cost_usd += provider.cost_usd(usage)
    if usage.cost_usd is None and not prices_known(provider):
        result.cost_known = False
    provider.last_usage = Usage()


def prices_known(provider: Provider) -> bool:
    """Whether ``provider.cost_usd`` reflects real prices. A provider may say it does not
    (an optional ``prices_known`` attribute); by default it does."""
    return bool(getattr(provider, "prices_known", True))
