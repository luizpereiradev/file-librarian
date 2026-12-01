# 7. No self-contained copy of Homebrew's Python for flib-python

- Status: proposed
- Date: 2026-12-01

## Context

On a Homebrew install, `flib-python` (the program a scheduled run starts, and
the one a person may give Full Disk Access) lives in `<prefix>/var/flib` but
loads the Python framework, the standard library and flib's packages through
`<prefix>/opt/python@3.x` and `<prefix>/opt/flib` (`scheduler.homebrew`).
Homebrew makes `var`, `opt`, `Cellar` and other top folders writable by group
`admin`, and `flib-python` is signed ad hoc without the hardened runtime, so it
loads whatever library sits at those paths. On a Mac with **another
administrator account**, that account can change what `flib-python` loads and
use the access given to it. Today flib warns (`flib schedule`, `flib status`,
`flib doctor`) and refuses the worst cases. #178 proposes making the
environment self-contained, in a folder only the person owns
(`~/Library/Application Support/file-librarian/python/`): a copy of the
framework relinked to itself and signed ad hoc, a copy of flib's packages
instead of `flib.pth`, rebuilt after each upgrade.

This is a different boundary from [ADR 0006](0006-full-disk-access-launcher.md).
That ADR is about the person's own programs: anything running as the person can
start `flib-python` or change flib's files and configuration, and no
launcher changes that. This ADR is about **other accounts**, and about one path
only: the group-admin-writable Homebrew folders. Nothing here protects against
the person's own programs.

Claims are marked **observed** (on macOS 27.2.1, Apple silicon, Homebrew 7.0,
`python@3.15` 3.15.2, with the code in
[`prototypes/homebrew-env/`](https://github.com/luizpereiradev/file-librarian/tree/main/prototypes/homebrew-env),
which only reads Homebrew's prefix and cache (Homebrew's Python runs with
`-I -B`, so it writes no bytecode into its keg) and writes and signs only inside
a throwaway folder; this Mac has a single administrator, so nothing was tried
from a second account), **documented** (Homebrew's own documentation, read as
the Markdown sources in the `docs` folder of the Homebrew/brew repository on
the date above: `FAQ.md`, `Installation.md`, `Manpage.md`, `Support-Tiers.md`,
and `install.sh` of the Homebrew/install repository) or
**unverified**. No Full Disk Access grant was given or checked. The last
section lists the steps that would check the unverified claims.

### 1. Copying the framework works

`copy.py` copies `Versions/3.x` (the `Python` library, `Resources` with
`Python.app`, `lib/python3.x` without `test`), follows every library outside
macOS that the copied files load, copies those too, rewrites each load command
to an `@loader_path` name inside the copy and signs every changed file again,
ad hoc, with `/usr/bin/codesign`. The rewrite is done in place, as
`homebrew.relink` already does, so no developer tools are needed: every
`@loader_path` name is shorter than the Homebrew path it replaces
(*observed*: 0 load commands left outside the copy).

**The closure** (*observed*, `otool -L` and `DYLD_PRINT_LIBRARIES`): six
libraries from five other formulae, each the same kind of hole as the
framework itself.

| Library | Formula | Loaded by | Size |
| --- | --- | --- | --- |
| `libcrypto.4.dylib` | `openssl@4` 4.1.0 | `_hashlib`, `_ssl`, `libssl`, OpenSSL's `legacy` provider | 4.9 MB |
| `libssl.4.dylib` | `openssl@4` | `_ssl` | 1.0 MB |
| `libsqlite3.dylib` | `sqlite` 3.54.1 | `_sqlite3` | 1.3 MB |
| `libzstd.1.dylib` | `zstd` 1.6.0 | `_zstd`, `_remote_debugging` | 0.8 MB |
| `libmpdec.4.dylib` | `mpdecimal` 4.0.1 | `_decimal` | 0.2 MB |
| `liblzma.5.dylib` | `xz` 5.8.4 | `_lzma` | 0.2 MB |

`_ctypes`, `readline` and `_curses` use macOS's own `libffi`, `libedit` and
`ncurses`. None of the six loads anything else outside macOS.

**What a copy of the libraries alone would miss** (all *observed*; none of
these is on the path the minimum fix checks today, though each is in a
group-writable Homebrew folder like those it checks):

