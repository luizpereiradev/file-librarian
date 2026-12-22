"""``flib init`` offering to install and start Ollama with Homebrew, only after a yes.

No test runs the real ``brew``, ``ollama``, ``brew services`` or launchd, nor reaches
the network: brew is ``tests/fake_brew.py`` linked into a folder of the test's own
(a Homebrew prefix in miniature), Ollama is the in-process fake on 127.0.0.1
(``fake_openai``) or a probe that never answers, and a person at a terminal is
``cli._can_ask`` made true (``CliRunner``'s input is not a terminal, as a pipe is not).
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import cli, homebrew, i18n, onboarding
from file_librarian import config as config_module
from file_librarian.config import load_config
from file_librarian.providers import claude_code
from file_librarian.providers import ollama as ollama_module
from tests.conftest import _shim
from tests.fake_openai import FakeOpenAI, Reply

runner = CliRunner()
MODEL = onboarding.LOCAL_MODEL
EMBEDDER = onboarding.LOCAL_EMBEDDING_MODEL
INSTALL = "brew install --formula ollama"
START = "brew services start ollama"
NO_MORE = "n\n" * 12
"""Enough "no" for what follows the local setup (trial, schedule, menu bar...)."""


@dataclass
class Brew:
    path: Path
    prefix: Path
    log: Path

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def formula_ollama(self) -> str:
        """An ``ollama`` installed by this Homebrew: ``bin/ollama`` into its Cellar."""
        real = self.prefix / "Cellar" / "ollama" / "0.0.1" / "bin" / "ollama"
        real.parent.mkdir(parents=True)
        real.write_text("")
        link = self.prefix / "bin" / "ollama"
        link.symlink_to(real)
        return str(link)


@pytest.fixture(autouse=True)
def _setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_code, "find_claude", lambda *_a, **_k: None)
    monkeypatch.setattr(ollama_module, "ollama_command", lambda: None)
    monkeypatch.setattr(homebrew, "READY_SECONDS", 0.3)
    monkeypatch.setattr(homebrew, "READY_POLL", 0.01)
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")


@pytest.fixture
def brew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Brew:
    prefix = tmp_path / "homebrew"
    (prefix / "bin").mkdir(parents=True)
    path = _shim(prefix / "bin", "brew", "fake_brew.py")
    log = tmp_path / "brew.jsonl"
    monkeypatch.setenv("FAKE_BREW_LOG", str(log))
    monkeypatch.delenv("FAKE_BREW_FAIL", raising=False)
    monkeypatch.delenv("FAKE_BREW_SLEEP", raising=False)
    monkeypatch.setattr(homebrew, "BREW_LOCATIONS", (str(prefix / "bin" / "missing"), str(path)))
    return Brew(path, prefix, log)


@pytest.fixture
def at_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_can_ask", lambda: True)


@pytest.fixture
def ollama(fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> FakeOpenAI:
    """Ollama's API (the fake server), which answers only once brew started the service."""
    monkeypatch.setattr(config_module, "OLLAMA_BASE_URL", fake_openai.url)
    fake_openai.models = []
    return fake_openai


def answers_once_started(monkeypatch: pytest.MonkeyPatch, brew: Brew, server: FakeOpenAI) -> None:
    def probe() -> list[str] | None:
        started = ["services", "start", "ollama"] in brew.calls()
        return list(server.models) if started else None

    monkeypatch.setattr(onboarding, "probe_ollama", probe)


def pulls(server: FakeOpenAI) -> list[str]:
    return [r.body["model"] for r in server.requests if r.path == "/api/pull"]


def success() -> Reply:
    return Reply(body=json.dumps({"status": "success"}).encode() + b"\n")


def init_local(path: Path, typed: str, *extra: str) -> Any:
    return runner.invoke(cli.app, ["init", "--local", "-c", str(path), *extra], input=typed)


