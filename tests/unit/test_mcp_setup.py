"""``flib mcp --print-config``: text to paste into a client, and nothing else."""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from file_librarian import setup_hints
from file_librarian.cli import app


@pytest.fixture
def flib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The running ``flib``: a link in a folder with a space, as Homebrew's is a link."""
    real = tmp_path / "Cellar" / "flib"
    real.parent.mkdir()
    real.write_text("#!/bin/sh\n", encoding="utf-8")
    real.chmod(0o755)
    link = tmp_path / "my bin" / "flib"
    link.parent.mkdir()
    link.symlink_to(real)
    monkeypatch.setattr(sys, "argv", [str(link)])
    monkeypatch.delenv("FLIB_CONFIG", raising=False)
    return link


def printed(client: str, *more: str) -> str:
    result = CliRunner().invoke(app, ["mcp", "--print-config", client, *more])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    return result.stdout


def test_claude_desktop(flib: Path) -> None:
    assert json.loads(printed("claude-desktop")) == {
        "mcpServers": {"file-librarian": {"command": str(flib), "args": ["mcp"]}}
    }


def test_claude_code(flib: Path) -> None:
    assert shlex.split(printed("claude-code")) == [
        "claude", "mcp", "add", "--scope", "user", "file-librarian", "--", str(flib), "mcp",
    ]  # fmt: skip


def test_any_other_client(flib: Path) -> None:
    assert json.loads(printed("generic")) == {"command": str(flib), "args": ["mcp"]}


def test_a_configuration_elsewhere_is_named_by_its_full_path(
    flib: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    given = json.loads(printed("generic", "--config", "my config.yaml"))
    assert given["args"] == ["mcp", "--config", str(Path.cwd() / "my config.yaml")]
    # The client would not have the terminal's $FLIB_CONFIG.
    monkeypatch.setenv("FLIB_CONFIG", "~/other.yaml")
    assert json.loads(printed("generic"))["args"][-1] == str(Path.home() / "other.yaml")


def test_it_writes_no_file(flib: Path) -> None:
    before = sorted(Path.home().rglob("*"))
    for client in ("claude-desktop", "claude-code", "generic"):
        printed(client)
    assert sorted(Path.home().rglob("*")) == before


def test_run_as_a_module_it_names_the_environments_flib(
    flib: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["/x/file_librarian/__main__.py"])
    installed = tmp_path / "env" / "bin" / "flib"
    installed.parent.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "env"))
    result = CliRunner().invoke(app, ["mcp", "--print-config", "generic"])
    assert result.exit_code == 1
    assert "no flib command found" in result.stderr
    installed.symlink_to(flib)
    assert json.loads(printed("generic"))["command"] == str(installed)


def test_without_the_sdk_it_says_how_to_add_it(flib: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_hints, "mcp_installed", lambda: False)
    result = CliRunner().invoke(app, ["mcp", "--print-config", "claude-code"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "the MCP server is optional and is not installed" in result.stderr


def test_an_unknown_client_is_refused(flib: Path) -> None:
    assert CliRunner().invoke(app, ["mcp", "--print-config", "other"]).exit_code == 2
