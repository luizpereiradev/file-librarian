# Guide: the details

The details behind [Daily use](daily-use.md) and
[Configuration](configuration.md), for when the short version is not enough.

## Names

`naming.keep_original: true` keeps every file's name
([Keeping the original names](configuration.md#keeping-the-original-names)).
Otherwise a file is renamed only when all of these hold:

- the model read its content (text, text recognised by OCR, or the image with
  vision on). Videos, installers, archives, folders and photos with vision off
  keep their name;
- its category allows renaming (`rename: false` keeps original names);
- the model is at least `naming.rename_confidence_threshold` sure (0.8);
- the current name does not already say what the file is. Only a generic name
  (`scan001.pdf`, `document (3).pdf`, `IMG_2041.jpg`) or one the content
  contradicts is replaced. A descriptive name is kept, in any language, and
  never translated; informal or abbreviated names count as descriptive
  (`extrato_out_2026.pdf`, `resume_final_v2.docx`).

```text
Study guide - 11 tweaks for coding agents.pdf  ->  2026-11-16_study-guide-11-tweaks-for-coding-agents.pdf
boarding-pass.pdf                              ->  2026-10-12_boarding-pass.pdf
scan001.pdf                                    ->  2026-10-05_printer-user-manual.pdf
```

flib, not the model, builds the final name: `naming.pattern`
(`{date}_{subject}`) with the document's date, else the download date, else
today; lower-case words joined by `-`; at most `naming.max_length` characters
(80, extension included); the original extension. A date already at the start
of the old name is not repeated. Ambiguous dates are read as
`naming.date_order` says (`DMY`). A taken name gets `-2`, `-3`... The issuer
and other fields are not piled onto the name; they are kept as
[structured fields](#amounts-dates-and-issuers). `flib simulate` marks a kept
name "original name kept", and `flib inspect` shows the model's reason.

## Duplicates

A file with the same content as one flib already filed goes to `_Duplicates`
(`_Duplicados` in pt-BR) inside the organized folder, under its own name.
It is never deleted and never sent to the AI.

- **The filed copy is checked first.** If it is not where flib left it
  (renamed, moved, edited, deleted, or on a disk not connected), the new copy
  stays in Downloads with a note to run `flib reconcile`. Once reconcile has
  found the filed copy gone, the next run files the new one in its place.
- A file you dragged from the organized folder back to Downloads is
  recognised as the same file and left there. A copy of a sensitive file
  stays where it is, like the original.
- `flib undo` puts duplicates back like any move, and later runs leave them
  there. `flib search` leaves them out unless you add `--duplicates`; `flib
  inspect` says what one is a copy of; `flib status` counts them.
- If the original disappears, `flib reconcile` lists its duplicate as
  orphaned; move it back to Downloads to have it filed.
- The first run with `duplicates: move` also sets aside copies already in
  Downloads of files flib filed (`report (1).pdf` next to a filed
  `report.pdf`), and says so after the run.
- flib never empties the folder. `duplicates: leave` turns all of this off;
  `duplicates_folder` renames the folder.

## More than one inbox

`inputs` lists the folders flib keeps organized. A plain path takes everything
at the folder's top level; a mapping adds rules for that folder alone:

```yaml
inputs:
  - ~/Downloads
  - path: ~/Desktop
    only: ["*.pdf", "*.docx", "*.png", "*.jpg"]
    ignore: ["draft*"]
    min_age_days: 7
    folders: ignore
  - path: ~/Pictures/Screenshots
    category: Screenshots
    layout: "{year}/{month}"
    only: ["Screenshot*.png", "Screen Recording*.mov"]
    folders: ignore
```

| Option | Default | What it does |
| --- | --- | --- |
| `only` | (everything) | Name patterns; an item matching none is left alone and counted |
| `ignore` | `[]` | Name patterns left alone here, on top of the global `ignore`; `ignore` wins over `only` |
| `min_age_days` | `0` | Take an item only once it is this many days old (below) |
| `category` | (the AI decides) | Every file from here goes to this configured category, with no AI call |
| `rename` | `false` | With `category`: apply `naming.pattern` to the original name (dated by the download date) |
| `name` | `original` | With `category`: `content` has the AI name each file by what it shows, the category staying this one ([below](#naming-files-by-what-they-show)) |
| `layout` | the category's | With `category`: the [sub-folders](#sub-folders-inside-a-category) for files from here |
| `folders` | the global `folders` | `as_unit` or `ignore` for sub-folders and bundles here |
| `duplicates` | the global `duplicates` | `move` or `leave` for copies found here |

Patterns match a name, never a path, ignoring case and Unicode form as Finder
does. Hidden files, downloads in progress, Office lock files (`~$report.docx`),
iCloud-only files and the organized folder itself are skipped in every input
before any rule.

**How old an item is.** The time since it last changed or arrived in the
folder: the later of its modification and status-change times (macOS updates
the latter when an item is moved, copied or renamed into a folder). Not the
last time you opened it, which macOS does not record reliably: a document you
only read still ages. A PDF from 2019 dragged to the Desktop this morning is
zero days old. A folder taken as one unit counts its newest item. A younger
item is skipped as `too recent (N days left)`, never as an error; the first
run after it is old enough takes it.

**A fixed category.** Files from such an input are never sent to the AI.
Nothing checks what they are, so give the input an `only`; `flib check-config`
warns about one without. They keep their name (unless `rename: true`), get no
description, and their tags are the words of their name. `{year}` and
`{month}` come from the download date; an `{issuer}` level is never filled.
Their text is still read on your Mac, for the secret scan only: a screenshot
of a password stays where it is. The index marks them `filed_by_rule`, so
`flib reprocess` never asks the AI about them, except for a name while the
input [names its files by content](#naming-files-by-what-they-show).

**Where a file came from.** The index records each file's input: `flib undo`
puts it back exactly there, and `flib reconcile` recognises a file dragged
back into any input and leaves it there. `flib status` shows how many files
each input gave (`flib doctor` writes them as `<input-1>`, `<input-2>`...).

**What is refused.** Inputs that overlap (the same folder twice, through a
symlink or another spelling, or one inside another), your home folder itself,
an input inside `output_root`, a `category` not in `categories`, `rename`,
`layout` or `name` without a `category`, an empty `only`, and a pattern with
a `/`.
`flib check-config` prints each input with the rules it ends up with.

**`flib init`** offers two more inboxes, both answered no by default:

- the Desktop, with `only` documents and images (not plain text, Markdown or
  CSV, where scratch notes live), `min_age_days: 7` and `folders: ignore`;
- the folder macOS saves screenshots to, with a fixed `Screenshots` category
  (`Capturas de tela` in pt-BR), a `{year}/{month}` layout and an `only` of
  the names macOS gives screenshots and recordings in several languages. It is
  not offered when that folder is your home or a standard folder (Desktop,
  Documents, Downloads...); init then says how to pick one (Cmd+Shift+5 >
  Options > Other Location). Once you add it, and after you choose the AI,
  init asks whether to
  [name screenshots by what they show](#naming-files-by-what-they-show)
  (`name: content`): it says where the text goes and that it costs one call
  per screenshot. The answer is yes by default when the model runs on this Mac,
  no otherwise; demo mode and `by-type` do not ask. `--screenshots original` or
  `--screenshots content` adds the folder and answers both questions without
  asking (with `--yes`, the only way).

When screenshots are saved to the Desktop (the macOS default) and the Desktop
is an input, they are classified like any image once old enough. To keep them
apart, save them to a folder of their own and add it with a fixed category.

**An input that cannot be read** (denied by macOS, deleted, on a disk not
connected) is skipped with a warning, and `flib status` counts it; the run
fails only when no input can be read. The Desktop, Documents and Downloads
each need their own macOS permission:
[troubleshooting](troubleshooting.md#macos-asks-about-the-desktop-or-documents).

### Naming files by what they show

With `name: content` on an input with a fixed `category`, the AI names each
file by what it shows: `Screenshot 2026-12-20 at 14.32.11.png` becomes
`2026-12-20_login-error-on-the-admin-panel.png`, filed in the input's
category as before. What is sent is what any file sends
([What leaves your Mac](privacy.md#what-leaves-your-mac)): the text OCR read
from it on your Mac, and the image itself only with `vision.enabled`. One
call per file, under the cost caps, the cache, `never_send`, the secret scan
and `privacy.descriptions` like every other.

- The AI is offered the input's category alone, and its answer cannot change
  it: a file is never sent to review for its confidence, which decides only
  whether it is renamed (`naming.rename_confidence_threshold`).
- The new name follows `naming.pattern`, dated by the file's own date (a
  screenshot's capture), also under a category with `rename: false`; the
  layout is the input's.
- A file with nothing to send (a screen recording, a screenshot with no text
  while vision is off or whose image cannot be prepared, a `never_send`
  match) keeps its name with no call, as without the option.
- The description is indexed, so search finds a screenshot by what it shows.
  The index marks these files `filed_by_rule` too, with the AI's answer:
  while the input names by content, `flib reprocess` asks again for a name,
  never for a category. `--apply-layout` leaves these files in the input's
  layout.
- `naming.keep_original`, or setting the input back to `name: original`,
  turns the option off (`flib check-config` warns about the first): files of
  the input are filed with no call again, and `flib reprocess` leaves the
  ones already named out, with no call, as it does files filed by rule. So
  does removing the input from the configuration.
- A correction (`flib fix`, or Review) clears the mark: the file becomes an
  ordinary one, the category you chose stays, and `flib reprocess` treats it
  like any corrected file.

## Sub-folders inside a category

An optional `layout` files a category into sub-folders:

```yaml
categories:
  - name: Images
    layout: "{year}/{month}"    # Images/2026/03/…
  - name: Contracts
    layout: "{issuer}"          # Contracts/Acme/…
  - name: Health
    layout: "{issuer}/{year}"   # Health/City Clinic/2026/…
```

- `{year}` and `{month}` (two digits): the date the document refers to, else
  the download date, else the day it was filed; the same date the file name
  gets.
- `{issuer}`: the organisation the document comes from, as the AI names it.
  The AI is asked never to give a private person's name; flib drops an answer
  holding a phone or document number. `{issuer}` stands alone between two `/`.

A part may add fixed text (`"Y{year}"`, `"{year}-{month}"`), up to three
levels. `flib check-config` refuses unknown placeholders, empty parts, `.`,
`..`, `:`, `\` and anything that would not make a plain folder name.

**An unknown value** (no issuer named) stops the file at the deepest folder
known: with `{year}/{issuer}` it goes to `Health/2026/`, with
`{issuer}/{year}` to `Health/`. So does a name already taken by something
that is not a real folder (a file, a symlink, an iCloud-only folder).

**The same company, the same folder.** Before making an issuer folder, flib
compares the name with the folders there, ignoring case, accents,
punctuation, a leading "The", a trailing `.com` or `.com.br`, and legal forms
(`Inc`, `Ltd`, `LLC`, `GmbH`, `Ltda`, `S.A.`...): `Acme Inc.`, `ACME`,
`Acme Ltda` and `acme.com` all join `Acme`. When exactly one folder is that
close, it also accepts a doubled letter or two swapped letters, never with
digits. One different letter, a plural, a different number or an extra word
is another company. The folder keeps the spelling it was made with; rename it
by hand if you prefer another, and flib follows. Of two folders for the same
company, a new file goes to the one flib made, else the oldest.

New files get a free name in their folder (`-2`, `-3`...); nothing is
replaced. Review, duplicates and sensitive files never get a layout.

### Applying a layout to files already organized

A new or changed layout affects new files. To file the library into it:

```sh
flib reprocess --apply-layout --simulate            # what would move; moves nothing
flib reprocess --apply-layout                       # asks, then moves
flib reprocess --apply-layout --category Images     # one category only
```

It does not ask the AI: the date and issuer come from the index (or a recent
cached answer). Files whose layout needs an issuer the index lacks stay where
they are; `--ask-issuer` asks the AI for it (with the cost, after asking) and
keeps only the issuer and date. Names are kept.

It never moves a file you placed yourself (one not where flib last put it):
the plan says "you moved or renamed it". To hand it back, `flib fix FILE
--category NAME` puts it at the category's top for the next run, or move it
into its layout folder yourself and run `flib reconcile`. The year and month
a file is filed under are kept from the day it is filed, so copying the
library to another disk or travelling to another time zone never moves it. A
category whose layout you removed gets its files back at its top. Everything
moved is one run for `flib undo`; emptied sub-folders are left in place. It
cannot be combined with `--rename-category` or `--remove-category`.

Plain `flib reprocess` follows layouts too. Moving a file between sub-folders
of its category is not a correction for `flib reconcile`; moving it into
another category's folder, at any depth, is. Search, filters, Finder tags,
`flib status` and the MCP tools work the same at any depth.

## Watch mode: organizing files as they arrive

```yaml
schedule:
  mode: watch                     # daily (the default) | watch | both
  watch_min_interval_minutes: 5   # at most one start every 5 minutes
  watch_quiet_seconds: 300        # an item must not have changed for this long
  watch_settle_minutes: 10        # give up on a download after this long without change
  watch_fallback_minutes: 30      # also look every 30 minutes (0 = never)
limits:
  max_cost_usd_per_day: 3.00      # automatic runs only; left out: 3 x max_cost_usd_per_run
  max_files_per_day: 1000         # only for a provider with unknown prices; left out: 5 x max_files_per_run
```

`flib schedule --mode watch` installs a second launchd agent: macOS starts
flib whenever an input folder changes.

- **Only the top level is watched**, which is all flib organizes.
- **Bursts are one run.** At most one start every
  `watch_min_interval_minutes`; ten files arriving together are one run.
- **Files are taken once they are done.** Downloads in progress
  (`.crdownload`, `.part`...) and Finder copies are left alone in every mode.
  A watch run also waits until an item has not changed for
  `watch_quiet_seconds` (never less than `limits.stable_seconds`), since a
  file written slowly under its final name (a torrent, `curl -o`, a screen
  recording) can pause for minutes. It goes on waiting while such items keep
  changing, up to 6 hours, and gives up after `watch_settle_minutes` without
  any change; the fallback start every `watch_fallback_minutes` picks up
  anything missed. Right before a move flib checks the item once more (size,
  modification time, inode, and for a file up to 32 MB its content).
- **What it cannot see:** a writer that pauses longer than
  `watch_quiet_seconds` and then goes on, or one that changes a large file
  while keeping its size and modification time. A file dated more than five
  minutes in the future is taken once its size and time stayed the same for
  the quiet time.
- **Nothing to do costs nothing.** A start that finds nothing new exits at
  once: no run, no AI call, no log. Files a watch run left (a failure, a cost
  cap) are tried again by one watch run the next day; a new arrival always
  goes ahead of them. `flib status` says how many wait and why.
- **Never two at once.** A watch run that finds another run going waits up to
  10 minutes, then gives way; so does the daily run. Runs by hand stop at once
  with "another flib process is running".
- **A cost cap per day.** On top of the per-run cap, the day's automatic runs
  (daily and watch, since local midnight) stop sending to the AI at
  `limits.max_cost_usd_per_day`. Fixed-category files, cached answers and
  duplicates still go ahead. `flib run` by hand is never held back. A remote
  `openai-compat` server with no prices configured records no cost, so
  automatic runs then see at most `limits.max_files_per_day` items a day;
  `flib schedule`, `flib check-config` and `flib doctor` warn about it.

The periodic summary comes only after the daily run, which is why `flib
schedule` and `flib init` suggest `both`. `flib schedule --status` shows the
mode and the folders watched. The folders are fixed when the agent is
installed: after you change `inputs`, run `flib schedule --refresh` (the
status commands remind you). Watch runs keep their own logs
(`watch-run-*.log`); `watch.out.log` is trimmed past about 1 MB. `--mode`
changes the mode; `--remove` stops both agents.

## Changing your rules

New files follow the configuration as it is when they arrive. After you change
categories, hints, naming rules or the model, file what is already organized
again:

```sh
flib reprocess --simulate          # classify and show what would move; moves nothing
flib reprocess                     # asks before sending, then before moving
flib reprocess --category study --since 2026-01-01 --rename
```

- It works on the library only (organized or in review), never on the input
  folders, and never sends a sensitive file, nor the content of one whose
  current or original name matches `never_send`.
- Before sending, it says how many files the cache answers and estimates the
  cost of the rest, and asks; `limits.max_cost_usd_per_run` still applies,
  and running it again goes on where it stopped. Then it shows the plan and
  asks again (`--yes` answers both). `--simulate` still sends (after the same
  question), caching the answers for the real run.
- A file whose answer did not change stays; one the AI is now unsure about
  stays in its category; one you put in a sub-folder stays unless its
  category changes. Names are kept unless `--rename`. The filters are those of
  `flib search` (`--category`, `--since`, `--until`, `--ext`).
- Your corrections win (a category or name set with `flib fix` or found by
  `flib reconcile`) unless `--override-corrections`.
- The questions come before flib takes its lock, so a scheduled run is never
  held up by an unanswered one. Only one `flib reprocess` runs at a time.
- Everything moved is one run: `flib undo` puts it all back, with the
  descriptions, tags and Finder tags it replaced. After a reprocess that
  changed nothing, plain `flib undo` refuses rather than undo an earlier run;
  name that run with `--run ID` if you meant it.

### Renaming or removing a category

Edit the configuration first; every command then warns that organized files
use a category it no longer has, and plain `flib reprocess` refuses until you
say what happened:

```sh
flib reprocess --rename-category Docs Documents    # move Docs/ into Documents/, no AI
flib reprocess --remove-category Misc              # reclassify Misc among the others
flib reprocess --remove-category Misc --to-review  # or send all of it to review
```

A rename keeps file names (a taken one gets `-2`), and your corrections follow
the new name. Files the AI is unsure about after a removal go to review.
`flib undo` reverts a migration like any reprocess, index included, and makes
the emptied folder again if you deleted it.

### Cleaning stored descriptions

A stored description, tag or name reason may hold a phone or document number
the AI copied from a picture. To clean them without asking the AI:

```sh
flib reprocess --scrub-descriptions --simulate   # list the files it would change
flib reprocess --scrub-descriptions              # asks, then cleans; no AI, no cost
```

It replaces what `privacy.descriptions: redact` replaces in new answers (see
[Privacy](privacy.md#what-leaves-your-mac)), in the index and the
classification cache. Nothing moves; search follows at once; embeddings of the
changed files are made again by the next run. `flib undo` puts the old text
back.

## Amounts, dates and issuers

With each answer the AI fills in what the document itself states: its kind,
issuer, amount and currency, document date, due date and the period it
refers to. A field the document does not state stays empty; the amount must
be the document's total or amount due, never a sum, balance, limit or unit
price. How flib reads what the AI wrote:

- **Amounts.** `1.234,56`, `1,234.56`, `1 234,56` and `1'234.56` are the same.
  A single separator followed by exactly three digits is a thousands
  separator, except in a currency with three decimals (`KWD`). `R$`, `US$`,
  `€` name a currency; a bare `$` names none. An amount without a currency,
  negative, with too many decimals, or that looks like an identifier (nine or
  more digits in a row) is dropped. Amounts are kept as integers in the
  currency's minor unit, so totals are exact.
- **Currencies** are ISO 4217 codes; **dates** `YYYY-MM-DD` (an impossible
  one is dropped); **periods** `YYYY-MM` or `YYYY` (`09/2026` reads as its
  month).
- **Kinds** come from a fixed list; `utility bill` reads as `bill`, a plural
  as its singular, anything else is dropped.

Document, account and ID numbers never get a field. `--period` and `--sum --by
month|year` use the period a document refers to, else the month of its date:
a bill for December 2025 issued in January 2026 counts for 2025. `--sum`
counts organized and review files, never duplicates or sensitive files, adds
up each currency on its own, and says how many matches state no amount.

### Filling in the fields of files already filed

```sh
flib reprocess --fill-fields --simulate        # shows the cost, asks, lists what it would record
flib reprocess --fill-fields                   # asks again before recording
flib reprocess --fill-fields --category Finance --since 2026-01-01
```

Only files with no fields are sent, after the cost is shown; cached answers
cost nothing. flib keeps only the fields: category, name, description and the
file's place stay, and nothing moves. `flib undo` clears what it recorded.

## What vision costs

Estimated on the default model (Claude Haiku 5.5, US$0.10 per million input
tokens, US$0.50 per million output). An image costs about
width × height / 750 input tokens:

| What is sent | Image tokens | Whole request, estimated |
| --- | --- | --- |
| Photo, 4:3, shrunk to 1568 × 1176 | ~2,460 | ~US$0.0005 |
| Screenshot, 16:10, shrunk to 1568 × 980 | ~2,050 | ~US$0.0005 |
| Scanned PDF, 3 pages | ~1,600-2,500 per page | ~US$0.001 |

"Whole request" adds about 1,000 tokens of instructions and metadata and a few
hundred output tokens. These are estimates from the published formula; the
cap counts the usage the API bills. Roughly 2,000 photos fit in the default
US$1 cap. Lowering `vision.max_image_px` lowers the cost quadratically
(1024 px: about 40% of it).
