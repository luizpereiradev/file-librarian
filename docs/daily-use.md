# Daily use

```sh
flib simulate             # the plan for your real folder; nothing moves, files go to the AI to plan
flib run                  # organize now
flib undo                 # revert the last run (--run ID for another, --file PATH for one file)
flib search "lease"       # find a file again by what it is about
flib status               # what waits for you
flib ui                   # the same, in your browser
```

Files the AI is not sure about go to the review folder (`_Review` inside
`~/Downloads/Organized` by default) for you to decide.

## What waits for you

`flib status` sums up what waits for you, without naming any file:

```text
--8<-- "en/status.txt"
```

It only reads (no lock, so it works during a run and before the first one);
`--json` gives the same for scripts.

After a *scheduled* run, when a file has waited in review or failed for two
days or more, flib writes a one-line summary to the run log and shows one
macOS notification ("3 files wait for review, 1 failed. Run `flib status` for
details."), at most once a week and never after a run you started yourself.
It holds counts only, since notifications show on the lock screen. Under
`summary:`, `notify: false` keeps only the log line, and `every_days` and
`min_age_days` set how often and how patient. The notification comes from a
tiny "file-librarian" app `flib schedule` builds with macOS's own tools, which
posts one first notification so macOS asks you to allow it; if you never see
it, see [Troubleshooting](troubleshooting.md#no-notification-appears).

## The interface

```sh
flib ui                  # opens the default browser
flib ui --open review    # starts on another page: status, review, search, activity, settings
flib ui --no-browser     # prints a one-time link instead
flib ui --port 8765      # a fixed port (default: a free one)
```

`flib ui` opens a small interface in your browser that exists only while you
use it: it ends after 10 minutes without use (`ui.idle_minutes`), with **End
session**, or with Ctrl-C. One runs at a time; a second `flib ui --open PAGE`
opens that page in the one running. How it keeps the session to you is in
[Privacy and safety](privacy.md#the-interface-flib-ui).

![The Status page: 5 files in review, 1 failed, 1 sensitive file left in place,
1 duplicate set aside, the last run and this month's
cost](assets/screenshots/en/status.webp)

- **Status**: the counts of `flib status`, and [Organize now](#organize-now).
- **Review**: the files in review, grouped by why and by the AI's suggestion
  ([below](#review)).
- **Undo**: after each action, and for each run and move on Activity. It shows
  what will go back where, and what will be skipped and why, before doing
  anything; it refuses what `flib undo` refuses. Undoing a correction also
  makes flib forget what it learned from it.
- **Search**: `flib search` with its filters, Open and Show in Finder, totals
  per currency, and Export CSV. Sensitive files are counted, never listed.
- **Activity**: the runs of the last 7, 30 or 90 days: what each moved where,
  duplicates set aside, sensitive files left in place (counted), a wait for
  the Mac to be unlocked, and the cost.
- **Settings**: the essentials without opening the file: when to organize,
  who classifies (among the providers the file allows; an API key shows only
  as set or not), vision, text recognition, search by meaning, Downloads and
  the Desktop as inputs, duplicates, categories (add, rename, remove, hint,
  sub-folders, keep original names), cost caps, the summary, and the
  language. Each change is checked as `flib check-config` checks it before
  anything is written; only the keys you changed are touched, comments
  included; the old file is kept as a backup (`config.yaml.backup-<time>Z`,
  the latest 10) and **Restore the previous settings** puts it back. A
  category that holds files is renamed or removed with `flib reprocess`, and
  anything else (another folder or server, folder rules, the library's place)
  stays in the file, which the page opens in a text editor. If the file
  changed since the page was shown (edited by hand, another tab), nothing is
  saved and the page shows what differs.

The pages work without JavaScript, and Back and Forward never repeat an
action. Every change goes through the same code, lock and journal as the
command line, so `flib undo` reverts it too. During a run an action says so
and does nothing; a file that changed since the page was shown is refused;
nothing is ever overwritten.

### Organize now

**Organize now…** on the Status page runs `flib run` without a terminal. It
first shows what will happen: the new items in your input folders, the
duplicates, what waits for a later run, what stays where it is and why (such
as files macOS protects while the Mac is locked), and who classifies them.
When the provider is not on this Mac, it says where each file goes and what
goes with it, as `flib simulate` does, and the cost cap; nothing is sent until
you press **Send and organize**. The run uses your saved settings only, with
the same lock, journal, cost cap and sensitive-file rules, and goes on even if
the interface closes. Status shows it going on, then what it did, with
Activity and Undo. A run already going on, folders or settings changed since
the confirmation, or no provider ready (with a link to Settings) are said, and
nothing is started. Items that arrive before the run starts are organized too,
as by any run; a run that failed can be tried again from Organize now.

## Review

![The Review page: four photos grouped under one suggestion, Work, with Accept
all; a recipe whose suggested category is not
configured](assets/screenshots/en/review.webp)

Each file in review says why it is there: the AI's confidence was below
`limits.confidence_threshold` (with the category it suggested), the category
chosen for it (by the AI, or [by type](providers.md#no-ai-by-type) with no AI) is
not configured, its category was removed (`flib reprocess
--remove-category --to-review`), you moved it there yourself, or flib could
not read it to check it for secrets. For each one: **Accept** the suggestion,
pick **another category** or a **new name** (as `flib fix` does, so flib
learns from it), **Put back where it was** (`flib undo` for that file), or
Open and Show in Finder to look first. **Accept all** lists a group's files
before moving them (at most 500 at a time), as one run one Undo reverts. From
the terminal, use [`flib fix`](#teaching-it).

When the category chosen for a file is not set up ("Category not set up:
suggested Recipes"), the card offers **Add Recipes as a category and move it
there…**. A confirmation page says what happens: the category goes in the
configuration file as from the Settings page (no hint, the naming pattern, no
sub-folders; the old file kept as a backup), and which files move. Undo puts
the files back in review; the category stays. The name is always the one
suggested, by the AI or for the file's type, offered only when it is made of letters a to z (with or without
accents), digits, single spaces and `- & ' + ( ) ,` and is not too close to
one of your categories or flib's own folders; otherwise the card says why.

From the terminal: add the category to `categories:` in the configuration,
then `flib fix FILE --category Recipes`. A configuration from `flib init` has
no such list (it uses your language's defaults), and a list you write
replaces the defaults entirely: copy them in from `config.example.yaml` first.
`flib check-config` shows the resulting list.

Each card shows a small picture of an image or a PDF's first page, drawn on
your Mac by Quick Look; any other file shows its extension. The pictures are
kept in your account's private cache folder and removed when their files
leave review, and after 30 days in any case.

## Search

![The Search page: "database" finds a database client's disk image in
Installers and two PDFs in Study, each with the description the AI
wrote](assets/screenshots/en/search.webp)

The index holds each file's original and current names, its tags and the
description the AI wrote after reading it. Every word of the query must match
one of them; accents are ignored and words match as prefixes. Filters combine
with each other and with a query, or work without one (newest first):

- `--category NAME`: case-insensitive; repeat it or use commas for any of
  several (`--category study,work`).
- `--ext EXT`: with or without the dot; repeat it or use commas.
- `--since DATE` / `--until DATE`: `YYYY-MM-DD`, both days included, in local
  time: when flib last processed the file, not the document's own date
  (`--period`, [below](#amounts-dates-and-issuers)).
- `--limit N`: at most this many results (20 by default, up to 500).
- The fields the AI read (kind, issuer, amount, due date, period):
  [Amounts and dates](#amounts-and-dates).

```sh
flib search "lease" --category contracts --since 2026-01-01
flib search --ext pdf --until 2025-12-31 --json
```

A bad category, extension or date stops with a message saying what is wrong.

```text
--8<-- "en/search.txt"
```

### Search by meaning (optional)

Word search finds "rental agreement" only if those words are in the index.
`flib search "rental agreement" --semantic` also finds a file described as an
"addendum to an apartment lease": each file gets an *embedding* (numbers that
place similar meanings close together), and the results of both searches are
merged so exact word matches still come first. It is off by default. With
[Ollama](https://ollama.com) on this Mac:

1. `ollama pull embeddinggemma` (about 600 MB; multilingual).
2. In the configuration:

    ```yaml
    search:
      semantic:
        enabled: true
    ```

3. `flib search --reindex` embeds the files already indexed; every `flib run`
   then embeds what it adds or changes.

Search with `--semantic`, or set `search.semantic.default: true` (then
`--no-semantic` searches by words for one search). With `--json`, and over
MCP, each file says how it was found (`source`: `text`, `semantic` or `both`)
and its `similarity`.

- **A floor.** Files found only by meaning must be at least
  `search.semantic.min_similarity` similar (cosine, 0.25 by default), since a
  search by meaning always has a nearest file; a file that matches the words
  always stays. 0.25 was measured for `embeddinggemma` on a synthetic corpus:
  it kept 43 of 45 related pairs and dropped 98% of unrelated ones. For
  another model, look at the `similarity` of files you wanted and did not
  with `--json` and set the floor between them; `0` turns it off.
- **Prefixes.** `embeddinggemma` gets `task: search result | query: ` before a
  query and `title: none | text: ` before a file's text, as its model card
  asks; other models get none unless `search.semantic.query_prefix` and
  `document_prefix` say so. Changing the document prefix or the model embeds
  the library again.
- **What is embedded** is what the index already stores (names, category,
  tags, description), never content, and never for a sensitive or
  `never_send` file. Any server with an OpenAI-compatible `/embeddings`
  endpoint works (`search.semantic.base_url`, `model`); its optional key
  comes from `FLIB_EMBEDDINGS_API_KEY`, the variable `search.semantic.api_key_env`
  names, or `flib key set --provider embeddings`, never from the
  classification key. A remote server receives that text and every query,
  `flib check-config` warns, and its cost is not counted. Anthropic has no
  embeddings endpoint.
- **Failures.** If the server cannot be reached, the search says so and
  searches by words; a run never fails because of embeddings. Search is brute
  force: about 0.1 s for 10,000 files, 0.6 s for 50,000.

### Search inside files (optional) { #search-inside-files }

With search inside files on, `flib search` also matches the text flib read in
each filed file, on this Mac, and says where:

```text
~/Downloads/Organized/Study/scan-0042.pdf
  [Study] was scan-0042.pdf
  Lecture notes on cell biology, week 3.
  found in the text: page 3 (and 2 more)
```

It is off by default. What the index keeps (marks of words made with a key in
your Keychain, never the text), what a copy of the database could reveal, and
what `--forget-text` removes are on the [privacy](privacy.md#search-inside-files)
page. To turn it on:

1. In the configuration:

    ```yaml
    search:
      text:
        enabled: true
    ```

2. `flib reindex` reads the files already filed, on this Mac (no AI provider
   is called, nothing is sent). For a large library it takes a while, mostly
   recognising text in images: `--simulate` says how many files and about how
   long, `--no-ocr` leaves images and scanned PDFs for later, `--minutes 10` or
   `--limit 500` stop early, and the next `flib reindex` goes on from there.
   An iCloud-only file is never read. A file whose text recognition failed, or
   whose reading took too long, is read again 1, 3 and 7 days later, then left
   as unreadable until it changes.

After that, every `flib run` indexes what it files, then reads older files for
`search.text.backfill_seconds` (60; 10 in watch mode). The key is made by the
first `flib run` or `flib reindex` with the option on, never by a scheduled
run; with the Keychain locked a run indexes nothing that time and `flib
status` says why. A lost key makes the index useless: `flib reindex` makes a
new one and reads the files again. It needs SQLite 3.43 or later (Python's
own, on current Macs); `flib check-config` says when it cannot work.

**How it matches.** Each word of the query, in any case and with or without
accents (`orcamento` finds `orçamento`), must be in the file's name,
description, tags or text, and at least one in the text. In the text a word
matches itself and its singular or plural (`contrato` finds `contratos`,
`manual` finds `manuals`), never part of a word (`contrat` finds nothing
there), and a number matches the same whole number only. Words under 3
letters and the commonest words (the, para, que...) are ignored; there is no
phrase search; text without spaces between words (Chinese, Japanese, Thai)
cannot really be searched. A word on more than 50,000 pages or parts matches
only the first 50,000, and the search says files may be missing. Files whose
name or description match come first, then those found by their text, every
word on one page first. `--no-text` leaves the text out for one search. With
`--json`, each file says `matched_in`, `text_where` (up to 5 pages, slides or
parts) and `text_state`.

`flib inspect FILE` says how much of a file is indexed, or why not; `flib
status` gives the counts.

The Search page of `flib ui` matches inside files the same way, from the same
box, and says where each file was found ("Found in the name and inside the
file (page 3)"), never a line of its text. It reads the key at the first
search that needs it and never makes one; with the Keychain locked or no key
yet, it searches names, descriptions and tags and says why in one line.

## Activity and undo

![The Activity page: the runs of the last seven days by day, what each moved
where, a fix by hand, an undone move, and the
cost](assets/screenshots/en/activity.webp)

Every run is recorded and can be undone, except files you changed or moved
afterwards, which are skipped and listed:

```sh
flib undo                     # the last run
flib undo --run 12            # another run (its number is on the Activity page)
flib undo --file PATH         # the last operation on one file
```

`flib undo` puts duplicates back like any move, removes only the Finder tag
flib added, and reverts fixes, reprocesses and what an assistant did over
[MCP](mcp.md). A file goes back only into the very folder it came from: undo
refuses, saying where the file is now, when that folder is now a symbolic
link or another folder, cannot be read, or cannot be confirmed to be the same
one (an external drive mounted again that flib cannot identify), or, for a
move journaled before flib recorded which folder it came from, when another
account could have changed that folder or anything on the way to it. How the
journal makes undo reliable is in
[Privacy and safety](privacy.md#how-your-files-are-kept-safe).

### Letting flib take a file again

Files `flib undo` put back stay where you put them: later runs leave them
alone. So do a file that failed `limits.max_attempts` times (3; `flib status`
says "gave up") and a new copy of a filed file you deleted that failed that
often to take its place. To let flib file them after all:

```sh
flib retry --simulate          # list the files flib leaves alone; change nothing
flib retry                     # list them, ask, and let the next run take them
flib retry PATH...             # only these files
```

`flib retry` changes only flib's index: the next run takes those files like
new ones, a failed one with its attempts back.

**When the provider is in trouble:**

- **It refuses for load or cannot be reached** (a rate limit, "overloaded",
  Ollama not started, the Mac offline): flib waits and retries; if that goes
  on, the run stops sending and leaves the rest for the next run, with no
  attempt counted.
- **A server error, a dropped connection or a timeout** may be the file's
  fault: that file fails, with an attempt counted, and the run goes on.
  **Three files in a row** failing that way stop the run, and those three wait
  a day so the next run starts with others.
- **The cost cap reached between a file's retries:** that file was billed
  already, so it fails with an attempt counted; the files not sent yet wait
  for the next run.
- **An answer flib cannot use** (a value out of range, the wrong type, text a
  file steered the model into) fails that file only; no answer can stop a run.
- A file out of attempts on server errors is tried again 1, 3 and 7 days later
  (plus a few hours), after the files that never failed; after that it is left
  alone. `flib status` says when it is tried next; `flib retry` tries it now.
- After a stop, `flib status`, the Status page and the menu bar item say the
  provider could not be used, until a file is classified again. A rejected key
  or an account without credit stops the run before anything moves.

### What `flib simulate` sends

`flib simulate` classifies the new files as `flib run` does, so it sends what
a run sends ([What leaves your Mac](privacy.md#what-leaves-your-mac)) and costs
what classifying costs. Before sending, it says how many files go where and
what that costs (about and at most), and asks, no being the default. With a
provider on this Mac it does not ask; an Ollama cloud model, or a `base_url`
on another machine, is not on this Mac, so it asks. At the end it says what was sent and how
many answers came back. The answers are kept for 7 days, so the `flib run`
that follows pays nothing for them. During a `flib run`, it stops before
sending.

### In scripts: questions and `--yes`

`flib simulate`, the trial of `flib init`, `flib reprocess` and `flib retry`
ask before they send files or change anything, when their **input** is a
terminal, wherever the output goes (`flib simulate | less` still asks; the
question goes to stderr). Without a terminal (a script, cron, launchd) they
send and change nothing and exit with status 1, saying to add `--yes`:

```sh
flib simulate --yes > plan.txt    # sends without asking: for a script
flib retry --yes
flib reprocess --yes
```

`flib init --yes` never sends a file for its trial to a provider off this Mac.
`flib run` sends without asking: running it is the decision to classify.

## Teaching it

When a file lands in the wrong place, correct it:

```sh
flib fix ~/Downloads/Organized/Other/scan.pdf --category Study
flib fix ~/Downloads/Organized/_Review/document.pdf --category Contracts --name lease-2026
```

The file moves (a taken name gets `-2`; a change of capitals only renames in
place; a new name without its extension keeps it, and one that would change
it is refused unless you add `--change-extension`; the Review page always
keeps it), the index, search and Finder tag follow, and
`flib undo` reverts it. If flib is interrupted mid-fix, the next command
finishes the whole fix or leaves the file as it was. Moving or renaming a file
by hand works too: run `flib reconcile` and the index catches up. Category
corrections are sent as examples with later requests
(`provider.max_examples`, 10, up to 50; `0` sends none), so the classifier
stops repeating the mistake.

Each category's `hint` in the configuration is the main lever for wrong
classifications. After you change categories, hints, naming rules or the
model, `flib reprocess` files what is already organized again, asking before
it sends (with a cost estimate) and before it moves; your corrections and file
names are kept, and `flib undo` puts it all back:

```sh
flib reprocess --simulate          # classify and show what would move; moves nothing
flib reprocess                     # asks before sending, then before moving
flib reprocess --rename-category Docs Documents   # after renaming a category in the config
flib reprocess --remove-category Misc             # after removing one
```

Filters, migrations, layouts and the other options:
[the guide](guide.md#changing-your-rules).

## Or as files arrive (watch mode)

```sh
flib schedule --mode watch    # run a few minutes after something arrives in an input folder
flib schedule --mode both     # watch, with the daily run as a safety net
```

macOS starts flib when an input folder changes, at most once every
`schedule.watch_min_interval_minutes` (5). flib takes an item once it has not
changed for `schedule.watch_quiet_seconds` (5 minutes), waits for downloads
in progress, and runs once for everything that arrived. A start with nothing
new costs nothing. Automatic runs keep to `limits.max_cost_usd_per_day` (three
times the per-run cap). The periodic summary comes only after the daily run,
so pick `both` if you want it. Every setting, and what flib cannot detect:
[the guide](guide.md#watch-mode-organizing-files-as-they-arrive).

## Amounts and dates

For every document, flib also keeps a few facts it states, so you can find a
contract, a ticket or a receipt by them and add up amounts.

### Amounts, dates and issuers

The AI notes what the document itself states, and leaves out what it does not
(it is asked never to guess):

- `kind`: one of `bill`, `receipt`, `invoice`, `statement`, `contract`,
  `payslip`, `tax`, `ticket`, `policy`, `report`, `form`, `letter`,
  `manual`, `other`;
- `issuer`: the organisation it comes from (never a private person);
- `amount` and `currency`: the total or amount due, with its ISO 4217 code;
- `document_date`, `due_date`, and `period`: the month or year it refers to
  (a bill's billing month, a tax year).

A value flib cannot read is dropped, never guessed, and document, account and
ID numbers are never kept ([how values are read](guide.md#amounts-dates-and-issuers)).
Results show the fields on one line
(`bill · Power Co · USD 103.91 · due 2026-09-20 · for 2026-08`). Filters,
combined with the others and with a query:

- `--issuer NAME`: case, accents, punctuation and legal forms do not matter
  (`--issuer "power co"` finds `POWER CO, Inc.`);
- `--kind KIND`: repeat it or use commas for any of several;
- `--min-amount N` / `--max-amount N`, both included; `--currency CODE`;
- `--due-before DATE` / `--due-after DATE`, the day itself excluded;
- `--period 2026` or `--period 2026-09`: the period the document refers to,
  else the month of its date.

`--sum` adds up the amounts of every match instead of listing them, per
currency (never across currencies); `--by issuer`, `month`, `year`, `kind` or
`category` groups the totals. With `--sum`, a query matches words only, not
meaning:

```sh
flib search --sum --by kind                             # everything, per kind of document
flib search --issuer "Power Co" --period 2026 --sum     # what did I pay Power Co in 2026?
flib search --kind invoice --period 2026 --sum --by month --json
flib search --kind invoice --due-after 2026-11-20       # invoices due after that day
```

```text
--8<-- "en/search-sum.txt"
```

Files filed before flib kept these fields have none:
[`flib reprocess --fill-fields`](guide.md#filling-in-the-fields-of-files-already-filed)
asks the AI about those only.
