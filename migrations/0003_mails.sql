-- skill: mail. Only metadata + an LLM-written summary are kept; full bodies are never stored.
CREATE TABLE mails (
    id INTEGER PRIMARY KEY,
    account TEXT NOT NULL,
    uidvalidity INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    from_addr TEXT,
    subject TEXT,
    sent_at TEXT,                    -- UTC ISO from the Date header (may be NULL)
    category TEXT NOT NULL,          -- urgent | action | fyi | ignore
    summary TEXT,
    notified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,        -- UTC ISO, when we processed it
    UNIQUE (account, uidvalidity, uid)
);
CREATE INDEX mails_created ON mails(created_at);
