"""``monitor`` command-line interface."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer

from .config import load_config
from .providers import get_provider
from .report import post_to_slack
from .runner import build_report, run_checks, write_report
from .store import Store

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Nightly reliability monitor with an LLM-written daily health summary.")

ConfigOpt = Annotated[Path, typer.Option("--config", "-c", help="YAML config.")]
DbOpt = Annotated[Path, typer.Option("--db", help="SQLite history file.")]
ProviderOpt = Annotated[str | None, typer.Option(
    "--provider", "-p", help="openai | mistral | anthropic | stub (default: $RELMON_PROVIDER or openai)")]


def _day(value: str | None) -> date:
    return date.fromisoformat(value) if value else datetime.now(UTC).date()


@app.command()
def check(config: ConfigOpt = Path("config/default.yaml")) -> None:
    """Run the checks once and print the results (nothing is stored)."""
    cfg = load_config(config)
    with Store(":memory:") as store:
        for r in run_checks(cfg, store):
            state = "ok  " if r.ok else "FAIL"
            cert = f" cert={r.cert_days_left:.0f}d" if r.cert_days_left is not None else ""
            typer.echo(f"{state} {r.target:<24} status={r.status_code} "
                       f"latency={r.latency_ms}ms{cert} {r.error_class or ''} {r.detail}")


@app.command()
def run(
    config: ConfigOpt = Path("config/default.yaml"),
    db: DbOpt = Path("data/history.db"),
    out: Annotated[Path, typer.Option(help="Directory for Markdown reports.")] = Path("reports"),
    provider: ProviderOpt = None,
    slack: Annotated[bool, typer.Option(help="Post to RELMON_SLACK_WEBHOOK_URL if it is set.")] = True,
    fail_on: Annotated[str | None, typer.Option(
        help="Exit 1 if a NEW finding has this severity or worse (warning|critical).")] = None,
) -> None:
    """Run checks, store them, detect patterns and write today's report."""
    cfg = load_config(config)
    with Store(db) as store:
        results = run_checks(cfg, store)
        typer.echo(f"ran {len(results)} checks, {sum(not r.ok for r in results)} failed")
        rep = build_report(store, cfg, datetime.now(UTC).date(), get_provider(provider))
    path = write_report(rep, out)
    typer.echo(f"report: {path} (narrative: {rep.provenance})")
    if slack:
        try:
            if post_to_slack(rep.assessment):
                typer.echo("posted digest to Slack")
        except Exception as exc:  # noqa: BLE001
            typer.echo(f"Slack post failed: {exc}", err=True)
    if fail_on:
        levels = {"warning": {"warning", "critical"}, "critical": {"critical"}}[fail_on]
        if any(f.severity in levels for f in rep.assessment.new):
            raise typer.Exit(1)


@app.command()
def report(
    config: ConfigOpt = Path("config/default.yaml"),
    db: DbOpt = Path("data/history.db"),
    day: Annotated[str | None, typer.Option(help="UTC date YYYY-MM-DD (default today).")] = None,
    out: Annotated[Path | None, typer.Option(help="Write to this directory instead of stdout.")] = None,
    provider: ProviderOpt = None,
) -> None:
    """Rebuild the report for a day from stored history (no network checks)."""
    cfg = load_config(config)
    with Store(db) as store:
        rep = build_report(store, cfg, _day(day), get_provider(provider))
    if out:
        typer.echo(f"report: {write_report(rep, out)}")
    else:
        typer.echo(rep.markdown)


@app.command()
def simulate(
    db: DbOpt = Path("data/sim.db"),
    out: Annotated[Path | None, typer.Option(help="Also write daily reports here.")] = None,
    provider: ProviderOpt = "stub",
    seed: int = 7,
) -> None:
    """Generate 14 days of synthetic history with planted incidents."""
    from .simulate import SIM_DAYS, SIM_START, generate, sim_config

    truth = generate(db, seed=seed)
    typer.echo(f"wrote {SIM_DAYS} days of simulated history to {db} "
               f"({len(truth['incidents'])} planted incidents)")
    if out:
        cfg = sim_config()
        prov = get_provider(provider)
        with Store(db) as store:
            for i in range(SIM_DAYS):
                rep = build_report(store, cfg, SIM_START + timedelta(days=i), prov)
                write_report(rep, out)
        typer.echo(f"wrote {SIM_DAYS} reports to {out}")


@app.command("eval")
def eval_cmd(
    provider: ProviderOpt = "stub",
    output: Annotated[Path | None, typer.Option(help="Write the full results as JSON.")] = None,
    min_f1: Annotated[float, typer.Option(help="Exit 1 below this detection F1.")] = 0.0,
    min_summary: Annotated[float, typer.Option(help="Exit 1 below this summary mention rate.")] = 0.0,
    seed: int = 7,
) -> None:
    """Score detection (precision/recall) and summaries against the planted incidents."""
    from .evaluate import run_eval, save

    result = run_eval(get_provider(provider), seed=seed)
    typer.echo(result.to_markdown())
    if output:
        save(result, output)
    if result.f1 < min_f1 or result.summary_mention_rate < min_summary:
        typer.echo("eval below threshold", err=True)
        raise typer.Exit(1)


@app.command()
def findings(
    config: ConfigOpt = Path("config/default.yaml"),
    db: DbOpt = Path("data/history.db"),
    day: Annotated[str | None, typer.Option(help="UTC date YYYY-MM-DD (default today).")] = None,
) -> None:
    """Print the day's deterministic findings as JSON (no LLM)."""
    from .detect import assess

    cfg = load_config(config)
    upstream_of = {e.name: e.upstream for e in cfg.endpoints if e.upstream}
    with Store(db) as store:
        a = assess(store, _day(day), cfg.thresholds, upstream_of)
    json.dump({"day": a.day.isoformat(), "new": [f.to_dict() for f in a.new],
               "ongoing": [f.to_dict() for f in a.ongoing],
               "resolved": [f.to_dict() for f in a.resolved]}, sys.stdout, indent=1, default=str)
    typer.echo()


if __name__ == "__main__":
    app()