- **Run-path folders.** 79 of the framework's files carry `<prefix>/lib`
  (group-writable) as an `LC_RPATH`, and `libsqlite3` its own `Cellar` folder.
  Nothing loads through `@rpath`, so a run-path entry is inert today (a
  `dlopen("@rpath/…")` would search there). The copy rewrites them to
  `@loader_path`.
- **ctypes' name lookup is not inert.** Homebrew patches
  `ctypes/macholib/dyld.py` so that its fallback folders start with
  `<prefix>/lib` and `<prefix>/opt/openssl@4/lib`, and its framework fallback
  with `<prefix>/Frameworks`, all group-writable. `ctypes.util.find_library`
  searches them before `/usr/lib`, and flib calls `find_library("c")` in four
  modules (`fsops`, `protection`, `finder_tags`, `extractors.origin`) and loads
  what it returns. Today it returns `/usr/lib/libc.dylib`, because nothing named
  `libc.dylib` is in the prefix; a `libc.dylib` placed in `<prefix>/lib` would be
  loaded into `flib-python` instead. The prototype does not close this: it
  copies the keg's `dyld.py` unchanged (the copy from the bottles keeps the
  unrelocated placeholders there, which name folders relative to the current
  one), and `measure.sh` shows the fallback list and `find_library("c")` without
  changing them. Closing it takes loading the C library by its full path in
  flib's code, whatever is decided here, or a copy that rewrites those lists.
- **OpenSSL's configuration.** `libcrypto` reads `openssl.cnf` from its
  compiled-in `OPENSSLDIR`, `<prefix>/etc/openssl@4`, and `etc` is
  group-writable. With `OPENSSL_CONF` pointing at a file that names a provider
  that does not exist, `ssl.create_default_context()` fails (`import hashlib`
  and a SHA-256 do not): the file is read when a TLS context is made, which
  every HTTPS provider call does. A provider is a library OpenSSL loads into
  the process. The certificates (`cert.pem`, a link to `etc/ca-certificates`)
  are the trust store for those calls. The copy carries an empty
  configuration, the providers folder and the certificates, and its own
  `sitecustomize.py` points `OPENSSL_CONF`, `OPENSSL_MODULES`, `SSL_CERT_FILE`
  and `SSL_CERT_DIR` at them; a bad configuration placed in the copy then makes
  the same call fail, so it is the one read. Environment variables are
  inherited, so programs a run starts (`claude`) would get them too: a real
  build would have to restore them after `ssl` starts, or set them only in the
  agents' plists (the menu bar item starts `flib-python` itself, outside them).
- **Homebrew's `sitecustomize.py`**, imported at every start even with `-I`,
  appends `<prefix>/opt/python-tk@3.x/libexec` and
  `<prefix>/opt/python-gdbm@3.x/libexec` to `sys.path` whenever they exist,
  inside a virtual environment too. `opt` is group-writable, so another
  administrator can create them, and any module flib imports only if present
  would be found there. The copy replaces the file.
- **Bytecode.** The keg holds 290 `__pycache__` files that its bottle does not.
  They are written at run time by any process that runs the keg's Python as
  the person (their dates spread over two weeks, and 55 of the 153 top-level
  standard library modules have none), so the count is a snapshot; bytecode is
  code. The copy leaves them out and lets Python write its own.

**It runs from the copy** (*observed*): with `pyvenv.cfg` `home` inside the
copy, `sys.prefix` is the environment and `sys.base_prefix` the copied
framework; `sysconfig.get_paths()` names only folders inside the copy;
`ssl`, `sqlite3`, `ctypes`, `hashlib`, `lzma`, `zlib`, `decimal` and
`compression.zstd` import, a TLS context is made, `DYLD_PRINT_LIBRARIES` shows
no library loaded from outside the copy and macOS, and `python -v` shows no
module imported from the prefix, also from a folder whose path contains a space.
`_sysconfigdata` still names the prefix; it is read to build extensions, which
flib never does.

**Size and time** (*observed*): 39 MB for the copy (Python library 5.9 MB,
standard library without `test` and bytecode 24.3 MB of which `lib-dynload`
7.9 MB, the six libraries and OpenSSL's provider 8.5 MB, configuration and
certificates 0.2 MB), made in about 1.5 s. flib's own packages are 42 MB
without bytecode in a uv tool install of flib on the same Mac (49 MB in the
issue, with the `mcp` extra the formula installs). So about 80–90 MB per
person, plus the bytecode Python writes on the first runs.

