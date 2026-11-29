-- migrate: foreign keys off
-- Third independent review of #63, BAJA-6: 018 (`workspace_runs`) was edited in place while
-- its branch was open, and its code CHECK grew (`denied_name_in_argv`, among others). A
-- database that applied an earlier 018 keeps the old CHECK and cannot store such a row. SQLite
-- cannot change a CHECK in place, so the table is rebuilt here with the same columns, the same
-- rows and the CHECK of the merged 018, as 016 does for `workspace_events`: every database,
-- fresh or not, ends with one schema. Nothing refers to the table; the first line makes
-- `migrate` run this file with the foreign keys off and check the references afterwards.

CREATE TABLE workspace_runs_020 (
    call_id         TEXT PRIMARY KEY REFERENCES tool_calls (call_id),
    session_id      TEXT NOT NULL REFERENCES sessions (session_id),
    source          TEXT NOT NULL CHECK (source IN ('person', 'model')),
    code            TEXT NOT NULL CHECK (code IN
                    ('ok', 'no_workspace', 'workspace_changed', 'workspace_busy', 'argv_empty',
                     'argv_too_long', 'argv_invalid_character', 'shell_syntax',
                     'timeout_invalid', 'cwd_invalid', 'cwd_outside', 'cwd_not_found',
                     'command_not_found', 'not_executable', 'program_refused',
                     'executable_changed', 'plan_mode', 'run_limit', 'denied_name_in_argv',
                     'start_failed', 'run_failed', 'timeout', 'interrupted', 'uncertain')),
    approval        TEXT NOT NULL CHECK (approval IN
                    ('not_asked', 'granted', 'rejected', 'expired', 'undecided')),
    means           TEXT CHECK (means IS NULL OR means IN ('code', 'button')),
    approval_hash   TEXT CHECK (approval_hash IS NULL OR length(approval_hash) = 64),
    state           TEXT NOT NULL CHECK (state IN
                    ('refused', 'not_approved', 'running', 'completed', 'uncertain')),
    program         TEXT CHECK (program IS NULL OR (length(program) BETWEEN 1 AND 64
                    AND program NOT GLOB '*[^A-Za-z0-9._+-]*')),
    argv_hmac       TEXT CHECK (argv_hmac IS NULL OR length(argv_hmac) = 64),
    argv_items      INTEGER CHECK (argv_items IS NULL OR argv_items >= 0),
    argv_bytes      INTEGER CHECK (argv_bytes IS NULL OR argv_bytes >= 0),
    cwd_hmac        TEXT CHECK (cwd_hmac IS NULL OR length(cwd_hmac) = 64),
    inside_folder   INTEGER CHECK (inside_folder IS NULL OR inside_folder IN (0, 1)),
    written_here    INTEGER CHECK (written_here IS NULL OR written_here IN (0, 1)),
    timeout_s       INTEGER CHECK (timeout_s IS NULL OR timeout_s BETWEEN 1 AND 600),
    exit_code       INTEGER,
    stop_reason     TEXT CHECK (stop_reason IS NULL OR stop_reason IN
                    ('exit', 'timeout', 'interrupted')),
    tree_ended      INTEGER CHECK (tree_ended IS NULL OR tree_ended IN (0, 1)),
    stdout_bytes    INTEGER CHECK (stdout_bytes IS NULL OR stdout_bytes >= 0),
    stderr_bytes    INTEGER CHECK (stderr_bytes IS NULL OR stderr_bytes >= 0),
    redactions      INTEGER CHECK (redactions IS NULL OR redactions >= 0),
    duration_ms     INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    created_at      TEXT NOT NULL,
    finished_at     TEXT,
    CHECK (state <> 'completed' OR code IN ('ok', 'timeout', 'interrupted')),
    CHECK (code NOT IN ('timeout', 'interrupted') OR state = 'completed'),
    CHECK (state <> 'running' OR code = 'uncertain'),
    CHECK (code <> 'ok' OR state IN ('completed', 'not_approved')),
    CHECK ((approval = 'granted') OR state IN ('refused', 'not_approved')),
    CHECK (state IN ('refused', 'not_approved') OR approval = 'granted'),
    CHECK (stop_reason IS NULL OR state = 'completed'),
    CHECK (exit_code IS NULL OR stop_reason = 'exit')
);

INSERT INTO workspace_runs_020 (call_id, session_id, source, code, approval, means, approval_hash, state, program, argv_hmac, argv_items, argv_bytes, cwd_hmac, inside_folder, written_here, timeout_s, exit_code, stop_reason, tree_ended, stdout_bytes, stderr_bytes, redactions, duration_ms, created_at, finished_at)
    SELECT call_id, session_id, source, code, approval, means, approval_hash, state, program, argv_hmac, argv_items, argv_bytes, cwd_hmac, inside_folder, written_here, timeout_s, exit_code, stop_reason, tree_ended, stdout_bytes, stderr_bytes, redactions, duration_ms, created_at, finished_at FROM workspace_runs;
DROP TABLE workspace_runs;
ALTER TABLE workspace_runs_020 RENAME TO workspace_runs;

CREATE INDEX idx_workspace_runs_session ON workspace_runs (session_id, created_at);
CREATE INDEX idx_workspace_runs_state ON workspace_runs (state);
