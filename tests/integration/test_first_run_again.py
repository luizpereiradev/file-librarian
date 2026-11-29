"""Someone's first minutes with flib: asking before anything is sent, demo mode, what
an install is told, and the run's output.

Everything runs with the offline fakes: nothing leaves the Mac, and no real Keychain,
launchd, network or Ollama is reached (``tests/conftest.py``).
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from file_librarian import cli, menubar_state, scheduler, setup_hints
from file_librarian.config import ConfigError, load_config
from file_librarian.lock import instance_lock
from file_librarian.models import CategoryRule, Rules
from file_librarian.providers.base import ProviderError
from file_librarian.providers.fake import FakeProvider, demo_category
from file_librarian.runlog import write_log
from file_librarian.ui import markup
from tests._helpers import FakeClaude, context_for, put, rows, write_config
from tests.integration.test_first_run import ANTHROPIC, Remote, use

runner = CliRunner()
MENU_NO = "n\n"


def flib(*args: str, input: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=input)


@pytest.fixture(autouse=True)
def _english_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")


@pytest.fixture(autouse=True)
def _quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    from file_librarian import classifier

    defaults = classifier.classify_all.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "sleep", lambda _s: None)


@pytest.fixture
def anthropic_cfg(tmp_path: Path, downloads: Path) -> Path:
    return write_config(tmp_path, downloads, provider=ANTHROPIC)


# --- 2. reprocess follows the same rule as simulate, the trial and retry ------------------


def test_reprocess_without_a_keyboard_refuses_and_names_yes(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    put(downloads, "a.txt", b"a")
    assert flib("run", "-c", str(path)).exit_code == 0
    # A category renamed in the configuration: reprocess asks before it moves anything.
    path.write_text(
        path.read_text(encoding="utf-8")
        + "categories: [{name: Finance}, {name: Contracts}, {name: Misc}]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)
    refused = flib("reprocess", "--rename-category", "Other", "Misc", "-c", str(path))
    assert refused.exit_code == 1, refused.stdout
    assert "`flib reprocess` asks before it sends files or changes anything" in refused.stderr
    assert "Add --yes to go ahead without asking." in refused.stderr
    assert (load_config(path).output_root / "Other").is_dir()  # nothing moved
    done = flib("reprocess", "--rename-category", "Other", "Misc", "--yes", "-c", str(path))
    assert done.exit_code == 0, done.stdout + done.stderr


def test_the_rule_is_in_the_help_of_every_command_that_asks() -> None:
    # The help text itself (what `--help` and docs/cli.md show), not Rich's rendering of
    # it, which colours and wraps it differently from one terminal to the next.
    for command in (cli.simulate, cli.reprocess, cli.retry):
        said = " ".join((command.__doc__ or "").split())
        assert "not a terminal" in said and "--yes" in said, command.__name__


# --- 3. demo mode, from flib init --------------------------------------------------------


@pytest.mark.demo
def test_init_offers_a_demo_that_needs_no_account(
    downloads: Path, tmp_path: Path, fake_claude: FakeClaude
) -> None:
    fake_claude.log_out()
    put(downloads, "lecture-notes.pdf", b"notes about thermodynamics")
    path = tmp_path / "config.yaml"
    # language, folder, output, review: Enter; provider: demo. Then nothing else is asked.
    result = flib("init", "-c", str(path), input="\n\n\n\ndemo\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    out = result.stdout
    assert "demo           just try it: no AI and no account, sample results" in out
    cfg = load_config(path)
    assert (cfg.provider.name, cfg.provider.model) == ("fake", "offline")
    assert "Demo mode: no AI looks at your files, and nothing is sent anywhere." in out
    assert "Every file is planned into Other, named by the date and its own name" in out
    # How to leave it, in the order a person needs it.
    said = " ".join(out.split())
    order = ["`flib run` (files really move", "`flib undo` (they come back", "set up a real AI",
             "`flib retry` so the next run classifies them", "unless `flib reprocess`"]  # fmt: skip
    assert [said.index(step) for step in order] == sorted(said.index(step) for step in order)
    assert "`flib init` again, or the Settings page of `flib ui`" in out
    # The trial runs on this Mac, without a question, and says nothing left it.
    assert "Send " not in out and "Trial on 1 copy" in out
    assert "Nothing left this Mac" in out
    # Neither a daily run nor the menu bar item: they would file every download into Other.
    assert "every day at" not in out and "menu bar (what needs you" not in out
    assert "No daily run or menu bar item in demo mode" in out
    assert not scheduler.plist_path().exists()
    assert "Next, in demo mode:" in out
    assert "# fake: demo mode, no AI and nothing sent" in path.read_text(encoding="utf-8")


@pytest.mark.demo
def test_init_demo_in_portuguese(downloads: Path, tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    result = flib("init", "-c", str(path), "--sample", "0", input="pt-BR\n\n\n\ndemo\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "só experimentar: sem IA e sem conta" in result.stdout
    assert "Todo arquivo é planejado para Outros, com a data e o próprio nome" in result.stdout
    assert "`flib retry` para que a próxima execução os classifique" in " ".join(
        result.stdout.split()
    )
    assert "Sem execução diária nem item na barra de menus" in result.stdout


def test_a_category_added_at_the_end_does_not_take_every_demo_file(tmp_path: Path) -> None:
    """The Settings page adds a new category at the end: if the demo filed into the last
    category, all of a demo user's files would go to the one just added."""
    rules = Rules(
        categories=(CategoryRule("Finance"), CategoryRule("Other"), CategoryRule("Recipes")),
        language="en",
    )
    assert demo_category(rules) == "Other"
    pt = Rules(categories=(CategoryRule("Outros"), CategoryRule("Receitas")), language="pt-BR")
    assert demo_category(pt) == "Outros"
    plain = Rules(categories=(CategoryRule("Finance"), CategoryRule("Archive")), language="en")
    assert demo_category(plain) == "Archive"  # no catch-all: the last, as before
    recipe = context_for(put(tmp_path, "recipe.txt", b"a cake"))
    assert FakeProvider(echo=True).classify(recipe, rules).category == "Other"


