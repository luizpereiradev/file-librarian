"""Compare an installed keg with the bottle it was poured from, file by file.

Run with any Python 3.11+, isolated and without writing bytecode:

    python3 -I -B compare.py BOTTLE_KEG KEG

BOTTLE_KEG is the ``<name>/<version>`` folder of a bottle tarball extracted
into a new, empty folder (``measure.sh`` takes the tarball from Homebrew's
download cache and checks its sha256 first); KEG is
``<prefix>/Cellar/<name>/<version>``. Both are only read.

Homebrew relocates a bottle when it pours it: it replaces placeholders for
the prefix in text files and in Mach-O load commands, then signs changed
Mach-O files again, ad hoc. So the files it relocated differ from the bottle
by design; every other file should be the same bytes. This prints how many
are which, and which kinds of file differ.
"""

from __future__ import annotations

import collections
import sys
from pathlib import Path


def files(root: Path) -> set[Path]:
    return {p.relative_to(root) for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def kind(path: Path) -> str:
    if "__pycache__" in path.parts:
        return "__pycache__"
    if "lib-dynload" in path.parts:
        return "lib-dynload"
    return path.suffix or path.name


def main(bottle: Path, keg: Path) -> None:
    in_bottle, in_keg = files(bottle), files(keg)
    same, differ = [], []
    for rel in sorted(in_bottle & in_keg):
        (same if (bottle / rel).read_bytes() == (keg / rel).read_bytes() else differ).append(rel)
    print(f"same bytes: {len(same)}")
    print(f"differ: {len(differ)}  {collections.Counter(map(kind, differ)).most_common(10)}")
    for rel in differ:
        if kind(rel) not in ("lib-dynload", "__pycache__"):
            print(f"   {rel}")
    only_keg = sorted(in_keg - in_bottle)
    kinds = collections.Counter(map(kind, only_keg)).most_common(6)
    print(f"only in the keg: {len(only_keg)}  {kinds}")
    for rel in only_keg:
        if kind(rel) != "__pycache__":
            print(f"   {rel}")
    print(f"only in the bottle: {len(in_bottle - in_keg)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
