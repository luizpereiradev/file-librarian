"""Build ``flib.mcpb``, the bundle that connects Claude Desktop to an installed flib.

    uv run python -m scripts.mcpb                      # dist/flib.mcpb
    uv run python -m scripts.mcpb --out DIR/flib.mcpb

An MCP bundle is a zip with a ``manifest.json``
(https://github.com/modelcontextprotocol/mcpb). This one holds the four files of
``FILES`` and nothing else: a small launcher that starts the ``flib mcp`` already
on the Mac, never a copy of flib or of Python. The same sources give the same bytes:
fixed order, dates and modes, and no compression (its output depends on the zlib
version). Standard library only, no network. The build stops when the manifest does
not carry the version of ``pyproject.toml`` or names a file the bundle lacks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
import zipfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "packaging" / "mcpb"
OUTPUT = REPO / "dist" / "flib.mcpb"
FILES: dict[str, Path] = {
    "manifest.json": SOURCE / "manifest.json",
    "server/index.mjs": SOURCE / "server" / "index.mjs",
    "icon.png": REPO / "src" / "file_librarian" / "assets" / "icon-1024.png",
    "LICENSE": REPO / "LICENSE",
}
"""Everything in the bundle: its name there, and the file of the repository it is."""
EPOCH = (1980, 1, 1, 0, 0, 0)
"""The oldest date a zip can hold, given to every file."""


class BundleError(Exception):
    """The sources do not make a valid bundle."""


def semver(version: str) -> str:
    """``0.1.0rc4`` (PEP 440, ``pyproject.toml``) as the manifest and the release tag
    write it: ``0.1.0-rc4``."""
    found = re.fullmatch(r"(\d+\.\d+\.\d+)(?:(a|b|rc)(\d+))?", version)
    if found is None:
        raise BundleError(f"the project version {version!r} has no form for the manifest")
    core, kind, number = found.groups()
    return f"{core}-{kind}{number}" if kind else core


def project_version() -> str:
    with (REPO / "pyproject.toml").open("rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


def check(manifest: dict[str, Any], version: str) -> None:
    """Raise ``BundleError`` unless ``manifest`` is for ``version`` and what it names is
    in the bundle."""
    wanted = semver(version)
    if manifest["version"] != wanted:
        raise BundleError(
            f"packaging/mcpb/manifest.json has version {manifest['version']!r}, and "
            f"pyproject.toml's is {version!r}: set it to {wanted!r}"
        )
    for name in (manifest["icon"], manifest["server"]["entry_point"]):
        if name not in FILES:
            raise BundleError(f"packaging/mcpb/manifest.json names {name}, not in the bundle")


def build(out: Path) -> str:
    """Write the bundle to ``out`` (replacing it); its sha256."""
    check(json.loads(FILES["manifest.json"].read_text(encoding="utf-8")), project_version())
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as bundle:
        for name, source in FILES.items():
            info = zipfile.ZipInfo(name, EPOCH)
            info.create_system = 3  # Unix, whatever built it: the mode below is read
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, source.read_bytes())
    return hashlib.sha256(out.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.mcpb")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    out: Path = parser.parse_args(argv).out
    try:
        digest = build(out)
    except BundleError as exc:
        parser.exit(1, f"error: {exc}\n")
    print(f"{digest}  {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
