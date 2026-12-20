"""Daily health summary in Markdown, plus the optional Slack post."""

from __future__ import annotations

import json
import os
import statistics
import urllib.request
from datetime import date
from typing import Any

from . import USER_AGENT
from .detect import DayAssessment
from .models import Finding
from .store import Store, day_bounds

SEV_ICON = {"critical": "🔴", "warning": "🟠", "info": "🔵"}


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


def target_stats(store: Store, d: date) -> list[dict[str, Any]]:
    by_target: dict[str, list] = {}
    for r in store.results_for_day(d):
        by_target.setdefault(r.target, []).append(r)
    out = []
    for target, rs in sorted(by_target.items()):
        lat = [r.latency_ms for r in rs if r.ok and r.latency_ms is not None]
        certs = [r.cert_days_left for r in rs if r.cert_days_left is not None]
        out.append({
            "target": target,
            "checks": len(rs),
            "failures": sum(not r.ok for r in rs),
            "availability_pct": round(100 * sum(r.ok for r in rs) / len(rs), 1),
            "p50_ms": round(statistics.median(lat), 1) if lat else None,
            "p95_ms": round(_pct(lat, 95), 1) if lat else None,
            "cert_days_left": round(min(certs), 1) if certs else None,
        })
    return out


def upstream_status(store: Store, d: date) -> list[dict[str, Any]]:
    start, end = day_bounds(d)
    latest = store.latest_feed_status(end)
    incidents = store.incidents_overlapping(start, end)
    feeds = sorted(set(latest) | {i.feed for i in incidents})
    return [{
        "feed": feed,
        "indicator": latest.get(feed, (None, None))[0],
        "fetch_error": latest.get(feed, (None, None))[1],
        "incidents": [{"title": i.title, "impact": i.impact, "status": i.status,
                       "started_at": i.started_at.isoformat(), "url": i.url}
                      for i in incidents if i.feed == feed],
    } for feed in feeds]


def _finding_rows(fs: list[Finding]) -> list[str]:
    if not fs:
        return ["_None._", ""]
    rows = ["| Severity | Target | Pattern | Detail |", "|---|---|---|---|"]
    for f in fs:
        rows.append(f"| {SEV_ICON.get(f.severity, '')} {f.severity} | `{f.target}` | "
                    f"{f.type.replace('_', ' ')} | {f.title.replace('|', '/')} |")
    return rows + [""]


def overall_status(a: DayAssessment) -> str:
    sev = {f.severity for f in a.all}
    if "critical" in sev:
        return "🔴 Degraded"
    if "warning" in sev:
        return "🟠 Needs attention"
    return "🟢 Healthy"


def render_markdown(a: DayAssessment, stats: list[dict[str, Any]],
                    upstream: list[dict[str, Any]], narrative: str, provenance: str) -> str:
    lines = [
        f"# Daily health summary: {a.day.isoformat()}",
        "",
        f"**Status:** {overall_status(a)} · **New:** {len(a.new)} · "
        f"**Ongoing:** {len(a.ongoing)} · **Resolved:** {len(a.resolved)} · "
        f"**Targets:** {len(stats)}",
        "",
        "## Summary",
        "",
        f"_Narrative written by: {provenance}. Findings below are deterministic._",
        "",
        narrative.replace("### ", "#### "),
        "",
        "## New since yesterday",
        "",
        *_finding_rows(a.new),
        "## Ongoing",
        "",
        *_finding_rows(a.ongoing),
    ]
    if a.resolved:
        lines += ["## Resolved since yesterday", ""]
        lines += [f"- ✅ {f.title}" for f in a.resolved] + [""]
    lines += ["## Checks", "",
              "| Target | Checks | Failures | Availability | p50 ms | p95 ms | Cert days left |",
              "|---|---|---|---|---|---|---|"]
    for s in stats:
        lines.append(f"| `{s['target']}` | {s['checks']} | {s['failures']} | "
                     f"{s['availability_pct']}% | {s['p50_ms'] if s['p50_ms'] is not None else '–'} | "
                     f"{s['p95_ms'] if s['p95_ms'] is not None else '–'} | "
                     f"{s['cert_days_left'] if s['cert_days_left'] is not None else '–'} |")
    lines += ["", "## Upstream status", ""]
    if not upstream:
        lines.append("_No status feeds configured._")
    for u in upstream:
        state = u["indicator"] or ("fetch failed: " + u["fetch_error"] if u["fetch_error"] else "n/a")
        lines.append(f"- **{u['feed']}**: {state}")
        for i in u["incidents"]:
            lines.append(f"  - {i['title']} (impact {i['impact']}, {i['status']}, "
                         f"started {i['started_at']})")
    lines += ["", "<details><summary>Finding evidence (JSON)</summary>", "", "```json",
              json.dumps([f.to_dict() for f in a.all], indent=1, default=str), "```",
              "</details>", ""]
    return "\n".join(lines)


def post_to_slack(a: DayAssessment, webhook_url: str | None = None) -> bool:
    """Post a short digest to a Slack incoming webhook. Disabled unless the URL env var is set."""
    url = webhook_url or os.getenv("RELMON_SLACK_WEBHOOK_URL")
    if not url:
        return False
    text_lines = [f"*Daily health summary {a.day}*: {overall_status(a)} "
                  f"({len(a.new)} new, {len(a.ongoing)} ongoing, {len(a.resolved)} resolved)"]
    text_lines += [f"• NEW {SEV_ICON.get(f.severity, '')} {f.title}" for f in a.new[:10]]
    text_lines += [f"• ongoing: {f.title}" for f in a.ongoing[:5]]
    req = urllib.request.Request(
        url, data=json.dumps({"text": "\n".join(text_lines)}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
        return 200 <= resp.status < 300
