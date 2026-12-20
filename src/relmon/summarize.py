"""Turn deterministic findings into a narrative summary with an LLM (or the offline stub)."""

from __future__ import annotations

import json
import re
from typing import Any

from .detect import DayAssessment
from .models import Finding

REQUIRED_HEADINGS = ("### New since yesterday", "### Ongoing", "### Suggested next actions")

SYSTEM_PROMPT = """You are a support reliability engineer writing the daily health summary for a \
monitoring system. You receive JSON facts produced by deterministic checks and detectors. \
Rules:
- Use ONLY the facts given. Never invent endpoints, numbers, incidents or causes. When a cause \
is a hypothesis, say so ("possibly", "check whether").
- Keep "New since yesterday" and "Ongoing" strictly separate, exactly as classified in the facts.
- Group related symptoms (same target, or several targets sharing an upstream incident) into one \
bullet and name every affected target.
- Suggested next actions must be concrete and ordered by severity.
- Output Markdown with exactly these three headings, in order: \
"### New since yesterday", "### Ongoing", "### Suggested next actions". Write "None." under a \
heading with nothing to report. No other headings. At most 250 words."""


def group_findings(findings: list[Finding]) -> list[tuple[str, list[Finding]]]:
    """Group by shared upstream incident when one is implicated, otherwise by target."""
    correlated = {f.upstream for f in findings if f.type == "upstream_correlation" and f.upstream}
    groups: dict[str, list[Finding]] = {}
    for f in findings:
        label = f"upstream {f.upstream}" if f.upstream in correlated else f.target
        groups.setdefault(label, []).append(f)
    return list(groups.items())


def build_facts(a: DayAssessment, target_stats: list[dict[str, Any]],
                upstream: list[dict[str, Any]]) -> dict[str, Any]:
    def pack(fs: list[Finding]) -> list[dict[str, Any]]:
        return [{"label": label, "findings": [f.to_dict() for f in group]}
                for label, group in group_findings(fs)]

    return {
        "date": a.day.isoformat(),
        "new_since_yesterday": pack(a.new),
        "ongoing": pack(a.ongoing),
        "resolved_since_yesterday": [f.to_dict() for f in a.resolved],
        "targets": target_stats,
        "upstream_status": upstream,
    }


def build_prompt(facts: dict[str, Any]) -> str:
    return ("Write today's health summary from these facts.\n\nFACTS:\n```json\n"
            + json.dumps(facts, indent=1, sort_keys=True, default=str) + "\n```\n")


def extract_facts(prompt: str) -> dict[str, Any]:
    m = re.search(r"```json\n(.*)\n```", prompt, re.S)
    if not m:
        raise ValueError("no facts block in prompt")
    return json.loads(m.group(1))


def is_valid_narrative(text: str) -> bool:
    positions = [text.find(h) for h in REQUIRED_HEADINGS]
    return all(p >= 0 for p in positions) and positions == sorted(positions)


def summarize(provider: Any, facts: dict[str, Any]) -> tuple[str, str]:
    """Return (narrative markdown, provenance note). Falls back to the stub on bad output."""
    from .providers import StubProvider  # local import avoids a cycle

    prompt = build_prompt(facts)
    try:
        text = provider.complete(SYSTEM_PROMPT, prompt).strip()
        if is_valid_narrative(text):
            return text, f"{provider.name} ({provider.model})"
        note = f"{provider.name} output failed validation; deterministic stub used instead"
    except Exception as exc:  # noqa: BLE001 - the report must still be written
        note = f"{provider.name} call failed ({str(exc)[:120]}); deterministic stub used instead"
    stub = StubProvider()
    return stub.complete(SYSTEM_PROMPT, prompt).strip(), note
