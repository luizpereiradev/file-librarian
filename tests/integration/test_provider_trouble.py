"""What a run does when the provider fails: the table of cases (review of #174).

The rules (``classifier``, ``ProviderError``):

- throttling (429, 529, ``Retry-After``) is never the file's fault: retried after the
  wait asked for; if it persists, the run stops sending, no attempt counted;
- an error that can be the server's or the file's (5xx, a dropped connection, a
  timeout) fails that file with an attempt counted, and the run goes on;
- ``OUTAGE_STREAK`` (3) such files in a row, with no answer between, stop the run:
  the files not sent are left untouched, those three wait a day;
- a file out of attempts on such errors waits 1, 3, then 7 days (backoff), skipped
  without a word until then, never stuck for good; ``flib retry`` lets it go now;
- the outage record (``flib status``, the Status page, the menu bar item) is set only
  by a stop, and cleared by the first file classified.

Each case asserts what was filed, the attempts, the requests made and what
``flib status`` says. Every provider is a fake: nothing reaches a network.
"""

from __future__ import annotations

import json
import urllib.error
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
from typer.testing import CliRunner

from file_librarian import cli, menubar_state
from file_librarian.classifier import OUTAGE_STREAK
from file_librarian.config import Config, ProviderConfig, load_config
from file_librarian.db.store import BACKOFF_DAYS, Store
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.providers.base import ProviderError, Usage
from file_librarian.providers.fake import FakeProvider
from tests._helpers import FakeClient, answer, put, reply, rows, write_config

runner = CliRunner()
ANTHROPIC = "{name: anthropic, model: claude-haiku-5-5}"
OLD = 1_700_000_000.0

Failure = Callable[[FileContext, int], Exception | None]
"""For a file and the how-manyeth call it is, the error to raise, or ``None``."""


class Scripted(FakeProvider):
    """A provider that fails as ``fail`` says, and otherwise files everything in Finance;
    ``calls`` holds every request, failed ones included."""

    name = "anthropic"
    local = False

    def __init__(self, fail: Failure | None = None) -> None:
        super().__init__(default=answer("Finance", confidence=0.99))
        self.fail = fail
        self.made = 0

    def cost_usd(self, usage: Usage) -> float:
        return 0.0

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        self.made += 1
        error = self.fail(context, self.made) if self.fail is not None else None
        if error is not None:
            self.calls.append(context)
            raise error
        return super().classify(context, rules)


def on(names: set[str], error: Callable[[], Exception]) -> Failure:
    return lambda ctx, _n: error() if ctx.path.name in names else None


def server_error() -> ProviderError:
    return ProviderError("temporary API error: InternalServerError", retryable=True)


def unreachable() -> ProviderError:
    return ProviderError("temporary API error: APIConnectionError", unreachable=True)


def throttled() -> ProviderError:
    return ProviderError("temporary API error: RateLimitError", throttled=True, retry_after=1)


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    from file_librarian import classifier

    waits: list[float] = []
    defaults = classifier.classify_all.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "sleep", waits.append)
    return waits


@pytest.fixture
def path(tmp_path: Path, downloads: Path) -> Path:
    return write_config(tmp_path, downloads, provider=ANTHROPIC)


def files(downloads: Path, *names: str) -> None:
    """``names`` in that order, oldest first: the order a run takes them in."""
    for i, name in enumerate(names):
        put(downloads, name, name.encode(), mtime=OLD + i)


def use(monkeypatch: pytest.MonkeyPatch, provider: object) -> None:
    monkeypatch.setattr(cli, "get_provider", lambda _config: provider)


def run(path: Path) -> str:
    result = runner.invoke(cli.app, ["run", "-c", str(path)])
    assert result.exit_code == 0, result.output
    return str(result.stdout)


def state(cfg: Config) -> dict[str, tuple[str, int, bool]]:
    """Each file by its first name: status, attempts, and whether it waits (backoff)."""
    return {
        r["original_name"]: (r["status"], r["attempts"], r["retry_after"] is not None)
        for r in rows(cfg, "SELECT original_name, status, attempts, retry_after FROM files")
    }


def status_of(path: Path) -> str:
    return str(runner.invoke(cli.app, ["status", "-c", str(path)]).stdout)


