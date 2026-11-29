"""What to tell a person about flib's own installation, which depends on how it was
installed (``scheduler.install_method``): with Homebrew, as a uv tool from a clone
(``scripts/install.sh``), or from a development checkout.

- **The annotated example configuration**, ``config.example.yaml``: the file itself in a
  checkout, else its copy at the tag of the version that runs (the package does not
  ship it), so a Homebrew user is never sent to "the repository".
- **The MCP server** (``flib mcp``): whether its SDK is there, and if not, how this
  install adds it (Homebrew's formula includes it: ``brew reinstall flib``).
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from file_librarian import __version__, scheduler
from file_librarian.i18n import Msg, t

REPOSITORY = "https://github.com/luizpereiradev/file-librarian"
MCP_DOCS = "https://luizpereiradev.github.io/file-librarian/mcp/"
EXAMPLE = "config.example.yaml"
_PRE_RELEASE = re.compile(r"^(\d+\.\d+\.\d+)(?:(a|b|rc)(\d+))?$")


def release_tag(version: str = __version__) -> str | None:
    """The git tag of ``version`` (``0.1.0rc2`` -> ``v0.1.0-rc2``, see docs/releasing.md);
    ``None`` for a version that was never released (a source tree's ``0.0.0``)."""
    found = _PRE_RELEASE.match(version)
    if found is None or version == "0.0.0":
        return None
    core, kind, number = found.groups()
    return f"v{core}-{kind}{number}" if kind else f"v{core}"


def _checkout_example() -> Path | None:
    """``config.example.yaml`` at the root of the checkout flib runs from, if it does."""
    path = Path(__file__).resolve().parents[2] / EXAMPLE
    return path if path.is_file() else None


def example_config() -> str:
    """Where the example configuration with every setting is, for this install: its path
    in a development checkout, else its address at this version's tag."""
    if scheduler.install_method() is None:
        local = _checkout_example()
        if local is not None:
            return str(local)
    return f"{REPOSITORY}/blob/{release_tag() or 'main'}/{EXAMPLE}"


def mcp_installed() -> bool:
    """The MCP SDK is installed: ``flib mcp`` can start (nothing is imported)."""
    try:
        return importlib.util.find_spec("mcp") is not None
    except (ImportError, ValueError):
        return False


def mcp_line() -> Msg:
    """``flib init``'s last line about the MCP server: how to register it when it is
    installed, else how this install adds it."""
    if mcp_installed():
        return t("term.init.mcp_ready", docs=MCP_DOCS)
    return t("term.init.mcp_missing", how=mcp_enable())


def _in_checkout() -> bool:
    """flib runs from a development checkout: its ``pyproject.toml`` and
    ``config.example.yaml`` are next to the package's ``src`` folder. Not an install by
    pip or pipx, which ``install_method`` does not know either."""
    root = Path(__file__).resolve().parents[2]
    return (root / "pyproject.toml").is_file() and _checkout_example() is not None


def mcp_enable() -> Msg:
    """How this install adds the MCP server: a command for the installs flib knows, and
    for any other (pip, pipx) the extra's name and the docs."""
    method = scheduler.install_method()
    if method == "Homebrew":
        return t("term.mcp.enable.homebrew")
    if method == "uv tool":
        return t("term.mcp.enable.uv_tool")
    if _in_checkout():
        return t("term.mcp.enable.development")
    return t("term.mcp.enable.other", docs=MCP_DOCS)