def test_status_menu_and_interface_say_demo_mode(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)  # provider: fake
    status = flib("status", "-c", str(path))
    assert status.stdout.startswith(
        "warning: demo mode: no AI classifies anything, and every file goes to Other"
    )
    cfg = load_config(path)
    assert menubar_state.view(cfg.database, path).line.startswith(
        "Demo mode: automatic runs paused"
    )
    token = markup.DEMO.set(True)
    try:
        bar = markup.header("status", "csrf")
    finally:
        markup.DEMO.reset(token)
    assert 'class="demo"' in bar and 'href="/settings"' in bar and "Demo mode" in bar
    assert 'class="demo"' not in markup.header("status", "csrf")
    real = write_config(tmp_path, downloads, provider=ANTHROPIC)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + "fictional-" + "k" * 20)
    assert "demo mode" not in flib("status", "-c", str(real)).stdout


@pytest.mark.demo
@pytest.mark.parametrize("trigger", ["schedule", "watch"])
def test_automatic_runs_are_paused_in_demo_mode(
    trigger: str, tmp_path: Path, downloads: Path
) -> None:
    """A schedule set up before demo mode (or a configuration edited to `fake` by hand)
    must not file every new download into Other: it logs one line and does nothing."""
    path = write_config(tmp_path, downloads)
    note = put(downloads, "notes.txt", b"notes")
    result = flib("run", "--trigger", trigger, "-c", str(path))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "demo mode: automatic runs are paused, so nothing was looked at" in result.stdout
    assert note.exists() and not load_config(path).database.exists()
    by_hand = flib("run", "-c", str(path))  # a run started by hand still works
    assert by_hand.exit_code == 0 and not note.exists()


