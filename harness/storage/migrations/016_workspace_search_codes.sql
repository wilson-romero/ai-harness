-- migrate: foreign keys off
-- The work folder's closed list of reasons grows (workspace-search D6): `pattern_invalid` (a
-- pattern of `glob` or `grep` outside its grammar or that does not compile), `pattern_too_slow`
-- (the matcher took longer than its time on one file and was killed) and `search_failed` (the
-- matcher did not start, did not answer or died). Number 016: 015 is `/undo`'s (#56). Only `glob` and `grep` end with them, so
-- `workspace_writes` (012) keeps its list. 014 is on `develop` already, so it is not edited.
-- SQLite cannot change a CHECK in place, so `workspace_events` is rebuilt with the same
-- columns and rows, as 014 did; nothing refers to it. The first line makes `migrate` run this
-- file with the foreign keys off and refuse it if a reference were broken afterwards.

CREATE TABLE workspace_events_016 (
    call_id     TEXT PRIMARY KEY REFERENCES tool_calls (call_id),
    code        TEXT NOT NULL CHECK (code IN
                ('ok', 'device_path', 'not_absolute', 'root_not_found', 'link',
                 'not_a_directory', 'harness_repo', 'data_dir', 'vault',
                 'code_run_root', 'home', 'filesystem_root', 'mount_point',
                 'workspace_changed', 'home_unknown', 'system_folder',
                 'too_large_to_check', 'empty_path', 'path_too_long', 'absolute',
                 'backslash', 'colon', 'forbidden_character', 'invisible_character',
                 'not_nfc', 'empty_component', 'dot_component', 'component_too_long',
                 'trailing_dot_or_space', 'reserved_name', 'not_found',
                 'name_not_exact', 'not_regular', 'hard_link', 'changed',
                 'outside_root', 'unreadable', 'denied_component', 'denied_name',
                 'credential_in_file', 'binary', 'too_large', 'offset_out_of_range',
                 'timeout', 'interrupted', 'pattern_invalid', 'pattern_too_slow',
                 'search_failed')),
    path_hmac   TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    created_at  TEXT NOT NULL
);

INSERT INTO workspace_events_016 (call_id, code, path_hmac, created_at)
    SELECT call_id, code, path_hmac, created_at FROM workspace_events;
DROP TABLE workspace_events;
ALTER TABLE workspace_events_016 RENAME TO workspace_events;
