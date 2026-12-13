"""usage-stats: counts of what reached each provider, from the rows already stored."""

import dataclasses
import json
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid7

import pytest

from harness import cli, usage
from harness.shell.compact import SHORT, Compactor
from harness.storage.database import open_database, transaction
from tests.shell_support import CountingProvider, ScriptedTerminal, make_conversation

BOGOTA = timezone(timedelta(hours=-5))
NOW = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)  # 12:00 local
HMAC = "0" * 64


def _session(conn, provider: str) -> str:
    sid = str(uuid7())
    with transaction(conn):
        conn.execute(
            "INSERT INTO sessions (session_id, name, provider, status, created_at, updated_at)"
            " VALUES (?, 'synthetic', ?, 'active', ?, ?)",
            (sid, provider, NOW.isoformat(), NOW.isoformat()))
    return sid


def _request(conn, sid: str, at: datetime, status: str = "completed", *, left: bool = True,
             sent: str | None = "hola", received: str | None = None) -> str:
    rid = str(uuid7())
    with transaction(conn):
        conn.execute("INSERT INTO requests (request_id, session_id, status, started_at)"
                     " VALUES (?, ?, ?, ?)", (rid, sid, status, at.isoformat()))
        if left:
            conn.execute("INSERT INTO audit_events (event_id, session_id, request_id, event_type,"
                         " outcome, actor, created_at) VALUES (?, ?, ?, 'request.status',"
                         " 'running', 'cli', ?)", (str(uuid7()), sid, rid, at.isoformat()))
        for role, content in (("user", sent), ("assistant", received)):
            if content is not None or role == "user":
                conn.execute("INSERT INTO messages (message_id, session_id, request_id, role,"
                             " content, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                             (str(uuid7()), sid, rid, role, content, at.isoformat()))
    return rid


def _loop(conn, sid: str, provider: str, at: datetime, turns: list[int]) -> None:
    loop_id = str(uuid7())
    with transaction(conn):
        conn.execute("INSERT INTO loop_runs (loop_id, session_id, provider, max_turns, turns,"
                     " corrections, status, stop_reason, created_at) VALUES (?, ?, ?, 5, ?, 0,"
                     " 'completed', 'answer', ?)",
                     (loop_id, sid, provider, len(turns), at.isoformat()))
    for n, size in enumerate(turns, start=1):
        rid = _request(conn, sid, at + timedelta(seconds=n), sent=None)
        with transaction(conn):
            conn.execute("INSERT INTO loop_turns (loop_id, turn, request_id, kind, sent_bytes,"
                         " sent_hmac, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (loop_id, n, rid, "question" if n == 1 else "results", size, HMAC,
                          at.isoformat()))


@pytest.fixture
def two_days(conn):
    """Yesterday and today on copilot_web, and Mock use that must stay apart."""
    real = _session(conn, "copilot_web")
    mock = _session(conn, "mock")
    yesterday = NOW - timedelta(days=1)
    _loop(conn, real, "copilot_web", yesterday, [2048, 1024, 1024])
    _loop(conn, real, "copilot_web", yesterday + timedelta(hours=1), [1024, 1024])
    _loop(conn, real, "copilot_web", NOW - timedelta(hours=2), [3072, 1024])
    _request(conn, real, NOW - timedelta(hours=1), sent="x" * 512)  # a plain `ask`
    _request(conn, real, NOW - timedelta(minutes=30), "uncertain", left=False)  # up to
    _request(conn, real, NOW - timedelta(minutes=20), "timeout", left=False)  # never left
    _request(conn, real, NOW - timedelta(minutes=10), "failed", left=False)  # never left
    for n in range(5):
        _request(conn, mock, NOW - timedelta(minutes=n + 1), received="respuesta")
    return conn


def test_counts_by_day_and_provider_and_the_mock_apart(two_days):
    found = usage.collect(two_days, now=NOW, tz=BOGOTA)
    real = found.providers["copilot_web"]
    assert (real.today.messages, real.today.maybe, real.today.total) == (3, 1, 4)
    assert real.today.questions == 3  # one loop, the plain ask, the uncertain one
    assert real.today.sent_bytes == 3072 + 1024 + 512 + 4
    assert (real.today.failed, real.today.timeout, real.today.uncertain) == (1, 1, 1)
    assert not real.today.received_known  # Copilot's answers are never stored
    yesterday = real.days[(NOW - timedelta(days=1)).astimezone(BOGOTA).date()]
    assert (yesterday.total, yesterday.questions, yesterday.sent_bytes) == (5, 2, 6144)
    mock = found.providers["mock"]
    assert mock.today.total == 5 and mock.today.received_known
    assert real.highest() == ((NOW - timedelta(days=1)).astimezone(BOGOTA).date(), 5)


