"""Deterministic anomaly detection over the stored history.

Every detector is a pure function of the SQLite history and the thresholds, so the same history
always yields the same findings. The LLM never decides *whether* something is wrong; it only
writes the narrative around findings produced here.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import Thresholds
from .models import CheckResult, FeedIncident, Finding
from .store import Store, day_bounds

FAILURE_CLASSES_CRITICAL = {"http_5xx", "timeout", "connection", "dns", "tls"}


@dataclass
class DayView:
    """All results for one day, indexed by target."""

    day: date
    by_target: dict[str, list[CheckResult]] = field(default_factory=dict)


class History:
    """Read-through cache over the store, one day at a time."""

    def __init__(self, store: Store):
        self.store = store
        self._days: dict[date, DayView] = {}

    def day(self, d: date) -> DayView:
        if d not in self._days:
            view = DayView(d)
            for r in self.store.results_for_day(d):
                view.by_target.setdefault(r.target, []).append(r)
            self._days[d] = view
        return self._days[d]

    def target_day(self, target: str, d: date) -> list[CheckResult]:
        return self.day(d).by_target.get(target, [])


def _window(end: date, days: int) -> list[date]:
    """The ``days`` calendar days strictly before ``end``, oldest first."""
    return [end - timedelta(days=i) for i in range(days, 0, -1)]


# --------------------------------------------------------------------------- new error class

def detect_new_error_classes(h: History, target: str, d: date, th: Thresholds) -> list[Finding]:
    today = h.target_day(target, d)
    counts = Counter(r.error_class for r in today if not r.ok and r.error_class)
    findings = []
    for cls, n in sorted(counts.items()):
        if n < th.new_error_min_occurrences:
            continue
        # Walk back to the onset of this run of the error class, so that an error that keeps
        # happening stays "the same finding" instead of polluting its own baseline.
        onset = d
        for _ in range(30):
            prev = onset - timedelta(days=1)
            if any(r.error_class == cls for r in h.target_day(target, prev)):
                onset = prev
            else:
                break
        baseline_days = [x for x in _window(onset, th.baseline_days) if h.target_day(target, x)]
        if len(baseline_days) < th.min_baseline_days:
            continue
        if any(r.error_class == cls for x in baseline_days for r in h.target_day(target, x)):
            continue
        fail_rate = sum(not r.ok for r in today) / len(today)
        hours = sorted({r.ts.hour for r in today if r.error_class == cls})
        sample = next(r.detail for r in today if r.error_class == cls)
        findings.append(Finding(
            type="new_error_class",
            target=target,
            severity="critical" if cls in FAILURE_CLASSES_CRITICAL and fail_rate >= 0.5
            else "warning",
            title=f"{target}: new error class '{cls}' ({n}x today)",
            evidence={"error_class": cls, "count_today": n, "first_seen": onset.isoformat(),
                      "hours_utc": hours, "failure_rate_today": round(fail_rate, 3),
                      "sample_detail": sample, "baseline_days": len(baseline_days)},
        ))
    return findings


# --------------------------------------------------------------------------- latency regression

class LatencyModel:
    """Per-target daily medians with a baseline that ignores already-regressed days."""

    def __init__(self, h: History, target: str, th: Thresholds):
        self.h, self.target, self.th = h, target, th
        self._regressed: dict[date, bool] = {}

    def samples(self, d: date) -> list[float]:
        return [r.latency_ms for r in self.h.target_day(self.target, d)
                if r.ok and r.latency_ms is not None]

    def baseline(self, d: date) -> tuple[float | None, int]:
        pool: list[float] = []
        for x in _window(d, self.th.baseline_days):
            if not self.regressed(x):
                pool.extend(self.samples(x))
        if len(pool) < self.th.latency_min_samples:
            return None, len(pool)
        return statistics.median(pool), len(pool)

    def regressed(self, d: date) -> bool:
        if d not in self._regressed:
            self._regressed[d] = False  # guard against recursion on sparse data
            today = self.samples(d)
            base, _ = self.baseline(d) if today else (None, 0)
            if today and base:
                med = statistics.median(today)
                self._regressed[d] = (med >= base * self.th.latency_ratio
                                      and med - base >= self.th.latency_min_delta_ms)
        return self._regressed[d]


def detect_latency_regression(h: History, target: str, d: date, th: Thresholds) -> list[Finding]:
    model = LatencyModel(h, target, th)
    if not model.regressed(d):
        return []
    today = model.samples(d)
    base, n_base = model.baseline(d)
    med = statistics.median(today)
    onset = d
    for _ in range(30):
        prev = onset - timedelta(days=1)
        if model.samples(prev) and model.regressed(prev):
            onset = prev
        else:
            break
    ratio = med / base
    return [Finding(
        type="latency_regression",
        target=target,
        severity="critical" if ratio >= 3 else "warning",
        title=f"{target}: median latency {med:.0f} ms vs baseline {base:.0f} ms ({ratio:.1f}x)",
        evidence={"median_ms": round(med, 1), "baseline_median_ms": round(base, 1),
                  "ratio": round(ratio, 2), "samples_today": len(today),
                  "baseline_samples": n_base, "first_seen": onset.isoformat()},
    )]


# --------------------------------------------------------------------------- recurring flake

def detect_recurring_flakes(h: History, target: str, d: date, th: Thresholds) -> list[Finding]:
    days = _window(d + timedelta(days=1), th.baseline_days)  # includes d
    days_by_hour: dict[int, set[date]] = defaultdict(set)
    classes_by_hour: dict[int, Counter] = defaultdict(Counter)
    for x in days:
        results = h.target_day(target, x)
        if not results:
            continue
        failures = [r for r in results if not r.ok]
        if (len(results) >= th.flake_min_samples_per_day
                and len(failures) / len(results) > th.flake_max_day_failure_rate):
            continue  # an outage day, not a flake
        for r in failures:
            days_by_hour[r.ts.hour].add(x)
            classes_by_hour[r.ts.hour][r.error_class or "unknown"] += 1
    findings = []
    for hour, hit_days in sorted(days_by_hour.items()):
        if len(hit_days) < th.flake_min_days:
            continue
        onset = min(hit_days)  # extend back past the window while the same hour kept failing
        for _ in range(60):
            prev = onset - timedelta(days=1)
            if any(not r.ok and r.ts.hour == hour for r in h.target_day(target, prev)):
                onset = prev
            else:
                break
        findings.append(Finding(
            type="recurring_flake",
            target=target,
            severity="warning",
            title=f"{target}: fails around {hour:02d}:00 UTC on {len(hit_days)} of the last "
                  f"{th.baseline_days} days",
            evidence={"hour": hour, "days": sorted(x.isoformat() for x in hit_days),
                      "error_classes": dict(classes_by_hour[hour]),
                      "first_seen": onset.isoformat()},
        ))
    return findings


# --------------------------------------------------------------------------- cert expiry

def detect_cert_expiry(h: History, target: str, d: date, th: Thresholds) -> list[Finding]:
    certs = [r for r in h.target_day(target, d) if r.cert_days_left is not None]
    if not certs:
        return []
    latest = max(certs, key=lambda r: r.ts)
    left = latest.cert_days_left
    if left > th.cert_warn_days:
        return []
    return [Finding(
        type="cert_expiry",
        target=target,
        severity="critical" if left <= 3 else "warning",
        title=f"{target}: TLS certificate expires in {left:.0f} days"
        if left > 0 else f"{target}: TLS certificate has expired",
        evidence={"days_left": round(left, 1), "warn_days": th.cert_warn_days},
    )]


# --------------------------------------------------------------------------- upstream correlation

def detect_upstream_correlation(h: History, d: date, th: Thresholds,
                                upstream_of: dict[str, str],
                                incidents: list[FeedIncident]) -> list[Finding]:
    day_start, day_end = day_bounds(d)
    slack = timedelta(minutes=th.correlation_slack_minutes)
    findings = []
    for inc in incidents:
        start = inc.started_at - slack
        end = (inc.resolved_at or day_end) + slack
        for target, feed in sorted(upstream_of.items()):
            if feed != inc.feed:
                continue
            hits = [r for r in h.target_day(target, d) if not r.ok and start <= r.ts <= end]
            if not hits:
                continue
            findings.append(Finding(
                type="upstream_correlation",
                target=target,
                upstream=inc.feed,
                severity="critical" if inc.impact in {"major", "critical"} else "warning",
                title=f"{target}: {len(hits)} failure(s) during upstream incident "
                      f"'{inc.title}' ({inc.feed})",
                evidence={"incident_id": inc.incident_id, "incident_title": inc.title,
                          "incident_impact": inc.impact, "incident_status": inc.status,
                          "incident_started": inc.started_at.isoformat(),
                          "failures_in_window": len(hits),
                          "error_classes": dict(Counter(r.error_class for r in hits)),
                          "incident_url": inc.url},
            ))
    return findings


# --------------------------------------------------------------------------- orchestration

def detect_day(store: Store, d: date, th: Thresholds,
               upstream_of: dict[str, str] | None = None,
               history: History | None = None) -> list[Finding]:
    """All findings for day ``d`` (UTC), sorted by severity then target."""
    h = history or History(store)
    upstream_of = upstream_of or {}
    targets = sorted(set(store.targets()) | set(h.day(d).by_target))
    findings: list[Finding] = []
    for t in targets:
        if not h.target_day(t, d):
            continue
        findings += detect_new_error_classes(h, t, d, th)
        findings += detect_latency_regression(h, t, d, th)
        findings += detect_recurring_flakes(h, t, d, th)
        findings += detect_cert_expiry(h, t, d, th)
    incidents = store.incidents_overlapping(*day_bounds(d))
    findings += detect_upstream_correlation(h, d, th, upstream_of, incidents)
    for f in findings:
        f.upstream = f.upstream or upstream_of.get(f.target)
    rank = {"critical": 0, "warning": 1, "info": 2}
    return sorted(findings, key=lambda f: (rank.get(f.severity, 3), f.target, f.type))


@dataclass
class DayAssessment:
    day: date
    new: list[Finding]
    ongoing: list[Finding]
    resolved: list[Finding]

    @property
    def all(self) -> list[Finding]:
        return self.new + self.ongoing


def assess(store: Store, d: date, th: Thresholds,
           upstream_of: dict[str, str] | None = None) -> DayAssessment:
    """Findings for ``d`` split into new since yesterday, ongoing, and resolved."""
    h = History(store)
    today = detect_day(store, d, th, upstream_of, h)
    yesterday = detect_day(store, d - timedelta(days=1), th, upstream_of, h)
    y_keys = {f.key for f in yesterday}
    t_keys = {f.key for f in today}
    new, ongoing = [], []
    for f in today:
        f.status = "ongoing" if f.key in y_keys else "new"
        (ongoing if f.status == "ongoing" else new).append(f)
    resolved = [f for f in yesterday if f.key not in t_keys]
    for f in resolved:
        f.status = "resolved"
    return DayAssessment(d, new, ongoing, resolved)
