-- skill: memory
CREATE TABLE memories (
    id INTEGER PRIMARY KEY,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'other',  -- profile | preference | study | health | people | project | interest | other
    pinned INTEGER NOT NULL DEFAULT 0,       -- 1: injected into every conversation
    created_at TEXT NOT NULL,                -- UTC ISO
    updated_at TEXT NOT NULL
);

CREATE TABLE tracks (                        -- things being followed up ("跟进事项")
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',     -- open | waiting | closed
    keywords TEXT NOT NULL DEFAULT '[]',     -- JSON list; used to match incoming mail
    next_check_at TEXT,                      -- UTC ISO, nullable
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE TABLE track_notes (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    note TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'owner',    -- owner | mail | assistant
    created_at TEXT NOT NULL
);

CREATE TABLE daily_summaries (
    day TEXT PRIMARY KEY,                    -- YYYY-MM-DD in owner's zone
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);
