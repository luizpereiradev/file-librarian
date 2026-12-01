# A self-contained copy of Homebrew's Python (not shipped)

The evidence behind [ADR 0007](../../docs/decisions/0007-homebrew-self-contained-interpreter.md).
`./measure.sh` builds the copy twice in a throwaway folder and prints what each
shows. It only reads Homebrew's prefix and download cache (Homebrew's Python
runs with `-I -B`, so it writes no bytecode into its keg), writes and signs
only inside that folder, installs no LaunchAgent, changes no privacy setting
and uses no network. It needs Homebrew's `python@3.x` and, for the second
build, that formula's bottles still in Homebrew's download cache.

| File | What it shows |
| --- | --- |
| `copy.py` | a framework copied from a keg or from extracted bottles, with every library outside macOS it loads, relinked in place to `@loader_path` names (no developer tools), run-path folders and OpenSSL's files moved inside, Homebrew's `sitecustomize.py` replaced, signed ad hoc, with an environment beside it as flib makes one |
| `compare.py` | how a keg differs from the bottle it was poured from: the files Homebrew relocates, and the bytecode written since |
| `measure.sh` | the closure and sizes, both builds, each cached bottle's sha256 against Homebrew's cached formula data, and what each copy loads and reads when it runs |

`FORMULA=python@3.14`, `PREFIX=/usr/local` and `KEEP=<new folder>` change
what it builds and where; with `KEEP`, the folder is kept for the ADR's manual
checks.

None of this checks a real Full Disk Access grant or a second administrator
account: the ADR lists the steps that would.
