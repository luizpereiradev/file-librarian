# Getting started

From nothing to a daily run in a few minutes. Nothing moves until you say so:
the setup tries flib on *copies* of your files first.

## Requirements

- A Mac with Apple silicon, on the current major release of macOS: the only
  one that gets fixes. (CI runs on macOS 15, and the Homebrew bottles are built
  and tested on macOS 15 and 26, so flib is known to run there.)
- [Homebrew](https://brew.sh); or, from source, git and
  [uv](https://docs.astral.sh/uv/) 0.13 or newer (`brew install uv`), which
  installs Python 3.11+ for you.
- One AI provider, or none ([Providers](providers.md) compares them): an Anthropic API
  key (`anthropic`, the default); [Claude Code](https://code.claude.com)
  logged in to your subscription (`claude-code`, no key);
  [Ollama](https://ollama.com) with a model pulled (`ollama`; with a model on
  this Mac nothing leaves it, while `-cloud` models run at ollama.com); or any
  OpenAI-compatible API (`openai-compat`).

**No key or account?** Choose `by-type` when `flib init` asks which AI
classifies your files (or run `flib init --by-type`). Files are sorted by type
(images, documents, spreadsheets, installers...) and keep their names; no AI
reads them, nothing leaves your Mac and it is free. Automatic runs, the menu bar
item, search and undo work as usual, and
[an AI can be turned on later](providers.md#moving-up-to-an-ai) for better names
and finer categories.

**Only looking?** Choose `demo`. No AI looks at your files and nothing is
sent: every file goes to the catch-all category (`Other`, `Outros`), named by
the date and its own name (`2026-11-01_notes.txt`), so you see how `flib
simulate`, `flib run`, review and `flib undo` work, not how well flib sorts.
`flib run` really moves files. Automatic runs and the menu bar item stay off
in demo mode, and `flib status`, the menu bar and `flib ui` say "demo mode".
To leave it: `flib undo` puts the files back, set up a real AI (`flib init`
again, or the Settings page), then `flib retry` so the next run classifies
those files for real.

## Try it on a demo library

From a clone of the repository (the script is not in the installed package):

```sh
uv sync
uv run python -m scripts.demo /tmp/flib-demo          # --pt-BR for Brazilian Portuguese
uv run python -m scripts.demo /tmp/flib-demo --clean  # remove it
```

It builds, in that folder only, a Downloads folder after a few days of flib:
about 40 invented files of every kind, photos waiting in review, a duplicate,
a credential file left in place, several runs, one fix and one undo. It is
offline and never touches your configuration, index, Keychain or folders. It
prints the commands to explore it, each confined to the demo's own `HOME`:

```sh
HOME="$DEMO_HOME" "$FLIB" status -c "$CFG"
HOME="$DEMO_HOME" "$FLIB" ui -c "$CFG"
```

A different `HOME` does not isolate launchd: never run `flib schedule`,
`flib menu` or their `--remove` with the demo's `HOME`, or they would
replace or remove your real daily run and menu bar item.

## Install

```sh
brew install luizpereiradev/tap/flib
flib init                 # a few questions, a trial on copies of your files, the daily run
flib simulate             # shows what it would do, without moving anything
```

`flib simulate` prints where each file would go, and nothing moves. It does
classify for real: each new file's name, metadata and text excerpt go to your
provider, at a run's cost (nothing with Ollama, `by-type` or demo; the next
run reuses the answers). By default flib also renames files (`Document1.docx`
becomes `2026-11-16_team-meeting-notes.docx`); to sort without renaming, see
[Keeping the original names](configuration.md#keeping-the-original-names).

The Homebrew install is the `flib` command, the [MCP server](mcp.md)
included, in its own environment on Homebrew's Python, with exactly the
dependency versions of the release's `uv.lock`, each package file checked
against its hash (so they went through the
[7-day quarantine](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)),
and the build tools pinned in `build-constraints.txt`. `brew info flib` says
which release the [tap](https://github.com/luizpereiradev/homebrew-tap)
installs. Homebrew pours the environment the tap's CI built or, where there is
none, builds it from PyPI.

The daily run, watch mode and the menu bar item run `flib-python`, which a
Homebrew install keeps in `$(brew --prefix)/var/flib`. Two cautions:

- That folder must be yours. When another administrator account owns the
  Homebrew installation, the daily run, watch mode and menu bar item cannot
  be set up from it: use the install from source.
- `flib-python` loads Python and flib from Homebrew's folders, which every
  administrator account can change, so on a Mac with other administrators
  they can reach the Full Disk Access you give it. `flib schedule`,
  `flib status` and `flib doctor` warn when that is so. The install from
  source keeps what `flib-python` loads in your home folder, but other
  administrators can still change the programs you run: give it Full Disk
  Access only if you trust them
  ([details](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#homebrew-and-other-accounts)).

To update:

```sh
brew upgrade flib
flib schedule --refresh   # re-installs your daily run or watch mode and rebuilds the menu bar item
```

### From source

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh      # the locked dependency versions; asks whether to add the MCP server
flib init
```

It installs exactly the versions of the repository's current `uv.lock`, each
file checked against its hash (first into a throwaway environment, so a
mismatch stops before your installed flib is touched). If it ends saying
`flib` is not on your `PATH`, run the command it prints. To update, `git pull`
and run `./scripts/install.sh` again (it runs `flib schedule --refresh`); not
`uv tool upgrade`, which would leave out flib's dependencies.

Use one of the two installs, not both: the daily run, watch mode and menu bar
item belong to whichever install ran `flib schedule` (or `flib menu`) last,
and `flib status` says when they start another install's flib.

## First run: `flib init`

`flib init` asks for the language, the folder to organize, where organized
files go, the provider and, with `anthropic`, whether to turn on
[vision](configuration.md#images-and-scanned-pdfs-vision). Enter all the way
gives a working setup.

- **Language:** that of the configuration it would replace, else your shell's
  locale (Portuguese gives `pt-BR`, anything else `en`).
- **Categories:** if the folder for organized files already holds folders, it
  offers them as the categories ([Folders you already have](configuration.md#folders-you-already-have)).
- **Provider:** `claude-code` when Claude Code is installed and logged in,
  then `ollama` when Ollama runs on this Mac with a model, otherwise
  `anthropic`, with an offer to store your API key in the Keychain (typed
  hidden). `openai-compat` asks for the URL and the model. `local`
  (`flib init --local`) is the fully local setup
  ([Nothing leaves this Mac](privacy.md#nothing-leaves-this-mac)) and offers
  to install and start Ollama with Homebrew, only if you say yes. `by-type`
  (`flib init --by-type`) uses no AI, and writes one category per type of file
  ([No AI](providers.md#no-ai-by-type)). `demo` is always last.
- **Configuration:** written to `~/.config/file-librarian/config.yaml` (or
  `--config PATH`), readable only by you. An existing one is kept unless you
  confirm (`--force` replaces it).
- **Trial:** your most recent items (30, `--sample N`; `0` skips it) are
  *copied* to a temporary folder and classified there with a throwaway index.
  Before sending, it says what goes where and the cost ("about X, at most
  Y"), and asks, Enter meaning no. A provider on this Mac runs without asking;
  an Ollama cloud model or a `base_url` elsewhere is not on this Mac, so it asks.
  Hidden, sensitive, `never_send`, iCloud-only and large (over 20 MB) items
  are left out. Your folders and index are not touched.
- **Daily run:** once the provider can run, it offers to schedule it: daily,
  [as files arrive](daily-use.md#or-as-files-arrive-watch-mode), or both.

`flib init --yes` takes every default without asking, but skips a trial that
would send files off this Mac and schedules nothing: add `--schedule` and
`--menu` for the daily run and the menu bar item. Without a terminal, the
same holds.

To set it up by hand instead, copy
[config.example.yaml](https://github.com/luizpereiradev/file-librarian/blob/main/config.example.yaml)
to `~/.config/file-librarian/config.yaml`, then:

```sh
flib key set              # stores your API key in the macOS Keychain (anthropic, openai-compat)
flib check-config         # validates the configuration and finds the key
flib simulate             # the plan for your real folder; nothing moves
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
only in your shell into the Keychain, and checks that a *scheduled* process
can read your folders. If macOS blocks it, it names the program to add under
System Settings > Privacy & Security > Full Disk Access: `flib-python`,
flib's own copy of the Python interpreter. The access you grant does not
extend to the Python your other projects run, but `flib-python` is still a
complete interpreter that any program running as you can start, so they can
use that access too, as can any program that changes flib's files, its
configuration or the programs a scheduled run starts (such as `claude`).
Full Disk Access opens every protected folder: grant it
only if the scheduled run needs it, and take it away when you stop using the
schedule. After updating, `flib schedule
--refresh`; macOS may then ask for access again.

If the Mac is asleep at the scheduled time, the run happens on wake. A run
that meets files macOS protects while the Mac is locked waits for the unlock
([details](troubleshooting.md#a-file-is-skipped-as-locked)). Each run writes
a log to `~/Library/Application Support/file-librarian/logs`, ending with its
estimated cost.

## The menu bar item

```sh
flib menu            # put flib in the menu bar; it starts at login
flib menu --remove   # take it away
```

![The four poses in a light and a dark menu bar: busy, trouble, attention,
asleep](images/menu-bar.png)

The cat from flib's icon shows what needs you: carrying a sheet while a run
goes on, ruffled when flib cannot run (no key, no access to a folder),
sitting and looking at you when files wait in review or failed, asleep when
nothing is pending, with a count next to it.

![The menu bar item with its menu open: the state line, the next run, Open
flib, Review, Organize now, Settings and Quit](assets/screenshots/en/menu.webp){ width="420" }

Its menu: a state line ("2 files to review, 1 failed"), the next run, **Open
flib**, **Review (n)**, **Organize now** (what the daily run does; with a run
going on, it says so; in demo mode, a run by hand like `flib run`), **Settings…** and **Quit**. A run that was killed shows
as "The last run did not finish". The menu shows counts only, never a file
name, since anyone can see your menu bar. The item is a tiny app `flib menu`
builds on your Mac with macOS's own tools; it reads a state file flib writes
and runs nothing but flib, with fixed arguments. After **Quit** it stays off
until the next login or `flib menu`.

Actions you take from an interface the menu opened, and **Organize now**
without a daily run, run on behalf of the menu bar app, so macOS may ask once
whether "file-librarian" may access your Downloads folder.

![Every pose at 1x and 2x, in light and dark menu bars](images/menu-poses.png)

## Uninstalling

1. `flib menu --remove` and `flib schedule --remove` (their LaunchAgents stay
   in `~/Library/LaunchAgents` otherwise).
2. `brew uninstall flib` and `rm -rf "$(brew --prefix)/var/flib"`, or, from
   source, `uv tool uninstall file-librarian`.
3. If you gave `flib-python` Full Disk Access, remove it in System Settings.

Your organized files stay where they are. The index and logs are in
`~/Library/Application Support/file-librarian`, the configuration in
`~/.config/file-librarian`, and the Review page's thumbnails in
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian`.

Next: [Daily use](daily-use.md).
