# Troubleshooting

Start with `flib check-config` (the configuration and the API key) and
`flib schedule --status` (the daily run). `flib status` shows what the last
run skipped, and each run's log in
`~/Library/Application Support/file-librarian/logs` says why. To report a bug,
attach a [`flib doctor` report](#the-doctor-report).

## A file is skipped as "unreadable"

flib could not look at the file, so it left it where it is and tries again
next run. The log names the step (`stat` for its details, `read` for its
content) and the error macOS gave:

```text
  skip    photo.jpeg  (unreadable: EPERM Operation not permitted, on read)
```

- `EPERM` or `EACCES` in the daily run: macOS keeps the scheduled run out of
  that file. Give `flib-python` Full Disk Access
  ([Run it every day](getting-started.md#run-it-every-day)), then run `flib
  schedule` again to check. In a manual run, check the file's permissions
  (`ls -l`).
- `EDEADLK`, `EAGAIN`, `EINTR`, `ETIMEDOUT`, `EBUSY` or `ESTALE`: another
  program (a sync client, an antivirus, Spotlight) had the file busy. flib
  already retried once; the next run usually reads it.
- Anything else, or the same file failing every day: open an issue with a
  `flib doctor` report.

## A file is skipped as "locked"

```text
  skip    photo.jpeg  (protected by macOS while the Mac is locked)
```

Some apps (often iOS apps running on the Mac, such as messaging apps) save
files that macOS refuses to open while the screen is locked, even to their
owner. Nothing is wrong with the file or with flib's permissions; Full Disk
Access does not help.

When the daily run starts while the Mac is locked, it skips those files (no
failed attempt counted) and waits for you to unlock the Mac: it checks once a
minute for up to `schedule.wait_for_unlock_hours` (8 by default, up to 23;
`0` turns the wait off), then runs once more for what is left. The run log and
`schedule.out.log` say how the wait ended. While it waits it holds no lock, so
`flib run` by hand works; `flib schedule --remove` (or logging out) stops it.

To file them right away, unlock the Mac and run `flib run`. flib never changes
a file's protection class, so reconcile, undo, fix and reprocess treat such a
file as "cannot tell now" while the Mac is locked and ask you to try again.

## Watch mode does not file a download

Check `flib schedule --status` first: the mode must be `watch` or `both` and
the watch agent active. Then look at `watch.out.log` in the logs folder:

- **Nothing at all.** A start that finds nothing new writes nothing. The file
  may still be changing, too recent for its input's `min_age_days`, ignored,
  sensitive, or tried already: `flib simulate` shows why it is skipped. A file
  in a *sub-folder* of an input does not start flib (macOS watches the top
  level only). If you changed `inputs`, run `flib schedule --refresh`.
- **"N items are still downloading or changing".** The download stalled for
  longer than `schedule.watch_settle_minutes`. The fallback start (every
  `schedule.watch_fallback_minutes`), the next change in the folder or the
  daily run picks it up once it is done.
- **"Not running: another flib process ... is running".** Another run held
  the lock for more than 10 minutes; it or the next change takes the file.
- **"Automatic runs reached today's cost cap".** `limits.max_cost_usd_per_day`
  (or `limits.max_files_per_day`, for a provider with unknown prices) was
  reached; files wait for tomorrow, or run `flib run` now. Raise the cap or set
  it to `null` to turn it off.
- **Access denied.** The watch agent runs as `flib-python`, like the daily
  run; `flib schedule` checks folder access for it.

A file can take about ten minutes to be filed: up to
`schedule.watch_min_interval_minutes` (5) before a start, then
`schedule.watch_quiet_seconds` (5 minutes) without change.

## macOS asks about the Desktop or Documents

The Desktop, Documents and Downloads each have their own macOS permission
(System Settings > Privacy & Security > Files and Folders).

- **By hand in Terminal**, the first `flib run` or `flib simulate` that reads
  such a folder makes macOS ask whether your terminal app may access it.
  Allow it; that answer covers the terminal only.
- **The daily run** runs flib's own Python (`flib-python`), which never shows
  a prompt. `flib schedule` prints one line per input as the daily run sees it,
  `ok` or `denied by macOS privacy settings`. Give `flib-python` Full Disk
  Access (the path is printed), then run `flib schedule` again until each line
  says `ok`.
- A folder the run cannot list is skipped with
  `skip    <folder>  (input folder could not be read...: EPERM ..., on list)`;
  the other inputs are organized. Only when no input can be read does the run
  stop with an error.

A Desktop file skipped as `too recent (N days left)` is not a permission
problem: its input has `min_age_days`
([More than one inbox](guide.md#more-than-one-inbox)).

## Images and scanned PDFs are classified from their name only

flib reads the text in screenshots, photos of documents and scanned PDFs with
macOS's own text recognition (OCR), on your Mac.

- `flib inspect FILE` says what a run would read: `text: N characters,
  recognised by OCR on this Mac`, or `none sent` and why (`OCR failed: ...`,
  `no readable text`, `sensitive`).
- `flib check-config` prints `ocr: on, on this Mac (...)`, or a warning with
  the reason OCR cannot run. Nothing needs installing; `ocr.enabled: false`
  turns it off.
- A photo with fewer than `ocr.min_chars` letters and digits (40) is not
  treated as a document: with `vision.enabled` the model sees it, otherwise it
  is classified from its name. Lower `ocr.min_chars` for documents with very
  little text.
- A warning that macOS cannot recognise a language means a code in
  `ocr.languages` is unknown to it; the warning lists those it knows.
- The first recognition on a Mac can take about half a minute; later ones a
  fraction of a second. A file is given up after two minutes and handled as if
  OCR were off.
- A file whose recognised text holds a password or a key is marked sensitive
  on purpose: nothing of it is sent, and it stays where it is.

## No notification appears

The periodic summary's notification comes from flib's notifier app,
"file-librarian", which `flib schedule` builds. macOS asks once whether to
allow it (`flib schedule` posts "Summaries will show here" for that); until
you choose Allow, notifications go quietly to Notification Center. To change
it: System Settings > Notifications > file-librarian, Allow notifications,
Banners or Alerts. A Focus mode silences it like any app.

`flib status` (and `flib doctor`) say which notifier is in use:

- `Notifications: from the "file-librarian" app`: built and current.
- `Notifications: through osascript, shown as Script Editor (...)`: the
  fallback, with the reason (not built yet, out of date after an update, or a
  macOS tool to build it failed). `flib schedule --refresh` builds it again.
  Script Editor's notifications are allowed separately, under its own name.

A notification macOS drops cannot be detected; the run log and `flib status`
always have the same summary. It is also skipped on purpose: it follows only
a *scheduled* run, only when a file has waited `summary.min_age_days` (2), and
at most once every `summary.every_days` (7).

## The doctor report

`flib doctor` writes one file, `doctor-<date>-<time>.txt`, in flib's logs
folder (owner-only, the last ten kept, never on the Desktop, which may sync to
iCloud) and prints its path; `open -R` on it shows it in Finder. It holds
flib's, Python's and macOS's versions, how flib was installed, the
configuration (validated), where the API key comes from, the schedule, the
database's schema version and counts, what `flib status` shows, the last runs
and the last five run logs (`--logs N` for more). Before it is written:

- the API key is left out entirely, not even its last characters; only where
  it comes from (`environment`, `keychain`, `env_file`, `none`);
- folders become `<home>`, `<input-1>`, `<output>`, `<data>` or `<dir-N>`;
  names you chose for categories and folders become `<category-N>`,
  `<review-folder>`, `<duplicates-folder>` (flib's own defaults stay);
- file names become `<file-N>` with only the extension kept (`<file-3>.pdf`),
  the same number for the same name; a path without an extension is replaced
  up to the end of its line (or a `: ` after it);
- anything that looks like a secret, e-mail addresses, URLs, quoted text and
  your account name are replaced, and every API key flib can find is replaced
  wherever it appears, even when the configuration does not load;
- invalid YAML is described by its line and column only;
- the configuration is an allow-list: numbers, switches, fixed choices and
  defaults stay; every other text is replaced (`<model>`, `<env-var>`,
  `<template>`, `<hint, N characters>`, `<prefix, N characters>`,
  `<pattern-N>`, `<http, remote>`...), and of a retired section only its
  known option names are listed, never a value.

Read the file before you attach it: redaction is careful, not infallible.
`--stdout` prints it instead, `--output PATH` (`-o`) writes it elsewhere,
`--format markdown` makes it paste-ready for an issue.

## For developers and CI

- **The tests never touch your Mac.** `uv run pytest` runs offline, in
  parallel, with a temporary `HOME`, a fake Keychain, fake `launchctl`,
  `osascript`, `sips`, `open` and `claude`, and no network or DNS. Tests that
  need a real macOS tool are opt-in markers: `volumes`, `ocr`, `notifier`,
  `menu`, `browser`, `quicklook`, each run on its own, for example
  `FLIB_TEST_BROWSER=1 uv run pytest -m browser -n 0` (needs Chrome or
  Chromium; `FLIB_TEST_BROWSER_PATH` names another).
- **A test fails only in parallel.** Run it alone with `-n 0`; a test that
  writes outside `tmp_path` or the fake `HOME`, or counts on a free port, is
  the usual cause.
- **`coverage report` says "No data to report".** Run `uv run coverage
  combine` first: each worker writes its own data file.
- **`uv sync` refuses a new release.** Releases younger than 7 days are
  ignored (`exclude-newer` in `pyproject.toml`); see
  [Urgent security fixes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#urgent-security-fixes).
- **CI.** The required check is `CI passed`: lint, format, types and the
  suite with coverage (Python 3.11 and 3.15 on pull requests, 3.11 to 3.15 on
  `main`), the opt-in macOS steps, and the `docs` job, which builds this site
  in both languages in strict mode (`uv run --group docs python -m
  scripts.docs build` locally). A changed `--help` text fails the suite until
  the [CLI reference](cli.md) is regenerated (`uv run python -m
  scripts.docs_cli`, Portuguese in `scripts/cli_pt_BR.json`).
