"""What someone new to flib meets on the first runs: no key, a provider in trouble, an undo, a
simulation that sends files, a library that moved or is on a disk that is not there.

Every provider here is a fake: none of these tests reaches a network."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import cli, keychain, onboarding, pipeline
from file_librarian.config import load_config
from file_librarian.db.store import Store
from file_librarian.models import Classification, FileContext, FileStatus, Rules
from file_librarian.providers.base import FatalProviderError, ProviderError, Usage
from file_librarian.providers.fake import FakeProvider
from tests._helpers import OLD, answer, case_insensitive, put, rows, write_config

runner = CliRunner()
ANTHROPIC = "{name: anthropic, model: claude-haiku-5-5}"


def flib(*args: str, input: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=input)


class Remote(FakeProvider):
    """A provider with an API behind it (``local`` false), priced like a small model;
    ``fail`` decides, per call, an error to raise instead of answering."""

    name = "anthropic"
    local = False

    def __init__(self, fail: Callable[[FileContext], Exception | None] | None = None) -> None:
        super().__init__(default=answer("Finance", confidence=0.99))
        self.fail = fail

    def cost_usd(self, usage: Usage) -> float:
        return (usage.input_tokens * 1.0 + usage.output_tokens * 5.0) / 1_000_000

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        error = self.fail(context) if self.fail is not None else None
        if error is not None:
            self.calls.append(context)
            raise error
        self.last_usage = Usage(1000, 100)
        return super().classify(context, rules)


def use(monkeypatch: pytest.MonkeyPatch, provider: FakeProvider) -> None:
    monkeypatch.setattr(cli, "get_provider", lambda _config: provider)


@pytest.fixture
def anthropic_cfg(tmp_path: Path, downloads: Path) -> Path:
    return write_config(tmp_path, downloads, provider=ANTHROPIC)


@pytest.fixture(autouse=True)
def _quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    from file_librarian import classifier

    # No spacing between calls and no backoff: the waits are the classifier's own.
    defaults = classifier.classify_all.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)


# --- 1. no key -------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["simulate", "run"])
def test_no_key_is_a_guided_stop_not_a_crash(
    command: str, anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_PROFILE", raising=False)
    put(downloads, "invoice.txt", b"an invoice")
    result = flib(command, "-c", str(anthropic_cfg))
    assert result.exit_code == 1
    said = result.stderr
    assert "This is a bug" not in said and "TypeError" not in said
    assert "No Anthropic API key yet" in said
    assert "flib key set" in said
    assert "https://platform.claude.com/settings/keys" in said
    assert "flib init --local" in said
    assert (downloads / "invoice.txt").exists()
    assert not load_config(anthropic_cfg).database.exists()  # nothing was even read


def test_no_key_in_portuguese(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = write_config(tmp_path, downloads, provider=ANTHROPIC, extra="language: pt-BR\n")
    result = flib("simulate", "-c", str(path))
    assert result.exit_code == 1
    assert "Ainda não há chave de API da Anthropic" in result.stderr
    assert "Ou fique no local:  flib init --local" in result.stderr


def test_a_key_in_the_keychain_is_enough(anthropic_cfg: Path, downloads: Path) -> None:
    keychain.write("sk-ant-" + "k" * 30)
    from file_librarian.providers import get_provider

    assert get_provider(load_config(anthropic_cfg).provider).name == "anthropic"


def test_init_without_a_key_does_not_end_by_suggesting_simulate(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("file_librarian.providers.claude_code.find_claude", lambda *a, **k: None)
    monkeypatch.setattr(onboarding, "probe_ollama", lambda *a, **k: [])
    path = tmp_path / "config.yaml"
    result = flib("init", "--yes", "-c", str(path))
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    assert "Next:\n  flib simulate" not in out
    first = out.index("First, flib needs an Anthropic API key")
    assert out.index("flib key set", first) < out.index("Then:\n  flib simulate", first)


def test_init_with_a_provider_that_is_not_ready_says_to_fix_it_first(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.providers import claude_code

    monkeypatch.setattr(claude_code, "find_claude", lambda *a, **k: None)
    monkeypatch.setattr(onboarding, "probe_ollama", lambda *a, **k: [])
    path = tmp_path / "config.yaml"
    result = flib("init", "-c", str(path), input="\n\n\n\nclaude-code\nn\nn\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "First, flib's AI provider must be ready" in result.stdout
    assert "Then:\n  flib simulate" in result.stdout


# --- 2. a provider in trouble ----------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (FatalProviderError("Anthropic rejected the API key"), "Anthropic rejected the API key"),
        (FatalProviderError("no credit"), "no credit"),
    ],
)
def test_a_fatal_error_stops_at_the_first_file_and_counts_no_attempt(
    error: Exception, said: str, anthropic_cfg: Path, downloads: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    for name in ("a.txt", "b.txt", "c.txt"):
        put(downloads, name, name.encode())
    provider = Remote(lambda _ctx: error)
    use(monkeypatch, provider)
    result = flib("run", "-c", str(anthropic_cfg))
    assert result.exit_code == 1
    assert said in result.stderr
    assert "the 3 items of this run stay where they are, with no attempt counted" in (result.stderr)
    assert len(provider.calls) == 1
    assert rows(load_config(anthropic_cfg), "SELECT * FROM files") == []


# --- 3. undo, failures, and flib retry ---------------------------------------------------


def test_undo_says_files_are_left_alone_and_retry_takes_them_again(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"lecture notes")
    assert flib("run", "-c", str(path)).exit_code == 0
    undone = flib("undo", "-c", str(path))
    assert "That file is back where it was, and later runs leave it alone." in undone.stdout
    assert "`flib retry`" in undone.stdout
    again = flib("simulate", "-c", str(path))
    assert "1 item already processed earlier was left alone" in again.stdout
    listed = flib("retry", "--simulate", "-c", str(path))
    assert "notes.txt  (put back by `flib undo` or by hand)" in listed.stdout
    assert "Simulation: nothing changed." in listed.stdout
    assert "already processed" in flib("simulate", "-c", str(path)).stdout
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)  # a script: no keyboard
    refused = flib("retry", "-c", str(path))  # and no --yes
    assert refused.exit_code == 1 and "`flib retry` asks before" in refused.stderr
    assert "Add --yes to go ahead without asking." in refused.stderr
    done = flib("retry", "--yes", "-c", str(path))
    assert done.exit_code == 0 and "Done: the next run takes it" in done.stdout
    assert (downloads / "notes.txt").exists()  # nothing moved yet
    plan = flib("simulate", "-c", str(path))
    assert "  move    notes.txt  ->  " in plan.stdout
    run = flib("run", "-c", str(path))
    assert "1 organized" in run.stdout and not (downloads / "notes.txt").exists()
    cfg = load_config(path)
    assert rows(cfg, "SELECT retry_requested_at FROM files")[0][0] is None
    assert "Undo: 1 restored" in flib("undo", "-c", str(path)).stdout
    assert flib("retry", "--simulate", "-c", str(path)).stdout.count("notes.txt") == 1


def test_retry_asks_at_a_terminal_and_no_changes_nothing(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"lecture notes")
    flib("run", "-c", str(path))
    flib("undo", "-c", str(path))
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    said = flib("retry", "-c", str(path), input="n\n")
    assert "Let the next run take this file again? [y/N]" in said.stdout
    assert "Nothing changed." in said.stdout
    assert "already processed" in flib("simulate", "-c", str(path)).stdout
    flib("retry", "-c", str(path), input="y\n")
    assert "  move    notes.txt" in flib("simulate", "-c", str(path)).stdout


def test_retry_gives_a_file_that_failed_for_good_its_attempts_back(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    cfg = load_config(path)
    put(downloads, "odd.txt", b"odd")
    broken = Remote(lambda _ctx: ProviderError("the answer had no text"))
    use(monkeypatch, broken)
    for _ in range(cfg.limits.max_attempts):
        assert "failed  odd.txt" in flib("run", "-c", str(path)).stdout
    assert "already processed" in flib("simulate", "-c", str(path)).stdout
    status = flib("status", "-c", str(path))
    assert "`flib retry` tries again" in status.stdout
    listed = flib("retry", "--yes", "-c", str(path))
    assert "odd.txt  (failed 3 times: classification failed: the answer had no text)" in (
        listed.stdout
    )
    assert rows(cfg, "SELECT attempts FROM files")[0][0] == 0
    use(monkeypatch, Remote())
    assert "1 organized" in flib("run", "-c", str(path)).stdout


def test_retry_names_a_path_it_does_not_leave_alone(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads)
    other = put(downloads, "new.txt", b"new")
    result = flib("retry", "--simulate", str(other), "-c", str(path))
    assert f"{other} is not a file flib leaves alone" in result.stderr
    assert "Nothing to retry" in result.stdout


def test_a_duplicate_undo_put_back_is_taken_again_after_retry(
    tmp_path: Path, downloads: Path
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "bill.pdf", b"same")
    flib("run", "-c", str(path))
    put(downloads, "bill (1).pdf", b"same")
    assert "1 duplicate set aside" in flib("run", "-c", str(path)).stdout
    flib("undo", "-c", str(path))
    assert "already processed" in flib("simulate", "-c", str(path)).stdout
    flib("retry", "--yes", "-c", str(path))
    assert "  dup     bill (1).pdf  ->  " in flib("simulate", "-c", str(path)).stdout


# --- 4. what flib simulate sends ---------------------------------------------------------


def test_simulate_says_what_it_sends_and_asks_first(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(downloads, "invoice.txt", b"an invoice")
    put(downloads, "notes.txt", b"notes")
    provider = Remote()
    use(monkeypatch, provider)
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    declined = flib("simulate", "-c", str(anthropic_cfg), input="\n")  # the default: no
    out = declined.stdout
    assert "2 new items: 0 answered by the cache, 2 to send to anthropic" in out
    assert "(about US$ 0.0" in out and ", at most US$ 0." in out
    assert "to Anthropic (api.anthropic.com): its name, size and download date" in out
    assert "up to 4,000 characters of its text" in out
    assert "Send 2 files to anthropic? [y/N]" in out
    assert "Nothing sent, nothing changed." in out
    assert provider.calls == []
    accepted = flib("simulate", "-c", str(anthropic_cfg), input="y\n")
    assert len(provider.calls) == 2
    assert (
        "Nothing was moved. 2 files were sent to Anthropic (api.anthropic.com) for this plan "
        "(estimated US$ 0.0030)"
    ) in accepted.stdout
    cached = flib("simulate", "-c", str(anthropic_cfg))  # all from the cache: no question
    assert "2 answered by the cache, 0 to send" in cached.stdout
    assert "Send " not in cached.stdout
    assert "Nothing was moved, and nothing was sent." in cached.stdout


def test_simulate_without_a_keyboard_refuses_and_yes_sends(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(downloads, "invoice.txt", b"an invoice")
    provider = Remote()
    use(monkeypatch, provider)
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)  # a script: no keyboard
    result = flib("simulate", "-c", str(anthropic_cfg))
    assert result.exit_code == 1 and provider.calls == []
    assert "Send " not in result.stdout
    assert "`flib simulate` asks before it sends files" in result.stderr
    assert "Add --yes to go ahead without asking." in result.stderr
    result = flib("simulate", "--yes", "-c", str(anthropic_cfg))
    assert result.exit_code == 0 and "Send " not in result.stdout and len(provider.calls) == 1


def test_simulate_into_a_pipe_still_asks_at_the_keyboard(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``flib simulate | less``: the output is a pipe, the keyboard is still there. The
    question and what it is about go to stderr, where the person sees them; the pipe
    gets the plan."""
    put(downloads, "invoice.txt", b"an invoice")
    provider = Remote()
    use(monkeypatch, provider)
    monkeypatch.setattr(cli, "_asking_err", lambda: True)
    declined = flib("simulate", "-c", str(anthropic_cfg), input="\n")
    assert declined.exit_code == 0 and provider.calls == []
    assert "Send 1 file to anthropic? [y/N]" in declined.stderr
    assert "To plan them, a simulation sends" in declined.stderr
    assert "Send " not in declined.stdout and "To plan them" not in declined.stdout
    accepted = flib("simulate", "-c", str(anthropic_cfg), input="y\n")
    assert len(provider.calls) == 1
    assert "  move    invoice.txt  ->  " in accepted.stdout


