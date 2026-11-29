-- 0024: search inside files (search.text, off by default; see textindex.py).
--
-- Plain tables only: additive, instant at any size, and nothing is indexed until the
-- option is turned on. The words themselves are never stored: the marks table
-- (text_marks, a contentless FTS5 table of keyed marks) is created by textindex.py
-- when first needed, because it needs SQLite 3.43; these tables and triggers must work
-- with any SQLite, since the triggers fire on every update of `files`.
--
-- text_state: one row per filed file whose text was looked at, with what came of it:
-- full or partial (indexed), empty (no words), unreadable, none (no extractor, a
-- folder), excluded (never_send, an exclude pattern or category, a name like a
-- credential, or a secret found by a deeper read: one state with no reason, so the
-- database does not point at the file that held a secret). Only fixed words in `why`,
-- never file text.
-- text_parts: one row per page, slide or part with words; its id is the marks' rowid.
-- AUTOINCREMENT, so an id is never reused while marks of a deleted part remain.
-- text_gone: parts deleted since textindex.sweep last removed their marks.
--
-- For future authors: a later rebuild of `files` (as 0013 did) would lose
-- this index twice over: DROP TABLE files deletes every text_state row through ON
-- DELETE CASCADE (and so every text_parts row), and drops the three text_off_*
-- triggers with the table. Such a migration must set text_state and text_parts aside
-- and put them back as 0013 does for the embeddings, and create those triggers again
-- (or simply let the index go: `flib reindex` rebuilds it, with no provider call).

CREATE TABLE IF NOT EXISTS text_state (
  file_id     INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
  sha256      TEXT NOT NULL,
  state       TEXT NOT NULL CHECK (state IN
              ('full', 'partial', 'empty', 'unreadable', 'none', 'excluded')),
  why         TEXT,
  parts_read  INTEGER,
  parts_total INTEGER,
  chars       INTEGER NOT NULL DEFAULT 0,
  source      TEXT CHECK (source IN ('text', 'ocr')),
  version     INTEGER NOT NULL,
  attempts    INTEGER NOT NULL DEFAULT 0,  -- failed reads in a row (OCR, time): retried
  indexed_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS text_parts (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  file_id INTEGER NOT NULL REFERENCES text_state(file_id) ON DELETE CASCADE,
  kind    TEXT NOT NULL CHECK (kind IN ('page', 'slide', 'part', 'line', 'message', 'list')),
  number  INTEGER NOT NULL,
  UNIQUE (file_id, kind, number)
);

CREATE TABLE IF NOT EXISTS text_gone (
  part_id INTEGER PRIMARY KEY
);

CREATE TRIGGER IF NOT EXISTS text_parts_gone AFTER DELETE ON text_parts BEGIN
  INSERT OR IGNORE INTO text_gone (part_id) VALUES (old.id);
END;

-- A file's text goes when it leaves the library (undo, missing, sensitive, failed,
-- a duplicate) or its content changes.
CREATE TRIGGER IF NOT EXISTS text_off_status AFTER UPDATE OF status ON files
  WHEN new.status NOT IN ('organized', 'review') BEGIN
  DELETE FROM text_state WHERE file_id = new.id;
END;

CREATE TRIGGER IF NOT EXISTS text_off_content AFTER UPDATE OF sha256 ON files
  WHEN new.sha256 IS NOT old.sha256 BEGIN
  DELETE FROM text_state WHERE file_id = new.id;
END;

CREATE TRIGGER IF NOT EXISTS text_off_duplicate AFTER UPDATE OF duplicate_of ON files
  WHEN new.duplicate_of IS NOT NULL BEGIN
  DELETE FROM text_state WHERE file_id = new.id;
END;