def test_the_last_24_hours_cross_the_local_midnight(conn):
    real = _session(conn, "copilot_web")
    _request(conn, real, NOW - timedelta(hours=20))  # yesterday, local date
    _request(conn, real, NOW - timedelta(hours=30))  # out of the window
    found = usage.collect(conn, now=NOW, tz=BOGOTA).providers["copilot_web"]
    assert found.today.total == 0
    assert found.last_24h.total == 1


def test_limit_set_and_unknown(two_days, monkeypatch):
    found = usage.collect(two_days, limit=5, now=NOW, tz=BOGOTA)
    text = usage.render(found)
    assert "quota: used 4 of 5 (80%)" in text
    assert text.count("quota:") == 1  # never for the Mock
    unknown = usage.render(usage.collect(two_days, now=NOW, tz=BOGOTA))
    assert "limit: unknown; the highest day so far: 5 messages (2026-12-08)" in unknown
    assert usage.daily_limit({usage.LIMIT_ENV: "60"}) == 60
    assert usage.daily_limit({usage.LIMIT_ENV: "lots"}) is None


def test_stats_never_print_message_text(two_days):
    text = usage.render(usage.collect(two_days, now=NOW, tz=BOGOTA))
    assert "hola" not in text and "respuesta" not in text and "xxx" not in text
    assert "up to 4 messages (1 not known to have left)" in text
    assert "UTC-05:00" in text


def test_cli_stats_json(data_dir, monkeypatch, capsys):
    conn = open_database(data_dir)
    try:
        real = _session(conn, "copilot_web")
        _request(conn, real, datetime.now(UTC) - timedelta(minutes=1))
    finally:
        conn.close()
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data_dir))
    monkeypatch.setenv(usage.LIMIT_ENV, "60")
    monkeypatch.setenv("HARNESS_CONFIG_DIR", str(data_dir / "config"))
    assert cli.main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["limit"] == 60
    assert data["providers"]["copilot_web"]["quota"] == {"used": 1, "limit": 60, "percent": 2}
    assert len(data["providers"]["copilot_web"]["last_7_days"]) == 7


def test_the_footer_gains_today():
    c = Compactor(today=lambda provider: "today 14 of 60" if provider == "copilot_web" else "")
    c.start_turn(100)
    end = c.harness("loop 0193: completed (answer) after 3 send(s) to copilot_web", now=114)
    assert end.how == SHORT
    assert end.short == "copilot_web · 3 sends · 14 s · today 14 of 60"


async def test_status_and_stats_in_the_conversation(conn, data_dir):
    terminal = ScriptedTerminal(["hola", "/status", "/stats", "/exit"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal)
    await conversation.run()
    assert "today: 1 messages to mock, 1 questions" in terminal.shown
    assert any(line.startswith("mock (test provider") for line in terminal.shown)
    assert conversation._panel().today == "today: 1 messages to mock, 1 questions"


async def test_a_timeout_says_how_many_were_sent_today(conn, data_dir):
    provider = CountingProvider()
    provider.hang = True
    terminal = ScriptedTerminal(["hola", "/exit"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, timeout_s=0.2)
    await conversation.run()
    assert ('today you have sent 1 messages to mock; if the page shows a limit notice, that '
            'is your daily limit: run "ai-harness stats"') in terminal.shown


async def test_the_warning_past_80_percent_is_said_once(conn, data_dir):
    terminal = ScriptedTerminal(["uno", "dos", "/exit"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal,
                                           environ={usage.LIMIT_ENV: "1"})
    conversation._deps = dataclasses.replace(conversation._deps, provider_name="copilot_web")
    real = _session(conn, "copilot_web")
    _request(conn, real, datetime.now(UTC))
    conversation._quota_warning()
    conversation._quota_warning()
    warnings = [line for line in terminal.shown if line.startswith("warning: today")]
    assert warnings == ['warning: today 1 of 1 messages to copilot_web (100%); "/stats" '
                        'shows the details']


def test_the_settings_file_fills_the_limit(tmp_path):
    from harness import settings_file

    path = tmp_path / "settings.toml"
    path.write_text("daily_message_limit = 60\n", encoding="utf-8")
    values = settings_file.read_settings(path)
    assert values == {"daily_message_limit": "60"}
    assert settings_file.missing_from_env({}, values) == {usage.LIMIT_ENV: "60"}
