# Getting started

From nothing to a daily run in a few minutes. Nothing moves until you say so:
the setup tries flib on *copies* of your files first.

## Requirements

- A Mac with Apple silicon, on macOS 15 Sequoia or macOS 26 Tahoe: CI tests
  on macOS 15, and the Homebrew bottles are built and tested on both
- [Homebrew](https://brew.sh); or, to install from source, git (the Command
  Line Tools, which macOS offers to install the first time you run `git`) and
  [uv](https://docs.astral.sh/uv/) 0.13 or newer (`brew install uv`), which
  installs Python 3.11+ for you
- One AI provider ([Providers](providers.md) compares them):
    - an Anthropic API key, for the default `anthropic` provider;
    - or [Claude Code](https://code.claude.com) logged in to your Claude
      subscription, for `claude-code` (no key);
    - or [Ollama](https://ollama.com) with a model pulled, for `ollama`
      (with a model on this Mac, nothing leaves it; Ollama's `-cloud` models
      run at ollama.com);
    - or any OpenAI-compatible API, for `openai-compat`.

**No account yet?** Choose `demo` when `flib init` asks which AI classifies
your files ("just try it: no AI and no account"). It writes `provider: {name:
fake, model: offline}` into `~/.config/file-librarian/config.yaml`. No AI looks
at your files and nothing is sent anywhere: every file goes to the catch-all
category (`Other`, `Outros`), named by the date and its own name
(`2026-11-01_notes.txt`), so you see how `flib simulate`, `flib run`, review and
`flib undo` work, not how well flib sorts. `flib run` really moves files there.
In demo mode the daily run and watch mode are paused (an existing schedule logs
one line and does nothing; `flib schedule --remove` removes it), and `flib
init`, `flib schedule` and `flib menu` set up neither them nor the menu bar
item. While it is on, `flib status` starts with "demo mode", the menu bar item
says "Demo mode: automatic runs paused" and every page of `flib ui` shows "Demo
mode".

To leave it, in this order: `flib undo` puts the files back (later runs then
leave them alone); set up a real AI with `flib init` again or on the Settings
page of `flib ui`; then `flib retry`, so the next run classifies those files for
real. Files you keep in `Other` are classified again only by `flib reprocess`.

## Try it on a demo library

Before pointing flib at your own Downloads, you can look around a fictional
one. This needs a clone of the repository and uv: the demo library's script is
not part of the installed package (with Homebrew alone, `demo` in `flib init`
is the way to try it without an account). From a clone:

```sh
uv sync
uv run python -m scripts.demo /tmp/flib-demo          # --pt-BR for Brazilian Portuguese
```

It builds, in that folder only, a developer's Downloads after a few days of
flib: about 40 invented files (screenshots, installers, study PDFs, contracts,
meeting notes, slides and spreadsheets, bills, invoices and receipts in USD and
BRL, photos waiting in review, a duplicate, a credential file left in place),
several daily runs, one fix and one undo. It is offline, uses the `fake` provider, and never touches your
configuration, index, Keychain or folders. It prints the commands to explore
it, each one confined to the demo's own `HOME`:

```sh
HOME="$DEMO_HOME" "$FLIB" status -c "$CFG"
HOME="$DEMO_HOME" "$FLIB" ui -c "$CFG"
```

A different `HOME` does not isolate launchd: its agents belong to your user,
whatever `HOME` says. So never run `flib schedule`, `flib menu` or their
`--remove` with the demo's `HOME`: they would install, replace or remove your
real daily run and menu bar item.

`uv run python -m scripts.demo /tmp/flib-demo --clean` removes it.

## Install

```sh
brew install luizpereiradev/tap/flib
flib init                 # a few questions, a trial on copies of your files, the daily run
flib simulate             # shows what it would do, without moving anything
```

`flib simulate` is the safe first step: it prints where each file would go,
and nothing moves. It does classify for real, though: each new file's name,
metadata and text excerpt go to the provider you configured, and it costs
what a run's classification costs (nothing with Ollama or the offline
provider; a later run reuses those answers). `flib init` asks before it
schedules anything, and `flib init --yes` schedules nothing unless you add
`--schedule`.

By default flib also gives each file a clearer name, such as
`2026-11-16_team-meeting-notes.docx` for `Document1.docx`. To sort files without
renaming them, set `naming.keep_original: true` in the configuration (or
tick **Keep original file names** on the Settings page of `flib ui`):
[Keeping the original names](configuration.md#keeping-the-original-names).

The Homebrew install is the `flib` command in its own environment, on
Homebrew's Python, with:

- the version the [tap's formula](https://github.com/luizpereiradev/homebrew-tap)
  points to: `brew info flib` says which, and its caveats say when it is a
  pre-release;
- exactly the dependency versions in that release's `uv.lock`, every
  package file checked against its sha256 in the lock (so they also went
  through the [7-day quarantine](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)).
  The tools that build flib and PyYAML (hatchling, setuptools, Cython) are
  pinned and hashed in `build-constraints.txt` from v0.1.0-rc2 on (v0.1.0-rc1
  holds them only to the quarantine). The versions change only when
  the formula moves to a new release, not when the repository's lock
  changes. Homebrew pours the environment the tap's CI built (a bottle) or,
  where there is none, builds it on your Mac from PyPI;
- the [MCP server](mcp.md) (`flib mcp`), included.

A daily run, watch mode or the menu bar item run `flib-python`, which a
Homebrew install keeps in `$(brew --prefix)/var/flib`, outside the versioned
folders `brew upgrade` replaces (see [below](#run-it-every-day)). That folder
must be yours: when another administrator account owns the Homebrew
installation, `var` is not writable by you and the daily run, watch mode and
menu bar item cannot be set up from the Homebrew install (use the install
from source). And `flib-python` loads Python and flib's packages from
Homebrew's folders, which Homebrew lets every administrator account change:
on a Mac with other administrators, they can reach the Full Disk Access you
give it. `flib schedule`, `flib status` and `flib doctor` warn when that is
so; then prefer the install from source, which keeps everything in your home
folder ([details](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#homebrew-and-other-accounts)).

To update:

```sh
brew upgrade flib
flib schedule --refresh   # re-installs your daily run or watch mode and rebuilds
                          # the menu bar item; with neither, it does nothing
```

To uninstall, see [Uninstalling](#uninstalling).

### From source

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh      # installs `flib` with the locked dependency versions;
                          # asks whether to add the optional MCP server
flib init
```

This installs what the repository has now: exactly the versions of its
current `uv.lock`, every file checked against its hash (first into a
throwaway environment, so a mismatch stops before your installed flib is
touched), and flib and PyYAML built with the hashed build tools of
`build-constraints.txt`. If it ends saying `flib` is not on your `PATH`, run
the command it prints and open a new terminal. To update, `git pull` and run
`./scripts/install.sh` again: it runs `flib schedule --refresh` for you. Not
`uv tool upgrade`: it would reinstall flib without its dependencies (flib
then says the installation is incomplete; running the script again fixes
it). If the script is interrupted while it replaces the installed flib, it
puts the previous one back.

Use one of the two installs, not both: whichever comes first in your `PATH`
is the `flib` you run, and the daily run, watch mode and menu bar item
belong to whichever install ran `flib schedule` (or `flib menu`) last.
`flib status` says when they start another install's flib.

## First run: `flib init`

`flib init` asks for the language, the folder to organize and where organized
files go, the provider and, with `anthropic`, whether to turn on
[vision](configuration.md#images-and-scanned-pdfs-vision) (default no). Every
question has a default, so pressing Enter all the way gives a working setup.
`flib init --yes` takes them without asking, except the trial with a provider
that is not on this Mac (it sends nothing unasked), the daily run and the menu
bar item: add `--schedule` and `--menu` for those two (they do nothing in demo
mode or before the provider is ready). The same holds without a keyboard to
answer (answers piped in): those two need the flags. Step by step:

- **Language:** the one suggested, and the one `flib init` speaks until you
  answer, is the language of the configuration it would replace, when there is
  one it can read: replacing it never switches your library's folders and
  categories to another language because this shell's locale differs. With no
  configuration, it is the shell's locale (`LANG`): Portuguese gives `pt-BR`,
  anything else `en`.
- **Provider:** `demo` is always listed last: no AI, no account, nothing sent
  ([above](#requirements)). Otherwise `claude-code` when Claude Code is installed and logged in
  (nothing more to set up), then `ollama` when Ollama is running on this Mac
  with a model pulled (it is offered only then, and the trial checks the model
  is there), otherwise `anthropic`, and then it offers to store your API key in
  the Keychain (typed hidden, never shown). `openai-compat` is always offered:
  it asks for the server's URL and the model, and offers to store a key. So
  is `local`, the fully local setup that `flib init --local` goes straight
  to ([Nothing leaves this Mac](privacy.md#nothing-leaves-this-mac)); its
  line says whether Ollama is ready, installed but not running, or not
  installed, and choosing it offers to install and start Ollama with
  Homebrew, only if you say yes. It is never the default.
- **Configuration:** written to `~/.config/file-librarian/config.yaml` (or
  `--config PATH`), readable only by you. If one exists, it is kept unless you
  confirm replacing it (`--force` replaces it without asking).
- **Trial:** your most recent items (30 by default, `--sample N`; `0` skips
  it) are *copied* to a temporary folder and classified there with a
  throwaway index. Before anything is sent it says what `flib simulate` says:
  how many items, what goes to the provider and to whom, the cost estimate
  ("about X, at most Y"), then asks "Send N files to …? [y/N]", where Enter
  means no. With a provider that stays on this Mac (Ollama, demo) it runs
  without asking and ends saying nothing left the Mac. Without a keyboard to
  answer (its input is not a terminal), and with `--yes`, nothing is sent and
  the trial is skipped. You see what would move where, what would go to
  review and what it cost. Nothing in your folders moves, and your real index
  is not touched; the copies are deleted afterwards. Hidden, sensitive,
  `never_send`, iCloud-only and large (over 20 MB) items are left out.
- **Daily run:** once the provider can run, it offers to schedule it, as
  `flib schedule` does, and asks whether to run daily (the default), as files
  arrive ([watch mode](daily-use.md#or-as-files-arrive-watch-mode)) or both.
  With no usable provider yet (no key stored, Ollama not ready) or in demo
  mode, neither the daily run nor the menu bar item is offered, and it says
  so: `flib schedule` and `flib menu` add them later.

To set it up by hand instead:

```sh
mkdir -p ~/.config/file-librarian
cp config.example.yaml ~/.config/file-librarian/config.yaml   # from a clone; or download it
flib key set              # stores your API key in the macOS Keychain (anthropic, openai-compat)
flib check-config         # validates the configuration and finds the key
```

Without a clone, the example is
[config.example.yaml](https://github.com/luizpereiradev/file-librarian/blob/main/config.example.yaml); `flib check-config` without a configuration
names the copy for the version you run.

Then the first run, by hand:

```sh
flib simulate             # the plan for your real folder; nothing moves, files go to the AI to plan
flib run                  # organize now
flib undo                 # changed your mind? revert the whole run
```

## Run it every day

```sh
flib schedule                 # daily at schedule.time (12:30 by default); --at 21:00 to change
flib schedule --status        # when it runs and whether it is active
flib schedule --remove        # stop it
```

`flib schedule` installs a launchd agent, offers to move an API key that is
only in your shell into the Keychain, and then checks that a *scheduled*
process can read your folders. macOS may block background processes from
Downloads; if so, it tells you exactly which program to add under System
Settings > Privacy & Security > Full Disk Access. That program is
`flib-python`, flib's own copy of the Python interpreter (with Homebrew, a
copy of Homebrew's Python interpreter made in `$(brew --prefix)/var/flib`
and signed ad hoc; it runs under its own name, not as Homebrew's shared
Python). Being a separate copy, the access you grant does not extend to the
Python your other projects run. But `flib-python` is still a complete Python
interpreter that any program running as you can start, with any code, so the
access you grant it is available to them too. Full Disk Access opens every
protected folder: grant it only if the scheduled run needs it, and take it
away when you stop using the schedule. After updating Python or flib, `flib schedule --refresh` refreshes it
(`./scripts/install.sh` runs it for you; after `brew upgrade flib`, run it
yourself); macOS may then ask for access again, and the next run says so if
it cannot read a folder (`flib schedule` checks again and names the program
to allow). `flib status` and `flib doctor` say when an installed run starts
a program that is gone or another install's.

If the Mac is asleep at the scheduled time, the run happens on wake. If it
runs while the Mac is locked and skips files that macOS protects until the
unlock, it waits for the unlock and runs once more
([details](troubleshooting.md#a-file-is-skipped-as-locked)). Each run
writes a log to `~/Library/Application Support/file-librarian/logs`, ending
with its estimated provider cost.

Rather run as files arrive? See [watch mode](daily-use.md#or-as-files-arrive-watch-mode).

## The menu bar item

```sh
flib menu            # put flib in the menu bar; it starts at login
flib menu --remove   # take it away
```

![The four poses in a light and a dark menu bar: busy, trouble, attention,
asleep](images/menu-bar.png)

The cat from flib's icon sits in the menu bar, in the pose that says what
needs you: carrying a sheet while a run is going on, ruffled when flib cannot
run (no key, no access to a folder, an index it cannot read), sitting and
looking at you when files wait in review or failed, curled up asleep when
nothing is pending. A small number next to it counts what the pose is about. It follows the menu
bar's light or dark look.

![The menu bar item with its menu open: the state line, the next run, Open
flib, Review, Organize now, Settings and Quit](assets/screenshots/en/menu.webp){ width="420" }

Its menu is short: a line saying how things are ("2 files to review, 1
failed", "Organizing…", "Nothing pending"), when the next run is, **Open
flib** (the interface's Status page), **Review (n)** when there is
something there, **Organize now** (exactly what the daily run does;
with a run going on, it says so and does nothing), **Settings…** and **Quit**.
If a run is killed (a crash, a power cut), the menu says "The last run did
not finish" after three hours, and sooner as soon as you open `flib status`,
the interface or **Organize now**. Each "open" entry is `flib ui --open PAGE`;
when the interface is already open, it goes to that page in it.

The menu shows counts only, never a file name: the menu bar is visible to
anyone looking at your screen, and in screen sharing. The item only reads a
small state file flib writes (when a run starts and ends, after a review,
fix or undo, and when the schedule changes) and runs nothing but
flib itself, with fixed arguments. It is a tiny app built on your Mac by
`flib menu` with tools that ship with macOS (`osacompile`), inside flib's own
environment, like the notifier; nothing is downloaded and nothing needs
Xcode. After **Quit** (or a crash) it stays off until the next login, or
until `flib menu`. `flib status`, `flib doctor` and the interface's
Settings page say whether it is there; after an update, `flib schedule
--refresh` (or `flib menu --refresh`) rebuilds it, and `./scripts/install.sh`
runs that for you. On a Mac where it cannot be built, `flib menu` says why,
and everything else works as before.

Actions you take in an interface the menu opened, and **Organize now**
without a daily run, run on behalf of the menu bar app: macOS may ask once
whether "file-librarian" may access your Downloads folder. **Organize now**
with a daily run installed starts that run, which uses the access you gave
`flib-python`.

![Every pose at 1x and 2x, in light and dark menu bars](images/menu-poses.png)

## Uninstalling

Run `flib menu --remove` first, and `flib schedule --remove`: the menu bar app
lives inside flib's environment, and its LaunchAgent stays in
`~/Library/LaunchAgents` until removed. Left behind, it only fails once at
each login (it never retries), but it is clutter. Then remove flib itself:
`brew uninstall flib` and `rm -rf "$(brew --prefix)/var/flib"` (flib's
interpreter, which Homebrew leaves), or, from source,
`uv tool uninstall file-librarian`. If you gave `flib-python` Full Disk
Access, remove it from that list in System Settings too.
Your organized files stay
where they are; the index and logs are in
`~/Library/Application Support/file-librarian`, the configuration in
`~/.config/file-librarian`, and the Review page's thumbnails in
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian/thumbnails` (one folder per
configuration, in your account's private cache folder; macOS clears it too, and it
holds pictures of files in review only). Remove
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian` to remove them all.

Next: [Daily use](daily-use.md).
