# Architecture

The design and the invariants the code keeps; the docstrings say how, and the
tests named here check each invariant.

flib is a linear pipeline of six stages. Only one, the classifier, uses AI.
Each stage is a module with typed input and output (`models.py`), so each can
be tested and replaced on its own.

```text
 input folders
      │
 1. Scanner      scanner.py,       new, stable items (by SHA-256); folders and .app as one unit;
      │          hashing.py        iCloud-only items and files locked by Data Protection skipped;
      │                            duplicates found here, never classified; each input's rules;
      │                            fixed-category inputs skip stage 3
 2. Extractor    context.py,       FileContext: metadata, download origin, text excerpt;
      │          extractors/,      secret detection: a sensitive file stops here and stays put;
      │          sensitive.py      images and scanned PDFs read by local OCR (macOS Vision)
 3. Classifier   classifier.py,    Classification (schema-validated): category, name, description,
      │          providers/        tags, confidence, structured fields; rate limits, retries,
      │                            timeouts, cost cap; with vision, an image or first pages
 4. Planner      planner.py        Operations: naming pattern, rename policy, collisions,
      │                            layouts, low confidence → review.   `flib simulate` stops here
 5. Executor     executor.py,      record "planned" → move → mark "done"; crash recovery;
      │          fsops.py          another volume: copy → verify → place → delete, each journaled
 6. Indexer      db/, search.py,   file record, FTS index, category as Finder tag;
                 finder_tags.py,   with semantic search on, vectors for new and changed rows
                 embeddings.py
```

`pipeline.py` chains the stages for `flib run` and `flib simulate`. A real run
holds the single-instance lock (`lock.py`) from its first read of the index to
its last write, and first finishes any move a crash interrupted.

## The one rule

**The model never gets access to the file system.** Stage 3 returns data;
stage 4 decides whether that data is valid and what it means on disk. A
category not in the configuration, a malformed answer or a low confidence
never becomes an action: the file goes to review. Names are sanitized and
destinations are always inside the configured category folders, which is also
the defence against text in a file trying to instruct the model.

