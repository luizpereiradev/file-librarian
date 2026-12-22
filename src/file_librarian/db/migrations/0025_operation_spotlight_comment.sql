-- 0025: the Spotlight comment a move wrote (the file's description, see
-- spotlight.py), so undo removes exactly that comment and never one the user
-- had written. NULL when no comment was written.

ALTER TABLE operations ADD COLUMN spotlight_comment TEXT;
