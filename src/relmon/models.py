"""Plain data records shared by checks, storage, detection and reporting."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

# Error classes are deliberately coarse so that "a new error class" is meaningful.
ERROR_CLASSES = (
    "http_4xx",
    "http_5xx",
    "unexpected_status",
    "timeout",
    "dns",
    "tls",
    "connection",
    "assertion_failed",
    "latency_budget",
)


@dataclass
class CheckResult:
    ts: datetime  # UTC, timezone-aware
    target: str
    ok: bool
    status_code: int | None = None
    latency_ms: float | None = None
    error_class: str | None = None  # one of ERROR_CLASSES, None when ok
    cert_days_left: float | None = None
    detail: str = ""


@dataclass
class FeedIncident:
    feed: str
    incident_id: str
    title: str
    status: str  # investigating / identified / monitoring / resolved / unknown
    impact: str  # none / minor / major / critical / unknown
    started_at: datetime
    resolved_at: datetime | None = None
    url: str = ""


@dataclass
class Finding:
    """One detected pattern. ``key`` identifies "the same problem" across days."""

    type: str  # new_error_class | latency_regression | recurring_flake | cert_expiry | upstream_correlation
    target: str
    severity: str  # info | warning | critical
    title: str
    evidence: dict[str, Any] = field(default_factory=dict)
    upstream: str | None = None
    status: str = "new"  # new | ongoing (set by detect.classify)

    @property
    def key(self) -> str:
        if "incident_id" in self.evidence:
            sub = str(self.evidence["incident_id"])
        elif "error_class" in self.evidence:
            sub = str(self.evidence["error_class"])
        elif "hour" in self.evidence:
            sub = f"{int(self.evidence['hour']):02d}h"
        else:
            sub = ""
        return f"{self.type}:{self.target}:{sub}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        return d
