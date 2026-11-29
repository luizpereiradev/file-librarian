-- 0023: a file flib could not read goes to review (second security audit, M6).
--
-- files.review_reason gets one more code, 'unread': the file's content could
-- not be read within the limits (reading took longer than the time allowed,
-- or its reader failed on it), so its secret scan never ran, and it waits in
-- the review folder instead of being filed automatically.
--
-- SQLite cannot change a CHECK constraint in place, so `files` is rebuilt
-- with the same rows and ids, as in 0013: foreign keys are checked at commit,
-- the embeddings are kept aside and put back (dropping `files` would delete
-- them through their ON DELETE CASCADE), and the full-text index keeps its
-- rows; only its triggers, dropped with the old table, are made again.

PRAGMA defer_foreign_keys = ON;

CREATE TEMP TABLE files_before_0023 AS SELECT * FROM files;
CREATE TEMP TABLE embeddings_before_0023 AS SELECT * FROM embeddings;

DROP TABLE files;

CREATE TABLE files (
  id                 INTEGER PRIMARY KEY,
  sha256             TEXT NOT NULL,
  original_name      TEXT NOT NULL,
  original_path      TEXT NOT NULL,
  current_name       TEXT NOT NULL,
  current_path       TEXT NOT NULL,
  extension          TEXT,
  size_bytes         INTEGER,
  source_url         TEXT,            -- download origin, read from macOS
  category           TEXT,
  description        TEXT,
  tags               TEXT,            -- JSON array
  confidence         REAL,
  status             TEXT NOT NULL
                     CHECK (status IN ('organized', 'review', 'skipped', 'missing', 'failed',
                                       'sensitive', 'duplicate')),
  attempts           INTEGER NOT NULL DEFAULT 0,
  last_error         TEXT,
  provider           TEXT,
  model              TEXT,
  run_id             INTEGER REFERENCES runs(id),
  processed_at       TEXT NOT NULL,
  is_unit            INTEGER NOT NULL DEFAULT 0,
  name_choice        TEXT,
  name_choice_reason TEXT,
  review_reason      TEXT
                     CHECK (review_reason IN ('low_confidence', 'unknown_category',
                                              'category_removed', 'moved_by_hand',
                                              'unread')),
  review_category    TEXT,
  duplicate_of       INTEGER REFERENCES files(id),
  document_date      TEXT,
  issuer             TEXT,
  layout_date        TEXT,
  amount_minor       INTEGER CHECK (amount_minor >= 0),
  currency           TEXT CHECK (length(currency) = 3),
  due_date           TEXT,
  period             TEXT,
  kind               TEXT
                     CHECK (kind IN ('bill', 'receipt', 'invoice', 'statement', 'contract',
                                     'payslip', 'tax', 'ticket', 'policy', 'report', 'form',
                                     'letter', 'manual', 'other')),
  source_input       TEXT,
  filed_by_rule      INTEGER NOT NULL DEFAULT 0,
  sensitive_by       TEXT CHECK (sensitive_by IN ('name', 'content')),
  sensitive_reason   TEXT,
  settled_at         TEXT,
  due_reminded_for   TEXT,
  retry_requested_at TEXT,
  retry_after        TEXT,
  CHECK (status != 'duplicate' OR duplicate_of IS NOT NULL)
);

INSERT INTO files (id, sha256, original_name, original_path, current_name, current_path,
                   extension, size_bytes, source_url, category, description, tags, confidence,
                   status, attempts, last_error, provider, model, run_id, processed_at, is_unit,
                   name_choice, name_choice_reason, review_reason, review_category,
                   duplicate_of, document_date, issuer, layout_date, amount_minor, currency,
                   due_date, period, kind, source_input, filed_by_rule, sensitive_by,
                   sensitive_reason, settled_at, due_reminded_for, retry_requested_at,
                   retry_after)
SELECT id, sha256, original_name, original_path, current_name, current_path, extension,
       size_bytes, source_url, category, description, tags, confidence, status, attempts,
       last_error, provider, model, run_id, processed_at, is_unit, name_choice,
       name_choice_reason, review_reason, review_category, duplicate_of, document_date,
       issuer, layout_date, amount_minor, currency, due_date, period, kind, source_input,
       filed_by_rule, sensitive_by, sensitive_reason, settled_at, due_reminded_for,
       retry_requested_at, retry_after
FROM files_before_0023;

DROP TABLE files_before_0023;

INSERT OR REPLACE INTO embeddings (file_id, model, dimension, text_hash, vector, created_at)
SELECT file_id, model, dimension, text_hash, vector, created_at FROM embeddings_before_0023;

DROP TABLE embeddings_before_0023;

CREATE UNIQUE INDEX files_sha256 ON files(sha256) WHERE duplicate_of IS NULL;
CREATE INDEX files_status ON files(status);
CREATE INDEX files_current_path ON files(current_path);
CREATE INDEX files_duplicate_of ON files(duplicate_of);

CREATE TRIGGER files_fts_insert AFTER INSERT ON files BEGIN
  INSERT INTO files_fts(rowid, original_name, current_name, description, tags)
  VALUES (new.id, new.original_name, new.current_name, new.description, new.tags);
END;

CREATE TRIGGER files_fts_delete AFTER DELETE ON files BEGIN
  INSERT INTO files_fts(files_fts, rowid, original_name, current_name, description, tags)
  VALUES ('delete', old.id, old.original_name, old.current_name, old.description, old.tags);
END;

CREATE TRIGGER files_fts_update AFTER UPDATE ON files BEGIN
  INSERT INTO files_fts(files_fts, rowid, original_name, current_name, description, tags)
  VALUES ('delete', old.id, old.original_name, old.current_name, old.description, old.tags);
  INSERT INTO files_fts(rowid, original_name, current_name, description, tags)
  VALUES (new.id, new.original_name, new.current_name, new.description, new.tags);
END;
