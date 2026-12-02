"""A hostile value reaches the database as data, never as SQL (local-persistence spec)."""

HOSTILE = "x'); DROP TABLE sessions; --"
TABLES = {
    "schema_migrations", "sessions", "requests", "messages", "audit_events", "request_context",
    "skill_runs", "skill_steps", "approvals", "tool_calls", "effect_sources",
    "plan_runs",  # code-mode slice 2
    "loop_runs", "loop_turns",  # code-mode A3
    "workspace_events", "workspace_consents",  # workspace-tools B1 and B2 (migration 011)
    "workspace_writes",  # workspace-write (migration 012)
    "workspace_undos",  # workspace-undo (migration 015)
    "workspace_runs",  # code-run (migration 018)
    "memory_notes",  # memory-remember (migration 019)
    "memory_reads",  # memory-recall cut B (migration 022)
    "memory_captures",  # memory-capture (migration 023)
    "memory_curations", "memory_curation_sources",  # memory-curator (migration 024)
}


async def test_a_hostile_session_name_is_stored_literally(conn, make_service):
    service = make_service()
    session = service.create_session(HOSTILE)
    await service.ask(str(session.session_id), HOSTILE)

    assert [s.name for s in service.list_sessions()] == [HOSTILE]
    assert [e.content for e in service.history(str(session.session_id))][0] == HOSTILE
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tables == TABLES
