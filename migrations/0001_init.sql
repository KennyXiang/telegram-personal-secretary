-- core
CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL,              -- user | assistant
    content TEXT NOT NULL,
    channel TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE audit (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    skill TEXT, tool TEXT, args TEXT, ok INTEGER, result TEXT
);

CREATE TABLE llm_usage (
    day TEXT PRIMARY KEY,            -- YYYY-MM-DD in owner's zone
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE jobs_state (
    name TEXT PRIMARY KEY,
    last_run TEXT, last_ok INTEGER, last_error TEXT,
    fail_streak INTEGER NOT NULL DEFAULT 0,
    alerted_at TEXT
);

-- skill: todo
CREATE TABLE todos (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    note TEXT,
    due_at TEXT,                     -- UTC ISO (core.timeutil.to_db), nullable
    status TEXT NOT NULL DEFAULT 'open',  -- open | done
    created_at TEXT NOT NULL,
    done_at TEXT
);

-- skill: reminder
CREATE TABLE reminders (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    fire_at TEXT NOT NULL,           -- UTC ISO (core.timeutil.to_db); next fire time
    repeat_cron TEXT,                -- nullable; owner's zone
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | cancelled
    created_at TEXT NOT NULL
);
CREATE INDEX reminders_due ON reminders(status, fire_at);