### 2. flib's packages

The formula builds `libexec` with `uv pip install --require-hashes` from the
lock, with the `mcp` extra; PyYAML is built from its sdist without libyaml, so
it links nothing. The lock's packages with compiled code for macOS arm64 that
flib installs are cffi, charset-normalizer, cryptography, jiter, markupsafe,
pydantic-core, PyYAML, rpds-py and watchdog, all from PyPI wheels. Wheels of
the same projects found in uv's cache here (*observed* on those files; their
versions were not matched to the lock) link only macOS's libraries:
cryptography carries its own OpenSSL, cffi uses `/usr/lib/libffi.dylib`. That
the locked versions and the keg's files do the same is *unverified*: flib is
not installed by Homebrew on this Mac. If it holds, copying `site-packages` is
a plain copy (minus `__pycache__`), with no relinking.

### 3. What can be verified, and against what

A byte comparison with the keg at build time proves only that the copy equals
the keg at that moment. A keg altered before the copy is copied as it is.

**Comparing the keg with its bottle** (*observed*, `compare.py`): of the
`python@3.15` keg's files, 3,868 are the bottle's bytes and 97 differ by design,
because Homebrew relocates a bottle when it pours it (prefix placeholders in
Mach-O load commands, run-path folders and text files) and signs the changed
Mach-O files again; the receipt and the bytecode written since (290 files at
the time) exist only in the keg. So the keg cannot be checked against the bottle without undoing the
relocation of those 97 files.

**Building from the bottles instead** works the same (*observed*): Homebrew's
download cache, `~/Library/Caches/Homebrew`, belongs to the person and others
cannot write it; it held the bottle of every formula in the closure
(`python@3.15`, `ca-certificates`, `mpdecimal`, `openssl@4`, `sqlite`, `xz`,
`zstd`), and each tarball's sha256 equals the `bottle_checksum` in Homebrew's
cached formula data (`api/internal/packages.<tag>.jws.json`, in the same
cache). The copy made from the extracted bottles passes every check above. That
makes the copy independent of the kegs: a keg altered before the copy is not
copied. Its limits: the formula data is a signed payload that `brew` checks
when it downloads it (*unverified*: the prototype reads the payload and does
not check the signature); the cache is cleaned of old downloads, and the data
is refreshed and may name a newer bottle than the one installed (both
*unverified*), so there would be a fallback for a missing or mismatched bottle,
and two sources to test. The tap's formula, with flib's own bottle checksum,
is under `<prefix>/Library/Taps`, which only the account that owns the prefix
can write (*observed*: `<prefix>` and `Library` are not group-writable).

### 4. What a copy does not close

1. **The programs the person runs from Homebrew.** `<prefix>/bin`, `sbin`,
   `share`, `opt` and `Cellar` stay writable by group `admin`, without the
   sticky bit (*observed*), so another administrator can replace any program
   there, `bin/brew` and `bin/flib` included. The person runs them more often
   than they type them: Homebrew's installer tells people to add
   `eval "$(<prefix>/bin/brew shellenv)"` to `~/.zprofile` (or the file of
   their shell), so every new Terminal window runs `bin/brew` (*documented*:
   `Installation.md`, `Manpage.md`, `install.sh`), and every `brew services`
   agent starts a program from the prefix at login, with no action at all.
   Whatever runs that way runs as the person, and any program running as the person can start
   `flib-python` with its grant ([ADR 0006](0006-full-disk-access-launcher.md),
   point 7, *observed*) or rewrite the copy, which is the person's own file.
   Homebrew states that it "is designed for one owning account", lists
   "multiple accounts independently modifying the same Homebrew installation"
   as unsupported, and says its installers "make some managed directories
   group-writable for administrators" (*documented*: `FAQ.md`,
   `Support-Tiers.md`). For someone who uses Homebrew, the copy turns "change
   a file under the prefix" into "change a file under the prefix and wait until
   the person next opens a shell that runs `brew shellenv`, runs any program
   from the prefix, or logs in with a `brew services` agent".
