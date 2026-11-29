"""The list of what is due is gone; what an install from before it left keeps working.

flib once tracked due dates (#91): ``flib due``, Mark paid/done (``flib fix --done``),
reminders in the periodic summary, a Due page, a menu bar pose and entry, an MCP tool.
All of it was removed. What stays: the due date the AI reads in a document, a fact
shown and searched like the others (``flib search --due-before``). These tests pin what
an earlier install meets after the update:

- a configuration with the ``due`` section loads, says once that it no longer does
  anything, and is never rewritten;
- ``flib due`` and ``flib fix --done`` say they were removed (status 1), for scripts;
- a done-mark already in the history is still undone, and is not "the last run";
- a bookmarked Due page is the normal not-found page; nothing posts to it;
- nothing reminds: not ``flib status``, not the summary, not the MCP server.

Organisations are fictitious; amounts and dates are made up.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import Client
from typer.testing import CliRunner

from file_librarian import cli
from file_librarian import status as st
from file_librarian.config import RETIRED_SECTIONS, load_config, parse_config
from file_librarian.doctor import Options, build_report
from file_librarian.mcp_server import INSTRUCTIONS, build_server
from file_librarian.models import Classification
from file_librarian.ui.server import Ui
from tests._helpers import (
    UiClient,
    answer,
    fake_config,
    library,
    old_done_mark,
    organize,
    row_for,
    settled_at,
    write_config,
)

pytestmark = pytest.mark.integration

runner = CliRunner()
HTML = {"Accept": "text/html,application/xhtml+xml"}
EARLIER = """\
due:                         # #91: `flib due`, its line in `flib status`, its reminder
  kinds: [bill, invoice, statement, tax]
  remind: true
  remind_days_before: 3
  done_tag: Paid
