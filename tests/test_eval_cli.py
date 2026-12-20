import json
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from relmon.cli import app
from relmon.config import Thresholds
from relmon.evaluate import run_eval
from relmon.providers import StubProvider
from relmon.report import post_to_slack
from relmon.simulate import INCIDENTS, sim_config

from .conftest import FakeHandler

runner = CliRunner()


def test_eval_scores_on_planted_incidents(tmp_path):
    r = run_eval(StubProvider(), workdir=tmp_path)
    assert r.precision == 1.0 and r.recall == 1.0
    assert r.summary_mention_rate == 1.0
    assert r.lifecycle_accuracy == 1.0
    assert len(r.true_positives) == sum(len(i.expected) for i in INCIDENTS)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_eval_is_stable_across_seeds(tmp_path, seed):
    r = run_eval(StubProvider(), workdir=tmp_path, seed=seed)
    assert r.f1 == 1.0


def test_eval_is_sensitive_to_a_weaker_detector(tmp_path, monkeypatch):
    """Reporting every single error blip as "new" must cost precision (noise decoys)."""
    weak = Thresholds(new_error_min_occurrences=1)
    base = sim_config()
    monkeypatch.setattr("relmon.evaluate.sim_config",
                        lambda: type(base)(endpoints=base.endpoints, feeds=base.feeds,
                                           thresholds=weak))
    r = run_eval(StubProvider(), workdir=tmp_path)
    assert r.recall == 1.0 and r.precision < 0.8
    assert any(fp["key"].startswith("new_error_class:docs-site") for fp in r.false_positives)


def test_cli_simulate_and_report(tmp_path):
    db = tmp_path / "sim.db"
    out = tmp_path / "reports"
    res = runner.invoke(app, ["simulate", "--db", str(db), "--out", str(out)])
    assert res.exit_code == 0, res.output
    assert len(list(out.glob("2026-*.md"))) == 14 and (out / "latest.md").exists()
    res = runner.invoke(app, ["report", "--config", "config/simulation.yaml", "--db", str(db),
                              "--day", "2026-01-09", "--provider", "stub"])
    assert res.exit_code == 0
    assert "## New since yesterday" in res.output and "payments-api" in res.output


def test_cli_eval_writes_json_and_enforces_threshold(tmp_path):
    out = tmp_path / "eval.json"
    res = runner.invoke(app, ["eval", "--output", str(out), "--min-f1", "0.9",
                              "--min-summary", "0.9"])
    assert res.exit_code == 0, res.output
    assert json.loads(out.read_text())["precision"] == 1.0


def test_cli_run_against_local_server(tmp_path, fake_server):
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(f"""
endpoints:
  - {{name: local-ok, url: "{fake_server}/ok", upstream: local}}
  - {{name: local-500, url: "{fake_server}/500"}}
feeds:
  - {{name: local, url: "{fake_server}/statuspage", kind: statuspage}}
  - {{name: local-rss, url: "{fake_server}/rss", kind: rss}}
  - {{name: broken, url: "{fake_server}/missing", kind: statuspage}}
""")
    res = runner.invoke(app, ["run", "--config", str(cfg), "--db", str(tmp_path / "h.db"),
                              "--out", str(tmp_path / "r")])
    assert res.exit_code == 0, res.output
    assert "ran 2 checks, 1 failed" in res.output
    today = datetime.now(UTC).date().isoformat()
    md = (tmp_path / "r" / f"{today}.md").read_text()
    assert "`local-500`" in md and "fetch failed" in md  # broken feed reported, not fatal
    assert "Narrative written by: stub" in md
    # No Slack URL configured: nothing was posted.
    assert not [r for r in FakeHandler.received if "body" in r]


def test_slack_post_only_when_configured(fake_server, monkeypatch):
    from relmon.detect import DayAssessment

    a = DayAssessment(datetime.now(UTC).date(), [], [], [])
    assert post_to_slack(a) is False
    monkeypatch.setenv("RELMON_SLACK_WEBHOOK_URL", fake_server + "/hook")
    assert post_to_slack(a) is True
    body = json.loads(FakeHandler.received[-1]["body"])
    assert "Daily health summary" in body["text"]
