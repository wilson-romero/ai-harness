-- migrate: foreign keys off
-- The work folder's closed list of reasons grows (bugfix/windows-parity-5): `home_unknown`
-- (the environment names no home folder, so the rule that protects it cannot be checked),
-- `system_folder` (the folder is or contains one of the operating system's) and
-- `too_large_to_check` (the search for a second path to the protected folders reached its
-- bound). 011 is on `develop` already, so it is not edited: a database that applied it keeps
-- working. SQLite cannot change a CHECK in place, so `workspace_events` is rebuilt with the
-- same columns and rows; nothing refers to it. The first line makes `migrate` run this file
-- with the foreign keys off and refuse it if a reference were broken afterwards.

CREATE TABLE workspace_events_014 (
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
                 'timeout', 'interrupted')),
    path_hmac   TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    created_at  TEXT NOT NULL
);

INSERT INTO workspace_events_014 (call_id, code, path_hmac, created_at)
    SELECT call_id, code, path_hmac, created_at FROM workspace_events;
DROP TABLE workspace_events;
ALTER TABLE workspace_events_014 RENAME TO workspace_events;
