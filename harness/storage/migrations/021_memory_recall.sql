-- migrate: foreign keys off
-- memory-recall, cut A (design D8, D13). Two switches of a session, kept with it like
-- `output_style`: `recall` (everything of the vault towards the provider: preferences, start
-- block, project block, the memory line) and `prefs` (the section of the owner's preferences
-- only). Both are on for every existing session and for a new one.
--
-- And the part of the memory each provenance row of a request belongs to: `preference`,
-- `start` or `project` (what 002 recorded, so every existing row is `project`). SQLite cannot
-- change a primary key in place, so `request_context` is rebuilt with the same rows and the
-- part in its key: one note may go in two parts of one request (the index of the start block
-- and a note of the project block share a folder). Nothing refers to the table; the first line
-- makes `migrate` run this file with the foreign keys off and check the references afterwards.
-- No column holds text of a note: path, hash, bytes and whether it was cut, as in 002.

ALTER TABLE sessions ADD COLUMN recall TEXT NOT NULL DEFAULT 'on'
    CHECK (recall IN ('on', 'off'));
ALTER TABLE sessions ADD COLUMN prefs TEXT NOT NULL DEFAULT 'on'
    CHECK (prefs IN ('on', 'off'));

CREATE TABLE request_context_021 (
    request_id  TEXT NOT NULL REFERENCES requests (request_id),
    part        TEXT NOT NULL DEFAULT 'project'
                CHECK (part IN ('preference', 'start', 'project')),
    note_path   TEXT NOT NULL,
    sha256      TEXT NOT NULL CHECK (length(sha256) = 64),
    bytes       INTEGER NOT NULL CHECK (bytes >= 0),
    truncated   INTEGER NOT NULL CHECK (truncated IN (0, 1)),
    PRIMARY KEY (request_id, part, note_path)
);

INSERT INTO request_context_021 (request_id, part, note_path, sha256, bytes, truncated)
    SELECT request_id, 'project', note_path, sha256, bytes, truncated FROM request_context;
DROP TABLE request_context;
ALTER TABLE request_context_021 RENAME TO request_context;
