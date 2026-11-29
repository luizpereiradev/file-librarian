# Architecture

file-librarian is a linear pipeline of six stages. Only one stage, the
classifier, uses AI. Each stage is a module with typed input and output
(`models.py`), so each can be tested and replaced on its own.

```text
 input folders
      │
 1. Scanner      scanner.py,       new, stable files (by sha256); folders/.app as one unit;
      │          hashing.py        iCloud cloud-only items skipped from lstat, never read;
      │                            files locked by Data Protection skipped as "locked";
      │                            duplicates found here, never classified;
      │                            each input's rules (only, ignore, min_age_days...);
      │                            fixed-category inputs skip stage 3 (no provider)
 2. Extractor    context.py,       FileContext: metadata, download origin, text excerpt;
      │          extractors/,      secret detection here (sensitive.py): sensitive files stop
      │          sensitive.py      at this stage and stay where they are; images and scanned
      │                            PDFs are read by local OCR (macOS Vision), whose text is
      │                            scanned too; with vision on, those with little text are
      │                            marked visual
 3. Classifier   classifier.py,    Classification (schema-validated): category, name, description,
      │          providers/        tags, confidence; rate limits, retries, timeouts, cost cap;
      │                            a visual file's downscaled image or first pages
      │                            (extractors/visual.py) go to providers that read them;
      │                            fields.py reads the structured fields (amount, dates,
      │                            period, kind) tolerantly
 4. Planner      planner.py        Operations: naming pattern, rename policy, collisions,
      │                            low confidence → review folder.   `flib simulate` stops here
 5. Executor     executor.py,      record "planned" → move → mark "done"; crash recovery;
      │          fsops.py          another volume: copy → verify → place → delete, each journaled
      │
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
never becomes an action: the file goes to the review folder. Names are
sanitized and destinations are always inside the configured category folders,
which is also the defence against text inside a file trying to instruct the
model. The same text reaches an assistant through the MCP server, which is
read-only by default for that reason: an assistant can only change files when
the user sets `mcp.read_only: false`, and then only through the same checked,
journaled tools (see [The MCP server](#the-mcp-server)). Past corrections
sent to the model carry no text from a file (`classifier.correction_examples`),
so one hostile file cannot write the instructions later files are classified
under.

## Safety guarantees

- Nothing is deleted and nothing is overwritten. The only removal is the
  source of a cross-volume move, after the copy's hash is verified (see
  below).
- Every operation is written to `operations` as `planned` before it runs, so a
  crash mid-run is recoverable and every run can be undone. Recovery looks
  for the file under the journaled name, spelled exactly (a case-insensitive
  volume would otherwise answer for `A.pdf` with `a.pdf`).
- A `flib fix` is all or nothing: its journal entry also records the status
  and category it gives the file, and only becomes `done` in the same
  transaction that updates the index and records the correction. After a
  crash, recovery finishes the whole fix (index, correction, Finder tag) if
  the file reached its destination, and otherwise fails the entry and leaves
  the file's row untouched.
- A `flib reprocess` move (RF-37) is all or nothing in the same way: its
  entry, in a run with trigger `reprocess`, records the status and category
  the file gets, and the file's row is not touched until the file is at its
  destination; then the row, the entry and the Finder tags change together.
  After a crash, recovery finishes it if the file got there (including a
  cross-volume copy finished by its phase) and otherwise fails the entry and
  leaves the row as it was: the file is still in its old folder.
- A category `layout` (#86) only adds sub-folders below the category's own
  folder, at most three, each one plain name (or a real folder already there,
  as the disk spells it; checked by the planner) made with `fsops.ensure_folder`, which refuses a
  symlink on the way. A place already taken by something that is not a real
  folder stops the layout there. `flib reprocess --apply-layout` moves
  through the same journaled `relocate` as any reprocess, never asks the
  provider unless told to, and moves only `organized` files flib placed: a
  file not where its last journaled move put it is the user's, at any
  depth, and so is one deeper than its category folder unless the chain of
  its journaled moves shows flib put it there. Values it takes from the
  cache are written to the index (journaled), so the next run finds the
  same place from the index alone.
- `flib undo` walks a run's operations in reverse, checks each file's hash, and
  skips (and lists) files that were edited or whose original path is taken,
  and files whose original input folder is no longer the very folder they
  came from (a symbolic link now, or another folder in its place).
- A move to another volume (RF-33), where a rename is impossible, is copy,
  verify, delete (`fsops.copy_move`), and so is an undo back across volumes.
  The destination volume must support `RENAME_EXCL`; exFAT and FAT do not,
  so nothing is copied there: a probe (an empty folder renamed in the
  library, or in the nearest folder above it while there is none yet) fails
  the item with a clear message, counting an attempt, before any folder is
  created there. A locked item (Finder's "Locked", `uchg`), or a folder with
  anything locked inside, is refused the same way before copying: flib
  would otherwise have to delete a file you locked, and a rename on one
  volume refuses it too. The copy is made with `copyfile(3)` and `COPYFILE_ALL` (a
  folder entry by entry, each folder given its own permissions last, since
  `COPYFILE_RECURSIVE` fails on a symlink inside a read-only folder) into a
  hidden staging folder next to the destination (`.flib-<key>.copy`, the key
  being the journal entry's id and a random suffix), which keeps extended
  attributes (download origin, Finder tags), ACLs, permissions, flags and
  dates. It is flushed with `F_FULLFSYNC` and verified: the copy's SHA-256
  must equal the indexed one (for a folder unit, every file's SHA-256 and
  symlink target must match the source's, and the source's manifest the
  indexed one), and the source must not have changed while it was copied
  (inode, size, modification time). Only then is it renamed into place with
  `RENAME_EXCL`, and the source checked once more, renamed aside
  (`.flib-<key>.delete`, put back if what was renamed is not what was
  checked) and deleted, read-only folders included. Deleting walks open
  folder descriptors (`O_NOFOLLOW`, names relative to them), so a folder
  swapped for a symlink meanwhile cannot lead it outside. Only flib's own
  staging and trash paths are deleted this way, and only while the entry
  under that name is still the one flib set aside: the trash must have the
  device and inode of the source just checked (after a crash, the identity
  journaled when the copy started, `copy_item_dev`/`copy_item_ino`; an undo's
  trash journaled before that is kept, with a warning), and a staging folder
  the identity it had when it was made (after a crash, it is removed only
  while it holds nothing but flib's `item`). Another entry put under such a
  name is left alone. A source that changed after the copy is kept, with a
  warning.
  `copyfile(3)` was chosen over `shutil.copy2` because it copies every
  extended attribute, ACLs and file flags, as Finder does. A full disk, a
  failed copy or a mismatch removes the staging folder (a cleanup error is
  logged, never reported in place of the real one) and leaves the source
  untouched; the item fails. A folder unit copied to a file system with
  coarser times (HFS+) gets a different manifest there, so its index row
  takes the new digest, in the same transaction that records the move as
  `done`, and undo and reconcile still recognise it.

  The journal entry records each phase in `copy_phase`, committed with
  `F_FULLFSYNC` so it is on the disk before a source is deleted (only these
  commits pay for it). Recovery decides from the phase and from what is on
  disk. The devices of the copy's two folders are recorded when it starts
  (`copy_src_dev`, `copy_dst_dev`). If a folder cannot be listed and the
  nearest existing folder above it is on another device, its volume is
  unmounted: recovery decides nothing, the entry stays as it is, with a
  warning, and is finished once the volume is back. A folder deleted from a
  volume that is still there is simply absent, and recovery goes on (a
  category folder deleted mid-copy rolls the move back, the source
  untouched). An entry that fails to recover is logged and left; it never
  stops a run.

  | Phase at the crash | What recovery does |
  | --- | --- |
  | `copying` (copy not yet verified) | Source still there: delete the staging folder and fail the item; the source is untouched. Source gone and the destination or the staged copy holds the indexed content (a later phase was lost, or the source was deleted by hand): finish from there. Otherwise leave everything alone. |
  | `copied` (verified, being renamed) | Staged copy there: rename it into place, then remove the source. Name taken meanwhile: roll back (the staging folder is deleted only while the source is still there). Copy already at the destination: check it holds the copied content, then remove the source. |
  | `placed` (in place, removing the source) | Check the destination holds the copied content, then finish removing the source (only if it still has the copied content; otherwise keep it, with a warning) and what is left of `.delete`. If the copy is gone from the destination or is not ours, a source already moved aside is put back instead. |

  For an undo the entry stays `done` while its `copy_phase` is set; a
  rolled-back undo leaves the item in the library, still undoable. A
  verified copy is never deleted unless its source is still in place.
- Nothing that exists only in iCloud is read, hashed or listed, since that
  would make macOS download it. The scanner, `flib reconcile` and
  `flib inspect` look at the `lstat` flags first (`hashing.is_dataless`). A
  scanned item only in iCloud is skipped; `reconcile` does not count one as
  a match, does not walk into a cloud-only folder, and leaves the row of an
  indexed item that is at its recorded path but only in iCloud unchanged
  (it is there, so not `missing`); `inspect` reports it instead of hashing it.
  `hashing.check_content` answers "can't tell" (`None`) for such an item, so
  undo (`flib undo`, the interface, MCP) and `flib fix` skip a filed item
  only in iCloud, or a unit with anything inside only in iCloud, with "only in
  iCloud; download it in Finder and try again" instead of hashing it.
- Files readable only while the Mac is unlocked (Data Protection class A or
  B; `protection.py`) are never taken for broken, changed or gone. When a
  read fails with `EPERM`/`EACCES`, `protection.is_locked_out` reads the
  file's class with `getattrlist(ATTR_CMN_DATA_PROTECT_FLAGS)` (metadata
  only; it works while the Mac is locked). The scanner then skips the item
  as `locked`, not `unreadable` (no attempt counted, no Full Disk Access
  hint); while the screen is locked (`protection.screen_locked`, the window
  server's session dictionary, else `ioreg`) a folder unit with such a file
  inside waits as a whole. On the library side `hashing.check_content`
  answers "cannot tell" (`None`) for such a file, and `reconcile` (reported
  as `locked`), the duplicate check, `undo`, `fix`, `reprocess` and crash
  recovery leave it as it is. flib never changes a file's protection class.
  Tests replace both seams (`fake_protection` in `tests/conftest.py`).
- Duplicates (RF-21) are moved, never deleted. The scanner calls an item a
  duplicate when its content (SHA-256, or a folder unit's manifest digest)
  equals that of another item going ahead in the same run (the original is
  the one without a copy suffix, then created first, then with the shortest
  name), or that of a file filed in the library (organized or in review)
  that is still at its recorded path with that content. The library copy is
  checked first (`reconcile.content_at`, which answers "absent" only when
  the folder that should hold it is there and readable, and "cannot tell"
  for anything only in iCloud, unreadable or on a volume that is not
  mounted); when it cannot tell, the item waits. A filed file that is not
  where flib left it (renamed, moved, edited or deleted by hand, dragged back
  to Downloads) is never assumed gone: the item is skipped with a note to
  run `flib reconcile`. Only a content whose row reconcile marked `missing`
  is filed again from a new copy, which takes over that row; the move is
  journaled on the row, and the row changes only once the item is in place
  (a failed move, a failed classification or a sensitive file leaves it
  untouched; a failure counts toward `max_attempts` on that row, without
  changing its status, and `flib status` lists it as failed). The record the
  row gets is journaled with the move (`operations.pending_record`), so
  recovery after a crash writes the new classification. `flib reconcile`
  makes this loop work: in an input folder it accepts a match for a file
  flib moved only if it is that very file (the device and inode journaled
  with the move; a rename keeps them), so a copy downloaded again leaves the
  row `missing` instead of being taken for the original. Duplicates are not classified
  (no provider call, no cost) and not counted in `max_files_per_run`. The
  planner sends each one to `output_root / duplicates_folder` under its own
  name (`-N` if taken), after the other items; a copy of an item of the same
  run follows it, so if the original stays (sensitive, failed, left for
  later) the copy stays too and nothing is recorded about it. The executor
  checks the original once more right before moving, then moves the copy
  like any item (journaled, recovered after a crash, copied and verified
  across volumes, undoable), with no Finder tag, and gives it a row of its
  own: status `duplicate`, `duplicate_of` the original's row. A copy put back
  by `flib undo` is left where it is by later runs. `duplicates: leave` turns
  all of this off: duplicates are skipped and stay where they are. The
  duplicates folder is inside `output_root`, so it is never scanned, and it
  is never a category. `flib reconcile` never looks for a duplicate by
  content (a copy is indistinguishable from its original) and never looks
  inside the duplicates folder, nor in any library folder that holds a
  duplicate (a duplicates folder used before a rename), nor at a duplicate's
  recorded place, for anything else: a duplicate gone from its
  place becomes `missing`, and one whose original went missing is listed as
  orphaned, never promoted to original on its own. `flib reprocess` and
  `flib fix` leave duplicates alone; search (CLI and MCP) leaves them out
  unless asked (`--duplicates`, `include_duplicates`), and `flib inspect`
  and `get_file` say what a duplicate is a copy of.
- One writer at a time: the scheduled run, a manual run and MCP write tools
  share a single-instance lock. The database runs in WAL mode so MCP reads
  never block a run.

## Known limits

Found in safety reviews (the first one of M1) and accepted for now:

- **The secret scan sees what flib reads.** The first `SCAN_WINDOW`
  (256,000) characters of a file's text, a PDF's first 20 pages (within 5 s),
  a file with no reader when it is 1 MB or smaller (`SNIFF_LIMIT`), and the
  names of an archive's list (a compressed tarball up to 512 MB,
  `MAX_TAR_BYTES`, as far as 64 MB inflated reach). A secret past those
  limits is not seen and the file is filed as usual. A file not read at all
  (`TooSlowError` after `READ_SECONDS` on the last of `limits.max_attempts`,
  earlier ones failing with an attempt counted, `FileMetadata.too_slow`; an
  unreadable file; or a reader that failed on a file that is not plain text
  either: `FileMetadata.unscanned`) goes to review with the reason `unread` (`files.review_note`, migration 0023) instead of being
  filed (second security audit, M6; issue #175). A password-protected PDF
  or Office file (`ProtectedError`) is expected, not damage: filed from its
  name as before.
- **Same-user races.** Between checking a category folder and renaming into
  it, another process running as you could swap the folder for a symlink.
  Closing that needs `renameatx_np` relative to a directory opened with
  `O_NOFOLLOW`; it requires an attacker already running as you.
- **Input folders other accounts can change.** An input folder owned by
  another account, or writable by one (group or world writable, such as
  `/Users/Shared`), is theirs to change at any time. The way to every input is
  checked on each scan (`fsops.changeable_above`, second audit M8): an input
  reached through a folder or link another account owns, or one in a folder
  others can write to (unless sticky), is refused, naming that folder, since
  it could become a link to a private folder of yours above the input, which
  `O_NOFOLLOW` on the input itself does not see. flib never reads an
  input folder that is a symbolic link another account could have made or
  changed (one of yours, in a folder only you can write to, is followed one
  hop, `readlink` not `realpath`, to a folder that is not a link and that no
  other account can change on the way, `fsops.trusted_path`; that folder's
  inode, device and volume UUID are kept in `meta` (`scan.input_links`) and
  any other folder there later is refused until the link is made again),
  lists it through a
  descriptor opened without following one, records its
  device and inode, and before each move checks the item's folder is still
  that very folder; each move journals the folder it took the item from
  (`src_parent_ino` with `src_parent_dev` and the volume's UUID,
  `src_parent_volume`, migration 0021: the UUID survives a remount, the
  device number does not) and `flib undo` puts it back only into that
  folder, through a descriptor of it, never through a link or a folder put in
  its place; when the folder cannot be confirmed (a volume with no UUID that
  was mounted again) it refuses and says where the file is, to move it back
  by hand; a matching UUID on another device (a remount, or a copy of the
  volume mounted in its place) is accepted only for a folder no other
  account can have arranged (`trusted_path`). A move journaled before 0021 goes back only into a real folder of
  yours whose every folder and link on the way is yours or the system's and
  none in a folder others can write to (unless sticky). `flib check-config`, `flib
  doctor` and the Settings page warn about such a folder. What remains: each
  item is still read by path after the folder is listed, so another account
  swapping the folder in the moments between listing and reading can make
  flib read (and send to the provider) one file of a folder of yours that
  has the same name, though it then refuses to move it (a different inode);
  an undo across volumes copies into the original folder through a descriptor
  of it once its identity is checked (`fsops.copy_move_into`: the staging
  folder is made in it, the copy written there by path only while the path
  still leads to it and checked to be in it, then renamed relative to the
  descriptors, second audit L12); and the last step of deleting a cross-volume source
  (a file's `unlink`, a folder's `rmdir`) is by name after its identity was
  checked, so a swap in that instant is not excluded. Flib organizes only
  folders that are yours as safely as described above: keep shared folders
  out of `inputs`.
- **One lock per database.** Two configurations with different databases
  but the same input folders are not excluded from each other. A race there
  ends in a failed move, never a lost file.
- **Environmental failures use attempts.** A move that fails because a
  category folder is a symlink, or a cross-volume copy that fails or does
  not match, counts as a failed attempt; after `max_attempts` the file is
  left alone until the index row is cleared. A full disk or quota (`ENOSPC`,
  `EDQUOT`) does not count: the item is retried every run.
- **No moves to exFAT or FAT.** Those file systems cannot rename without
  replacing (`RENAME_EXCL`), so flib refuses to copy there rather than risk
  overwriting a file; such a destination fails the item.
- **Locked items stay.** A locked item is not moved: on one volume the
  rename fails; across volumes it is refused before copying, and so is a
  folder with anything locked inside. Unlock it in Finder (Get Info) to let
  flib move it.
- **An unmounted volume waits.** A move interrupted while its library
  volume is unmounted stays unresolved (and its file is not processed
  again) until the volume is back.
- **`flib fix` stays on one volume.** A correction is a rename inside the
  library; a category folder that is the mount point of another volume
  fails the fix with nothing changed.

## Data

One SQLite file, outside the organized folders (default
`~/Library/Application Support/file-librarian/library.db`):

| Table | Holds |
| --- | --- |
| `files` | one row per file or folder unit. Identity: `sha256` (a folder unit's manifest digest, with `is_unit` 1), `extension`, `size_bytes`. Where: `original_name`/`original_path` and `current_name`/`current_path`. What: `source_url` (the download origin), `category`, `description`, `tags` (JSON array), `confidence`, and which name the model judged better (`name_choice`: `original` or `proposed`, with `name_choice_reason`; NULL when no rename was considered), and what category layouts file by (#86): the date the document refers to (`document_date`, YYYY-MM-DD) and the organisation it comes from (`issuer`), both from the answer and NULL when the model gave none or on rows filed before migration 0014, and the date the file's `{year}`/`{month}` were taken from when it was filed (`layout_date`: the document date, else the download date, else the processing date), kept from then on so file metadata never moves a filed file. What the document states (#88, migration 0015), from the answer and NULL when the model gave none or on rows filed before: its total or amount due in the currency's minor units (`amount_minor`, an integer, so sums are exact) with its ISO 4217 code (`currency`), when it is due (`due_date`, YYYY-MM-DD), the month or year it refers to (`period`, YYYY-MM or YYYY) and what sort of document it is (`kind`, a CHECK on the closed list of `fields.KINDS`); never a document, account or ID number. State: `status` (`organized`, `review`, `skipped`, `missing`, `failed`, `sensitive`, `duplicate`), `attempts` and `last_error` (RF-30), `provider`, `model`, `run_id`, `processed_at`. For a file in review, why (`review_reason`: `low_confidence`, `unknown_category`, `category_removed`, `moved_by_hand`) and the category the model suggested (`review_category`), both NULL outside review. For a duplicate (status `duplicate`, RF-21), the row of its original (`duplicate_of`), kept whatever its status becomes later. The input folder it was taken from (`source_input`, #89, migration 0016; NULL on older rows, whose input is the folder of `original_path`), kept from then on, and whether its input's fixed category filed it with no AI (`filed_by_rule`, cleared by any correction). For a sensitive file, whether its name alone or its content made it so (`sensitive_by`: `name` is looked at again on every scan) and why, in words (`sensitive_reason`). Dormant since the list of what is due was removed, kept with what they hold and never read: `settled_at` (when a document was marked paid or done) and `due_reminded_for` (migration 0017; a done-mark already journaled can still be undone). A content has one row besides its duplicates' (a partial unique index on `sha256`) |
| `runs` | one row per `flib run`, `flib fix` or `flib reprocess` (and each MCP `recategorize_file`), with `mode` (always `run`: simulations record none), what started it (`trigger`: `schedule`, `manual`, `mcp`, `reprocess`), `started_at`/`finished_at`, counts (`files_seen`, `files_moved`, `files_review`, `errors`, and `files_duplicates`, the duplicates set aside) and the estimated provider cost (`cost_usd`: 0 for a fix, NULL when the provider's prices are unknown and on runs recorded before migration 0010; `files_duplicates` is NULL on runs before 0013) |
| `operations` | the journal behind `flib undo`: one entry per move (`src_path`, `dst_path`, `status`: `planned`, `done`, `undone`, `failed`, `skipped`), with the device and inode moved (`src_dev`, `src_ino`, so recovery and reconcile know the very item even if it was edited) and of the folder it was taken from (`src_parent_dev`, `src_parent_ino`, migration 0021: undo returns the item only into that very folder; NULL on older rows and on `flib fix`), the Finder tag the move added (`finder_tag`), the phase of a cross-volume copy in progress (`copy_phase`, with `copy_key` naming its staging and trash paths, `copy_src_dev`/`copy_dst_dev`, and the device and inode of the item copied, `copy_item_dev`/`copy_item_ino`, the only entry recovery deletes once moved aside), for `flib fix` and `flib reprocess` the status and category it sets (`fix_status`, `fix_category`) and, for `flib reprocess`, the ones the file had before (`prev_status`, `prev_category`; undo gives those back), when it was undone (`undone_at`, set by undo and by the recovery of an interrupted undo), and, for a move that takes over a `missing` row (RF-21), the record the row gets (`pending_record`, JSON) |
| `index_changes` | what a run changed in the index without moving a file (a category renamed in rows and corrections, a Finder tag renamed in the journal, a new description, tags, confidence, document date, issuer, layout date, amount, currency, due date, period or kind, a review reason set or cleared by `flib reprocess` or `flib fix`): `target` (one of a fixed list of columns), `row_id`, `old_value`, `new_value`, `status` (`done`, `undone`). Reverted by `flib undo` with the run, and with one file by `flib undo --file` |
| `corrections` | user recategorizations and renames (`flib fix`, and those `flib reconcile` finds): `field` (`category` or `name`), `old_value`, `new_value`; the latest per file and field, while still in effect, are sent as examples and are part of the cache key |
| `layout_folders` | the folders flib created while moving files (`path`, NFC, with `run_id` and `created_at`): of two folders holding the same issuer, the planner prefers one of these |
| `classification_cache` | answers already paid for, per content (`sha256`) and `rules_key` (a hash of provider, model, effort, categories and hints, language, examples and prompt version; answers that saw an image or PDF have a key of their own), kept 7 days (`classifier.CACHE_DAYS`), so `flib run` after `flib simulate`, or `flib reprocess`, does not pay twice |
| `files_fts` | FTS5 index over `original_name`, `current_name`, `description` and `tags`, kept in step with `files` by triggers; accents ignored |
| `meta` | flib's own bookkeeping as key and value: `summary.last_at` (when the periodic summary was last written), `duplicates.first_moved_at` and `duplicates.notice_seen_at` (for the one-time note about duplicates) |
| `embeddings` | only with `search.semantic.enabled`: one vector per file for semantic search (`vector`, float32, normalized, as a BLOB), with `model`, `dimension` and `text_hash`, a hash of the embedded text (names, category, tags, description, after the model's document prefix; never content), so a changed row or model is embedded again; never for a sensitive or `never_send` file, nor for a duplicate. Searched by brute-force cosine in pure Python (`embeddings.py`), no extension |

Schema changes are new numbered files in `db/migrations/`; the applied version
is `PRAGMA user_version`. Names and paths are stored in Unicode NFC.

## Reprocessing

`flib reprocess` (`reprocess.py`, RF-37) runs files already in the library
through stages 2 to 5 again when the rules change: categories, hints,
naming, the model. It never scans the input folders.

1. **Select.** Index rows that are `organized` or in review and live inside
   a folder of `output_root` (not through a symlink), narrowed by the search
   filters. Each must still be at its recorded path with its indexed content
   (otherwise: run `flib reconcile`); one only in iCloud is not read. Rows
   `sensitive` are never selected, and a sensitive name or a `never_send`
   match under the file's original name counts like one under its current
   name.
2. **Estimate.** Answers already in the classification cache are free; the
   rest are priced from the prompt's length before anything is sent, and
   the user is asked.
3. **Classify and plan** with the same classifier (cache, cost cap,
   sensitive check, `never_send`) and planner. A file's own name is free for
   it, so a file whose answer did not change stays exactly where it is. A
   file the provider is now unsure about stays in its category; one that
   cannot be classified stays where it is. Corrections in effect are the
   user's: a corrected category is kept, a corrected name is not renamed,
   and a file with both is not even sent (`--override-corrections` lifts
   this).
4. **Apply** through `executor.relocate`: one run with trigger `reprocess`,
   journaled and recovered as above, undone as a whole by `flib undo`, Finder
   tags swapped as `flib fix` does. A new description, tags or confidence
   is written only where it differs, journaled in `index_changes` so undo
   gives the old ones back. The command first takes the instance lock just
   long enough to finish any interrupted move (`recover`), so it plans on an
   index that matches the disk. Steps 1 to 3 and both questions then run
   without the instance lock, so an unanswered question never blocks a
   scheduled run, but under a second lock of their own
   (`flib-reprocess.lock`): two reprocesses never plan, and pay, at once.
   The executor then checks each item again under the instance lock (its
   index row, and the file's inode, size and modification time) and skips
   what changed. File names are kept unless `--rename`; a file the
   user put in a sub-folder of its category stays there unless its category
   changes.

A category that organized files still use but the configuration no longer
lists is an *orphan*. Every command warns about it, and plain reprocessing
refuses until an explicit migration ran: `--rename-category OLD NEW` moves
the files to the new folder (no AI) and renames the category in the index
and in past corrections, so they stay in effect; `--remove-category OLD`
reclassifies its files among the remaining categories (unsure ones go to
review), or with `--to-review` sends them all to review without asking
anyone. The index side of a rename (rows that do not move, corrections, and
for a rename that only changes case, which is the same folder on macOS, the
organized rows and the Finder tags flib set) is written in `index_changes`
with the run before any file moves, so `flib undo` reverts all of it, even
after a crash in between; a rename run again after such a crash takes over
what the first left, so one undo reverts both. The emptied folder is left in place; undo makes a
missing folder inside `output_root` again. After a reprocess that changed
nothing, plain `flib undo` refuses rather than reach back to an earlier run.

`--fill-fields` (#88) selects only the library files without structured
fields (no `kind`), asks after the estimate, and keeps only those fields of
each answer, written where the index has none: categories, names,
descriptions and places stay. The values are journaled in `index_changes`
with one `reprocess` run, so `flib undo` clears them again.

## The MCP server

`flib mcp` (`mcp_server.py`) is another front end over the same modules, built
on the official MCP Python SDK and served over stdio. The SDK is the optional
`mcp` extra (`./scripts/install.sh --with-mcp`, always in the Homebrew
install); only this command imports it,
and without it the command explains how to enable it:

| Tool | Reuses |
| --- | --- |
| `search_files` | `search.py`, as `flib search`; `semantic` is `--semantic`; the field filters are `--issuer`, `--kind`... |
| `summarize_amounts` | `search.sum_amounts`, as `flib search --sum`: totals per currency, optionally grouped |
| `get_file` | the index row and its journaled moves, plus the download origin and iCloud-only check `flib inspect` uses (a cloud-only file is never read) |
| `list_recent` | the index: the newest organized files, optionally in one category |
| `list_review` | the index: what waits in the review folder and why (`review_reason`) |
| `get_stats` | `Store.stats()`, as `flib status`: counts by status and category, the size filed, the last run and this month's provider cost |
| `recategorize_file` | `fix.fix_file`, as `flib fix`, with run trigger `mcp` |
| `undo` | `undo.py`, as `flib undo` |

- Reads take no lock and open the database only for the call (WAL mode).
- Each write takes the instance lock for the call only, finishes an
  interrupted journal first (`recover`) and fails at once if a run holds the
  lock. An idle server holds neither the lock nor the database, so the daily
  run is never blocked by an assistant left open.
- `mcp.read_only` is `true` by default and then the write tools are not
  registered at all; the server's instructions say it is read-only. With
  `false`, `recategorize_file` and `undo` are annotated `destructive_hint`,
  `undo` takes exactly one of `run_id` or `path` (never "the latest run") and
  refuses runs with trigger `reprocess` (a reprocess or a description scrub,
  undone in the terminal only), and a new name must keep the file's
  extension. `flib mcp` says the mode on stderr when it starts.
- Results are metadata and model-written descriptions (scrubbed of
  identifiers by the classifier, see `privacy.py`), never file content.
  Every value that came from a file or from the model (paths and names,
  descriptions, tags, document fields, suggested categories, name-choice
  reasons, download hosts, history paths, group names of a sum) is under an
  `untrusted` key; the instructions list them and say they are data. Of the
  download origin only host names are given. Files with status `sensitive`
  are never listed (`search_files` filters them in SQL) and `get_file`
  refuses them; `get_stats` counts them. Paths must be absolute and must be
  in the index.

## The interface (`flib ui`)

`flib ui` (`ui/`, #113) is a third front end: an HTTP server on 127.0.0.1
that exists only while in use, built on `http.server` and threads from the
standard library. Pages are static HTML, CSS and JavaScript in the package
(`ui/pages/`, `ui/static/`), loaded into memory at start; the JavaScript reads
a versioned JSON API (`/api/v1/...`, `ui/api.py`) built from the same modules
as the command line. Status (`status.collect`, as counts) is such a page.

Activity and Search (#114) are built on the server instead
(`ui/views.py`), so they read without JavaScript: `ui/markup.py` makes every
element, and escapes every value with `html.escape`, text and attributes
alike; only what it built itself goes in as markup, and the page frame is
filled in one pass, so a file named `{{csrf}}.pdf` stays a name. They read
through the same modules as the command line and the MCP server
(`activity.collect`, `search.search` / `semantic_search` / `sum_amounts`),
with the index opened read-only (never created or migrated).
Activity lists the runs of the last 7, 30 or 90 days (never simulations)
from the undo journal, sensitive files as a count only, and what each run's
log says about the Mac being locked (the lines `catchup.py` writes). Search
takes its words and filters in a form body (`POST /search`, `POST
/search/export`), never in the address, which would keep them in the
browser's history. `POST /search` keeps the form on the server, under a
random id tied to the session (the latest 32, dropped with the session), and
answers 303 to `GET /search?r=<id>`: post, redirect, get, so Back and Forward
reload a GET instead of asking to resubmit a form; an id no longer kept shows
the empty form and says so. Activity puts only fixed choices in the address
(`?days=30`); any other value or any other name is 400, and so
is a query on `GET /search`. The search form's own fixed choices (`by`,
`limit`) are enforced the same way. Search never lists a sensitive file: it
says how many matched. Its title and count say how many matched in all, not
the page's limit ("Search: 50 of 111 matches", `Store.count_files`, sensitive
files left out); a search by meaning, which keeps only the closest, says "the
50 closest matches". Names on the pages lose their Unicode format
characters (category `Cf`), so a right-to-left override cannot make
`invoice\u202efdp.command` read as a PDF, and every name, and a path that ends
in one (a renamed move in Activity, a duplicate's original), is isolated left
to right (`<bdi dir="ltr">`), so a right-to-left name keeps its order (#127).
The CSV export is an attachment
(`Content-Disposition: attachment`, `nosniff`) of up to 5000 matches,
whatever the page's limit, with a last row saying so when there were more;
a cell that starts like a formula (`=`, `+`, `-`, `@`, a tab, a carriage
return) gets a leading apostrophe. Open and Show in Finder (`POST
/files/open`, `POST /files/reveal`) take a file's index id, never a path. The
server reads the path from the index and checks it again: organized, in
review or a duplicate, never sensitive; no `..`; its real path
(`os.path.realpath`) inside `output_root` or an input folder, with no
symbolic link below that folder (a link above it, such as `/var`, is the
folder's own); still there. It then runs `open -- <real path>` (or `open -R
--`). **Open** goes further, because opening a file in macOS can run it: only
a regular file with no execute bit, with an extension in
`views.OPENABLE_EXTENSIONS` (PDF, images, plain text and CSV/JSON/Markdown,
modern Office, OpenDocument and iWork documents, mail, audio and video; not
the legacy `.doc`, `.xls` and `.ppt`, which can carry macros), that chose no
app of its own (no per-file "Open With", `com.apple.LaunchServices.OpenWith`,
which flib's moves keep; no Finder type or creator code, bytes 0 to 7 of
`com.apple.FinderInfo`) and is not an alias (`kIsAlias`). An attribute that
cannot be read counts against opening. A folder or bundle (an `.app`), a script or program (`.command`, `.terminal`,
`.tool`, `.sh`), a location file (`.webloc`, `.fileloc`, `.inetloc`), an
installer, disk image, profile, workflow or `.jar`, an HTML page, an alias
or an unknown extension gets 403, and the pages show only Show in Finder for
it. Asked, the reply is 204: the browser stays on its page and nothing goes in
its history. Refused, a browser (`Accept: text/html`) is sent with 303 back to
the page the button was on, which says why (#127): post, redirect, get, as the
actions do, so Back and Forward never land on a form's reply ("Confirm Form
Resubmission"). The forms say which page with fixed fields (`back` = `search`
with the kept search's `r`, or `review`), checked before
anything is opened, and the address is built from those fixed parts only, so
it is never an open redirect; what was refused is kept for the session like an
action's outcome (`?n=<id>`). A script (no `text/html`) gets the status and a
short page, as before. Error pages say what went wrong in general words; no `OSError` or
`sqlite3` text, which holds paths, reaches a page. None of these routes
moves, renames or deletes anything.

**Languages** (#126, `i18n/`). The interface and the menu bar item speak the
configuration's `language`: English, the source and the fallback, or
Brazilian Portuguese. One catalogue, `i18n/messages/` (a module per part of
the interface, merged at import with a check that no id is in two), maps
message ids to text per language; no gettext, nothing compiled. `t(id,
**params)` is a `Msg`, a `str` whose value is the text in the language in
use when it was made and which keeps its id and parameters, so a kept
outcome or a module constant is rendered again in the language of the page
that shows it. Sentences are whole, with named placeholders; a `Plural`
picks `one` or `other` from one whole number (English: 1; pt-BR, after CLDR
and formal grammar: 0 and 1), and its `zero` form for exactly 0 when it has one:
every pt-BR plural that shows its number does ("nenhum arquivo", never "0
arquivo"; a test checks), while English keeps "0 files". `ui/markup.render` escapes the translation and
every parameter alike: only the catalogue's own backticks become `<code>`, a
value's backticks stay text, and a hostile translation or value cannot add
markup. The language is a context variable the server sets at the start of
each request from the running configuration, so a change on the Settings
page applies from the next page, the outcome of that change included; an
unknown value is English. The packaged pages fill `{{t:<id>}}` slots
(`markup.page`); Status's script gets its messages and formats in a
`<meta>` element and fills them with `textContent`. `i18n/formats.py`
writes dates, times and money for display (`25/11/2026 22:48`, `R$ 1.234,56`
in pt-BR; English as before) without the process locale, which is not
thread-safe; CSV exports, addresses and the file keep machine formats. A
typed amount (`formats.parse_amount`, the one rule for Settings' cost caps and
Search's amount filters) takes `.` or `,` as the decimal point
and refuses a lone thousands-like group (`1.234` in pt-BR, `1,234` in
English) rather than guess. Texts of flib's core that the pages show
(search filter errors, fix and undo refusals) are put in the catalogue's
words when `i18n/core.py` recognises them, else shown in English. The menu
bar's fixed entries are put in the applet when it is built, so a change of
language rebuilds it (`menubar.refresh`, as `--refresh` does), after the server
already uses the saved configuration, and a failed rebuild is said on the page,
never a failed save; its two
lines are written in `state.json` in the language of the moment, still
ASCII with `\uXXXX` escapes. Tests check every id is in both languages with the same
placeholders, every id is used, and no word of the interface is left
outside the catalogue (`tests/unit/test_i18n.py`).

**The command line and the notifications** (#141, `i18n/messages/terminal.py`)
follow the same catalogue. `cli._load` reads the configuration and sets the
language with `i18n.language_of`, the one rule: the configuration's `language`,
else English. Before that, and when the configuration is broken, the output is
English, and the root callback resets the language at every invocation.
`--help` stays English, because typer builds it at import. These stay English
whatever the language:

- `--json`, the MCP server (`serve` resets the language) and `flib doctor`
  (`build_report` runs under `i18n.using("en")`);
- a run that launchd started (`_load(speak=False)`), whose output goes to a log;
- every log file: `runlog` writes each line with `i18n.english`, so a pt-BR
  terminal and an English log come from the same `Msg`.

Formatted values that a log may need are passed as `formats.later(...)`, so the
English rendering formats them again as English (`US$ 0.0123`).

The core modules (`status`, `search`, `fix`, `undo`, `lock`,
`scheduler`, `notifier`, `menubar`) build their messages and refusals with `t()`:

- In the terminal, the message is in the configuration's language.
- In the MCP server, it is in English.
- On a page, `i18n.core.core` matches a `term.*` message by its English and
  puts it in the page's own words, so the pages show what they did before.
  The pages call `english(exc)` where they read an exception's text.

What the core records in English (a planner's reason, an undo's skip reason, a
failure's kind, a skip reason in a log) is shown by `i18n.core.detail`. The
English of each message is the recorded text, and a test checks that, so
`status.count_skips` and `activity` still read the logs.

The periodic summary is posted in `language_of(config)` even though its log
line is English. The Status page, the menu bar and `flib status` build the last
run's summary from the same ids (`js.last_run`, `js.trigger.*`, `activity.*`).

The rows of a run's table pad their first word to one width per language, and
`formats.width` and `ljust` measure terminal columns, not code points.

`flib init` speaks before any configuration exists: `_init_language` uses the
language of the configuration it would replace, else `onboarding.detect_language()`
(the shell's locale, the same signal that picks the Portuguese folders), and then
the language the user answers.

`ConfigError` keeps `str(exc)` English, the format the Settings page reads, and
holds `problems`: each refused field with its reason. `ConfigError.text()` says
them in the language in use. `i18n.core.refusal` keeps pydantic's English
exactly and gives the catalogue's words for flib's own validators (they raise a
`Msg`) and for the common pydantic error types; any other type stays English.
The Settings page shows the same reasons in its own language.

`check-config`'s input rules reuse the Settings page's messages
(`settings.rules.*`).

Tests (`tests/unit/test_i18n.py`) scan the command line's functions for words
outside the catalogue. `tests/unit/test_i18n_terminal.py` and
`tests/integration/test_cli_language.py` check each command in pt-BR.

**Review and undo** (#115, `ui/review.py` for the pages, `ui/actions.py` for
the actions) are the first routes that move files. They never move a file
by a path of their own: each action calls what the command line calls,
`fix.fix_file` (`flib fix`) and `undo.undo_run` / `undo.undo_file` (`flib
undo`), plus `fix.fix_files`, which
does several fixes as **one** run, so one undo reverts an "Accept all";
the run's counts come from its journal, also when recovery finishes a batch
a crash cut off. Each action:

- is a POST in `POST_ROUTES` (`/review/file`, `/review/accept`, `/undo`),
  so it gets the cookie, exact-origin and CSRF checks, and
  answers 303 to a GET page with `?n=<id>`: what happened is kept on the
  server for the session (the latest 32, like searches), so no name goes in
  the address and reload, Back and Forward never act again;
- names files by index id, never a path (a `path` field is ignored), and
  carries a *pin*: a digest of the state the page showed (id, status, path,
  content hash, category, review reason and suggestion; for an
  undo, the journal entries it would revert; for Accept all, the ids and
  pins of every file listed). Under the lock the pin is computed again from
  the index; a file moved, renamed, undone, deleted or handled in another tab
  or by a run since is refused ("no longer as the page showed it"), so a
  double submit, a second tab or a page left open never acts on a stale row;
- takes `lock.instance_lock` for that action only, finishes an interrupted
  journal first (`executor.recover`), as `flib fix` does, and when a run
  holds the lock says so and does nothing; it never creates the index, and
  writes only to one of exactly this flib's schema (an older one is left
  for the next `flib run` to migrate);
- validates every choice: the category must be configured (an exact name
  from the page's list, else 400); a new name goes through `fix`'s
  sanitiser (no `/`, `:` or leading `.`, at most 255 bytes); ids are ASCII
  digits; collisions follow the mover's rule (the next free `-N`, never
  overwritten);
- refuses a sensitive file without naming it, and undo of a run that moved
  a file now sensitive (`flib undo` in Terminal does it);
- reports with `flib`'s own words, the path taken out (`This file has no
  move to undo`), and general words for anything that carries an `OSError`;
- acts on the row the form named: `fix_file`, `fix_files` and `undo_file`
  take the index id (`file_id`), since several rows can share a
  path; `fix_files` stops at an index error, keeps what moved journaled, and
  says how many moved, with the run to undo.

A review group in an address (`?g=`) is an HMAC of its reason and
suggestion keyed with a secret of the session, so the model's words cannot
be guessed back from the browser's history. The undo pages ask `undo.skip_reason`, the
same function `undo` acts on (gone, moved again since by a later run, edited
since, locked now, original folder gone outside the library, old place
taken), and list what will be skipped and why; with nothing to put
back there is no button, and Activity offers Undo only for runs and moves
where something can still go back (a cheap look, no hashing). Undoing a fix
deletes the corrections it recorded (`corrections.operation_id`, 0019); a
run that fixed many files the same way is one example for the classifier
(`classifier.correction_examples`), while every correction is kept for
`flib reprocess`, which protects each corrected file. Recovery trusts a
file's content at a journaled destination only when the inode cannot tell
and the source no longer holds the indexed content (gone, or something else
there now), never while the source still holds it: a name is journaled
before the exclusive rename tries it.

Undo is always two steps: `GET /undo?run=<id>` or `?file=<id>` shows what it
would put back and where (from `undo.run_undo_plan` / `file_undo_plan`,
which `undo_run` and `undo_file` use too, so the page refuses exactly what
the command line refuses, in its words), and its button posts it. Accept all
works the same way: `GET /review/accept?g=<group>` (a digest of the reason
and suggestion, never the model's words) lists the oldest
`actions.BULK_CAP` (500) files of the group, and its button posts their
ids. Review lists at most 5,000 files, by reason and suggestion, the biggest
group first, 100 a page (`review.PER_PAGE`, a pager says which of how many;
each group keeps its whole count and its Accept all), and counts the rest; a
missing file is shown with no buttons.

**A confirmation over the page it came from** (`markup.over`). The
confirmation pages (accept a group, undo a run or a file, add the suggested
category, restore the previous settings, stop organizing a folder) are drawn
as a dialog over the page they belong to, so the person keeps their place.
There is no script and no new route: the server builds that page again for
the same GET and puts its `<main>` content underneath the card. Which page is
fixed per route: Review for accepting a group and adding a category, Settings
for its two confirmations, and for Undo the one the undo's redirect already
picks, Review when the referrer's path is `/review` and Activity otherwise
(`_Handler._origin`; nothing else of the address is used, and no request
parameter chooses it). What is underneath is a picture, not a page to act on:

- it is built with an **empty CSRF token**, so every form in it carries
  `csrf=""` and a post from it is refused (403) like any forged one, even in a
  browser that ignores the next two;
- it sits in `<div class="behind" inert aria-hidden="true">`: no focus, no
  click, no text selection, out of the accessibility tree;
- the dialog's layer covers it (`pointer-events: none` on it as well), and the
  page underneath does not scroll.

The card is `role="dialog" aria-modal="true"`, labelled by its heading, and
takes the focus (`autofocus`); Cancel is a plain link back. A confirmation with
nothing to confirm (no form: the group is gone, the library is empty) is shown
alone, and so is one whose page underneath cannot be read (it says all it
needs to). The page underneath holds what that page shows anyway, to the same
session, so nothing new is disclosed; it is built per request and never
stored. Tested by `test_a_confirmation_is_drawn_over_the_page_it_came_from`,
`test_a_form_from_the_page_underneath_is_refused`,
`test_undo_is_drawn_over_review_or_activity_only`,
`test_restore_is_drawn_over_the_settings_page`, and in a real browser
(`test_review_and_undo_in_a_real_browser`: the focus on the dialog, Tab never
reaching the page underneath, a click there landing on the layer).

**Thumbnails** (#155, `ui/thumbnails.py`). Each Review card shows a picture at
its left: for an image (`png`, `jpg`, `jpeg`, `gif`, `webp`, `heic`, `heif`,
`tif`, `tiff`, `bmp`) or a PDF, an `<img>` (`alt=""`: the name and description
beside it say what it is; `loading="lazy"`, 96 by 96, 56 on a phone) over a
neutral page with the extension that the stylesheet draws, which shows when
the picture fails (a CSS `::before` covers the browser's broken-image mark).
The `<img>` asks `GET /review/thumbnail?id=<id>&v=<token>`: `v` is an HMAC,
with the session's secret, of the file's pin (`actions.file_pin`), so an
address from another session, for another file or for a state the page did not
show is 404. The route needs the session cookie and, when the browser sends
them, `Sec-Fetch-Dest: image` and `Sec-Fetch-Site: same-origin` (never `none`,
an address typed or opened); every refusal is a plain 404, after the usual
guard (exact `Host`, no other `Origin`, no cross-site `Sec-Fetch-Site`, which
are 421 and 403 as everywhere). The file must be in review now, not a folder
unit, inside the library with no link below it (`views.real_location`), a
regular file, of an allowed extension, and not sensitive: its status, either
of its names (`sensitive.sensitive_name`) or `never_send` refuses it, although
a sensitive file never reaches review. What is served is never the file: the
worker copies it (at most 50 MB, `O_NOFOLLOW | O_NONBLOCK`, an iCloud-only file
is never read) into a 0700 folder inside the cache, checks that its SHA-256 is
the index's, reads its first bytes (`sniff`: PNG, JPEG, GIF, WebP, HEIC/HEIF,
TIFF, BMP or PDF; an image name must hold an image, `.pdf` a PDF; an SVG or
HTML named `.png` stops here), and runs `/usr/bin/qlmanage -x -t -s 256 -c
<type from the first bytes> -o <that folder> <the copy>` (a fixed argument
list, no shell, its own process group, an environment of `PATH`, `TMPDIR` and
`HOME` only; `qlmanage` is killed after 8 s, though Quick Look's own extension
may go on with the file for some seconds more). Before Quick Look sees an
image, its own headers are read from the copy (`pixel_size`: PNG, BMP and WebP
headers, a JPEG's first frame header however far its other segments push it, a
GIF's screen and first frame, a TIFF's first image directory wherever it is),
and one that says more than 100 million pixels, or whose size cannot be
found, is refused: a 2 MB PNG can say 26000 by 26000, a 4.6 MB TIFF 40000 by
40000. HEIC/HEIF and PDF are not read this way (`UNCHECKED`): only the timeout
bounds them. Its PNG is then
taken apart and written anew (`clean_png`: every CRC checked, at most 256
pixels a side, 8 bits, not interlaced, pixels that inflate to exactly the
header's size; only the header, palette, transparency and pixels go into the
new file, so no EXIF, text or ICC profile). It is served as `image/png` with
`nosniff` and `Cache-Control: no-store` like every reply (no validator: the
browser's disk cache, which flib cannot prune, never holds a picture; the
server's cache is enough); the CSP is unchanged (`img-src 'self' data:`
already allowed it). One picture is made at a time, on one worker thread; a
request waits at most 4 s, and at most 6 wait at once (as many connections as
a browser opens to one host): one more gets 404 at once, without waiting for a
place, so at least 2 of the 8 request threads stay free for pages. A job nobody waits for any more is cancelled before it
starts. A lasting failure (not what its name says, too large in bytes or
pixels, nothing drawn, a PNG `clean_png` refuses) is remembered as
`<key>.failed` and never tried again; the page then asks for nothing. A
timeout is not: killing `qlmanage` does not stop Quick Look's extension, so
after one the worker rests 10 s before the next file. A timeout counts only
when the file ran clean, that is when no *other* file timed out within 30 s
before it started (a file's own timeouts never excuse it, so reloading Review
cannot keep a slow file from being counted, nor make an innocent one pay for
it); after 3 counted timeouts, kept across runs in `<key>.tries`, the file is
given up for a day (`<key>.failed` holding `timed out`), then tried again. A passing failure is not
remembered on disk (locked, in iCloud); a file changed since it was indexed
is remembered in memory by its inode, size and modification time, so it is
not copied and hashed again until it changes. Pictures are kept in
`confstr("CS_DARWIN_USER_CACHE_DIR")/file-librarian/thumbnails/<digest of the
index's path>` (one folder per index, so two `flib ui` of two configurations
never prune each other's pictures or counters; folders 0700, files 0600,
written to a new file and renamed), keyed by a digest of the content's SHA-256
and a version; a kept picture goes through `clean_png` again
when read. Entries of files no longer in review are removed when the server
starts and ends, and when the Review page lists every file in review; any
entry goes after 30 days, and there are never more than 1000. The first use of
the folder removes what a server that ended badly left (work folders, which
hold a whole copy of a file, and half-written files) once older than 10
minutes. If that folder cannot be made the user's alone, there are no
pictures. Ending the server kills a drawing in progress and joins the worker,
before it gives requests in progress their grace. Activity links Undo
for each run with something to revert, and for each move that is its
file's last one (what `flib undo --file` reverts). The pages have no
JavaScript: the Move form folds under a `<details>`.