def test_the_keyboard_is_standard_input(monkeypatch: pytest.MonkeyPatch) -> None:
    class End:
        def __init__(self, tty: bool) -> None:
            self.tty = tty

        def isatty(self) -> bool:
            return self.tty

    from tests.conftest import REAL_KEYBOARD

    at_terminal, asking_err = REAL_KEYBOARD  # the real rule, not the test-wide keyboard
    for stdin, stdout, asks in ((True, False, True), (True, True, True), (False, True, False)):
        with monkeypatch.context() as m:
            m.setattr("sys.stdin", End(stdin))
            m.setattr("sys.stdout", End(stdout))
            assert at_terminal() is asks
            assert asking_err() is (not stdout)


def test_simulate_gives_way_to_a_run_going_on(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A simulation while a run holds the lock would send (and pay for) the same files."""
    from file_librarian.lock import instance_lock

    put(downloads, "invoice.txt", b"an invoice")
    provider = Remote()
    use(monkeypatch, provider)
    cfg = load_config(anthropic_cfg)
    cfg.database.parent.mkdir(parents=True, exist_ok=True)
    with instance_lock(cfg.database):
        result = flib("simulate", "--yes", "-c", str(anthropic_cfg))
    assert result.exit_code == 1 and provider.calls == []
    assert "another flib process" in result.stderr and "is running" in result.stderr
    assert len(provider.calls) == 0
    assert flib("simulate", "--yes", "-c", str(anthropic_cfg)).exit_code == 0
    assert len(provider.calls) == 1


def test_simulate_in_portuguese_says_what_it_sends(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads, provider=ANTHROPIC, extra="language: pt-BR\n")
    put(downloads, "fatura.txt", b"uma fatura")
    use(monkeypatch, Remote())
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    out = flib("simulate", "-c", str(path), input="s\n").stdout
    assert "1 item novo" in out
    assert "Enviar 1 arquivo para anthropic? [s/N]" in out
    assert "envia cada um para a Anthropic (api.anthropic.com)" in out
    assert "até 4.000 caracteres do texto" in out
    assert "Nada foi movido. 1 arquivo foi enviado para a Anthropic" in out


def test_a_local_provider_says_nothing_left_the_mac(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"notes")
    out = flib("simulate", "-c", str(path)).stdout
    assert "Send " not in out and "to classify" not in out
    assert out.splitlines()[-1] == "Nothing was moved, and nothing left this Mac."


def test_claude_code_and_a_remote_server_are_named(tmp_path: Path, downloads: Path) -> None:
    claude = load_config(write_config(tmp_path, downloads, "{name: claude-code, model: x}"))
    assert cli._destination(claude) == "Anthropic, through Claude Code"
    server = load_config(
        write_config(
            tmp_path,
            downloads,
            "{name: openai-compat, model: x, base_url: 'https://ai.example/v1'}",
        )
    )
    assert cli._destination(server) == "the server at ai.example"
    assert cli._provider_label(server) == "the server at ai.example"


# --- 5. progress ----------------------------------------------------------------------


def test_progress_on_a_terminal_only(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(downloads, "a.txt", b"a", mtime=1_700_000_000)
    put(downloads, "b.txt", b"b", mtime=1_700_000_100)
    use(monkeypatch, Remote())
    quiet = flib("run", "-c", str(anthropic_cfg))
    assert "Classifying" not in quiet.stderr
    put(downloads, "c.txt", b"c", mtime=1_700_000_200)
    put(downloads, "d.txt", b"d", mtime=1_700_000_300)
    monkeypatch.setattr(cli, "_progress", lambda: cli._Progress())
    shown = flib("run", "-c", str(anthropic_cfg))
    assert "\r\x1b[KClassifying 1 of 2: c.txt" in shown.stderr
    assert "Classifying 2 of 2: d.txt" in shown.stderr
    assert shown.stderr.endswith("\r\x1b[K")  # cleared before the report


def test_the_init_trial_shows_progress(tmp_path: Path, downloads: Path) -> None:
    put(downloads, "a.txt", b"a")
    put(downloads, "b.txt", b"b")
    cfg = load_config(write_config(tmp_path, downloads))
    seen: list[tuple[int, int, str]] = []
    onboarding.run_trial(
        cfg,
        FakeProvider(echo=True),
        onboarding.pick_sample(cfg, 5),
        progress=lambda done, total, ctx: seen.append((done, total, ctx.path.name)),
    )
    assert [(d, t) for d, t, _ in seen] == [(0, 2), (1, 2)]


# --- 6. the library on a disk that is not there --------------------------------------------


def test_a_library_that_cannot_be_made_stops_before_anything(
    tmp_path: Path, downloads: Path
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    gone = locked / "Backup"
    path = write_config(tmp_path, downloads, extra=f"output_root: {gone / 'Organized'}\n")
    put(downloads, "notes.txt", b"notes")
    locked.chmod(0o500)
    try:
        for command in ("run", "simulate"):
            result = flib(command, "-c", str(path))
            assert result.exit_code == 1
            assert f"The library folder {gone / 'Organized'} cannot be made: flib cannot " in (
                result.stderr
            )
            assert "no attempt was counted" in result.stderr
    finally:
        locked.chmod(0o700)
    assert rows(load_config(path), "SELECT * FROM files") == []


def test_a_library_whose_folders_do_not_exist_yet_is_made(tmp_path: Path, downloads: Path) -> None:
    archive = tmp_path / "Archive" / "Files"
    path = write_config(tmp_path, downloads, extra=f"output_root: {archive}\n")
    put(downloads, "notes.txt", b"notes")
    assert "would move" in flib("simulate", "-c", str(path)).stdout
    assert not archive.parent.exists()  # a simulation creates nothing
    result = flib("run", "-c", str(path))
    assert result.exit_code == 0 and "1 organized" in result.stdout
    assert [p.name.endswith("notes.txt") for p in archive.rglob("*.txt")] == [True]


def test_a_library_under_volumes_asks_about_the_disk(tmp_path: Path, downloads: Path) -> None:
    cfg = load_config(write_config(tmp_path, downloads))
    moved = cfg.model_copy(update={"output_root": Path("/Volumes/flib-test-absent/Organized")})
    problem = pipeline.library_problem(moved)
    assert problem is not None and "is the disk connected?" in problem
    with pytest.raises(pipeline.LibraryUnavailableError):
        pipeline.run(moved, FakeProvider(echo=True), simulate=True)


def test_a_library_that_is_a_file_is_refused(tmp_path: Path, downloads: Path) -> None:
    cfg = load_config(write_config(tmp_path, downloads))
    cfg.output_root.write_text("not a folder")
    problem = pipeline.library_problem(cfg)
    assert problem is not None and "is not a folder" in problem


# --- 7. the library moved: the old one is not an item -----------------------------------------


def test_an_earlier_library_in_an_input_is_left_alone(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"notes")
    flib("run", "-c", str(path))
    old = downloads / "Organized"
    assert old.is_dir()
    moved = write_config(
        tmp_path, downloads, extra=f"output_root: {tmp_path / 'Library' / 'Organized'}\n"
    )
    (tmp_path / "Library").mkdir()
    result = flib("simulate", "-c", str(moved))
    assert "  skip    Organized  (an earlier library folder: it holds files flib filed)" in (
        result.stdout
    )
    assert f"note: {old} was flib's library before output_root changed" in result.stdout
    assert "run `flib reconcile`" in result.stdout
    run = flib("run", "-c", str(moved))
    assert run.exit_code == 0 and old.is_dir()
    assert [p.name.endswith("notes.txt") for p in old.rglob("*.txt")] == [True]


def test_an_empty_earlier_library_flib_made_is_left_alone_too(
    tmp_path: Path, downloads: Path
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"notes")
    flib("run", "-c", str(path))
    flib("undo", "-c", str(path))  # the library is empty now, but flib made it
    moved = write_config(tmp_path, downloads, extra=f"output_root: {tmp_path / 'Organized'}\n")
    assert "an earlier library folder" in flib("simulate", "-c", str(moved)).stdout


def test_a_folder_of_your_own_is_still_an_item(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "project/readme.txt", b"readme")
    os.utime(downloads / "project", (OLD, OLD))
    result = flib("simulate", "-c", str(path))
    assert "  move    project  ->  " in result.stdout


# --- 8. a categories list of your own ----------------------------------------------------------


def test_check_config_says_a_categories_list_replaces_the_defaults(
    tmp_path: Path, downloads: Path
) -> None:
    path = write_config(tmp_path, downloads, extra="categories:\n  - name: Recipes\n")
    out = flib("check-config", "-c", str(path)).stdout
    assert "  categories: Recipes" in out
    assert (
        "a `categories:` list replaces flib's default categories entirely, and 5 of them are "
        "not in yours: Finance, Contracts, Installers, Images, Other"
    ) in out
    full = write_config(
        tmp_path, downloads,
        extra="categories: [{name: Finance}, {name: Contracts}, {name: Installers}, "
        "{name: Images}, {name: Other}, {name: Recipes}]\n",
    )  # fmt: skip
    assert "replaces" not in flib("check-config", "-c", str(full)).stdout
    plain = write_config(tmp_path, downloads)
    assert "replaces" not in flib("check-config", "-c", str(plain)).stdout


def test_the_index_never_lists_a_retry_for_a_row_a_run_wrote(
    tmp_path: Path, downloads: Path
) -> None:
    cfg = load_config(write_config(tmp_path, downloads))
    put(downloads, "notes.txt", b"notes")
    pipeline.run(cfg, FakeProvider(echo=True), simulate=False)
    with Store.open(cfg.database) as store:
        [row] = store.all_files()
        assert row.status is FileStatus.ORGANIZED and row.retry_requested_at is None
        assert store.left_alone(cfg.limits.max_attempts) == []


# --- flib retry marks only what it was given (review M1, L1) ---------------------------------


def _two_copies_put_back(tmp_path: Path, downloads: Path) -> Path:
    path = write_config(tmp_path, downloads)
    put(downloads, "bill.pdf", b"same")
    flib("run", "-c", str(path))
    put(downloads, "bill (1).pdf", b"same")
    flib("run", "-c", str(path))
    flib("undo", "-c", str(path))  # the copy back
    flib("undo", "--run", "1", "-c", str(path))  # and the original
    assert (downloads / "bill.pdf").exists() and (downloads / "bill (1).pdf").exists()
    return path


def test_retry_of_the_original_does_not_take_its_copy(tmp_path: Path, downloads: Path) -> None:
    path = _two_copies_put_back(tmp_path, downloads)
    flib("retry", "--yes", str(downloads / "bill.pdf"), "-c", str(path))
    plan = flib("simulate", "-c", str(path)).stdout
    assert "  move    bill.pdf  ->  " in plan
    assert "bill (1).pdf" not in plan.replace("already processed", "")


def test_retry_of_a_copy_alone_is_refused_while_its_original_is_left_alone_too(
    tmp_path: Path, downloads: Path
) -> None:
    path = _two_copies_put_back(tmp_path, downloads)
    result = flib("retry", "--yes", str(downloads / "bill (1).pdf"), "-c", str(path))
    assert "bill (1).pdf is a copy of bill.pdf, which flib leaves alone too" in result.stderr
    assert "Done" not in result.stdout and "Nothing to retry" in result.stdout


def test_retry_of_both_files_the_original_then_sets_the_copy_aside(
    tmp_path: Path, downloads: Path
) -> None:
    path = _two_copies_put_back(tmp_path, downloads)
    both = flib("retry", "--yes", "-c", str(path))
    assert "a copy of bill.pdf: once that is filed, the run after sets it aside" in both.stdout
    assert "Done: the next run takes them" in both.stdout
    assert "1 organized" in flib("run", "-c", str(path)).stdout
    assert "1 duplicate set aside" in flib("run", "-c", str(path)).stdout


def test_retry_never_marks_a_row_that_changed_while_it_asked(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"notes")
    flib("run", "-c", str(path))
    flib("undo", "-c", str(path))
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)

    def meanwhile(_question: str, *, default: bool, **_said: object) -> bool:
        flib("run", "-c", str(path))  # nothing to take: the row stays skipped
        with Store.open(load_config(path).database) as store:
            store.conn.execute("UPDATE files SET status = 'organized'")
        return True

    monkeypatch.setattr(cli, "_confirm", meanwhile)
    result = flib("retry", "-c", str(path))
    assert "1 file changed while you were asked" in result.stderr
    assert "Nothing changed." in result.stdout
    assert rows(load_config(path), "SELECT retry_requested_at FROM files")[0][0] is None


# --- what simulate says (review M3, M4) ---------------------------------------------------


def test_an_ollama_cloud_model_is_not_local(tmp_path: Path, downloads: Path) -> None:
    from file_librarian.providers.ollama import OllamaProvider

    cloud = load_config(write_config(tmp_path, downloads, "{name: ollama, model: 'glm-4.6:cloud'}"))
    assert OllamaProvider(cloud.provider).local is False
    assert cli._destination(cloud) == "Ollama (ollama.com)"
    here = load_config(write_config(tmp_path, downloads, "{name: ollama, model: llama3.2}"))
    assert OllamaProvider(here.provider).local is True


def test_the_cost_bound_covers_long_answers_retries_and_any_script(
    tmp_path: Path, downloads: Path
) -> None:
    from file_librarian import classifier
    from file_librarian.models import CategoryRule

    cfg = load_config(write_config(tmp_path, downloads, provider=ANTHROPIC))
    rules = Rules(categories=(CategoryRule("Finance"),), language="en")
    ctx = FileContext(
        path=downloads / "a.txt", sha256="0" * 64, size_bytes=1, extension=".txt",
        text="漢字" * 2000,
    )  # fmt: skip
    typical = classifier.estimated_usage(ctx, rules, cfg, False)
    most = classifier.bound_usage(ctx, rules, cfg, False)
    calls = cfg.provider.max_retries + 1
    assert most.output_tokens == 4096 * calls
    assert most.input_tokens >= len(ctx.text or "") * 3 * calls  # three bytes a character
    assert most.input_tokens > typical.input_tokens * calls


def test_earlier_libraries_reads_the_disk_only_for_its_few_folders(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian import scanner

    cfg = load_config(write_config(tmp_path, downloads))
    filed = [cfg.output_root / "Finance" / f"bill-{i}.pdf" for i in range(500)]
    filed.append(downloads / "Old" / "Finance" / "x.pdf")
    seen: list[Path] = []
    from file_librarian.config import canonical as real

    def counting(path: Path) -> Path:
        seen.append(path)
        return real(path)

    monkeypatch.setattr("file_librarian.scanner.canonical", counting)
    found = scanner.earlier_libraries(cfg, filed, [cfg.output_root])
    assert found == {real(downloads) / "old"}
    assert len(seen) <= 4  # the library and the input, never the index's 501 paths


# --- with #172: undo's refusals, and inputs spelled through a link --------------------


def test_an_undo_that_refuses_never_says_the_file_is_back(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads, extra=f"output_root: {tmp_path / 'Lib'}\n")
    put(downloads, "a.pdf", b"mine")
    flib("run", "-c", str(path))
    downloads.rename(downloads.with_name("Downloads-old"))
    downloads.mkdir()  # same path, another folder: undo refuses
    result = flib("undo", "-c", str(path))
    assert "replaced since the move" in result.stdout
    assert "back where" not in result.stdout and "flib retry" not in result.stdout
    assert "Nothing to retry" in flib("retry", "--simulate", "-c", str(path)).stdout


def test_an_earlier_library_is_found_through_another_spelling_of_the_input(
    tmp_path: Path, downloads: Path
) -> None:
    """The index keeps paths as the run saw them; the configuration may name the input
    another way (case, a firmlink). The old library is found either way."""
    path = write_config(tmp_path, downloads)
    put(downloads, "notes.txt", b"notes")
    flib("run", "-c", str(path))
    other = str(downloads).swapcase() if case_insensitive(downloads) else str(downloads)
    moved = tmp_path / "moved.yaml"
    moved.write_text(
        f"inputs: [{json.dumps(other)}]\nprovider: {{name: fake, model: x}}\n"
        f"output_root: {tmp_path / 'Library' / 'Organized'}\n",
        encoding="utf-8",
    )
    (tmp_path / "Library").mkdir()
    assert "an earlier library folder" in flib("simulate", "-c", str(moved)).stdout
