-- migrate: foreign keys off
-- permission-modes (owner decision of 2026-12-09): in the modes `edits` and `auto` a loop's
-- default cap is 20 turns (`loop.LONG_TASK_MAX_TURNS`), and one closing turn after it. 013
-- bounded `max_turns` to 10 and a turn to 11; SQLite cannot change a CHECK in place, so both
-- tables are rebuilt with the same columns, the same rows and the wider bounds (1 to 20
-- turns, 21 with the closing one), as 020 does for `workspace_runs`. Nothing else refers to
-- them; the first line makes `migrate` run this file with the foreign keys off and check the
-- references afterwards.

CREATE TABLE loop_runs_025 (
    loop_id      TEXT PRIMARY KEY,
    session_id   TEXT NOT NULL REFERENCES sessions (session_id),
    provider     TEXT NOT NULL CHECK (length(provider) BETWEEN 1 AND 64),
    max_turns    INTEGER NOT NULL CHECK (max_turns BETWEEN 1 AND 20),
    turns        INTEGER NOT NULL CHECK (turns BETWEEN 0 AND 21),
    corrections  INTEGER NOT NULL CHECK (corrections BETWEEN 0 AND 1),
    status       TEXT NOT NULL CHECK (status IN
                 ('running', 'completed', 'stopped', 'interrupted')),
    stop_reason  TEXT CHECK (stop_reason IS NULL OR stop_reason IN
                 ('answer', 'cap', 'refused', 'not_approved', 'plan_stopped',
                  'reply_not_completed', 'reply_truncated', 'turn_too_large',
                  'turn_not_clean', 'send_not_approved', 'error', 'interrupted',
                  'abandoned')),
    created_at   TEXT NOT NULL,
    finished_at  TEXT
);

INSERT INTO loop_runs_025 (loop_id, session_id, provider, max_turns, turns, corrections, status, stop_reason, created_at, finished_at)
    SELECT loop_id, session_id, provider, max_turns, turns, corrections, status, stop_reason, created_at, finished_at FROM loop_runs;

CREATE TABLE loop_turns_025 (
    loop_id     TEXT NOT NULL REFERENCES loop_runs (loop_id),
    turn        INTEGER NOT NULL CHECK (turn BETWEEN 1 AND 21),
    request_id  TEXT NOT NULL UNIQUE REFERENCES requests (request_id),
    kind        TEXT NOT NULL CHECK (kind IN ('question', 'results', 'correction', 'closing')),
    plan_id     TEXT REFERENCES plan_runs (plan_id),
    sent_bytes  INTEGER NOT NULL CHECK (sent_bytes >= 0),
    sent_hmac   TEXT NOT NULL CHECK (length(sent_hmac) = 64),
    created_at  TEXT NOT NULL,
    PRIMARY KEY (loop_id, turn)
);

INSERT INTO loop_turns_025 (loop_id, turn, request_id, kind, plan_id, sent_bytes, sent_hmac, created_at)
    SELECT loop_id, turn, request_id, kind, plan_id, sent_bytes, sent_hmac, created_at FROM loop_turns;

DROP TABLE loop_turns;
DROP TABLE loop_runs;
ALTER TABLE loop_runs_025 RENAME TO loop_runs;
ALTER TABLE loop_turns_025 RENAME TO loop_turns;

CREATE INDEX idx_loop_runs_session ON loop_runs (session_id, created_at);
CREATE INDEX idx_loop_runs_status ON loop_runs (status);
