# 6. No launcher in front of Full Disk Access

- Status: proposed
- Date: 2026-11-30

## Context

The daily run and watch mode are launchd agents that start `flib-python -I -m
file_librarian run …`: flib's own copy of the Python interpreter, signed ad
hoc, so that the Full Disk Access a person may give it does not extend to the
Python other projects use (`scheduler`, `scheduler.homebrew`). But
`flib-python` is a complete interpreter: any program running as that person
can start it with `-c '…'` and use the access. The docs say so. #175 left one
item open: a launcher that can only run flib, so that the grant covers flib
alone.

This ADR answers four questions before anything is built: what macOS ties a
grant to, and so what such a launcher would have to be; what it would close
and what it would leave open; how it would be built without Xcode; and what
updates and migration would cost. Every claim about macOS privacy settings
(TCC) below is marked **documented** (with the source), **observed** (on
macOS 27.2.1, Apple silicon, with the code in
[`prototypes/launcher/`](https://github.com/luizpereiradev/file-librarian/tree/main/prototypes/launcher),
built and run in a throwaway folder, with no LaunchAgent and no privacy
setting changed) or **unverified**. No Full Disk Access grant was given or
checked: that needs System Settings. The last section lists the steps that
would check the unverified claims.

### What a grant attaches to

1. **TCC decides by the *responsible code* of the process that touches a
   file**, not simply by the process. *Documented*, with a caveat: Apple's
   developer support describes the concept and says that "the exact algorithm
   it uses for this is not documented, has changed in the past, and may well
   change in the future" ([forum thread 756510](https://developer.apple.com/forums/thread/756510);
   also [On File System Permissions](https://developer.apple.com/forums/thread/678819)
   and [What is a responsible process?](https://developer.apple.com/forums/thread/731504)).
2. **A program started by launchd from a plain agent is its own responsible
   code**: "if you run the tool as a launchd daemon then launchd is not
   considered the tool's responsible code" (thread 756510). *Documented.* This
   is why flib's agents ask for access as `flib-python`.
3. **A child process is attributed to the app that started it** ("Spawned as
   a child process (a helper tool) by an app: the system treats the app as the
   responsible code", thread 756510). *Documented for apps; unverified for a
   bare executable as the parent.* The menu bar item already relies on the
   same rule the other way round: an action started from the menu runs as a
   child of the applet ([architecture](../architecture.md#the-menu-bar-item-flib-menu)).
4. **Full Disk Access for a bare executable, outside an app bundle, "has never
   actually worked very well"**, and the recommended shape is a tool placed
   inside an app bundle ([forum thread 806187](https://developer.apple.com/forums/thread/806187),
   Apple developer support, November 2025). *Documented.* `flib-python`
   already depends on the bare-executable case.
5. **The identity of an ad hoc signature is its cdhash.** `codesign -d -r-`
   on an ad hoc signed binary prints `designated => cdhash H"…"`, with or
   without `--identifier`: the identifier is a label, the requirement is the
   hash of the code. *Observed.* That TCC stores this requirement with a grant,
   so that any change of bytes needs a new grant, is *unverified* here; it
   matches the advice that a tool needs "a stable code-signing identity.
   Without that, you'll see weird behaviour" (thread 756510), and what the
   docs already tell people after an update ("macOS may ask for access again").
6. **What `exec` and `posix_spawn` do to responsibility** (*observed*, with
   `responsibility_get_pid_responsible_for_pid`, the private call behind
   these numbers):

   | Started as | Responsible pid of the program that runs | Image at that pid |
   | --- | --- | --- |
   | its own responsible process (as launchd starts an agent) | itself | the program |
   | stub that `exec`s the program | the stub's pid, which is now the program | **the program** |
   | stub that `posix_spawn`s the program | the stub | the stub |

7. **Any program of the person can start any executable as its own
   responsible process**: `posix_spawn` with
   `responsibility_spawnattrs_setdisclaim` does it (*observed*, `disclaim.c`),
   and so does a LaunchAgent of its own. So whatever holds the grant can be
   started, with the grant, by every program running as that person. A
   launcher cannot prevent that; it can only limit what a start does.

### The options

**(a) A native launcher that embeds Python.** A small C program linked to
the Python library, which runs `-m file_librarian` with an isolated
configuration (`PyConfig_InitIsolatedConfig`: no `PYTHON*` variable, no user
site, no current folder on the path; `parse_argv = 0`, so its own arguments
are never options for Python) and accepts only the words the agents use. It
must sit in the environment's `bin`, where Python finds the environment's
`pyvenv.cfg`. *Observed* with uv's CPython 3.15.2 (`launcher.c`): it builds
in under a second into 34 KB, runs flib's stand-in with `sys.flags.isolated`
set and the environment's `sys.prefix`, refuses `-c` and other subcommands
(exit 64), and ignores `PYTHONPATH`. The grant would be the launcher's, by
points 1, 2 and 5.

It needs the **hardened runtime**. Linker-signed or plainly ad hoc signed,
the launcher loads a library named in `DYLD_INSERT_LIBRARIES` before its
`main` runs (*observed*, `inject.c`): anyone who starts it chooses its
environment, so that is code inside the process that holds the grant.
With `codesign -o runtime`, dyld ignores those variables (*observed*), but
library validation then refuses the Python library ("mapping process and
mapped file (non-platform) have different Team IDs", *observed*): an ad hoc
signature has no team. The entitlement
`com.apple.security.cs.disable-library-validation` lets it load again with
`DYLD_*` still ignored (*observed*), which every extension module of flib's
dependencies also needs. Whether Full Disk Access is honoured for an ad hoc
binary with the hardened runtime and that entitlement is *unverified*.

**(b) A stub that `exec`s the interpreter.** After `exec` the process is the
interpreter: same pid, same responsible pid, but the code TCC would look at is
the interpreter's (point 6, *observed* for the image; that TCC reads the
image at the time of access rather than at launch is *unverified*, but
`scheduler.homebrew` already avoids Homebrew's `bin/python3.x` because it
re-executes the shared `Python.app`). This option does not help: the grant
would have to go to the interpreter again.

**(c) A stub that `posix_spawn`s the interpreter and waits.** The stub stays
the responsible process of its child (point 6), so by point 3 the grant would
be the stub's while the interpreter, unchanged and unsigned by flib, has none.
It needs no Python headers or library, only a C compiler, and with only
`libSystem` to load it can take the hardened runtime with library validation
on. The child, an ordinary interpreter, gets a fixed environment from the
stub. That a bare executable is honoured as the responsible code of its child
is *unverified* (point 3 is documented for apps).

**(d) Either one inside an app bundle**, as point 4 recommends. It changes
where the grant is listed and how reliably it works, not who can start it.

### What no launcher closes

Whichever option, the grant reaches whatever the launched flib runs, and three
things decide that, all of them writable by every program of the person:

1. **flib's code.** The uv tool environment is in the person's home folder and
   theirs; on Homebrew the prefix belongs to the person who installed it (and
   group `admin`, #178). A `.pth` file planted in `site-packages`, or an
   edited module of flib itself, runs inside the launcher at its next start
   (*observed*, both). `-I` does not stop `.pth` files. Python code carries no
   signature macOS checks. This is #178's gap seen from the same account; a
   launcher neither widens nor narrows it.
2. **flib's configuration.** The agents pass `FLIB_CONFIG`; the file is the
   person's. For `run`, the configuration chooses: the input folders (any
   folder the grant opens), where files are moved (any folder), the provider
   and its `base_url` (where excerpts are sent), and, for the `claude-code`
   provider, `provider.command`: a program flib starts as a child, which by
   point 3 runs with the launcher's grant. So `run` with a changed
   configuration is a way to run any program with the grant, a launcher or
   not.
3. **`check-access --out <path>`** creates or truncates a file at any path,
   with the grant.

The words the agents use are `run --trigger schedule`, `run --trigger watch`
and `check-access --out <file>`; the menu bar item starts flib as a child of
its own applet (its responsible code), not through the agents, and its
Organize now starts the daily agent. An allowlist of those words would shut
out `mcp`, `ui`, `search`, `fix`, `undo`, `reprocess`, `simulate`, `init`
and the rest, but `run` alone is enough, through point 2.

So a launcher turns "run one command" (`flib-python -c …`) into "change one
file of flib's environment or configuration, then start the launcher". That
raises the bar for a program that tries every interpreter it finds; it does
not separate flib from the other programs of the same person, which is what
#175 asks for.

### Building it, if it were built

- **A compiler is not guaranteed.** Homebrew needs the Command Line Tools only
  to build from source; "on Apple Silicon, casks and bottles can be installed
  without developer tools" ([Homebrew's installation page](https://docs.brew.sh/Installation),
  *documented*). `scripts/install.sh` is run from a git clone, so the person
  usually has them, but not necessarily (`git` from elsewhere). And present is
  not enough: on the Mac the prototypes were built on, plain `cc` failed to
  link (Xcode's 26.2 linker given the Command Line Tools' 27.2 SDK, a `.tbd`
  architecture it does not know), the same kind of toolchain mismatch ADR 0004
  met with `swiftc`. A build would check `xcode-select -p` first (the
  `/usr/bin/cc` shim otherwise opens an install dialog), and on any failure
  keep `flib-python` with today's warning, never failing `flib schedule`.
- **uv's Python has what (a) needs.** uv's standalone CPython 3.15.2 ships
  `include/python3.15/Python.h` and `lib/libpython3.15.dylib` (ad hoc,
  linker-signed), while its `bin/python3.15` links no libpython (*observed*).
  The library's install name is an absolute path inside the versioned folder
  (`cpython-3.15.2-…`), so the launcher links that patch release by path.
  Option (c) needs neither.
- **Homebrew.** A bottle cannot carry it: the launcher has to live with the
  environment in `var/flib`, link the framework by its `opt` path and be
  signed on the person's Mac, as `flib-python` is today
  (`scheduler.homebrew._build`). The formula would not change for (c); for
  (a) it would only need the framework's headers, which `python@3.x` ships.
- **Staleness.** (a) is stale after any Python patch upgrade (uv's folder name
  changes; Homebrew's `opt` path does not, but the bytes of a rebuild may) and
  after flib moves; (c) after the interpreter's path changes. `flib schedule
  --refresh` would rebuild it; `interpreter_is_current` would compare a fresh
  build with the installed one, as `homebrew.is_current` does; `flib status`,
  `flib doctor` and the menu bar would say "out of date" through the existing
  `interpreter_current` flag. A rebuild that changes a byte changes the cdhash
  and, by point 5, needs a new grant (*unverified*).
- **A stable identity without a team.** `codesign` accepts an ad hoc
  signature with an explicit `designated => identifier "…"` requirement
  (*observed*). It must not be used: any program can sign itself ad hoc with
  the same identifier, so if TCC honoured that requirement (*unverified*), the
  grant would be anyone's. Only a Developer ID signature gives an identity that
  survives a rebuild without being forgeable; flib is built on the person's
  Mac and has none.
- **Migration.** A person who gave `flib-python` Full Disk Access would see
  the access check fail after `flib schedule --refresh` and be told to add the
  launcher, then to remove `flib-python` from the list (the old grant keeps
  working for anything that starts `flib-python` until removed).

## Decision

**flib does not build a launcher**, and the open item of #175 is closed with
this ADR as its reason. It would cost a compiler at install time (with a
fallback for Macs without one, so two paths to test), the hardened runtime
with library validation turned off, a rebuild and a new grant at each Python
patch release, and a migration for everyone with a grant today, and in
return it would close only `flib-python -c`, not the ways through flib's own
files and configuration above.

The docs keep saying plainly what the grant covers, and now say more: it
reaches any program that can change flib's environment or its configuration,
because a scheduled run starts the programs that configuration names. The
advice stays: grant Full Disk Access only if a scheduled run needs it, and
take it away when it no longer does.

Worth revisiting only together with a change that makes flib's code and
configuration unwritable by the person's other programs (for example an
install owned by root, made with administrator rights, with the
configuration the agents use kept beside it), or a signed and notarized
build of flib. Then option (a), with the hardened runtime, or (c), each
inside an app bundle (point 4), becomes worth building, and a scheduled run
would also have to refuse `provider.command` from a file it does not trust.

## Consequences

- Nothing changes for people using flib: `flib-python` stays, with the same
  warning, now naming the environment and the configuration too.
- No C compiler, Python headers or hardened-runtime entitlements enter flib's
  install, and no second path to test.
- The menu bar item is unaffected: its actions already run as children of the
  applet.
- The prototypes stay in `prototypes/launcher/` for a later attempt.
- What remains open is stated in SECURITY.md's known limits.

### Checking the unverified claims

On a Mac where nothing else depends on the grants used here, with throwaway
binaries built by `prototypes/launcher/measure.sh` copied to a folder of your
own (not a temporary one, so the paths stay), a throwaway LaunchAgent label,
and a test folder inside a protected location (for example a new folder in
`~/Documents`):

1. **Exec versus spawn.** Build `execstub` and `spawnstub` with a target that
   lists the test folder (`/bin/ls <folder>`). Give Full Disk Access to
   `spawnstub` only, start it from a LaunchAgent, and check the child can list
   the folder (claims 3 and option c). Then give it to `execstub` only, do the
   same, and check it cannot (option b).
2. **The launcher.** Build `flib-launcher` with the hardened runtime and
   `disable-library-validation`, give it Full Disk Access, start it from a
   LaunchAgent with a stand-in `file_librarian` that lists the folder: it
   should list it (option a).
3. **A rebuild needs a new grant.** Rebuild the launcher with one changed
   string, sign it the same way, start it again: if it can still list the
   folder, claim 5 is wrong.
4. **An identifier-only requirement.** Sign a different binary ad hoc with
   the launcher's identifier and `designated => identifier "…"`, and check it
   is *not* given the launcher's access.
5. **A child of the launcher.** From the granted launcher, start
   `/bin/ls <folder>` as a child: it should list it (point 2 of "What no
   launcher closes").
6. Remove every grant and the LaunchAgent afterwards (`launchctl bootout
   gui/$(id -u)/<label>`, delete the plist, remove the entries in System
   Settings).
