# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **An extension for Claude Desktop.** `flib.mcpb` is an MCP bundle to install
  instead of editing `claude_desktop_config.json`. It holds no copy of flib:
  it finds the one installed by Homebrew or `scripts/install.sh` (or at the
  path in its settings) and starts its `flib mcp`, read-only unless flib's own
  configuration says otherwise. When flib is not installed, it says how to
  install it. Built from the repository with `python -m scripts.mcpb`, always
  to the same bytes.
- **`flib mcp --print-config claude-desktop|claude-code|generic`** prints what
  to paste to connect a client, with the full path of the flib that runs. It
  only prints: no other program's configuration is changed.
- **Files sorted by type, with no AI.** The new provider `by-type` files each
  item into a folder for its type (documents, spreadsheets, presentations,
  images, video, audio, archives, installers, code and data, and `Other` for
  the rest), decided from its extension alone. Names are kept, no description
  is made up, nothing goes to review because no AI looked, no connection is
  opened, and there is no key, account or cost. Unlike demo mode it is a real
  way to use flib: automatic runs, the menu bar item, layouts, `flib fix` and
  `flib undo` work as usual, and files that look like secrets still stay where
  they are. `flib init` offers it beside the AI providers and writes a category
  per type, in English or Portuguese; `--by-type` answers without asking.
  Folders already in the output folder that are a type's category are used for
  it, and with `--categories existing` or `both` the others stay as categories
  beside them. The Settings page offers it too, and `flib status`,
  `flib check-config`, `flib doctor` and **Organize now…** say that nothing
  leaves the Mac; types with no category of their own are listed, and a file
  with neither that nor a catch-all category waits in review. Text in images
  is still recognised on the Mac, for the secret scan. To move up:
  choose an AI, add the categories you want, and `flib reprocess --rename`
  shows the cost and asks before it sends the files already filed.
- **Spotlight finds a filed file by what it is about.** After a move, the
  file's description (the one the index keeps, already through
  `privacy.descriptions`) is written as its Spotlight comment, so typing words
  of it into Spotlight finds a scan saved as `untitled.pdf`. A comment you
  wrote is never changed; flib changes or removes only a comment that is still
  exactly the one it wrote. The comment follows a new description
  (`flib reprocess`, `--scrub-descriptions`), a described file with no
  comment gets one when `flib reprocess` classifies it again (its first
  description, say), and `flib undo` puts back the earlier one, or removes it
  when the file leaves the library, from what the operations journal records
  (migration 0025). Files with no AI description, whose content is withheld
  (sensitive, or `never_send` on their name or a name inside them), or filed
  in demo mode get none, and a file that may no longer carry its description
  loses flib's comment. Like a Finder tag, it is stored on the file and
  travels with it. On by default; with `spotlight.comment: false` flib writes
  no description anywhere, and removes its own comment once the description
  it says changes.
- **Screenshots named by what they show.** An input with a fixed `category`
  can add `name: content`: each file is then named by the AI from the text
  read from it on this Mac (and from the image itself with `vision.enabled`),
  so `Screenshot 2026-12-20 at 14.32.11.png` becomes
  `2026-12-20_login-error-on-the-admin-panel.png`, filed in the input's
  category as before. The AI is offered that category alone and its answer
  cannot change it; the name follows `naming.pattern` with the file's own
  date and the input's layout. It goes through the normal classification, so
  the cost caps, the cache, `never_send`, the secret scan and
  `privacy.descriptions` apply, at one call per file. A file with nothing to
  send (a screen recording, a screenshot with no text while vision is off)
  keeps its name with no call; `naming.keep_original` turns the option off.
  `flib init` asks about it once the screenshots folder is added, saying what
  is sent where and that it costs one call per screenshot (yes by default
  only when the model runs on this Mac, never asked in demo mode);
  `--screenshots original|content` adds the folder and answers without
  asking. `flib check-config`, `flib doctor`, the Settings page and the
  disclosure of **Organize now…** say how such an input's files are named and
  count them among what may be sent. Without the option nothing changes:
  files of a fixed category are filed with no AI call.
- **`flib init` can file into the folders you already have.** When the folder
  for organized files already holds folders (`Contracts`, `Photos`,
  `Manuals`, `Notes`...), it lists them and asks: `existing` makes them the
  categories (plus the catch-all one), `default` keeps flib's own, `both`
  takes the two. A folder that looks like one of flib's categories keeps its
  hint and `rename`; over a library flib already filed (its review folder, or
  folders like its categories) the suggested answer is `both`, so categories
  with no folder yet are kept. Before the answer it says that the names taken
  become category names, sent to the AI with each file it classifies unless
  the AI runs on this Mac. `--categories existing|default|both` answers
  without asking; with `--yes` or without a keyboard, flib's own categories
  are kept, said in one line. Making the list reads only the folders' names
  (one listing, at most 40 offered, no link inside followed, nothing inside
  opened) and sends nothing; other folders get a neutral hint made from their
  name, to improve on the Settings page. A name that cannot be a category (a
  link, too long, invisible or unusual characters, one that looks like flib's
  own folders or like another folder) is listed with the reason and skipped,
  so two spellings of one folder never become two categories. The files
  already in those folders are not read, indexed or moved.
- **Organize now, in the interface.** The Status page of `flib ui` has an
  **Organize now…** button that runs `flib run` without a terminal. Its
  confirmation shows what will happen first: the new items found in the input
  folders, the duplicates, what waits for a later run, what stays where it is
  and why (such as files protected while the Mac is locked), who classifies
  them, and, when the provider is not on this Mac, where each file goes and
  what goes with it (as `flib simulate` says) and the cost cap: nothing is sent
  until **Send and organize** is pressed. The run is `flib run` itself, started
  as a process of its own with the saved configuration only (the form carries a
  token and a pin, nothing that chooses folders, a provider or limits), so it
  keeps the same lock, journal, cost cap, limits and sensitive-file rules, and
  the interface ending never stops it. A page left open while the folders or
  the settings changed is refused as stale; a double click starts one run; a
  run already going on (scheduled, watch, the menu bar, a terminal) or a
  simulation is said, and nothing is started. Status shows the run going on,
  reloading itself without JavaScript, and then what it did, with links to
  Activity and Undo. In English and Brazilian Portuguese.
