-- 0020: download URLs without their query string or fragment (security audit, M2).
--
-- files.source_url is the download origin macOS recorded. A presigned link keeps
-- its signature and token in the query string, so the URL itself is a credential
-- to the file. New rows get the URL as context.py passes it on
-- (privacy.safe_url: no query, fragment, user or token-like path segment); this
-- drops the query and the fragment of the rows recorded before.

UPDATE files SET source_url = substr(source_url, 1, instr(source_url, '#') - 1)
 WHERE instr(source_url, '#') > 0;

UPDATE files SET source_url = substr(source_url, 1, instr(source_url, '?') - 1)
 WHERE instr(source_url, '?') > 0;
