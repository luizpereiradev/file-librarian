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
  --require-build-hashes` (the formula from v0.1.0-rc2 on).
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
so use the access you gave it.** flib checks every folder on that path:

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
replace a keg with a doctored copy of the same version. If other people
administer your Mac, install flib with `scripts/install.sh` (its environment
is in your home folder, which only you can write) rather than Homebrew, or do
not give `flib-python` Full Disk Access.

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
