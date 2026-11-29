-- The output style of a session (change loop-prompt-economy, design D6).
--
-- How much of its own work the conversation shows: `concise`, `normal` or `explain`. Display
-- only: it never changes what is sent, recorded or hashed. NULL (every existing session, and
-- a new one until `/output` sets it) means the default: HARNESS_OUTPUT, else `concise`.
-- Numbered 017: it follows 016 (workspace-search, already in develop). The runner applies each
-- missing version on its own, so a database at 015 or at 016 takes it the same way.
ALTER TABLE sessions ADD COLUMN output_style TEXT
    CHECK (output_style IN ('concise', 'normal', 'explain'));