TRIES = 4
"""Requests for a file that keeps failing in a retryable way: 1 + provider.max_retries."""


# --- one or two bad files never hold up the others ------------------------------------------


@pytest.mark.parametrize(
    "order",
    [
        ("bad.png", "a.txt", "b.txt", "c.txt"),  # first
        ("a.txt", "b.txt", "c.txt", "bad.png"),  # last
        ("a.txt", "bad.png", "b.txt", "c.txt"),  # among them
    ],
)
def test_one_bad_file_fails_alone_and_the_others_are_filed(
    order: tuple[str, ...], path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, *order)
    provider = Scripted(on({"bad.png"}, server_error))
    use(monkeypatch, provider)
    out = run(path)
    assert "3 organized" in out and "1 failed" in out
    assert "in a row" not in out
    assert state(load_config(path))["bad.png"] == ("failed", 1, False)
    assert provider.made == TRIES + 3
    assert "could not be used" not in status_of(path)


def test_one_bad_file_alone_steps_aside_once_out_of_attempts(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad.png")
    provider = Scripted(on({"bad.png"}, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    for attempt in range(1, cfg.limits.max_attempts + 1):
        run(path)
        assert state(cfg)["bad.png"][:2] == ("failed", attempt)
    assert state(cfg)["bad.png"] == ("failed", 3, True)  # backoff: a day
    made = provider.made
    out = run(path)  # not due: skipped without a word, no request
    assert provider.made == made and "bad.png" not in out
    said = status_of(path)
    assert "could not be classified after 3 attempts; next try on" in said
    assert "`flib retry` tries now" in said
    assert "could not be used" not in said  # one file is no outage


def test_two_bad_files_in_a_row_fail_and_the_others_are_filed(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad1.png", "bad2.png", "a.txt", "b.txt", "c.txt")
    provider = Scripted(on({"bad1.png", "bad2.png"}, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    for _ in range(8):  # eight runs in a row
        run(path)
    found = state(cfg)
    assert all(found[n] == ("organized", 0, False) for n in ("a.txt", "b.txt", "c.txt"))
    assert found["bad1.png"] == ("failed", 3, True) == found["bad2.png"]
    assert provider.made == 2 * 3 * TRIES + 3  # three runs each, then they wait
    assert "could not be used" not in status_of(path)


def test_three_bad_files_in_a_row_stop_the_run_then_step_aside(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad1.png", "bad2.png", "bad3.png", "a.txt", "b.txt")
    provider = Scripted(on({"bad1.png", "bad2.png", "bad3.png"}, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    first = run(path)
    assert "failed for 3 files in a row" in first
    assert "2 more were left as they are" in first
    assert provider.made == OUTAGE_STREAK * TRIES
    assert all(state(cfg)[f"bad{i}.png"] == ("failed", 1, True) for i in (1, 2, 3))
    assert "a.txt" not in state(cfg)  # untouched
    assert "the AI provider could not be used in the last run" in status_of(path)
    second = run(path)  # the three wait: the others are filed
    assert "2 organized" in second and provider.made == OUTAGE_STREAK * TRIES + 2
    assert "could not be used" not in status_of(path)  # a file classified clears it


# --- throttling: never the file's fault -----------------------------------------------------


def test_a_rate_limit_then_an_answer_costs_nothing(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch, _no_waiting: list[float]
) -> None:
    files(downloads, "a.txt", "b.txt")
    provider = Scripted(lambda _ctx, n: throttled() if n == 1 else None)
    use(monkeypatch, provider)
    assert "2 organized" in run(path)
    assert provider.made == 3 and _no_waiting[:1] == [1]  # the wait it asked for
    assert all(s == ("organized", 0, False) for s in state(load_config(path)).values())


@pytest.mark.parametrize("error", [throttled, lambda: ProviderError("529", throttled=True)])
def test_persistent_throttling_stops_the_run_and_counts_no_attempt(
    error: Callable[[], Exception], path: Path, downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    files(downloads, "a.txt", "b.txt", "c.txt")
    provider = Scripted(lambda _ctx, _n: error())
    use(monkeypatch, provider)
    out = run(path)
    # A 429 is a limit on this account's rate; a 529 is the provider's own load, where a
    # lower provider.requests_per_minute would not help.
    assert ("is limiting how fast flib may send" in out) or ("is overloaded:" in out)
    assert ("requests_per_minute" in out) is ("is limiting how fast" in out)
    assert "3 files were left as they are, with no attempt counted" in out
    assert provider.made == TRIES  # one file, its retries, then nothing more
    assert state(load_config(path)) == {}
    assert "could not be used in the last run" in status_of(path)


def test_a_rate_limited_file_is_never_blamed_when_the_next_one_succeeds(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "a.txt", "b.txt")
    use(monkeypatch, Scripted(on({"a.txt"}, throttled)))
    run(path)
    assert "a.txt" not in state(load_config(path))  # waits, no attempt


def test_a_flapping_provider_files_everything(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "a.txt", "b.txt", "c.txt", "d.txt")

    def overloaded() -> ProviderError:
        return ProviderError("529", throttled=True)

    errors: list[Callable[[], ProviderError]] = [server_error, overloaded]
    # calls 1, 3, 5... fail, with a 503 and a 529 in turn; each retry gets an answer
    provider = Scripted(lambda _ctx, n: errors[(n // 2) % 2]() if n % 2 else None)
    use(monkeypatch, provider)
    assert "4 organized" in run(path)
    assert all(s == ("organized", 0, False) for s in state(load_config(path)).values())


# --- a real outage, and recovery ----------------------------------------------------------------


def test_a_provider_that_refuses_every_connection_costs_no_attempt(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ollama not started, a laptop offline. A connection never
    made is no file's fault: three runs, no attempt, nothing waits; back up, all filed."""
    names = [f"f{i}.txt" for i in range(5)]
    files(downloads, *names)
    down = Scripted(lambda _ctx, _n: unreachable())
    use(monkeypatch, down)
    cfg = load_config(path)
    for _ in range(3):
        out = run(path)
        assert "Could not reach the AI provider (Anthropic)" in out
        assert "5 files were left as they are, with no attempt counted" in out
    assert down.made == 3 * TRIES  # one file a run, its retries, nothing more
    assert state(cfg) == {}
    assert "in the last 3 runs" in status_of(path)
    use(monkeypatch, Scripted())  # back up
    assert "5 organized" in run(path)
    assert "could not be used" not in status_of(path)


def test_a_real_outage_of_server_errors_then_recovery(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5xx on every call: it could be each file's, so at most three files get an attempt
    a run and wait a day; the others are untouched; all recover by themselves."""
    names = [f"f{i}.txt" for i in range(7)]
    files(downloads, *names)
    down = Scripted(lambda _ctx, _n: server_error())
    use(monkeypatch, down)
    cfg = load_config(path)
    assert "failed for 3 files in a row" in run(path)
    assert "failed for 3 files in a row" in run(path)  # the next three
    assert down.made == 2 * OUTAGE_STREAK * TRIES
    assert "in the last 2 runs" in status_of(path)
    found = state(cfg)
    assert sorted(found) == names[:6] and all(v == ("failed", 1, True) for v in found.values())
    use(monkeypatch, Scripted())  # back up
    assert "1 organized" in run(path)  # the one never tried
    assert "could not be used" not in status_of(path)
    with Store.open(cfg.database) as store:  # a day later
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
        store.conn.execute("UPDATE files SET retry_after = ?", (past,))
    assert "6 organized" in run(path)  # every one recovered by itself
    assert all(s[0] == "organized" for s in state(cfg).values())


def test_three_bad_files_coming_back_together_never_stop_a_run(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three bad files stopped a run and waited; they come due
    together. They now go after the files that never failed and, failing again, do not
    count toward the three-in-a-row stop: new files are filed in the same run."""
    bad = {"bad1.png", "bad2.png", "bad3.png"}
    files(downloads, "bad1.png", "bad2.png", "bad3.png", "a.txt")
    provider = Scripted(on(bad, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    assert "failed for 3 files in a row" in run(path)
    assert "1 organized" in run(path)
    put(downloads, "new1.txt", b"n1", mtime=OLD - 100)  # older than the bad ones
    put(downloads, "new2.txt", b"n2", mtime=OLD - 50)
    with Store.open(cfg.database) as store:  # their wait is over
        past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
        store.conn.execute("UPDATE files SET retry_after = ? WHERE status = 'failed'", (past,))
    provider.calls.clear()
    out = run(path)
    assert "2 organized" in out and "3 failed" in out
    assert "in a row" not in out
    order = [c.path.name for c in provider.calls]
    assert order[:2] == ["new1.txt", "new2.txt"]  # never-failed files first
    assert set(order[2:]) == bad
    assert all(state(cfg)[n] == ("failed", 2, True) for n in bad)
    assert "could not be used" not in status_of(path)


def test_a_file_that_always_times_out_is_not_stuck_for_good(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "slow.pdf", "a.txt")
    timeout = lambda: ProviderError("timed out", retryable=True, timed_out=True)  # noqa: E731
    use(monkeypatch, Scripted(on({"slow.pdf"}, timeout)))
    cfg = load_config(path)
    for _ in range(cfg.limits.max_attempts):
        run(path)
    assert state(cfg)["slow.pdf"] == ("failed", 3, True)
    assert state(cfg)["a.txt"] == ("organized", 0, False)


def test_an_invalid_answer_keeps_today_s_rule(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The provider answered, and its answer was unusable: no backoff, left alone after
    ``max_attempts`` until ``flib retry`` (the same request would get the same answer)."""
    files(downloads, "odd.txt")
    use(monkeypatch, Scripted(on({"odd.txt"}, lambda: ProviderError("the answer had no text"))))
    cfg = load_config(path)
    for _ in range(cfg.limits.max_attempts):
        run(path)
    assert state(cfg)["odd.txt"] == ("failed", 3, False)
    assert "gave up after 3 attempts; `flib retry` tries again" in status_of(path)


# --- backoff ----------------------------------------------------------------------------


def test_backoff_waits_one_three_then_seven_days(tmp_path: Path, downloads: Path) -> None:
    cfg = load_config(write_config(tmp_path, downloads))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    put(downloads, "bad.png", b"bad")
    with Store.open(cfg.database) as store:
        store.conn.execute(
            "INSERT INTO files (sha256, original_name, original_path, current_name, "
            "current_path, status, attempts, processed_at, tags) VALUES "
            "('h', 'bad.png', '/x', 'bad.png', '/x', 'failed', 1, '2026-11-29', '[]')"
        )
        [file_id] = [r[0] for r in store.conn.execute("SELECT id FROM files")]
        seen: list[int] = []
        for attempts in (1, 2, 3, 4, 5, 6):
            store.conn.execute("UPDATE files SET attempts = ?, retry_after = NULL", (attempts,))
            store.set_backoff(file_id, cfg.limits.max_attempts, now=now)
            after = store.conn.execute("SELECT retry_after FROM files").fetchone()[0]
            seen.append(-1 if after is None else (datetime.fromisoformat(after) - now).days)
        store.conn.execute("UPDATE files SET attempts = 1, retry_after = NULL")
        store.set_backoff(file_id, cfg.limits.max_attempts, pause=True, now=now)
        paused = store.conn.execute("SELECT retry_after FROM files").fetchone()[0]
    assert seen == [-1, -1, *BACKOFF_DAYS, -1]  # after the last wait: left alone
    assert (datetime.fromisoformat(paused) - now).days == 1


def test_a_due_file_is_tried_again(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad.png")
    provider = Scripted(on({"bad.png"}, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    for _ in range(cfg.limits.max_attempts):
        run(path)
    with Store.open(cfg.database) as store:
        past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat(timespec="seconds")
        store.conn.execute("UPDATE files SET retry_after = ?", (past,))
    use(monkeypatch, Scripted())
    assert "1 organized" in run(path)


def test_flib_retry_lets_a_file_in_backoff_go_now(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad.png")
    use(monkeypatch, Scripted(on({"bad.png"}, server_error)))
    cfg = load_config(path)
    for _ in range(cfg.limits.max_attempts):
        run(path)
    listed = runner.invoke(cli.app, ["retry", "--yes", "-c", str(path)])
    assert "bad.png  (failed 3 times: classification failed:" in listed.stdout
    assert state(cfg)["bad.png"] == ("failed", 0, False)
    use(monkeypatch, Scripted())
    assert "1 organized" in run(path)


# --- the outage record ----------------------------------------------------------------


def test_the_menu_bar_item_hears_of_a_stop_and_of_the_recovery(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str | None] = []
    monkeypatch.setattr(menubar_state, "note_problem", lambda _db, p: told.append(p))
    files(downloads, "a.txt", "b.txt", "c.txt", "d.txt")
    use(monkeypatch, Scripted(lambda _ctx, _n: server_error()))
    run(path)
    use(monkeypatch, Scripted())
    run(path)
    assert told == ["provider_unreachable", None]
    assert "provider_unreachable" in menubar_state.PROBLEMS


def test_the_status_page_shows_the_outage(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.ui import api

    files(downloads, "a.txt", "b.txt", "c.txt")
    use(monkeypatch, Scripted(lambda _ctx, _n: throttled()))
    run(path)
    cfg = load_config(path)
    assert api.status(cfg)["provider_outage"]["runs"] == 1
    use(monkeypatch, Scripted())
    run(path)
    assert api.status(cfg)["provider_outage"] is None


def test_a_probe_words_the_stop(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "a.txt", "b.txt", "c.txt")
    provider = Scripted(lambda _ctx, _n: server_error())
    provider.reachable = lambda: True  # type: ignore[attr-defined]
    use(monkeypatch, provider)
    out = run(path)
    assert "The AI provider (Anthropic) failed for 3 files in a row" in out
    assert all(v[1] == 1 for v in state(load_config(path)).values())  # it decides nothing


# --- the same rules through each real provider class ----------------------------------------


def _status(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("x", response=httpx2.Response(code, request=request), body=None)


GOOD = {
    "category": "Finance",
    "suggested_name": "x",
    "description": "d",
    "tags": [],
    "confidence": 0.99,
}


def test_a_bad_file_among_good_through_the_anthropic_provider(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.providers.anthropic import AnthropicProvider

    files(downloads, "bad.png", "a.txt", "b.txt")

    class Client(FakeClient):
        def _create(self, **kwargs: Any) -> Any:
            self.requests.append(kwargs)
            if "bad.png" in json.dumps(kwargs["messages"]):
                raise _status(anthropic.InternalServerError, 500)
            return reply(GOOD)

    client = Client()
    use(monkeypatch, AnthropicProvider(ProviderConfig(name="anthropic", model="x"), client))
    out = run(path)
    assert "2 organized" in out and "1 failed" in out
    assert len(client.requests) == TRIES + 2


@pytest.mark.parametrize("name", ["openai-compat", "ollama"])
def test_a_bad_file_among_good_through_an_http_provider(
    name: str, path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.providers.ollama import OllamaProvider
    from file_librarian.providers.openai_compat import OpenAICompatProvider

    files(downloads, "bad.png", "a.txt", "b.txt")
    made: list[str] = []

    def request(_method: str, _path: str, body: Any = None, **_kw: Any) -> dict[str, Any]:
        made.append(_path)
        if "bad.png" in json.dumps(body):
            raise urllib.error.HTTPError("http://h", 502, "bad gateway", {}, None)  # type: ignore[arg-type]
        text = json.dumps(GOOD)
        if name == "ollama":
            return {"message": {"content": text}, "done": True}
        return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}

    provider: OpenAICompatProvider
    if name == "ollama":
        local = OllamaProvider(ProviderConfig(name="ollama", model="m"))
        monkeypatch.setattr(local._chat_client, "request", request)
        provider = local
    else:
        provider = OpenAICompatProvider(
            ProviderConfig(name="openai-compat", model="m", base_url="https://ai.example/v1")
        )
        monkeypatch.setattr(provider._http, "request", request)
    use(monkeypatch, provider)
    out = run(path)
    assert "2 organized" in out and "1 failed" in out
    assert len(made) == TRIES + 2


def test_a_probe_that_gets_no_answer_says_so(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "a.txt", "b.txt", "c.txt")
    provider = Scripted(lambda _ctx, _n: server_error())
    provider.reachable = lambda: False  # type: ignore[attr-defined]
    use(monkeypatch, provider)
    assert "failed for 3 files in a row and no longer answers" in run(path)


def test_waits_are_spread_by_a_few_hours(tmp_path: Path, downloads: Path) -> None:
    from file_librarian.db.store import BACKOFF_JITTER_SECONDS

    cfg = load_config(write_config(tmp_path, downloads))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    with Store.open(cfg.database) as store:
        for i in range(20):
            store.conn.execute(
                "INSERT INTO files (sha256, original_name, original_path, current_name, "
                "current_path, status, attempts, processed_at, tags) VALUES "
                "(?, 'b', '/x', 'b', ?, 'failed', 3, '2026-11-29', '[]')",
                (f"h{i}", f"/x{i}"),
            )
        ids = [r[0] for r in store.conn.execute("SELECT id FROM files")]
        for file_id in ids:
            store.set_backoff(file_id, cfg.limits.max_attempts, now=now)
        times = [
            datetime.fromisoformat(r[0])
            for r in store.conn.execute("SELECT retry_after FROM files")
        ]
    day = now + timedelta(days=1)
    assert all(day <= when < day + timedelta(seconds=BACKOFF_JITTER_SECONDS) for when in times)
    assert len(set(times)) > 1  # not all at once


def test_after_the_last_wait_a_file_is_left_alone_until_flib_retry(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(downloads, "bad.png")
    provider = Scripted(on({"bad.png"}, server_error))
    use(monkeypatch, provider)
    cfg = load_config(path)
    for _ in range(cfg.limits.max_attempts):
        run(path)
    for _ in BACKOFF_DAYS:  # each wait over, failing again
        with Store.open(cfg.database) as store:
            past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat(timespec="seconds")
            store.conn.execute("UPDATE files SET retry_after = ?", (past,))
        run(path)
    assert state(cfg)["bad.png"] == ("failed", 3 + len(BACKOFF_DAYS), False)
    made = provider.made
    run(path)
    assert provider.made == made  # left alone
    assert "gave up after 6 attempts; `flib retry` tries again" in status_of(path)


# --- with #173: the cost cap before each retry, and a 400 about the answer cap ---------------


def test_retries_that_reach_the_cost_cap_count_the_file_and_leave_the_rest(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file sent and billed fails with an attempt counted: never
    deferred to be billed first again on every run; the one never sent waits for free."""
    path = write_config(
        tmp_path, downloads, provider=ANTHROPIC, extra="limits: {max_cost_usd_per_run: 1.0}\n"
    )
    files(downloads, "a.txt", "b.txt")

    class Costly(Scripted):
        def cost_usd(self, usage: Usage) -> float:
            return 0.6  # every call, failed ones too

    provider = Costly(lambda _ctx, _n: server_error())
    use(monkeypatch, provider)
    out = run(path)
    assert provider.made == 2  # the cap stopped the retries
    assert state(load_config(path)) == {"a.txt": ("failed", 1, False)}
    assert "1 more file waits for the next run" in out


def test_a_400_about_the_answer_cap_is_never_the_file_s_failure(
    path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from file_librarian.providers.openai_compat import OpenAICompatProvider

    files(downloads, "a.txt", "b.txt")
    bodies: list[dict[str, Any]] = []

    def request(_method: str, _path: str, body: Any = None, **_kw: Any) -> dict[str, Any]:
        bodies.append(dict(body))
        if "max_tokens" in body:
            said = json.dumps({"error": {"message": "max_tokens is too large: context length"}})
            raise urllib.error.HTTPError("http://h", 400, "bad", {}, io.BytesIO(said.encode()))  # type: ignore[arg-type]
        text = json.dumps(GOOD)
        return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}

    provider = OpenAICompatProvider(
        ProviderConfig(name="openai-compat", model="m", base_url="https://ai.example/v1")
    )
    monkeypatch.setattr(provider._http, "request", request)
    use(monkeypatch, provider)
    assert "2 organized" in run(path)
    assert all(s == ("organized", 0, False) for s in state(load_config(path)).values())
    assert "max_tokens" in bodies[0] and all("max_tokens" not in b for b in bodies[1:])
