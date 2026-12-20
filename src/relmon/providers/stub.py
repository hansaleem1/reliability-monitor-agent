"""Deterministic offline provider.

It reads the same facts JSON a real model receives and writes the narrative from templates, so
tests, CI, the eval and the nightly job without secrets all run without network or API keys.
"""

from __future__ import annotations

from typing import Any

ACTIONS = {
    "new_error_class": {
        "http_5xx": "Check {target} server logs and recent deploys around {hours} UTC; "
                    "roll back if a release lines up.",
        "http_4xx": "Check whether {target} changed auth, routes or rate limits; "
                    "compare the request with the API contract.",
        "timeout": "Trace the network path to {target} (DNS, load balancer, upstream "
                   "dependencies) around {hours} UTC.",
        "connection": "Check connection resets to {target}: load balancer health, pod restarts, "
                      "connection limits.",
        "dns": "Check DNS records and resolver health for {target}.",
        "tls": "Check the TLS chain and handshake for {target} (expired or rotated cert, SNI).",
        "assertion_failed": "Diff the {target} response body against the expected contract; "
                            "a dependency may be returning degraded content.",
        "_": "Investigate the new '{error_class}' errors on {target} around {hours} UTC.",
    },
    "latency_regression": "Compare changes to {target} since {first_seen} (deploys, config, "
                          "traffic, dependency latency); check CPU and connection-pool saturation.",
    "recurring_flake": "Look for scheduled work that runs near {hour:02d}:00 UTC (cron jobs, "
                       "backups, cert rotation, autoscaling) affecting {target}.",
    "cert_expiry": "Renew the TLS certificate for {target} ({days_left:.0f} days left) and check "
                   "why automatic renewal has not run.",
    "upstream_correlation": "Treat the {target} failures as caused upstream by {upstream} "
                            "('{incident_title}'); follow the incident, enable retries or failover, "
                            "and prepare customer comms.",
}

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


def hour_ranges(hours: list[int]) -> str:
    """[0,1,2,7] -> '00:00-02:59, 07:00-07:59'."""
    if not hours:
        return "the day"
    hours = sorted(set(hours))
    runs, start, prev = [], hours[0], hours[0]
    for h in hours[1:] + [None]:
        if h is not None and h == prev + 1:
            prev = h
            continue
        runs.append(f"{start:02d}:00-{prev:02d}:59")
        if h is not None:
            start = prev = h
    return ", ".join(runs)


def _action(f: dict[str, Any]) -> str:
    ev = dict(f.get("evidence", {}))
    ev.setdefault("hours", hour_ranges(ev.get("hours_utc", [])))
    tpl = ACTIONS.get(f["type"], "Investigate {target}.")
    if isinstance(tpl, dict):
        tpl = tpl.get(ev.get("error_class", ""), tpl["_"])
    try:
        return tpl.format(target=f["target"], upstream=f.get("upstream"), **ev)
    except (KeyError, ValueError):
        return f"Investigate {f['title']}."


def _bullets(groups: list[dict[str, Any]], ongoing: bool) -> list[str]:
    lines = []
    for g in groups:
        fs = g["findings"]
        worst = min((SEVERITY_ORDER.get(f["severity"], 3) for f in fs), default=3)
        sev = {0: "critical", 1: "warning"}.get(worst, "info")
        targets = sorted({f["target"] for f in fs})
        since = ""
        if ongoing:
            firsts = sorted(f["evidence"].get("first_seen", "") for f in fs
                            if f["evidence"].get("first_seen"))
            since = f" (since {firsts[0]})" if firsts else ""
        symptoms = "; ".join(f["title"] for f in fs)
        if len(fs) > 1:
            lines.append(f"- **{g['label']}** [{sev}]{since}: {len(fs)} related symptoms "
                         f"affecting {', '.join(targets)}: {symptoms}.")
        else:
            lines.append(f"- **{g['label']}** [{sev}]{since}: {symptoms}.")
    return lines or ["None."]


class StubProvider:
    name = "stub"
    model = "deterministic-template"

    def complete(self, system: str, prompt: str) -> str:
        from ..summarize import extract_facts

        facts = extract_facts(prompt)
        new_groups = facts.get("new_since_yesterday", [])
        ongoing_groups = facts.get("ongoing", [])
        out = ["### New since yesterday", *_bullets(new_groups, ongoing=False), "",
               "### Ongoing", *_bullets(ongoing_groups, ongoing=True)]
        resolved = facts.get("resolved_since_yesterday", [])
        if resolved:
            out.append(f"- Resolved since yesterday: {'; '.join(f['title'] for f in resolved)}.")
        out += ["", "### Suggested next actions"]
        all_findings = [f for g in new_groups + ongoing_groups for f in g["findings"]]
        all_findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 3),
                                         f["status"] != "new", f["target"]))
        seen: set[str] = set()
        n = 0
        for f in all_findings:
            action = _action(f)
            if action in seen:
                continue
            seen.add(action)
            n += 1
            out.append(f"{n}. {action}")
        if n == 0:
            out.append("None. All checks within baseline.")
        return "\n".join(out)
