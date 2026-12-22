"""Organize now (``ui/organize.py``): a run started from the interface's Status page.

Driven through a real server on 127.0.0.1 as a browser sends it. The run the server
starts is ``flib run``; here the process is stood in for by a thread that calls the
command's own function (``cli.run``) with the words the server built, so every guard
of the suite (no network, the fakes of macOS) holds for it too. What starts the real
process is checked on its own, with ``subprocess.Popen`` recorded, never run.
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
import typer
from typer.testing import CliRunner

from file_librarian import cli, config_edit
from file_librarian.config import load_config
from file_librarian.lock import instance_lock
from file_librarian.models import RunTrigger
from file_librarian.providers import ProviderError
from file_librarian.scanner import ScanError
from file_librarian.ui import organize
from file_librarian.ui.server import Ui
from tests._helpers import (
    UiClient,
    UiResponse,
    behind_of,
    dialog_of,
    put,
    text_of,
    write_config,
)
from tests.unit.test_ui import (  # noqa: F401 - fixtures: every server is checked the same way
    _Collector,
    events,
    no_hang,
    nothing_left_behind,
)
from tests.unit.test_ui_pages import assert_safe

PIN = re.compile(r'name="pin" value="([0-9a-f]{20})"')
ONCE = re.compile(r'name="once" value="([A-Za-z0-9_-]{16,43})"')


class FakeChild:
    """Stands in for the ``flib run`` process: a thread that runs the command's own
    function with the words it was given, once ``release`` is set."""

    def __init__(self, argv: list[str], release: threading.Event, code: int | None) -> None:
        self.argv = argv
        self.pid = 4242
        self.code: int | None = None
        self.forced = code
        self.thread = threading.Thread(target=self._run, args=(release,), daemon=True)
        self.thread.start()

    def _run(self, release: threading.Event) -> None:
        release.wait(10)
        if self.forced is not None:
            self.code = self.forced
            return
        config = Path(self.argv[self.argv.index("--config") + 1])
        pin = self.argv[self.argv.index("--expect-config") + 1]
        try:
            cli.run(config=config, trigger=RunTrigger.MANUAL, expect_config=pin)
        except typer.Exit as exc:
            self.code = exc.exit_code
        else:
            self.code = 0

    def poll(self) -> int | None:
        return None if self.thread.is_alive() else self.code


class Launcher:
    def __init__(self) -> None:
        self.started: list[FakeChild] = []
        self.release = threading.Event()
        self.release.set()
        self.code: int | None = None
        """A forced exit code: the child does nothing and exits with it."""

    def __call__(self, argv: list[str]) -> FakeChild:
        child = FakeChild(argv, self.release, self.code)
        self.started.append(child)
        return child

    def finish(self) -> None:
        self.release.set()
        for child in self.started:
            child.thread.join(10)


@pytest.fixture
def launcher() -> Launcher:
    return Launcher()


@pytest.fixture
def config_file(tmp_path: Path, downloads: Path) -> Path:
    return write_config(tmp_path, downloads)


@pytest.fixture
def serve(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


def start(serve: list[Ui], path: Path, launcher: Launcher, **kw: Any) -> UiClient:
    ui = Ui(load_config(path), poll_seconds=0.01, config_path=path, launcher=launcher, **kw)
    ui.start()
    serve.append(ui)
    c = UiClient(ui.port, ui.host_name)
    assert c.launch(ui.launch_url).status == 303
    return c


@pytest.fixture
def client(serve: list[Ui], config_file: Path, launcher: Launcher) -> UiClient:
    return start(serve, config_file, launcher)


@pytest.fixture
def new_files(downloads: Path) -> list[Path]:
    return [put(downloads, f"notes-{i}.txt", f"notes {i}".encode()) for i in range(3)]


def confirm(c: UiClient) -> tuple[str, dict[str, str]]:
    """The confirmation page, and the pin and nonce its form carries."""
    page = c.get(organize.ROUTE)
    assert page.status == 200
    assert_safe(page.text)
    found = PIN.search(dialog_of(page.text))
    once = ONCE.search(dialog_of(page.text))
    assert found is not None and once is not None, text_of(page.text)
    return page.text, {"pin": found.group(1), "once": once.group(1)}


def post(c: UiClient, form: dict[str, str], **extra: str) -> UiResponse:
    return c.post_form(organize.ROUTE, {"csrf": c.csrf("/status")} | form | extra)


def status(c: UiClient, reply: UiResponse) -> str:
    assert reply.status == 303, (reply.status, reply.text)
    location = reply.headers["Location"]
    assert re.fullmatch(r"/status(\?n=[A-Za-z0-9_-]{16})?", location), location
    page = c.get(location)
    assert page.status == 200
    assert_safe(page.text)
    return page.text


# --- the button and the confirmation ----------------------------------------------------


def test_the_status_page_has_the_button_and_it_needs_the_session(client: UiClient) -> None:
    page = client.get("/status").text
    assert 'href="/organize"' in page and "Organize now…" in page
    assert 'http-equiv="refresh"' not in page  # nothing going on: no reload
    other = UiClient(client.port, client.name)
    assert other.get("/organize").status == 403
    assert other.get("/status").status == 403


def test_the_confirmation_says_what_will_be_moved_and_moves_nothing(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    page, _pin = confirm(client)
    card = text_of(dialog_of(page))
    assert "flib looks at the 3 new items in your input folders" in card
    assert "Organize 3 items" in card
    assert "Leaves this Mac" not in card  # demo mode: nothing is sent
    assert "demo mode" in card
    # Drawn over the Status page, a picture of it: inert, and no token in it.
    behind = behind_of(page)
    assert '<div class="behind" inert aria-hidden="true">' in behind
    assert "<h1>Status</h1>" in behind and 'href="/organize"' in behind
    assert client.csrf("/status") not in behind
    # The form holds the token and the pin: nothing chooses a folder or a provider.
    form = re.search(r'<form method="post" action="/organize".*?</form>', dialog_of(page))
    assert form is not None
    assert re.findall(r'name="([a-z]+)"', form.group(0)) == ["csrf", "pin", "once"]
    assert launcher.started == [] and all(p.exists() for p in new_files)


def test_by_type_says_no_ai_and_nothing_sent(
    tmp_path: Path,
    downloads: Path,
    serve: list[Ui],
    launcher: Launcher,
    new_files: list[Path],
) -> None:
    c = start(serve, write_config(tmp_path, downloads, "{name: by-type}"), launcher)
    page, _pin = confirm(c)
    card = text_of(dialog_of(page))
    assert "Sorted by type, with no AI: names are kept, nothing leaves this Mac" in card
    assert "Leaves this Mac" not in card and "demo mode" not in card
    assert "Organize 3 items" in card


def test_the_confirmation_takes_no_query(client: UiClient) -> None:
    assert client.get("/organize?inputs=Desktop").status == 400


def test_nothing_new_says_so_and_offers_no_button(client: UiClient) -> None:
    page = client.get(organize.ROUTE).text
    assert "Nothing new to organize" in text_of(page)
    assert 'action="/organize"' not in page


def test_a_remote_provider_says_what_leaves_the_mac_before_anything_is_sent(
    serve: list[Ui],
    tmp_path: Path,
    downloads: Path,
    new_files: list[Path],
    launcher: Launcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    path = write_config(
        tmp_path,
        downloads,
        provider="{name: anthropic, model: claude-haiku-4-5}",
        extra="limits: {max_cost_usd_per_run: 0.25}\n",
    )
    c = start(serve, path, launcher)
    page, _pin = confirm(c)
    card = text_of(dialog_of(page))
    assert "At most 3 new items are sent to Anthropic (api.anthropic.com)" in card
    assert "sensitive files are never sent" in card
    assert "Leaves this Mac: file names, metadata and text excerpts to classify" in card
    assert "This run stops sending at US$ 0.25" in card
    assert "Send and organize 3 items" in card
    assert launcher.started == []


def test_a_provider_that_cannot_work_points_to_settings(
    serve: list[Ui],
    tmp_path: Path,
    downloads: Path,
    new_files: list[Path],
    launcher: Launcher,
) -> None:
    path = write_config(tmp_path, downloads, provider="{name: anthropic, model: claude-haiku-4-5}")
    c = start(serve, path, launcher)
    page = c.get(organize.ROUTE).text
    assert "No Anthropic API key is set" in text_of(page)
    assert 'href="/settings#s-provider"' in page and 'action="/organize"' not in page


def test_a_library_on_a_disk_that_is_not_connected_is_said(
    serve: list[Ui],
    tmp_path: Path,
    downloads: Path,
    new_files: list[Path],
    launcher: Launcher,
) -> None:
    path = write_config(tmp_path, downloads, extra="output_root: /Volumes/flib-test-absent/lib\n")
    c = start(serve, path, launcher)
    assert "is not available" in text_of(c.get(organize.ROUTE).text)


def test_files_protected_while_the_mac_is_locked_are_counted(
    client: UiClient, new_files: list[Path], fake_protection: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_protection.lock_screen()
    fake_protection.protect(monkeypatch, new_files[0])
    card = text_of(dialog_of(client.get(organize.ROUTE).text))
    assert "1 item stays where it is for now: protected by macOS while the Mac is locked" in card
    assert "flib looks at the 2 new items" in card


def test_the_confirmation_in_portuguese(
    serve: list[Ui], tmp_path: Path, downloads: Path, new_files: list[Path], launcher: Launcher
) -> None:
    path = write_config(tmp_path, downloads, extra="language: pt-BR\n")
    c = start(serve, path, launcher)
    assert "Organizar agora…" in c.get("/status").text
    card = text_of(dialog_of(c.get(organize.ROUTE).text))
    assert "O flib examina os 3 itens novos nas suas pastas de entrada" in card
    assert "Organizar 3 itens" in card


# --- the run ----------------------------------------------------------------------------


def test_organize_now_runs_flib_run_and_the_status_page_says_what_it_did(
    client: UiClient,
    config_file: Path,
    new_files: list[Path],
    launcher: Launcher,
) -> None:
    _page, pin = confirm(client)
    page = status(client, post(client, pin))
    launcher.finish()
    [child] = launcher.started
    expected = config_edit.pin(config_file.read_bytes())
    assert child.argv == [
        sys.executable,
        "-I",
        "-m",
        "file_librarian",
        "run",
        "--config",
        str(config_file),
        "--expect-config",
        expected,
    ]
    assert child.code == 0
    assert not any(p.exists() for p in new_files)  # filed, as flib run files them
    del page
    done = client.get("/status").text
    assert_safe(done)
    assert "Organized: 3 organized." in text_of(done)
    assert 'href="/activity"' in done
    run = re.search(r'href="/undo\?run=(\d+)"', done)
    assert run is not None  # the existing two-step undo
    assert client.get(f"/undo?run={run.group(1)}").status == 200
    assert 'http-equiv="refresh"' not in done


def test_while_it_runs_the_page_reloads_itself_and_a_double_click_starts_once(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.release.clear()  # the run waits: it is going on
    _page, pin = confirm(client)
    body = {"csrf": client.csrf("/status")} | pin
    first = client.post_form(organize.ROUTE, body)
    second = client.post_form(organize.ROUTE, body)  # the same click again
    assert first.status == second.status == 303
    assert first.headers["Location"] == second.headers["Location"] == "/status"
    page = client.get("/status").text
    assert_safe(page)
    assert "Organizing 3 items, since" in text_of(page)
    assert f'<meta http-equiv="refresh" content="{organize.REFRESH_SECONDS}">' in page
    assert 'href="/organize"' not in page  # no button while it runs
    assert len(launcher.started) == 1
    launcher.finish()
    assert len(launcher.started) == 1
    # The same form sent again later (Back, then the button) goes to that run's result.
    assert client.post_form(organize.ROUTE, body).headers["Location"] == "/status"
    assert len(launcher.started) == 1


def test_a_run_holding_the_lock_refuses_and_starts_nothing(
    client: UiClient, config_file: Path, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    database = load_config(config_file).database
    with instance_lock(database):
        assert "A run is going on" in text_of(client.get(organize.ROUTE).text)
        page = client.get("/status").text
        assert "A run is going on; it organizes what is there." in text_of(page)
        assert 'http-equiv="refresh"' in page
        refused = status(client, post(client, pin))
        assert "A run is going on" in text_of(refused)
    assert launcher.started == [] and all(p.exists() for p in new_files)


def test_a_run_that_took_the_lock_first_is_said(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.code = organize.EXIT_GAVE_WAY
    _page, pin = confirm(client)
    status(client, post(client, pin))
    launcher.finish()
    assert "Another run started first" in text_of(client.get("/status").text)


def test_a_run_that_failed_is_said(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.code = 1
    _page, pin = confirm(client)
    status(client, post(client, pin))
    launcher.finish()
    page = client.get("/status").text
    assert "The run stopped before it finished" in text_of(page)
    assert 'href="/organize"' in page  # it can be tried again


def test_a_page_left_open_is_stale_once_the_folders_changed(
    client: UiClient, downloads: Path, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    put(downloads, "arrived-later.txt", b"another one")
    page = status(client, post(client, pin))
    assert "changed since this page showed what a run would do" in text_of(page)
    assert launcher.started == []


def test_a_settings_change_since_the_page_makes_it_stale(
    client: UiClient, config_file: Path, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    config_file.write_text(config_file.read_text() + "language: en\n", encoding="utf-8")
    assert "changed since" in text_of(status(client, post(client, pin)))
    assert launcher.started == []


# --- what the post may not do -------------------------------------------------------------


def test_a_cross_origin_post_is_refused(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    body = urlencode({"csrf": client.csrf("/status")} | pin).encode()
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    for headers in (
        {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"},
        {"Origin": "null", "Sec-Fetch-Site": "cross-site"},
        {"Origin": client.origin, "Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},  # no origin at all
        {},  # neither: a post must say it comes from this origin
    ):
        reply = client.request("POST", organize.ROUTE, body=body, headers=form | headers)
        assert reply.status == 403, headers
    assert launcher.started == []


def test_a_missing_or_old_csrf_token_is_refused(
    serve: list[Ui], client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    assert client.post_form(organize.ROUTE, pin).status == 403
    assert client.post_form(organize.ROUTE, {"csrf": ""} | pin).status == 403
    assert client.post_form(organize.ROUTE, {"csrf": "x" * 43} | pin).status == 403
    assert launcher.started == []


def test_a_token_of_an_ended_session_is_refused(
    serve: list[Ui], config_file: Path, new_files: list[Path], launcher: Launcher
) -> None:
    first = start(serve, config_file, launcher)
    old = first.csrf("/status")
    _page, pin = confirm(first)
    serve[0].close()
    serve.clear()
    second = start(serve, config_file, launcher)
    assert second.post_form(organize.ROUTE, {"csrf": old} | pin).status == 403
    assert launcher.started == []


def test_no_field_chooses_what_the_run_does(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    for name, value in (
        ("config", "other.yaml"),
        ("inputs", "Desktop"),
        ("provider", "anthropic"),
        ("max_files_per_run", "100000"),
    ):
        assert post(client, pin, **{name: value}).status == 400, name
    assert post(client, pin | {"pin": "not-a-pin"}).status == 400
    assert post(client, pin | {"once": "x"}).status == 400
    assert post(client, {"pin": pin["pin"]}).status == 400  # no nonce
    # A field given twice, or an extra empty one, is a form the page never sends.
    twice = [("pin", pin["pin"]), ("pin", pin["pin"]), ("once", pin["once"])]
    body = urlencode([("csrf", client.csrf("/status")), *twice]).encode()
    headers = {
        "Origin": client.origin,
        "Sec-Fetch-Site": "same-origin",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    assert client.request("POST", organize.ROUTE, body=body, headers=headers).status == 400
    assert launcher.started == []


def test_get_never_starts_a_run(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    _page, pin = confirm(client)
    assert client.get(f"/organize?pin={pin['pin']}").status == 400
    client.get("/status")
    assert launcher.started == []


def test_the_servers_end_leaves_the_run_alone(
    serve: list[Ui], config_file: Path, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.release.clear()
    c = start(serve, config_file, launcher)
    _page, pin = confirm(c)
    status(c, post(c, pin))
    serve[0].close()
    serve.clear()
    [child] = launcher.started
    assert child.poll() is None  # still going on: nothing waited on it or stopped it
    launcher.finish()
    assert child.code == 0 and not any(p.exists() for p in new_files)


# --- the process and flib run's side -----------------------------------------------------


def test_the_run_is_started_as_a_process_of_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[list[str], dict[str, Any]]] = []

    class Recorded:
        pid = 1

        def __init__(self, argv: list[str], **kwargs: Any) -> None:
            seen.append((argv, kwargs))

    monkeypatch.setattr(subprocess, "Popen", Recorded)
    argv = organize.command(tmp_path / "config.yaml", "0" * 20)
    organize.launch(argv)
    [(given, kwargs)] = seen
    assert given == argv and given[:5] == [sys.executable, "-I", "-m", "file_librarian", "run"]
    assert kwargs == {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": "/",
        "start_new_session": True,
        "close_fds": True,
    }


def test_flib_run_expect_config_runs_only_the_file_it_was_shown(
    config_file: Path, new_files: list[Path]
) -> None:
    runner = CliRunner()
    result = runner.invoke(
        cli.app, ["run", "--config", str(config_file), "--expect-config", "0" * 20]
    )
    assert result.exit_code == cli.EXIT_CONFIG_CHANGED == organize.EXIT_CHANGED
    assert "configuration file changed" in result.output
    assert all(p.exists() for p in new_files)
    pin = config_edit.pin(config_file.read_bytes())
    database = load_config(config_file).database
    with instance_lock(database):
        busy = runner.invoke(cli.app, ["run", "--config", str(config_file), "--expect-config", pin])
    assert busy.exit_code == cli.EXIT_GAVE_WAY == organize.EXIT_GAVE_WAY
    result = runner.invoke(cli.app, ["run", "--config", str(config_file), "--expect-config", pin])
    assert result.exit_code == 0, result.output
    assert not any(p.exists() for p in new_files)


def test_without_the_option_flib_run_is_as_before(config_file: Path, new_files: list[Path]) -> None:
    database = load_config(config_file).database
    with instance_lock(database):
        busy = CliRunner().invoke(cli.app, ["run", "--config", str(config_file)])
    assert busy.exit_code == 1


def test_the_option_is_not_in_the_help() -> None:
    assert "--expect-config" not in CliRunner().invoke(cli.app, ["run", "--help"]).output


def test_a_preview_reads_only(config_file: Path, new_files: list[Path]) -> None:
    found = organize.preview(config_file)
    assert found.refusal is None and found.new == 3
    assert not load_config(config_file).database.exists()  # no index was made


def test_what_waits_for_the_next_run_is_said(
    tmp_path: Path, downloads: Path, new_files: list[Path]
) -> None:
    path = write_config(tmp_path, downloads, extra="limits: {max_files_per_run: 2}\n")
    found = organize.preview(path)
    assert (found.new, found.later) == (2, 1)
    _code, body = organize.confirm_page(path, "token", "")
    assert "1 more is ready and waits for the next run" in text_of(body.decode())


@pytest.mark.parametrize(
    ("provider", "said"),
    [
        (
            "{name: claude-code, model: haiku}",
            "Claude Code (`claude`) is not installed",
        ),
        ("{name: ollama, model: gemma3:4b}", "Ollama does not answer"),
    ],
)
def test_a_provider_that_is_not_ready_is_said(
    tmp_path: Path,
    downloads: Path,
    new_files: list[Path],
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    said: str,
) -> None:
    # Nothing is asked of a real program or server: the checks are stood in for.
    monkeypatch.setattr("file_librarian.providers.claude_code.find_claude", lambda _p: None)

    def down(*_args: Any, **_kwargs: Any) -> list[str]:
        raise ProviderError("down")

    monkeypatch.setattr("file_librarian.providers.ollama.installed_models", down)
    path = write_config(tmp_path, downloads, provider=provider)
    found = organize.preview(path)
    assert found.to_settings and said in str(found.refusal)


def test_a_configuration_that_cannot_be_used_points_to_settings(
    tmp_path: Path, downloads: Path
) -> None:
    path = write_config(tmp_path, downloads, extra="limits: {max_files_per_run: many}\n")
    found = organize.preview(path)
    assert found.to_settings and "cannot be used as it is" in str(found.refusal)
    assert organize.preview(None).refusal is not None


def test_an_index_of_another_version_is_left_to_flib_run(
    config_file: Path, new_files: list[Path]
) -> None:
    from file_librarian.db.store import Store, load_migrations

    database = load_config(config_file).database
    Store.open(database).conn.close()
    for version, said in ((len(load_migrations()) - 1, "older flib"), (999, "newer flib")):
        with sqlite3.connect(database) as conn:
            conn.execute(f"PRAGMA user_version = {version}")
        assert said in str(organize.preview(config_file).refusal)


def test_inputs_that_cannot_be_read_are_said_without_their_paths(
    config_file: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise ScanError(f"{downloads}: Operation not permitted")

    monkeypatch.setattr(organize, "scan", refuse)
    said = str(organize.preview(config_file).refusal)
    assert "cannot read the input folders" in said and str(downloads) not in said


def test_an_extra_empty_field_is_dropped_as_a_browser_would(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    # parse_qs drops a field with no value: it is no choice, and the run starts as asked.
    _page, form = confirm(client)
    status(client, post(client, form, extra=""))
    assert len(launcher.started) == 1


def test_a_failed_run_can_be_tried_again_from_a_new_confirmation(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.code = 1  # the provider was down: nothing moved
    _page, first = confirm(client)
    status(client, post(client, first))
    launcher.finish()
    assert "The run stopped before it finished" in text_of(client.get("/status").text)
    # The old form again only shows that run; a new confirmation starts a new one.
    assert post(client, first).headers["Location"] == "/status"
    assert len(launcher.started) == 1
    launcher.code = None
    _page, second = confirm(client)
    assert second["pin"] == first["pin"] and second["once"] != first["once"]
    status(client, post(client, second))
    launcher.finish()
    assert len(launcher.started) == 2
    assert launcher.started[1].code == 0 and not any(p.exists() for p in new_files)


def test_a_run_that_gave_way_can_be_tried_again(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.code = organize.EXIT_GAVE_WAY
    _page, form = confirm(client)
    status(client, post(client, form))
    launcher.finish()
    launcher.code = None
    _page, form = confirm(client)
    status(client, post(client, form))
    launcher.finish()
    assert len(launcher.started) == 2


def test_a_nonce_never_given_is_refused_as_changed(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    _page, form = confirm(client)
    page = status(client, post(client, form | {"once": "A" * 22}))
    assert "changed since this page showed" in text_of(page)
    assert launcher.started == []


def test_settings_changed_at_the_start_say_to_look_again(
    client: UiClient, new_files: list[Path], launcher: Launcher
) -> None:
    launcher.code = organize.EXIT_CHANGED
    _page, form = confirm(client)
    status(client, post(client, form))
    launcher.finish()
    page = client.get("/status").text
    shown = text_of(page[page.index('id="organize"') : page.index('<p class="lead"')])
    assert "Open Organize now again" in shown and "flib run" not in shown


def test_a_long_run_says_how_to_check_it(
    client: UiClient, serve: list[Ui], new_files: list[Path], launcher: Launcher
) -> None:
    launcher.release.clear()
    _page, form = confirm(client)
    status(client, post(client, form))
    organizer = serve[0].organizer
    assert "more than 30 minutes" not in text_of(client.get("/status").text)
    start = organizer.clock()
    organizer.clock = lambda: start + organize.LONG_SECONDS + 1
    page = text_of(client.get("/status").text)
    assert "more than 30 minutes" in page and "flib status" in page
    launcher.finish()


def test_the_run_is_given_an_absolute_configuration_path(
    serve: list[Ui],
    config_file: Path,
    new_files: list[Path],
    launcher: Launcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(config_file.parent)
    c = start(serve, Path(config_file.name), launcher)
    _page, form = confirm(c)
    status(c, post(c, form))
    launcher.finish()
    [child] = launcher.started
    given = Path(child.argv[child.argv.index("--config") + 1])
    assert given.is_absolute() and given == config_file


def test_flib_ui_hands_the_server_an_absolute_path(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Path | None] = []

    def fake_run(_cfg: Any, **kwargs: Any) -> str:
        seen.append(kwargs["config_path"])
        return "idle"

    monkeypatch.setattr("file_librarian.ui.server.run", fake_run)
    monkeypatch.chdir(config_file.parent)
    result = CliRunner().invoke(cli.app, ["ui", "--config", config_file.name, "--no-browser"])
    assert result.exit_code == 0, result.output
    assert seen == [config_file]


def test_an_ollama_elsewhere_is_never_asked_by_opening_the_page(
    tmp_path: Path, downloads: Path, new_files: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[object] = []

    def ready(*args: Any, **kwargs: Any) -> list[str]:
        asked.append((args, kwargs))
        return ["gemma3:4b"]

    monkeypatch.setattr("file_librarian.providers.ollama.installed_models", ready)
    path = write_config(
        tmp_path,
        downloads,
        provider="{name: ollama, model: gemma3:4b, base_url: 'http://gpu.example:11434/v1'}",
    )
    found = organize.preview(path)
    assert found.refusal is None and found.unchecked and asked == []
    _code, body = organize.confirm_page(path, "token", "", "n" * 22)
    assert "asked whether it is ready only when you press" in text_of(body.decode())
    assert asked == []
    posted = organize.preview(path, posted=True)
    assert posted.refusal is None and not posted.unchecked
    assert asked == [(("http://gpu.example:11434/v1",), {"timeout": organize.OLLAMA_TIMEOUT})]


def test_items_that_are_never_sent_are_not_counted_as_sent(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    put(downloads, "notes.txt", b"notes")
    put(downloads, "id_rsa", b"key material")  # a sensitive name: left in place
    path = write_config(tmp_path, downloads, provider="{name: anthropic, model: claude-haiku-4-5}")
    found = organize.preview(path)
    assert found.sent <= found.new and found.sent == 1


def test_manual_runs_are_found_past_many_watch_runs(config_file: Path) -> None:
    from file_librarian import activity
    from file_librarian.db.store import Store
    from file_librarian.models import RunMode

    cfg = load_config(config_file)
    with Store.open(cfg.database) as store:
        before = store.start_run(RunMode.RUN, RunTrigger.MANUAL)
        mine = store.start_run(RunMode.RUN, RunTrigger.MANUAL)
        for _ in range(12):
            store.start_run(RunMode.RUN, RunTrigger.WATCH)
    found = activity.manual_runs_after(cfg, before)
    assert [item.run.id for item in found] == [mine]


def test_what_leaves_is_said_even_when_no_item_goes_to_the_provider(
    tmp_path: Path,
    downloads: Path,
    new_files: list[Path],
    launcher: Launcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    # Every new item is in an input with a fixed category: none is classified, but the
    # filed items' names, tags and descriptions go to a remote embeddings server.
    path = tmp_path / "config.yaml"
    path.write_text(
        f"inputs: [{{path: {json.dumps(str(downloads))}, category: Other}}]\n"
        "provider: {name: anthropic, model: claude-haiku-4-5}\n"
        "search:\n  semantic:\n    enabled: true\n"
        "    base_url: https://embeddings.example/v1\n    model: embed-a\n",
        encoding="utf-8",
    )
    found = organize.preview(path)
    assert found.refusal is None and found.sent == 0 and found.new == 3
    _code, body = organize.confirm_page(path, "token", "", "n" * 22)
    card = text_of(body.decode())
    assert "No new item is sent to be classified, but filing them sends this off the Mac" in card
    assert "the index's names, tags and descriptions, and search queries" in card
    assert "embeddings.example" in card
    assert "to classify, to the Anthropic API" not in card  # nothing goes there
    assert "Send and organize 3 items" in card and "Organize 3 items" not in card
