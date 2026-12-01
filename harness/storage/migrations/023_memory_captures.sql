-- memory-capture (design D10, D12). The switch of a session, kept with it like `recall`:
-- `capture` (`/capture on|off`): whether its completed turns are written to the vault. On for
-- every existing session and for a new one.
--
-- And one row per attempt to write the capture of a turn: its own identifier, the session,
-- the number it gave the turn, the local day (the bound per day counts these rows), the state
-- and the exact code from a closed list (`harness.capture_flow.CODES`). The vault path and the
-- bytes written are kept only as keyed hashes (HMAC-SHA-256 with the `mcp-args.key` key and
-- the domains `ai-harness/capture-path/v1` and `ai-harness/capture-content/v1`): no column holds
-- the person's message, the answer, a path or any text of the note. A capture never has a row
-- in `memory_notes`: the check of a preference (memory-recall D1) reads only that table.
-- Nothing existing changes.

ALTER TABLE sessions ADD COLUMN capture TEXT NOT NULL DEFAULT 'on'
    CHECK (capture IN ('on', 'off'));

CREATE TABLE memory_captures (
    capture_id    TEXT PRIMARY KEY CHECK (length(capture_id) = 20 AND capture_id GLOB 'cap-*'),
    session_id    TEXT NOT NULL REFERENCES sessions (session_id),
    turn          INTEGER NOT NULL CHECK (turn >= 1),
    day           TEXT NOT NULL CHECK (length(day) = 10),
    state         TEXT NOT NULL CHECK (state IN ('applied', 'refused', 'uncertain')),
    code          TEXT NOT NULL CHECK (code IN
                  ('ok', 'cap_session', 'cap_day', 'too_large', 'unsafe_target', 'conflict',
                   'write_failed', 'uncertain')),
    path_hmac     TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    content_hmac  TEXT CHECK (content_hmac IS NULL OR length(content_hmac) = 64),
    note_bytes    INTEGER CHECK (note_bytes IS NULL OR note_bytes >= 0),
    created_at    TEXT NOT NULL,
    CHECK ((state = 'applied') = (code = 'ok'))
);

CREATE INDEX memory_captures_session ON memory_captures (session_id, state);
CREATE INDEX memory_captures_day ON memory_captures (day, state);
