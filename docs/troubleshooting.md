# Troubleshooting

Start with `flib check-config` (the configuration and the API key) and
`flib schedule --status` (the daily run). `flib status` shows what the last
run skipped, and each run's log in
`~/Library/Application Support/file-librarian/logs` says why. To report a bug,
attach a [`flib doctor` report](#the-doctor-report): it leaves your key, file
names and folders out.

## A file is skipped as "unreadable"

flib could not look at the file, so it left it where it is and will try again
on the next run. The run summary and the run log say what failed: the step
(`stat` reads the file's details, `read` its content) and the error macOS gave,
for example:

```text
  skip    photo.jpeg  (unreadable: EPERM Operation not permitted, on read)
```

- `EPERM` or `EACCES` in the daily run: macOS keeps the scheduled run out of
  that file. Give `flib-python` Full Disk Access as described in
  [Run it every day](getting-started.md#run-it-every-day), then run `flib schedule`
  again to check. A scheduled run that hits this ends its log with a hint
  saying so. In a manual run, check the file's permissions (`ls -l`).
- `EDEADLK`, `EAGAIN`, `EINTR`, `ETIMEDOUT`, `EBUSY` or `ESTALE`: another
  program (a sync client, an antivirus, Spotlight) had the file busy. flib
  already tried once more after half a second; the next run usually reads it.
- Anything else, or the same file failing every day: run `flib doctor` and
  open an issue with the report.

## A file is skipped as "locked"

```text
  skip    photo.jpeg  (protected by macOS while the Mac is locked)
```

macOS Data Protection gives every file a protection class. Most files can be
read whenever you have logged in once since the Mac started. Some apps built
for iOS and run on the Mac, such as some messaging apps, save files with a
stricter class: macOS refuses to open them at all while the screen is
locked, even to their owner. Nothing is wrong with the file or with flib's
permissions, so Full Disk Access does not help here.

When the daily run starts while the Mac is locked, flib skips those files as
`locked` (no failed attempt is counted) and then waits for you to unlock the
Mac: it checks once a minute, sleeping in between, for up to
`schedule.wait_for_unlock_hours` (8 by default, up to 23; `0` turns the wait
off), and then runs once more for what is left. The run log and
`schedule.out.log` say when it starts waiting and how the wait ended. While it
waits it holds no lock, so `flib run` by hand works as usual; if a run is
going on when the Mac is unlocked, the wait just ends. `flib schedule
--remove` (or logging out) stops it cleanly. A scheduled run that finds an
earlier one still waiting does not wait as well: the one waiting already runs
once more for everything after the unlock.

`flib status` counts these files under the last run, and the periodic summary
mentions them. To file them right away, unlock the Mac and run `flib run`.
flib never changes a file's protection class: a file moved into the library
keeps it, so `flib reconcile`, `flib undo`, `flib fix` and `flib reprocess`
treat such a file they cannot read while the Mac is locked as "cannot tell
now" (never changed, never missing) and ask you to try again once it is
unlocked.

## Watch mode does not file a download

First check `flib schedule --status`: the mode must be `watch` or `both`
and the watch agent active. Then look at `watch.out.log` in
`~/Library/Application Support/file-librarian/logs`:

- **Nothing at all.** A start that finds nothing new writes nothing, by
  design. The file may still be downloading or changing (it is filed once it
  settles), too recent for its input's `min_age_days`, ignored, sensitive, or
  a file flib tried already: `flib simulate` shows why it is skipped. A file
  placed in a *sub-folder* of an input does not start flib, because macOS
  watches only the top level. If you changed `inputs` since installing it,
  the agent still watches the old folders: `flib status` says so, and `flib
  schedule --refresh` fixes it.
- **"N items are still downloading or changing (no change for 10 min, or 6
  h passed)".** The download stalled for longer than
  `schedule.watch_settle_minutes` (a download that keeps growing is waited
  for, up to 6 hours). The watch agent's fallback start (every
  `schedule.watch_fallback_minutes`, 30) picks it up once it is done, as do
  the next change in the folder and the daily run.
- **"Not running: another flib process ... is running".** A run (by hand, the
  daily run, `flib reprocess`...) held the lock for more than 10 minutes; it
  or the next change takes care of the file.
- **"Automatic runs reached today's cost cap".** `limits.max_cost_usd_per_day`
  (or, for a provider with unknown prices, `limits.max_files_per_day`) was
  reached; files wait for tomorrow, or run `flib run` now. Raise the cap or
  set it to `null` to turn it off. `flib status` shows how many items wait
  and why ("Watch: N files wait in the inputs (daily cap reached)" or
  "(provider failing)"); items left behind are tried by a watch run once
  more the next day, and a new arrival always goes ahead of them.
- **Access denied.** The watch agent runs as `flib-python`, like the daily run:
  `flib schedule` checks folder access for it.

It runs at most once every `schedule.watch_min_interval_minutes` (5 by
default), and takes an item only once it has not changed for
`schedule.watch_quiet_seconds` (5 minutes), so a file can take about ten
minutes to be filed. A file dated in the future (a share whose clock is
ahead) is taken once it has stayed the same for that long; a daily run
takes it at its second look. `watch.out.log` is trimmed to about 1 MB; each watch
run's own log is a `watch-run-*.log` next to it.

## macOS asks about the Desktop or Documents

The Desktop, Documents and Downloads are each guarded by their own macOS
privacy permission (System Settings > Privacy & Security > Files and
Folders). When you add one of them to `inputs`:

- **By hand in Terminal**, the first `flib run` or `flib simulate` that reads
  it makes macOS ask whether *Terminal* (or your terminal app) may access
  that folder. Allow it; that answer covers the terminal only.
- **The daily run** is not your terminal: it runs flib's own copy of Python
  (`flib-python`), which never shows a prompt. `flib schedule` checks every
  input as the daily run sees it and prints one line per folder, `ok` or
  `denied by macOS privacy settings`. Give `flib-python` Full Disk Access
  (the path is printed; Full Disk Access covers the Desktop, Documents and
  Downloads at once), then run `flib schedule` again until each line says
  `ok`.
- A folder the run cannot list (denied, deleted, an unmounted disk) is
  skipped: the run organizes the other inputs, prints
  `skip    <folder>  (input folder could not be read...: EPERM ..., on list)`
  and a warning, and `flib status` counts it. Only when no input can be read
  does the run stop with an error.

A file on the Desktop that is skipped as `too recent (N days left)` is not
a permission problem: its input has `min_age_days`, and the file has not
been there that long yet ([More than one inbox](guide.md#more-than-one-inbox)).

## Images and scanned PDFs are classified from their name only

flib reads the text in screenshots, photographed documents and scanned PDFs
on your Mac with macOS's text recognition (OCR). When a document still ends
up classified from its name alone:

- `flib inspect FILE` says what a run would read from it: `text: N
  characters, recognised by OCR on this Mac`, or `none sent` and why
  (`OCR failed: ...`, `no readable text`, `sensitive`).
- `flib check-config` prints `ocr: on, on this Mac (...)`, or a warning when
  OCR cannot run here, with the reason. OCR uses `/usr/bin/osascript` and
  the Vision framework, which every supported macOS has; nothing needs
  installing. `ocr.enabled: false` turns it off.
- A photo with fewer than `ocr.min_chars` letters and digits (40) is not
  treated as a document: with `vision.enabled` the model sees it, otherwise
  it is classified from its name. Lower `ocr.min_chars` for documents with
  very little text.
- A warning that macOS cannot recognise a language means a code in
  `ocr.languages` is not one Vision knows; the warning lists those it does.
  The others are still used.
- The first recognition on a Mac can take about half a minute while macOS
  prepares its model; each one after that takes a fraction of a second. A
  file is given up after two minutes and handled as if OCR were off.
- A file whose recognised text contains a password or a key is marked
  sensitive on purpose: nothing of it is sent, and it stays where it is.

## No notification appears

The periodic summary's notification comes from flib's notifier app,
"file-librarian", which `flib schedule` builds in flib's own environment.
The first time it notifies, macOS asks whether to allow it (`flib schedule`
posts one notification right away for that, "Summaries will show here");
until you choose Allow, notifications go quietly to Notification Center. To
change your answer, open System Settings > Notifications > file-librarian and
turn on Allow notifications, with the Banners or Alerts style. A Focus mode
or "Do Not Disturb" silences it like any app, unless you allow file-librarian
in that Focus.

`flib status` (and `flib doctor`) say which notifier is in use:

- `Notifications: from the "file-librarian" app`: the app is built and
  current.
- `Notifications: through osascript, shown as Script Editor (...)`: the
  fallback, with the reason. The app is not built yet, is out of date after
  an update (a new icon or script), or a tool needed to build it
  (`osacompile`, `codesign`, `sips`, `iconutil`, all part of macOS) is
  missing or failed; `flib schedule --refresh` builds it again. Launching the
  app failing also falls back to `osascript` for that notification. Script
  Editor's notifications are allowed separately, under its own name in the
  same settings.

macOS does not trust apps for notifications when they sit in a temporary
folder (`/tmp`, `~/Library/Caches`); flib's environment, from
`./scripts/install.sh` or Homebrew, is in neither. A notification macOS drops cannot be
detected, so it is not retried. Whatever happens to it, the run log and
`flib status` always have the same summary.

The notification is also skipped on purpose: it follows only a *scheduled*
run, only when a file has waited `summary.min_age_days` (2 by default), and
at most once every `summary.every_days` (7 by default).

## The doctor report

To report a bug, run `flib doctor`. It writes one file,
`doctor-<date>-<time>.txt`, and prints its path. The file holds flib's,
Python's and macOS's versions, how flib was installed, whether the MCP extra
is there, the configuration (validated), where the API key comes from, the
schedule's state, the database's schema version and counts, what `flib
status` shows, the last runs with their cost and the last five run logs
(`--logs N` for more). It is made to be posted in a public issue, so before
it is written:

- the API key is left out entirely, not even its last characters; only the
  word for where it comes from (`environment`, `keychain`, `env_file`, `none`);
- folders become `<home>`, `<input-1>`, `<output>` or `<data>` (flib's own
  folder), and other folder names `<dir-N>`; the names flib suggests itself
  (its default categories, `_Review`, `_Duplicates`) stay, and a category or
  folder name you chose becomes `<category-N>`, `<review-folder>` or
  `<duplicates-folder>`, the same everywhere in the report;
- file names become `<file-N>` with only the extension kept (`<file-3>.pdf`),
  the same number for the same name, so one file can be followed through the
  logs; a path without an extension is replaced up to the end of its line
  (or a `: ` after it), spaces and all;
- anything that looks like a secret, e-mail addresses, URLs, quoted text and
  your account name are replaced as well, and every API key flib can find
  (environment, Keychain, `env_file`) is replaced wherever it appears, even
  when the configuration does not load;
- a configuration file that is not valid YAML is described by its line and
  column only, never by the parser's message (which quotes the line);
- the configuration block is an allow-list: numbers, switches, the values of
  options with a fixed set of choices and values left at their default stay;
  every other text is replaced (`<model>` for a model flib does not suggest
  itself, `<env-var>`, `<template>` for a naming pattern or layout with words
  in it, `<hint, N characters>`, `<prefix, N characters>`, `<pattern-N>` for
  an `ignore`/`never_send` pattern that names something, `<http, remote>`
  for a URL), and of a retired section only its known option names are
  listed, never a value.

Read the file before you attach it: redaction is careful, not infallible.
`--stdout` prints the report instead, `--output PATH` (`-o`) writes it
elsewhere, and `--format markdown` makes it paste-ready for an issue.

The report goes into flib's logs folder
(`~/Library/Application Support/file-librarian/logs`), owner-only, keeping the
last ten, rather than on the Desktop: flib writes nowhere new, and on many Macs
the Desktop is synced to iCloud, which would upload a file you have not read
yet. `open -R` on the printed path shows it in Finder, ready to drag into the
issue.

## For developers and CI

- **The tests never touch your Mac.** `uv run pytest` runs offline, in
  parallel, with a temporary `HOME`, a fake Keychain, fake `launchctl`,
  `osascript`, `sips`, `open` and `claude`, and no network or DNS
  ([Contributing](project.md#contributing)). A test that seems to need a real
  tool gets an opt-in marker instead: `volumes`, `ocr`, `notifier`, `menu`,
  `browser`, run one at a time, for example
  `FLIB_TEST_BROWSER=1 uv run pytest -m browser -n 0` (it needs Chrome or
  Chromium; `FLIB_TEST_BROWSER_PATH` names another).
- **One test fails only in parallel.** Run it alone with `-n 0`; a test that
  writes outside `tmp_path` or the fake `HOME`, or counts on a port it found
  free, is the usual cause.
- **`coverage report` says "No data to report".** Run `uv run coverage
  combine` first: each worker writes its own data file.
- **`uv sync` refuses a new release.** By design: releases younger than 7 days
  are ignored (`exclude-newer` in `pyproject.toml`). Wait, or see
  [Urgent security fixes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#urgent-security-fixes).
- **CI.** The one required check is `CI passed`: lint, format, types and the
  suite with coverage on the oldest and newest Python, plus the opt-in macOS
  steps on the newest, and the `docs` job, which builds this site in both
  languages in strict mode: a broken link or anchor, or a page missing from the
  navigation, fails it (`uv run --group docs python -m scripts.docs build`
  shows the same locally). A changed `--help` text fails the test suite until
  the [CLI reference](cli.md) is regenerated (`uv run python -m
  scripts.docs_cli`, with the Portuguese text in `scripts/cli_pt_BR.json`).
- **Try flib without your files.** `uv run python -m scripts.demo
  /tmp/flib-demo` builds a fictional library offline
  ([demo library](getting-started.md#try-it-on-a-demo-library)).
