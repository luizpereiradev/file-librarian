# Security policy

file-librarian moves personal files without supervision and sends excerpts to
an AI provider, so security reports are taken seriously.

## Reporting a vulnerability

Do not open a public issue. Use GitHub's private reporting instead:
[report a vulnerability](https://github.com/luizpereiradev/file-librarian/security/advisories/new)
(**Security → Report a vulnerability** on the repository page).

Please include the version (`flib --version`), your macOS version, and the
steps to reproduce. Leave out real file names, paths and contents; synthetic
examples are enough. The report `flib doctor` writes has names, paths and
secrets replaced already
([docs/troubleshooting.md](docs/troubleshooting.md#the-doctor-report) lists
what is replaced); read it before attaching it. You should get a first answer
within 7 days.

## In scope

- A file deleted or overwritten, or an undo that loses data
- A destination outside the configured category folders (path traversal,
  symlinks, crafted names or model answers)
- File content that makes the model, or an assistant using the MCP server,
  trigger an action it should not (prompt injection)
- Content sent to a provider despite `never_send` or secret detection
- API keys written to logs, the database or the configuration file
- A dependency, GitHub Action or workflow that could run untrusted code or leak a token
- `flib init` running anything other than the command its question named, or
  installing or starting anything without a yes

## Supply chain

Every dependency and GitHub Action can run code on users' machines or in CI,
so they are treated as part of the attack surface:

- **Quarantine.** Releases younger than 7 days are ignored when locking
  (`exclude-newer` in `pyproject.toml`), and Dependabot waits the same 7 days.
- **Locked and hashed.** `uv.lock` pins every artifact by sha256, only PyPI is
  allowed, and CI installs with `uv sync --locked`, which checks every file
  against its hash. The [Homebrew formula](https://github.com/luizpereiradev/homebrew-tap)
  does the same for every runtime package: it installs the `uv.lock` of the
  release it points to (its tarball is pinned by sha256) with
  `uv pip install --require-hashes`, so its versions change only when it
  moves to another release. `scripts/install.sh` does the same (`uv tool
  install` alone checks no hashes, so it installs flib into the tool
  environment and the locked dependencies with `uv pip install
  --require-hashes`, after a check in a throwaway environment).
- **Build tools hashed too.** The build backends `uv.lock` does not cover
  (hatchling for flib; setuptools and Cython for PyYAML's sdist, built where
  it has no wheel) are pinned with hashes in `build-constraints.txt`, compiled
  under the quarantine and checked in CI; `scripts/install.sh` and the
  formula build with `--build-constraints build-constraints.txt
  --require-build-hashes`.
- **Audited.** `uv audit` checks the lock against OSV on every pull request, on
  `main` and weekly; dependency review blocks pull requests that add a
  vulnerable package.
- **Pinned actions.** Workflows reference actions by full commit SHA and are
  linted by zizmor. Every job runs with read-only permissions (`contents:
  read`, or none) except the documentation's deploy job, which runs only on
  `main` after the build and holds `pages: write` and `id-token: write`, the
  two GitHub Pages needs to publish the site; it checks out no code.

These cover flib's own Python packages and CI. They do not cover Ollama or the
models it downloads: flib does not ship or pin them. `flib init --local` can
install Ollama only when you answer yes to a question that names the command,
and only through Homebrew (`brew install --formula ollama`, then, after a
second yes, `brew services start ollama`), run as a fixed command with no
shell; Homebrew's own checks apply to what it installs. With `--yes` or
without a terminal it never installs or starts Ollama. `--yes` also never
sends a file to a remote provider (the trial runs only with a provider on
this Mac), never schedules runs and never adds the menu bar item: `--schedule`
and `--menu` ask for those. The models are downloaded by Ollama, again only
after a yes.

## Homebrew and other accounts

With a Homebrew install, the program a scheduled run starts, `flib-python`
(the one you may give Full Disk Access), is made in `$(brew --prefix)/var/flib`
and loads Homebrew's Python framework, its standard library and flib's
packages from Homebrew's folders. Homebrew makes its top folders (`var`,
`opt`, `Cellar` and others) writable by the `admin` group. On a Mac where you
are the only administrator that is no one else. **On a Mac with other
administrator accounts, any of them can change what `flib-python` loads, and
so use the access you gave it.** flib checks every folder on that path,
including what Python reads from the rest of the prefix: the libraries its
extension modules load (OpenSSL, SQLite and the like, found in their load
commands), OpenSSL's configuration folder in `etc`, its certificates and
providers, the `python-tk` and `python-gdbm` folders Homebrew's
`sitecustomize` adds when they exist, and the prefix's `lib` and
`Frameworks`, which ctypes searches first for a library asked for by name:

- `flib schedule`, `flib schedule --status`, `flib status` and `flib doctor`
  warn when an account other than yours (and root) can change one of them;
- `flib schedule` refuses to build `flib-python` when every account on the Mac
  can write one, and when the Python framework it would load is not the
  installed `python@3.x` of the version flib runs on (Homebrew's receipt in
  its keg, the `opt` link pointing at it);
- anything added next to `flib.pth` in its `site-packages` (another `.pth`, a
  `sitecustomize`) makes it out of date, and `flib schedule --refresh` removes
  it.

The check is not a defence against another administrator: one could still
replace a keg with a doctored copy of the same version, or the programs you
run from Homebrew. If other people administer your Mac, give `flib-python`
Full Disk Access only if you trust them with your own access, however flib is
installed: `scripts/install.sh` keeps what `flib-python` loads in your home
folder, which narrows what they can change, not what they can make you run
([ADR 0007](docs/decisions/0007-homebrew-self-contained-interpreter.md)).

## Known limits

What flib does not protect against, stated plainly:

1. **Full Disk Access given to flib's interpreter covers any code run with
   it.** Any process of yours can start that interpreter with other
   arguments and use the access. It also reaches any process of yours that
   can change flib's environment (its packages are files in your home folder,
   or in Homebrew's) or its configuration, since a scheduled run starts the
   programs the configuration names (`provider.command`) and reads and moves
   the folders it names, and any process that replaces a program a scheduled
   run starts: with the `claude-code` provider and no `provider.command`,
   that is the `claude` found on launchd's `PATH` or in your home folder
   (`~/.local/bin/claude`, `~/.claude/local/claude`). A launcher that runs only flib would not change
   that, so flib does not build one
   ([ADR 0006](docs/decisions/0006-full-disk-access-launcher.md)). On a
   Homebrew install, other accounts in group `admin` can also reach it
   (above); a copy of Python in your own folder would not keep them out, so
   flib does not make one
   ([ADR 0007](docs/decisions/0007-homebrew-self-contained-interpreter.md)).
2. **Content is scanned for secrets only within limits:** 15 seconds per
   file, the first 256,000 characters, a PDF's first 20 pages, 1 MB for a
   file with no reader for its format, and tarballs up to 512 MB. A secret
   further in is not seen, and the file is filed like any other (its content
   is not sent beyond the provider's excerpt). A file flib could not read at
   all goes to the review folder instead of being filed (#175).
3. **Secret detection is pattern-based.** A password written as prose, with
   no separator, or with no digit or symbol, is not caught. The contents of
   `.7z` and `.rar` archives are not inspected (their names are not listed
   either).
4. **The file name, the names inside a folder moved as one item or an
   archive, and the download page's host and path go to the provider** as
   metadata, cleaned of identifiers. They are untrusted text, and the prompt
   says so, but a model can still be swayed by them.
5. **With `mcp.read_only: false`**, an assistant steered by a file's text can
   move and rename files. Every change is journaled and can be undone from
   the terminal.
6. **The Keychain item trusts `/usr/bin/security`**, so any process running
   as you reads the key without a prompt. An attacker already running as you
   is out of scope.
7. **A run can go over `limits.max_cost_usd_per_run` by one file's worst
   case** (the cap is checked before each call, not during it). With
   `openai-compat` and no prices configured, only `limits.max_files_per_run`
   bounds a run.
8. **Input folders that another account owns or can write to** can steer
   what flib reads: flib warns about them (`flib check-config`, `flib
   doctor`, the Settings page), and pins and re-checks the folder it lists,
   but whatever that account puts in the folder is read and sent like your
   own files. flib refuses an input reached through a folder another account
   could replace (owned by it, or in a folder others can write to without the
   sticky bit), and an undo puts an item back only into the very folder it
   came from, through a descriptor of it, across volumes too. On a volume that
   keeps no owners (FAT, exFAT, NTFS, or one mounted ignoring ownership) the
   owner and mode check is not applied, so a folder swapped there is not
   detected; ACLs are not read anywhere.

## Urgent security fixes

The quarantine also delays fixes: a patched release younger than 7 days is
refused, including in Dependabot's security pull requests. When an advisory
cannot wait, a maintainer lets that one package through:

1. Add a temporary exception under `[tool.uv]` in `pyproject.toml`, with the
   advisory ID and a removal date in a comment:

   ```toml
   # GHSA-xxxx-xxxx-xxxx: remove after 2026-11-30
   exclude-newer-package = { <name> = false }
   ```

2. Run `uv lock --upgrade-package <name>`, check that only that package (and
   anything it strictly requires) changed in `uv.lock`, and open a pull request
   citing the advisory.
3. Once the release is older than 7 days, remove the exception in a follow-up
   pull request; `uv lock --check` must still pass.

The full rationale is in [ADR 0003](docs/decisions/0003-supply-chain.md). If
you suspect a compromised dependency, report it privately as above.

## Supported versions

Until v1.0 only the latest release of file-librarian receives fixes, and only
on the current major release of macOS.