@pytest.mark.demo
def test_demo_mode_sets_up_no_schedule_or_menu_bar_item(tmp_path: Path, downloads: Path) -> None:
    path = write_config(tmp_path, downloads)
    scheduled = flib("schedule", "-c", str(path), "--no-check")
    assert scheduled.exit_code == 1
    assert "no daily run or watch mode was set up: demo mode is on" in scheduled.stderr
    assert not scheduler.plist_path().exists()
    assert not cli._install_menu(path, load_config(path))


@pytest.mark.demo
def test_choosing_demo_with_a_schedule_says_it_is_paused_and_how_to_remove_it(
    tmp_path: Path, downloads: Path, fake_claude: FakeClaude
) -> None:
    real = write_config(tmp_path, downloads, "{name: claude-code, model: haiku}")
    assert flib("schedule", "-c", str(real), "--no-check").exit_code == 0
    assert scheduler.plist_path().exists()
    # Replace it (y), language, folders: Enter; provider: demo.
    result = flib("init", "-c", str(real), "--sample", "0", input="y\n\n\n\n\ndemo\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "A daily run or watch mode is already set up for flib: in demo mode it is paused" in (
        result.stdout
    )
    assert "`flib schedule --remove`" in result.stdout
    assert scheduler.plist_path().exists()  # never removed for the person


def test_a_scheduled_run_gives_way_quietly_to_a_simulation(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.lock import simulation_lock

    path = write_config(tmp_path, downloads)
    cfg = load_config(path)
    put(downloads, "notes.txt", b"notes")
    with simulation_lock(cfg.database):
        assert menubar_state.view(cfg.database, path).running is False  # not "Organizing"
        result = flib("run", "--trigger", "schedule", "-c", str(path))
        by_hand = flib("run", "-c", str(path))
    assert result.exit_code == 0
    assert "a `flib simulate` is sending these files right now" in result.stdout
    assert by_hand.exit_code == 1 and "another flib process" in by_hand.stderr
    with instance_lock(cfg.database):
        assert menubar_state.view(cfg.database, path).running is True


# --- 4. no daily run or menu bar item for a setup that cannot run ------------------------


def test_no_schedule_or_menu_question_without_a_key(
    downloads: Path, tmp_path: Path, fake_claude: FakeClaude
) -> None:
    fake_claude.log_out()
    path = write_config(tmp_path, downloads, provider=ANTHROPIC)
    # Keep the configuration (Enter), no key now: n. Nothing else may be asked.
    result = flib("init", "-c", str(path), input="\nn\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    out = result.stdout
    assert "every day at" not in out and "menu bar (what needs you" not in out
    assert "The daily run and the menu bar item are not offered yet" in out
    assert "`flib schedule` sets up the daily run and `flib menu` the menu bar item" in out
    assert "First, flib needs an Anthropic API key" in out
    assert not scheduler.plist_path().exists()


# --- 5. what Homebrew users are told ------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "mcp", "expected"),
    [
        ("pip", False, "the `mcp` extra of the file-librarian package (https://"),
        ("Homebrew", True, "(`flib mcp`, installed)"),
        ("Homebrew", False, "add it with `brew reinstall flib` (the Homebrew install"),
        ("uv tool", False, "`./scripts/install.sh --with-mcp` from your clone"),
        (None, False, "`uv sync --extra mcp` in this checkout"),
    ],
)
def test_the_mcp_line_depends_on_the_install(
    method: str | None, mcp: bool, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "install_method", lambda: None if method == "pip" else method)
    monkeypatch.setattr(setup_hints, "mcp_installed", lambda: mcp)
    monkeypatch.setattr(setup_hints, "_in_checkout", lambda: method is None)
    said = setup_hints.mcp_line().text()
    assert expected in said
    if method in ("Homebrew", "pip"):
        assert "./scripts/install.sh" not in said and "uv sync" not in said
    if method == "Homebrew":
        assert "./scripts/install.sh" not in said and "file-librarian folder" not in said


@pytest.mark.demo
def test_init_never_tells_a_homebrew_user_to_run_the_install_script(
    downloads: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "install_method", lambda: "Homebrew")
    path = write_config(tmp_path, downloads)
    result = flib("init", "-c", str(path), "--sample", "0", input="\n")
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "./scripts/install.sh" not in result.stdout + result.stderr


def test_the_example_configuration_is_a_link_at_the_tag_for_an_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert setup_hints.release_tag("0.1.0rc2") == "v0.1.0-rc2"
    assert setup_hints.release_tag("1.2.0") == "v1.2.0"
    assert setup_hints.release_tag("0.0.0") is None
    monkeypatch.setattr(scheduler, "install_method", lambda: "Homebrew")
    monkeypatch.setattr(setup_hints, "__version__", "0.1.0rc2")
    monkeypatch.setattr(setup_hints, "release_tag", lambda: "v0.1.0-rc2")
    url = "https://github.com/luizpereiradev/file-librarian/blob/v0.1.0-rc2/config.example.yaml"
    assert setup_hints.example_config() == url
    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path / "missing.yaml")
    assert url in str(caught.value) and "in the repository" not in str(caught.value)
    monkeypatch.setattr(scheduler, "install_method", lambda: None)  # a checkout
    local = setup_hints.example_config()
    assert local.endswith("config.example.yaml") and Path(local).is_file()