The same text reaches an assistant through the MCP server, which is read-only
by default for that reason (see [The MCP server](#the-mcp-server)). Past
corrections sent to the model carry no text from a file or the model (only a
file's kind, its extension and the categories before and after;
`classifier.correction_examples`), so one hostile file cannot write the
instructions later files are classified under. The excerpt itself is framed by
tags with a random id per request, and any such tag inside it is defused
(`providers/prompt.py`).

## Safety guarantees

- **Nothing is deleted and nothing is overwritten.** The only removal is the
  source of a cross-volume move, after the copy's hash is verified.
  `fsops.py` is the only code that moves, copies or deletes the user's files.
- **Every move is journaled.** It is written to `operations` as `planned`
  before it runs and marked `done` after, so a crash mid-run is recoverable
  and every run can be undone. Recovery looks for the file under the
  journaled name spelled exactly (a case-insensitive volume would otherwise
  answer for `A.pdf` with `a.pdf`). An entry that fails to recover is logged
  and left; it never stops a run.
- **A fix and a reprocess move are all or nothing.** The journal entry also
  records the status and category the file gets; the file's row changes only
  in the transaction that marks the entry `done`, once the file is at its
  destination. After a crash, recovery finishes the whole change (row,
  correction, Finder tags) if the file got there, and otherwise fails the
  entry and leaves the row as it was.
- **Layouts stay inside their category.** A `layout` adds at most three
  sub-folders below the category's folder, each a plain name (or a real folder
  already there, as the disk spells it), made by `fsops.ensure_folder`, which
  refuses a symlink on the way. Something that is not a real folder stops the
  layout there. `--apply-layout` moves only `organized` files flib placed: a
  file not where its last journaled move put it is the user's.
- **Undo checks before it acts.** `flib undo` walks a run's operations in
  reverse, checks each file's hash, and skips (and lists) files edited since,
  files whose original path is taken, and files whose original folder is no
  longer the very folder they came from (see [Known limits](#known-limits)).
- **Nothing only in iCloud is read, hashed or listed**, since that would make
  macOS download it. The scanner, `flib reconcile` and `flib inspect` look at
  the `lstat` flags first (`hashing.is_dataless`). Undo (from the terminal, the
  interface or MCP) and `flib fix` skip a filed item only in iCloud, or a unit
  with anything inside only in iCloud, with "download it in Finder and try
  again".
- **Files protected while the Mac is locked are never taken for broken,
  changed or gone.** When a read fails with `EPERM`/`EACCES`,
  `protection.is_locked_out` reads the file's Data Protection class (metadata
  only; it works while locked). The scanner skips the item as `locked` (no
  attempt counted); on the library side `hashing.check_content` answers
  "cannot tell" (`None`), and reconcile, the duplicate check, undo, fix,
  reprocess and recovery leave the file as it is. flib never changes a file's
  protection class.
- **One writer at a time.** The scheduled run, a manual run, the interface's
  actions and MCP write tools share the instance lock. The database runs in
  WAL mode, so reads never block a run.

### Moves across volumes

Where a rename is impossible, a move (and an undo back) is copy, verify,
delete (`fsops.copy_move`):

1. **Refuse what cannot be done safely.** The destination must support
   `RENAME_EXCL`; exFAT and FAT do not, so a probe fails the item before any
   folder is created there. A locked item (`uchg`), or a folder with anything
   locked inside, is refused too.
2. **Copy** with `copyfile(3)` and `COPYFILE_ALL` (extended attributes such as
   the download origin and Finder tags, ACLs, flags, dates), a folder entry by
   entry, into a hidden staging folder next to the destination
   (`.flib-<key>.copy`).
3. **Verify.** Flush with `F_FULLFSYNC`; the copy's SHA-256 must equal the
   indexed one (for a folder unit, every file and symlink target must match),
   and the source must not have changed while it was copied (inode, size,
   modification time).
4. **Place** with `RENAME_EXCL`, check the source once more, rename it aside
   (`.flib-<key>.delete`) and delete it through open folder descriptors
   (`O_NOFOLLOW`). Only flib's own staging and trash paths are deleted, and
   only while they have the identity flib recorded.

A full disk, a failed copy or a mismatch removes the staging folder and leaves
the source untouched. Each phase is journaled in `copy_phase`, committed with
`F_FULLFSYNC` before a source is deleted, and recovery decides from the phase
and from what is on disk:

| Phase at the crash | What recovery does |
| --- | --- |
| `copying` (not yet verified) | Source still there: delete the staging folder and fail the item. Source gone and the destination or staged copy holds the indexed content: finish from there. Otherwise leave everything alone. |
| `copied` (verified, being renamed) | Rename the staged copy into place, then remove the source. Name taken meanwhile: roll back. |
| `placed` (removing the source) | Check the destination holds the copied content, then finish removing the source (only if it still has that content; otherwise keep it, with a warning). If the copy is gone or is not ours, put a source already moved aside back. |

When the volume of a folder involved is unmounted, recovery decides nothing
and the entry waits for it. A verified copy is never deleted unless its source
is still in place.

### Duplicates

An item is a duplicate when its content (SHA-256, or a folder unit's manifest
digest) equals another item's in the same run, or a file in the library
(organized or in review) that is still at its recorded path with that content.
Duplicates are moved, never deleted, and never classified (no provider call,
no cost, not counted in `max_files_per_run`).

- The library copy is checked first (`reconcile.content_at`); when flib
  cannot tell, the item waits. A filed file not where flib left it is never
  assumed gone: the item is skipped with a note to run `flib reconcile`.
- Only a row that reconcile marked `missing` is filed again from a new copy,
  which takes over that row once the item is in place
  (`operations.pending_record` holds the new record for recovery).
- A duplicate goes to `output_root / duplicates_folder` under its own name,
  after the other items; a copy of an item of the same run follows it, so if
  the original stays, the copy stays. It gets a row of its own (status
  `duplicate`, `duplicate_of` the original's row) and no Finder tag.
- `flib reconcile` never matches a duplicate by content; one whose original
  went missing is listed as orphaned, never promoted. Reprocess and fix leave
  duplicates alone; search leaves them out unless asked.

## Known limits

Accepted for now:

- **The secret scan sees what flib reads:** the first `SCAN_WINDOW` (256,000)
  characters of a file's text, a PDF's first 20 pages, a file with no reader
  up to 1 MB (`SNIFF_LIMIT`), and the names in an archive's list (a
  compressed tarball up to 512 MB, as far as 64 MB inflated reach). A secret
  past those limits is not seen. A file that could not be read at all (too
  slow on its last attempt, unreadable, or a reader that failed on a file
  that is not plain text) goes to review with the note `unread`
  (`files.review_note`) instead of being filed. A password-protected PDF or
  Office file is expected, not damage: it is filed from its name.
- **Same-user races.** Between checking a category folder and renaming into
  it, another process running as you could swap the folder for a symlink.
  Closing that needs `renameatx_np` relative to a directory opened with
  `O_NOFOLLOW`; it requires an attacker already running as you.
- **Input folders other accounts can change.** An input folder owned or
  writable by another account (such as `/Users/Shared`) is theirs to change.
  The way to every input is checked on each scan (`fsops.changeable_above`):
  an input reached through a folder or link another account owns, or inside
  a folder others can write to (unless sticky), is refused, naming that
  folder. flib follows only a symlink of yours, one hop, to a folder no other
  account can change on the way (`fsops.trusted_path`); lists each input through a
  descriptor opened without following links; checks before each move that the
  item's folder is still that very folder; and journals that folder's identity
  (device, inode, volume UUID), so `flib undo` puts a file back only into it,
  and refuses, saying where the file is, when it cannot confirm it. `flib
  check-config`, `flib doctor` and the Settings page warn about such a folder.
  What remains: an item is read by path after the folder is listed, so a swap
  in between can make flib read (and send) one same-named file of a folder of
  yours, though it then refuses to move it; and the last unlink of a
  cross-volume source is by name after its identity was checked. (An undo
  across volumes copies into the original folder through a descriptor of it,
  `fsops.copy_move_into`.) Keep shared folders out of `inputs`.
- **One lock per database.** Two configurations with different databases but
  the same input folders do not exclude each other. A race there ends in a
  failed move, never a lost file.
- **Environmental failures use attempts.** A move that fails because a
  category folder is a symlink, or a cross-volume copy that fails or does not
  match, counts as a failed attempt. A full disk or quota (`ENOSPC`,
  `EDQUOT`) does not: the item is retried every run.
- **No moves to exFAT or FAT**, and **locked items stay** (see
  [Moves across volumes](#moves-across-volumes)).
- **An unmounted volume waits.** A move interrupted while its library volume
  is unmounted stays unresolved until the volume is back.
- **`flib fix` stays on one volume.** A category folder that is the mount
  point of another volume fails the fix with nothing changed.

## Data

One SQLite file, outside the organized folders (default
`~/Library/Application Support/file-librarian/library.db`). Schema changes
are numbered files in `db/migrations/`; the applied version is
`PRAGMA user_version`. Names and paths are stored in Unicode NFC.

| Table | Holds |
| --- | --- |
| `files` | One row per file or folder unit: its content hash (`sha256`; a unit's manifest digest), original and current name and path, input folder, download origin (without query or fragment), category, description, tags, confidence, the date and issuer layouts use (`layout_date` is kept, so file metadata never moves a filed file), the structured fields (`amount_minor`, an integer in the currency's minor unit, `currency`, `due_date`, `period`, `kind`; never a document, account or ID number), and its state: `status` (`organized`, `review`, `skipped`, `missing`, `failed`, `sensitive`, `duplicate`), attempts, the last error, retry times, why it is in review, what it duplicates, why it is sensitive. `settled_at` and `due_reminded_for` are dormant: kept, never read. One row per content besides its duplicates (a partial unique index on `sha256`). |
| `runs` | One row per `flib run`, `flib fix` or `flib reprocess` (and each MCP or interface change): `trigger` (`schedule`, `watch`, `manual`, `mcp`, `reprocess`), times, counts and the estimated cost (`cost_usd`, NULL when the provider's prices are unknown). Simulations record none. |
| `operations` | The journal behind `flib undo`: one entry per move (`src_path`, `dst_path`, `status`: `planned`, `done`, `undone`, `failed`, `skipped`), with the identity of the item and of its folder, the Finder tag added, a cross-volume copy's phase, and what a fix or reprocess sets and replaces. |
| `index_changes` | What a run changed in the index without moving a file (a renamed category, a new description, a field filled in, a review reason), with old and new values, so `flib undo` reverts it with the run. |
| `corrections` | Recategorizations and renames (`flib fix`, and those `flib reconcile` finds). The latest category corrections in effect are sent as examples and are part of the cache key; undoing a fix deletes the corrections it recorded. |
| `layout_folders` | The folders flib created for layouts: of two folders for the same issuer, the planner prefers one of these. |
| `classification_cache` | Answers already paid for, per content and `rules_key` (provider, model, effort, categories and hints, language, examples, prompt version), kept 7 days (`classifier.CACHE_DAYS`), so `flib run` after `flib simulate`, or a repeated reprocess, does not pay twice. |
| `files_fts` | FTS5 over names, `description` and `tags`, kept in step by triggers; accents ignored. |
| `meta` | flib's own bookkeeping, as key and value (the last periodic summary, the duplicates notice, trusted input links). |
| `embeddings` | Only with `search.semantic.enabled`: one normalized float32 vector per file, with `model`, `dimension` and a hash of the embedded text (names, category, tags, description; never content). Never for a sensitive, `never_send` or duplicate file. Searched by brute-force cosine in Python. |

## Reprocessing

`flib reprocess` (`reprocess.py`) runs files already in the library through
stages 2 to 5 again when the rules change. It never scans the input folders.

1. **Select** `organized` and review rows inside `output_root`, narrowed by
   the search filters, each at its recorded path with its indexed content.
   `sensitive` rows never; a sensitive or `never_send` match on the original
   name counts like one on the current name.
2. **Estimate** from the prompt's length (cached answers are free) and ask.
3. **Classify and plan** with the same classifier and planner. A file whose
   answer did not change stays where it is. Corrections in effect win unless
   `--override-corrections`.
4. **Apply** through `executor.relocate`: one run with trigger `reprocess`,
   journaled, recovered and undone as a whole. Steps 1 to 3 and both
   questions run without the instance lock (so an unanswered question never
   blocks a scheduled run) but under `flib-reprocess.lock`; the executor then
   checks each item again under the instance lock and skips what changed.

A category that organized files use but the configuration no longer lists is
an *orphan*: every command warns, and plain reprocessing refuses until
`--rename-category OLD NEW` (moves the files, no AI, and renames the category
in the index and in corrections) or `--remove-category OLD` (reclassifies, or
with `--to-review` sends all to review). The index side of a rename is written
in `index_changes` before any file moves, so one undo reverts all of it, even
after a crash in between. `--fill-fields` and `--scrub-descriptions` change
only the index, journaled the same way.

## The MCP server

`flib mcp` (`mcp_server.py`) is another front end over the same modules, on
the official MCP Python SDK over stdio. The SDK is the optional `mcp` extra
(always in the Homebrew install); only this command imports it.

| Tool | Reuses |
| --- | --- |
| `search_files` | `search.py`, as `flib search` (`semantic`, the field filters) |
| `summarize_amounts` | `search.sum_amounts`, as `flib search --sum` |
| `get_file` | the index row, its journaled moves, the download host, the iCloud-only check of `flib inspect` |
| `list_recent` | the newest organized files, optionally in one category |
| `list_review` | what waits in review, and why |
| `get_stats` | `Store.stats()`, as `flib status` |
| `recategorize_file` | `fix.fix_file`, as `flib fix`, run trigger `mcp` (only with `mcp.read_only: false`) |
| `undo` | `undo.py`, as `flib undo` (only with `mcp.read_only: false`) |

- `mcp.read_only` is `true` by default, and then the write tools are not
  registered at all. With `false`, both are annotated `destructive_hint`;
  `undo` takes exactly one of `run_id` or `path` (never "the latest run") and
  refuses runs with trigger `reprocess`; a new name must keep the extension.
  `flib mcp` states the mode on stderr.
- Reads take no lock. A write takes the instance lock for the call only and
  fails at once if a run holds it. An idle server holds neither the lock nor
  the database.
- Results are metadata and model-written descriptions, never file content.
  Every value from a file or the model is under an `untrusted` key, which the
  server's instructions call data. Of the download origin only the host is
  given. Sensitive files are never listed, only counted.

## The interface (`flib ui`)

`flib ui` (`ui/`) is a third front end: an HTTP server on loopback that exists
only while in use, built on the standard library (`http.server`, threads).
Static files are packaged (`ui/pages/`, `ui/static/`) and loaded into memory
at start. Status reads a versioned JSON API (`/api/v1/...`, `ui/api.py`);
every other page is built on the server and works without JavaScript.

- **Server-built pages** (`ui/views.py`, `ui/review.py`, `ui/settings.py`)
  read through the same modules as the command line, with the index opened
  read-only. `ui/markup.py` makes every element and escapes every value, text
  and attributes alike, and fills the page frame in one pass, so a file named
  `{{csrf}}.pdf` stays a name. Names lose Unicode format characters (no
  right-to-left override can make `invoice‮fdp.command` read as a PDF)
  and are isolated left to right (`<bdi dir="ltr">`).
- **Nothing sensitive in the address.** Search takes its words in a POST body
  and answers 303 to `GET /search?r=<id>`, the form kept on the server for the
  session (post, redirect, get, so Back and Forward never resubmit). Addresses
  hold only fixed choices; any other value or name is 400. A review group in
  an address is an HMAC keyed with a session secret, never the model's words.
- **Open and Show in Finder** take an index id, never a path. The server reads
  the path from the index and checks it again: not sensitive, no `..`, its
  real path inside the library or an input with no symlink below it, still
  there. **Open** also requires a regular file with no execute bit, an
  extension in `views.OPENABLE_EXTENSIONS` (documents and media; not the
  legacy `.doc`, `.xls`, `.ppt`), no per-file "Open With" or Finder type code,
  not an alias. Anything else (an app, a script, an installer, a location
  file) gets 403 and only Show in Finder.
- **The CSV export** is an attachment (`nosniff`) of up to 5,000 matches; a
  cell that starts like a formula gets a leading apostrophe.
- **Errors** say what went wrong in general words; no `OSError` or `sqlite3`
  text, which holds paths, reaches a page.

### Actions that move files

Review, Undo and "add the suggested category" (`ui/actions.py`,
`ui/suggested.py`) never move a file by a path of their own: they call what
the command line calls, `fix.fix_file`, `fix.fix_files` (several fixes as
**one** run, so one undo reverts an "Accept all") and `undo.undo_run` /
`undo.undo_file`. Each action:

- is a POST in `server.POST_ROUTES`, so it gets the cookie, exact-origin and
  CSRF checks, and answers 303 to a GET page that shows its outcome, kept on
  the server for the session (reload, Back and Forward never act again);
- names files by index id (a `path` field is ignored) and carries a *pin*, a
  digest of the state the page showed. Under the lock the pin is computed
  again; a file moved, renamed, undone or handled elsewhere since is refused,
  so a double submit, a second tab or a stale page never acts;
- takes the instance lock for that action only, finishes an interrupted
  journal first, and when a run holds the lock says so and does nothing; it
  writes only to an index of exactly this flib's schema;
- takes categories only from the configuration and names through `fix`'s
  sanitiser; never overwrites (the next free `-N`); refuses sensitive files
  without naming them.

Undo and Accept all are two steps: a GET shows what would happen (from
`undo.run_undo_plan` / `file_undo_plan`, which the command line uses too, so
the page refuses exactly what `flib undo` refuses), and its button posts.
Accept all takes at most `actions.BULK_CAP` (500) files. A confirmation is
drawn over the page it came from (`markup.over`): that page is built again
with an **empty CSRF token** inside an `inert`, `aria-hidden` layer, so a form
in it is refused like a forged one.

**Adding the suggested category.** The name is never taken from the request:
the server reads the model's suggestion from the file's row and judges it
(`suggested.judge`): an allow-list of characters (letters a to z with or
without accents, digits, single spaces, `- & ' + ( ) ,`; at most 64), nothing
too like an existing category or a review or duplicates folder of any
language, and accepted by `parse_config`. Under one hold of the lock, both
pins are checked again and every move planned; then the configuration is
written (as a Settings save), then the files move. Undo reverts the move,
never the category.

### Thumbnails

Review shows a picture of each image or PDF (`ui/thumbnails.py`). What is
served is never the file:

- `GET /review/thumbnail?id=<id>&v=<token>`, where `v` is an HMAC with the
  session's secret over the file's pin; the cookie is required, and
  `Sec-Fetch-Dest: image` with `Sec-Fetch-Site: same-origin` when sent. After
  the usual host and origin checks, every refusal is a plain 404.
- Only a regular file in review, inside the library, of an allowed extension,
  not sensitive. The worker copies it (at most 50 MB, `O_NOFOLLOW`, never an
  iCloud-only file) into a private folder, checks the copy's SHA-256 against
  the index and its first bytes against its extension (an SVG named `.png`
  stops here), refuses an image whose header says more than 100 million
  pixels, and runs `/usr/bin/qlmanage` on the copy with fixed arguments, a
  minimal environment and an 8 s timeout.
- The PNG Quick Look writes is rebuilt (`clean_png`: CRCs checked, at most 256
  pixels a side, pixels only) and served as `image/png`, `nosniff`,
  `no-store`.
- One picture at a time; at most 6 requests wait, 4 s each, so request threads
  stay free. A file that times out three times is given up for a day.
  Pictures are kept in the account's cache folder, at most 1,000 and 30 days.

### Settings

The Settings page (`ui/settings.py`, `config_edit.py`) is the one page that
changes the configuration and launchd.

- **One form, one Save, all or nothing.** Every section builds its edits;
  every refusal is collected; the edits are made in one text edit and
  validated by `config.parse_config`, the parser every command uses, before
  anything is written. Any refusal writes nothing and shows each problem in
  its section, with every field as typed. Two edits that reach the same
  setting are refused (`config_edit.collide`).
- **Pinned to the file.** Each form carries a digest of the file's bytes,
  checked again under the instance lock; any difference (an edit by hand,
  another tab) refuses the Save and lists what the page had, so nothing is
  lost unseen. The schedule state the page showed is pinned the same way.
- **Edited in the text.** PyYAML cannot write comments back, so `config_edit`
  splices new text at the positions PyYAML reports: comments, blank lines and
  key order stay byte for byte, and the new text must parse to exactly the old
  data with that change, else nothing is written.
- **Written safely.** A 0600 backup of the old bytes
  (`config.yaml.backup-<YYYYmmdd-HHMMSS>Z[-NN]`, the latest 10 kept), then an
  atomic write (a temporary file in the same folder, fsynced, renamed). A
  symlink, a hard link or a file not the user's own is refused. Restore writes
  the latest backup the same way.
- **Fixed choices only.** Providers are an index into what the file already
  allows; input folders are Downloads and the Desktop, checked again on the
  server (`folder_problem`); layouts, modes and languages come from lists. An
  API key is only "set" or "not set" (`keychain.exists` never reads it);
  addresses show their host only; YAML errors give a line and column, never
  the file's text. A category that holds files is renamed or removed only by
  `flib reprocess`.
- **launchd** is asked once, after the file is written, through
  `scheduler.install_for` (what `flib schedule` uses), and only when the mode
  or time changed; its refusal is said next to what was saved.

### Session

- **A private name.** The server binds a free port on `127.0.0.1`, holds the
  same port on `[::1]` itself (Chrome and Safari try `::1` first for a
  `.localhost` name), and serves under a random host name,
  `flib-<32 hex>.localhost`. The `Host` check accepts that name and nothing
  else. Browsers keep cookies per host, not per port, so under a name nobody
  else knows the host-only cookie goes to that name only. Where `.localhost`
  does not resolve to loopback only (macOS before 26), the server is at
  `127.0.0.1` and `flib ui` says what that leaves open.
- **A one-time token, never on a command line.** `flib ui` writes a handoff
  page (0600, `O_EXCL | O_NOFOLLOW`, in a random 0700 folder in the account's
  temporary folder) and asks macOS to open it. The page posts the token to
  `/launch` in a form body and clears it. The first use burns the token,
  deletes the file, prints "session started" and sets an `HttpOnly`,
  `SameSite=Strict`, host-only cookie that expires a minute after the idle
  time. A prefetch never uses the token. A second use by a client without the
  session drops the session; the server says why to every page for 60 s
  (`STOLEN_LINGER`), then exits with status 1 and a warning.
- **`--no-browser`** prints `http://<name>:<port>/launch?token=...` with a
  line saying the address is private until the session ends.
- **One at a time.** An `flock` on `flib-ui.lock` next to the database (apart
  from the instance lock). A second `flib ui --open PAGE` opens that page in
  the first: it trusts the pid and port in `flib-ui.json` only when that pid
  holds the lock, and the host name only from a private record in the
  account's 0700 temporary folder, never from next to the database (a volume
  there may ignore ownership). A 0600 opener file sends the browser to
  `GET /open?page=PAGE`, which holds nothing and moves on from the server's
  own origin: the read-only pages behave as if the cookie were `SameSite=Lax`.
- **Ending.** After `ui.idle_minutes` (10) without a request from the
  session, on End session, or on SIGINT/SIGTERM. `stop` takes no lock, so it
  is safe from a signal handler; every end closes the sockets, deletes the
  handoff file and joins all threads.
- **Requests.** One thread reads each request whole before a request thread
  sees it, so idle or trickling connections hold no thread. Limits: 5 s per
  request, a 4 KiB line, 16 KiB of headers, a 96 KiB body (768 KiB for a
  Settings save, read only with the session's cookie), 128 waiting
  connections, 8 request threads, one request per connection.

### Threat model

What is protected: the index, the files Review and Undo move, and the
configuration, launchd agents and API keys Settings changes or names. Who
might attack: a web page in any browser on the Mac, another machine on the
network, other accounts on the Mac, other programs listening on loopback, and
anything that reads logs, shell history or the address bar. Out of scope: a
process running as the user, which can already do anything the user can.

| Threat | Defence | Tests |
| --- | --- | --- |
| Reached from the network | binds loopback only; `check_bind` refuses any other address, before and after binding | `test_ui.py` |
| Another account takes the token | never in a process's arguments; handoff file 0600 in a 0700 folder, deleted once used; a reuse without the session ends everything | `test_ui.py`, `test_ui_browser.py` |
| DNS rebinding, a program on `[::1]` | `Host` must be exactly `<name>:<port>`, one header, else 421; the server holds `[::1]:<port>` itself | `test_ui.py` |
| Another loopback server getting the cookie | a random session name, a host-only cookie, `Referrer-Policy: same-origin`; the name never on a command line | `test_ui_browser.py::test_another_server_on_loopback_gets_nothing_that_uses_the_session` |
| Cross-site requests | any other `Origin` is 403; `Sec-Fetch-Site` other than same-origin is 403; every POST route needs the exact origin, the cookie and the CSRF token; no `Access-Control-*` header | `test_ui.py::test_every_post_route_needs_the_cookie_the_origin_and_the_csrf_token` |
| Guessing or replaying the link | 256-bit token, constant-time compare, single use, never logged | `test_ui.py` |
| Script injection | `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; require-trusted-types-for 'script'`; no inline code; every value escaped by `markup.el`; `nosniff` | `test_ui.py`, `test_ui_pages.py` |
| Clickjacking, cross-origin windows | `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy` and `-Resource-Policy: same-origin` | `test_ui.py::test_every_reply_carries_the_security_headers` |
| Opening what the page names | by index id; the path checked again; Open for documents only | `test_ui_pages.py`, `test_ui_browser.py` |
| Moving the wrong file, or twice | index ids, pins checked under the lock, post-redirect-get, sensitive files never acted on | `test_ui_review.py`, `test_ui_browser.py` |
| A hostile suggested category | read from the index, allow-listed, judged and parsed before writing, pins checked again | `test_ui_new_category.py` |
| Changing the configuration wrongly | pinned file, validated before writing, edited in place, backup, atomic write, links refused | `test_ui_settings.py`, `test_config_edit.py` |
| A secret on the Settings page | keys only as set/not set; hosts only; no field takes a path, address or command | `test_ui_settings.py` |
| A file rendered through a thumbnail | never the file: a PNG the server wrote from Quick Look's pixels, from a private copy whose hash matches | `test_ui_thumbnails.py`, `test_thumbnails_real.py` (opt-in) |
| Exhausting it | the request limits above; 503 past 8 threads; the oldest waiting connection dropped | `test_ui.py`, `test_ui_content_length.py` |
| Leaking through errors | GET and POST only; error bodies are status phrases or a short page; no traceback; `Cache-Control: no-store` | `test_ui.py` |

### Page scripts

The pages work without script. A script is an enhancement a page may have
when a server-built page cannot give the feedback itself (Status's counts; the
Settings page's unsaved changes), and every one follows these rules:

- **Progressive enhancement.** With scripting off, the page works the same;
  nothing is hidden or disabled in the HTML for a script to reveal.
- **A packaged file** under `ui/static/`, loaded with `defer` by the one page
  it is for (`markup.SCRIPTS`). No inline script or handler, no `eval`, no
  third-party code; the CSP does not loosen for it.
- **No HTML sink** (`innerHTML`, `insertAdjacentHTML`, `document.write`):
  text by `textContent`, elements by `createElement`.
- **No network and no storage.** No `fetch`, XHR, beacon, WebSocket or
  EventSource (Status's one read of `/api/v1/status`, counts only, is the
  exception); nothing in `localStorage`, `sessionStorage`, IndexedDB or
  cookies.
- **Words from the catalogue**, delivered in the page: a script holds no
  user-facing sentence.
- **Never acts for the user**: no submit of its own, no change to a field's
  value except through the user's own controls, never the CSRF token or a pin.
- **Only its own page's elements**: classes, attributes, text, the scroll
  position of a list it decorates, and what is in view
  (`IntersectionObserver`).
- **Accessible**: a state it shows is announced (a polite live region) and
  everything stays keyboard-operable.

Tested by `test_the_scripts_are_known_and_the_policy_is_unchanged`,
`test_the_script_holds_no_words_and_no_sink`, `test_the_page_works_with_no_script`
and, in a real browser, `test_unsaved_changes_in_a_real_browser`.

### Known limits of the interface

- The cookie is neither `Secure` nor `__Host-`: there is no TLS on loopback,
  and neither would keep it from another port.
- The session's name is a secret while the session lasts: someone who reads
  it (the address bar on a shared screen, the history) and also runs a server
  on loopback that the browser visits under that name could take the session.
  Checking which account owns the connecting socket would close that; it is
  left for later. Knowing the name also lets another site land the browser on
  a read-only page through `/open`, never act.
- On a Mac whose resolver does not give loopback for `.localhost` (before
  macOS 26), the cookie goes to every server on `127.0.0.1`; `flib ui` warns.
- A thumbnail is parsed by macOS's own image and PDF code: a file crafted
  against Quick Look is out of flib's hands; the copy, the checks, the timeout
  and `clean_png` bound what it can do to the server and the browser.
- Many local connections that reconnect as soon as they are dropped can still
  crowd out the session's, and a search by meaning holds a request thread
  while the embeddings server answers.

## Languages

The interface, the menu bar item, the command line and notifications speak the
configuration's `language` (`en`, the source and fallback, or `pt-BR`). One
catalogue, `i18n/messages/`, maps message ids to whole sentences with named
placeholders and plural forms; nothing is compiled. `t(id, **params)` returns
a `Msg`, a `str` that keeps its id and parameters, so a kept outcome is
rendered again in the language of the page that shows it. `i18n/formats.py`
formats dates and money for display without the process locale.

These stay English: `--help`, `--json`, the MCP server, `flib doctor`, a run
launchd started, and every log line. Reasons the core records (a planner's,
an undo's skip) are stored in English and shown in the page's words by
`i18n.core.detail`. Tests check both languages have every id with the same
placeholders and that no word of the interface is outside the catalogue
(`tests/unit/test_i18n*.py`).

## The menu bar item (`flib menu`)

[ADR 0004](decisions/0004-menu-bar-item.md) chose the mechanism: an
AppleScriptObjC stay-open applet, compiled on the user's Mac by `osacompile`,
signed ad hoc, with nothing downloaded.

- **`menubar.py`** builds it from `assets/menubar.applescript`, filling in the
  state folder, flib's interpreter and the configuration path as AppleScript
  literals (`literal`: printable ASCII, `\` and `"` escaped, anything else as
  `character id N`) and the action table (`ACTIONS`: fixed words per key).
  The bundle has `LSUIElement`, `NSAppleScriptEnabled` off and no document or
  URL type; the LaunchAgent `<label>.menu` starts it at login, with no
  `KeepAlive`. `install` swaps the new app in whole and records `target.json`
  only once the agent is loaded.
- **`menubar_state.py`** writes `state.json` in
  `~/Library/Application Support/file-librarian/menu/` (0700; the file 0600,
  written and renamed): the pose, counts and fixed sentences, as compact
  ASCII JSON (`menubar.FORM`). It runs when the instance lock is released,
  when a run starts and when the schedule changes; it runs no subprocess,
  writes only on change, never raises, and posts a distributed notification,
  which only a running applet receives.
- **The applet** reads the state on that notification, on a 30 s timer and
  when its menu opens. A click runs `NSTask` with the fixed interpreter,
  `-I -m file_librarian`, the action's fixed words and `--config <fixed
  path>`, in `/`, with a fixed environment and `/dev/null` for output.

| Threat | Defence | Tests |
| --- | --- | --- |
| A hostile state file chooses what runs | the state is data: nothing in it reaches `launchAction`; program and arguments are fixed at build time; no shell, no `PATH` lookup; `-I`, working folder `/`, fixed environment | `test_menubar.py` |
| Another program calls the applet's handlers | no handler takes words that reach `NSTask`: `launchAction` takes a key, matched exactly against the table; `NSAppleScriptEnabled` off | `test_menubar.py` (one test opt-in) |
| A path that breaks out of its literal | `literal`, checked by evaluating it back, fuzzed, and against the real compiler | `test_menubar.py` (opt-in: `FLIB_TEST_MENU=1`) |
| A malformed or future state file | at most 4 KiB, not a link, plain ASCII matching `FORM` as a whole, known keys once each, else the defaults; `menubar.sanitize` is the same contract in Python | `test_menubar.py` |
| File names on the screen | the state holds counts and fixed sentences only | `test_menubar.py` |
| A secret in a log | everything the applet starts writes to `/dev/null`; `flib ui`'s token stays in the handoff file | `test_menubar.py` |
| Counts of one library shown for another | `target.json` written last; every hook needs the database named in it | `test_menubar.py` |
| The state write breaking a run | after the lock is released; no subprocess; errors logged at debug level and swallowed | `test_menubar.py` |

Known limits: an action taken from the menu runs as a child of the applet, so
macOS attributes folder access to the applet's ad hoc identity, which changes
when it is rebuilt. A pid left in a lock file by a dead process can be reused
by another, which shows as busy until the next change. The applet shows a
"running" older than three hours (`menubar.STALE_SECONDS`) as a run that did
not finish. Any program of the user's can post the notification; it only makes
the applet read the file again. macOS may hide the item when the menu bar is
crowded.

## The first run

`flib init` (questions in `cli.py`, the rest in `onboarding.py`) writes the
configuration, then runs a trial that cannot touch real files: it copies a
sample of recent items into a temporary folder and runs
`pipeline.run(..., simulate=True)` with `inputs`, `output_root` and `database`
all inside that folder, which is deleted afterwards.

The local setup (`flib init --local`) is the one place flib runs another
project's installer. `homebrew.py` runs only `/opt/homebrew/bin/brew` or
`/usr/local/bin/brew`, with one of two fixed argument lists (`install
--formula ollama`, `services start ollama`), no shell, each after its own
question (default no); never with `--yes` or without a terminal. Nothing is
written before Ollama answers at `127.0.0.1` (within `READY_SECONDS`, 60), so
a failed step leaves no configuration pointing at a provider that cannot
work.

## Waiting for an unlock after a scheduled run

A scheduled run that skipped files as `locked` hands over to `catchup.py`
after releasing the instance lock. It takes the waiter lock
(`flib-waiter.lock`) without blocking; if another process holds it, that
waiter will rescan everything, so this run does not wait. Otherwise it checks
`protection.screen_locked` every 60 seconds for up to
`schedule.wait_for_unlock_hours` (8; `0` turns it off), then runs the pipeline
once more with trigger `schedule` (its log starts with "Catch-up run"). If
another run holds the instance lock then, it exits. `SIGTERM` ends the wait
cleanly. The wait, the clock and the sleep are injectable for tests.

## Status and the periodic summary

`flib status` (`status.py`) opens the index read-only and takes no lock, so it
works before the first run and during one. It names no file, so `flib doctor`
includes its output (with suggested categories that are not configured
hidden, since the model wrote them).

After a run with trigger `schedule`, `status.after_scheduled_run` decides on
the periodic summary (see [Daily use](daily-use.md#what-waits-for-you) for
when). The notification comes from flib's notifier app (`notifier.py`, an
applet `osacompile` builds with flib's name and icon), else through
`/usr/bin/osascript`. Its text holds counts only and reaches AppleScript as
arguments, never as source. Nothing in the summary can fail the run.

## Modules

Everything is in `src/file_librarian/`:

| Module | What it does |
| --- | --- |
| `cli.py`, `__main__.py` | the `flib` command (Typer); questions and output only |
| `config.py`, `locales.py`, `config_edit.py` | the configuration, validated at start; each language's defaults; editing the file in place |
| `i18n/` | the catalogue and display formats |
| `models.py`, `pipeline.py` | typed values passed between stages; one run or simulation |
| `scanner.py`, `hashing.py`, `globs.py` | stage 1; content identity; name patterns as the Mac compares names |
| `context.py`, `sensitive.py`, `extractors/` | stage 2; secret detection; one extractor per format, plus the download origin, OCR (`ocr.py`, `ocr.js`) and vision (`visual.py`) |
| `classifier.py`, `privacy.py`, `providers/` | stage 3; identifiers scrubbed from answers; one module per provider, the shared prompt, the HTTP client |
| `planner.py`, `naming.py` | stage 4; file names, dates, layouts, issuer folder matching |
| `executor.py`, `fsops.py` | stage 5 and crash recovery; `fsops.py` is the only code that moves, copies or deletes the user's files |
| `db/store.py`, `db/migrations/` | the SQLite store and its migrations |
| `search.py`, `embeddings.py`, `finder_tags.py`, `fields.py` | search, filters and totals; semantic search; Finder tags; structured fields |
| `lock.py`, `protection.py`, `catchup.py` | the locks; Data Protection; the wait for an unlock |
| `undo.py`, `fix.py`, `reconcile.py`, `reprocess.py` | the commands of the same names |
| `status.py`, `doctor.py`, `runlog.py`, `activity.py` | `flib status` and the summary; the redacted report; run logs; the Activity page's runs |
| `onboarding.py`, `homebrew.py`, `locality.py` | `flib init`; Ollama with Homebrew; whether a configuration keeps everything on this Mac, and what leaves it |
| `scheduler/`, `notifier.py` | the launchd agents; the notifier app |
| `poses.py`, `menubar.py`, `menubar_state.py` | the menu bar item |
| `credentials.py`, `keychain.py` | where an API key comes from; the Keychain through `/usr/bin/security` |
| `mcp_server.py` | `flib mcp` |
| `ui/` | `flib ui`: server and session, API, pages, actions, Settings, thumbnails |
| `evals/` | `flib eval` ([Measuring quality](quality.md)) |

## Extension points

- **Providers** (`providers/`): implement `Provider.classify(context, rules)`
  and register it. See [Adding a provider](adding-a-provider.md).
- **Extractors** (`extractors/`): implement `Extractor.extract(path, max_chars)`
  for a set of extensions and register it. See [Adding a file format](adding-an-extractor.md).

## Decisions

Architecture decisions are recorded as ADRs in
[decisions/](https://github.com/luizpereiradev/file-librarian/tree/main/docs/decisions).
