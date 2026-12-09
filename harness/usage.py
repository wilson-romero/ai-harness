"""How much was sent to each provider: counts and sizes only, never a message's text.

Everything is computed from what the database already holds; nothing new is recorded.

A request "reached the provider" when its prompt left the harness: the service records the
`request.status running` audit event at that moment (`on_sent`), so a request with that event,
or one that completed, is counted for sure. A request that ended `uncertain` without that event
may or may not have left: it is counted too, and the total is then said as "up to N". A request
that failed or timed out before that event never left and is not counted.

Days are the local dates of this computer's clock; the provider's own day may start at another
hour, so the last 24 hours are shown as well. The Mock is always its own provider, never added
to a real one.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo

LIMIT_ENV = "HARNESS_DAILY_MESSAGE_LIMIT"
SYNTHETIC = frozenset({"mock"})  # providers whose use never counts against a quota
WARN_SHARE = 0.8
DAYS = 7


@dataclass
class Bucket:
    messages: int = 0  # reached the provider for sure
    maybe: int = 0  # ended uncertain before the harness saw it leave: counted, "up to"
    questions: int = 0
    sent_bytes: int = 0
    received_bytes: int = 0
    received_known: bool = False  # whether any answer's size is stored
    failed: int = 0
    timeout: int = 0
    uncertain: int = 0
    reads: int = 0
    writes: int = 0
    runs: int = 0
    approvals: int = 0

    @property
    def total(self) -> int:
        return self.messages + self.maybe


@dataclass
class ProviderUsage:
    today: Bucket = field(default_factory=Bucket)
    last_24h: Bucket = field(default_factory=Bucket)
    days: dict[date, Bucket] = field(default_factory=dict)
    per_day: dict[date, int] = field(default_factory=dict)  # every day ever: messages

    def highest(self) -> tuple[date, int] | None:
        if not self.per_day:
            return None
        day = max(self.per_day, key=lambda d: (self.per_day[d], d))
        return day, self.per_day[day]


@dataclass
class Usage:
    today: date
    tz_label: str
    limit: int | None
    providers: dict[str, ProviderUsage]


def daily_limit(environ: Mapping[str, str]) -> int | None:
    """The daily message limit the person set, or None (unset or not a positive number)."""
    raw = (environ.get(LIMIT_ENV) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def _tz_label(now: datetime) -> str:
    offset = now.utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours:02d}:{rest:02d}"


def collect(conn: sqlite3.Connection, *, limit: int | None = None,
            now: datetime | None = None, tz: tzinfo | None = None) -> Usage:
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    local_now = now_utc.astimezone(tz) if tz is not None else now_utc.astimezone()
    zone = local_now.tzinfo
    today = local_now.date()
    since_24h = now_utc - timedelta(hours=24)
    week = {today - timedelta(days=n) for n in range(DAYS)}
    providers: dict[str, ProviderUsage] = {}

    def at(raw: str) -> tuple[datetime, date]:
        moment = datetime.fromisoformat(raw)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment, moment.astimezone(zone).date()

    def buckets(provider: str, raw: str) -> list[Bucket]:
        usage = providers.setdefault(provider, ProviderUsage())
        moment, day = at(raw)
        found = []
        if day == today:
            found.append(usage.today)
        if since_24h <= moment <= now_utc:
            found.append(usage.last_24h)
        if day in week:
            found.append(usage.days.setdefault(day, Bucket()))
        return found

    left = {row[0] for row in conn.execute(
        "SELECT DISTINCT request_id FROM audit_events"
        " WHERE event_type = 'request.status' AND outcome = 'running'")}
    rows = conn.execute(
        "SELECT r.request_id, r.status, r.started_at,"
        " COALESCE(lr.provider, s.provider) AS provider, lt.loop_id,"
        " COALESCE(lt.sent_bytes, m.sent) AS sent, m.received"
        " FROM requests r JOIN sessions s ON s.session_id = r.session_id"
        " LEFT JOIN loop_turns lt ON lt.request_id = r.request_id"
        " LEFT JOIN loop_runs lr ON lr.loop_id = lt.loop_id"
        " LEFT JOIN (SELECT request_id,"
        "   SUM(CASE WHEN role = 'user' THEN length(CAST(content AS BLOB)) END) AS sent,"
        "   SUM(CASE WHEN role = 'assistant' THEN length(CAST(content AS BLOB)) END) AS received"
        "   FROM messages GROUP BY request_id) m ON m.request_id = r.request_id"
    ).fetchall()
    for request_id, status, started, provider, loop_id, sent, received in rows:
        sure = status == "completed" or request_id in left
        maybe = not sure and status == "uncertain"
        if sure or maybe:
            _, day = at(started)
            usage = providers.setdefault(provider, ProviderUsage())
            usage.per_day[day] = usage.per_day.get(day, 0) + 1
        for bucket in buckets(provider, started):
            if sure:
                bucket.messages += 1
            elif maybe:
                bucket.maybe += 1
            if (sure or maybe) and loop_id is None:
                bucket.questions += 1  # a question asked outside a loop
            if sure or maybe:
                bucket.sent_bytes += sent or 0
            if received is not None:
                bucket.received_bytes += received
                bucket.received_known = True
            if status in ("failed", "timeout", "uncertain"):
                setattr(bucket, status, getattr(bucket, status) + 1)
    for provider, created in conn.execute(
            "SELECT provider, created_at FROM loop_runs WHERE turns >= 1"):
        for bucket in buckets(provider, created):
            bucket.questions += 1
    for provider, created, kind in conn.execute(
            "SELECT COALESCE(sw.provider, sp.provider), t.created_at,"
            " CASE WHEN w.call_id IS NOT NULL THEN 'runs'"
            "      WHEN t.operation = 'write' THEN 'writes' ELSE 'reads' END"
            " FROM tool_calls t"
            " LEFT JOIN plan_runs p ON p.plan_id = t.plan_id"
            " LEFT JOIN sessions sp ON sp.session_id = p.session_id"
            " LEFT JOIN workspace_runs w ON w.call_id = t.call_id"
            " LEFT JOIN sessions sw ON sw.session_id = w.session_id"
            " WHERE t.decision = 'allowed'"):
        if provider is None:
            continue  # a call outside any question: no provider to put it under
        for bucket in buckets(provider, created):
            setattr(bucket, kind, getattr(bucket, kind) + 1)
    for provider, created in conn.execute(
            "SELECT s.provider, p.created_at FROM plan_runs p"
            " JOIN sessions s ON s.session_id = p.session_id"
            " WHERE p.means IS NULL OR p.means <> 'rule'"
            " UNION ALL SELECT s.provider, t.created_at FROM workspace_writes w"
            " JOIN tool_calls t ON t.call_id = w.call_id"
            " JOIN plan_runs p ON p.plan_id = t.plan_id"
            " JOIN sessions s ON s.session_id = p.session_id WHERE w.approval <> 'not_asked'"
            " UNION ALL SELECT s.provider, w.created_at FROM workspace_runs w"
            " JOIN sessions s ON s.session_id = w.session_id WHERE w.approval <> 'not_asked'"):
        for bucket in buckets(provider, created):
            bucket.approvals += 1
    return Usage(today, _tz_label(local_now), limit, providers)


def today_count(conn: sqlite3.Connection, provider: str, *,
                now: datetime | None = None, tz: tzinfo | None = None) -> tuple[int, int]:
    """(messages, questions) sent to `provider` today (local date); messages include those
    that may have left."""
    usage = collect(conn, now=now, tz=tz).providers.get(provider)
    if usage is None:
        return 0, 0
    return usage.today.total, usage.today.questions


def counts_toward_limit(provider: str) -> bool:
    return provider not in SYNTHETIC


# -- words -----------------------------------------------------------------------------------


def _kb(size: int) -> str:
    return f"{size / 1024:.1f} KB"


def _messages(bucket: Bucket) -> str:
    if bucket.maybe:
        return f"up to {bucket.total} messages ({bucket.maybe} not known to have left)"
    return f"{bucket.total} messages"


def quota_words(used: int, limit: int | None, highest: tuple[date, int] | None) -> str:
    if limit is not None:
        return f"quota: used {used} of {limit} ({round(100 * used / limit)}%)"
    best = f"{highest[1]} messages ({highest[0].isoformat()})" if highest else "0 messages"
    return f"limit: unknown; the highest day so far: {best}"


def status_line(conn: sqlite3.Connection, provider: str, limit: int | None) -> str:
    """`today: N messages to copilot_web, Q questions` (with `of LIMIT` when set)."""
    used, questions = today_count(conn, provider)
    of = f" of {limit}" if limit is not None and counts_toward_limit(provider) else ""
    return f"today: {used}{of} messages to {provider}, {questions} questions"


def limit_hint(conn: sqlite3.Connection, provider: str) -> str:
    """The line added to a request that ended as timeout or uncertain."""
    used, _ = today_count(conn, provider)
    return (f"today you have sent {used} messages to {provider}; if the page shows a limit "
            f"notice, that is your daily limit: run \"ai-harness stats\"")


def render(usage: Usage) -> str:
    lines = [f"dates: this computer's clock ({usage.tz_label}); the provider's day may reset "
             "at another hour, so the last 24 hours are shown too"]
    if not usage.providers:
        lines.append("nothing sent yet")
    names = sorted(usage.providers, key=lambda n: (n in SYNTHETIC, n))
    for name in names:
        info = usage.providers[name]
        t = info.today
        per = f"{t.total / t.questions:.1f}" if t.questions else "-"
        received = _kb(t.received_bytes) if t.received_known else "not stored"
        lines += [
            "",
            name + (" (test provider, not counted in any limit)" if name in SYNTHETIC else ""),
            f"  today {usage.today.isoformat()}:",
            f"    {_messages(t)}",
            f"    {t.questions} questions, {per} messages per question",
            f"    {_kb(t.sent_bytes)} sent, received: {received}",
            f"    {t.failed} failed, {t.timeout} timeout, {t.uncertain} uncertain",
            f"    tool steps: {t.reads} reads, {t.writes} writes, {t.runs} runs",
            f"    {t.approvals} approvals asked",
            f"  last 24 hours: {_messages(info.last_24h)}, {info.last_24h.questions} questions,"
            f" {_kb(info.last_24h.sent_bytes)} sent",
        ]
        if counts_toward_limit(name):
            lines.append("  " + quota_words(t.total, usage.limit, info.highest()))
        lines.append("  last 7 days:")
        for n in range(DAYS):
            day = usage.today - timedelta(days=n)
            b = info.days.get(day, Bucket())
            up = "up to " if b.maybe else ""
            lines.append(f"    {day.isoformat()}  {up}{b.total} messages, {b.questions} "
                         f"questions, {_kb(b.sent_bytes)}")
    return "\n".join(lines)


def as_json(usage: Usage) -> dict[str, object]:
    def bucket(b: Bucket) -> dict[str, object]:
        data = asdict(b)
        data["total"] = b.total
        if not b.received_known:
            data["received_bytes"] = None
        del data["received_known"]
        return data

    providers: dict[str, object] = {}
    for name, info in usage.providers.items():
        highest = info.highest()
        entry: dict[str, object] = {
            "counts_toward_limit": counts_toward_limit(name),
            "today": bucket(info.today),
            "last_24_hours": bucket(info.last_24h),
            "last_7_days": [
                {"date": (day := usage.today - timedelta(days=n)).isoformat(),
                 **bucket(info.days.get(day, Bucket()))}
                for n in range(DAYS)],
            "highest_day": ({"date": highest[0].isoformat(), "messages": highest[1]}
                            if highest else None),
        }
        if counts_toward_limit(name) and usage.limit is not None:
            entry["quota"] = {"used": info.today.total, "limit": usage.limit,
                              "percent": round(100 * info.today.total / usage.limit)}
        providers[name] = entry
    return {"today": usage.today.isoformat(), "timezone": usage.tz_label,
            "limit": usage.limit, "providers": providers}