**Add the suggested category** (#155, `ui/suggested.py`). A file in review
because the AI chose a category that is not set up (`unknown_category`) gets,
in Accept's place, a link to a confirmation page (`GET /review/new-category?
file=<id>`, or `?g=<group>` for the group's first `BULK_CAP`), whose button posts
to the same path (`POST_ROUTES`: cookie, exact origin, CSRF). The category's
name is **never taken from the request**: the server reads the suggestion from
its own index row (`review_category`, the model's words, which a document can
steer) and judges it (`suggested.judge`) as the Settings page judges a typed
name, and stricter. A name the model wrote passes an **allow-list**, not a
deny-list (`suggested.plain`): after NFC, every character is a letter whose
decomposed form (NFD) is an ASCII letter followed by combining marks only
(`Saúde`, `Educação`, `Café` pass; Cyrillic, full-width, small capitals,
Hangul fillers, Braille blanks, every other script or blank-rendering character,
and the Latin look-alikes and letters with no ASCII base, such as dotless `ı`,
long `ſ`, `ƒ`, `đ`, `ð`, `ø`, `ł`, `ß`, `æ` and `œ`, do not: a name with them can
still be added on the Settings page), an ASCII digit, a single space or one of `- & ' + ( ) ,`; it starts with a letter
or digit and ends with one or `)` (so no `.`, no leading `_`). Then: at most 64
characters; never cleaned up into another name (the Settings page trims, this
refuses); nothing that is too like an existing category, or the review or
duplicates folder of **any** language flib speaks, by a key that folds
compatibility forms, accents, case, spaces and punctuation away and takes `0`
for `o` and `1`, `I`, `i` and `l` for one letter (`Fínance`, `Fin ance`,
`Finance.`, `0ther`, `BiIls`, `Bi11s`, `Revisar` in an English library); the
edit built by `settings.new_category` with the defaults that page gives (no
hint, renamed by the pattern, no sub-folders), made in the text by `config_edit`
(a file without `categories:` gets the language's list written out, as on that
page) and accepted by `parse_config` (`settings.prepare`: `/`, `:`, `\`, a
leading `.`, ends with spaces, another category on the same folder); and in the
library, nothing of that name but a plain folder (a link or a file is refused).
YAML syntax in a name is written as a quoted string and checked by parsing the
new text back. A suggestion that fails is not offered; the card says why. The
confirmation page has no name field: editing the name would make it a second
"add a category" form, which the Settings page already is, and would put a name
in the request. The form carries the file's pin (or the group's pin and ids) and
the configuration file's pin. Under one hold of the instance lock (a run holding
it: said, nothing done), both pins are checked again (either changed: refused,
nothing written), the suggestion is judged again on the file as read then, and
every move is planned with the new configuration (`fix.plan_fix`): if none can
be done, nothing is written. Then **two writes, in this order**: the
configuration file (`settings.write_file`: backup, atomic rename, the bytes read
again right before it, as a Save), then the move (`fix.fix_file`, or
`fix.fix_files` as one run), with the configuration just written, since `flib
fix` moves only to a configured category. A failure after the first write never
raises: the page says the category was added and stays, and what the move did
(not moved and still in review, some skipped, the index error), and the server
goes on with the file it wrote, as after a Save. Undo is the move's undo
(`undo.undo_run`, from the result's button or Activity): it never removes the
category. The category is a change of the configuration, which the journal does
not hold, and removing it is Settings' one path (Remove, refused while it holds
files; or Restore, which this write's backup feeds); the result page links to
it. After an undo the file's suggestion is configured, so its card offers a plain
Accept ("Category set up since"). It runs one at a time with the Settings page's
Saves (`Ui.saving`), and the exact repeat of the request that just wrote the file
(same session, same body, and the configuration file and the files' pins still
as it left them) is sent to its outcome: a double click adds once and says what
was done, never "changed since" because of its own first click; after an undo
the same body is another request, refused as stale. The route is part of that
digest, so a body sent to another route is never taken for a repeat. The
confirmation shows the exact name apart (in a `<code>`), the folder as it is
spelled on disk when one is already there, and that the move keeps each file's
name (the naming pattern is for files filed there later). A review group's
suggestion names a configured category as macOS compares names
(`config.folder_key`: NFC and case folded), so a decomposed suggestion is
accepted once its category is added.

**Settings** (#117, `ui/settings.py`, `config_edit.py`) is the one page that
changes the configuration and launchd. `flib ui` passes it the path of the
file it loaded (`Ui.config_path`); `GET /settings` reads that file, the index
(read-only, for the categories' file counts) and launchd's state, and changes
nothing. Every value of the page is in **one form** with **one Save**
(`POST /settings/save`), in a bar fixed across the bottom of the window, on the
page's colour with a line above it (the page's bottom padding keeps its last
field clear of it). Without script the bar is always there and complete (Save,
and Discard as the form's reset); `ui/static/settings.js`, an enhancement under the
rules for page scripts below, says when a field differs from what was served
("1 unsaved change in What flib reads and sends" when they are all in one
section), marks the changed sections, hides the bar while nothing has changed
and slides it in when something has, and asks before leaving with unsaved changes. It also marks
the section in view in the section list (an `IntersectionObserver`: `aria-current` on
the list's links and, on a phone, the chip strip's own scroll position; nothing else). The actions that are not values have their
own small forms after the main one (forms cannot nest; their buttons name them
with `form=`): remove a category (`/settings/category-remove`), organize another
folder (`/settings/input-add`), stop organizing one (a confirmation page, then
`/settings/input-remove`), open the file, restore. Enter in a text field
submits the main form's only button, Save. All are in `POST_ROUTES`, answered
303 to `GET /settings?n=<id>` like the actions. Each form carries a *pin*, a
digest of the file's bytes as the page read them.

The Save is **all or nothing**. Under the lock, against the pinned file, every
section builds its edits from the form (a field the page never sends, or one it
sends once sent twice, is a 400); every refusal is collected, not only the
first; the edits are then made in one text edit and validated by the parser.
Any refusal (a value, the parser, another database) writes nothing: the page
comes back with each problem in its section, a summary at the top linking to
them, and every field as it was typed. Otherwise there is one write, one
backup, one "what changed" list and one Restore step. The schedule is part of
the same Save: launchd is asked once, after the file is written, and only when
the mode or time differs from what the page showed; its refusal is said next to
what was saved, never undoing or hiding it. What the page showed is carried in
the form (`schedule`, a digest of the mode, time and other configuration file
launchd had): the Save reads launchd again, and another state since (a
`flib schedule` in Terminal, another page) refuses the whole Save as stale, so a
schedule the page never showed is never removed or replaced. A page shown while
launchd's state could not be read has no schedule fields at all (`schedule` is
`unreadable`), and its Save leaves launchd alone; it is never taken for "off".
A refused Save keeps the pin its values were typed against: shown again over a
file that changed since, they are dropped and the page says the file changed. A
Save refused because the file changed since (another tab, an edit by hand) puts
nothing back in the fields either; what that page had that differs from the file
now is listed, read only, in the page's words, so nothing is lost unseen
(`ui/typed.py` reads the server's own form for the file to name each field and
value; each line gives both sides, what the page had and what the file has now,
since a value the person typed cannot be told from an old one the page showed). Any
refusal of the whole Save (a run holding the lock, the file changed since, the
write itself failing) keeps what was typed and the pin it was typed against, so it
comes back on the page or in that list, never lost unseen. The same comparison makes
a refused Save's page unsaved: its fields hold what was typed, so the bar says so
without script, the form gives `settings.js` the file's values (`data-file`, JSON
data in an escaped attribute: no token, no pin, no secret, which the form has none
of) so each field is compared with those, and Discard is then a link back to the
file's values, not a form reset. launchd's state is read again right before launchd
is asked (`flib schedule` takes no lock): changed while the file was written, the
settings stay saved and the schedule is left as it is, said so. Anything reading
launchd's state raises (its error, an unreadable file, a plist in
~/Library/LaunchAgents that is not one) is "cannot be read now", never a failed page.
One Save runs at a time (`Ui.saving`), and the exact repeat of the Save that just
wrote the file (same session, same body: token, pin and every field; the file still
as that Save left it) is sent to that Save's outcome: a double click says "Saved.",
never "the file changed since" because of its own first click. Only the last Save is
kept, as a digest; any field different is another Save.
No two edits of one Save may reach the same setting (`config_edit.collide`: the
same key twice, a key and one under it, an item deleted from a list another edit
indexes): such a set is refused whole, never applied with one silently winning.
A change of language writes the defaults it brings (the categories among them)
only where no other section of the same Save already writes that key whole.
Under `instance_lock` (a run in progress: said, nothing done) the file is read
again; a different pin (edited by hand, another tab, flib itself) is refused
and nothing is written. The change is then made **in the text**:
PyYAML, the only YAML library, cannot write a file back with its comments, so
`config_edit` splices new text at the positions PyYAML's composer reports for
each node (a scalar replaced where it stands, a missing key added at the end
of its section, a key's or item's lines removed, an item appended in the
list's style; an inline `{...}`/`[...]` collection is written again inline
as a whole). Comments, blank lines and key order around the edit stay byte
for byte, and every edit is checked: the new text must parse to exactly the
old data with that change, else nothing is written (anchors, aliases and odd
layouts end there, with "change it in the file"). The result is validated by
`config.parse_config`, the parser every command uses, **before** it is
written; its refusal is shown with the field and why. Then a backup of the
old bytes (`config.yaml.backup-<YYYYmmdd-HHMMSS>Z[-NN]`, UTC with a sequence number, so a clock or time-zone change cannot reorder them; only names of exactly that form are backups, so a file of the user's that starts the same way is never offered or deleted; created `O_EXCL |
O_NOFOLLOW`, 0600, the latest 10 kept) and an atomic write (a new temporary
file in the same folder, 0600, fsynced, renamed over the file). The file is read once more right before the backup and again right before
the rename: anything else there (an editor saved it meanwhile) refuses the
change and stays as it is. A file that is a symbolic link or a hard link, or
not the user's own plain file, is refused: replacing it would cut the link. A change whose file names another `database` than the
running server's is refused. The server goes on with the configuration it
saved. Restore (`GET /settings/restore`, then its button) shows what the
latest backup changes back and writes it the same way, after backing up the
current file, so a restore is undone the same way.

A field the user did not touch is left alone: each posted value is compared
with what the page showed after the clean-up a browser gives a one-line text
field (line breaks dropped) and the page's own (ends trimmed, NFC), so saving
one field of a category never rewrites another; a hint a text field cannot
hold (line breaks, tabs, longer than 300 characters) is shown as text, not
offered for editing. A cost cap is shown with every digit the file has (never
`1e-05`), and a value posted as shown is not written again. A section the
file still has that this flib no longer reads (`due`, `config.RETIRED_SECTIONS`) is
neither refused nor touched by a Save. What changed is said field by field ("Category Work
hint: old → new", "Category Taxes: added"). The Save's outcome is said at the
top; an action's, or its refusal with what was typed, inside its section, where
the redirect's anchor lands. Removing an input folder has a confirmation page
(`GET /settings/input-remove?index=<i>`), and the comment lines right above a
removed list item, at its indentation, go with it. A command the page
suggests in a refusal (`flib reprocess --rename-category ...`) is quoted with
`shlex.quote` and carries `-c <file>` when this is not the default
configuration file; text from the file or the user is never turned into
`<code>`. When the installed agents belong to another configuration file, the
page says so: a changed schedule changes nothing in launchd, and the whole Save
is refused, unless "Use this file for the schedule" is ticked, and a change of input folders never
refreshes them. A refused install reports what launchd has loaded, or that
the agent is written but not loaded.

What the page takes is fixed: the provider and model from
`settings.provider_choices` (the current pair, Anthropic, Claude Code, Ollama
only when the file names no address or one on this Mac, an OpenAI-compatible
server only when the file already names it; an index into that list, never an
address); input folders from `settings.candidates` (Downloads, and the
Desktop with `flib init`'s rules), each checked again on the server at the
moment of the change by `folder_problem` (an existing folder of the user's,
under the home folder, not a link, not hidden, not `~/Library`, `/` or the
home folder itself, not the library or inside it, not already an input) and
then by the parser (overlaps); layouts, kinds, modes and the language from
their lists (anything else is 400); amounts and days by pattern; category
names and hints by the parser's own rules (hints: one line, at most 300
characters). A category that holds files (in the index, or a non-empty
folder, or an input's fixed category) is not renamed or removed: the page
gives the `flib reprocess --rename-category` / `--remove-category` command,
the one path that moves them. Changing the language writes what it brought
(`output_root`, the folder names, the categories, `ocr.languages`) into the
file first, so the library never moves. The schedule is installed by
`scheduler.install_for`, the function `flib schedule` uses (with the fake
launchctl in tests), after the mode and time are written; launchd's refusal
is reported with what is installed now; a change of input folders refreshes
an installed watch agent of this file. Secrets never reach a page: an API
key is only "set (in the Keychain)" or "not set" (`settings.key_state` asks
`keychain.exists`, which never reads the secret), and web addresses show their host only (`settings.host_of`); YAML
errors give a line and column, never the file's text. `POST /settings/open`
runs `open -t -- <the server's own path>`, never one from the form.

**Session.** The server binds a free port on `127.0.0.1`, holds the same
port on `[::1]` (IPv6 only; a port another program holds there is never
used: the next free one is tried), picks a random host name for itself,
`flib-<32 hex>.localhost` (128 bits, #125), and makes a random launch token
(256 bits). Every address it builds (the handoff form's action, the
`--no-browser` link, the page a second `flib ui --open` reaches) uses that
name; the `Host` check accepts it and nothing else. Why
the name: browsers keep cookies per host, never per port, so under the bare
`127.0.0.1` every other server on loopback that got the browser to load one
of its pages received the session cookie (see the threat model). Under a
name nobody else knows, the host-only cookie goes to that name only.
`[::1]` is held because Chrome and macOS's resolver (Safari's) give `::1`
first for a `.localhost` name: whoever held `[::1]:<port>` would get the
browser's requests, cookie and all. Before it starts, `flib ui` asks this
Mac's resolver for a throwaway `.localhost` name (`names_resolve`, never the
session's own); if the answer is not loopback and only loopback (a macOS
before 26), the server is at `127.0.0.1` as before and `flib ui` says on
stderr what that leaves open. The token never goes on a command line, where any account on the
Mac could read it with `ps`. `flib ui` writes a *handoff file*, an HTML page
readable only by the user (mode 0600, created with `O_EXCL | O_NOFOLLOW`, in
a 0700 folder with a random name in the account's own temporary folder,
`confstr("CS_DARWIN_USER_TEMP_DIR")`, which is on the boot volume and neither
backed up nor indexed; never next to the database, which may sit on a volume
where file modes mean nothing), and asks macOS to open that file (`/usr/bin/open`, a module constant
swapped for a fake in every test). The page posts the token to `/launch` in a
form body, so it is never in a URL, a history entry or a `Referer`, then
clears the field and removes the form; a page restored from the back/forward
cache shows "you can close this tab". Going back to it, a double submit or a
retried post therefore never sends the used token again, which would look
like theft. The folder's name starts with the owner's process id. Folders
a `flib ui` that crashed left behind are swept at start, but only those that
are provably stale (the owner is gone, or older than 10 minutes): the lock
is per database, and another `flib ui`, for another configuration, shares
the account's temporary folder. The first
use of the token (compared with `hmac.compare_digest`) burns it, deletes the
handoff file, prints "session started" in the terminal, and sets an
`HttpOnly`, `SameSite=Strict`, host-only cookie named `flib_ui` (at
`127.0.0.1`, without a name, `flib_ui_<port>`, so two servers keep theirs
apart), with a `Max-Age` of the idle time plus a minute that every request
of the session renews: a session's cookie is gone a minute after its
server, and earlier sessions' cookies do not pile up (they were for names
never used again anyway). The page holds a
per-session CSRF token. The reply is a small page whose script moves on to the
interface: a redirect would continue a chain that started on disk, which the
browser treats as cross-site, so the `Strict` cookie would not go with it.
The handoff file is also deleted when the server ends. With `--no-browser`
the user asked for a link: `http://<name>:<port>/launch?token=...` is
printed, with a line saying the address is private until the session ends
(the token works once, but the name before the port lasts the session and
stays in the scrollback); otherwise the terminal shows the port only. Opening it does the same exchange as a GET, ending in a 303 to
the page. A request with `Sec-Purpose` or `Purpose: prefetch`/`prerender` (a
browser preloading a typed address) never takes part in the exchange: it is
refused without using the token. The token is read from the body of a POST
only; a query on `POST /launch` is refused.

