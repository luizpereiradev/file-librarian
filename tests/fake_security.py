"""A stand-in for /usr/bin/security used by every test (see conftest.py).

Supports the three calls file_librarian.keychain makes, storing items in a
JSON file next to this script's state path (FAKE_KEYCHAIN). Exit code 44
means "not found", as with the real tool.
"""

from __future__ import annotations

import json
import os
import sys


def _save(store: str, items: dict[str, str]) -> None:
    with open(store, "w", encoding="utf-8") as fh:
        json.dump(items, fh)


LOCKED = 36
"""What ``security`` exits with when the keychain is locked and it may not ask
(errSecInteractionNotAllowed, as from a launchd agent): ``FAKE_KEYCHAIN_LOCKED``."""


def main(argv: list[str]) -> int:
    store = os.environ["FAKE_KEYCHAIN"]
    if os.environ.get("FAKE_KEYCHAIN_LOCKED"):
        return LOCKED
    items: dict[str, str] = {}
    if os.path.exists(store):
        with open(store, encoding="utf-8") as fh:
            items = json.load(fh)
    command, args = argv[0], argv[1:]
    opts = {args[i]: args[i + 1] for i in range(len(args) - 1) if args[i] in ("-s", "-a")}
    key = f"{opts.get('-s')}/{opts.get('-a')}"
    valued = {i + 1 for i in range(len(args)) if args[i] in ("-s", "-a")}
    named = [a for i, a in enumerate(args) if i not in valued and not a.startswith("-")]
    if command == "find-generic-password":
        # A keychain named after the options: only that one is searched (this one is
        # the default keychain, at FAKE_KEYCHAIN).
        if key not in items or any(path != store for path in named):
            return 44
        # Like the real tool: the secret only with -w; otherwise its attributes.
        print(
            items[key] if "-w" in args else f'keychain: "fake"\n    "acct"<blob>="{opts.get("-a")}"'
        )
        return 0
    if command == "add-generic-password":
        first, second = sys.stdin.readline().rstrip("\n"), sys.stdin.readline().rstrip("\n")
        if first != second:
            return 1
        items[key] = first
        _save(store, items)
        return 0
    if command == "delete-generic-password":
        if key not in items:
            return 44
        del items[key]
        _save(store, items)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
