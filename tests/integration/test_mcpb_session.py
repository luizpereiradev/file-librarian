"""The Claude Desktop bundle end to end: an MCP client, the launcher in Node and the real
``flib mcp``. The launcher is told where flib is, so none installed on the Mac is used."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path

import anyio
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from scripts import mcpb

from file_librarian.db.store import Store
from file_librarian.mcp_server import WRITE_TOOLS
from tests._helpers import fake_config, write_config

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("read_only", [True, False])
def test_the_bundle_offers_what_flibs_configuration_allows(
    downloads: Path, tmp_path: Path, read_only: bool
) -> None:
    node = shutil.which("node")
    if node is None:
        assert "GITHUB_ACTIONS" not in os.environ, "the CI image has no node"
        pytest.skip("needs node")
    Store.open(fake_config(downloads).database).close()
    # Left out when true: read-only is flib's own default, not something the bundle asks for.
    extra = "" if read_only else "mcp: {read_only: false}\n"
    config = write_config(tmp_path, downloads, extra=extra)
    flib = tmp_path / "with space" / "flib"
    flib.parent.mkdir()
    flib.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m file_librarian "$@"\n', encoding="utf-8"
    )
    flib.chmod(0o755)
    launcher = str(mcpb.FILES["server/index.mjs"])
    params = StdioServerParameters(
        command=node,
        args=[launcher, "--flib", str(flib), "--config", str(config)],
        env={**os.environ},
    )

    async def main() -> set[str]:
        async with Client(params, mode="legacy") as client:
            stats = await client.call_tool("get_stats", {})
            assert not stats.is_error
            return {tool.name for tool in (await client.list_tools()).tools}

    offered = anyio.run(main)
    manifest = json.loads(mcpb.FILES["manifest.json"].read_text(encoding="utf-8"))
    listed = {tool["name"] for tool in manifest["tools"]}
    assert offered == (listed if read_only else listed | set(WRITE_TOOLS))
    assert manifest["tools_generated"] is True  # the write tools are not in the manifest
