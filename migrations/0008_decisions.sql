ALTER TABLE mails ADD COLUMN proposal TEXT NOT NULL DEFAULT '';
ALTER TABLE tracks ADD COLUMN reviews INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tracks ADD COLUMN revision INTEGER NOT NULL DEFAULT 0;
CREATE INDEX review_due ON tracks(next_check_at) WHERE status!='closed';
CREATE INDEX recent_track_notes ON track_notes(track_id,id);
ALTER TABLE mails ADD COLUMN message_key TEXT;
CREATE INDEX mail_identity ON mails(account,message_key);