"""
"""The ``due`` section ``config.example.yaml`` had before, comments and all."""


def soon(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def bill(issuer: str, due_in: int, amount: str) -> Classification:
    return answer(
        "Finance", kind="bill", issuer=issuer, amount=amount, currency="USD", due_date=soon(due_in)
    )


FILES: dict[str, tuple[bytes, Classification | str]] = {
    "power.txt": (b"power", bill("Northwind Power", 2, "96.74")),
    "water.txt": (b"water", bill("Agua Clara Ltda", -3, "80.06")),
}


@pytest.fixture
def earlier(tmp_path: Path, downloads: Path) -> Path:
    """A configuration file an earlier flib wrote, with its ``due`` section, and the two
    bills above filed with it."""
    path = write_config(tmp_path, downloads, extra=EARLIER)
    organize(downloads, load_config(path), FILES)
    return path


def flib(*args: str) -> Any:
    return runner.invoke(cli.app, list(args))


# --- the configuration -------------------------------------------------------------------


def test_an_earlier_configuration_loads_and_names_what_no_longer_works(earlier: Path) -> None:
    cfg = load_config(earlier)
    assert cfg.retired_options == (
        "due.done_tag",
        "due.kinds",
        "due.remind",
        "due.remind_days_before",
    )
    assert not hasattr(cfg, "due")
    assert "due" not in cfg.model_dump()
    assert cfg.for_watch().retired_options == cfg.retired_options  # kept on a copy
    assert fake_config().retired_options == ()


@pytest.mark.parametrize(
    "section",
    [
        {"remind_days_before": 999, "kinds": ["nonsense"], "done_tag": "", "typo": 1},
        None,
        "anything",
        [],
    ],
)
def test_whatever_the_retired_section_holds_it_never_stops_flib(section: object) -> None:
    """Never validated: a value only an earlier flib understood (or one it would have
    refused) is set aside with the rest."""
    cfg = parse_config({"provider": {"name": "fake", "model": "x"}, "due": section})
    assert cfg.retired_options
    assert all(o == "due" or o.startswith("due.") for o in cfg.retired_options)
    assert RETIRED_SECTIONS == ("due",)


def test_check_config_says_once_per_key_that_it_does_nothing(earlier: Path) -> None:
    before = earlier.read_bytes()
    result = flib("check-config", "-c", str(earlier))
    assert result.exit_code == 0, result.output
    notes = [line for line in result.stderr.splitlines() if "no longer does anything" in line]
    assert len(notes) == 4
    assert notes[0] == (
        "warning: due.done_tag no longer does anything: flib stopped tracking what is due. "
        "It is ignored; you can delete it from the file."
    )
    assert earlier.read_bytes() == before  # said, never rewritten


def test_doctor_lists_the_retired_options(earlier: Path) -> None:
    report = build_report(Options(config_path=earlier))
    assert "valid: yes" in report
    assert "retired option set: due.remind_days_before (no longer does anything)" in report
    assert "due:" not in report.split("Configuration (redacted)", 1)[-1]


def test_a_run_status_and_search_never_touch_the_file(earlier: Path, downloads: Path) -> None:
    before = earlier.read_bytes()
    for args in (("status",), ("search", "power"), ("run",), ("simulate",)):
        result = flib(*args, "-c", str(earlier))
        assert result.exit_code == 0, (args, result.output)
        assert "no longer does anything" not in result.stderr  # only check-config says it
    assert earlier.read_bytes() == before


# --- the command line --------------------------------------------------------------------


@pytest.mark.parametrize(
    "args", [("due",), ("due", "--within", "2w", "--json"), ("due", "--help"), ("due", "-c", "x")]
)
def test_flib_due_says_it_was_removed(args: tuple[str, ...], fake_home: Path) -> None:
    result = flib(*args)
    assert result.exit_code == 1
    assert result.stderr.startswith("error: `flib due` was removed: flib no longer tracks")
    assert "`flib search` (--due-before, --due-after)" in result.stderr
    assert "No such command" not in result.output and result.stdout == ""


def test_flib_due_is_not_offered_any_more(fake_home: Path) -> None:
    listed = flib("--help").stdout
    assert " due " not in listed and "status" in listed
    assert "--done" not in flib("fix", "--help").stdout


@pytest.mark.parametrize("flag", ["--done", "--not-done"])
def test_fix_done_says_it_was_removed_and_changes_nothing(earlier: Path, flag: str) -> None:
    cfg = load_config(earlier)
    power = row_for(cfg, "power.txt")
    result = flib("fix", str(power.current_path), flag, "-c", str(earlier))
    assert result.exit_code == 1
    assert "`flib fix --done` and `--not-done` were removed" in result.stderr
    assert settled_at(cfg, power.id) is None
    assert power.current_path.exists()


def test_status_has_no_due_line_and_its_json_no_due(earlier: Path) -> None:
    shown = flib("status", "-c", str(earlier)).stdout
    assert "Due:" not in shown and "overdue" not in shown and "flib due" not in shown
    data = json.loads(flib("status", "--json", "-c", str(earlier)).stdout)
    assert "due" not in data


def test_the_due_date_stays_a_fact_of_the_file(earlier: Path, downloads: Path) -> None:
    """Read, kept, shown and searched like any other field; never acted upon."""
    found = flib("search", "--due-before", soon(0), "--json", "-c", str(earlier)).stdout
    assert [Path(hit["path"]).name for hit in json.loads(found)] == ["water.txt"]
    shown = flib("search", "power", "-c", str(earlier)).stdout
    assert f"due {soon(2)}" in shown
    summed = flib("search", "--kind", "bill", "--sum", "--by", "issuer", "-c", str(earlier))
    assert "Northwind Power" in summed.stdout and summed.exit_code == 0


# --- a done-mark already in the history ----------------------------------------------------


def test_an_earlier_done_mark_is_undone_and_is_not_the_last_run(earlier: Path) -> None:
    cfg = load_config(earlier)
    power = row_for(cfg, "power.txt")
    old_done_mark(cfg, power.id)
    last = st.collect(cfg).last_run
    assert last is not None and last.files_moved  # still the run that filed the bills
    result = flib("undo", "-c", str(earlier))
    assert result.exit_code == 0, result.output
    assert "1 index change reverted" in result.stdout
    assert settled_at(cfg, power.id) is None
    assert power.current_path.exists()  # undoing a mark moves nothing


# --- nothing reminds -----------------------------------------------------------------------


def calls(log: Path) -> list[list[str]]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_the_summary_never_counts_what_is_due(earlier: Path, fake_osascript: Path) -> None:
    """Bills due tomorrow and overdue, nothing waiting: no summary at all (a due date
    once made one on its own), and the file's ``due.remind: true`` changes nothing."""
    cfg = load_config(earlier)
    assert st.after_scheduled_run(cfg) == []
    assert calls(fake_osascript) == []
    with_review = cfg.model_copy(
        update={"summary": cfg.summary.model_copy(update={"min_age_days": 0})}
    )
    organize(
        Path(cfg.input_paths[0]),
        with_review,
        {"unsure.txt": (b"unsure", answer("Finance", confidence=0.2))},
    )
    lines = st.after_scheduled_run(with_review)
    assert lines == ["Summary: 1 file waits for review. Run `flib status` for details."]
    assert "due" not in calls(fake_osascript)[-1][-2]


