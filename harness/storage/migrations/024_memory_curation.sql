-- memory-curator (design D3, D6, D11). The record of the curator without a model, kept
-- without text like `memory_captures` (migration 023).
--
-- `memory_curations`: one row per thing the curator does or tries: a pass (`run`, the single
-- curator of this data directory while it is `running`), a session digest (`digest`), a line
-- of recent context (`context`), the archive of a capture (`archive`), a lesson of
-- `/curate distill` (`lesson`) and a `/forget` (`forget`). Each has its own identifier
-- (`cur-` + 16 hex), its session (none for a pass; a lesson's is that of its one source
-- digest, and none for a lesson refused before it had one), its state and the exact code of its
-- outcome from a closed list, the local day (the bound of digests per day counts these rows),
-- and the vault path and bytes written only as keyed hashes (HMAC-SHA-256 with the
-- `mcp-args.key` key and the domains `ai-harness/curation-path/v1` and
-- `ai-harness/curation-content/v1`): no column holds a path, a name or any text of a note.
-- A row is first `pending` (code `pending`) and takes its outcome after the write, as a
-- capture's row does.
--
-- `memory_curation_sources`: which captures of the harness each digest comes from (the
-- provenance a digest also names in its `## Fuentes`).
--
-- `memory_captures.archived`: where a capture is in its rotation (D6): `no` (in its capture
-- folder), `linked` (its archive name exists, the old one not removed yet), `yes`,
-- `changed_outside` (its bytes no longer match its row: never moved) or `missing`.
--
-- Slice D1 only creates these; nothing writes them yet. Nothing existing changes: every
-- capture starts `no`.

CREATE TABLE memory_curations (
    curation_id   TEXT PRIMARY KEY CHECK (length(curation_id) = 20
                  AND curation_id GLOB 'cur-[0-9a-f]*' AND substr(curation_id, 5) NOT GLOB '*[^0-9a-f]*'),
    kind          TEXT NOT NULL CHECK (kind IN
                  ('run', 'digest', 'context', 'archive', 'lesson', 'forget')),
    session_id    TEXT REFERENCES sessions (session_id)
                  CHECK (session_id IS NULL OR session_id GLOB
                  '[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]-[0-9a-f][0-9a-f][0-9a-f][0-9a-f]-[0-9a-f][0-9a-f][0-9a-f][0-9a-f]-[0-9a-f][0-9a-f][0-9a-f][0-9a-f]-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'),
    state         TEXT NOT NULL CHECK (state IN
                  ('running', 'pending', 'applied', 'refused', 'uncertain')),
    code          TEXT NOT NULL CHECK (code IN
                  ('running', 'pending', 'ok', 'busy', 'unsafe_target', 'conflict',
                   'conflict_context', 'write_failed', 'changed_outside', 'missing', 'too_large',
                   'cap_day', 'format', 'evidence', 'credential', 'declined', 'lost',
                   'uncertain')),
    path_hmac     TEXT CHECK (path_hmac IS NULL
                  OR (length(path_hmac) = 64 AND path_hmac NOT GLOB '*[^0-9a-f]*')),
    content_hmac  TEXT CHECK (content_hmac IS NULL
                  OR (length(content_hmac) = 64 AND content_hmac NOT GLOB '*[^0-9a-f]*')),
    note_bytes    INTEGER CHECK (note_bytes IS NULL OR note_bytes >= 0),
    day           TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
    -- Exactly what `utc_now()` writes (`datetime.isoformat()` in UTC: the microseconds are
    -- left out when they are zero), nothing after it (review of #79, item 8).
    created_at    TEXT NOT NULL CHECK (created_at GLOB
                  '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]+00:00'
                  OR created_at GLOB
                  '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]+00:00'),
    updated_at    TEXT NOT NULL CHECK (updated_at GLOB
                  '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]+00:00'
                  OR updated_at GLOB
                  '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]+00:00'),
    -- A pass has no session; a digest, a line of context, an archive and a `/forget` have
    -- the session of what they are about. A lesson written or about to be (`pending`,
    -- `applied`) has the session of the ONE digest it was distilled from (its `source`, D16);
    -- a lesson `refused` or `uncertain` may have none: an answer off the format, an uncertain
    -- distill turn or a `source` that is not a digest sent has no source digest (second
    -- review of #79, item 1). Only a pass is ever `running`.
    CHECK (CASE kind
           WHEN 'run' THEN session_id IS NULL
           WHEN 'lesson' THEN session_id IS NOT NULL OR state IN ('refused', 'uncertain')
           ELSE session_id IS NOT NULL END),
    CHECK (state <> 'running' OR kind = 'run'),
    CHECK ((state = 'applied') = (code = 'ok')),
    CHECK ((state = 'pending') = (code = 'pending')),
    CHECK ((state = 'running') = (code = 'running'))
);

CREATE INDEX memory_curations_session ON memory_curations (session_id, kind, state);
CREATE INDEX memory_curations_day ON memory_curations (day, kind, state);

CREATE TABLE memory_curation_sources (
    curation_id   TEXT NOT NULL REFERENCES memory_curations (curation_id),
    capture_id    TEXT NOT NULL REFERENCES memory_captures (capture_id),
    PRIMARY KEY (curation_id, capture_id)
);

CREATE INDEX memory_curation_sources_capture ON memory_curation_sources (capture_id);

ALTER TABLE memory_captures ADD COLUMN archived TEXT NOT NULL DEFAULT 'no'
    CHECK (archived IN ('no', 'linked', 'yes', 'changed_outside', 'missing'));