- **A demo mode in `flib init`, for trying flib without an account.** The
  provider list ends with `demo` ("just try it: no AI and no account, sample
  results"): it writes `provider: {name: fake, model: offline}` and says what
  it does and does not do. No AI looks at the files and nothing is sent; every
  file goes to the catch-all category (`Other`, `Outros`), named by the date and its own name,
  no longer to the last category, which a category added on the Settings page
  would have become. In demo mode the daily run, watch mode and their catch-up
  are paused (one logged line, exit 0; a manual `flib run` works), `flib init`
  says so when a schedule already exists and names `flib schedule --remove`, and
  `flib schedule`, `flib menu` and `flib init` refuse to set up the schedule or
  the menu bar item for demo mode or for a missing Anthropic key. `flib
  status` (first line), the menu bar item ("Demo mode: automatic runs paused") and every page
  of `flib ui` (a "Demo mode" badge linking to Settings) say it is on, so it
  is never left on by mistake. `flib init` again, or Settings, switches to a
  real AI. The demo library script (`scripts/demo.py`) still needs a clone: it
  is not in the package.
- **A new English configuration gets 15 categories,** the same set as
  Portuguese (Taxes, Personal documents, Health, Work, Study, Travel,
  Shopping, Home and vehicles, Video and audio, Code and data, and the five
  before), written out by `flib init`, so study notes no longer go to Other
  and adding a category never drops the others. A configuration without a
  `categories:` key keeps the five English defaults: a library already filed
  sees no change.
- **Sort without renaming: `naming.keep_original`.** With `naming:
  {keep_original: true}` (or **Keep original file names** in the Settings
  page's Categories), every file is filed into its category under the name it
  arrived with: no name from the AI, no date in front, whatever a category's
  or a fixed-category input's `rename` says. Only flib's safety rules (a `:`
  becomes `-`) and a `-2` on a taken name change it; the extension never
  changes. The AI's description and tags are still indexed, so search finds
  the file by what is in it. A name set by hand (`flib fix --name`, Review)
  still wins; `flib reprocess --rename` gives files flib renamed earlier the
  names they arrived with (files an input's `rename: true` renamed too,
  without asking the AI), and `flib undo` reverts it. `flib check-config`
  says when names are kept and warns about an input's `rename: true` it
  overrules. Off by default.
- **Search inside files (opt in: `search.text.enabled`, off by default).**
  `flib search` also matches the words flib read inside each filed file (the
  same text a run already reads to look for secrets), on this Mac, and says
  where: `found in the text: page 4 (and 2 more)`; `--no-text` turns it off for
  one search, and `--json` adds `matched_in`, `text_where` and `text_state`.
  The index keeps no text and no word order: each word of each page is kept
  only as a mark made with a secret key in the Keychain (HMAC-SHA256, cut to 8
  bytes), plus the mark of a plural's singular (so `contrato` and `contratos`
  find each other); no mark is kept for part of a word, so there is no prefix
  search inside files; the
  commonest English and Portuguese words are not kept. What a copy of the
  database alone still shows (counts, words shared between files, the
  commonest words to a frequency analysis) is set out in
  [privacy](docs/privacy.md#search-inside-files). The provider's request is
  byte for byte the same. Files left in place as sensitive, `never_send`, a
  secret in the text and the new `search.text.exclude` and
  `exclude_categories` are never indexed. The new `flib reindex` reads the
  files filed before, on this Mac and with no provider call (resumable;
  `--limit`, `--minutes`, `--no-ocr`, `--simulate`; never a file only in
  iCloud), and `flib reindex --forget-text` deletes the index and its key and
  rebuilds the database file. Each run indexes what it filed and reads older
  files for `search.text.backfill_seconds`; a scheduled run never creates the
  key, and with the Keychain locked it indexes nothing and `flib status` says
  why. `flib inspect`, `flib status`, `flib check-config` and `flib doctor`
  give numbers only. Migration 0024 adds empty tables. The MCP server does not
  use it.
- **The Search page of `flib ui` searches inside files too,** with
  `search.text.enabled` on: the same box, through the same search as `flib
  search` (ranking, exclusions and limits), and each match says where it was
  found ("Found in the name and inside the file (page 3 and 2 more)"), never a
  line of the text, which the index does not hold. A word on too many pages is
  said, as on the command line. The index is opened read-only and the key is
  never created: the page reads it from the Keychain at the first search that
  needs it, only from the default keychain, and keeps it in memory until the
  session ends, the option is turned off or the index is forgotten (a key made
  again since is read at the next search). With the Keychain locked (asked
  first, with no dialog) or the key
  missing, the page searches names, descriptions and tags and says why in one
  line; with the option off it is as before. Totals still add up the matches by
  name, description and tags only.

- **`flib init` offers to install Ollama with Homebrew.** The local setup
  (`flib init --local`, or the `local` answer, whose line now says whether
  Ollama is ready, installed but not running, or not installed) no longer
  stops when Ollama is missing or stopped: with Homebrew on the Mac it offers
  `brew install --formula ollama` and then `brew services start ollama`, each
  after its own question (default no) that says exactly what runs and what a
  service means (running in the background and at login until `brew services
  stop ollama`). It waits for Ollama to answer and goes on to the model
  download. A no, a failure or Ctrl-C says what is left and writes no
  configuration for the local setup; `--yes` and runs without a terminal
  never install or start anything, as before. `flib check-config` points to
  `flib init --local` when the Ollama on this Mac does not answer. With an
  existing configuration, the replace question now comes first. The model
  download question defaults to no.
- **Ollama's default address is `http://127.0.0.1:11434/v1`**, not
  `localhost`, which can resolve to `::1` first, where Ollama does not listen
  by default and another account on the Mac could. Configurations that name
  `localhost` are left as they are; `flib check-config` suggests the change.
- **Install with Homebrew:** `brew install luizpereiradev/tap/flib`
  ([luizpereiradev/homebrew-tap](https://github.com/luizpereiradev/homebrew-tap)).
  The formula installs the release's `uv.lock` exactly, every runtime package
  hash-checked, on Homebrew's Python, with the MCP server included. Installed
  this way, the dedicated interpreter the daily run, watch mode and menu bar
  item start is made outside the keg, in `$(brew --prefix)/var/flib`: a copy
  of Homebrew's real Python interpreter (not its launcher, which re-executes a
  shared one) loading the framework through `opt` and signed ad hoc as
  `io.github.luizpereiradev.file-librarian.python`. It survives `brew upgrade
  flib` and patch upgrades of Python, and the process is that file. `flib
  schedule` and `flib menu` no longer warn that a Homebrew install is a
  development environment, and `flib doctor` says `install: Homebrew`. The
  README and Getting started lead with it; `git clone` + `./scripts/install.sh`
  stays, as the install from source.
- **`scripts/install.sh` checks hashes** (#167): `uv tool install` ignores the
  hashes in the lock's export, so a file added to a locked release on PyPI
  would have been installed. The script now checks every locked file in a
  throwaway environment first, installs flib alone into the tool
  environment (its dependencies overridden away, no index), then the locked
  dependencies with `uv pip install --require-hashes`. The build backends
  are pinned with hashes in the new `build-constraints.txt` (hatchling;
  setuptools and Cython for PyYAML's sdist), used with
  `--require-build-hashes`, and CI checks the file matches
  `build-constraints.in` and runs the real install. Update with the script,
  not `uv tool upgrade`. It now ends with what to do: when its bin folder is
  not on `PATH`, `uv tool update-shell` and a new terminal, then
  `Next: flib init, then flib simulate`.
- **A schedule that cannot run is reported** (#167): when an installed agent
  starts another program than this flib's, or one that is gone (after an
  update, or with flib installed twice), `flib status`, `flib schedule
  --status` and `flib doctor` (`program current: no`) say so with `flib
  schedule --refresh`, the Status page says it cannot run, and the menu bar
  cat shows trouble.
- **`flib retry`**: lets the next run take again files flib otherwise leaves
  alone for good, those `flib undo` (or you) put back in an input folder and
  those that failed `limits.max_attempts` times. It lists them, asks (no by
  default; `--yes` for scripts, refused without a terminal otherwise) and
  changes only the index (`files.retry_requested_at`, migration 0022; a
  failed file gets its attempts back); nothing moves until the next run, which
  `flib undo` reverts as usual. `--simulate` only lists, `PATH...` narrows it;
  a mark applies only to the file at the path it names (a copy put back
  follows its own, and only while or once its original is filed), and a row
  that changed while it asked is never marked.
  `flib undo` now ends by saying the files it put back are left alone and
  naming `flib retry`, and so does the interface's Undo result; `flib status` names it
  next to failures it gave up on.
- **`flib simulate` says what it sends**: before sending, how many new files
  go to which provider and host (their name, size, download date, origin and
  up to `provider.max_chars_per_file` characters of text, and images with
  vision), what the cache answers and the cost, about and at most (every
  answer as long as allowed, every retry billed); on a terminal it
  asks first, no by default, as `flib reprocess` does (`--yes`, or output
  that is not a terminal, sends without asking). It ends by saying nothing
  was moved and what was sent, or that nothing left the Mac with a provider
  on this Mac (an Ollama cloud model is not one).
- **Progress while classifying**: on a terminal, `flib run`, `flib simulate`
  and the `flib init` trial show one line updated in place ("Classifying 3 of
  27: IMG_2041.jpg"); nothing in a log, a pipe or a launchd run.

- **Add the suggested category from Review** (#155): a file in review because
  the AI chose a category that is not set up ("Category not set up: suggested
  Recipes") can be filed there from `flib ui`: "Add Recipes as a category and
  move it there…" (and for a group, all at once) leads to a confirmation page
  that says what is written (the category, with the Settings page's defaults,
  in the configuration file, backed up) and which files move. The name is the
  index's suggestion, never the request's, and a suggestion that would not do
  as a category name is not offered, with why. Undo reverts the move; the
  category stays, linked to Settings.
- **Thumbnails on the Review page** (#155): each file in review shows a small
  picture at its left, an image or the first page of a PDF, so a file
  described as "a photo, possibly of a whiteboard" can be judged without
  pressing Open. Quick Look draws it (`/usr/bin/qlmanage`, no new dependency)
  from a private copy whose SHA-256 must match the index; the server serves
  only a PNG it writes itself (at most 256 pixels a side, no metadata,
  `no-store`) at `GET /review/thumbnail?id=<id>&v=<token>`, never the file's
  bytes. Images whose own headers say a huge size, or none, are refused
  before Quick Look; a slow file is retried and given up after three
  timeouts (for a day), without costing other files theirs. Other types, and
  anything that fails, show a neutral page with the extension. Kept in the
  account's private cache folder, one folder per configuration's index; see the threat model in
  `docs/architecture.md`. The demo's whiteboard photos are now real generated
  pictures, so the screenshots show them.

- **A documentation site, in English and Brazilian Portuguese** (#142):
  <https://luizpereiradev.github.io/file-librarian/> (and `/pt-BR/`), built
  with MkDocs and the Material theme from `docs/` (a `docs` dependency group,
  never installed with flib; ADR 0005). Getting started, daily use, privacy and
  safety, providers, configuration, a CLI reference generated from the command
  line (a test fails when it is out of date), troubleshooting. The README is
  now a one-screen landing page; what it documented moved to the site. CI
  builds both languages in strict mode (`CI passed` requires it), and
  `.github/workflows/docs.yml` deploys `main` to GitHub Pages.
- **A script for the presentation video** (`docs/video-script.md`): seven
  scenes in about 75 seconds, narration in English and Portuguese, recorded on
  the demo library. `scripts.demo --messy` adds a cluttered `before/Downloads`
  folder to film first; flib never reads it.
- **A demo library** (#142): `uv run python -m scripts.demo DIR [--pt-BR]`
  builds, offline and in that folder only, a fictional developer's Downloads
  after a few days of flib (about 40 invented files, backdated runs, a fix, an
  undo, items in review, a few receipts and invoices among others), and prints commands confined to its own
  `HOME`; `--clean` removes it. The site's screenshots
  (`scripts/screenshots.py`, headless Chrome) and terminal samples
  (`scripts/docs_samples.py`) are taken from it.
- **The command line and the notifications speak the configured language** (#141,
  first part). With `language: pt-BR`, these are in Brazilian Portuguese:
  - the periodic summary a scheduled run posts, in the
    configuration's language rather than the environment's;
  - the first notification `flib schedule` posts;
  - `flib status`, `run` and `simulate`, `search` (`--sum` included),
    `fix`, `undo`, `schedule`, `menu`, `ui` and `key`, and their refusals.

  Dates read `25/11/2026`, amounts `R$ 1.234,56`, and table columns line up by
  display width. English is unchanged except for the few words listed under
  Changed.

  A sensitive file's reason is shown in Portuguese too; the index keeps it in
  English. These stay English: `--help`, `--json`, logs, `flib doctor`, the MCP
  server, and what a launchd run prints.

- **`flib init`, `check-config`, `reconcile`, `reprocess` and the configuration's
  refusals speak the configured language** (#141, second part).
  - `flib init` starts in, and suggests for its language question, the
    language of the configuration it would replace (also with `--yes --force`),
    so replacing a configuration never switches a library's folders and
    categories to another language because the shell's locale differs. With no
    configuration it uses the shell's locale, so a Brazilian user's first run
    is in Portuguese. It then follows the answer to its first question.
  - The parser's reasons for refusing a value are in Portuguese, on the command
    line and on the Settings page: flib's own reasons and pydantic's common ones.
    `str(ConfigError)` stays English.
  - Yes/no questions take `s`/`n` in Portuguese.

- **The interface speaks the configured language** (#126): with `language:
  pt-BR`, every page of `flib ui` (including confirmations, outcomes, error
  and ended pages and the handoff page) and the menu bar item's menu and
  state line are in Brazilian Portuguese, with dates as `25/11/2026 22:48`,
  a decimal comma and `R$ 1.234,56`; English stays as it was and is the
  fallback; Portuguese says "nenhum arquivo" rather than "0 arquivo".
  Changing the language on the Settings page switches the interface from the
  next page and rebuilds the menu bar item. A cost cap or a search amount may
  be typed as `3,00` or `3.00`; `1.234` (in pt-BR) is refused as ambiguous
  rather than guessed. One catalogue (`i18n/messages/`), checked
  by tests. Logs and docs stay English.

- **flib in the menu bar** (#116): `flib menu` builds a small AppleScriptObjC
  stay-open applet with `osacompile` (no Xcode, nothing downloaded), signs it
  ad hoc, puts it next to the notifier in flib's environment and starts it
  at login with the LaunchAgent `io.github.luizpereiradev.file-librarian.menu`;
  `--remove`
  takes everything away, `--status` and `flib status`/`flib doctor` say how
  it is, `--refresh` (also run by `flib schedule --refresh` and
  `scripts/install.sh`) rebuilds it when it is out of date, and `flib init`
  offers it. It shows the cat's pose for flib's state (#112) and a count,
  and a short menu: the state in words, the next run, Open flib, Review (n)
  when there is something there, Organize now, Settings… and Quit. flib writes `~/Library/Application Support/file-librarian/menu/state.json`
  (atomic, 0600, counts only, never a file name) whenever the instance lock
  is released (every run, undo, fix, review action, MCP
  write), when a run starts, when the schedule changes and when a run could
  not work; writing never fails or slows a run (one `stat` when the item is
  not installed; no subprocess; a write only when the content changed) and
  then nudges the applet with a distributed notification, which reaches only
  a running applet and can never start one. The file is plain ASCII in one
  flat form, each key once; the applet checks it as a whole and key by key (a
  hostile file can only show the defaults), and a click runs only flib's own
  interpreter, fixed when it was built, with `-I`, the words of one action
  picked by its key inside the script, a fixed minimal environment and
  output to `/dev/null`. Organize now is never greyed out; a "running" left
  by a killed run shows as "The last run did not finish" after three hours,
  and `flib status`, the interface and `flib doctor` (which ask launchd
  anyway) rewrite the state with the live answer. A re-install that launchd
  refuses puts the item that was there back. The agent has no `KeepAlive`: off after Quit or a
  crash until the next login, and nothing respawns if the app is gone. The
  interface's Settings page says whether the item is installed, with the
  command for it. **Organize now** starts the daily agent
  (`launchctl kickstart`) when it is this configuration's, and otherwise runs
  here; with a run going on it does nothing and says so.
- `flib ui --open PAGE` while an interface is already running opens that
  page in it, instead of only saying one runs. The running server records
  its pid and port (`flib-ui.json`, 0600, next to the database) and its
  name in a private record in the account's own temporary folder (#125).
- `flib ui` has a **Settings** page (#117): when to organize (off, daily at
  a time, as files arrive or both, installed in launchd by the same function
  as `flib schedule`), who classifies (a fixed choice among the providers the
  file already allows, never a typed address; the API key only as set or not
  set), vision, OCR and search by meaning, Downloads and the Desktop as input
  folders (from a fixed list, checked again on the server), duplicates,
  categories (add, rename, remove, hint, sub-folders; one that holds files
  is left to `flib reprocess --rename-category` / `--remove-category`, and
  the page says how), the cost caps, the summary notification and the
  language (which never moves the library: what it brought is
  written in the file first). Each section's form carries a pin of the
  file's bytes: a file changed since the page (by hand, another tab) is
  never overwritten. Each change takes the instance lock (a run in progress
  is said, nothing done), is made in the text by the new `config_edit`
  module (only the keys asked for; comments and order kept; checked by
  parsing the result), validated by `parse_config` before anything is
  written, backed up (`config.yaml.backup-<time>`, 0600, the latest 10) and
  written atomically (0600; a file that is a symbolic link is refused).
  **Restore the previous settings** puts the latest backup back after a
  confirmation page. The menu's Settings item is now a link; `flib ui --open
  settings`. `scheduler.install_for` is shared by `flib schedule` and the
  page. Since #130: a field left untouched is never rewritten
  (a multi-line hint is shown, not edited; cost caps keep every digit); what
  changed is said field by field, inside
  the section that was sent, with what was typed kept on a refusal; a section
  index, folded long rules, and a confirmation before removing an input
  folder (whose comment goes with it); a schedule installed for another
  configuration file is never taken over without an explicit tick; commands
  in refusals are shell-quoted and name the file with `-c`; backups are named
  in UTC with a sequence (`<time>Z[-NN]`) and nothing else is ever listed or
  pruned; the file is checked again just before the rename, and hard links
  are refused; the Keychain is asked whether a key exists, never for it;
  `schedule.time` takes ASCII digits only (also in the file); long category
  names wrap on Search.
- `flib ui` has a **Review** page with **Undo** (#115), the first part of the
  interface that moves files. Review lists the files waiting in the review
  folder, by reason and suggested category, the biggest group first; each
  has Accept (its suggestion), another category and/or a new name (`flib
  fix`: flib learns from it), Put back where it was (`flib undo` for that
  file) and Open / Show in Finder. A group with a configured suggestion has
  Accept all, which lists the files first (at most 100) and moves them as one
  run (new `fix.fix_files`) that one Undo reverts. Undo, for a run or a file,
  from Review's outcome or from Activity, shows what it puts back and where
  before it does anything, and refuses what `flib undo` refuses, in its
  words.
  Every action is a POST through the route table (cookie, exact origin,
  CSRF), takes the instance lock for that action (a run in progress is said,
  and nothing is done), names files by index id with a pin of the state the
  page showed (a file changed, undone or handled in another tab since is
  refused, never acted on), and ends in a redirect, so reload, Back and
  Forward never repeat it. Categories come only from the configuration;
  names go through `flib fix`'s sanitiser; nothing is overwritten; sensitive
  files are never listed or acted on. The Status page and the menu link
  Review; `flib ui --open review`. A run's counts after `flib fix` now come
  from its journal.
- Since #115: undoing a `flib fix` now deletes the corrections
  that fix recorded (new column `corrections.operation_id`, migration 0019),
  so an undone fix is never sent to the classifier as an example and never
  hides an older correction; a number added only because a name was taken
  (`a-2.pdf`) is no longer learned as a name; the corrections of one run
  that fixed many files the same way are sent as one example. `flib undo`
  says "moved again since, by run N (undo that first)" instead of blaming a
  move by hand when a later run took the file elsewhere. Recovery no longer
  takes a copy with the same bytes, already at the name a crashed move had
  journaled, for the moved file while the source is still in place. The
  interface's undo pages list what will be skipped and why before anything
  is done, and Activity offers Undo only where something can go back. File
  names are isolated (`<bdi dir="ltr">`), and on a phone the menu wraps
  instead of widening the page.
  The undo pages and `flib undo` now share one judgement of what would be
  skipped and why (`undo.skip_reason`): a file back where a move put it, with
  the same content, can go back whatever moved it in between; a move a
  failure left half-recorded is judged as recovery will leave it; a missing
  original folder outside the library and a file locked right now are said
  before anything is done. Recovery finds a moved file that was saved anew
  (new inode, same bytes) even when a new file took its old name.
- `flib ui` has Search and Activity pages (#114), read-only and
  readable without JavaScript. **Search** is `flib search` in a form:
  category and kind chips, the other filters under "More filters", each
  match with Open and Show in Finder, totals per currency over every match
  as `flib search --sum` adds them up (optionally by issuer, month, year,
  kind or category), and Export CSV. **Activity** lists the runs of the last
  7, 30 or 90 days by day: what each moved where, duplicates set aside,
  moves undone, sensitive files left in place (a count), files skipped while
  the Mac was locked and the wait for the unlock (from the run logs), and
  the cost. `flib ui --open` takes `search` and `activity`. The pages are built on the server with
  every value from the index escaped; search words go in a form body, never
  in the address, so they stay out of the browser's history; sensitive
  files are never listed, only counted; Open and Show in Finder post the
  file's index id and the server checks its real path again (inside the
  library or an input folder, no `..`, no symbolic link) before asking
  macOS; Open takes documents only (an allow-list of extensions without the
  macro-capable `.doc`, `.xls` and `.ppt`; no execute bit; no alias; no
  per-file "Open With" or Finder type/creator picking an app), so an app,
  script, installer or web location gets only Show in Finder; names lose Unicode format characters (no right-to-left
  tricks); the CSV is an attachment of up to 5000 matches whose cells cannot
  run as spreadsheet formulas; a search by meaning waits at most 5 s per socket
  operation for the embeddings server, and falls back to words if its client
  cannot be made; any address choice the page does not offer is 400.
  The Content-Security-Policy now also requires Trusted Types.
  Driven in real browsers before release: every form post (Search, Export,
  Open, Show in Finder and End session, which `flib ui` from #113 had too)
  was refused in Chromium, because `Referrer-Policy: no-referrer` makes a
  browser send `Origin: null`; the policy is now `same-origin`, and a
  headless-Chrome test (`FLIB_TEST_BROWSER=1`, run in CI) drives a whole
  session. Search results survive Back and Forward (post, redirect, get, the
  words never in the address); the "session ended" page keeps its style;
  refusals are pages with the menu and what to do; a window without the
  session is told when it is open elsewhere; another `flib ui`'s handoff
  folder is no longer swept; Status shows review reasons compactly, dates
  and costs as the other pages do; narrow screens get a skip link and
  stronger contrast.
- The cat's poses for the coming menu bar item (#112): four monochrome
  template icons, hand-written SVG in `assets/menu/` (18 pt, black on
  transparent, nothing external), each a silhouette of the app icon's cat:
  carrying a sheet (a run is in progress), ruffled with its back arched (flib cannot run), sitting and looking at you
  (files in review or failed) and curled up asleep (nothing pending).
  `poses.menu_state` picks the pose from `flib status`'s counts in that order
  of priority, with the count the pose is about. `scripts/menu-icons-sheet.js`
  renders them with AppKit into `docs/images/menu-poses.png`. Nothing shows in
  the menu bar yet: that is #116.
- `flib ui`, an early local interface (#113): a web server on 127.0.0.1
  that exists only while in use, with a Status page (the counts of `flib
  status`, light and dark, in the icon's colours) and greyed-out places for
  Review, Search, Activity and Settings. `--open PAGE`, `--no-browser`
  and `--port N`; it ends after `ui.idle_minutes` (default 10) without use,
  with End session, or with Ctrl-C, and one runs at a time. Standard library
  only, pages shipped in the package, no build step and nothing from a CDN.
  The browser gets a single-use token through a handoff file only the user
  can read, in the account's own temporary folder (never on a command line,
  where other accounts could see it); it
  becomes an `HttpOnly`, `SameSite=Strict` session cookie, and "session
  started" is printed. A used token that comes back without the session
  ends the server with a warning. Every request is checked for an exact
  `127.0.0.1` `Host` (DNS rebinding) and origin, every POST route for the
  session cookie and a per-session CSRF token; a strict
  Content-Security-Policy with no inline script, size limits, requests read
  without a thread until they have fully arrived, a deadline for the whole
  request, a thread cap, static files from memory only, and
  error pages that say nothing. docs/architecture.md has the threat model.
- Notifications show as "file-librarian", with flib's own icon, instead of
  Script Editor. `flib schedule` (and `--refresh`, which
  `./scripts/install.sh` runs) builds a tiny notifier app inside flib's own
  environment, next to `flib-python`, with tools that ship with macOS
  (`osacompile`, `sips`, `iconutil`, `codesign`; no Xcode, no new
  dependency), and posts one first notification so macOS asks for
  permission while you are there. The icon (an orange cat shelved between
  book spines; the artwork was AI-generated for this project, and the README
  shows it too) comes from one packaged image, `assets/icon-1024.png`; the app is rebuilt when it, the script or the
  bundle layout change, and `flib schedule --remove` deletes it. The text
  still reaches the app as arguments only. When the app is not built or
  cannot be launched, the notification goes through `osascript` as before;
  `flib status`, `flib status --json` and `flib doctor` say which notifier
  is in use and why.
- A measured, fully local setup (#92). `flib init --local` (and the
  provider `local` in plain `flib init`) checks that Ollama is installed and
  running (explaining `brew install ollama` or the app if not; it never
  installs it), offers to download `gemma4:e4b` and `embeddinggemma` after
  showing their sizes (never with `--yes`), writes `provider: ollama` with
  that model, local OCR, vision off and semantic search on with
  `embeddinggemma`, runs the trial on copies and states the measured
  quality gap. `flib check-config` and `flib doctor` show `fully local:
  yes`, or what leaves the Mac and where to. Four local models were measured
  on the whole `flib eval` corpus in both languages (docs/quality.md, "Local
  models"): `gemma4:e4b` files 92% (`en`) and 97% (`pt-BR`) of items in a
  right category against 99% and 100% for Claude Haiku, sends 7 of 9
  doubtful items to review against 9 of 9, at 21-24 items a minute; README
  has a "Nothing leaves this Mac" section. The `ollama` provider now
  classifies through Ollama's own `/api/chat`: `think: false`,
  `temperature: 0`, a context sized to the request (8192 to 32768 tokens,
  the excerpt cut to fit), the schema as `format`, or in the instructions
  for models that answer "structured output is unavailable" (the MLX builds
  Ollama pulls by default on Apple silicon, with which every request used to
  fail), repair of near-valid JSON, category matching ignoring case and
  accents, one corrective retry, a 300-second default timeout and a clear
  "not pulled" error. `flib eval` reports how answers were obtained
  (`Answers: repaired, retried...`) and `--vision` also sets
  `provider.vision` for `ollama` and `openai-compat`. The hosted providers'
  requests are unchanged.

- Watch mode: organize files as they arrive (#90). `schedule.mode: watch`
  (or `flib schedule --mode watch`) installs a second launchd agent that
  starts flib when an input folder changes (`WatchPaths`; the top level
  only, as macOS does not watch sub-folders), at most once every
  `schedule.watch_min_interval_minutes` (5); `both` keeps the daily run as
  a safety net, and `daily` stays the default. A watch run waits, holding
  no lock, for downloads in progress and files still changing to settle (up
  to `schedule.watch_settle_minutes`, 10), then runs once for everything
  ready: a burst is one run. A start that finds nothing new, such as the
  one flib's own moves cause, exits at once with no run, no AI call and no
  log line; a run going on, another watch run waiting, or an unlock waiter
  alive make it give way quietly (only `flock`s, no process is signalled).
  New per-day cost cap for automatic runs, `limits.max_cost_usd_per_day`
  (three per-run caps by default; `null` turns it off), summed from the
  recorded cost of today's daily and watch runs: once reached they send
  nothing more to the AI until midnight, saying so once in the run log and
  in `flib status`. Runs record the new trigger `watch` (migration 0018).
  `flib schedule --status`, `flib status` and `flib doctor` show the mode,
  the last watch run and today's automatic cost; `flib init` asks the mode
  after offering the schedule; `--refresh` keeps the mode and `--remove`
  removes both agents. A watch run takes an item only once it has been quiet
  for `schedule.watch_quiet_seconds` (300; slow writers pause for more than
  a minute), counts what is new over every ready item and puts new arrivals
  ahead of items left behind (which are tried again the next day), and
  hashes each item once (digests kept by inode, size and mtime, without
  names). Automatic runs wait up to 10 minutes for a run in progress
  instead of failing; a watch run leaves the unlock wait to the daily agent
  when it is installed. `flib status` shows how many items wait and why. For
  a remote provider with unknown prices, `limits.max_files_per_day` (five
  `max_files_per_run`) limits automatic runs instead, with a warning in
  `flib schedule`, `check-config` and `doctor`. Watch runs keep their own run
  logs (`watch-run-*.log`) and `watch.out.log` is trimmed at about 1 MB. A
  stale `WatchPaths` after `inputs` changed is reported everywhere with
  "run `flib schedule --refresh`". The wait for downloads goes on while they
  keep changing (up to 6 h; `watch_settle_minutes` is how long without any
  change before it gives up), and the watch agent also starts every
  `schedule.watch_fallback_minutes` (30; `StartInterval`) for what launchd
  did not report, including files skipped while the Mac was locked.
- More than one inbox, each with its own rules (#89): an entry of `inputs`
  may be a mapping with `path` and `only` (name patterns; everything else is
  left alone), `ignore` (added to the global list, wins over `only`),
  `min_age_days` (an item is taken only once that many days have passed
  since it last changed or arrived in the folder, not since it was last
  opened; younger ones are skipped as `too recent (N days left)`, never an
  error and never waited for), a fixed `category` (no AI call, no cost: the
  name is kept unless `rename: true`, no description or structured fields
  are stored, tags are words of the name; sensitive files still stay put)
  with an optional `layout`, and `folders` and `duplicates` overrides. A
  plain list keeps working unchanged. Inputs that overlap (also through a
  symlink or the `/System/Volumes/Data` spelling), the home folder itself
  and inputs inside `output_root` are rejected at load; `flib check-config`
  prints each input with its effective rules and warns about a fixed
  category without `only`. The index records the input each file was taken
  from and whether a rule filed it (migration 0016): `flib status` counts
  files per input (`<input-N>` in `flib doctor`), and `flib reprocess`
  (`--fill-fields` too) never asks the AI about files filed by rule. One
  input folder that cannot be read is skipped with a warning (and counted
  by `flib status`) instead of stopping the run. `flib init` offers the
  Desktop (documents and images only, `min_age_days: 7`, folders left alone)
  and a screenshots folder used for nothing else (a fixed `Screenshots`
  category by year and month, taking only what macOS names as screenshots
  or screen recordings); both default to no.
- Patterns (`ignore`, `never_send`, `only`) now ignore the Unicode form of a
  name as well as its case, so a decomposed `Relatório.pdf` matches
  `Relatório*`. Office lock files (`~$*`) are always skipped, and names that
  say they hold passwords or recovery material, matched as whole words
  (`password`, `senha`, `contraseña`, `mot de passe`, `Passwort`, `2fa`,
  `recovery codes`, `backup codes`, `seed phrase`, `private key`,
  `bitwarden export`, `logins.csv`...; never an installer), are sensitive:
  never sent, left in place. The index records why a file is sensitive
  (its name or its content); one sensitive by its name alone is looked at
  again once renamed or allowed by the new `sensitive.allow_names`, and
  `flib status --sensitive` lists each file left in place and why.
- Amounts, dates and issuers (#88): the answer also carries what a document
  states, and nothing it does not: its `kind` (bill, receipt, invoice,
  statement, contract, payslip, tax, ticket, policy, report, form, letter,
  manual, other), `issuer`, `amount` with its ISO 4217 `currency`, document
  and `due_date`, and the `period` it refers to (prompt version 7). Values
  are read tolerantly (`1.234,56` and `1,234.56`, `R$`, `€`, dates with
  `/`); one that cannot be read is dropped, never the whole answer, and an
  amount that looks like a document or account number is never kept. They
  are stored in typed columns (the amount in cents; migration 0015) and
  journaled like the rest of the answer. `flib search` filters by
  `--issuer` (case, accents and legal forms ignored), `--kind`,
  `--min-amount`/`--max-amount`, `--currency`, `--due-before`/`--due-after`
  and `--period 2026` or `2026-09`, shows the fields with each result, and
  `--sum [--by issuer|month|year|kind|category]` adds up amounts per
  currency: "what did I pay to Power Co in 2026?" is `flib search --issuer
  "Power Co" --period 2026 --sum`. The MCP server's `search_files` takes the
  same filters, every file carries its fields, and a new read-only
  `summarize_amounts` tool gives the totals. `flib inspect` shows the
  fields; `flib reprocess --fill-fields` asks only for the fields of files
  filed before them, after showing the cost, and records them in one run
  `flib undo` reverts. `flib eval` scores each field (precision, recall,
  values given where the gold has none); see
  [docs/quality.md](docs/quality.md) for the baseline.
- Sub-folders inside a category (#86): an optional `layout` per category,
  with `{year}`, `{month}` and `{issuer}` (`"{year}"`, `"{issuer}/{year}"`...,
  up to three levels, validated at load). The year and month come from the
  document's date, else the download date, else the day filed; the issuer is
  a new field of the answer (the prompt asks for an organisation, not a
  private person; one holding an identifier is dropped), stored in the index
  with the document date and with the date the file's year and month were
  taken from, kept from then on so a change of file metadata (a copy to
  another disk, a time zone) never moves a file (migration 0014; prompt
  version 6). Issuer folders are stable: a name is matched with the folders
  already there ignoring case, accents, punctuation, `.com` and unambiguous
  legal forms (`Inc`, `Ltd`, `LLC`, `S.A.`, a trailing `SA`...), then by a
  conservative similarity (a doubled or swapped letter, never a digit, a
  plural, a different letter or word), and reuses its exact spelling across
  sibling year folders. An unknown value
  stops at the deepest folder known; a folder that cannot take a file sends
  it to the category's top, never failing it.
  `flib reprocess --apply-layout [--category NAME] [--ask-issuer]` moves
  organized files into their layout from what the index stores, as one run
  `flib undo` reverts; files you placed yourself stay, and values taken
  from the cache are written to the index with the run. `flib fix
  --name` now renames a file inside its sub-folder instead of moving it to
  the category's top folder.
- Local OCR (RF-26 done): the text in screenshots, photographed documents and
  scanned PDFs (first `ocr.max_pages`, 3) is recognised on the Mac with
  macOS's Vision framework, through a small `osascript` helper (no install,
  no network, works from the scheduled run). It is then the file's text: the
  secret scan sees it (a screenshot of a key makes the file sensitive),
  `never_send` and `max_chars_per_file` apply, every provider gets it and
  the file can be renamed. Photos with less than `ocr.min_chars` (40) go to
  vision when it is on, else are classified from metadata. A scanned PDF,
  or an image that is clearly a document (at least 10 lines and 300 letters
  and digits covering a fifth of it, from the helper's line boxes), sends its
  text only; with vision on, any other image with words in it (a flyer, a
  meme, a chat screenshot, a photo with a caption) sends the image and its
  text, so pictures that contain words are no longer sent to review for
  lack of context (#100). With vision off, or a provider that reads no
  images, the model is told the text was found in a picture, with its size,
  lines and how much of it is text (prompt version 8). `ocr.enabled`
  (on), `ocr.languages` (from `language`); `flib check-config` and `flib
  doctor` say whether OCR works, `flib inspect` whether a file's text came
  from it.
- `flib eval` measures classification quality on a public, synthetic corpus of
  160 downloads (formats flib reads, English and Portuguese, both locales'
  categories, generic and descriptive names, near-identical documents, items for
  review, credential files) with gold labels in
  `src/file_librarian/evals/gold.json`. It runs the real pipeline in simulate
  mode in a temporary folder with a throwaway database, never reading your
  configuration, library or cache, and reports category accuracy (overall,
  per category, common mistakes), review rate, name-kept precision and recall,
  sensitive items withheld (it fails if one is ever sent), items per minute,
  tokens and cost. It asks before spending with a paid provider and honours
  `--max-cost`; `--json`, `--out` and `--compare` save and compare runs.
  Six images with text in them, drawn by code (a flyer, a chat screenshot, a
  meme, a photo with a caption, a photographed receipt, a scanned page),
  come with the text macOS recognised in them, recorded, so a run scores the
  same everywhere; `--vision`, `--no-ocr` and `--case image-text` measure
  them, and the report counts how many went to review and how each was sent.
  Baselines for `claude-haiku-5-5` are in [docs/quality.md](docs/quality.md).

**Setup and scheduling**

- `flib init`, a guided first run: language, folders, provider (Claude Code if
  logged in, else Ollama if running, else `anthropic`), vision and API key. It
  writes a commented configuration (`--force` replaces one), simulates a run on
  copies of your `--sample N` latest items (30) and offers to schedule.
- `flib schedule` installs a launchd agent for a daily `flib run` at
  `schedule.time` (12:30) or `--at HH:MM`; `--status`, `--remove`, `--refresh`.
  It checks folder access as launchd will and offers to store the API key in
  the Keychain. If a run skipped files macOS protects while the Mac is locked,
  it runs once more after the unlock (`schedule.wait_for_unlock_hours`, 8).
- `scripts/install.sh` installs `flib` pinned to `uv.lock` (`--with-mcp`).
  Configuration (`config.example.yaml`) needs only `provider.model`;
  `language: en` or `pt-BR` (15 default categories); `flib check-config`
  validates it.

**Organizing: scan, extract, classify, plan, move, undo**

- The scanner reads each input's top level, skips hidden, empty, in-progress
  and `ignore`d items, waits until items are stable, treats sub-folders and
  bundles as one unit and caps runs at `limits.max_files_per_run`. `flib run`
  and `simulate` say what was left alone and why (e.g. `unreadable: EPERM`).
  iCloud-only files are never downloaded, only skipped until they are local;
  files macOS protects while the Mac is locked are skipped as `locked`.
- Extractors: plain text, Markdown, CSV, JSON, YAML, HTML and code; DOCX,
  XLSX, PPTX; PDF text (first 20 pages); ZIP/TAR name listings; folder and
  `.app` listings; `.eml` (senders and recipients reduced to names and
  domains). Damaged or encrypted files fall back to metadata and never stop
  a run.
- The classifier honours `never_send`, retries transient errors and stops at
  `limits.max_cost_usd_per_run` (US$ 1; the rest wait). Answers are cached 7
  days, so `flib run` right after `flib simulate` costs nothing.
- The planner only targets configured folders under `output_root`; unknown
  categories and low confidence (`limits.confidence_threshold`) go to the
  review folder, with the reason recorded (`low_confidence`,
  `unknown_category`, `category_removed`, `moved_by_hand`).
- Every move is journaled first, never overwrites and is finished after a
  crash. `flib undo` (last run, `--run N`, `--file PATH`) checks content first.
  Moves to another volume are copied, verified, then the source removed
  (exFAT/FAT destinations refused). Filed items get their category as a
  Finder tag (`finder_tags.enabled`); undo removes only that tag.
- A log per run (newest 100 kept); `flib inspect` shows what flib reads.

**Names**

- Names follow `naming.pattern` (`{date}_{subject}`), keep the extension and
  get `-N` on collisions. Files are renamed only when the model read their
  content; folder units and `rename: false` categories keep their names. A
  descriptive original name is kept (rebuilt with flib's rules) rather than
  replaced by a vaguer one; `flib simulate` marks "original name kept". It
  is kept whatever its language and never translated, informal or
  abbreviated names count as descriptive, and only generic names or names
  the content contradicts are replaced; the proposed subject no longer
  appends the issuer or other fields to a good name (#97, prompt version 8).

**Duplicates**

- A file with the same content as one filed in the same run or still in the
  library goes to `_Duplicates` (`_Duplicados` in pt-BR) under `output_root`,
  never deleted and with no provider call; `duplicates: leave` keeps it in
  place, `duplicates_folder` renames it. A name without a copy suffix wins.
  If the filed copy moved, the new copy waits for `flib reconcile`. Undo puts
  duplicates back; `flib search --duplicates` lists them.

**Search**

- `flib search QUERY` over names, descriptions and tags: accent-insensitive,
  prefix match, names ranked first, `--json`, `--limit`. Filters
  `--category`, `--ext`, `--since`/`--until` (`YYYY-MM-DD`) work with or
  without a query.
- Optional semantic search (`search.semantic.enabled`, off by default):
  `--semantic` (or `search.semantic.default`, which `--no-semantic` and the
  MCP `semantic: false` turn off for one search) so "résumé" finds a
  "CV". Any OpenAI-compatible `/embeddings` server (Ollama
  with `embeddinggemma` by default; key via `FLIB_EMBEDDINGS_API_KEY` or `flib
  key set --provider embeddings`). Only index metadata is embedded, never
  content; `--reindex` backfills; without a server it searches by words.
  Files found only by meaning need a cosine similarity of at least
  `search.semantic.min_similarity` (0.25, measured for `embeddinggemma`), so
  weak matches no longer fill `--limit`; word matches always stay.
  `embeddinggemma` gets its documented query and document prefixes
  (`query_prefix`, `document_prefix` for other models). `--json` and MCP hits
  carry `source` (`text`, `semantic`, `both`) and `similarity`.

**Corrections and reprocess**

- `flib fix PATH [--category NAME] [--name NAME]` moves a file as its own run
  (undoable, Finder tag swapped) and records a correction; recent corrections
  are sent as examples (`provider.max_examples`, default 10).
- `flib reconcile` updates the index for files moved, renamed or deleted by
  hand, found again by content; moves into another category or renames count
  as corrections, unfound files become `missing`. Nothing on disk changes.
- `flib reprocess` reclassifies filed files after the rules change and moves
  only those whose answer changed (`--rename`, `--override-corrections`,
  search filters). It estimates the cost and asks before sending and before
  moving (`--simulate`, `--yes`); `flib undo` reverts the whole run. A renamed
  or removed category needs `--rename-category OLD NEW` or `--remove-category
  OLD` (`--to-review` skips the AI). `--scrub-descriptions` removes
  identifiers from descriptions stored earlier, locally, also undoable.

**Status, summary and doctor**

- `flib status` (`--json`) shows what waits for you: review by reason and
  suggested category, failures and whether they retry, sensitive and locked
  files, the last and next run, and this month's cost. It names no file.
- After a scheduled run, if something waited `summary.min_age_days` (2), a
  summary goes to the log and a notification (counts only), at most every
  `summary.every_days` (7); `summary.notify: false` keeps only the log line.
- `flib doctor` writes a redacted report for bug reports (names, folders,
  secrets replaced): `--stdout`, `--output`, `--format markdown`, `--logs N`.

**Providers**

- `anthropic`: structured output with the categories as an enum; bad
  credentials or an unknown model stop the run before anything moves.
  `provider.effort` defaults to `low`; the example uses `claude-haiku-5-5`.
- `claude-code`: classifies through `claude -p` on your Claude subscription,
  no API key, sandboxed (no tools, no MCP, empty folder, allow-listed
  environment). `provider.command` sets the executable.
- `openai-compat`: any Chat Completions server at `provider.base_url`, key in
  `FLIB_OPENAI_COMPAT_API_KEY` (or `provider.api_key_env`) or the Keychain;
  `provider.price_input_per_mtok`/`price_output_per_mtok` feed the cost cap.
- `ollama`: a local model at `http://localhost:11434/v1`, no key; `flib
  check-config` checks the model is pulled. `fake` works offline.
- `flib key set|status|delete [--provider]` manages Keychain keys;
  `provider.api_key_source: auto` tries environment, Keychain, `env_file`.

**Vision**

- Opt-in (`vision.enabled`): images go as JPEG at most `vision.max_image_px`
  (1568) with metadata stripped; scanned PDFs send `vision.max_pdf_pages` (3).
  `openai-compat`/`ollama` need `provider.vision: true` (images only).

**MCP server**

- `flib mcp`, a local stdio server (optional `mcp` extra): `search_files`,
  `get_file` (with move history), `list_recent`, `list_review`, `get_stats`,
  `recategorize_file` and `undo`. No file content is returned; write tools
  take the lock per call; `mcp.read_only: true` hides them.

**Developer and CI**

- macOS CI on Python 3.11–3.15 (ruff, mypy, 93% branch coverage); real-volume
  tests with `FLIB_TEST_VOLUMES=1 uv run pytest -m volumes`; guides for adding
  an extractor or a provider, CONTRIBUTING.md and ADRs.

### Changed

- **What Full Disk Access given to `flib-python` covers, stated in full.**
  Getting started and SECURITY.md now say that it also reaches any program
  that can change flib's files, its configuration or the programs a scheduled
  run starts (such as `claude`). ADR 0006 records why flib does not
  build a launcher that runs only flib: it would close `flib-python -c` and
  nothing else, at the cost of a compiler at install time and a new grant at
  each Python update. The measurements behind it are in
  `prototypes/launcher/`.
- **`flib fix --name` keeps the file's extension unless told otherwise
  (behaviour change for scripts).** A new name that would change it
  (`report.pdf` to `report.command`) is refused with a message saying so
  and how to keep it; `--change-extension` does it on purpose. A name typed
  in the web interface's Review page is refused the same way (there is no
  flag there), as the MCP server already did. Only a tail that looks like an
  extension counts: a dot followed by words or by digits only is part of the
  name (`Dr. Smith letters`, `Taxes 2025.11`, `Release v1.2`), so such a name
  gets the file's extension added (`notes 2026.11` for a `.txt` becomes
  `notes 2026.11.txt`, where before it dropped the `.txt`), and trailing dots
  go (`report.` is `report.pdf`, not `report..pdf`). The numbered parts of a
  split file keep their number: renaming `archive.7z.001` to `x` gives
  `x.7z.001` and `backup.001` gives `x.001`, and `x.7z.002` is a change of
  extension. A part number is exactly three digits, after an extension or
  after a name that does not end in a digit; a typed name is read this way
  only when the file itself is such a part, so `Report 2025.001` typed for a
  `.pdf` becomes `Report 2025.001.pdf`. Names without an extension that end
  in a digit and three more (`Notes 2025.001`, `Version 1.0.001`) stay plain
  names and are renamed freely.
- **Asking before sending, everywhere, by one rule (behaviour change for
  scripts).** `flib simulate`, the trial of `flib init`, `flib reprocess` and
  `flib retry` decide whether they can ask by their *input*: with a keyboard
  (standard input a terminal) they ask, even with the output in a pipe or a
  file (`flib simulate | less`, whose question now goes to stderr). Without
  one, and without `--yes`, they send and change nothing and stop with exit
  status 1 and a line saying to add `--yes`. Before, `flib simulate` sent
  without asking whenever its output was not a terminal, and `flib reprocess`
  read its answers from a pipe. Scripts that ran `flib simulate` or `flib
  reprocess` unattended need `--yes`.
- **`flib init`'s trial says what it sends before it sends.** It gives the
  same disclosure and question as `flib simulate` (what goes to whom, how
  many items, "about X, at most Y"), with no as the default; with a provider
  on this Mac it runs without asking and ends saying nothing left the Mac.
  `flib init --yes` skips a trial that would send files off the Mac.
- **`flib init` offers the daily run and the menu bar item only once the
  provider can run** (a key stored, Ollama ready), and says how to add them
  later (`flib schedule`, `flib menu`).
- **What `flib init` and the error messages tell you depends on how flib was
  installed:** the MCP line is "installed" with a link to how to register it,
  or says `brew reinstall flib`, `./scripts/install.sh --with-mcp` or `uv
  sync --extra mcp`; `config.example.yaml` is linked at the tag of the version
  you run instead of "in the repository".
- **Counts that add up:** `flib simulate`'s line before sending counts every
  item of the run ("27 new items: 0 answered by the cache, 24 to send, 2
  sensitive, kept on this Mac, 1 needing no AI"), the number its other lines
  use.
- **The run's summary counts the items it named as skipped** (still changing,
  too recent...), and "still changing" says "changed in the last N seconds,
  maybe still downloading; the next run takes it".
- **Activity lists only runs that did something;** runs that found nothing
  new are counted under their day.
- **Run and undo logs are dated in local time, with the offset.**

- **`flib init --yes` installs nothing.** The daily run needs `--schedule`
  and the menu bar item `--menu` (both only once the provider is ready, never
  in demo mode). A renamed Ollama cloud model counts as off the Mac, so `--yes`
  skips its trial too.
- An agent written before `-I` now shows "program current: no"; run `flib
  schedule --refresh`.
- **A file whose retries reach the cost cap fails with an attempt counted**
  instead of waiting for the next run: it had been sent and billed, and
  was billed first again on every later run. Files not sent yet still wait
  for free.

- **The MCP server is read-only by default** (behaviour change). `mcp.read_only`
  now defaults to `true`: an assistant connected to `flib mcp` can search,
  describe and count, and cannot move, rename or undo anything. A
  configuration without the key, which until now offered `recategorize_file`
  and `undo`, becomes read-only; to keep them, set `mcp: {read_only: false}`,
  after reading the risks in [the MCP page](docs/mcp.md#letting-the-assistant-change-files).
  `flib mcp` says the mode on stderr when it starts, and `flib check-config`
  and `flib doctor` say it too. With the tools on, `undo` needs a run number
  or a path (no more "the latest run" without saying which) and refuses a
  `flib reprocess` run, a new name keeps the file's extension, and both tools
  are marked as changing things, so a client asks before each call.
- **MCP results keep what came from a file apart** (behaviour change for MCP
  clients): every path, name, description, tag, document field, suggested
  category, name-choice reason, download host, history path and group name
  is now under an `untrusted` key of each result, and the server's
  instructions name them and say they are data, never instructions.
  `get_file` gives `source_hosts` (host names) instead of `source_urls`, and
  files left in place as sensitive are no longer listed by `search_files` or
  described by `get_file` (only counted by `get_stats`).
- **Corrections teach categories only.** The past corrections sent to the
  model as examples now carry the file's kind, its extension and the category
  before and after: no longer the description the model wrote, and name
  corrections are no longer sent, since both are text from the file. The
  prompt version changed, so a file whose content is classified again within
  7 days of an earlier answer is asked again instead of reusing it: in
  practice none to a few files (a daily run never sends a filed file again),
  about US$ 0.001 to 0.003 each with Claude Haiku.

- **Interface defects from the fifth assessment** (`flib ui`):
  - Status: one card template (label and count on one line, one count size and
    colour, the link at the bottom).
  - Settings: the unsaved-changes bar runs across the window on the page's
    colour, with a line and a shadow above it. It names the section when every
    change is in one ("1 unsaved change in What flib reads and sends"). The
    time field is at full contrast when a daily run uses it, and plainly not in
    use otherwise.
  - The top bar stays in view on long pages. Under a confirmation it is dimmed
    with the page, and the phone menu still opens over the dialog.
  - Review: one "unsure · 30%" / "confident · 90%" tag (amber, neutral), and
    every group says its shared facts in its header. A wrapped heading keeps its
    count with its last word, a number keeps its unit, and on a phone the
    description and buttons stay in the text column.
  - One banner structure (icon, title, sub-line, buttons below). After an undo,
    "IMG_2041.jpg and 3 more are back in review." replaces the folded list.
  - Phones: "Local only" is plain text in the
    menu, which dims the page behind it; no rule runs edge to edge under the
    Settings chips.

- **The interface, polished a fifth time** (`flib ui`):
  - A confirmation (accept a group, undo, add the suggested category, restore the
    previous settings, stop organizing a folder) opens as a dialog over the page it
    came from, which stays in view, dimmed and inert underneath. No script; the
    page underneath is a picture that cannot be acted on (see
    `docs/architecture.md`).
  - Plainer words: one idea per sentence, "flib" as the one actor, models by the
    names people use ("Claude Haiku 5.5, via the Anthropic API"; "Demo mode"),
    each folder's rules as sentences (in `flib check-config` too).
  - Review: the count is in the lead; a group says once what its files share
    (where from, how long, how sure: a small "unsure" tag) and no longer repeats
    why; More keeps its button in the row when opened; on a phone Accept takes
    the row and the group's action the column.
  - Status: the most urgent card first, every card the same pattern, the count
    links never split across lines.
  - Activity: a run's cost and a quiet Undo on its header line; "1 run" is not
    said.
  - Search says which filters are on and can clear them.
  - Settings: the save bar is hidden while nothing has changed and slides in with
    "2 unsaved changes · Discard · Save changes" (announced to a screen reader;
    no motion when reduced motion is asked for).
  - One banner component; one accent colour family, radios and checkboxes in the
    text colour; "Local only" and inactive pages readable on the dark bar; each
    page's empty state has its own heading; a category's exact name shown as a
    chip.

- **The interface, polished a fourth time: fewer, more consistent components**
  (`flib ui`):
  - One button system: a solid primary (at most one per section), a neutral
    secondary, quiet text buttons, one link colour, one disclosure style. A file's
    Accept and "Add Recipes and move…" are secondary; the group's action is the
    section's primary. Buttons ending in a number name what is counted ("all 4
    files…").
  - Review cards are compact: picture, name, facts, description, Accept and one
    "More" menu (Open, Show in Finder, Put back apart, another category or name).
    A PDF's picture reads as a page, with its type on it.
  - Figures line up everywhere.
  - One "on" style for Search's chips (filled, with a check).
  - Undo is one small secondary button; after it, the page it started from says
    "4 files are back in review." with the files folded under it.
  - Settings: Save is always the primary and Discard quiet, in a bar that is slim
    while nothing has changed and one row on a phone; the section in view is
    marked in the list (on a phone too); each section's commands are one folded
    "From Terminal" list; the time field says when it is used.
  - Status: what waits, each part a link ("5 to review, 1 failed"); the last run says only what it did; this month's cost to
    the cent (the exact sum in its tooltip).
  - The add-category confirmation leads with one sentence, keeps the exact name
    and the files in view, and folds the rest under "Details".
  - One name in the header; End session readable in the phone menu; plainer
    words for Search's totals, a bad link and the kind "other kind"; the dark top
    bar stands off the page.

- **The interface, polished a third time** (`flib ui`, after a third round of
  reviews):
  - The main button is on the right on every confirmation and result page.
    Confirmations and refusal pages ("That link didn't work", "Page not found")
    are a centred card with one sentence of what to do and the way back.
  - Undo says what you did and what happens: "You did this on …", "Put these 4
    files back in review", "4 files are back in review."; Accept all no longer
    says "as one run".
  - Review: a file whose category is not set up starts on "Choose a category…";
    on a phone each fact keeps its words, the buttons fit on two rows, a group's
    count never drops to a line of its own, and "Go to:" lists one link per line.
  - Status: "Waiting for you: 5 to review, 1 failed"; "Left in place" and
    "Duplicates set aside" are quieter; costs of a run or a day to the cent
    ("< USD 0.01"), this month's sum exact. Activity the same, with "(name kept)",
    a quieter Undo, a line above the failed files and why each failed in words.
  - Every empty page has the same empty state, with a line of its own and no lede.
  - The phone menu has "Local only"; the page in view turns bold without moving
    the others; dark cards stand apart from the page; no text below 13 px.
  - Search: kinds capitalised like categories, a plainer totals note, a chosen
    filter chip with a stronger edge. Settings: a wider section list, the time
    dimmed while no daily run uses it, plainer provider and folder notes.

- **One Save for the Settings page** (`flib ui`). Every setting is in one form
  with one "Save changes", in a bar that stays at the bottom of the window. One
  Save writes every changed field of every section together, or nothing: a
  refused value anywhere writes none of them, each problem is shown in its
  section and summarised at the top, and everything typed stays on the page.
  One write means one backup, one list of what changed, one Restore step. A
  changed schedule is part of the same Save: the file is written first, then
  launchd is asked once; its refusal is said next to what was saved. Removing a
  category, organizing another folder, stopping one, opening the file and
  restoring stay separate actions with their own forms and confirmations. The
  per-section routes are gone (`/settings/schedule` answers 404; a form with a
  `section` field is refused).
  Saving never changes launchd from anything but what the page showed: launchd
  changed since (by `flib schedule`, another page) refuses the Save as stale, and
  a page shown while launchd could not be read offers no schedule to change. A
  refused Save reloaded after the file changed by hand shows the file, not the
  old typed values. Adding or editing a category and changing the language in
  one Save keeps the category change (it was lost to the language's copy of the
  list), and any two changes to one setting in a Save are refused rather than
  one silently winning. When removing the schedule fails after a good Save, the
  message says the other settings were saved.
  After a refused Save the page says what is unsaved (in the bar, without script
  too), marks those sections, asks before leaving, and Discard returns to the
  file's values. A Save refused because another tab changed the file lists what
  that page had, read only. On a phone the bar keeps its words, Discard and Save
  sit side by side, and marking a section never widens the page; the section
  chips sit on a solid strip that fades where it scrolls. An emptied category
  name is refused with a message instead of blocking Save without a word.
  A Save refused as a whole (a run in progress, a failed write) keeps what was
  typed too. The stale-page list shows both sides of each difference, names a
  category by its name (one removed since is said to be gone), and is shown even
  if the file became unreadable since. launchd changed while saving is left as it
  is, and said. A broken plist in ~/Library/LaunchAgents no longer fails the page.
  A double-clicked Save says "Saved." (it is written once), with or without script.
  A small script on this page only (the page works fully without it) says when
  something is unsaved and in how many sections, marks those sections in the
  list, makes Save the filled button only then, offers Discard, and asks before
  leaving with unsaved changes. It follows the rules now written for page
  scripts: no HTML sinks, no network, no storage, its words from the catalogue.

- **The interface, polished again** (`flib ui`, second pass after a new round of
  reviews).
  - **No English left in Portuguese**: the run kinds ("Execução diária",
    "Manual") on Activity and Undo were shown in the language the message was
    made in, not the page's; a test now renders every page of a pt-BR library
    (confirmations, results, errors and the empty library included) and fails on
    common English words outside file names and commands.
  - **Failed files are listed in their run** on Activity (name, a red "failed",
    the reason in the page's language; never a sensitive file), and Status's
    "See what happened" lands on them.
  - **Review**: each file's Accept is a tinted button that stands apart from
    Open, Show in Finder and Put back (grouped and quieter) without competing
    with "Accept all"; on a phone the card is shorter (Accept across, the other
    three in one row, a short line of facts).
  - **Status**: counts in ink, red only for what failed; one column and one card pattern on a phone.
  - **Undo** keeps the page it was started from (Review stays in the menu, "Back
    to Review" is the primary button), asks a question ("Undo moving 4 files to
    Work?"), says where each file is now and where it goes back to, in the order
    they were moved, and leaves "0 skipped" unsaid. Confirmations are a centred
    card, the list first and the buttons after it.
  - **One message component** (success, error, note) on every page, error pages
    included; the ended-session pages are a centred card with the mark.
  - **One name for one thing**: "not set up" for a category the configuration
    lacks; "USD" for run costs as for amounts in English; `flib` introduced in
    the bar as file-librarian's short name; clearer sentences in Search and
    Settings.
  - **Settings**: providers are a radio list, each with what it sends under it;
    the section reached by its link is marked; on a phone the sections are a row
    of chips; category rows are divided by rules, not cards inside cards.
  - Empty states say what each page will show; metadata is larger and darker;
    the dark theme's bar is lighter than the page and its orange calmer.

- **The interface, polished** (`flib ui`): the same pages and actions, worked
  over after three independent design reviews.
  - **Colour has roles.** The filled orange marks only the one primary action
    of a view (Search, Accept all, a confirmation's button) and the
    page the menu is on; other buttons are neutral, links a quieter brown,
    refusals red, results green, counts in ink (in colour only
    when they ask for action, grey at zero). Tokens for both themes, every
    text pair at 4.5:1 or more and control borders at 3:1 or more; the dark
    theme layers page, bar and cards.
  - **One look per thing.** Three button tiers used the same way on every page
    (Open and Show in Finder are the same secondary button on Review and
    Search; "Put back where it was…" is a button). Activity's ranges are a
    segmented control; Search's filter chips hide their checkbox from sight
    only (keyboard and screen readers keep it) and show a check when chosen;
    jump links are plain text, and Settings lists its sections at the side on
    a wide screen; badges are small and flat. Selects, the time field,
    disclosures and checkboxes match the rest.
  - **Status** leads with Review, each card with a caption and a link
    at its foot; counts come first ("4 unsure files, suggested Work"); a
    failure is said in the page's language; a category the model wrote that is
    not configured is still never shown, now in words instead of `<other>`.
    Refresh is a small button.
  - **Results** are a banner (a check mark, what happened in bold, Undo inside
    it); refusals have their own style; error pages say "Page not found" or
    "That link didn't work" and offer a way back to Status. Undo names a run by
    what it was and when ("By hand · 28 Nov 2026, 14:02 · #6") and no longer
    counts changes to the index on the page (the command line still does).
  - **Plain words.** No "journaled", "loopback" or "launchd agent" on the
    pages; commands for Terminal sit on their own "In Terminal" line; the
    confidence is "low confidence (55%)"; a folder's rules read "sub-folders:
    kept whole; duplicates: set aside" (also in `flib check-config`, which
    shares them). The privacy note is said once, in Settings, with a "Local
    only" marker in the bar. Every safety promise ("nothing is deleted",
    "nothing is overwritten") is kept.
  - **Empty states**: one block on every page (what to run, and a link to the
    schedule); Search shows no filters or Export before the first run.
  - **Tables and lists**: Search shows the count
    with Export beside it and the totals in one line before the matches;
    Activity aligns its moves, shows each file's Undo on hover or focus (always
    on a touch screen) and folds long runs behind "Show all".
  - **Phones**: the bar is one row with the name and the menu folded into a
    disclosure (no script); nothing scrolls sideways.
  - Dates on the pages read "25 Nov 2026" in English and "nov/2026" for a
    period in Portuguese; day headings start with a capital. The command line,
    `--json`, CSV and logs keep their formats.

- **Real singular and plural forms in English, never "(s)"** (#152). Every
  English text that said "file(s)", "item(s)" and the like now says "1 file" or
  "2 files" (zero keeps "0 files"), with the rest of the sentence agreeing.
  `--json`, CSV, exit codes and the logs' row format are unchanged; flib still
  reads the old wording in logs written before. For anyone who greps output:
  - `flib search --sum`: "(1 file)" / "(2 files)" (was "(1 file(s))"); "1
    matching file states no amount" (was "file(s) state"); `--reindex`:
    "Embedded 1 file", "2 files still without an embedding".
  - `flib search` (and the MCP `search` tool's `notice`): "1 file has no
    up-to-date embedding yet … embeds it" / "2 files have … embeds them" (was
    "1 file(s) have … embeds them").
  - `flib run` and `simulate`: "(1 item already processed earlier was left
    alone)" / "(2 items … were left alone)"; "(1 item matching none of its
    input's `only` was left alone)"; "3 classifications reused from the cache";
    "Recovered 1 move interrupted by an earlier crash"; "1 more file waits for
    the next run" (was "wait"); "1 duplicate to _Duplicates"; "1 input folder
    could not be read and was skipped"; "1 item has a modification time in the
    future … it was taken"; "1 file protected while the Mac is locked was left
    for …"; in watch mode "1 item is still downloading or changing … picks it
    up"; the run log's "Waiting up to 8 h for the Mac to be unlocked to read 1
    file protected while it is locked" (was "1 file(s)").
  - `flib status`: "plus 1 run without a recorded cost" (was "1 run(s)"); "1
    input folder that could not be read"; "1 too recent for its input's
    min_age_days" (was "their"); "1 waiting for `flib reconcile` (a copy of a
    filed file that is not where flib left it)"; "1 file seen" (was "1 files
    seen"). The periodic summary: "1 waits for `flib reconcile`".
  - `flib reprocess`: "Move 1 file?", "1 file to reclassify", "1 file needs its
    issuer" (was "file(s) need their issuer"), "1 file already follows its
    category's layout", "Move 1 file into its layout?", "Record in the index
    what 1 file is filed by?", "1 file without fields", "Send 1 file to …?",
    "1 file was not sent: the cost limit was reached", "1 kept as it is" (was
    "as they are"), "1 index change" / "2 index changes"; `--scrub-descriptions`:
    "1 file to scrub", "1 file, 3 values changed", "1 cached answer scrubbed",
    "1 embedding removed; the next run makes it again".
  - `flib reconcile`: "1 duplicate of a missing file" (was "duplicate(s) of
    missing files").
  - `flib init`: "(1 item there looks like a screenshot or a screen recording
    now)"; "Try it on a copy of your 1 most recent item? It is copied …";
    "Classifying 1 copy", "Trial on 1 copy" (was "1 copies").
  - `flib schedule`: "… arrives in 1 input folder"; `flib check-config`: "first
    1 page of a scanned PDF"; configuration errors: "unknown placeholder" /
    "unknown placeholders" (was "placeholder(s)"), "at most 1 level of
    sub-folders"; in Portuguese "marcador desconhecido" / "marcadores
    desconhecidos" (was "marcador(es) desconhecido(s)").
  - `flib doctor`: "watching: 1 input folder", "Last 1 run" / "Last 5 runs";
    `flib eval`: "18 synthetic items to send", "1 sensitive item is never sent",
    "Fields over 4 items with gold fields".
  - The Settings page: "at most 1 file a day".
  - Tests now fail if a catalogue message holds "(s)", "(es)" or "(ies)", or if
    a plural's singular is its plural without a reason on a short list.

- **English output of the command line, for anyone who greps it** (#141). The
  words below changed. `--json`, the logs' row format and every machine format
  are unchanged.
  - The last run's line in `flib status` names the trigger as the Status page
    does: "daily run" (was "scheduled") and "on arrival" (was "on arrival
    (watch mode)").
  - Real plurals replace "(s)" in a few places:
    - "1 duplicate set aside" (was "1 duplicate(s) set aside"), in `flib run`'s
      summary and in `flib status`;
    - "1 index change reverted" / "2 index changes reverted" (was "index
      change(s) reverted"), in `flib undo`;
    - "gave up after 1 attempt" (was "1 attempts");
    - "Watch: 1 file waits" (was "wait").
  - `flib init`'s schedule question no longer repeats "(daily, watch, both)"
    after "Run daily, on arrival (watch), or both?".
  - File names that hold control characters are printed as escapes (`\x1b`,
    `\x0d`, `\u202e`) rather than raw.

- The test suite runs in parallel (#139): `uv run pytest` starts one
  pytest-xdist worker per core (`-n 0` runs in one process). On a 12-core
  Mac it takes about 50 s instead of 5 min 37 s, and 3 min 39 s in one
  process; CI's test step went from 7–8 min to about 3 min. `coverage run`
  measures every worker: run `coverage combine` before `coverage report`.
  Each call of a fake system tool costs 30–40% less: the shims start Python
  directly with `-I -S`, without `/bin/sh`, the fakes import less, and the
  shims are written once per worker (macOS checks a new executable the first
  time it runs). The tests that waited out End session's 1.5 s linger or a
  0.3–0.5 s timeout set it short. The opt-in tests of real tools still never
  run at the same time. `flib doctor` reads each key from the Keychain once.
- The documentation is shorter, with each fact in one place: the architecture page explains the design and its invariants, and the maintainers' notes (the PRD, the video script and walkthrough) are no longer published on the site.

### Removed

- **The list of what is due**, which 0.1.0-rc1 had (#91): due dates and
  reminders are not what flib is for, and it could not do them well. Gone:
  `flib due`, Mark paid / Mark done (`flib fix --done` / `--not-done`), the
  "Due:" line of `flib status` (and `due` in `--json`), the due counts in the
  periodic summary, the Due page of `flib ui` (its menu entry, its Status card,
  `/due`, `/due/settle`), the menu bar's "due" pose and Due entry, the MCP
  `list_due` tool, and the `due` settings (`kinds`, `remind`,
  `remind_days_before`, `done_tag`). What stays: the due date the AI reads in a
  document, shown and searched like its other facts (`flib search
  --due-before` / `--due-after`, `get_file`, `search_files`). For an install of
  0.1.0-rc1:
  - a configuration with a `due:` section loads as before; `flib check-config`
    and `flib doctor` say each of its keys no longer does anything, and the
    file is never rewritten (a Save on the Settings page leaves the section as
    it is);
  - `flib due` and `flib fix --done` say they were removed and exit with
    status 1, instead of "No such command";
  - the index keeps `files.settled_at` and `files.due_reminded_for` (migration
    0017) with what they hold, unused; a done-mark already in the history is
    still reverted by `flib undo`;
  - a bookmarked Due page is the normal "Page not found" page;
  - the menu bar app is rebuilt by `flib menu --refresh` (or `flib schedule
    --refresh`, which `scripts/install.sh` runs); until then the one installed
    keeps working with the new state file, its Due entry hidden.

### Fixed

- **A timestamp after a password word is no longer taken for a password.**
  `Password changed: 2026-12-01T14:02:00Z` was treated as a secret, since
  only a date with no time was recognised. A whole ISO timestamp (a
  `YYYY-MM-DD` date, an upper-case `T`, a real time, an optional `Z` or
  offset) now counts as a date after a password word, as a plain date already
  did. Anything looser, such as `1-1-1T1:11` or a lower-case `t`, and
  anything after the timestamp on the same value (`2026-12-01T14:02:00Zx9`)
  are still caught, and keys for API keys, tokens and secrets get no date
  exception at all.
- **A large password-protected Office file is recognised as protected.**
  flib looked for its encrypted package only in the file's first megabyte,
  so a large protected `.xlsx` that stores its directory further in went to
  review instead of being filed from its name. It now reads the compound
  file's directory where the header and the allocation table say it is,
  with bounded reads and every offset checked; a malformed file is never
  taken for a protected one, and waits in review.
- **Organize now in the menu bar, in demo mode,** no longer starts the daily
  run and says so while that run only exits as paused: a click is a run by
  hand, like `flib run`, whether or not a daily run is installed.
- **`flib simulate` no longer sends what a `flib run` going on is sending:** it
  takes the instance lock for its sending (not while it asks) and otherwise
  stops with "another flib process is running". A scheduled run that finds a
  simulation sending gives way quietly (exit 0; the next run takes the files),
  and the menu bar item does not say "Organizing" for a simulation.
- **`flib run | head` keeps the run's log:** the log is written before the
  output, and a reader that goes away no longer stops the command or prints a
  `BrokenPipeError`.
- **Giving up on a file is said:** the run that used its last attempt says
  "flib gave up on it after 3 attempts … `flib retry` tries again", and an
  answer the model did not give in the expected form reads so, instead of the
  JSON parser's words (which the run's log keeps).
- **A throttled `flib simulate` no longer claims answers it never got,** and
  an overloaded provider (Anthropic's 529) no longer suggests lowering
  `provider.requests_per_minute`.
- **Portuguese: a skipped trial says what to do next.**
- **A name you corrected still counts after a move adds `-2` to it.** A
  file renamed with `flib fix --name` (or by hand, recorded by `flib
  reconcile`) that a later move had to number (`water-2.txt`, the name taken
  in the new folder) lost its correction: `flib reprocess --rename` could
  rename it again and the classifier stopped sending it as an example. The
  correction now stays in effect while the name is the one you chose or one
  of its numbered forms.
- A copy that takes the place of a filed file you deleted, and fails the way
  a server can, waits 1, 3 and 7 days like any other file instead of being
  skipped for good, also with `duplicates: leave`; `flib retry` lists it.
- The three-in-a-row stop pauses the three files that failed, not a
  sensitive file or a cache hit between them.
- `flib status --sensitive` also lists copies of a sensitive file waiting
  unfiled in an input folder (#175). A file with a credential-like name is
  never set aside as a duplicate any more.
- Two flib processes opening an index from an older version at once no
  longer fail with "duplicate column": the second waits up to two minutes for
  the first's migration, then says plainly that another flib is updating the
  index. A review reason written by a newer flib reads as none instead of
  failing.
- MCP `source_hosts` never gives a user name as a host.
- `scripts/install.sh` runs one at a time (a lock in the uv tool folder),
  leaves a live run's backup alone, and after a kill puts back the complete
  backup instead of keeping a half-made environment.

- **No API key is a guided stop, not "This is a bug"**: with the anthropic
  provider and no key anywhere (environment, Keychain, `env_file`, or the
  SDK's own token or profile), every run, simulation, reprocess and eval stops
  before reading a file with what is missing, `flib key set`, where keys come
  from (platform.claude.com) and `flib init --local`. `flib init` no longer
  ends with "Next: flib simulate" when no key was stored, or when the
  provider is not ready: it says what to do first.
- **Provider errors are one plain line, and never burn through the files**: a
  rejected key names where it came from and says to replace it with `flib
  key set` (no more `ant auth login`); an account without credit (HTTP 402,
  or Anthropic's "credit balance is too low") stops the run at the first file
  with where to add credit, instead of failing every file with the raw JSON.
  Both stop before anything moves, count no attempt and say how many items
  were left. Throttling (429, 529, a 503 with `Retry-After`) and a connection
  that cannot be made at all (refused, DNS, no route, TLS handshake) are
  waited out within the run; if they persist the run stops sending, with no
  attempt counted. A server error (5xx), a connection that drops once made or
  a timeout fails that file with an attempt counted, and the run goes on, so
  one or two files the provider cannot handle never hold up the others; three
  such files in a row stop the run, leaving the rest untouched, and those
  three wait a day. A file out of attempts on such errors waits 1, 3, then 7
  days (plus a few hours) between tries (`files.retry_after`, migration 0022),
  and comes back after the files that never failed, never stopping a run;
  failing after the last wait, it is left alone until `flib retry`. `flib
  status` says when it is tried next. claude-code's errors are read from the
  status code, and from the message only when the model wrote nothing. After a stop, `flib
  status`, the Status page and the menu bar item say the provider could not
  be used, until a file is classified again. An openai-compatible server's
  402 is fatal too.
- **A library on a disk that is not connected** stops a run or simulation at
  once ("The library folder /Volumes/X/Organized is not available … is the
  disk connected?"), before any file is read, sent or moved and with no
  attempt counted. Missing folders above a library on this Mac's own disk
  are created, as before.
- **An earlier library is never filed as an item**: after `output_root`
  changes, a folder at the top of an input that holds files the index has
  filed (or that flib made) is skipped as "an earlier library folder", with a
  note on how to move the library (`flib reconcile`) or set it back.
- **`flib check-config` says when a `categories:` list replaced the
  defaults**, naming the defaults it no longer has; the docs say a list you
  write replaces them entirely.


- The test worker that "crashed" on CI was a stalled test ended by its own
  guard (#148). The fake embeddings server was a stock `ThreadingHTTPServer`,
  whose `server_bind` asks for the machine's host name; that lookup takes half
  a minute on the macOS runners, and the interface tests' 20-second guard then
  exited the process with its stack dump sent nowhere. Test servers now bind
  without the lookup, the tests' network guard refuses the lookup outright,
  and the guard's stacks are kept and uploaded when a job fails.

- A downloaded file whose name holds an escape sequence, a carriage return, a
  bell or a right-to-left override no longer reaches the terminal raw (#141).
  The name is printed with escapes in every listing: `run`, `simulate`,
  `search`, `status --sensitive`, `fix`, `undo` and `init`'s trial. A
  joined emoji (ZWJ) stays one character, two columns wide. `--json`, the logs
  and the index keep the real name.

- `flib search --sum` with no words and no filter (for example `--sum --by
  kind`) adds up every filed document instead of refusing, and the message
  for a search with nothing to look for lists every filter (`--issuer`,
  `--kind`, the amounts, due dates, `--period`...).
- In every mode (#90): an item Finder is still copying in (type `brok`,
  creator `MACS`, creation date 24 January 1984) is skipped as a download in
  progress; an item whose modification time is more than five minutes in the
  future is taken once its size and mtime stayed the same for the quiet time
  (a daily run: at its next look) instead of "still changing" forever, with
  a note in the run log; right before a move, a file up to 32 MB is hashed
  again and left for the next run if its content changed. Today's and this
  month's start no longer shift by an hour on a daylight-saving day.
- `flib ui`, leftovers of the real-browser retest (#127):
  - A refused Open or Show in Finder (the file moved, went away, may run a
    program...) sends the browser back to the page it was on (Search with the
    same search, Review), which says why: post,
    redirect, get, so Back and Forward no longer ask to "Confirm Form
    Resubmission". Asked, they still leave the page and its history as they
    are. Scripts (no `Accept: text/html`) get the status, as before.
  - Search's title and count say how many matched: "Search: 50 of 111
    matches", never just the limit; a search that only uses filters says its
    totals are over every match, not "by words"; "1 sensitive file also
    matched; it is never shown"; the index's and the search's messages from
    flib end with a full stop. In Portuguese too.
  - A renamed file's new name in Activity and the original's path in Search's
    "duplicate of" are isolated left to right too, like every other name.
  - A browser that reaches `flib ui` before its link was opened is told so
    ("This session has not started yet", and which page or link to use),
    not that the session ended.
  - After a theft of the launch link, every page says the session was ended
    because its link was opened twice, for a minute (Ctrl-C ends it at once),
    so the rightful tab learns why instead of finding the server gone; the
    thief gets that page and nothing else. Meanwhile `flib ui` (and the menu
    bar's entries) can start a new session at once: the ending one gives up
    its lock and records on the theft, and removes only its own on the way
    out.
- `tests/unit/test_ui_pages.py::test_closing_does_not_wait_out_the_linger` no
  longer fails on busy runners (#134): End session asked the server to stop
  only after its reply, so a close right after it could take the reason's
  place. The server now asks before it replies.

### Security

- **The Homebrew check covers everything `flib-python` loads through the
  prefix.** Besides the framework, the standard library and flib's packages,
  the warning in `flib schedule`, `flib schedule --status`, `flib status` and
  `flib doctor`, and the refusal to build when every account can write a
  folder, now cover: the libraries outside macOS that Python's extension
  modules load, and those they load in turn (OpenSSL, SQLite, xz, zstd,
  mpdecimal on today's `python@3.x`), read from their load commands; OpenSSL's
  configuration folder (`etc/openssl@N`, whose `openssl.cnf` is read whenever
  a TLS context is made and can name a library to load), its certificates and
  its providers' (and, with OpenSSL 3, engines') folder; `opt/python-tk@3.x` and `opt/python-gdbm@3.x`, which
  Homebrew's `sitecustomize` adds to Python's path when they exist; and the
  prefix's `lib` and `Frameworks`, which ctypes searches first for a library
  asked for by name. Each is followed link by link, as the rest of the path
  is, and one that does not exist is skipped. Only regular files of bounded
  size are read, a file whose load commands do not hold together is left out,
  folders are walked only inside the prefix and to a bounded depth and count,
  and a loop of links on one of these paths leaves the rest of the check in
  place. On a Mac with one administrator nothing new is printed.
- **The system C library is loaded by its full path.** flib loaded it by
  name (behind every rename, copy, Finder tag and download-origin read), so
  a `libc.dylib` in the folder flib was run from, or in a Homebrew folder
  other administrators can write to, could be loaded and run instead. It is
  now always `/usr/lib/libc.dylib`, and a test keeps any library from being
  loaded by a bare name.
- An input reached through a folder another account owns, or one in a folder
  others can write to (unless sticky, as `/Users/Shared` is), is no longer
  read: that account could replace it with a link to a private folder of
  yours. The way to every input is checked on each run, and `flib
  check-config`, `flib doctor` and the Settings page name the folder.
- A cross-volume undo copies into the original folder through a descriptor
  of the folder it checked, so a folder swapped for a link during the undo
  cannot receive the file.
- **One downloaded file can no longer stop every run.** A file whose text
  steered the model into a confidence of `1` and 400 zeros (valid JSON, but
  no float) ended every run with "unexpected OverflowError", nothing
  recorded, the same file first again next time. Every provider's answer now
  goes through one parser that accepts only finite numbers in range (a short
  numeric string such as `"0.9"` included), strings of bounded length, at
  most six levels of nesting and 64,000 characters, no `NaN`/`Infinity`, and
  replaces lone surrogates; anything else is that file's invalid answer.
  Token counts, costs and embeddings a server sends back are read the same
  careful way. Anything else a provider raises fails that one file as "flib
  could not use the answer (internal error: …)", with the backoff and its
  traceback in the run's log; three such files in a row stop the run.
- **The scan for secrets says what it covers, and a file it could not read
  is not filed unchecked** (#175). A file whose reader failed on it (a
  damaged document that is not plain text either), or whose reading took
  longer than 15 seconds on every attempt (a slow read fails and is tried
  again first, since it is often a busy Mac), goes to the review folder with the reason "flib could not
  read this file, so it could not check it for secrets" (`unread`, kept in a
  new `review_note` column, migration 0023); a file whose reader failed
  but that is plain text is scanned as raw text. A PDF or Office document
  protected by a password is filed from its name as before, noted "protected
  by a password: filed from its name; flib could not look inside". A file
  read only in part
  (past 256,000 characters, a PDF's first 20 pages, larger than 1 MB with no
  reader, a tarball over 512 MB) is filed as before, and the privacy page,
  the README, the home page and the architecture's known limits say exactly
  that.
- English password lines are caught like the other languages: `Gmail
  password: …`, `- password: …`, `User: maria  Password: …`, and four to eight
  digits after any password word (`senha do cartão: 4821`). A line about a
  password with a date or a number after the separator (`Password expires:
  2026-12-01`, `Password length: 12345678`) does not count; any other value
  does.
- An identifier that is a whole part of a download path (`/529.982.247-25/`,
  `/078-05-1120/`, a CNPJ across two parts) or an e-mail encoded twice
  (`%2540`) is replaced before the address is sent or stored. Stored
  addresses are cleaned again once.
- `never_send` applies to names inside archives, folders moved as one item
  and e-mail attachments; a match withholds the whole item.
- `flib reprocess` marks a library file that today's sensitive rules catch as
  sensitive, where it is. The MCP server and search stop listing it and
  `flib status --sensitive` names it. **After upgrading, run `flib reprocess`
  once:** this release catches more secrets than the one your files were filed
  with, and nothing re-reads the library on its own. `flib status` says so
  until a reprocess of the whole library.
- MCP `recategorize_file` and `undo` answer about a sensitive file as about an
  unknown path, and the undo of a run that moved one is left to the terminal.
- The classification prompt treats the file name, the download address and
  the bundle name as untrusted data, like the excerpt.
- On a Homebrew install, `flib schedule`, `flib schedule --status`, `flib
  status` and `flib doctor` warn when another account (another
  administrator, through Homebrew's group-writable folders) can change what
  `flib-python` loads, and so reach the Full Disk Access you gave it. `flib
  schedule` refuses when every account can write such a folder, or when the
  Python framework is not the installed `python@3.x` of the running version.
  See SECURITY.md, "Homebrew and other accounts" (#178 tracks a
  self-contained environment).
- A `.pth` file or `sitecustomize` added next to `flib.pth` in the Homebrew
  interpreter's environment makes it out of date; `flib schedule --refresh`
  removes it.
- `flib undo` (and the interface's and MCP's undo) and `flib fix` no longer
  read a filed file macOS moved to iCloud, which made it download. They leave
  it and say to download it in Finder first.
- A renamed Ollama cloud model (`FROM …-cloud`) counts as remote in `flib
  check-config`, `flib doctor`, the Settings page and `flib simulate` (which
  then asks before sending), as Ollama reports. The docs say Ollama keeps
  everything on the Mac only with a model on this Mac.
- SECURITY.md states the documentation deploy job's `pages: write` and
  `id-token: write` permissions.

- Prompt injection, the MCP server and privacy:
  - A presigned download link is a key to the file: download addresses go to
    the provider, and into the index, without their query string, fragment,
    user or unprintable characters, with token-like path segments and
    identifiers replaced; a link of a file-sharing site and a `never_send`
    file send only the site. Migration 0020 drops the query and fragment of
    the addresses already in the index, and opening the index cleans them
    (and the records an undo writes back) the same way, once.
  - A copy of a file left in place as sensitive by its name no longer takes
    over its index row (and with it the withheld name); a renamed one is
    filed under its new name only.
  - The MCP read tools open the index read-only, never migrating it.
  - A folder moved as one item is sensitive when its own name is, or when any
    name inside it is (all of them, not only the first 100), and `never_send`
    applies to it. An archive whose list of names holds a credential name
    (`id_rsa`, `.env`, `client_secret_….json`) is sensitive too.
  - Passwords written in Portuguese, Spanish, German and French
    (`senha do banco: …`, `contraseña: …`, `Passwort = …`,
    `mot de passe : …`), and `pwd = …`, `pass: …`, `PIN: 1234` at the start
    of a line, are found in content when what follows looks like a password
    (none of the evaluation corpus's 160 items changed, and none of 23,430
    files of Python's standard library, its packages and this repository).
    E-mail attachments named like credentials make a message sensitive.
  - Ollama cloud models (`*:cloud`, `*-cloud`) were reported as fully local:
    `fully local`, `flib check-config`, `flib init`, the Settings page and the
    MCP search now say they leave the Mac, and they get rate limits and an
    unknown cost like a remote server. The same for cloud embedding models.
  - The `claude-code` provider passed the system prompt on the command line,
    which every account on the Mac can read: it now goes in a file only the
    user can read (`--system-prompt-file`), and the call adds
    `--disallowedTools "mcp__*"` and `--setting-sources user`.
  - A file's excerpt can no longer close its own `</file_excerpt>`
    delimiter.
  - The cost cap is checked before every attempt, not once per file; a call
    that timed out counts at an estimate instead of US$ 0; `openai-compat`
    sends `max_tokens` (or `max_completion_tokens` when the server asks, or
    none when the server says it does not fit its context).
  - Reading is bounded: a compressed tarball's listing stops after 64 MB
    inflated (a tiny `.tar.bz2` made flib inflate 64 MB, a 512 MB one could
    mean terabytes); an Office document reads at most 64 MB of its parts in
    all; PDF text extraction stops after 5 seconds, and reading any one file
    after 15 (it is then classified from its name); and a DTD in an Office
    part is refused by the XML parser itself, wherever it is and in any
    encoding (a long comment before it, or UTF-16, got past the old check).

- **Safer moving and `flib doctor`.** `flib undo`
  puts an item back only into the very folder it was taken from (its inode
  and volume UUID are journaled, migration 0021, so a remount does not count
  as another folder), through a descriptor of that
  folder: an input folder another account replaced by a symbolic link, or by
  another folder, is refused (a move journaled before needs a real folder of
  your own whose path no other account can change); a refusal says where the
  file is, to move it back by hand. An input folder that is a symbolic link of
  another account's, or in a folder others can write to, is never read
  (configure the folder it leads to); your own link in a folder of yours is
  followed, one link only, to a folder no other account can change, and
  refused if that folder is ever another one until you make the link again. Each item is moved only while its folder is the one
  scanned. `flib check-config`, `flib doctor` and the Settings page warn about
  input folders owned by, or writable by, other accounts. A cross-volume
  source moved aside is deleted only while it is still that entry (after a
  crash, by the identity journaled when the copy started). A downloaded
  folder is never taken for an issuer folder; no folder flib makes ends like
  a package (`.app`, `.pkg`...); the Settings page refuses such a name for a
  new category or folder, and one already configured gets a warning, never a
  refusal. A file larger than the new `limits.max_hash_bytes` (32 GiB) is
  left in place as "too large" instead of being read on every run (reading
  stops at that limit even if the file grows meanwhile), and a folder larger
  than that is not copied to another volume. `flib doctor` gives only the line
  and column of a YAML error, only where and what kind for a refused value,
  redacts every key it can find even
  when the configuration does not load, replaces a path without extension up
  to the end of its line, and shows the configuration by allow-list. An API
  key is never sent over plain `http://` to another machine unless
  `allow_key_over_http` is set, and only `localhost` and loopback addresses
  count as this Mac (not other `.localhost` names); for `anthropic`, the same
  holds for an `ANTHROPIC_BASE_URL` in the environment, which `flib
  check-config` now names. The interface refuses a request head it would read
  differently from `http.client` (a stray carriage return or control
  character, a `Content-Length` line not spelled exactly).

- OAuth client files and one-line JSON credentials are now sensitive. A
  client file as a cloud console names it (`client_secret_<id>.json`) was
  classified and filed like any document, so its name and an excerpt of its
  content went to the provider: no name rule matched it, and the rule for
  `key = value` secrets only looked at the start of a line, which a file
  that is one line of JSON never has. Now `client_secret*`, `token.json`,
  `secrets.json`/`.yaml`, `.htpasswd`, `kubeconfig`, `*.tfstate` and
  `*.tfvars` are credential names; names saying `client secret`, `api key`,
  `access token`, `refresh token` or `secret key` are sensitive like the
  password ones; a secret under a quoted key is found anywhere on a line;
  and Google's `GOCSPX-` client secrets are recognised by their form. Files
  filed before this change stay where they are: if one held a live secret,
  rotate it.

- `flib ui`'s session cookie no longer reaches other servers on loopback
  (#125). Browsers keep cookies per host, not per port, so any program or
  account listening on another 127.0.0.1 port that got the browser to load
  one of its pages (a link, a redirect, an image) received the cookie, and
  with it could read pages and post actions from outside the browser. Each
  session is now served under a random name of its own,
  `flib-<32 hex>.localhost` (current macOS, Chrome and Firefox resolve
  `*.localhost` to loopback by themselves), whose host-only cookie the
  browser sends to that name only; the `Host` check is exact for it. The
  server holds `[::1]` on its port as well, since browsers try it first for
  such a name. The cookie is `flib_ui` with a `Max-Age` renewed by each
  request, so it ends a minute after the idle timer. The name stays off
  every command line and out of the database's folder (which may be on a
  volume that ignores ownership): it is kept in a private record in the
  account's own temporary folder, and a second `flib ui --open PAGE` (the
  menu bar's entries) takes it only from there, then opens a 0600 opener
  file that goes through `/open` (which, for the read-only pages, acts like
  `SameSite=Lax` for whoever knows the name). The terminal says the port
  only, except in the `--no-browser` link, which says the address is
  private until the session ends. A Mac whose resolver does not give loopback
  for `.localhost` gets the interface at `127.0.0.1` as before, with a
  warning on stderr saying what that leaves open. A real-browser test with
  a throwaway server on another port covers it.
- Descriptions, tags and proposed names keep personal identifiers out of the
  index (#82): the prompt asks the AI not to copy phone numbers, e-mail
  addresses, document, account or card numbers, payment keys, addresses or
  names of private people, and flib replaces what still looks like one with
  `[phone]`, `[email]`, `[id number]`... before the answer is cached or
  stored. `privacy.descriptions: verbatim` keeps the AI's text as written.
- Secret detection marks credential files and content with keys, tokens or
  passwords `sensitive`: nothing is sent and the value is never stored.
  Sensitive files show no description or tags in search or MCP.
- API keys go to the Keychain via stdin and are never printed;
  `check-config` warns about a `.env` other users can read. `openai-compat`
  and embeddings never follow redirects.
- The daily run uses `flib-python`, flib's own interpreter copy, so Full Disk
  Access covers flib only.
- The mover compares resolved, case- and Unicode-folded paths and never
  touches its own database, journal or library; replaced or changed items
  are not moved; an item you locked in Finder is never moved to another
  volume, where flib would have to delete the locked original.
- Strict configuration: safe folder names, inputs not `/`, home or inside
  `output_root`. Office XML refuses DTDs; config, logs and reports owner-only.
- Supply chain (ADR 0003): 7-day quarantine for new releases, Dependabot with
  cooldown, `uv audit`, actions pinned by SHA, zizmor.

[Unreleased]: https://github.com/luizpereiradev/file-librarian/commits/main
