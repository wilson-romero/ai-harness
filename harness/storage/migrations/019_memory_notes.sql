-- `/remember` and `memory remember`: a note the owner dictates, written in the vault after its
-- box (memory-remember design D7). Number 019: the merge order agreed on 2026-11-29 gives 017
-- to `output_style` (#62) and 018 to `workspace_runs` (#63), and this change (#61) merges last.
-- Until those two land, `develop` has a gap between 016 and 019, which `migrate` allows.
--
-- One row per attempt, refused or not. The session is NULL for the command line. No column can
-- hold the note's text, its path or its identifier: the path, the bytes written and the
-- `memory_id` are kept as keyed hashes (HMAC-SHA-256 with the key of `mcp-args.key`, each under
-- its own domain, as `workspace_writes` keeps its path), so that a later slice can tell whether
-- a note is still the one the harness wrote without the database ever holding what it says.
-- `origin` is `owner` for every row this change writes; `model` is reserved. Nothing existing
-- changes.

CREATE TABLE memory_notes (
    call_id         TEXT PRIMARY KEY,
    session_id      TEXT REFERENCES sessions (session_id),
    surface         TEXT NOT NULL CHECK (surface IN ('chat', 'cli')),
    kind            TEXT CHECK (kind IS NULL OR kind IN
                    ('feedback', 'user', 'reference', 'project')),
    origin          TEXT NOT NULL CHECK (origin IN ('owner', 'model')),
    code            TEXT NOT NULL CHECK (code IN
                    ('ok', 'no_vault', 'data_dir_in_vault', 'machine_not_set',
                     'machine_invalid', 'bad_type', 'bad_project', 'project_not_found',
                     'empty_text', 'text_too_long', 'invisible_in_note', 'credential_in_note',
                     'unsafe_target', 'conflict', 'duplicate_memory', 'write_failed',
                     'uncertain', 'too_large_for_recall')),
    approval        TEXT NOT NULL CHECK (approval IN
                    ('not_asked', 'granted', 'rejected', 'expired', 'undecided')),
    means           TEXT CHECK (means IS NULL OR means IN ('code', 'button')),
    approval_hash   TEXT CHECK (approval_hash IS NULL OR length(approval_hash) = 64),
    state           TEXT NOT NULL CHECK (state IN
                    ('refused', 'not_approved', 'applying', 'applied', 'uncertain')),
    path_hmac       TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    content_hmac    TEXT CHECK (content_hmac IS NULL OR length(content_hmac) = 64),
    memory_hmac     TEXT CHECK (memory_hmac IS NULL OR length(memory_hmac) = 64),
    note_bytes      INTEGER CHECK (note_bytes IS NULL OR note_bytes >= 0),
    created_at      TEXT NOT NULL,
    finished_at     TEXT,
    CHECK (state <> 'applied' OR (code = 'ok' AND content_hmac IS NOT NULL)),
    CHECK (code <> 'ok' OR state IN ('applied', 'not_approved')),
    CHECK ((approval = 'granted') OR state IN ('refused', 'not_approved')),
    CHECK (state <> 'applying' OR code = 'uncertain')
);

CREATE INDEX idx_memory_notes_state ON memory_notes (state);
CREATE INDEX idx_memory_notes_session ON memory_notes (session_id, created_at);
