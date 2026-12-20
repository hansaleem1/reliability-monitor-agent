"""Glue: run the configured checks, store them, then assess a day and write its report."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from .checks import check_endpoint, fetch_feed
from .config import Config
from .detect import DayAssessment, assess
from .models import CheckResult
from .report import render_markdown, target_stats, upstream_status
from .store import Store
from .summarize import build_facts, summarize


def run_checks(cfg: Config, store: Store, pause_s: float = 1.0) -> list[CheckResult]:
    """One polite pass: each endpoint ``samples_per_run`` times, each feed once."""
    results: list[CheckResult] = []
    for i in range(max(1, cfg.samples_per_run)):
        if i:
            time.sleep(pause_s)
        for ep in cfg.endpoints:
            results.append(check_endpoint(ep))
    store.add_results(results)
    now = datetime.now(UTC)
    for feed in cfg.feeds:
        try:
            indicator, incidents = fetch_feed(feed)
            store.upsert_incidents(incidents, now)
            store.add_feed_status(now, feed.name, indicator)
        except Exception as exc:  # noqa: BLE001 - a broken feed is reported, not fatal
            store.add_feed_status(now, feed.name, None, str(exc)[:200])
    return results


@dataclass
class DayReport:
    assessment: DayAssessment
    markdown: str
    narrative: str
    provenance: str


def build_report(store: Store, cfg: Config, day: date, provider) -> DayReport:
    upstream_of = {e.name: e.upstream for e in cfg.endpoints if e.upstream}
    a = assess(store, day, cfg.thresholds, upstream_of)
    stats = target_stats(store, day)
    upstream = upstream_status(store, day)
    facts = build_facts(a, stats, upstream)
    narrative, provenance = summarize(provider, facts)
    md = render_markdown(a, stats, upstream, narrative, provenance)
    return DayReport(a, md, narrative, provenance)


def write_report(report: DayReport, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{report.assessment.day.isoformat()}.md"
    path.write_text(report.markdown, encoding="utf-8")
    (out / "latest.md").write_text(report.markdown, encoding="utf-8")
    return path