# --- the provider list -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("models", "command", "with_brew", "asks", "yes", "label"),
    [
        (["a", "b"], "/x/ollama", True, True, False, "Ollama ready, 2 models downloaded"),
        ([], "/x/ollama", False, True, False, "Ollama ready, 0 models downloaded"),
        (None, "/x/ollama", False, True, False, "Ollama installed but not running"),
        (None, "/x/ollama", True, True, False, "Ollama installed but not running"),
        (None, "formula", True, True, False, "flib can start it with Homebrew"),
        (None, "formula", True, True, True, "Ollama installed but not running"),
        (None, None, True, True, False, "needs Ollama, which flib can install with Homebrew"),
        (None, None, True, True, True, "needs Ollama (install it first)"),
        (None, None, True, False, False, "needs Ollama (install it first)"),
        (None, None, False, True, False, "needs Ollama (install it first)"),
    ],
)
def test_the_local_line_says_where_ollama_stands(
    brew: Brew,
    monkeypatch: pytest.MonkeyPatch,
    models: list[str] | None,
    command: str | None,
    with_brew: bool,
    asks: bool,
    yes: bool,
    label: str,
) -> None:
    if not with_brew:
        monkeypatch.setattr(homebrew, "BREW_LOCATIONS", ())
    if command == "formula":
        command = brew.formula_ollama()
    monkeypatch.setattr(cli, "_can_ask", lambda: asks)
    said = cli._local_label(cli._Asker(yes), onboarding.LocalState(command, models))
    assert label in said
    assert brew.calls() == []


