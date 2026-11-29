-- 0022: `flib retry`, and a later try for files that failed on the server's errors.
--
-- A file `flib undo` put back (status 'skipped') and one that failed
-- limits.max_attempts times are left where they are by every later run. `flib
-- retry` sets files.retry_requested_at, and the scanner then takes the file at
-- that path like a new one; the next time the row is written by a run (filed,
-- failed again, set aside as a duplicate) it goes back to NULL. For a failed file
-- the attempt count also starts again from 0. Nothing on disk changes.
--
-- files.retry_after: a file that ran out of attempts on an error that may be the
-- server's as much as the file's (HTTP 5xx, a dropped connection, a timeout) is
-- not left alone at once: it may be tried again from this time on (1, 3, then 7
-- days later, plus a few hours), after the files that never failed; failing after
-- the last wait, it is left alone until `flib retry`. Until then runs skip it
-- without a word.

ALTER TABLE files ADD COLUMN retry_requested_at TEXT;

ALTER TABLE files ADD COLUMN retry_after TEXT;
