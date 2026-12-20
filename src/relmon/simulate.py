"""Simulation mode: 14 days of hourly synthetic history with planted incidents.

The generator is seeded, so the history (and therefore the eval) is fully deterministic.
Each planted incident lists the findings a correct detector should raise and on which day,
which is the ground truth for ``monitor eval``.
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .config import Config, Endpoint, StatusFeed, Thresholds
from .models import CheckResult, FeedIncident
from .store import Store

SIM_DAYS = 14
SIM_START = date(2026, 1, 1)

# target -> (typical latency ms, jitter ms, cert days left on day 0, upstream feed)
TARGETS = {
    "payments-api": (120, 15, 80, None),
    "search-api": (200, 25, 60, None),
    "auth-api": (90, 10, 70, None),
    "storage-api": (150, 20, 90, "cloudco"),
    "legacy-portal": (300, 40, 22, None),
    "docs-site": (60, 8, 50, None),
}


@dataclass
class Expected:
    type: str
    target: str
    day: int  # simulated day index (0-based) the finding should first appear on
    tolerance_days: int = 1


@dataclass
class PlantedIncident:
    id: str
    description: str
    expected: list[Expected] = field(default_factory=list)
    summary_keywords: list[str] = field(default_factory=list)  # one must appear in the summary


INCIDENTS = [
    PlantedIncident(
        "INC-1", "payments-api returns HTTP 503 for three hours on day 8 (bad deploy)",
        [Expected("new_error_class", "payments-api", 8)], ["503", "5xx", "http_5xx"]),
    PlantedIncident(
        "INC-2", "search-api median latency rises 2.5x from day 9 onward (index regression)",
        [Expected("latency_regression", "search-api", 9)], ["latency"]),
    PlantedIncident(
        "INC-3", "auth-api fails with connection resets at 03:00 UTC every night from day 5",
        [Expected("recurring_flake", "auth-api", 7)], ["03:00", "recurring", "flake"]),
    PlantedIncident(
        "INC-4", "legacy-portal TLS certificate crosses the 14-day warning on day 8",
        [Expected("cert_expiry", "legacy-portal", 8)], ["certificate", "cert"]),
    PlantedIncident(
        "INC-5", "upstream 'cloudco' incident 04:00-07:00 on day 12 causes storage-api timeouts",
        [Expected("upstream_correlation", "storage-api", 12),
         Expected("new_error_class", "storage-api", 12)], ["cloudco", "upstream"]),
    PlantedIncident(
        "INC-6", "docs-site full-day outage (HTTP 502 all day) on day 10: one finding, not 24 flakes",
        [Expected("new_error_class", "docs-site", 10)], ["5xx", "502", "outage"]),
]

# Decoys that must NOT produce findings (they count against precision if they do):
# - auth-api latency creeps up 20% from day 4 (below the 1.5x regression ratio);
# - isolated one-off blips listed in NOISE below.


def sim_config() -> Config:
    """Config matching the simulated targets (no real network access is ever made)."""
    endpoints = [Endpoint(name=t, url=f"https://{t}.sim.invalid/health", upstream=up)
                 for t, (_, _, _, up) in TARGETS.items()]
    return Config(endpoints=endpoints,
                  feeds=[StatusFeed(name="cloudco", url="https://status.cloudco.invalid/api/v2/summary.json")],
                  thresholds=Thresholds())


def _result(ts: datetime, target: str, rng: random.Random, day: int) -> CheckResult:
    base, jitter, cert0, _ = TARGETS[target]
    latency = max(5.0, rng.gauss(base, jitter))
    cert = cert0 - day - ts.hour / 24
    ok, status, err, detail = True, 200, None, ""

    if target == "auth-api" and day >= 4:  # decoy: +20% latency, below threshold
        latency *= 1.2
    if target == "docs-site" and day == 10:  # INC-6
        ok, status, err, detail = False, 502, "http_5xx", "status 502, expected [200]"
    if target == "search-api" and day >= 9:  # INC-2
        latency *= 2.5
    if target == "payments-api" and day == 8 and 14 <= ts.hour <= 16:  # INC-1
        ok, status, err, detail = False, 503, "http_5xx", "status 503, expected [200]"
    if target == "auth-api" and day >= 5 and ts.hour == 3:  # INC-3
        ok, status, err, detail = False, None, "connection", "Connection reset by peer"
    if target == "storage-api" and day == 12 and 4 <= ts.hour <= 6:  # INC-5
        ok, status, err, detail = False, None, "timeout", "timed out"
        latency = 10000.0
    return CheckResult(ts, target, ok, status, round(latency, 1), err, round(cert, 2), detail)


# Isolated one-off blips that a good detector must NOT report (precision test).
NOISE = [
    (2, 11, "docs-site", "connection"),
    (6, 19, "payments-api", "timeout"),
    (10, 2, "search-api", "http_5xx"),
    (11, 22, "docs-site", "timeout"),
]


def generate(db_path: str | Path, seed: int = 7) -> dict:
    """Write the simulated history to ``db_path`` (replaced) and return the ground truth."""
    path = Path(db_path)
    if path.exists():
        path.unlink()
    rng = random.Random(seed)
    results: list[CheckResult] = []
    for day in range(SIM_DAYS):
        d = SIM_START + timedelta(days=day)
        for hour in range(24):
            for target in TARGETS:
                ts = datetime(d.year, d.month, d.day, hour, rng.randint(0, 4), tzinfo=UTC)
                results.append(_result(ts, target, rng, day))
    noise = {(day, hour, target): err for day, hour, target, err in NOISE}
    for r in results:
        err = noise.get(((r.ts.date() - SIM_START).days, r.ts.hour, r.target))
        if err:
            r.ok, r.status_code, r.error_class, r.detail = False, None, err, "noise blip"

    incident_day = SIM_START + timedelta(days=12)
    cloudco = FeedIncident(
        feed="cloudco", incident_id="cc-2026-001", title="Elevated storage latency in eu-west",
        status="resolved", impact="major",
        started_at=datetime.combine(incident_day, datetime.min.time(), UTC) + timedelta(hours=4),
        resolved_at=datetime.combine(incident_day, datetime.min.time(), UTC) + timedelta(hours=7),
        url="https://status.cloudco.invalid/incidents/cc-2026-001")
    with Store(path) as store:
        store.add_results(results)
        store.upsert_incidents([cloudco], cloudco.resolved_at)
        for day in range(SIM_DAYS):
            ts = datetime.combine(SIM_START + timedelta(days=day), datetime.min.time(), UTC)
            ts += timedelta(hours=23)
            store.add_feed_status(ts, "cloudco", "major" if day == 12 else "none")
    return ground_truth()


def ground_truth() -> dict:
    return {
        "start": SIM_START.isoformat(),
        "days": SIM_DAYS,
        "incidents": [asdict(i) for i in INCIDENTS],
        "noise": [{"day": d, "hour": h, "target": t, "error_class": e} for d, h, t, e in NOISE],
    }


def write_ground_truth(path: str | Path) -> None:
    Path(path).write_text(json.dumps(ground_truth(), indent=2), encoding="utf-8")
