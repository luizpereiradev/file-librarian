"""``flib mcp --print-config``: what an MCP client needs to start this flib's server.

Only text to paste: no client's configuration file is read or written. The command
is the absolute path of the ``flib`` that runs, as it was called (a link is kept:
Homebrew's ``bin/flib`` survives an upgrade, the versioned folder behind it does
not), because clients do not read a shell's ``PATH``.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from enum import StrEnum
from pathlib import Path

from file_librarian.config import CONFIG_ENV_VAR

NAME = "file-librarian"


class Client(StrEnum):
    CLAUDE_DESKTOP = "claude-desktop"
    CLAUDE_CODE = "claude-code"
    GENERIC = "generic"


def program() -> Path | None:
    """The ``flib`` command that runs, else the one of this Python environment
    (``python -m file_librarian``); ``None`` when there is neither."""
    for path in (Path(sys.argv[0]).absolute(), Path(sys.prefix) / "bin" / "flib"):
        if path.name == "flib" and path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def arguments(config: Path | None) -> list[str]:
    """``mcp``, with ``--config`` when the configuration is not the default one: given
    on the command line, or in ``$FLIB_CONFIG``, which the client would not have."""
    if config is None and (override := os.environ.get(CONFIG_ENV_VAR)):
        config = Path(override)
    if config is None:
        return ["mcp"]
    return ["mcp", "--config", str(config.expanduser().absolute())]


def render(client: Client, flib: Path, config: Path | None) -> str:
    """The command to run (Claude Code), the ``mcpServers`` entry (Claude Desktop), or
    the command and arguments alone (any other client)."""
    args = arguments(config)
    if client is Client.CLAUDE_CODE:
        add = ["claude", "mcp", "add", "--scope", "user", NAME, "--", str(flib), *args]
        return shlex.join(add)
    server: dict[str, object] = {"command": str(flib), "args": args}
    shown = {"mcpServers": {NAME: server}} if client is Client.CLAUDE_DESKTOP else server
    return json.dumps(shown, indent=2, ensure_ascii=False)
