BEGIN IMMEDIATE;
ALTER TABLE pending_actions ADD COLUMN session_id TEXT REFERENCES conversation_sessions(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX ix_pending_coach_session ON pending_actions(session_id) WHERE session_id IS NOT NULL AND status='pending';
PRAGMA user_version=2;
COMMIT;
