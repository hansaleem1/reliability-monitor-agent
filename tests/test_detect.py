from datetime import UTC, date, datetime, timedelta

import pytest

from relmon.config import Thresholds
from relmon.detect import assess, detect_day
from relmon.models import CheckResult, FeedIncident
from relmon.store import Store

D0 = date(2026, 3, 1)


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 3, 1, hour, 0, tzinfo=UTC) + timedelta(days=day)


def healthy(store, target, days, latency=100.0, cert=60.0, hours=range(0, 24, 4)):
    store.add_results(CheckResult(at(d, h), target, True, 200, latency + h, None, cert - d)
                      for d in days for h in hours)


def fail(store, target, day, hour, cls, status=None):
    store.add_results([CheckResult(at(day, hour), target, False, status, 50.0, cls)])


@pytest.fixture
def store():
    with Store(":memory:") as s:
        yield s


def types(findings):
    return sorted((f.type, f.target) for f in findings)


def test_quiet_history_has_no_findings(store):
    healthy(store, "a", range(10))
    assert detect_day(store, D0 + timedelta(days=9), Thresholds()) == []


def test_new_error_class_needs_baseline_and_min_occurrences(store):
    healthy(store, "a", range(10))
    fail(store, "a", 9, 1, "http_5xx", 503)
    th = Thresholds()
    assert detect_day(store, D0 + timedelta(days=9), th) == []  # single blip: ignored
    fail(store, "a", 9, 2, "http_5xx", 503)
    [f] = detect_day(store, D0 + timedelta(days=9), th)
    assert f.type == "new_error_class" and f.evidence["error_class"] == "http_5xx"
    # No baseline yet on day 1: nothing to compare against.
    fail(store, "a", 1, 1, "timeout")
    fail(store, "a", 1, 2, "timeout")
    assert detect_day(store, D0 + timedelta(days=1), th) == []


def test_known_error_class_is_not_new(store):
    healthy(store, "a", range(10))
    fail(store, "a", 3, 1, "timeout")
    fail(store, "a", 9, 1, "timeout")
    fail(store, "a", 9, 2, "timeout")
    assert detect_day(store, D0 + timedelta(days=9), Thresholds()) == []


def test_persistent_error_stays_ongoing_not_resolved(store):
    healthy(store, "a", range(12))
    for day in (8, 9, 10):  # different hours each day, so this is not a recurring flake
        fail(store, "a", day, 1 + 4 * (day - 8), "http_5xx", 500)
        fail(store, "a", day, 2 + 4 * (day - 8), "http_5xx", 500)
    th = Thresholds()
    first = assess(store, D0 + timedelta(days=8), th)
    assert [f.status for f in first.new] == ["new"]
    later = assess(store, D0 + timedelta(days=10), th)
    assert later.new == [] and len(later.ongoing) == 1
    assert later.ongoing[0].evidence["first_seen"] == (D0 + timedelta(days=8)).isoformat()
    after = assess(store, D0 + timedelta(days=11), th)
    assert [f.type for f in after.resolved] == ["new_error_class"]


def test_latency_regression_and_onset(store):
    healthy(store, "a", range(7), latency=100)
    healthy(store, "a", range(7, 12), latency=300)
    th = Thresholds()
    findings = detect_day(store, D0 + timedelta(days=7), th)
    assert types(findings) == [("latency_regression", "a")]
    # The regression must not become its own baseline: still flagged days later.
    [f] = detect_day(store, D0 + timedelta(days=11), th)
    assert f.evidence["first_seen"] == (D0 + timedelta(days=7)).isoformat()
    assert f.evidence["ratio"] > 2.5


def test_small_latency_change_is_ignored(store):
    healthy(store, "a", range(7), latency=100)
    healthy(store, "a", range(7, 9), latency=130)
    assert detect_day(store, D0 + timedelta(days=8), Thresholds()) == []


def test_recurring_flake_same_hour(store):
    healthy(store, "a", range(8))
    for day in (4, 5, 6):
        fail(store, "a", day, 3, "connection")
    th = Thresholds()
    assert detect_day(store, D0 + timedelta(days=5), th) == []  # only 2 days so far
    [f] = detect_day(store, D0 + timedelta(days=6), th)
    assert f.type == "recurring_flake" and f.evidence["hour"] == 3


def test_full_outage_days_are_not_flakes(store):
    healthy(store, "a", range(3))
    for day in (3, 4, 5):
        for hour in range(0, 24, 4):
            fail(store, "a", day, hour, "http_5xx", 502)
    found = detect_day(store, D0 + timedelta(days=5), Thresholds())
    assert "recurring_flake" not in {f.type for f in found}


def test_cert_expiry(store):
    healthy(store, "a", range(3), cert=15)
    found = detect_day(store, D0 + timedelta(days=2), Thresholds(cert_warn_days=14))
    assert types(found) == [("cert_expiry", "a")]
    assert found[0].severity == "warning"
    healthy(store, "b", range(3), cert=4)
    crit = [f for f in detect_day(store, D0 + timedelta(days=2), Thresholds())
            if f.target == "b"]
    assert crit[0].severity == "critical"


def test_upstream_correlation(store):
    healthy(store, "api", range(5))
    fail(store, "api", 4, 5, "timeout")
    store.upsert_incidents([FeedIncident("cloud", "i1", "Network issues", "resolved", "major",
                                         at(4, 4), at(4, 6))], at(4, 7))
    found = detect_day(store, D0 + timedelta(days=4), Thresholds(), {"api": "cloud"})
    corr = [f for f in found if f.type == "upstream_correlation"]
    assert len(corr) == 1 and corr[0].upstream == "cloud" and corr[0].severity == "critical"
    # A failure far outside the incident window does not correlate.
    with Store(":memory:") as other:
        healthy(other, "api", range(5))
        fail(other, "api", 4, 20, "timeout")
        other.upsert_incidents([FeedIncident("cloud", "i1", "x", "resolved", "minor",
                                             at(4, 4), at(4, 6))], at(4, 7))
        assert not [f for f in detect_day(other, D0 + timedelta(days=4), Thresholds(),
                                          {"api": "cloud"}) if f.type == "upstream_correlation"]


def test_detection_is_deterministic(store):
    healthy(store, "a", range(9))
    healthy(store, "a", range(9, 10), latency=400)
    fail(store, "a", 9, 1, "dns")
    fail(store, "a", 9, 2, "dns")
    d = D0 + timedelta(days=9)
    assert [f.to_dict() for f in detect_day(store, d, Thresholds())] == \
           [f.to_dict() for f in detect_day(store, d, Thresholds())]
