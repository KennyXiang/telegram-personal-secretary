-- D8: reminders are just todos with a reminder time. Existing reminders are carried over
-- with auto_done=1 so they behave as before (disappear after firing).
ALTER TABLE todos ADD COLUMN remind_at TEXT;          -- UTC ISO; next reminder time, NULL once fired
ALTER TABLE todos ADD COLUMN repeat_cron TEXT;        -- owner's zone
ALTER TABLE todos ADD COLUMN auto_done INTEGER NOT NULL DEFAULT 0;  -- 1: complete automatically after reminding

INSERT INTO todos(title, remind_at, repeat_cron, auto_done, status, created_at, done_at)
SELECT text,
       CASE WHEN status = 'pending' THEN fire_at END,
       repeat_cron, 1,
       CASE WHEN status = 'pending' THEN 'open' ELSE 'done' END,
       created_at,
       CASE WHEN status = 'pending' THEN NULL ELSE fire_at END
FROM reminders WHERE status != 'cancelled';

DROP TABLE reminders;
CREATE INDEX todos_remind ON todos(status, remind_at);
