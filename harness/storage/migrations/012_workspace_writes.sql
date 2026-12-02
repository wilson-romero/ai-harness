-- Writes and edits of the work folder (workspace-write design D8). Number 012: the comments of
-- 011 and 013 kept it for the speed branch, which never used it (no remote branch has a 012 on
-- 2026-11-28); `migrate` applies every missing version, so it enters a database at 011 or at
-- 013 alike. Its code list is the work folder's, with the three reasons 014 added
-- (`home_unknown`, `system_folder`, `too_large_to_check`), and the write codes.
--
-- One row per `write` or `edit` call, next to its `tool_calls` row (operation `write`): the
-- exact code of the outcome, the person's decision on its box, the hash that decision was
-- bound to, the sizes and the relative path as a keyed hash (the domain
-- `ai-harness/workspace-path/v1`, as `workspace_events`). No column can hold a path, a name, a
-- diff or any text of a file: the pre-image a later `/undo` needs is a private file of the
-- data directory (`workspace-undo/`), never a row. Nothing existing changes.

CREATE TABLE workspace_writes (
    call_id        TEXT PRIMARY KEY REFERENCES tool_calls (call_id),
    kind           TEXT NOT NULL CHECK (kind IN ('create', 'edit')),
    code           TEXT NOT NULL CHECK (code IN
                   ('ok', 'device_path', 'not_absolute', 'root_not_found', 'link',
                    'not_a_directory', 'harness_repo', 'data_dir', 'vault', 'code_run_root',
                    'home', 'filesystem_root', 'mount_point', 'workspace_changed', 'home_unknown',
                    'system_folder', 'too_large_to_check', 'empty_path', 'path_too_long',
                    'absolute', 'backslash', 'colon', 'forbidden_character', 'invisible_character',
                    'not_nfc', 'empty_component', 'dot_component', 'component_too_long',
                    'trailing_dot_or_space', 'reserved_name', 'not_found', 'name_not_exact',
                    'not_regular', 'hard_link', 'changed', 'outside_root', 'unreadable',
                    'denied_component', 'denied_name', 'credential_in_file', 'binary', 'too_large',
                    'offset_out_of_range', 'timeout', 'interrupted', 'hidden_target', 'exists',
                    'name_collision', 'parent_missing', 'no_match', 'ambiguous_match', 'no_change',
                    'mixed_newlines', 'read_only', 'not_read', 'changed_since_read',
                    'changed_since_prepare', 'invisible_in_content', 'not_nfc_content',
                    'credential_in_content', 'diff_too_large', 'target_busy', 'write_failed',
                    'list_changed', 'uncertain', 'auto_run_target')),
    approval       TEXT NOT NULL CHECK (approval IN
                   ('not_asked', 'granted', 'rejected', 'expired', 'undecided')),
    means          TEXT CHECK (means IS NULL OR means IN ('code', 'button')),
    approval_hash  TEXT CHECK (approval_hash IS NULL OR length(approval_hash) = 64),
    state          TEXT NOT NULL CHECK (state IN
                   ('refused', 'not_approved', 'applying', 'applied', 'uncertain')),
    path_hmac      TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    old_bytes      INTEGER CHECK (old_bytes IS NULL OR old_bytes >= 0),
    new_bytes      INTEGER CHECK (new_bytes IS NULL OR new_bytes >= 0),
    diff_bytes     INTEGER CHECK (diff_bytes IS NULL OR diff_bytes >= 0),
    created_at     TEXT NOT NULL,
    finished_at    TEXT,
    CHECK (state <> 'applied' OR code = 'ok'),
    CHECK (code <> 'ok' OR state IN ('applied', 'not_approved')),
    CHECK ((approval = 'granted') OR state IN ('refused', 'not_approved'))
);

CREATE INDEX idx_workspace_writes_state ON workspace_writes (state);