def test_the_wizard_lists_local_and_never_defaults_to_it(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    result = runner.invoke(
        cli.app, ["init", "-c", str(path), "--sample", "0"], input="\n" * 5 + NO_MORE
    )
    assert result.exit_code == 0, result.output
    line = next(x for x in result.stdout.splitlines() if x.startswith("  local "))
    assert "needs Ollama, which flib can install with Homebrew" in line
    assert (
        "Provider (claude-code, anthropic, openai-compat, local, by-type, demo) [anthropic]"
        in result.stdout
    )
    assert load_config(path).provider.name == "anthropic"
    assert brew.calls() == []


def test_the_pt_br_wizard_lists_local_in_portuguese(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANG", "pt_BR.UTF-8")
    path = tmp_path / "c.yaml"
    result = runner.invoke(
        cli.app, ["init", "-c", str(path), "--sample", "0"], input="\n" * 5 + NO_MORE
    )
    assert result.exit_code == 0, result.output
    assert "precisa do Ollama, que o flib pode instalar com o Homebrew" in result.stdout


# --- never without asking ------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["n\n", "\n"], ids=["no", "default"])
def test_no_or_the_default_installs_nothing(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None, typed: str
) -> None:
    path = tmp_path / "c.yaml"
    result = init_local(path, typed + NO_MORE)
    assert result.exit_code == 1
    assert f"Install Ollama now with `{INSTALL}`? [y/N]" in result.stdout
    assert "Ollama was not installed." in result.stderr
    assert "brew install ollama" in result.stderr and "ollama.com/download" in result.stderr
    assert brew.calls() == []
    assert not path.exists()


def test_yes_never_installs(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    result = runner.invoke(cli.app, ["init", "--local", "--yes", "-c", str(path)])
    assert result.exit_code == 1
    assert "never with --yes" in result.stderr
    assert "Install Ollama now" not in result.stdout
    assert brew.calls() == []
    assert not path.exists()


def test_without_a_terminal_nothing_is_installed_even_if_yes_is_typed(
    tmp_path: Path, downloads: Path, brew: Brew
) -> None:
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" * 20)  # piped in: no person to ask
    assert result.exit_code == 1
    assert "without a terminal to ask in" in result.stderr
    assert "Install Ollama now" not in result.stdout
    assert brew.calls() == []
    assert not path.exists()


def test_yes_never_starts_an_installed_ollama(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = brew.formula_ollama()
    monkeypatch.setattr(ollama_module, "ollama_command", lambda: command)
    result = runner.invoke(cli.app, ["init", "--local", "--yes", "-c", str(tmp_path / "c.yaml")])
    assert result.exit_code == 1
    assert "but not running" in result.stderr
    assert "Start Ollama as a background service" not in result.stdout
    assert brew.calls() == []


def test_without_homebrew_it_only_says_how(
    tmp_path: Path, downloads: Path, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" * 20)
    assert result.exit_code == 1
    assert "Homebrew is not on this Mac" in result.stderr
    assert "brew install ollama" in result.stderr and "ollama.com/download" in result.stderr
    assert "Install Ollama now" not in result.stdout
    assert not path.exists()


# --- the happy path -----------------------------------------------------------------------


def test_installs_starts_waits_and_goes_on_to_the_models(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers_once_started(monkeypatch, brew, ollama)
    ollama.script(success(), success())
    started: list[list[str]] = []
    real_popen = subprocess.Popen

    def popen(args: list[str], **kwargs: Any) -> Any:
        if args[0] == str(brew.path):
            started.append(list(args))
            assert "shell" not in kwargs and kwargs["stdin"] is subprocess.DEVNULL
            # brew talks to the terminal itself (Homebrew hides its progress from a pipe)
            assert "stdout" not in kwargs and "stderr" not in kwargs
        return real_popen(args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    path = tmp_path / "c.yaml"
    # install? yes; start? yes; download? yes; then the four folder questions; then no
    result = init_local(path, "y\ny\ny\n" + "\n" * 4 + NO_MORE, "--sample", "0")
    assert result.exit_code == 0, result.output
    out = result.stdout
    # what was asked is what ran: the same commands, with the brew the note named
    assert f"Install Ollama now with `{INSTALL}`? [y/N]" in out
    assert f"Start Ollama as a background service now (`{START}`)? [y/N]" in out
    assert f"It would run exactly `{INSTALL}` (with {brew.path})" in out
    assert "not made by this project" in out and "brew uninstall ollama" in out
    assert "starts again at every login" in out and "brew services stop ollama" in out
    assert started == [
        [str(brew.path), "install", "--formula", "ollama"],
        [str(brew.path), "services", "start", "ollama"],
    ]
    assert [" ".join(["brew", *argv[1:]]) for argv in started] == [INSTALL, START]
    assert brew.calls() == [list(homebrew.INSTALL), list(homebrew.START)]
    assert "Waiting for Ollama to answer" in out
    assert pulls(ollama) == [MODEL, EMBEDDER]
    cfg = load_config(path)
    assert (cfg.provider.name, cfg.provider.model) == ("ollama", MODEL)


def test_an_ollama_that_answers_right_after_installing_is_not_started(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ollama.models = [MODEL, f"{EMBEDDER}:latest"]
    monkeypatch.setattr(
        onboarding, "probe_ollama", lambda: list(ollama.models) if brew.calls() else None
    )
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" + "\n" * 4 + NO_MORE, "--sample", "0")
    assert result.exit_code == 0, result.output
    assert brew.calls() == [list(homebrew.INSTALL)]
    assert "Start Ollama" not in result.stdout
    assert "Both models are already downloaded." in result.stdout


def test_an_installed_but_stopped_ollama_is_started_when_asked(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = brew.formula_ollama()
    monkeypatch.setattr(ollama_module, "ollama_command", lambda: command)
    ollama.models = [MODEL, f"{EMBEDDER}:latest"]
    answers_once_started(monkeypatch, brew, ollama)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" + "\n" * 4 + NO_MORE, "--sample", "0")
    assert result.exit_code == 0, result.output
    assert "Install Ollama" not in result.stdout
    assert f"Start Ollama as a background service now (`{START}`)? [y/N]" in result.stdout
    assert brew.calls() == [list(homebrew.START)]
    assert load_config(path).provider.name == "ollama"


def test_an_installed_but_stopped_ollama_left_stopped_on_no(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = brew.formula_ollama()
    monkeypatch.setattr(ollama_module, "ollama_command", lambda: command)
    path = tmp_path / "c.yaml"
    result = init_local(path, "\n" + NO_MORE)
    assert result.exit_code == 1
    assert "Ollama was not started. Nothing was changed" in result.stderr
    assert brew.calls() == []
    assert not path.exists()


def test_an_ollama_homebrew_did_not_install_is_never_started_by_flib(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = tmp_path / "Ollama.app" / "Contents" / "Resources" / "ollama"
    app.parent.mkdir(parents=True)
    app.write_text("")
    monkeypatch.setattr(ollama_module, "ollama_command", lambda: str(app))
    result = init_local(tmp_path / "c.yaml", "y\n" * 20)
    assert result.exit_code == 1
    assert "but not running" in result.stderr and "Ollama app" in result.stderr
    assert "Start Ollama as a background service" not in result.stdout
    assert brew.calls() == []


def test_the_wizard_goes_through_the_install_without_running_init_again(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ollama.models = [MODEL, f"{EMBEDDER}:latest"]
    answers_once_started(monkeypatch, brew, ollama)
    path = tmp_path / "c.yaml"
    typed = "\n" * 4 + "local\ny\ny\n" + NO_MORE
    result = runner.invoke(cli.app, ["init", "-c", str(path), "--sample", "0"], input=typed)
    assert result.exit_code == 0, result.output
    assert brew.calls() == [list(homebrew.INSTALL), list(homebrew.START)]
    cfg = load_config(path)
    assert (cfg.provider.name, cfg.provider.model) == ("ollama", MODEL)


def test_the_wizard_asks_again_after_a_no(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    typed = "\n" * 4 + "local\nn\nanthropic\nn\n" + NO_MORE
    result = runner.invoke(cli.app, ["init", "-c", str(path), "--sample", "0"], input=typed)
    assert result.exit_code == 0, result.output
    assert "Choose another provider for now." in result.stdout
    assert load_config(path).provider.name == "anthropic"
    assert brew.calls() == []


def test_the_question_in_portuguese(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANG", "pt_BR.UTF-8")
    result = init_local(tmp_path / "c.yaml", "n\n" + NO_MORE)
    assert result.exit_code == 1
    assert f"Ele rodaria exatamente `{INSTALL}` (com {brew.path})" in result.stdout
    assert f"Instalar o Ollama agora com `{INSTALL}`? [s/N]" in result.stdout
    assert "O Ollama não foi instalado." in result.stderr
    assert brew.calls() == []


# --- the replace question comes first ------------------------------------------------------


def test_keeping_the_configuration_installs_nothing(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("kept: true\n")
    result = init_local(path, "n\n" + "y\n" * 20)
    assert "Replace it?" in result.stdout or "replace" in result.stdout.lower()
    assert "Install Ollama now" not in result.stdout
    assert brew.calls() == []
    assert path.read_text() == "kept: true\n"


def test_replacing_asks_before_installing(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("kept: true\n")
    result = init_local(path, "y\nn\n" + NO_MORE)
    assert result.exit_code == 1
    out = result.stdout
    assert out.index(str(path)) < out.index("Install Ollama now")
    assert path.read_text() == "kept: true\n"  # not replaced: the local setup stopped


# --- stopped later: what is left -----------------------------------------------------------


def test_end_of_input_at_the_start_question_says_ollama_is_installed(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n")  # then nothing: end of input at the start question
    assert result.exit_code == 1
    assert "Stopped. Ollama is installed (`brew uninstall ollama` removes it)" in result.stderr
    assert brew.calls() == [list(homebrew.INSTALL)]
    assert not path.exists()


def test_end_of_input_at_the_download_question_says_the_service_runs(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers_once_started(monkeypatch, brew, ollama)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\ny\n")
    assert result.exit_code == 1
    assert "Download them now" in result.stdout
    assert "Stopped. Ollama is installed and set up as a service" in result.stderr
    assert "until `brew services stop ollama`. No configuration was written" in result.stderr
    assert not path.exists()


def test_end_of_input_at_the_folder_questions_says_the_service_runs(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ollama.models = [MODEL, f"{EMBEDDER}:latest"]
    answers_once_started(monkeypatch, brew, ollama)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\ny\n\n")  # the language, then end of input at the folder
    assert result.exit_code == 1
    assert "Stopped. Ollama is installed and set up as a service" in result.stderr
    assert not path.exists()


def test_ctrl_c_once_the_configuration_is_written_says_it_uses_the_service(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    ollama: FakeOpenAI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ollama.models = [MODEL, f"{EMBEDDER}:latest"]
    answers_once_started(monkeypatch, brew, ollama)

    def interrupted(*_a: object, **_k: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_offer_schedule", interrupted)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\ny\n" + "\n" * 4 + NO_MORE, "--sample", "0")
    assert result.exit_code == 130  # typer's status for Ctrl-C, unchanged
    assert "Stopped. Ollama is installed and set up as a service" in result.stderr
    assert "the configuration written uses it" in result.stderr
    assert load_config(path).provider.name == "ollama"


def test_stopping_before_anything_was_installed_says_nothing_more(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    result = init_local(tmp_path / "c.yaml", "")  # end of input at the install question
    assert result.exit_code == 1
    assert "Stopped." not in result.stderr
    assert brew.calls() == []


# --- failures: what state is left --------------------------------------------------------


def test_a_failed_install_says_so_and_writes_nothing(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FAKE_BREW_FAIL", "install")
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" + NO_MORE)
    assert result.exit_code == 1
    assert "Error: simulated failure" in capfd.readouterr().err  # brew's own, on the terminal
    assert f"`{INSTALL}` failed (exit status 1)" in result.stderr
    assert "may be partly installed" in result.stderr and "brew uninstall ollama" in result.stderr
    assert "Start Ollama" not in result.stdout
    assert brew.calls() == [list(homebrew.INSTALL)]
    assert not path.exists()


def test_a_failed_start_says_ollama_is_installed(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_BREW_FAIL", "services")
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\ny\n" + NO_MORE)
    assert result.exit_code == 1
    assert f"`{START}` failed (exit status 1)" in result.stderr
    assert "Ollama is installed (`brew uninstall ollama` removes it) but not running" in (
        result.stderr
    )
    assert "`brew services stop ollama` removes it" in result.stderr
    assert not path.exists()


def test_declining_the_start_after_installing_says_what_is_installed(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\nn\n" + NO_MORE)
    assert result.exit_code == 1
    assert "Ollama was not started. Ollama is installed" in result.stderr
    assert brew.calls() == [list(homebrew.INSTALL)]
    assert not path.exists()


def test_a_server_that_never_answers_times_out_and_writes_nothing(
    tmp_path: Path, downloads: Path, brew: Brew, at_a_terminal: None
) -> None:
    path = tmp_path / "c.yaml"
    begun = time.monotonic()
    result = init_local(path, "y\ny\n" + NO_MORE)
    assert time.monotonic() - begun < 20
    assert result.exit_code == 1
    assert "Ollama did not answer at http://127.0.0.1:11434 within " in result.stderr
    assert "set up as a service" in result.stderr and "brew services stop ollama" in result.stderr
    assert brew.calls() == [list(homebrew.INSTALL), list(homebrew.START)]
    assert not path.exists()


def test_ctrl_c_during_brew_stops_init_and_says_what_is_left(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def interrupted(*_a: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(homebrew, "run", interrupted)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" + NO_MORE)
    assert result.exit_code == 1
    assert f"Stopped while `{INSTALL}` was running." in result.stderr
    assert "may be partly installed" in result.stderr
    assert "Folder to organize" not in result.stdout  # init stopped there
    assert not path.exists()


def test_ctrl_c_while_waiting_says_the_service_is_set_up(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def probe() -> list[str] | None:
        if ["services", "start", "ollama"] in brew.calls():
            raise KeyboardInterrupt
        return None

    monkeypatch.setattr(onboarding, "probe_ollama", probe)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\ny\n" + NO_MORE)
    assert result.exit_code == 1
    assert "Stopped while waiting for Ollama." in result.stderr
    assert "set up as a service" in result.stderr
    assert not path.exists()


def test_a_brew_that_cannot_be_started(
    tmp_path: Path,
    downloads: Path,
    brew: Brew,
    at_a_terminal: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def cannot(*_a: object) -> int:
        raise homebrew.HomebrewError("brew: Permission denied")

    monkeypatch.setattr(homebrew, "run", cannot)
    path = tmp_path / "c.yaml"
    result = init_local(path, "y\n" + NO_MORE)
    assert result.exit_code == 1
    assert f"could not run `{INSTALL}`: brew: Permission denied" in result.stderr
    assert not path.exists()


# --- homebrew.py ---------------------------------------------------------------------------


def test_only_the_known_locations_are_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, brew: Brew
) -> None:
    not_executable = tmp_path / "plain" / "brew"
    not_executable.parent.mkdir()
    not_executable.write_text("")
    on_path = tmp_path / "path"
    on_path.mkdir()
    _shim(on_path, "brew", "fake_brew.py")
    monkeypatch.setenv("PATH", f"{on_path}:/usr/bin:/bin")
    monkeypatch.setattr(homebrew, "BREW_LOCATIONS", (str(not_executable), str(tmp_path / "none")))
    assert homebrew.find_brew() is None  # a brew on PATH is never taken
    monkeypatch.setattr(homebrew, "BREW_LOCATIONS", (str(not_executable), str(brew.path)))
    assert homebrew.find_brew() == brew.path


def test_the_real_locations_are_homebrews_own() -> None:
    """What the module says, read from its source (conftest replaced the locations)."""
    import ast

    tree = ast.parse(Path(homebrew.__file__).read_text(encoding="utf-8"))
    values = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }
    assert values["BREW_LOCATIONS"] == ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")
    assert homebrew.INSTALL == ("install", "--formula", "ollama")
    assert homebrew.START == ("services", "start", "ollama")


def test_manages_only_the_formula(brew: Brew, tmp_path: Path) -> None:
    assert homebrew.manages(brew.path, brew.formula_ollama())
    opt = brew.prefix / "opt" / "ollama" / "bin" / "ollama"
    opt.parent.mkdir(parents=True)
    opt.write_text("")
    assert homebrew.manages(brew.path, str(opt))
    other = tmp_path / "elsewhere" / "ollama"
    other.parent.mkdir()
    other.write_text("")
    assert not homebrew.manages(brew.path, str(other))
    assert homebrew.prefix(brew.path) == brew.prefix


def test_run_lets_brew_write_to_the_terminal_and_returns_the_status(
    brew: Brew, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    assert homebrew.run(brew.path, homebrew.INSTALL) == 0
    assert capfd.readouterr().out == "==> fake brew install --formula ollama\n==> done\n"
    monkeypatch.setenv("FAKE_BREW_FAIL", "services")
    assert homebrew.run(brew.path, homebrew.START) == 1


def test_run_cannot_start_a_missing_brew(tmp_path: Path) -> None:
    with pytest.raises(homebrew.HomebrewError, match="missing"):
        homebrew.run(tmp_path / "missing", homebrew.INSTALL)


def test_ctrl_c_ends_brew_before_it_is_raised_again(
    brew: Brew, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_BREW_SLEEP", "30")
    children: list[subprocess.Popen[bytes]] = []
    real_popen = subprocess.Popen

    def popen(args: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        child: subprocess.Popen[bytes] = real_popen(args, **kwargs)
        children.append(child)
        real_wait = child.wait
        waits: list[float | None] = []

        def wait(timeout: float | None = None) -> int:
            waits.append(timeout)
            if len(waits) == 1:
                raise KeyboardInterrupt  # Ctrl-C at the terminal, while brew runs
            return real_wait(timeout)

        setattr(child, "wait", wait)  # noqa: B010 - on this one child only
        return child

    monkeypatch.setattr(subprocess, "Popen", popen)
    begun = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        homebrew.run(brew.path, homebrew.INSTALL)
    assert time.monotonic() - begun < 10
    [child] = children
    assert child.poll() is not None  # ended, not left running


def test_a_brew_that_ignores_term_is_killed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(homebrew, "STOP_SECONDS", 0.2)
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
            "print('x', flush=True); time.sleep(30)",
        ],
        stdout=subprocess.PIPE,
    )
    assert child.stdout is not None and child.stdout.readline() == b"x\n"
    homebrew._end(child)
    assert child.returncode is not None and child.returncode < 0
    child.stdout.close()
    homebrew._end(child)  # already ended: nothing to do


def test_wait_until_ready_checks_until_it_answers_or_time_is_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(homebrew, "READY_POLL", 0.5)
    now = [0.0]
    asked: list[float] = []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def probe_after(when: float) -> Any:
        def probe() -> list[str] | None:
            asked.append(now[0])
            return ["m"] if now[0] >= when else None

        return probe

    clock = lambda: now[0]  # noqa: E731
    assert homebrew.wait_until_ready(probe_after(1.0), seconds=5, clock=clock, sleep=sleep) == ["m"]
    assert len(asked) == 3  # 0, 0.5, 1.0: asked, not slept through
    now[0], asked[:] = 0.0, []
    assert homebrew.wait_until_ready(probe_after(99), seconds=2, clock=clock, sleep=sleep) is None
    assert asked[-1] >= 2.0


def test_can_ask_needs_both_ends_to_be_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    class Tty:
        def __init__(self, tty: bool) -> None:
            self.tty = tty

        def isatty(self) -> bool:
            return self.tty

    for stdin, stdout, expected in ((True, True, True), (True, False, False), (False, True, False)):
        monkeypatch.setattr(sys, "stdin", Tty(stdin))
        monkeypatch.setattr(sys, "stdout", Tty(stdout))
        assert cli._can_ask() is expected


def test_every_new_message_has_both_languages() -> None:
    for msg_id in (
        "term.init.install_note", "term.init.install_question", "term.init.start_note",
        "term.init.start_question", "term.init.no_ollama_unasked", "term.init.not_answering",
        "term.init.local.brew", "term.init.local.missing", "term.init.local.stoppable",
    ):  # fmt: skip
        for lang in ("en", "pt-BR"):
            with i18n.using(lang):
                assert "{" not in str(
                    i18n.t(msg_id, command="c", brew="b", uninstall="u", stop="s", state="x",
                           hint="h", url="u", seconds=1)
                ), (msg_id, lang)  # fmt: skip
