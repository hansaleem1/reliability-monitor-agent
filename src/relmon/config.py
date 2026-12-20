"""Monitor configuration: endpoints, status feeds and detection thresholds, loaded from YAML."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Assertion:
    """A response-body assertion. Exactly one of the fields is used."""

    contains: str | None = None
    regex: str | None = None
    json_path: str | None = None  # dotted path, e.g. "status.indicator"
    equals: Any = None  # used with json_path; None means "path must exist"

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Assertion:
        unknown = set(d) - {"contains", "regex", "json_path", "equals"}
        if unknown:
            raise ValueError(f"unknown assertion keys: {sorted(unknown)}")
        return cls(**d)


@dataclass
class Endpoint:
    name: str
    url: str
    method: str = "GET"
    expect_status: list[int] = field(default_factory=lambda: [200])
    timeout_s: float = 10.0
    latency_budget_ms: float | None = None
    assertions: list[Assertion] = field(default_factory=list)
    check_tls: bool = True
    upstream: str | None = None  # name of a status feed this endpoint depends on

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Endpoint:
        d = dict(d)
        expect = d.pop("expect_status", [200])
        if isinstance(expect, int):
            expect = [expect]
        assertions = [Assertion.from_dict(a) for a in d.pop("assertions", []) or []]
        return cls(expect_status=list(expect), assertions=assertions, **d)


@dataclass
class StatusFeed:
    name: str
    url: str
    kind: str = "statuspage"  # "statuspage" (Atlassian JSON) or "rss"
    timeout_s: float = 10.0

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StatusFeed:
        feed = cls(**d)
        if feed.kind not in {"statuspage", "rss"}:
            raise ValueError(f"feed {feed.name}: kind must be 'statuspage' or 'rss'")
        return feed


@dataclass
class Thresholds:
    baseline_days: int = 7
    min_baseline_days: int = 3
    new_error_min_occurrences: int = 2
    latency_ratio: float = 1.5
    latency_min_delta_ms: float = 50.0
    latency_min_samples: int = 3
    flake_min_days: int = 3
    flake_max_day_failure_rate: float = 0.25  # days worse than this are outages, not flakes
    flake_min_samples_per_day: int = 4  # below this, a day cannot be judged an outage
    cert_warn_days: int = 14
    correlation_slack_minutes: int = 30

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> Thresholds:
        return cls(**(d or {}))


@dataclass
class Config:
    endpoints: list[Endpoint]
    feeds: list[StatusFeed] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=Thresholds)
    samples_per_run: int = 1

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Config:
        endpoints = [Endpoint.from_dict(e) for e in d.get("endpoints", []) or []]
        names = [e.name for e in endpoints]
        if len(names) != len(set(names)):
            raise ValueError("endpoint names must be unique")
        feeds = [StatusFeed.from_dict(f) for f in d.get("feeds", []) or []]
        feed_names = {f.name for f in feeds}
        for e in endpoints:
            if e.upstream and e.upstream not in feed_names:
                raise ValueError(f"endpoint {e.name}: upstream '{e.upstream}' is not a configured feed")
        return cls(
            endpoints=endpoints,
            feeds=feeds,
            thresholds=Thresholds.from_dict(d.get("thresholds")),
            samples_per_run=int(d.get("samples_per_run", 1)),
        )


def load_config(path: str | Path) -> Config:
    with open(path, encoding="utf-8") as fh:
        return Config.from_dict(yaml.safe_load(fh) or {})