def _tools(cfg: Any) -> dict[str, Any]:
    async def main() -> Any:
        async with Client(build_server(cfg), mode="legacy", raise_exceptions=True) as client:
            return (await client.list_tools()).tools

    return {t.name: t for t in anyio.run(main)}


def test_the_mcp_server_has_no_list_due(earlier: Path) -> None:
    tools = _tools(load_config(earlier))
    assert "list_due" not in tools and "summarize_amounts" in tools
    assert "list_due" not in INSTRUCTIONS and "what is due" not in INSTRUCTIONS
    for tool in tools.values():
        assert "list_due" not in (tool.description or ""), tool.name
        assert "paid or done" not in (tool.description or ""), tool.name
    assert "due_date" in json.dumps(tools["get_file"].output_schema)  # a fact of the file


# --- the interface ----------------------------------------------------------------------


@pytest.fixture
def client(loopback_network: None, earlier: Path) -> Any:
    ui = Ui(load_config(earlier), poll_seconds=0.01, config_path=earlier)
    ui.start()
    c = UiClient(ui.port, ui.host_name)
    assert c.launch(ui.launch_url).status == 303
    yield c
    ui.close()


@pytest.mark.parametrize("path", ["/due", "/due?within=2w&all=1", "/due?overdue=1&n=x"])
def test_a_bookmarked_due_page_is_the_normal_not_found_page(client: UiClient, path: str) -> None:
    reply = client.get(path, headers=HTML)
    assert reply.status == 404
    assert "<h1>Page not found</h1>" in reply.text
    assert "There is no page at this address: start again from Status." in reply.text


def test_mark_done_from_an_earlier_page_is_not_found_and_changes_nothing(
    client: UiClient, earlier: Path, downloads: Path
) -> None:
    cfg = load_config(earlier)
    power = row_for(cfg, "power.txt")
    fields = {"csrf": client.csrf(), "id": str(power.id), "pin": "0" * 20, "done": "1"}
    reply = client.post_form("/due/settle", fields, HTML)
    assert reply.status == 404 and "Page not found" in reply.text
    assert settled_at(cfg, power.id) is None
    assert (library(downloads) / "Finance" / "power.txt").exists()


def test_no_page_links_to_due_or_offers_reminders(client: UiClient) -> None:
    for path in ("/status", "/review", "/search", "/activity", "/settings"):
        text = client.get(path).text
        assert 'href="/due' not in text, path
        assert "remind" not in text.casefold(), path
    status = client.get("/status").text
    assert 'id="due-card"' not in status
    script = client.get("/static/status.js").text
    assert "due" not in script and "overdue" not in script


def test_flib_ui_cannot_open_the_due_page(fake_home: Path) -> None:
    result = flib("ui", "--open", "due", "--no-browser")
    assert result.exit_code == 2  # a fixed choice, as an earlier menu bar item may still ask
    assert "'due' is not one of" in result.output
