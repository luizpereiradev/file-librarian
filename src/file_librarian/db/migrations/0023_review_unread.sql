-- 0023: a file flib could not read goes to review (second security audit, M6).
--
-- files.review_note is 'unread' for a file in review because its content could
-- not be read (its reader failed on it, or reading it timed out every time),
-- so its secret scan never ran; NULL otherwise. It stands for the review
-- reason `unread`, kept in a column of its own so that `files` need not be
-- rebuilt to widen review_reason's CHECK: review_reason is NULL on such a row,
-- which an older flib reads as a file filed before flib recorded reasons.
-- Adding a column is instant at any size.

ALTER TABLE files ADD COLUMN review_note TEXT CHECK (review_note IN ('unread'));
