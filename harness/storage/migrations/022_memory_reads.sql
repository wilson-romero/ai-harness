-- memory-recall, cut B (design D13, revised). Every call of `memory.search` and `memory.read`
-- (the model's reads of the second memory) leaves its `tool_calls` row (server `memory`,
-- operation `read`) and here the exact code of its outcome, from a closed list
-- (`harness.memory.tools.CODES`), with the reader's reason when it did not read a note
-- (`harness.memory.paths.SKIP_REASONS`), the number of results or lines it returned and how
-- many credentials it withheld or redacted. The vault path is kept only as a keyed hash
-- (HMAC-SHA-256 with the `mcp-args.key` key and the domain `ai-harness/memory-read-path/v1`):
-- no column holds a search term, a path, a name or any text of a note. Nothing existing
-- changes.

CREATE TABLE memory_reads (
    call_id     TEXT PRIMARY KEY REFERENCES tool_calls (call_id),
    code        TEXT NOT NULL CHECK (code IN
                ('ok', 'bad_arguments', 'unsafe_path', 'denied_name', 'not_found',
                 'skipped', 'offset_out_of_range', 'timeout', 'interrupted', 'prefs_off',
                 'recall_off')),
    skip        TEXT CHECK (skip IS NULL OR skip IN
                ('hidden', 'archive', 'link', 'hard-link', 'not-regular', 'not-markdown',
                 'too-large', 'outside-root', 'unreadable', 'changed')),
    path_hmac   TEXT CHECK (path_hmac IS NULL OR length(path_hmac) = 64),
    results     INTEGER CHECK (results IS NULL OR results >= 0),
    redactions  INTEGER CHECK (redactions IS NULL OR redactions >= 0),
    created_at  TEXT NOT NULL,
    CHECK (skip IS NULL OR code = 'skipped')
);
