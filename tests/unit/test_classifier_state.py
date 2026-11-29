"""The cost cap between retries, and which files a stop pauses (second audit, M1, L5).

Every provider is an offline fake.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from file_librarian import pipeline
from file_librarian.classifier import classify_all
from file_librarian.config import Config
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.pipeline import rules_for
from file_librarian.providers.base import ProviderError, Usage
from file_librarian.providers.fake import FakeProvider
from tests._helpers import answer, context_for, fake_config, put, rows

OLD = 1_700_000_000.0


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    from file_librarian import classifier

    defaults = classifier.classify_all.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)


class TimesOut(FakeProvider):
    """Every call for ``bad.txt`` times out; the classifier bills it at an estimate.
    Priced like claude-code's fallback: about $0.20 a call."""

    name = "fake"
    local = True

    def __init__(self) -> None:
        super().__init__(default=answer("Finance", confidence=0.99))
        self.bad_calls = 0

    def cost_usd(self, usage: Usage) -> float:
        return (usage.input_tokens * 10 + usage.output_tokens * 50) / 1_000_000

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        if context.path.name == "bad.txt":
            self.bad_calls += 1
            self.calls.append(context)
            raise ProviderError("claude did not answer within 60s", retryable=True, timed_out=True)
        return super().classify(context, rules)


def _state(cfg: Config) -> dict[str, tuple[str, int]]:
    return {
        r["original_name"]: (r["status"], r["attempts"])
        for r in rows(cfg, "SELECT original_name, status, attempts FROM files")
    }


def test_a_file_whose_retries_reach_the_cap_is_counted_not_deferred(downloads: Path) -> None:
    """A file that times out on every try, oldest in the folder, with a $0.50 cap: its
    retries reach the cap. It fails with an attempt counted each run, and once out of
    attempts it waits (backoff): the other files get their turn, nothing is billed for
    it forever."""
    put(downloads, "bad.txt", b"please think at length " * 50, mtime=OLD)
    for i in range(3):
        put(downloads, f"good{i}.txt", f"invoice {i}".encode(), mtime=OLD + 10 + i)
    cfg = fake_config(downloads, limits={"max_cost_usd_per_run": 0.5})
    provider = TimesOut()
    for _ in range(cfg.limits.max_attempts):
        outcome = pipeline.run(cfg, provider, simulate=False)
        assert outcome.deferred == 3  # only the files never sent wait for free
    assert _state(cfg)["bad.txt"] == ("failed", cfg.limits.max_attempts)
    ((after,),) = rows(cfg, "SELECT retry_after FROM files WHERE status = 'failed'")
    assert after is not None  # it waits, then is tried again: never stuck, never billed first
    calls = provider.bad_calls
    pipeline.run(cfg, provider, simulate=False)
    assert provider.bad_calls == calls  # waiting: not sent
    assert all(_state(cfg)[f"good{i}.txt"][0] == "organized" for i in range(3))


def test_a_file_deferred_by_the_cap_before_it_was_sent_stays_free(downloads: Path) -> None:
    put(downloads, "bad.txt", b"please think at length " * 50, mtime=OLD)
    put(downloads, "later.txt", b"invoice", mtime=OLD + 10)
    cfg = fake_config(downloads, limits={"max_cost_usd_per_run": 0.5})
    outcome = pipeline.run(cfg, TimesOut(), simulate=False)
    assert outcome.deferred == 1
    assert "later.txt" not in _state(cfg)  # never sent: nothing recorded, no attempt


class FailsOn(FakeProvider):
    """HTTP 500 for the files named in ``bad``; Finance for the others."""

    def __init__(self, bad: set[str]) -> None:
        super().__init__(default=answer("Finance", confidence=0.99))
        self.bad = bad

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        if context.path.name in self.bad:
            raise ProviderError("temporary API error: InternalServerError", retryable=True)
        return super().classify(context, rules)


@pytest.mark.parametrize("between", ["sensitive", "cached"])
def test_the_stop_pauses_the_files_that_failed_not_those_between(
    downloads: Path, between: str
) -> None:
    """A sensitive file or a cache hit between failures neither breaks the streak nor is
    paused in place of the first failing file."""
    cfg = fake_config(downloads)
    names = ["f1.txt", "middle.txt", "f2.txt", "f3.txt", "good.txt"]
    contexts = []
    for i, name in enumerate(names):
        ctx = context_for(put(downloads, name, name.encode(), mtime=OLD + i), cfg)
        if name == "middle.txt" and between == "sensitive":
            ctx = replace(ctx, sensitive=True)
        contexts.append(ctx)

    class Cache:
        def cached_answer(self, sha256: str, rules_key: str, *, max_age_days: int) -> str | None:
            del rules_key, max_age_days
            if between == "cached" and sha256 == contexts[1].sha256:
                return answer("Finance", confidence=0.99).model_dump_json()
            return None

        def cache_answer(self, sha256: str, rules_key: str, answer_json: str) -> None:
            del sha256, rules_key, answer_json

    result = classify_all(
        contexts,
        FailsOn({"f1.txt", "f2.txt", "f3.txt"}),
        rules_for(cfg),
        cfg,
        sleep=lambda _s: None,
        cache=Cache(),
    )
    assert result.outage is not None and result.outage[0] == "failing"
    paused = {d.context.path.name for d in result.decisions if d.pause}
    assert paused == {"f1.txt", "f2.txt", "f3.txt"}
    assert [c.path.name for c in result.deferred] == ["good.txt"]
