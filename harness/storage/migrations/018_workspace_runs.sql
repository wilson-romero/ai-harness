-- A command run in the work folder (code-run design D12). Number 018: #62 (`output-style`) took
-- 017 and #61 (`memory-remember`, merged before this one) took 019, leaving 018 free; a database
-- that already has 019 takes 018 when it opens (`test_018_applies_on_a_database_that_already_
-- has_019`). The migrator refuses two files with one number.
--
-- One row per `/run` (or per run step the loop proposes), next to its `tool_calls` row (server
-- `workspace`, tool `run`, operation `write`: it is an effect). What is kept in clear: the
-- program's file name when it is a plain name (`python3`, `pytest`; NULL otherwise), the exit
-- code, the reason it stopped, the duration, the sizes and the counts. What is kept as a keyed
-- hash only: the exact argv (it may hold a path, a name or a credential typed into it) and
-- the working directory (the domain `ai-harness/workspace-path/v1`, as the writes). No column
-- can hold an argument, a path or a byte of the output: the output is shown and, inside the
-- loop, sent, never stored. `running` rows are those of a live run, held by its call lock; one
-- left by a dead process becomes `uncertain` and is never run again. Nothing existing changes.

CREATE TABLE workspace_runs (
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

CREATE INDEX idx_workspace_runs_session ON workspace_runs (session_id, created_at);
CREATE INDEX idx_workspace_runs_state ON workspace_runs (state);