A second use of the token by the browser that holds the session just goes to
the page. From a client *without* the session it means someone else has the
token (or used it first): the session is dropped, the server ends, `flib ui`
warns on stderr and exits with 1. A missing or wrong cookie gets the
"session ended" page, or, while the session goes on in another browser or
window, a page that says so (and how to move it), or, before the launch link
was opened, a page that says the session has not started yet and which page or
link to use (#127); none holds anything of the token or the session. End
session also expires the cookie (`Max-Age=0`), drops the session and asks the
server to stop before it replies (so its reason stays "ended" whatever comes
next, #134); after it the server keeps serving its static files for 1.5 s, so
the page it just sent gets its stylesheet. After a theft it keeps answering for
60 s (`STOLEN_LINGER`; a signal ends it at once), and every page a browser asks
for (`Accept: text/html`; any refusal, a 404 included) is "this session was
ended because its link was opened twice": the rightful tab is told why on its
next click instead of finding the server gone, whichever of the two came first;
scripts get their plain status. The thief gets that page and nothing else: the
session is gone, the token is spent, no cookie is set, and the token coming
back again changes nothing. That page says to run `flib ui` again, and that is
true at once: on the theft the server removes its records (`flib-ui.json` and
the private name record) and lets go of `flib-ui.lock` (`ui_lock` yields a
`release`, used once; the end of the block then leaves the file to the next
holder). A new `flib ui` starts a fresh session on a port and name of its own
(port 0 never gives the old one's, which still listens on both addresses), and
the menu bar's entries reach the new one. On its way out the old one removes
only records with its own pid, port and name. Two servers then run for up to a
minute, but the old one has no session: it acts on nothing and serves only that
page. A browser opening a page
(`Accept: text/html`) gets a refusal (400, 403, 404) as a page with the menu
and one sentence on what to do (a form from an earlier session: reload, or
run `flib ui` again); scripts and other clients get the plain status, and a
wrong `Host` or origin always does. The server ends
after `ui.idle_minutes` (default 10) without a request from the session (other
requests do not count), on End session (a POST), or on SIGINT/SIGTERM. One
`flib ui` runs at a time (an `flock` on `flib-ui.lock` next to the database,
apart from the instance lock, so it never keeps a run from starting); a
second one says so and exits with 0, since only the first knows its port and
token. With `--open PAGE` (the menu bar's entries) the second one opens that
page in the first. The first records its pid and port in `flib-ui.json`
next to the database (0600, never written through a link), and its name
apart, in a private record in the account's own 0700 temporary folder,
`ui-name-<sha256 of the database's path>.json` (0600; removed when it ends,
and swept at start when its pid is gone). Never the name next to the
database: it may sit on a volume that ignores ownership (FAT, exFAT,
`noowners`), where a 0600 file reads as every account's. The second one
believes the pid and port only when that pid holds the interface's lock,
and takes a host only from the private record, only when it is a regular
file of this account that no one else may read or write, with that same pid
and port, and a session name or `127.0.0.1`. A host next to the database is
never taken: another account that took the lock on such a volume could
otherwise steer the browser to a `flib-….localhost` server of its own.
Without a private record that matches, nothing is opened and the second one
says that the address could not be confirmed as this account's. The name
is what keeps other servers from the cookie, so it never goes on `open`'s
command line, which every account can read with `ps`: the second one writes
an *opener file* (0600, new, in a 0700 folder named after the first
server's pid, removed when that server ends, or by the next `flib ui` once
it is gone) whose `<meta http-equiv="refresh">` sends the browser to
`GET /open?page=PAGE`. That navigation comes from a page on disk, so it is
cross-site and the `Strict` cookie does not go with it; `/open` needs no
session, holds nothing (a fixed choice from `PAGE_PATHS`, no other field)
and serves a page whose script moves on to the page from the server's own
origin, which then carries the cookie (the launch exchange's "opening" page
works the same way). `/open` takes a GET with no `Origin` and any
`Sec-Fetch-Site` but `same-site`, and exists only under a name: at
`127.0.0.1` the address holds no secret and is opened directly. In effect
`/open` makes the fixed, read-only pages behave as if the cookie were
`SameSite=Lax`: anyone who knows the name can land the user's browser on
Status, Review, Search, Activity or Settings from another site. They
see nothing of it (another origin), nothing changes on a GET, and every
action is still a POST with the exact origin, the cookie and the CSRF token. Actions that change files or the index, when they come, take the
instance lock for that action only.

**Routes.** Every POST but `/launch` is in `server.POST_ROUTES` and is reached
only through one function that checks the exact origin, the session cookie
and the CSRF token first; a test sends every route in the table a request
without each of the three. `POST /launch` is the one exception: the handoff
file is a page on disk, whose origin is `null`, so it may come with `Origin:
null` (or none, or the server's own) and any `Sec-Fetch-Site` but
`same-site`; the launch token in the body is what is checked.

**Ending.** One thread accepts connections (a `selectors` loop, not
`serve_forever`) and reads each request there, without blocking: the line,
the headers and a body of the length they declare. Only a request that has
fully arrived (or whose client stopped sending) goes to a request thread, so
a connection that sends nothing, or a byte at a time, never holds one. A
request not complete within 5 seconds gets 408 (one that sent nothing is just
closed), a line or headers too long get 414 or 431 from that thread, and
past 128 waiting connections the oldest is dropped. The same thread checks
the idle timer.
`stop` takes no lock: it puts the reason on a `queue.SimpleQueue`
and a byte on a socket pair that wakes the loop, so it is safe from a signal
handler, even one that interrupts another (a handler that took a lock held on
the main thread would wait forever). On stop the loop closes the listening
socket, gives requests in progress a second, shuts down the sockets of any
still running, and joins every request thread before `flib ui` returns. Each
connection carries one request (HTTP/1.0, closed after the reply), so idle
keep-alive connections cannot hold the threads.

**Threat model.** What is protected: the index (names, descriptions,
amounts), the files, which Review and Undo move, and the configuration file,
launchd agents and API keys, which Settings changes or names. Who might attack: a web page
open in any browser on the Mac (cross-site requests, DNS rebinding,
clickjacking), another machine on the network, other accounts on the same
Mac (they can list processes and connect to 127.0.0.1), other programs that
listen on loopback or set cookies for it, and anything that reads logs, shell
history or the address bar. Out of scope: a process running as the same user,
which can do anything the user can (read the database, the handoff file, the
browser's cookies). How each is handled:

| Threat | Defence | Tested by |
| --- | --- | --- |
| Reached from the network | binds `127.0.0.1` only; `check_bind` refuses `0.0.0.0`, `::` and any non-loopback address, before and after binding | `test_never_binds_anything_but_loopback`, `test_a_wildcard_host_is_refused_before_binding`, `test_the_bound_address_is_checked_again` |
| Another account on the Mac takes the token | the token is never in a process's arguments: the handoff file (0600, in a 0700 random folder in the account's own temporary folder) carries it, is cleared from the page once posted, and is deleted once used or when the server ends; a prefetch never uses it; a used token that comes back without the session ends everything with a warning; "session started" in the terminal shows when the session began; `--no-browser` prints the link only to whoever asked for it | `test_the_handoff_file_is_for_the_user_only`, `test_the_handoff_file_starts_the_session_and_is_deleted`, `test_a_used_token_from_a_client_without_the_session_ends_everything`, `test_after_a_theft_every_page_says_why_and_nothing_is_left_to_take`, `test_a_stolen_link_ends_flib_ui_with_a_warning`, `tests/integration/test_ui_browser.py::test_before_the_link_and_after_a_theft_in_a_real_browser`, `test_flib_ui_opens_a_handoff_file_and_ends_with_the_session`, `test_the_handoff_page_posts_the_token_once_and_keeps_nothing`, `test_handoff_folders_go_in_the_user_temp_folder`, `test_the_handoff_file_is_always_new_and_never_a_link`, `test_stale_handoff_folders_are_swept_at_start`, `test_a_prefetch_of_the_link_does_not_use_it` |
| DNS rebinding, another program on `[::1]` | `Host` must be exactly `<name>:<port>`, one header, else 421 (`127.0.0.1`, `localhost`, the name on another port, in capitals or with a trailing dot, another `.localhost` name: all refused); the server holds `[::1]:<port>` itself (IPv6 only), and a port another program holds there is never used | `test_a_foreign_host_header_is_misdirected`, `test_two_host_headers_are_misdirected`, `test_only_the_sessions_name_is_ever_named`, `test_the_server_listens_on_loopback_only`, `test_a_request_to_the_v6_address_is_served`, `test_a_port_another_program_holds_on_v6_is_never_used`, `test_a_port_held_on_v6_is_an_error_when_asked_for` |
| Another server on loopback getting the session cookie (#125) | browsers keep cookies per host, not per port: the session is served under its own random name, `flib-<32 hex>.localhost`, and its cookie is host-only (no `Domain`), so the browser sends it to that name and nothing else; a server on another port cannot name it, and `Referrer-Policy: same-origin` keeps it out of every request to another origin (another port is one); the name is never on a command line (the second `--open` goes through a 0600 opener file) nor in the terminal; `HttpOnly`, `SameSite=Strict`, a `Max-Age` a minute past the idle timer, renewed per request and expired by End session; where `.localhost` does not resolve to loopback, `127.0.0.1` with a warning | `tests/integration/test_ui_browser.py::test_another_server_on_loopback_gets_nothing_that_uses_the_session` (a throwaway server on another port, reached by a link in the interface, a typed address, a redirect, images, `fetch` with credentials and a form post to `127.0.0.1`, `localhost`, `[::1]` and another `.localhost` name: no cookie, no referrer, no CSRF token; a client given all it saw can neither read a page nor post; fails on the earlier `127.0.0.1` design), `test_only_the_sessions_own_name_gets_the_cookie`, `test_the_launch_token_becomes_a_session_cookie`, `test_each_request_of_the_session_renews_its_cookie`, `test_a_localhost_name_counts_only_when_it_resolves_to_loopback_only`, `test_without_names_flib_ui_serves_at_127_0_0_1_and_says_what_that_leaves`, `test_open_under_a_name_goes_through_an_opener_file` |
| A page from disk reaching the session through `/open` | `GET /open?page=PAGE` holds nothing and needs no session: a fixed page from `PAGE_PATHS`, no other field, no `Origin`, not `same-site`, GET only, only under a name; what it serves moves on from the server's own origin to a page that then needs the cookie. For those read-only pages it behaves like `SameSite=Lax`: whoever knows the name can land the user on one from another site, never read it or act | `test_open_moves_on_to_the_page_from_this_origin`, `test_open_takes_a_page_and_nothing_else`, `test_open_is_a_get_only`, `test_without_a_name_there_is_no_open`, `tests/integration/test_ui_browser.py::test_a_second_open_reaches_the_running_session` |
| Cross-site requests | an `Origin` other than the server's is 403 on any request (exact match, not a prefix); `Upgrade` is 400; `Sec-Fetch-Site` other than same-origin (or `none` on a GET) is 403; every POST route needs the exact `Origin` (or `Sec-Fetch-Site: same-origin`), the session cookie (`SameSite=Strict`) and the CSRF token, form field (in a form body only) or `X-Flib-CSRF` header; no `Access-Control-*` header is ever sent | `test_any_request_from_another_origin_is_forbidden`, `test_an_upgrade_request_is_refused`, `test_a_cross_site_request_is_forbidden`, `test_a_post_from_another_origin_is_forbidden`, `test_every_post_route_needs_the_cookie_the_origin_and_the_csrf_token`, `test_the_csrf_token_is_in_a_form_field_or_a_header`, `test_no_reply_ever_allows_another_origin`, `test_the_launch_post_takes_the_null_origin_and_nothing_wider` |
| A cookie planted for the session's host | under a name nobody else can set one; at `127.0.0.1` (no name) browsers share cookies across ports, so any cookie of the name that holds the session counts and a planted one cannot lock the user out; each is compared in constant time | `test_a_planted_cookie_of_the_same_name_does_not_lock_the_user_out`, `test_the_session_id_is_compared_in_constant_time` |
| Guessing or replaying the link | 256-bit token, constant-time compare, single use; a wrong guess does not burn it; `Referrer-Policy: same-origin` everywhere (a referrer goes to this server only, never to another site; the handoff page itself is `no-referrer`); never logged | `test_the_launch_token_works_once`, `test_a_wrong_or_missing_token_gets_the_not_started_page`, `test_a_wrong_launch_post_gets_the_not_started_page`, `test_the_token_is_compared_in_constant_time`, `test_nothing_is_logged` |
| Script injection | `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; require-trusted-types-for 'script'`; no inline script, style or handler; scripts put text in with `textContent` only; server-built pages escape every value from the index (names, descriptions, issuers, tags, search words) through `markup.el`; `nosniff` | `test_every_page_references_only_packaged_files_and_has_no_inline_code`, `test_the_policy_allows_no_inline_code`, `test_the_policy_requires_trusted_types`, `test_each_page_is_escaped_and_has_no_inline_code`, `test_search_finds_by_words_and_escapes_everything`, `test_el_escapes_text_and_attributes`, `test_the_layout_fills_its_slots_in_one_pass` |
| Names and words in the history | search words and filters go in a POST body; the address holds only fixed choices, any other name is 400; Open and Show in Finder post an index id | `test_a_search_in_the_address_is_never_run`, `test_activity_windows`, `test_names_the_page_does_not_offer_are_refused` |
| Opening what the page names | the id is looked up in the index; the path is checked again (status; no `..`; real path inside the library or an input with no link below it; exists) and passed to `open` after `--`; a path in the form is ignored; Open takes documents only (allow-listed extension, regular file, no execute bit, not an alias), everything else gets Show in Finder only; names lose format characters; failures get a general message; a refusal sends a browser back (303) to the page the button was on, an address built from fixed choices checked before anything is opened (never an open redirect), with what was refused kept for that session only | `test_open_and_reveal_ask_macos_by_id`, `test_open_never_takes_a_path`, `test_open_refuses_a_sensitive_file`, `test_open_rechecks_the_path_from_the_index`, `test_a_dotdot_in_the_index_never_leaves_the_library`, `test_a_symlinked_folder_never_leaves_the_library`, `test_open_refuses_what_could_run_and_offers_show_in_finder`, `test_open_refuses_folders_bundles_executables_and_aliases`, `test_format_characters_never_reach_the_page`, `test_when_macos_cannot_open_it_the_page_says_so_plainly`, `test_a_refused_open_goes_back_to_the_page_it_came_from`, `test_where_a_refusal_goes_is_never_taken_from_the_form`, `test_a_refusal_is_kept_for_its_session_only`, `tests/integration/test_ui_browser.py::test_a_refused_open_in_a_real_browser` |
| Moving the wrong file, or the same one twice | actions take an index id and a pin of the state the page showed, checked again under the instance lock; a stale pin, a double submit, a second tab or a run in between is refused and nothing moves; post, redirect, get, so reload and Back never act again; categories only from the configuration, names through `fix`'s sanitiser; never overwritten; sensitive files neither listed nor acted on; a run holding the lock is said and nothing is done; only `fix`/`undo` move or change anything | `tests/unit/test_ui_review.py`: `test_a_stale_row_is_refused`, `test_a_double_submit_moves_once`, `test_two_tabs_one_wins`, `test_a_run_in_progress_holds_everything`, `test_a_taken_name_gets_the_next_number_and_nothing_is_overwritten`, `test_a_sensitive_file_cannot_be_acted_on`, `test_a_form_the_page_never_sends_is_refused`, `test_a_path_in_the_form_is_ignored`, `test_reload_back_and_forward_never_act_again`, `test_getting_every_page_changes_nothing`, `test_each_action_refuses_a_forged_post_and_moves_nothing`, `test_accept_all_is_refused_when_the_group_changed`, `test_a_stale_undo_is_refused`, `tests/integration/test_ui_browser.py::test_review_and_undo_in_a_real_browser` |
| A spreadsheet running the export | `Content-Disposition: attachment` with `nosniff`; cells that start like a formula get a leading apostrophe | `test_the_export_is_an_attachment_a_spreadsheet_cannot_run`, `test_cells_that_look_like_formulas_are_quoted` |
| Changing the configuration behind the user's back, or wrongly | every change is a POST in the route table (cookie, exact origin, CSRF) with a pin of the file's bytes, checked again under the instance lock: a file changed since the page (by hand, another tab, a run) is never overwritten; validated by `parse_config` before writing; written in place (`config_edit`: only the keys asked for, comments kept, the result checked by parsing it), atomically (temporary file in the same folder, rename), 0600, after a 0600 backup; a link is never replaced; a run holding the lock is said and nothing is done; post, redirect, get, so reload and Back never write again; Restore only after a confirmation page | `tests/unit/test_ui_settings.py`: `test_a_file_changed_since_the_page_is_never_overwritten`, `test_two_tabs_the_second_is_refused`, `test_a_run_in_progress_holds_every_change`, `test_reload_back_and_forward_never_change_again`, `test_getting_every_page_changes_nothing`, `test_a_forged_post_changes_nothing`, `test_a_bad_amount_is_said_and_nothing_is_written`, `test_a_bad_category_name_is_said_with_its_field`, `test_a_linked_file_is_never_replaced`, `test_aliases_are_refused_not_half_done`, `test_restore_the_previous_settings`; `tests/unit/test_config_edit.py`; `tests/integration/test_ui_browser.py::test_settings_in_a_real_browser` |
| A category named by the model, from Review (#155) | the name is read from the index, never the request (a `name` or `category` field is ignored); an allow-list of characters (letters a to z with or without accents, ASCII digits, single spaces, `- & ' + ( ) ,`), so no look-alike of another script and nothing invisible or blank; judged as the Settings page judges a typed name, stricter (nothing cleaned up into another name, nothing too like an existing category or any language's review and duplicates folders once case, accents, spaces and punctuation are folded, nothing over a link or file in the library), and accepted by `parse_config` before anything is written; not offered otherwise, with why; pins of the files and of the configuration file checked again under the instance lock; every move planned before the write; the configuration written first (backup, atomic, as a Save), the move second, and any failure after the write said with the category kept; one at a time with Saves, an exact double submit answered with its first outcome | `tests/unit/test_ui_new_category.py`: `test_a_hostile_suggestion_is_never_offered_nor_written`, `test_the_punctuation_a_name_may_hold_is_written_as_text`, `test_names_in_the_languages_flib_speaks_pass`, `test_a_repeat_is_never_answered_across_routes`, `test_a_name_in_the_request_is_ignored`, `test_forged_forms_are_refused_and_write_nothing`, `test_a_configuration_changed_since_the_page_is_never_written`, `test_a_file_handled_since_the_page_is_refused`, `test_a_run_holding_the_lock_holds_everything`, `test_a_move_that_fails_after_the_write_is_said_and_the_category_stays`, `test_two_clicks_at_once_add_once`, `test_something_in_the_library_that_is_not_a_folder_is_never_used`; `tests/integration/test_ui_browser.py::test_add_the_suggested_category_in_a_real_browser` |
| A secret, a path or an address from the Settings page | API keys only as set / not set, never read into a page; addresses by host only; no field takes a path, an address or a command: folders, providers, layouts and modes are fixed choices checked again on the server (`folder_problem` refuses `/`, the home folder, `~/Library`, hidden folders, links, the library); a provider choice is an index into what the file allows (no new address, Ollama only on this Mac); `open -t` gets the server's own path; YAML errors never quote the file | `test_the_api_key_never_reaches_any_byte`, `test_addresses_show_their_host_only`, `test_a_provider_choice_the_page_never_offered_is_refused`, `test_ollama_is_offered_only_on_this_mac_and_a_server_only_as_the_file_has_it`, `test_a_folder_is_never_taken_from_the_form`, `test_what_may_be_an_input`, `test_a_desktop_that_is_a_link_is_refused`, `test_open_in_a_text_editor_opens_the_servers_own_path`, `test_a_yaml_error_names_the_place_and_never_quotes_the_file` |
| Renaming or removing a category that holds files | refused, with the `flib reprocess --rename-category` / `--remove-category` command (the one path that moves its files); the language change writes its defaults into the file first, so the library never moves | `test_a_category_that_holds_files_is_renamed_only_by_reprocess`, `test_a_category_whose_folder_has_files_is_not_renamed`, `test_a_category_an_input_files_into_is_kept`, `test_the_language_never_moves_the_library` |
| Clickjacking, cross-origin windows | `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy` and `-Resource-Policy: same-origin` | `test_every_reply_carries_the_security_headers` (all seven headers on every kind of reply, the 503 and malformed requests included), `test_the_turned_away_reply_carries_the_security_headers` |
| A file in Downloads rendered by the browser through a thumbnail (#155) | `GET /review/thumbnail` takes an index id and a token keyed with the session's secret over the state the page showed, never a path; cookie required, `Sec-Fetch-Dest` must be `image` and `Sec-Fetch-Site` `same-origin` when sent, anything else 404; only files in review, inside the library, regular, of an allowed extension whose first bytes agree, never sensitive (status, names, `never_send`); the bytes served are a PNG the server wrote from Quick Look's pixels (`clean_png`, again on every read from the cache), `image/png`, `nosniff`, `no-store`, `Cross-Origin-Resource-Policy: same-origin`, so an SVG, HTML page or polyglot is never served as itself; Quick Look runs on a private copy whose hash matches the index, with a fixed argument list, a minimal environment and a timeout, one at a time; images whose headers say too many pixels, or no size, are refused (HEIC and PDF are not read: the timeout bounds them); a slow file is given up after 3 timeouts and one slow file never costs others theirs; requests never wait for a place to wait | `tests/unit/test_ui_thumbnails.py`: `test_only_the_sessions_own_page_gets_a_picture`, `test_an_address_the_page_never_made_is_404`, `test_a_file_that_left_review_or_changed_gets_no_picture`, `test_an_svg_or_html_named_png_is_never_drawn_nor_served`, `test_a_type_outside_the_allow_list_is_404_even_with_a_good_token`, `test_an_oversized_file_is_never_read`, `test_a_sensitive_file_is_refused_even_in_review`, `test_whatever_quick_look_gets_wrong_ends_in_the_icon_and_is_remembered`, `test_a_slow_file_is_tried_again_and_given_up_after_three_timeouts`, `test_only_a_file_that_ran_clean_is_held_to_its_timeout`, `test_two_indexes_keep_their_pictures_apart`, `test_an_image_whose_header_says_too_many_pixels_is_never_drawn`, `test_requests_never_wait_for_a_place_to_wait`, `test_a_kept_picture_is_checked_again_when_read`, `test_leftovers_of_a_crash_and_old_entries_go_on_first_use`, `test_the_picture_is_a_new_small_png_never_the_file`, `test_clean_png_refuses_anything_but_a_small_plain_png`; `tests/integration/test_thumbnails_real.py` (real `qlmanage`, opt-in: `FLIB_TEST_QUICKLOOK=1`) |
| Reading files through the server | static files from an in-memory map of packaged resources, looked up by exact path: no traversal, no directory listing; no file contents are ever served (a thumbnail is a picture the server drew and wrote, above); Status serves counts only (suggested categories the model wrote are masked when not configured); sensitive files are never listed with details, only counted | `test_nothing_outside_the_packaged_files_is_served`, `test_status_holds_counts_and_never_a_file_name`, `test_sensitive_files_never_appear_in_search`, `test_activity_shows_each_run_and_what_it_moved` |
| Exhausting it | request line ≤ 4 KiB, headers ≤ 16 KiB (and at most 100), POST body ≤ 96 KiB, or ≤ 768 KiB for a Settings save (its one form posts every setting: as many categories as 1000 fields hold, with hints of 300 characters percent-encoded), with one `Content-Length` of 1 to 6 ASCII digits, no `Transfer-Encoding`; requests read in the accepting thread, so idle or trickling connections hold no request thread, never more than 96 KiB of any body there, and all those still arriving hold at most 4 MiB (the largest dropped first, so a client that keeps sending loses its own request, never the user's); a save over 96 KiB goes to its thread once its headers are in and its body is read only after the request checks (host, origin, fetch metadata) pass and with the session's cookie, within the same 5 s, so nobody without the session gets the larger allowance and a slow body still holds no thread past the deadline; too large a body is refused before it is read, with a page that says nothing changed and what to do; 5 s for the whole request (then 408), at most 128 waiting connections (the oldest dropped), one request per connection, at most 8 requests at once (one more gets 503), 10 s per write | `test_clients_that_never_finish_their_request_hold_no_thread`, `test_past_the_pending_cap_the_oldest_connection_is_dropped`, `test_a_head_too_long_is_refused_without_a_thread`, `test_a_body_that_never_arrives_gets_a_timeout`, `test_a_body_shorter_than_its_length_gets_a_reply`, `test_long_request_lines_and_headers_are_refused`, `test_a_large_body_is_refused_before_it_is_read`, `test_past_the_buffer_cap_the_largest_request_still_arriving_goes`, `test_a_large_save_without_the_session_is_refused_before_its_body_is_read`, `test_a_large_save_with_the_session_still_has_the_deadline`, `tests/unit/test_ui_settings.py::test_a_save_with_100_categories_and_japanese_hints_is_saved`, `test_only_a_settings_save_may_send_more_than_max_body`, `tests/unit/test_ui_settings.py::test_a_body_over_the_limit_gets_a_page_that_says_what_to_do`, `test_the_whole_form_fits_the_servers_limits`, `test_a_post_needs_a_plain_length`, `test_a_slow_client_is_dropped`, `test_a_client_that_trickles_its_request_is_cut_off_at_the_deadline`, `test_a_keep_alive_connection_gets_one_reply_and_is_closed`, `test_requests_beyond_the_thread_cap_are_turned_away` |
| Outliving its use | ends on idle (only the session resets the timer), End session or a signal; `stop` is signal-safe; every end closes the sockets, deletes the handoff file and joins all threads | `test_the_server_ends_after_the_idle_minutes`, `test_only_the_session_keeps_the_server_alive`, `test_a_signal_handler_never_waits_on_a_lock`, `test_close_cuts_off_a_request_in_progress`, `test_the_server_ends_if_its_loop_fails` |
| Referrer policy and origin checks | not `no-referrer`: under it a browser sends `Origin: null` on a same-origin form post, which the origin check refuses, so every form failed in a real browser; `same-origin` sends the real origin; `Origin: null` is still accepted on `POST /launch` only | `test_the_referrer_policy_lets_a_browser_send_its_origin_on_a_post`, `tests/integration/test_ui_browser.py` (headless Chrome, opt-in: `FLIB_TEST_BROWSER=1`) |
| Leaking through errors | GET and POST only (405, unknown methods 501); every error body is its status phrase, or for a browser's page a short page with the menu, with a status line even for a request line that makes no sense; a bug gets a plain 500 and no traceback; `Server: flib`; `Cache-Control: no-store` (thumbnails too) | `test_only_get_and_post_are_allowed`, `test_error_pages_reveal_nothing`, `test_a_bug_gets_a_plain_500_and_no_traceback` |

**Page scripts.** The pages are built on the server and work without script. A
script is an enhancement a page may have when a server-built page cannot give the
feedback itself (Status's counts; the Settings page's unsaved changes, #117), and
every one follows the same rules, which the next one copies:

- **Progressive enhancement.** With scripting off or blocked, the page works the same:
  nothing is hidden or disabled in the HTML for a script to reveal; the script only
  adds state (classes, attributes, text, plain elements).
- **A packaged file** under `ui/static/`, served by the static route, loaded with
  `defer` by the one page it is for (`markup.SCRIPTS` lists what a server-built page
  may load). No inline script or event handler, no `eval` or code built at run time,
  no third-party code. The CSP does not loosen for it: `script-src 'self'`,
  `require-trusted-types-for 'script'`.
- **No HTML sink** (`innerHTML`, `insertAdjacentHTML`, `document.write`...): text by
  `textContent`, elements by `createElement`. No value from a form or the index ever
  becomes markup.
- **No network and no storage**: no `fetch`, XHR, beacon, WebSocket or EventSource
  (Status's one read of `/api/v1/status` is the exception, and the API holds counts
  only); nothing in `localStorage`, `sessionStorage`, IndexedDB or cookies.
- **Words from the catalogue**, delivered in the page (data attributes, elements
  already there), in the page's language: a script holds no user-facing sentence.
- **Never acts for the user**: no submit of its own, no change to a field's value
  except through the user's own controls (Settings' Discard is the form's reset),
  never the CSRF token or the pin.
- **Only its own page's elements**: a script may set classes and attributes, text, and
  the scroll position of a list it decorates (Settings' chip strip follows the section
  in view), and observe what is in view (`IntersectionObserver`); it never moves the
  page, never reads more than the page it is on.
- **Accessible**: a state it shows is announced (a polite live region), marks have
  words for a screen reader, everything stays keyboard-operable.

Tested by `test_the_scripts_are_known_and_the_policy_is_unchanged`,
`test_the_script_holds_no_words_and_no_sink`, `test_the_page_works_with_no_script`,
and in a real browser `test_unsaved_changes_in_a_real_browser` (no CSP violation, no
console error, and the page saving two sections with scripting disabled).

Known limits: the cookie is not `Secure` nor `__Host-`: there is no TLS on
loopback, and neither would keep it from another port (`Secure` is about
the scheme, not the port). The session's name is a secret for as long as the
session lasts: the browser sends the cookie to that name on *any* port
(`test_only_the_sessions_own_name_gets_the_cookie` shows it), so someone who
reads it (the address bar on a shared screen, the browser's history) and
also runs a server on loopback and gets the browser to visit that name on
its port could take the session until it ends. Nothing a browser sends on a
plain navigation is kept apart by port, so no second measure closes that;
checking which account owns the connecting socket would, and is left for
later. The name is never on a command line, next to the database or in a
referrer to another origin, and the terminal shows it only in the
`--no-browser` link, which says it is private until the session ends; it
stays in that scrollback. Knowing the name also lets another site land the
browser on the read-only pages through `/open` (as `SameSite=Lax` would),
never act. On a Mac whose resolver does not give loopback
for `.localhost` (macOS before 26), the interface is at `127.0.0.1` and
the cookie goes to every server on 127.0.0.1, as before #125; `flib ui`
warns. A browser that sends `.localhost` names to a proxy or a DNS server
(set up to) would not reach the interface at all; macOS, Safari, Chrome and
Firefox resolve them to the Mac itself. With `--no-browser` the first page after the link
gets the link as its `Referer`, from and to this server only.
A thumbnail is parsed by macOS's own image and PDF code (Quick Look, as Finder
does for Downloads, and as flib's OCR already does on every run): a file
crafted against that code is out of flib's hands; the copy, the content check,
the size cap, the timeout, one drawing at a time and `clean_png` bound what it
can do to the server and the browser, not to Quick Look itself. Quick Look
may keep thumbnails of its own (its cache folder is root-owned, so this could
not be checked); `qlmanage` is only ever given flib's private copy. A file
that keeps Quick Look busy without saying so in its header (a PDF, a HEIC: their
size is not read before Quick Look) costs up to 8 s and a 10 s rest per try,
three counted tries a day. A
file swapped for a link
between the check and the copy is caught on its last part (`O_NOFOLLOW`); a
folder above it swapped for a link would take a process of the user's own.
Many local connections that reconnect as soon as they are dropped can still
crowd out the session's: with 200 of them, about 1 request in 10 from the
session is dropped (with 16 or 100, none). A client that asks for a large
reply and never reads it holds a request thread for up to 10 s per write.
A search by meaning holds its request thread while it waits for the
embeddings server. In the interface the client's timeout is 5 s
(`views.EMBED_TIMEOUT`, less when `search.semantic.timeout_seconds` is
lower), and that is per socket operation (connect, each read), not for the
whole call, so a server that trickles its reply can hold the thread longer; a
few such searches at once can take the 8 request threads. The client is made
only when a query is actually embedded, and a failure to make it falls back
to the search by words, with its notice.
With `--no-browser` the printed link stays in the terminal and, once opened,
in the browser's history; it is useless once used. Anything running as the
user can read the handoff file in the moment before the browser uses it, as
it can read everything else of the user's.

## The menu bar item (`flib menu`)

[ADR 0004](decisions/0004-menu-bar-item.md) chose the mechanism: an
AppleScriptObjC stay-open applet, compiled on the user's Mac by `osacompile`,
signed ad hoc, with no compiler and nothing downloaded. Three parts:

- **`menubar.py`** builds and installs it. The source is
  `assets/menubar.applescript` with placeholders that `script` fills in at
  build time: the state folder, flib's own interpreter and the configuration
  path, as AppleScript literals (`literal`: printable ASCII with `\` and `"`
  escaped, every other character as `character id N`), the parser's limits
  and patterns, and the action table: one menu handler per entry of
  `ACTIONS`, which passes only its key to `launchAction`, and
  `actionArguments`, which maps each exact key to its fixed words.
  `osacompile -s`, `Info.plist` (bundle
  `io.github.luizpereiradev.file-librarian.menu`, `LSUIElement`,
  `NSAppleScriptEnabled` off, no document or URL type), the five pose SVGs,
  a stamp, `codesign --sign -` and `--verify`, built in a temporary folder and
  moved in whole, then `lsregister -f`: the notifier's machinery
  (`notifier.run_tool`). It lives in `<env>/bin/file-librarian-menu.app` and
  is started by the LaunchAgent `<label>.menu` (`RunAtLoad`, `Aqua`,
  `Interactive`, output to `/dev/null`; no `KeepAlive`, like flib's other
  agents, so nothing respawns if the app is gone), written through
  `scheduler.install_agent`. `install` builds the new app aside and swaps
  it in whole, writes the first state, loads the agent and only then records
  `target.json`; if launchd refuses, the app, agent and record that were
  there are put back (or, on a first install, nothing is left loaded). `refresh` rebuilds when the stamp (version, script, icons) no
  longer matches, writes the state as this flib writes it, and loads the agent
  again, so the new build runs and first reads a current state.
- **`menubar_state.py`** writes `state.json` in
  `~/Library/Application Support/file-librarian/menu/` (a folder of the
  user's own, 0700, never through a link; the file 0600, written to a
  temporary file and renamed): `version`, `pose`, `count`, `line`, `next`,
  `review`, `running`, as compact ASCII JSON (`menubar.FORM`; `due`, which an
  earlier flib wrote, is still accepted and ignored on both sides, so an applet
  built before the update and the state written after it, or the other way
  round, still read each other),
  computed from `status.collect(probe=False)` (read-only; the schedule from
  its plists, no `launchctl`), the lock's holder (`lock.holder`, which reads
  the pid without taking the lock) and the last run's problem, if any
  (`problem.json`). `changed` is called when the instance lock is released
  (every write to the library, from any front end), when a run starts, when
  the schedule changes and by `note_problem`. It costs one `stat` when the
  item is not installed; otherwise it needs `target.json` naming this
  database, runs no subprocess, writes only when the content differs, never
  raises (a Ctrl-C during it never replaces the caller's exception), and
  then posts the distributed notification `<bundle>.changed` through
  CoreFoundation (`ctypes`): it reaches only a running applet and cannot
  start one. Measured with the test fakes: 58 ms per lock release before,
  0.6 ms after (0.7 ms when it writes).
- **The applet** reads the state on that notification (at most once a
  second: a sooner one is put off, not dropped), on a 30 s idle timer
  (only when the file's date or size changed) and when its menu opens,
  checks it, shows it, and writes `seen.json` (what it shows and its pid) for
  `flib doctor`. A click runs `NSTask` with the fixed interpreter, `-I -m
  file_librarian`, the action's words and `--config <fixed path>`, in `/`,
  with a fixed environment (`PATH`, and `HOME`, `TMPDIR`, `USER`, `LOGNAME`,
  `LANG` from its own), with `/dev/null` for input and output, and never
  waits.
- **What reads the folder** (`flib status`, the interface, `flib doctor`)
  reads at most 8 KiB of each file, never through a link, and never raises:
  `menubar.summary` asks launchd once and regenerates nothing (`full=True`,
  for `flib doctor` and `flib menu --status`, also checks the app is
  current).

**Threat model.** What is protected: what the applet runs, and the names of
the user's files. Who might attack: whoever can write the state file (in
practice only the user's own processes: the folder is 0700), a program that
sends the applet Apple events, anyone who can see the screen or a screen
share, and a malformed or future state file. Out of scope, as for the
interface: a process running as the user, which can rebuild the applet
itself.

| Threat | Defence | Tested by |
| --- | --- | --- |
| A hostile state file runs something, or chooses what runs | the state is data: only text and counts are read from it, and nothing it holds reaches `launchAction`; the program and every argument are fixed in the source at build time (`ACTIONS`: fixed words, checked by a pattern before the source is written); no shell, no `do shell script`, no `PATH` lookup; `-I` keeps the working folder and `PYTHON*` variables off Python's path, the working folder is `/`, and the environment is fixed (no `DYLD_*`) | `test_the_actions_are_the_only_things_a_click_runs`, `test_an_action_with_other_words_is_refused`, `test_the_actions_open_pages_flib_ui_knows` |
| Another program calls the applet's handlers (Apple events) | no handler takes words that reach `NSTask`: `launchAction` takes a key, `actionArguments` matches it exactly (`isEqualToString:`, code unit by code unit) against the table and returns fixed words or nothing; `NSAppleScriptEnabled` off and no document or URL type; macOS asks the user before another app may send Apple events at all | `test_the_actions_are_the_only_things_a_click_runs`, `test_the_real_applet_runs_only_the_exact_keys_of_its_table` (opt-in), `test_build_makes_a_signed_stay_open_app` |
| A path that breaks out of its literal | every fixed path is written by `literal`: only printable ASCII inside quotes, `\` and `"` escaped, anything else as `character id N`; checked by evaluating the result back, fuzzed, and against the real compiler | `test_literal_evaluates_to_exactly_the_text`, `test_literal_fuzzed`, `test_the_script_fixes_the_paths_as_literals`, `test_the_real_applet_gets_the_fixed_paths_exactly` (opt-in: `FLIB_TEST_MENU=1`) |
| A malformed, oversized, ambiguous or future state file | a regular file of at most 4 KiB (a link is not followed), plain ASCII matching `FORM` as a whole (one flat object; values a printable string with only `\uXXXX` escapes, a whole number 0..9999, `true` or `false`), each key once, known keys only (exact), `version` 1, else the defaults; then the pose from the fixed set (exact), counts not booleans, texts at most 80 UTF-16 units with no control, format, bidi or line-break character, `running` a boolean. `menubar.sanitize` is the same contract in Python; anything either side would read differently (a key twice, a trailing comma, a lone surrogate, a long decimal, deep nesting, a full-width letter, a byte order mark) is outside `FORM` and gives the defaults on both. The opt-in test runs the compiled applet's parser on the same corpus | `test_sanitize_keeps_only_what_the_contract_allows`, `test_the_parser_constants_come_from_python`, `test_the_real_applet_parses_the_state_as_the_contract_says` (opt-in) |
| File names on the screen | the state holds counts and fixed sentences only; no name, folder or category is ever written; `seen.json` likewise | `test_a_run_shows_busy_then_what_waits`, `test_read_seen_checks_what_the_applet_wrote` |
| A secret in a log | the agent's output and the output of everything the applet starts (`flib ui` among them) go to `/dev/null`; `flib ui` puts its launch token in the handoff file, never in output | `test_the_agent_starts_at_login_and_stays_off_after_quit`, `test_the_actions_are_the_only_things_a_click_runs` |
| The interface's launch weakened | the applet runs `flib ui --open PAGE` like the terminal does: the token still goes through the handoff file; `--open` is a fixed choice and `run` refuses any other page; when an interface already runs, the second one opens the page from `PAGE_PATHS` through a 0600 opener file and `/open` (the session's name never on a command line), which works only in the browser that has the session's cookie; the pid and port come from `flib-ui.json` next to the database (0600, never written through a link) only when that pid holds the interface's lock, and the name only from the private record in the account's own 0700 temporary folder (this account's, 0600, same pid and port, a session name or `127.0.0.1`), never from next to the database, which may be on a volume that ignores ownership; without it nothing is opened and that is said | `test_open_goes_to_the_page_of_the_interface_already_running`, `test_open_under_a_name_goes_through_an_opener_file`, `test_a_host_that_is_no_sessions_name_is_not_believed`, `test_the_name_is_kept_out_of_the_database_folder`, `test_a_host_next_to_the_database_is_never_taken`, `test_a_private_record_that_does_not_match_is_not_believed`, `test_private_records_of_a_flib_ui_that_is_gone_are_swept`, `test_an_opener_is_never_written_through_a_link`, `test_a_page_not_in_the_table_never_reaches_an_address`, `test_flib_ui_open_is_a_fixed_choice`, `test_a_record_that_does_not_match_the_holder_is_not_believed`, `test_a_boolean_port_is_not_believed_even_from_the_holder`, `test_the_running_record_is_private_and_never_follows_a_link` |
| Counts of one library shown by an app acting on another | `target.json` is written only once the app and its agent are in place; a failed reinstall keeps the old record, a launchd refusal unloads the agent; every hook needs the agent installed and the database named in the record | `test_a_failed_install_leaves_no_target_and_no_writes`, `test_a_failed_reinstall_never_mixes_two_configurations`, `test_another_librarys_lock_is_ignored` |
| A link in flib's menu folder | nothing is written through a folder that is a link or not the user's; `remove` unlinks a link instead of deleting what it points to, does every step, and then names what is left, without a traceback | `test_a_linked_menu_folder_is_never_written_through`, `test_an_app_path_that_is_a_link_is_unlinked`, `test_a_partial_removal_says_what_is_left` |
| A hostile `seen.json` or `target.json` taking `flib status` down | at most 8 KiB read, never through a link, any parse failure (a nesting too deep included) gives "nothing reported"; `summary` never raises | `test_summary_never_raises_on_a_hostile_seen_file`, `test_summary_never_raises_at_all` |
| The state write slowing or breaking a run | done after the lock is released (outside any transaction) or right after it is taken; no subprocess; one `stat` when not installed; any error is logged at debug level and swallowed; a Ctrl-C during it never replaces the caller's exception | `test_a_broken_hook_never_breaks_flib`, `test_an_unexpected_error_is_swallowed`, `test_nothing_is_written_without_the_item`, `test_no_launchctl_and_no_subprocess_on_the_hot_path`, `test_a_ctrl_c_in_the_hook_never_replaces_the_callers_exception` |
| Two runs at once from Organize now | it checks the lock's holder first and says a run is going on; it kickstarts the daily agent (one process per agent) or runs under the instance lock like `flib run` | `test_organize_now_says_so_when_a_run_is_going_on`, `test_organize_now_starts_the_daily_agent_of_this_configuration` |
| Starting an app the user quit, or one left behind | the nudge is a distributed notification, which only a running applet receives; nothing in flib starts the app but `flib menu` and the agent at login; no `KeepAlive`, so a removed app is not retried | `test_nudged_only_when_the_state_changed`, `test_the_real_nudge_is_a_distributed_notification`, `test_the_agent_starts_at_login_and_stays_off_after_quit` |

Known limits: an action taken in an interface the menu opened, or Organize
now without a daily agent, is made by a child of the applet, so macOS
attributes folder access to the applet's identity, and may ask for it; the
ad hoc identity changes when the applet is rebuilt. A pid left in a lock file
by a process that died can be reused by an unrelated process, which shows as
busy until the next change. The menu's next-run line, on the hot path, reads the schedule's plists, not
launchd; `flib status`, the interface, `flib doctor` and `flib schedule`,
which ask launchd anyway, rewrite it with the real answer (and drop a
"running" left by a killed run, since running is the live lock holder).
The applet itself shows a "running" older than three hours
(`menubar.STALE_SECONDS`) as a run that did not finish, and never greys out
Organize now, which heals it too. After a crash the item stays off until the
next login or `flib menu`. Any program of the user's can post the
notification; it only makes the applet read the file again, at most once a
second. macOS may hide the item when the menu bar is crowded,
or when the user turns it off under Menu Bar settings; flib cannot see that.

## The first run

`flib init` (prompts in `cli.py`, the rest in `onboarding.py`) writes the
configuration, then runs a trial that cannot touch real files: it copies a
sample of recent items into a temporary folder and runs `pipeline.run(...,
simulate=True)` with a configuration whose `inputs`, `output_root` and
`database` all point inside that folder, which is deleted afterwards. The
originals are only read, to copy them.

The local setup (`flib init --local`, or the `local` answer) is the one place
flib runs another project's installer. `homebrew.py` runs only
`/opt/homebrew/bin/brew` or `/usr/local/bin/brew` (never one found on `PATH`),
with one of two fixed argument lists (`install --formula ollama`, `services
start ollama`), no shell and standard input closed, each after its own
question, default no, that names the command; never with `--yes` or when
standard input or output is not a terminal. brew writes to the terminal
itself (inherited output, not a pipe, so Homebrew shows its progress); on
Ctrl-C brew is waited for (then terminated, then killed) and `init` stops,
saying what is left. Once something was installed or started, a Ctrl-C or
the end of input at any later question says the same before `init` stops.
After the start it asks Ollama's API, at `127.0.0.1` (never `localhost`,
which can resolve to `::1` first), for its models until it answers, for at
most `READY_SECONDS`. The replace question comes first, and nothing is
written before Ollama answers, so a failed or interrupted step leaves no
configuration pointing at a provider that cannot work.

## Waiting for an unlock after a scheduled run

A scheduled run that skipped files as `locked` does not leave them for the
next day (when the Mac may be locked again). `cli.py` prints its report,
releases the instance lock and hands over to `catchup.py`: it tries to take
the waiter lock (an exclusive `flock` on `flib-waiter.lock` next to the
database) without blocking. If another process holds it, a waiter is alive
and its second pass rescans everything, so this run logs that and does not
wait; the system releases the lock when a waiter dies, so a file left behind
is simply taken, and its contents are never read. With the lock, it sleeps, asking `protection.screen_locked` every 60 seconds,
for up to `schedule.wait_for_unlock_hours` by the wall clock (time the Mac
spends asleep counts; `0` turns the wait off). When the lock state cannot be
told, it tries to `open` one of the skipped files instead. Once the Mac is
unlocked it releases the waiter lock and runs the pipeline once more with
trigger `schedule` (a second run record, whose log starts with "Catch-up
run"); if another run holds the instance lock then, it exits. `SIGTERM`
ends the wait cleanly. flib never signals another process. Each step is a timestamped line in `schedule.out.log`, and how the
wait ended is appended to the first run's log. The wait, the clock and the
sleep are injectable, so the tests run it on a fake clock.

## Status and the periodic summary

`flib status` (`status.py`, RF-40) reads what waits for the user: files in
review grouped by `review_reason` and suggested category, failed files
grouped by the kind of error (the text of `last_error` before its first
colon, since the rest can name a path) and whether the next run retries
them, files left in place as sensitive, the last run with the unreadable,
iCloud-only, not-where-left and `locked` skips counted from its log (with
what to do about `locked` ones), the next run from the installed
launchd agent, and this month's cost from `Store.stats()`. It opens the index
read-only (`mode=ro`) and takes no lock: it neither creates nor migrates the
database, so it works before the first run and during one. It names no file,
so `flib doctor` includes its output (with suggested categories that are not
configured hidden, since the model wrote them).

After a run with trigger `schedule`, `cli.py` asks `status.after_scheduled_run`
for the periodic summary. It is due when some file has been in review or
failed for `summary.min_age_days` and the last summary (`meta`,
`summary.last_at`) is `summary.every_days` or more calendar days old. Then one
line goes to the run log and, with `summary.notify`, one notification is
posted. It comes from flib's notifier app (`notifier.py`) when that is built
and current, else through `/usr/bin/osascript` (`status.OSASCRIPT`), which
macOS attributes to Script Editor. The app is an AppleScript applet that
`osacompile` makes, with flib's name, bundle identifier
(`io.github.luizpereiradev.file-librarian.notifier`), `LSUIElement` and an
icon that `sips` and `iconutil` derive from `assets/icon-1024.png`, re-signed
ad hoc with `codesign`; a stamp in the bundle holds the hashes of the script
and the icon and a layout version, and a mismatch means a rebuild.
`flib schedule` (and `--refresh`) builds it next to `flib-python` and
`--remove` deletes it. It is launched with `open -g -n -W <app> --args text
title`, so Launch Services gives it its app identity (run directly, it has
none), and reads the arguments from `NSProcessInfo`.
Every tool is a module constant swapped for a fake in every test. Either way
the text holds counts only and reaches AppleScript as arguments, never as
script source. The time is recorded before notifying, so a failure is not
retried on every run, and nothing in the summary can fail the run: errors
become a warning line in the log. macOS can drop a notification without
telling (notifications not allowed, a Focus mode); the log line and `flib
status` do not depend on it.

## Modules

Everything is in `src/file_librarian/`:

| Module | What it does |
| --- | --- |
| `cli.py`, `__main__.py` | the `flib` command (Typer); prompts and output only, the work is in the modules below |
| `config.py`, `locales.py`, `config_edit.py` | the YAML configuration, validated at startup; the defaults each `language` brings; changing the file in place, comments kept, with a backup (the Settings page) |
| `i18n/` | the interface's words per language (`messages/`), dates, numbers and money for display (`formats.py`), flib's core texts in the catalogue's words (`core.py`) |
| `models.py` | typed values passed between stages (`FileContext`, `Classification`, `Decision`...) |
| `pipeline.py` | one run or simulation, stage by stage |
| `scanner.py`, `hashing.py`, `globs.py` | stage 1; content identity (SHA-256, folder manifests, iCloud-only check); glob matching as the Mac compares names |
| `context.py`, `sensitive.py`, `extractors/` | stage 2; secret detection; one extractor per format (`text`, `office`, `pdf`, `archive`, `mail`), plus `origin.py` (download origin), `ocr.py` with its helper `ocr.js` (local text recognition in images and scanned PDFs) and `visual.py` (images and scanned PDFs for vision); the interface is in `extractors/base.py` |
| `classifier.py`, `privacy.py`, `providers/` | stage 3; identifiers scrubbed from every answer before it is cached or stored (`privacy.descriptions`); one module per provider (`anthropic`, `claude_code`, `openai_compat`, `ollama`, and `fake` for tests), the shared prompt (`prompt.py`), the HTTP client (`http.py`) and the interface (`base.py`) |
| `planner.py`, `naming.py` | stage 4; safe file names and dates; category layouts (sub-folders by year, month or issuer) and issuer folder matching |
| `executor.py`, `fsops.py` | stage 5 and crash recovery; `fsops.py` is the only code that moves, copies or deletes your files (the rest writes only flib's own: logs, reports, the trial copies of `flib init`) |
| `db/store.py`, `db/migrations/` | the SQLite store and its numbered migrations |
| `search.py`, `embeddings.py`, `finder_tags.py` | full-text search and filters (structured fields included) and totals of amounts; optional semantic search; the category as a Finder tag |
| `fields.py` | the structured fields of an answer (amount and currency, dates, period, kind) read tolerantly, and amounts in minor units |
| `lock.py`, `protection.py`, `catchup.py` | the instance, reprocess and `flib ui` locks; Data Protection (files readable only while the Mac is unlocked); the wait for an unlock after a scheduled run |
| `undo.py`, `fix.py`, `reconcile.py`, `reprocess.py` | `flib undo`, `flib fix`, `flib reconcile`, `flib reprocess` |
| `status.py`, `doctor.py`, `runlog.py` | `flib status` and the periodic summary; the redacted `flib doctor` report; one log file per run |
| `onboarding.py`, `homebrew.py` | `flib init`, except its questions; installing and starting Ollama with Homebrew for the local setup, only after a yes |
| `scheduler/` | the launchd agent behind `flib schedule` |
| `notifier.py`, `assets/` | the notifier app that posts notifications as "file-librarian", and its icon |
| `poses.py`, `assets/menu/` | the cat's pose for flib's state, and one template icon per pose, for the menu bar item (#112) |
| `menubar.py`, `menubar_state.py`, `assets/menubar.applescript` | the menu bar item (#116): the applet's source and build, its LaunchAgent, `flib menu`'s install, refresh and removal; the state file it reads and the hook that writes it ([The menu bar item](#the-menu-bar-item-flib-menu)) |
| `credentials.py`, `keychain.py` | where an API key comes from; the macOS Keychain through `/usr/bin/security` |
| `mcp_server.py` | `flib mcp` (optional `mcp` extra) |
| `ui/` | `flib ui`: the loopback server and its session (`server.py`), the JSON API (`api.py`), the pages built on the server (`views.py`, `review.py`, escaped by `markup.py`), the actions that move files (`actions.py`: review and undo, through `fix`/`undo`), the Settings page and its changes (`settings.py`, with `config_edit.py`), the Review page's thumbnails (`thumbnails.py`, drawn by Quick Look), the static pages (`pages/`, `static/`) |
| `activity.py` | the runs of the last days, what each moved and what its log says about the Mac being locked (the interface's Activity page) |
| `evals/` | `flib eval`: the synthetic corpus and its gold labels, the isolated simulate-mode harness and the scoring ([quality.md](quality.md)) |

## Extension points

- **Providers** (`providers/`): implement `Provider.classify(context, rules)`
  and register it. See [adding-a-provider.md](adding-a-provider.md).
- **Extractors** (`extractors/`): implement `Extractor.extract(path, max_chars)`
  for a set of extensions and register it. See [adding-an-extractor.md](adding-an-extractor.md).

## Decisions

Architecture decisions are recorded as ADRs in [decisions/](https://github.com/luizpereiradev/file-librarian/tree/main/docs/decisions).
