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

Once flib runs by itself, the files it was not sure about wait in the review
folder, and you only see them if you look. `flib status` sums it up without
naming any file:

```text
--8<-- "en/status.txt"
```

It only reads (no lock, so it works while a run is going on, and before the
first one); `--json` gives the same for scripts.

You do not have to remember to run it: after a *scheduled* run, when a file
has waited in review or failed for two days or more, flib writes a one-line
summary to the run log and shows one macOS notification, such as "3 files
wait for review, 1 failed. Run `flib status` for details." It does this at
most once a week, and never after a `flib run` you started yourself. The
notification holds counts only, never a file name, because notifications show
on the lock screen. Change it under `summary:` in the configuration:
`notify: false` keeps only the log line, `every_days` and `min_age_days` set
how often and how patient.

The notification comes from "file-librarian", with its own icon: `flib
schedule` builds a tiny notifier app for it inside flib's own environment
(never in /Applications), with tools that ship with macOS, and posts one
first notification so macOS asks you then whether to allow it. Allow it (or
later, under System Settings > Notifications > file-librarian). If the app
cannot be built, notifications still come, shown as Script Editor;
`flib status` says which one is in use. If you never see the notification,
see [Troubleshooting](troubleshooting.md#no-notification-appears).

## The interface

```sh
flib ui                  # opens the default browser
flib ui --open review    # starts on another page: status, review, search, activity, settings
flib ui --no-browser     # prints a one-time link instead
flib ui --port 8765      # a fixed port (default: a free one)
```

`flib ui` opens a small interface in your browser, light or dark like your
Mac. It reads the same index as the command line, and it exists only while
you use it: it ends after 10 minutes without use (`ui.idle_minutes`), with
**End session**, or with Ctrl-C. One runs at a time: a second `flib ui --open
PAGE` opens that page in the one running (in the browser where it runs) and
exits. How it keeps the session to you is in
[Privacy and safety](privacy.md#the-interface-flib-ui).

![The Status page: 5 files in review, 1 failed, 1 sensitive file left in place,
1 duplicate set aside, the last run and this month's
cost](assets/screenshots/en/status.webp)

- **Status**: the counts of `flib status`.
- **Review**: the files waiting in the review folder, grouped by why they
  are there and what the AI suggested. For each one: **Accept** the
  suggestion, pick **another category** or a **new name** (the same as
  `flib fix`, so flib learns from it), **Put back where it was** (`flib undo`
  for that file: back in Downloads, where later runs leave it), and Open or
  Show in Finder to look first. A group with a suggestion has **Accept all**,
  which lists the files before moving them (at most 500 at a time, never one
  missing on disk), as one run that one Undo reverts.
- **Undo**: after each action, and for each run and move on Activity. It
  shows what will be put back, and where, and what will be skipped and why
  (moved again by a later run, edited since, its old place taken), before
  doing anything; it refuses what `flib undo` refuses, with the same reason.
  Undoing a correction also makes flib forget what it learned from it.
- **Search**: `flib search` with its filters (category and kind chips, the
  dates, the issuer, amounts, the due date, the period), Open and Show in
  Finder for each match, totals per currency as `flib search --sum` adds them
  up, and Export CSV. Sensitive files are never listed there; they are
  counted.
- **Activity**: the runs of the last 7, 30 or 90 days, by day: what each one
  moved where, duplicates set aside, sensitive files left in place (counted,
  never named), a wait for the Mac to be unlocked, and the cost.
- **Settings**: the essentials, without opening the file. When to organize
  (off, daily at a time, as files arrive, or both: `flib schedule` from the
  page), who classifies (a choice among the providers the file already
  allows, with what each one sends; the API key is shown only as set or not
  set), vision, text recognition and search by meaning (each says what
  leaves the Mac), Downloads and the Desktop as input folders (the Desktop
  with `flib init`'s careful rules), duplicates, categories (add, rename,
  remove, hint, sub-folders, or keep every file's original name), the cost
  caps, the summary notification, and the language (which is also the interface's: English or
  Brazilian Portuguese, from the next page on). Each change is checked as `flib
  check-config` checks it **before** it is written; a value it refuses is
  shown with its field and why, and nothing is written. Only the keys you
  changed are touched: your comments and the order of the file stay. The
  old file is kept as a backup next to it (`config.yaml.backup-<time>Z`, the
  latest 10), and **Restore the previous settings** puts it back after
  showing what changes. A category that holds files is renamed or removed
  with `flib reprocess --rename-category` / `--remove-category`, which move
  them: the page says so instead. Everything else (another folder or
  server, folder rules, the library's place) stays in the file; the page
  names it, opens it in a text editor, and points to `flib check-config` and
  `flib doctor`. If the file changed since the page was shown (edited by
  hand, another tab), nothing is saved and the page shows it as it is.

The pages work without JavaScript. A search goes in the form, not the
address, and Back and Forward work: they never repeat an action. Every
change goes through the same code, lock and journal as the command line,
so `flib undo` reverts it too. If a run is going on, an action says so and
does nothing; if a file changed since the page was shown (moved, undone,
handled in another tab), it is refused, never acted on. Nothing is ever
overwritten: a taken name gets the next free number. Sensitive files are
never listed or acted on.

## Review

![The Review page: four photos grouped under one suggestion, Work, with Accept
all; a recipe whose suggested category is not
configured](assets/screenshots/en/review.webp)

Each file in review says why it is there: the AI's confidence was below
`limits.confidence_threshold` (with the category it suggested), the AI chose a
category you have not configured, its category was removed
(`flib reprocess --remove-category --to-review`), or you moved it into the
review folder yourself. Decide in the interface, or from the terminal with
[`flib fix`](#teaching-it).

When the AI chose a category that is not set up ("Category not set up:
suggested Recipes"), the card offers **Add Recipes as a category and move it
there…** (and, for a group, all of them at once). A confirmation page says
exactly what happens: the category goes in the configuration file as if you had
added it on the Settings page (no hint, names from the naming pattern, no
sub-folders; the old file is kept as a backup), which folder it uses, and which
files move there. Undo puts the files back in review; the category stays, and
you can change or remove it in Settings. The name is always the AI's
suggestion, never typed on that page, and it is offered only when it is made of
letters from a to z (with accents or not), digits, single spaces and `- & ' + ( ) ,`,
and is not too close to one of your categories or to flib's own folders; else
the card says why, and you can still add a category of your own in Settings. From the terminal, the same is: add the category to
the `categories:` list in the configuration file, then `flib fix FILE --category Recipes`.
A configuration written by `flib init` has no such list (it uses your language's
defaults), and a list you write replaces the defaults entirely: copy them in
first (`config.example.yaml` has them, with their hints) and add yours below.
`flib check-config` shows the resulting list and names any default it no longer has.

At the left of each file is a small picture of it: an image, or the first page
of a PDF, drawn on your Mac by Quick Look, so a "photo, possibly of a
whiteboard" can be judged without opening it. Any other file, and any picture
that cannot be drawn, shows a plain page with the file's extension. The
pictures are kept in your account's private cache folder, never next to your
files, and go when their files leave review (when the Review page or `flib ui`
starts or ends, and after 30 days in any case).

## Search

![The Search page: "database" finds a database client's disk image in
Installers and two PDFs in Study, each with the description the AI
wrote](assets/screenshots/en/search.webp)

You find a file by what it is about, not only by its name: the index holds
the file's original and current names, its tags, and the description the AI
wrote after reading it. Every word of the query must match a name, the
description or a tag; accents are ignored and words match as prefixes.
Filters narrow the results and can be combined with each other and with a
query, or used without one, in which case matches are listed newest first:

- `--category NAME`: case-insensitive. Repeat it or separate names with commas
  to match any of them (`--category finance,contracts`).
- `--ext EXT`: with or without the dot (`pdf` or `.pdf`). Repeat it or use
  commas for several (`--ext jpg,png`).
- `--since DATE` / `--until DATE`: `YYYY-MM-DD`, both days included, in your
  local time. The date is when flib last processed the file (filed it, or sent
  it to review), not the date written in the document (`--period` filters by
  that, see [below](#amounts-dates-and-issuers)), nor the file's
  modification time.
- `--limit N`: at most this many results (20 by default, up to 500).

Documents can also be narrowed by what the AI read in them (kind, issuer,
amount, due date, period) and their amounts added up: see
[Bills and amounts](#bills-and-amounts).

```sh
flib search "lease" --category contracts --since 2026-01-01
flib search --ext pdf --until 2025-12-31 --json
```

An unknown category, a malformed extension or date, or `--since` after
`--until` stops with a message saying what is wrong.

```text
--8<-- "en/search.txt"
```

### Search by meaning (optional)

Word search finds "rental agreement" only if those words are in the index.
Semantic search also finds files by meaning: `flib search "rental agreement"
--semantic` finds a file described as an "addendum to an apartment lease". Each file gets
an *embedding*, a list of numbers that places texts with similar meaning close
together, and the query gets one too. The results of both searches are merged
(reciprocal rank fusion), so exact word matches still come first, and the
filters apply to both. It is off by default. To turn it on with
[Ollama](https://ollama.com) on this Mac:

1. `ollama pull embeddinggemma` (about 600 MB; multilingual).
2. In the configuration:

    ```yaml
    search:
      semantic:
        enabled: true
    ```

3. `flib search --reindex` to embed the files already indexed. After that,
   every `flib run` embeds the files it adds or changes.

Then search with `--semantic`, or set `search.semantic.default: true` to make
it the default (`--no-semantic` then searches by words only, for one search).
The MCP tool `search_files` takes the same choice as its `semantic` flag:
`true`, `false` (words only, even when the default is by meaning) or unset
(the default). With `--json`, and in MCP results, each file says how it was
found (`source`: `text`, `semantic` or `both`) and, when it has an embedding,
its `similarity` to the query.

A search by meaning always has a "nearest" file, even when nothing is related,
so files found **only** by meaning must be at least
`search.semantic.min_similarity` similar to the query (cosine, 0 to 1; 0.25 by
default). A file that matches the words always stays, however low its
similarity. When the floor leaves nothing, the search says "No close
matches; try other words or --no-semantic".

The right floor depends on the model. 0.25 was measured for `embeddinggemma`
on a synthetic corpus of 60 files in Portuguese and English and 32 queries:
it kept 43 of 45 related pairs (the two lost were loose ones, like "credit
card statement" for a bank statement, at 0.20) and dropped 98% of unrelated
ones, leaving on average about one unrelated file per query instead of 18.
For another model, search for a few things you know are there with `--json`,
look at the `similarity` of the files you wanted and of the ones you did not,
and set `min_similarity` between them; `0` turns the floor off.

`embeddinggemma` places a query and a document best when told which is which:
flib puts `task: search result | query: ` before a query and `title: none |
text: ` before a file's text, as its model card asks. Without them, unrelated
files scored nearly as high as related ones (median 0.22, and 5% above 0.34)
and no floor could tell them apart. Other models get no prefix unless
`search.semantic.query_prefix` and `document_prefix` say so (`""` turns one
off). Changing the document prefix embeds the library again on the next run.

What is embedded is only what the index already stores about a file: its
names, category, tags and the AI's description, never its content. A
sensitive file, or one matching `never_send`, is never embedded. Any server
with an OpenAI-compatible `/embeddings` endpoint works
(`search.semantic.base_url` and `model`). Its optional key comes from
`FLIB_EMBEDDINGS_API_KEY`, or the variable `search.semantic.api_key_env`
names, or `flib key set --provider embeddings`; never from the classification
provider's key. With a remote server, that index text and every semantic
query leave your Mac, `flib check-config` warns about it, and the cost is not
counted: check your server's prices. Anthropic has no embeddings endpoint, so
it cannot be used here.

If the embeddings server cannot be reached, or no file has an embedding yet,
the search says so in one line and searches by words. A run never fails
because of embeddings: what was not embedded is retried on the next run.
Changing `search.semantic.model` embeds the library again. Vectors are kept
in the same database and searched by brute force: about 0.1 s for 10,000
files and 0.6 s for 50,000.

### Search inside files (optional) { #search-inside-files }

Names and descriptions say what a file is; the words inside it say more. With
search inside files on, `flib search` also matches the text flib read in each
filed file, on this Mac, and says where:

```text
~/Downloads/Organized/Finance/scan-0042.pdf
  [Finance] was scan-0042.pdf
  An electricity bill from October.
  found in the text: page 3 (and 2 more)
```

It is off by default. To turn it on:

1. In the configuration:

    ```yaml
    search:
      text:
        enabled: true
    ```

2. `flib reindex` reads the files already filed (on this Mac; no AI provider
   is called, nothing is sent). It can take a while for a large library, most
   of it recognising text in images: `--simulate` says how many files and
   about how long, `--no-ocr` leaves images and scanned PDFs for later,
   `--minutes 10` or `--limit 500` stop early, and the next `flib reindex`
   goes on from there. A file that exists only in iCloud is never read. A file
   whose text recognition failed, or whose reading took too long, is read again
   1, 3 and 7 days later, then left as unreadable until it changes.

After that, every `flib run` indexes what it files, then reads older files
for `search.text.backfill_seconds` (60 by default; 10 in watch mode).

How it matches: each word of the query, in any case and with or without
accents (`orcamento` finds `orçamento`), must be in the file's name,
description, tags or text, and at least one in the text. In the text, a word
matches itself and its singular or plural (`contrato` finds `contratos` and
the other way round, `invoice` finds `invoices`), never part of a word:
`contrat` finds nothing in the text (it still matches names and
descriptions). A number matches the same whole number only. Words under 3
letters and the commonest words (the, para, que...) are ignored. There is no
phrase search: the index keeps no word order. Text written without spaces
between words (Chinese, Japanese, Thai) cannot really be searched. A word on
more than 50,000 pages or parts matches only the first 50,000 of them;
the search then says so, and files with it may be missing. Files whose name or description match come first; then the files
found by their text, those with every word on one page ahead.
`--no-text` searches names and descriptions only, for one search. With
`--json`, each file says `matched_in` (`name`, `description`, `tags`,
`text`), `text_where` (up to 5 pages, slides or parts, and how many) and
`text_state` (how much of it is indexed).

What is read is the text a run already reads to look for secrets: a PDF's
first 20 pages, up to `search.text.max_pages` (50) with `flib reindex`.
`flib inspect FILE` says how much of a file is indexed (`text index: 20 of 64
pages, 31204 characters, read 2026-11-29 (stopped early: pages_cap; the rest
is not searchable)`), or why not (`not indexed: excluded (by a name, a setting, or something like a secret in
it)`).
`flib status` gives the counts.

What the index keeps, and what someone with a copy of the database could
learn from it, is in [privacy](privacy.md#search-inside-files): marks of the
words made with a key in your Keychain, never the text. The words are never
read for files left in place as sensitive, `never_send` and
`search.text.exclude` patterns, or `search.text.exclude_categories`.
`flib reindex --forget-text` deletes the whole text index and its key.

The key is made by the first `flib run` or `flib reindex` with the option on,
in the login Keychain. A scheduled run never makes it, and if the Keychain is
locked it indexes nothing that time (the run itself goes on) and `flib
status` says why. If the key is lost, the index is useless: `flib reindex`
makes a new one and reads the files again. Search inside files needs SQLite
3.43 or later (Python's own, on current Macs); `flib check-config` says when
it cannot work.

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

`flib undo` puts duplicates back like any other move, removes only the Finder
tag flib added, and reverts fixes, reprocesses and what an assistant did over
[MCP](mcp.md). The interface's Activity page offers the same Undo for each run
and each move, and shows what will be put back, and where, before doing it.
[Privacy and safety](privacy.md#how-your-files-are-kept-safe) explains how the
journal makes that reliable.

A file goes back only into the very folder it came from. Undo refuses, and
says why, when that folder is now a symbolic link, is another folder put in
its place, cannot be read, or cannot be confirmed to be the same one (an
external drive whose volume flib cannot identify, after it was mounted
again); and, for a move made before flib 0.1.0 recorded which folder it was,
when another account could have changed the folder or anything on the way to
it. Each refusal says where the file is now: if the folder is yours, move the
file back by hand from there.

### Letting flib take a file again

Files `flib undo` put back stay where you put them: later runs leave them
alone, and `flib undo` says so. The same goes for a file that failed
`limits.max_attempts` times (3 by default; `flib status` lists it as "gave
up"), and for a new copy of a filed file you deleted that failed that many
times to take its place. To let flib file them after all, for example once you have fixed the
settings:

```sh
flib retry --simulate          # list the files flib leaves alone; change nothing
flib retry                     # list them, ask, and let the next run take them
flib retry PATH...             # only these files
```

`flib retry` moves nothing itself and changes only flib's index: the next
`flib run` (or `flib simulate`) takes those files like new ones, and a failed
one gets its attempts back. What that run moves, `flib undo` puts back as
usual. Without a terminal it asks nothing and refuses; add `--yes`.

When the provider is in trouble:

- **It refuses for load** (a rate limit, "overloaded", "busy, come back
  later"), **or cannot be reached at all** (Ollama not started, the Mac
  offline): flib waits and tries again; if that goes on, the run stops
  sending, says so in one line and leaves the rest for the next run, with no
  attempt counted. That is never a file's fault.
- **A server error, a connection that drops once made, or a timeout** can be
  the server's
  fault or the file's (an image a local model cannot read, for example): that
  file fails, with an attempt counted, and the run goes on with the others. One
  or two such files never hold up the rest.
- **Three files in a row** failing that way, with no answer between them, stop
  the run: the files not sent yet are left as they are, and those three wait a
  day, so the next run starts with others. A sensitive file or an answer from
  the cache between them changes nothing: the three that failed are the ones
  that wait.
- **The cost cap reached between a file's retries:** that file was sent and
  billed already, so it fails with an attempt counted (and waits like the
  others once out of attempts), and the files not sent yet wait for the next
  run, free. It is never sent first again on every run.
- **An answer flib cannot use** (a number out of range, a field of the wrong
  type, text a file steered the model into): that file fails as an invalid
  answer, and the run goes on with the others. No answer can stop a run.
- A file out of attempts on such errors is not given up on at once: it waits
  1 day, then 3, then 7 (plus a few hours, so files that failed together come
  back apart), skipped without a word until then, and when it comes back it is
  tried after the files that never failed, never stopping a run. If it still
  fails after the 7-day wait, it is left alone, as a file the AI could not
  answer for is. `flib status` says when it is tried next, or that it was
  given up on; `flib retry` tries it now.
- After a stop, `flib status`, the Status page and the menu bar item say the
  provider could not be used, until a file is classified again.

A rejected key or an account without credit stops the run before anything
moves.

### What `flib simulate` sends

To make its plan, `flib simulate` classifies the new files the way `flib run`
does, and it costs what classifying costs. Each file's name, size and download
date go to the provider, with the address it came from (without what follows
`?` or `#`, anything that looks like a token replaced) and up to
`provider.max_chars_per_file` characters of its text (4,000 by default; for a
folder, the names inside it; with vision, the image or first scanned pages).
Your earlier category corrections go along as examples (a file's kind and
extension, and the categories before and after). A file matching `never_send`
goes without its text and with only the site it came from; a sensitive file is
never sent. Before sending, it says how many files go where and what that
costs, about and at most (every answer as long as allowed and every retry
billed), and asks first, with no as the default (as `flib reprocess` does).
At the end it says what was sent, and how many answers came back: when the
provider refused some (overloaded, or limiting the rate), only those are
reused. The answers are kept for 7
days, so the `flib run` that follows pays nothing for them. With a provider on
this Mac (Ollama with a local model, or a server on this Mac) nothing leaves
the Mac and it does not ask; an Ollama cloud model (`…:cloud`) is not local.
While a `flib run` is going on, it stops before sending (that run is sending
the same files): try again when it finishes.

### In scripts: questions and `--yes`

`flib simulate`, the trial of `flib init`, `flib reprocess` and `flib retry`
ask before they send files or change anything, and one rule decides whether
they can: a question is asked when the command's **input** is a terminal (a
keyboard), wherever its output goes. So `flib simulate | less` and `flib
simulate > plan.txt` still ask, on the terminal (the question and what it is
about go to stderr, and the pipe or the file gets only the plan). When the
input is not a terminal (a script, cron, launchd), the command sends and
changes nothing, and stops with exit status 1 and a line saying to add `--yes`:

```sh
flib simulate --yes > plan.txt    # sends without asking: for a script
flib retry --yes
flib reprocess --yes
```

`flib init --yes` never sends a file for its trial to a provider off this Mac;
`flib simulate --yes` does, after you have seen what it sends.

`flib run` sends without asking: running it is the decision to classify, and
by then `flib simulate` (or `flib check-config`, which says what leaves the Mac)
has shown what goes where. Simulate asks because it is the look before that
decision.

## Teaching it

When a file lands in the wrong place, correct it:

```sh
flib fix ~/Downloads/Organized/Other/scan.pdf --category Finance
flib fix ~/Downloads/Organized/_Review/document.pdf --category Contracts --name lease-2026
```

The file moves, the index, search and the Finder tag follow, and `flib undo`
reverts it like a run. Moving or renaming a file by hand works too: run
`flib reconcile` and the index catches up. Both kinds of correction are sent
as examples with later requests, so the classifier stops repeating the
mistake (`provider.max_examples`, 10 by default; `0` sends none).

The categories are a closed list, and each category's `hint` in the
configuration is the main lever for fixing wrong classifications. After you
change categories, hints, naming rules or the model, `flib reprocess` files
what is already organized again:

```sh
flib reprocess --simulate          # classify and show what would move; moves nothing
flib reprocess                     # asks before sending, then before moving
flib reprocess --rename-category Docs Documents   # after renaming a category in the config
flib reprocess --remove-category Misc             # after removing one
```

It asks before it sends anything (with a cost estimate) and before it moves
anything, keeps your corrections and file names unless told otherwise, and
`flib undo` puts the whole reprocess back. The details are in
[the guide](guide.md#changing-your-rules).

## Or as files arrive (watch mode)

```sh
flib schedule --mode watch    # run a few minutes after something arrives in an input folder
flib schedule --mode both     # watch, with the daily run as a safety net
```

In watch mode macOS starts flib when an input folder changes, at most once
every `schedule.watch_min_interval_minutes` (5). It takes an item only once
it has not changed for `schedule.watch_quiet_seconds` (5 minutes, as slow
copies and torrents pause), waits for downloads in progress (`.crdownload`,
`.part`, a Finder copy...) as long as they keep changing, and then runs
once for everything that arrived: ten files at once are one run.
When nothing new is ready (for example right after flib's own moves) it
exits at once, with no run and no AI call. macOS watches only the top level
of each input folder, which is all flib organizes anyway, and flib also
looks every `schedule.watch_fallback_minutes` (30) for anything missed. Automatic runs
(daily and watch) also keep to `limits.max_cost_usd_per_day` (three times
the per-run cap by default); once today's cost reaches it they send nothing
more to the AI until midnight, and `flib status` says so. The periodic
summary comes only after the daily run, so `both` is the mode to pick if you
want it. Set `schedule.mode` in the configuration
to make the mode the default for `flib schedule`; `--refresh` and `--at`
keep the mode installed and `--remove` stops both. Details, and what flib
cannot detect: [the guide](guide.md#watch-mode-organizing-files-as-they-arrive).

## Bills and amounts

Bills, invoices, receipts, payslips and taxes are filed like any other file.
For every document, flib also keeps a few facts it states (its kind, issuer,
amount and dates); for these ones, that lets you find them by those facts and
add up what you paid.

### Amounts, dates and issuers

When flib files a document, the AI also notes what the document itself
states, and leaves out what it does not (it is asked never to guess):

- `kind`: one of `bill`, `receipt`, `invoice`, `statement`, `contract`,
  `payslip`, `tax`, `ticket`, `policy`, `report`, `form`, `letter`,
  `manual`, `other`;
- `issuer`: the organisation it comes from (never a private person);
- `amount` and `currency`: the total or amount due (not a balance or any
  other number), with its ISO 4217 code;
- `document_date`, `due_date`, and `period`: the month or year it refers to
  (the billing month of a bill, the tax year).

Numbers are read whatever the format (`1.234,56`, `1,234.56`, `R$`, `€`);
a value flib cannot read is dropped, never guessed, and document, account and
ID numbers are never kept. Results show the fields on one line
(`bill · Power Co · USD 103.91 · due 2026-09-20 · for 2026-08`), and these
filters combine with the others and with a query:

- `--issuer NAME`: case, accents, punctuation and legal forms (`Inc`, `Ltd`,
  `S.A.`) do not matter, so `--issuer "power co"` finds `POWER CO, Inc.`;
- `--kind KIND`: repeat it or use commas for any of several;
- `--min-amount N` / `--max-amount N`, both included; `--currency CODE`;
- `--due-before DATE` / `--due-after DATE`, the day itself excluded;
- `--period 2026` or `--period 2026-09`: the period the document refers to,
  else the month of its date.

`--sum` adds up the amounts of every match instead of listing them, per
currency (two currencies are never added together), and `--by issuer`,
`month`, `year`, `kind` or `category` groups the totals. `--sum` with no
words or filter adds up every filed document:

```sh
flib search --sum --by kind                             # everything, per kind of document
flib search --issuer "Power Co" --period 2026 --sum     # what did I pay Power Co in 2026?
flib search --kind bill --period 2026 --sum --by month --json
flib search --kind bill --due-after 2026-11-20          # bills stating a later due date
```

```text
--8<-- "en/search-sum.txt"
```

Files filed before flib kept these fields have none: `flib reprocess
--fill-fields` asks the AI about those files only, after showing the cost,
records the fields in the index (nothing moves, categories and names stay)
and `flib undo` reverts it. With `--sum`, a query matches words only, not
meaning. More in [the guide](guide.md#amounts-dates-and-issuers).
