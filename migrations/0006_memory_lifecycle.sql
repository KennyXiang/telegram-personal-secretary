-- D13: time-bound memories expire; removed memories are archived (recoverable 30 days) instead of deleted.
ALTER TABLE memories ADD COLUMN expires_at TEXT;      -- UTC ISO; archived automatically after this
ALTER TABLE memories ADD COLUMN archived_at TEXT;     -- UTC ISO; NULL = active
ALTER TABLE memories ADD COLUMN archive_reason TEXT;

-- Some providers report prompt-cache hits; tracked to show what the cache saves.
ALTER TABLE llm_usage ADD COLUMN cache_hit_tokens INTEGER NOT NULL DEFAULT 0;