# --- 6. smaller ones ----------------------------------------------------------------------


def test_a_reader_that_goes_away_never_costs_the_run_its_log(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``flib run | head -3``: the pipe closes after three lines. The run finishes its
    work, writes its whole log, and exits quietly."""
    path = write_config(tmp_path, downloads)
    for i in range(6):
        put(downloads, f"note-{i}.txt", f"note {i}".encode())
    real = typer.echo
    shown: list[str] = []

    def echo(message: str = "", *, err: bool = False, **kw: Any) -> None:
        if not err and len(shown) >= 3:
            raise BrokenPipeError(32, "Broken pipe")
        if not err:
            shown.append(message)
        real(message, err=err, **kw)

    monkeypatch.setattr(typer, "echo", echo)
    result = flib("run", "-c", str(path))
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "Traceback" not in result.stderr and "could not write the run log" not in result.stderr
    assert not list(downloads.glob("note-*.txt"))  # the work was done
    log = next((load_config(path).database.parent).rglob("run-000001.log"))
    text = log.read_text(encoding="utf-8")
    assert text.count("moved") >= 6 and "Run 1: 6 organized" in text


def test_giving_up_is_said_in_plain_words_and_the_log_keeps_the_detail(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, downloads)
    cfg = load_config(path)
    put(downloads, "always-odd.txt", b"odd")
    raw = "invalid answer: Expecting value: line 1 column 1 (char 0)"
    use(monkeypatch, Remote(lambda _ctx: ProviderError(raw)))
    for attempt in range(1, cfg.limits.max_attempts + 1):
        out = flib("run", "-c", str(path)).stdout
        assert "the AI's answer was not in the expected form" in out
        assert "Expecting value" not in out
        gave_up = "flib gave up on 1 file after 3 attempts" in out
        assert gave_up is (attempt == cfg.limits.max_attempts), attempt
    assert "flib gave up on it after 3 attempts: later runs leave it alone" in out
    assert "`flib retry` tries it again." in out
    log = sorted(cfg.database.parent.rglob("run-*.log"))[-1].read_text(encoding="utf-8")
    assert "Expecting value: line 1 column 1" in log  # the detail, for a bug report
    assert rows(cfg, "SELECT attempts FROM files")[0][0] == cfg.limits.max_attempts


def test_a_throttled_simulation_claims_no_answer_it_never_got(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(downloads, "invoice.txt", b"an invoice")
    overloaded = Remote(lambda _ctx: ProviderError("temporary API error: 529", throttled=True))
    use(monkeypatch, overloaded)
    out = flib("simulate", "--yes", "-c", str(anthropic_cfg)).stdout
    assert "reuses the answer it got" not in out
    assert "no answer came back, so `flib run` asks again" in out
    assert "is overloaded" in out and "requests_per_minute" not in out


def test_the_counts_before_sending_add_up_to_the_run(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line before sending and the error after it name the same number of items:
    sensitive files and duplicates are counted in both, never in one only."""
    put(downloads, "invoice.txt", b"an invoice")
    put(downloads, "invoice copy.txt", b"an invoice")  # a duplicate: never classified
    put(downloads, "id_rsa", b"-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n")
    put(downloads, "notes.txt", b"notes")
    use(monkeypatch, Remote())
    out = flib("simulate", "-c", str(anthropic_cfg), input="\n").stdout
    found = re.search(r"(\d+) new items: (\d+) answered by the cache, (\d+) to send", out)
    assert found is not None, out
    total, cached, sent = (int(g) for g in found.groups())
    assert total == 4 and cached == 0 and sent == 2
    assert ", 1 sensitive, kept on this Mac" in out
    assert ", 1 needing no AI (a duplicate, or in an input with a fixed category)" in out


def test_a_skipped_trial_in_portuguese_says_what_next(
    downloads: Path, tmp_path: Path, fake_claude: FakeClaude
) -> None:
    fake_claude.log_out()
    path = write_config(tmp_path, downloads, provider=ANTHROPIC, extra="language: pt-BR\n")
    result = flib("init", "-c", str(path), input="\nn\n")
    assert "Teste pulado. O `flib simulate` mostra o plano assim que o flib puder rodar." in (
        result.stdout
    )


# --- 7. still changing, empty runs, local time ----------------------------------------


def test_still_changing_is_explained_and_counted_as_skipped(
    tmp_path: Path, downloads: Path
) -> None:
    path = write_config(tmp_path, downloads, extra="limits: {stable_seconds: 60}\n")
    put(downloads, "old.txt", b"old")
    fresh = put(downloads, "IMG_5001.png", b"fresh")
    now = datetime.now().timestamp()
    os.utime(fresh, (now, now))
    out = flib("run", "-c", str(path)).stdout
    assert (
        "IMG_5001.png  (still changing: changed in the last 60 seconds, maybe still "
        "downloading; the next run takes it)"
    ) in out
    assert "1 skipped." in out


def test_runs_that_did_nothing_are_counted_not_listed(tmp_path: Path, downloads: Path) -> None:
    from file_librarian import activity

    path = write_config(tmp_path, downloads)
    put(downloads, "a.txt", b"a")
    for _ in range(3):
        flib("run", "-c", str(path))
    [day] = activity.collect(load_config(path), 7).found
    assert [r.run.id for r in day.runs] == [1] and day.quiet == 2


def test_run_logs_are_in_local_time_with_the_offset(tmp_path: Path) -> None:
    log = write_log(tmp_path / "library.db", 7, ["a line"])
    first = log.read_text(encoding="utf-8").splitlines()[0]
    stamp = datetime.fromisoformat(first.removeprefix("# flib run 7 finished "))
    assert stamp.utcoffset() == datetime.now().astimezone().utcoffset()


def test_a_simulation_takes_the_lock_only_to_send(
    anthropic_cfg: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The question waits without the lock (the daily run is never held up by it); the
    sending holds it."""
    put(downloads, "invoice.txt", b"an invoice")
    cfg = load_config(anthropic_cfg)
    held: list[bool] = []

    class Watching(Remote):
        def classify(self, context: Any, rules: Rules) -> Any:
            from file_librarian.lock import holder

            held.append(holder(cfg.database) == os.getpid())
            return super().classify(context, rules)

    use(monkeypatch, Watching())
    asked: list[bool] = []

    def confirm(_q: str, *, default: bool, **_kw: Any) -> bool:
        from file_librarian.lock import holder

        asked.append(holder(cfg.database) is None)
        return True

    monkeypatch.setattr(cli, "_confirm", confirm)
    assert flib("simulate", "-c", str(anthropic_cfg)).exit_code == 0
    assert asked == [True] and held == [True]
    with instance_lock(cfg.database):
        pass  # released afterwards
