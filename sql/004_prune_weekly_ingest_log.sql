-- Prune the retired weekly report's ingest history.
--
-- `core.ingest_log` is append-only, and normally stays that way: a `failed` row
-- is evidence. These rows are the exception because they describe a report that
-- no longer exists. Migration 003 dropped the weekly tables and carried the
-- historical rows over with `business_date = period_start`, so every weekly
-- ingest now reads as a one-day load of a date that has no report. Anyone
-- investigating a gap would chase `loaded` rows for days the pipeline never had.
--
-- Matched on the filename, the only record of the weekly layout left in the
-- row: parser version and hash say nothing about the format.
DELETE FROM core.ingest_log
WHERE filename ILIKE '%-salesbymenuitem-%';
