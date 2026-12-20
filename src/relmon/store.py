"""SQLite history of check results and upstream incidents."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from .models import CheckResult, FeedIncident

SCHEMA = """
CREATE TABLE IF NOT EXISTS check_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    target TEXT NOT NULL,
    ok INTEGER NOT NULL,
    status_code INTEGER,
    latency_ms REAL,
    error_class TEXT,
    cert_days_left REAL,
    detail TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_results_ts ON check_results(ts);
CREATE INDEX IF NOT EXISTS idx_results_target_ts ON check_results(target, ts);
CREATE TABLE IF NOT EXISTS feed_incidents (
    feed TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    title TEXT,
    status TEXT,
    impact TEXT,
    started_at TEXT NOT NULL,
    resolved_at TEXT,
    url TEXT,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (feed, incident_id)
);
CREATE TABLE IF NOT EXISTS feed_status (
    ts TEXT NOT NULL,
    feed TEXT NOT NULL,
    indicator TEXT,
    error TEXT
);
"""


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ writes
    def add_results(self, results: Iterable[CheckResult]) -> None:
        self.conn.executemany(
            "INSERT INTO check_results (ts, target, ok, status_code, latency_ms, error_class,"
            " cert_days_left, detail) VALUES (?,?,?,?,?,?,?,?)",
            [(_iso(r.ts), r.target, int(r.ok), r.status_code, r.latency_ms, r.error_class,
              r.cert_days_left, r.detail) for r in results],
        )
        self.conn.commit()

    def upsert_incidents(self, incidents: Iterable[FeedIncident], seen_at: datetime) -> None:
        self.conn.executemany(
            "INSERT INTO feed_incidents (feed, incident_id, title, status, impact, started_at,"
            " resolved_at, url, last_seen) VALUES (?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(feed, incident_id) DO UPDATE SET title=excluded.title,"
            " status=excluded.status, impact=excluded.impact,"
            " resolved_at=COALESCE(excluded.resolved_at, feed_incidents.resolved_at),"
            " url=excluded.url, last_seen=excluded.last_seen",
            [(i.feed, i.incident_id, i.title, i.status, i.impact, _iso(i.started_at),
              _iso(i.resolved_at) if i.resolved_at else None, i.url, _iso(seen_at))
             for i in incidents],
        )
        self.conn.commit()

    def add_feed_status(self, ts: datetime, feed: str, indicator: str | None,
                        error: str | None = None) -> None:
        self.conn.execute("INSERT INTO feed_status VALUES (?,?,?,?)",
                          (_iso(ts), feed, indicator, error))
        self.conn.commit()

    # ------------------------------------------------------------------ reads
    def results_between(self, start: datetime, end: datetime,
                        target: str | None = None) -> list[CheckResult]:
        sql = "SELECT * FROM check_results WHERE ts >= ? AND ts < ?"
        args: list = [_iso(start), _iso(end)]
        if target:
            sql += " AND target = ?"
            args.append(target)
        rows = self.conn.execute(sql + " ORDER BY ts", args).fetchall()
        return [CheckResult(_dt(r["ts"]), r["target"], bool(r["ok"]), r["status_code"],
                            r["latency_ms"], r["error_class"], r["cert_days_left"],
                            r["detail"] or "") for r in rows]

    def results_for_day(self, day: date) -> list[CheckResult]:
        return self.results_between(*day_bounds(day))

    def incidents_overlapping(self, start: datetime, end: datetime) -> list[FeedIncident]:
        rows = self.conn.execute(
            "SELECT * FROM feed_incidents WHERE started_at < ?"
            " AND (resolved_at IS NULL OR resolved_at >= ?) ORDER BY started_at",
            (_iso(end), _iso(start)),
        ).fetchall()
        return [FeedIncident(r["feed"], r["incident_id"], r["title"], r["status"], r["impact"],
                             _dt(r["started_at"]), _dt(r["resolved_at"]), r["url"] or "")
                for r in rows]

    def latest_feed_status(self, before: datetime) -> dict[str, tuple[str | None, str | None]]:
        rows = self.conn.execute(
            "SELECT feed, indicator, error FROM feed_status f WHERE ts = ("
            " SELECT MAX(ts) FROM feed_status g WHERE g.feed = f.feed AND g.ts < ?)",
            (_iso(before),),
        ).fetchall()
        return {r["feed"]: (r["indicator"], r["error"]) for r in rows}

    def days_with_data(self) -> list[date]:
        rows = self.conn.execute(
            "SELECT DISTINCT substr(ts, 1, 10) AS d FROM check_results ORDER BY d").fetchall()
        return [date.fromisoformat(r["d"]) for r in rows]

    def targets(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT target FROM check_results ORDER BY target")]
