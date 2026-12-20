"""``monitor eval``: score detection and summaries against the planted simulation incidents.

Detection metrics (deterministic, independent of the LLM):
- a *detection* is a distinct finding key (type + target + sub-key) the first day it appears;
- it is a true positive when it matches a planted expectation with the same type and target and
  its first day lies within ``[expected.day, expected.day + tolerance]``;
- precision = true-positive detections / all detections, recall = matched expectations / all.

Summary metric (exercises the provider):
- for every planted incident, the narrative of its detection day must mention the affected target
  and one of the incident keywords inside the "New since yesterday" section.

Lifecycle metric: every matched detection must be labelled "new" on its first day and "ongoing"
on the following day if it is still present.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .runner import build_report
from .simulate import INCIDENTS, SIM_DAYS, SIM_START, generate, sim_config
from .store import Store


@dataclass
class EvalResult:
    precision: float
    recall: float
    f1: float
    incident_recall: float
    summary_mention_rate: float
    lifecycle_accuracy: float
    true_positives: list[dict[str, Any]] = field(default_factory=list)
    false_positives: list[dict[str, Any]] = field(default_factory=list)
    missed: list[dict[str, Any]] = field(default_factory=list)
    summary_misses: list[str] = field(default_factory=list)
    provider: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()

    def to_markdown(self) -> str:
        rows = [
            "| Metric | Score |", "|---|---|",
            f"| Detection precision | {self.precision:.2f} |",
            f"| Detection recall | {self.recall:.2f} |",
            f"| Detection F1 | {self.f1:.2f} |",
            f"| Incidents fully detected | {self.incident_recall:.2f} |",
            f"| New/ongoing labelling accuracy | {self.lifecycle_accuracy:.2f} |",
            f"| Summary mentions incident (in 'New since yesterday') | "
            f"{self.summary_mention_rate:.2f} |",
        ]
        out = [f"Provider: {self.provider}", "", *rows, ""]
        if self.false_positives:
            out.append("False positives: " + "; ".join(
                f"{d['key']} (day {d['day']})" for d in self.false_positives))
        if self.missed:
            out.append("Missed: " + "; ".join(
                f"{m['type']}:{m['target']} (day {m['day']})" for m in self.missed))
        if self.summary_misses:
            out.append("Summary misses: " + ", ".join(self.summary_misses))
        return "\n".join(out)


def _new_section(narrative: str) -> str:
    start = narrative.find("### New since yesterday")
    end = narrative.find("### Ongoing")
    return narrative[start:end if end > start else None].lower()


def run_eval(provider, workdir: str | Path | None = None, seed: int = 7) -> EvalResult:
    tmp = Path(workdir or tempfile.mkdtemp(prefix="relmon-eval-"))
    tmp.mkdir(parents=True, exist_ok=True)
    db = tmp / "sim.db"
    generate(db, seed=seed)
    cfg = sim_config()
    upstream_of = {e.name: e.upstream for e in cfg.endpoints if e.upstream}

    first_seen: dict[str, tuple[int, Any]] = {}
    status_by_day: dict[tuple[str, int], str] = {}
    narratives: dict[int, str] = {}
    with Store(db) as store:
        from .detect import assess

        for i in range(SIM_DAYS):
            d: date = SIM_START + timedelta(days=i)
            a = assess(store, d, cfg.thresholds, upstream_of)
            for f in a.all:
                first_seen.setdefault(f.key, (i, f))
                status_by_day[(f.key, i)] = f.status
        # Narratives only for days that contain an expected onset (keeps real-LLM evals cheap).
        expected_days = sorted({e.day + k for inc in INCIDENTS for e in inc.expected
                                for k in range(e.tolerance_days + 1)})
        for i in expected_days:
            if i < SIM_DAYS:
                narratives[i] = build_report(store, cfg, SIM_START + timedelta(days=i),
                                             provider).narrative

    expectations = [(inc, e) for inc in INCIDENTS for e in inc.expected]
    matched_exp: set[int] = set()
    tps, fps = [], []
    for key, (day, f) in sorted(first_seen.items(), key=lambda kv: kv[1][0]):
        hit = next((j for j, (_, e) in enumerate(expectations)
                    if j not in matched_exp and e.type == f.type and e.target == f.target
                    and e.day <= day <= e.day + e.tolerance_days), None)
        rec = {"key": key, "day": day, "title": f.title}
        if hit is None:
            fps.append(rec)
        else:
            matched_exp.add(hit)
            tps.append({**rec, "incident": expectations[hit][0].id})
    missed = [{"incident": inc.id, "type": e.type, "target": e.target, "day": e.day}
              for j, (inc, e) in enumerate(expectations) if j not in matched_exp]

    precision = len(tps) / len(first_seen) if first_seen else 0.0
    recall = len(matched_exp) / len(expectations)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    incidents_ok = sum(all(j in matched_exp for j, (inc2, _) in enumerate(expectations)
                           if inc2.id == inc.id) for inc in INCIDENTS)

    life_checks = life_ok = 0
    for tp in tps:
        life_checks += 1
        life_ok += status_by_day.get((tp["key"], tp["day"])) == "new"
        nxt = status_by_day.get((tp["key"], tp["day"] + 1))
        if nxt is not None:
            life_checks += 1
            life_ok += nxt == "ongoing"

    mentions, misses = 0, []
    for inc in INCIDENTS:
        days = [tp["day"] for tp in tps if tp["incident"] == inc.id]
        target = inc.expected[0].target
        text = _new_section(narratives.get(min(days), "")) if days else ""
        if target in text and any(k.lower() in text for k in inc.summary_keywords):
            mentions += 1
        else:
            misses.append(inc.id)

    return EvalResult(
        precision=round(precision, 3), recall=round(recall, 3), f1=round(f1, 3),
        incident_recall=round(incidents_ok / len(INCIDENTS), 3),
        summary_mention_rate=round(mentions / len(INCIDENTS), 3),
        lifecycle_accuracy=round(life_ok / life_checks, 3) if life_checks else 0.0,
        true_positives=tps, false_positives=fps, missed=missed, summary_misses=misses,
        provider=f"{provider.name} ({provider.model})",
    )


def save(result: EvalResult, path: str | Path) -> None:
    Path(path).write_text(json.dumps(result.to_dict(), indent=2, default=str), encoding="utf-8")
