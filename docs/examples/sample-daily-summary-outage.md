# Daily health summary: 2026-01-11

**Status:** 🔴 Degraded · **New:** 1 · **Ongoing:** 3 · **Resolved:** 0 · **Targets:** 6

## Summary

_Narrative written by: stub (deterministic-template). Findings below are deterministic._

#### New since yesterday
- **docs-site** [critical]: docs-site: new error class 'http_5xx' (24x today).

#### Ongoing
- **auth-api** [warning] (since 2026-01-06): auth-api: fails around 03:00 UTC on 6 of the last 7 days.
- **legacy-portal** [warning]: legacy-portal: TLS certificate expires in 11 days.
- **search-api** [warning] (since 2026-01-10): search-api: median latency 499 ms vs baseline 200 ms (2.5x).

#### Suggested next actions
1. Check docs-site server logs and recent deploys around 00:00-23:59 UTC; roll back if a release lines up.
2. Look for scheduled work that runs near 03:00 UTC (cron jobs, backups, cert rotation, autoscaling) affecting auth-api.
3. Renew the TLS certificate for legacy-portal (11 days left) and check why automatic renewal has not run.
4. Compare changes to search-api since 2026-01-10 (deploys, config, traffic, dependency latency); check CPU and connection-pool saturation.

## New since yesterday

| Severity | Target | Pattern | Detail |
|---|---|---|---|
| 🔴 critical | `docs-site` | new error class | docs-site: new error class 'http_5xx' (24x today) |

## Ongoing

| Severity | Target | Pattern | Detail |
|---|---|---|---|
| 🟠 warning | `auth-api` | recurring flake | auth-api: fails around 03:00 UTC on 6 of the last 7 days |
| 🟠 warning | `legacy-portal` | cert expiry | legacy-portal: TLS certificate expires in 11 days |
| 🟠 warning | `search-api` | latency regression | search-api: median latency 499 ms vs baseline 200 ms (2.5x) |

## Checks

| Target | Checks | Failures | Availability | p50 ms | p95 ms | Cert days left |
|---|---|---|---|---|---|---|
| `auth-api` | 24 | 1 | 95.8% | 114.4 | 122.5 | 59.0 |
| `docs-site` | 24 | 24 | 0.0% | – | – | 39.0 |
| `legacy-portal` | 24 | 0 | 100.0% | 292.5 | 354.5 | 11.0 |
| `payments-api` | 24 | 0 | 100.0% | 118.9 | 140.3 | 69.0 |
| `search-api` | 24 | 1 | 95.8% | 498.6 | 614.1 | 49.0 |
| `storage-api` | 24 | 0 | 100.0% | 145.8 | 183.2 | 79.0 |

## Upstream status

- **cloudco**: none

<details><summary>Finding evidence (JSON)</summary>

```json
[
 {
  "type": "new_error_class",
  "target": "docs-site",
  "severity": "critical",
  "title": "docs-site: new error class 'http_5xx' (24x today)",
  "evidence": {
   "error_class": "http_5xx",
   "count_today": 24,
   "first_seen": "2026-01-11",
   "hours_utc": [
    0,
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23
   ],
   "failure_rate_today": 1.0,
   "sample_detail": "status 502, expected [200]",
   "baseline_days": 7
  },
  "upstream": null,
  "status": "new",
  "key": "new_error_class:docs-site:http_5xx"
 },
 {
  "type": "recurring_flake",
  "target": "auth-api",
  "severity": "warning",
  "title": "auth-api: fails around 03:00 UTC on 6 of the last 7 days",
  "evidence": {
   "hour": 3,
   "days": [
    "2026-01-06",
    "2026-01-07",
    "2026-01-08",
    "2026-01-09",
    "2026-01-10",
    "2026-01-11"
   ],
   "error_classes": {
    "connection": 6
   },
   "first_seen": "2026-01-06"
  },
  "upstream": null,
  "status": "ongoing",
  "key": "recurring_flake:auth-api:03h"
 },
 {
  "type": "cert_expiry",
  "target": "legacy-portal",
  "severity": "warning",
  "title": "legacy-portal: TLS certificate expires in 11 days",
  "evidence": {
   "days_left": 11.0,
   "warn_days": 14
  },
  "upstream": null,
  "status": "ongoing",
  "key": "cert_expiry:legacy-portal:"
 },
 {
  "type": "latency_regression",
  "target": "search-api",
  "severity": "warning",
  "title": "search-api: median latency 499 ms vs baseline 200 ms (2.5x)",
  "evidence": {
   "median_ms": 498.6,
   "baseline_median_ms": 199.6,
   "ratio": 2.5,
   "samples_today": 23,
   "baseline_samples": 144,
   "first_seen": "2026-01-10"
  },
  "upstream": null,
  "status": "ongoing",
  "key": "latency_regression:search-api:"
 }
]
```
</details>
