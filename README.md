# reliability-monitor-agent

[![CI](https://github.com/hansaleem1/reliability-monitor-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/hansaleem1/reliability-monitor-agent/actions/workflows/ci.yml)
[![Nightly monitor](https://github.com/hansaleem1/reliability-monitor-agent/actions/workflows/nightly.yml/badge.svg)](https://github.com/hansaleem1/reliability-monitor-agent/actions/workflows/nightly.yml)

A scheduled reliability monitor that finds problems **before a customer reports them**. Every
night it checks a list of endpoints and public status pages, stores the results in SQLite,
compares today with a rolling baseline, and writes a daily health summary in Markdown that keeps
**"new since yesterday"** apart from **"ongoing"**. An LLM writes the narrative and suggests next
actions; the decision about *what is wrong* is always made by deterministic code.

It runs fully offline with no API key (a deterministic stub provider), so tests, the eval and the
nightly job work without secrets.

## The problem

Support teams usually learn about reliability problems from tickets. By then the customer has
already hit the problem, and the useful context (when it started, whether an upstream provider was
having an incident, whether it happens every night at 03:00) has to be rebuilt by hand. Raw
uptime alerts do not help much either: they fire on every blip and say nothing about what changed.

This project automates the first hour of a support investigation:

| Question a support engineer asks | How the monitor answers it |
|---|---|
| Is this new, or has it been happening all week? | Each finding is labelled **new** or **ongoing** against yesterday, with a `first_seen` date. |
| Is it us or an upstream provider? | Failures inside an upstream incident window (Atlassian Statuspage JSON or RSS) become an `upstream_correlation` finding. |
| Is it a real change or noise? | Rolling 7-day baselines; single blips are ignored; outage days are not counted as flakes. |
| What should I do first? | Findings are grouped by shared cause and ordered by severity, with suggested next actions. |

## What it detects

| Pattern | Rule (all thresholds in the config) |
|---|---|
| `new_error_class` | An error class (`http_5xx`, `timeout`, `tls`, `assertion_failed`, …) seen at least *N* times today that never appeared in the 7 days before its onset. |
| `latency_regression` | Today's median latency ≥ 1.5× the baseline median **and** ≥ 50 ms slower. Regressed days are left out of the baseline, so a lasting regression stays flagged instead of becoming "normal". |
| `recurring_flake` | Failures in the same UTC hour on ≥ 3 of the last 7 days, not counting outage days. |
| `cert_expiry` | TLS certificate expires within 14 days (critical within 3). |
| `upstream_correlation` | Local failures during an upstream status-page incident (± 30 min) for an endpoint that declares `upstream:`. |

Checks per endpoint: HTTP status, latency (with an optional latency budget), TLS certificate
expiry, and response-body assertions (`contains`, `regex`, `json_path` with optional `equals`).

## Architecture

```mermaid
flowchart LR
    subgraph Schedule
        GA[GitHub Actions cron<br/>03:17 UTC] --> RUN
        CRON[local cron / launchd] --> RUN
    end
    RUN[monitor run] --> CHK[checks.py<br/>HTTP, latency, TLS, assertions]
    RUN --> FEED[status feeds<br/>Statuspage JSON / RSS]
    CHK --> DB[(SQLite history)]
    FEED --> DB
    DB --> DET[detect.py<br/>rolling baselines,<br/>new vs ongoing]
    DET --> FACTS[facts JSON]
    FACTS --> LLM{provider adapter<br/>OpenAI / Mistral / Anthropic<br/>or offline stub}
    LLM --> VAL[validate headings<br/>fallback to stub]
    VAL --> MD[daily Markdown report]
    MD --> ART[Actions artifact +<br/>job summary]
    MD -.optional.-> PAGES[GitHub Pages]
    MD -.optional.-> SLACK[Slack webhook]
    SIM[monitor simulate<br/>14 days, planted incidents] --> DB
    SIM --> EVAL[monitor eval<br/>precision / recall / summary]
```

Design choices:

- **The LLM never decides whether something is wrong.** Detectors are pure functions of the
  history, so the same data always gives the same findings and they can be unit-tested. The model
  only receives the findings as JSON and writes the narrative, groups related symptoms and
  proposes actions.
- **LLM output is validated.** If the reply lacks the required sections (or the call fails), the
  report falls back to the deterministic stub narrative and says so in the report.
- **Standard library for network calls** (`urllib`, `ssl`, `sqlite3`). Runtime dependencies are
  just `typer` and `pyyaml`.
- **Polite by default.** The default config makes one request per endpoint per night, one TLS
  handshake per HTTPS endpoint and one request per status feed. The User-Agent names only the
  project: `reliability-monitor-agent/0.1.0 (+https://github.com/hansaleem1/reliability-monitor-agent)`.

## Quickstart

```bash
git clone https://github.com/hansaleem1/reliability-monitor-agent.git
cd reliability-monitor-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Run without any API key (offline stub provider for the narrative):

```bash
monitor check                       # run the checks once and print them
monitor run --provider stub         # check, store, detect, write reports/<today>.md
monitor simulate --out reports/sim  # 14 days of synthetic history + daily reports
monitor eval                        # score detection and summaries on planted incidents
pytest
```

Use a real model: copy `.env.example`, export the key, and choose the provider (OpenAI is the
default):

```bash
export OPENAI_API_KEY=...            # or MISTRAL_API_KEY / ANTHROPIC_API_KEY
export RELMON_PROVIDER=openai        # openai | mistral | anthropic | stub
monitor run
monitor eval --provider openai      # the same eval, with the real model writing summaries
```

Other commands: `monitor report --day 2026-01-13` rebuilds a past report from history without
network checks; `monitor findings` prints the raw findings as JSON; `monitor run --fail-on critical`
exits 1 when a new critical finding appears (for use as a CI gate).

Slack is off by default. Set `RELMON_SLACK_WEBHOOK_URL` to post a short digest after each run.

Scheduling (GitHub Actions, cron, launchd): see [docs/scheduling.md](docs/scheduling.md).

## Sample daily summary

From the simulation (day 13: an upstream incident on top of three ongoing problems). Full file:
[docs/examples/sample-daily-summary.md](docs/examples/sample-daily-summary.md). Another example,
a full-day outage reported as one finding rather than 24 flakes:
[sample-daily-summary-outage.md](docs/examples/sample-daily-summary-outage.md).

> **Status:** 🔴 Degraded · **New:** 2 · **Ongoing:** 3 · **Resolved:** 0 · **Targets:** 6
>
> **New since yesterday**
> - **upstream cloudco** [critical]: 2 related symptoms affecting storage-api: storage-api: 3 failure(s) during upstream incident 'Elevated storage latency in eu-west' (cloudco); storage-api: new error class 'timeout' (3x today).
>
> **Ongoing**
> - **auth-api** [warning] (since 2026-01-06): auth-api: fails around 03:00 UTC on 7 of the last 7 days.
> - **legacy-portal** [warning]: legacy-portal: TLS certificate expires in 9 days.
> - **search-api** [warning] (since 2026-01-10): search-api: median latency 510 ms vs baseline 199 ms (2.6x).
>
> **Suggested next actions**
> 1. Treat the storage-api failures as caused upstream by cloudco ('Elevated storage latency in eu-west'); follow the incident, enable retries or failover, and prepare customer comms.
> 2. Trace the network path to storage-api (DNS, load balancer, upstream dependencies) around 04:00-06:59 UTC.
> 3. Look for scheduled work that runs near 03:00 UTC (cron jobs, backups, cert rotation, autoscaling) affecting auth-api.
> 4. Renew the TLS certificate for legacy-portal (9 days left) and check why automatic renewal has not run.
> 5. Compare changes to search-api since 2026-01-10 (deploys, config, traffic, dependency latency); check CPU and connection-pool saturation.

Below the narrative, each report has the deterministic tables (new, ongoing, resolved), per-target
availability and p50/p95 latency, upstream status, and the raw finding evidence as JSON.

## Evaluation

`monitor eval` generates 14 days of hourly history for six synthetic services (seeded, so it is
reproducible), with six planted incidents and decoys that must **not** be reported:

| ID | Planted incident | Expected finding(s) |
|---|---|---|
| INC-1 | payments-api returns 503 for 3 hours (bad deploy) | `new_error_class` |
| INC-2 | search-api median latency ×2.5 from day 9 onward | `latency_regression` |
| INC-3 | auth-api connection resets at 03:00 UTC every night | `recurring_flake` |
| INC-4 | legacy-portal certificate crosses the 14-day line | `cert_expiry` |
| INC-5 | upstream "cloudco" incident; storage-api times out during it | `upstream_correlation` + `new_error_class` |
| INC-6 | docs-site 502 all day | one `new_error_class`, not 24 flakes |
| decoys | four isolated one-off errors; auth-api latency +20% | nothing |

Metrics:

- **Detection precision / recall**: a detection is a distinct finding the first day it appears; it
  counts as correct when type and target match a planted expectation within one day of the
  expected day.
- **New/ongoing labelling**: each correct detection is "new" on its first day and "ongoing" the day
  after.
- **Summary mention rate**: the narrative for the detection day names the affected service and the
  incident (keyword match) inside the "New since yesterday" section. This is the part that
  exercises the LLM.

Results with the offline stub provider (seed 7; CI fails below F1 0.9 or summary rate 0.9):

| Metric | Score |
|---|---|
| Detection precision | 1.00 |
| Detection recall | 1.00 |
| Detection F1 | 1.00 |
| Incidents fully detected | 1.00 |
| New/ongoing labelling accuracy | 1.00 |
| Summary mentions incident (in 'New since yesterday') | 1.00 |

Seeds 1 to 5 give the same scores. A perfect score on a simulation written alongside the detectors
mostly shows the detectors do what they were designed to do, so the eval is also checked for
**sensitivity**: weakening one threshold should cost precision or recall, and it does.

| Ablation | Precision | Recall | F1 | What went wrong |
|---|---|---|---|---|
| none (default thresholds) | 1.00 | 1.00 | 1.00 | |
| report single error blips (`new_error_min_occurrences: 1`) | 0.64 | 1.00 | 0.78 | four noise blips reported as new error classes |
| over-sensitive latency (`latency_ratio: 1.15`) | 0.88 | 1.00 | 0.93 | the +20% auth-api decoy reported as a regression |
| strict flake rule (`flake_min_days: 8`) | 1.00 | 0.86 | 0.92 | the 03:00 flake missed |
| short cert warning (`cert_warn_days: 7`) | 1.00 | 0.86 | 0.92 | the certificate warning missed |

With the stub provider, the summary metric is close to guaranteed, because the template copies
the findings. Its value comes from running the same eval with a real model
(`monitor eval --provider openai`): it catches a model that leaves an incident out, or files it
under "Ongoing". Results from real models are not committed here because they need API keys.

## Adding checks

Edit [`config/default.yaml`](config/default.yaml) (or pass your own file with `--config`):

```yaml
samples_per_run: 1
endpoints:
  - name: billing-api                # unique; used as the target name in reports
    url: https://billing.example.com/healthz
    method: GET
    expect_status: [200, 204]
    timeout_s: 10
    latency_budget_ms: 800           # optional: slower responses fail with 'latency_budget'
    check_tls: true                  # record certificate days left
    upstream: cloudprovider          # optional: correlate with this status feed
    assertions:
      - contains: '"status":"ok"'
      - json_path: checks.database   # dotted path, list indices allowed (items.0.id)
        equals: up
feeds:
  - name: cloudprovider
    url: https://status.cloudprovider.example/api/v2/summary.json
    kind: statuspage                 # Atlassian Statuspage JSON, or 'rss'
thresholds:
  cert_warn_days: 21
  latency_ratio: 1.5
```

To add a new **kind of detector**, write a function in
[`src/relmon/detect.py`](src/relmon/detect.py) that returns `Finding` objects, call it from
`detect_day`, give its findings a stable `key` (so new/ongoing works), add an action template in
[`providers/stub.py`](src/relmon/providers/stub.py), and plant a matching incident in
[`simulate.py`](src/relmon/simulate.py) so the eval covers it.

## Project layout

```
src/relmon/
  checks.py      HTTP/TLS/assertion checks, Statuspage + RSS parsing (stdlib only)
  store.py       SQLite history
  detect.py      detectors, new / ongoing / resolved classification
  summarize.py   facts JSON, prompt, output validation and fallback
  providers/     openai, mistral, anthropic, stub
  report.py      Markdown report, Slack digest
  simulate.py    14-day synthetic history with planted incidents
  evaluate.py    precision / recall / summary scoring
  cli.py         `monitor` CLI
.github/workflows/
  ci.yml         lint, tests, offline eval gate (Python 3.11 and 3.12)
  nightly.yml    scheduled monitor run, artifact, optional Pages
```

## Limitations

- **One sample per night is a thin signal.** The nightly GitHub Actions job is deliberately
  polite, so latency baselines need several nights to form and flake detection only becomes
  useful with hourly runs (local cron or launchd).
- **GitHub-hosted runners are not a stable vantage point.** Latency includes runner location and
  network variance; treat the nightly latency numbers as indicative only.
- **History lives in the Actions cache.** Caches unused for 7 days are evicted, and GitHub disables
  scheduled workflows in repositories without activity for 60 days. Each run also uploads the
  database as an artifact (30-day retention). For a durable setup, run it on a host you control.
- **RSS feeds carry less structure** than Statuspage JSON: impact is unknown and the start time is
  the item's publication time.
- **Correlation is not causation.** `upstream_correlation` only says that failures overlapped an
  upstream incident window; the narrative is instructed to present causes as hypotheses.
- **The simulation was written alongside the detectors**, so its scores are an upper bound. The
  ablation table shows the metrics react to weaker detectors, but real incident data would be a
  better test.
- **GitHub Pages publishing is optional and off by default**; it needs Pages enabled in the
  repository settings and has not been exercised in this repository yet.

## License

MIT. See [LICENSE](LICENSE).