2. **An administrator can become root.** An administrator account can run
   `sudo` with its own password, and root can write the person's
   `~/Library/Application Support` (both *unverified* here: no `sudo` was run,
   and `/etc/sudoers` is readable only by root, *observed*). That way asks for
   a password the other administrator knows and leaves a log entry; it is not
   a boundary against an administrator.
3. **The person's own programs** ([ADR 0006](0006-full-disk-access-launcher.md)).

So no file in the person's home is out of reach of another administrator who
means harm; the copy only removes the one way that needs neither a password nor
the person's next shell, Homebrew program or login.

### 5. The options

**(a) The copy from the keg (#178).** Boundary: later changes to the kegs do
not reach `flib-python`; a keg changed before is copied as is; everything in
section 4 stays. Cost: 80–90 MB per person; an estimated 700–900 changed lines
(closure, relink, run-paths, OpenSSL's files and variables, `sitecustomize`,
the package copy, staleness, migration, removal); a rebuild after an upgrade of
any of eight formulae (`python@3.x`, the five above, `ca-certificates`, `flib`).
Between an upgrade and `flib schedule --refresh` the agents keep running the
old copy, which still works but carries the old OpenSSL. A new grant is needed
whenever the interpreter's bytes change, at each Python patch release, as
today; a changed library does not change the interpreter's cdhash, so the
grant would not notice it (*unverified*, ADR 0006 point 5). Failure mode: when
the copy cannot be built, today's `flib-python` and warning.

**(a′) The copy from the cached bottles.** Adds: a keg changed before the copy
is not copied. Costs: tarball extraction, placeholder handling and a fallback
when a bottle is missing or does not match, perhaps 200 more lines; the rest as
(a), and section 4 stays.

**(b) `scripts/install.sh` for the scheduled runs, the CLI from Homebrew.** The
agents would run a uv tool environment in the home folder, on uv's CPython,
whose extension modules (`_ssl`, `_hashlib`, `_sqlite3`, `_lzma`, `_decimal`,
`_zstd`) are built into the interpreter and whose OpenSSL reads
`/private/etc/ssl`, owned by root (*observed*; 81 MB for that Python here).
Boundary: as (a). Cost: two installs of flib that can drift apart, network at
`flib schedule` time (a new behaviour: uv downloads Python and the wheels,
checked against the lock's hashes as [ADR 0003](0003-supply-chain.md)
requires), and the `uv` that runs it is often Homebrew's own, in the same
`bin`.

**(c) uv's standalone CPython, downloaded by flib with a pinned hash.** The
interpreter of (b) without a second install of flib, plus the package copy of
(a). Cost: network at `flib schedule` time, a pinned hash to update in flib for
every Python release, and the most code of all. Boundary: as (a).

**(d) Build or warn only when another administrator exists.**
`dscl . -read /Groups/admin GroupMembership` lists the members (*observed*:
`root` and the person, here). The warning already works this way: it fires
only when another member of the owning group exists. Gating the copy on it
saves disk on single-administrator Macs and changes nothing about what the
copy achieves.

**(e) Keep the warning and the refusals, and state the boundary.** No new
code path, no disk, no migration. The check's list of paths could grow to the
other formulae's libraries, `<prefix>/etc/openssl@x`, `opt/python-tk@3.x`,
`opt/python-gdbm@3.x`, and `<prefix>/lib` and `<prefix>/Frameworks` (run-path
folders, and the first folders ctypes' name lookup searches). On a Mac with another administrator
the warning would not change (`opt`, `Cellar` and `var` are already on the
path, and flagged), but the refusal for folders every account can write would
cover them too.

## Decision

**Proposed: flib does not build a self-contained copy (option e).** Every
option that moves what `flib-python` loads out of the prefix (a, a′, b, c)
costs 80 MB or more per person, a rebuild or a second install to keep up with
upgrades, and a migration of today's grants, and each leaves another
administrator two ways in: the Homebrew programs the person runs (every new
shell and every `brew services` agent among them), and `sudo`. What it closes
is the one way that needs neither, and the person's next shell, Homebrew
program or login opens an equivalent one.

The docs keep the warning and change what they promise: on a Mac with other
administrator accounts, give `flib-python` Full Disk Access only if you trust
those accounts with your own, wherever flib is installed; the install from
source narrows what `flib-python` itself loads, not what the other
administrators can make you run.

Homebrew's own answer is a single owning account: for a non-administrator
owning account whose primary group is `staff`, its installers remove the group
and other write bits from the prefix and cache (*documented*:
`Installation.md`), which already removes the group-admin path this ADR is
about, with or without a copy. Worth revisiting if Homebrew stops making its
folders group-writable for administrators as well, or together with a signed
build of flib that carries its own Python
([ADR 0006](0006-full-disk-access-launcher.md)'s condition).

## Consequences

- Nothing changes for people using flib; no new folder in their home.
- SECURITY.md stops pointing at #178 as the fix ("until the environment is
  self-contained") and states the boundary of section 4, in both languages
  where the getting-started page repeats it.
- flib loads the C library by its full path, in macOS's `/usr/lib`,
  instead of `ctypes.util.find_library("c")` in `fsops`, `protection`,
  `finder_tags` and `extractors.origin`, which closes the name lookup of
  section 1 for every install, whatever is decided here (a separate change).
- Whatever is decided, `homebrew.load_path` gains what `flib-python` reads from
  the prefix and does not list today, so that `exposure` warns about it and
  `prepare` refuses when every account can write it (its own change):
  - `<prefix>/etc/openssl@N`, its lookup and the folders under it: its
    configuration can name a provider library, and it holds the link to the
    certificates;
  - the real folders of each library outside macOS the framework loads: the
    `openssl@N`, `sqlite`, `xz`, `zstd` and `mpdecimal` kegs, with
    OpenSSL's `ossl-modules`;
  - `opt/python-tk@3.x` and `opt/python-gdbm@3.x`, and their kegs when present:
    Homebrew's `sitecustomize.py` adds their `libexec` to `sys.path`, and `-I`
    still imports `sitecustomize`;
  - `<prefix>/lib` and `<prefix>/Frameworks`: run-path folders, and the first
    folders ctypes' name lookup searches.
- The prototypes stay in `prototypes/homebrew-env/` for a later attempt.

### Checking the unverified claims

On a Mac where nothing else depends on the accounts and grants used here.

1. **A changed library does not need a new grant.** Build a copy and keep it
   (`KEEP=~/flib-copy-check ./prototypes/homebrew-env/measure.sh`), give
   `~/flib-copy-check/from-kegs/env/bin/flib-python` Full Disk Access, and run
   it once as a LaunchAgent that lists a protected folder, with the `check`
   helper and `$T` of
   [ADR 0006](0006-full-disk-access-launcher.md#checking-the-reported-and-unverified-claims):
   `check ~/flib-copy-check/from-kegs/env/bin/flib-python -I -c "import os; print(os.listdir('$T'))"`,
   expected to list. Then sign the copy's `framework/Python` (the library every
   start loads) again with another identifier (`codesign --force --sign -
   --identifier io.example.changed …`), which changes its bytes and its cdhash,
   and run the same check: expected to list still, since the grant is the
   interpreter's.
   Remove the grant and the folder.
2. **Another administrator can write Homebrew's folders and the person's.**
   With a second administrator account created for the test, signed in as
   that account: `touch "$(brew --prefix)/opt/.check" && rm "$(brew
   --prefix)/opt/.check"` (expected to work) and
   `sudo touch "/Users/<person>/Library/Application Support/.check"`
   (expected to work after its own password). Delete the file and the account.
3. **The `sitecustomize` path.** Only where `$(brew --prefix)/opt/python-tk@3.15`
   does not exist (otherwise the steps below write into a real keg, and
   removing the folder would delete it). As the second administrator, `mkdir -p
   "$(brew --prefix)/opt/python-tk@3.15/libexec"` and put an `example_check.py`
   in it that prints a line; as the person, `"$(brew --prefix)/var/flib/bin/flib-python"
   -I -c 'import example_check'`: expected to print. Remove
   `$(brew --prefix)/opt/python-tk@3.15`.
4. **Cached bottles.** `brew cleanup --dry-run` lists which cached bottles a
   cleanup would delete; `brew update` followed by the prototype after an
   upgrade is published shows a formula data checksum that no longer matches
   the installed bottle.
5. **The signed formula data.** Read how `brew` verifies
   `packages.<tag>.jws.json` in Homebrew's source before relying on it.
