# Daily health summary: 2026-01-13

**Status:** 🔴 Degraded · **New:** 2 · **Ongoing:** 3 · **Resolved:** 0 · **Targets:** 6

## Summary

_Narrative written by: stub (deterministic-template). Findings below are deterministic._

#### New since yesterday
- **upstream cloudco** [critical]: 2 related symptoms affecting storage-api: storage-api: 3 failure(s) during upstream incident 'Elevated storage latency in eu-west' (cloudco); storage-api: new error class 'timeout' (3x today).

#### Ongoing
- **auth-api** [warning] (since 2026-01-06): auth-api: fails around 03:00 UTC on 7 of the last 7 days.
- **legacy-portal** [warning]: legacy-portal: TLS certificate expires in 9 days.
- **search-api** [warning] (since 2026-01-10): search-api: median latency 510 ms vs baseline 199 ms (2.6x).

#### Suggested next actions
1. Treat the storage-api failures as caused upstream by cloudco ('Elevated storage latency in eu-west'); follow the incident, enable retries or failover, and prepare customer comms.
2. Trace the network path to storage-api (DNS, load balancer, upstream dependencies) around 04:00-06:59 UTC.
3. Look for scheduled work that runs near 03:00 UTC (cron jobs, backups, cert rotation, autoscaling) affecting auth-api.
4. Renew the TLS certificate for legacy-portal (9 days left) and check why automatic renewal has not run.
5. Compare changes to search-api since 2026-01-10 (deploys, config, traffic, dependency latency); check CPU and connection-pool saturation.

## New since yesterday

| Severity | Target | Pattern | Detail |
|---|---|---|---|
| 🔴 critical | `storage-api` | upstream correlation | storage-api: 3 failure(s) during upstream incident 'Elevated storage latency in eu-west' (cloudco) |
| 🟠 warning | `storage-api` | new error class | storage-api: new error class 'timeout' (3x today) |

## Ongoing

| Severity | Target | Pattern | Detail |
|---|---|---|---|
| 🟠 warning | `auth-api` | recurring flake | auth-api: fails around 03:00 UTC on 7 of the last 7 days |
| 🟠 warning | `legacy-portal` | cert expiry | legacy-portal: TLS certificate expires in 9 days |
| 🟠 warning | `search-api` | latency regression | search-api: median latency 510 ms vs baseline 199 ms (2.6x) |

## Checks

| Target | Checks | Failures | Availability | p50 ms | p95 ms | Cert days left |
|---|---|---|---|---|---|---|
| `auth-api` | 24 | 1 | 95.8% | 111.0 | 128.3 | 57.0 |
| `docs-site` | 24 | 0 | 100.0% | 64.7 | 72.4 | 37.0 |
| `legacy-portal` | 24 | 0 | 100.0% | 295.6 | 325.8 | 9.0 |
| `payments-api` | 24 | 0 | 100.0% | 119.0 | 140.7 | 67.0 |
| `search-api` | 24 | 0 | 100.0% | 509.7 | 589.7 | 47.0 |
| `storage-api` | 24 | 3 | 87.5% | 153.1 | 187.8 | 77.0 |

## Upstream status

- **cloudco**: major
  - Elevated storage latency in eu-west (impact major, resolved, started 2026-01-13T04:00:00+00:00)

<details><summary>Finding evidence (JSON)</summary>

```json
[
 {
  "type": "upstream_correlation",
  "target": "storage-api",
  "severity": "critical",
  "title": "storage-api: 3 failure(s) during upstream incident 'Elevated storage latency in eu-west' (cloudco)",
  "evidence": {
   "incident_id": "cc-2026-001",
   "incident_title": "Elevated storage latency in eu-west",
   "incident_impact": "major",
   "incident_status": "resolved",
   "incident_started": "2026-01-13T04:00:00+00:00",
   "failures_in_window": 3,
   "error_classes": {
    "timeout": 3
   },
   "incident_url": "https://status.cloudco.invalid/incidents/cc-2026-001"
  },
  "upstream": "cloudco",
  "status": "new",
  "key": "upstream_correlation:storage-api:cc-2026-001"
 },
 {
  "type": "new_error_class",
  "target": "storage-api",
  "severity": "warning",
  "title": "storage-api: new error class 'timeout' (3x today)",
  "evidence": {
   "error_class": "timeout",
   "count_today": 3,
   "first_seen": "2026-01-13",
   "hours_utc": [
    4,
    5,
    6
   ],
   "failure_rate_today": 0.125,
   "sample_detail": "timed out",
   "baseline_days": 7
  },
  "upstream": "cloudco",
  "status": "new",
  "key": "new_error_class:storage-api:timeout"
 },
 {
  "type": "recurring_flake",
  "target": "auth-api",
  "severity": "warning",
  "title": "auth-api: fails around 03:00 UTC on 7 of the last 7 days",
  "evidence": {
   "hour": 3,
   "days": [
    "2026-01-07",
    "2026-01-08",
    "2026-01-09",
    "2026-01-10",
    "2026-01-11",
    "2026-01-12",
    "2026-01-13"
   ],
   "error_classes": {
    "connection": 7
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
  "title": "legacy-portal: TLS certificate expires in 9 days",
  "evidence": {
   "days_left": 9.0,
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
  "title": "search-api: median latency 510 ms vs baseline 199 ms (2.6x)",
  "evidence": {
   "median_ms": 509.7,
   "baseline_median_ms": 199.3,
   "ratio": 2.56,
   "samples_today": 24,
   "baseline_samples": 96,
   "first_seen": "2026-01-10"
  },
  "upstream": null,
  "status": "ongoing",
  "key": "latency_regression:search-api:"
 }
]
```
</details>
