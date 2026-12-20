import json
import socket
import ssl
from datetime import datetime

import pytest

from relmon import USER_AGENT
from relmon.checks import (
    check_endpoint,
    classify_exception,
    evaluate_assertion,
    json_path_get,
    parse_rss,
    parse_statuspage,
)
from relmon.config import Assertion, Endpoint

from .conftest import FIXTURES, FakeHandler


def ep(base, path, **kw):
    return Endpoint(name="t", url=base + path, timeout_s=2, **kw)


def test_ok_check_records_status_latency_and_user_agent(fake_server):
    r = check_endpoint(ep(fake_server, "/ok", assertions=[Assertion(contains="Example Domain")]))
    assert r.ok and r.status_code == 200 and r.error_class is None
    assert r.latency_ms is not None and r.latency_ms >= 0
    assert r.cert_days_left is None  # plain HTTP: no TLS check
    assert FakeHandler.received[-1]["ua"] == USER_AGENT
    assert "@" not in USER_AGENT  # project name only, no personal details


@pytest.mark.parametrize("path,cls", [("/500", "http_5xx"), ("/404", "http_4xx")])
def test_http_error_classes(fake_server, path, cls):
    r = check_endpoint(ep(fake_server, path))
    assert not r.ok and r.error_class == cls


def test_expected_non_200_status_is_ok(fake_server):
    assert check_endpoint(ep(fake_server, "/404", expect_status=[404])).ok


def test_assertion_failure(fake_server):
    r = check_endpoint(ep(fake_server, "/ok", assertions=[Assertion(contains="missing")]))
    assert not r.ok and r.error_class == "assertion_failed"


def test_json_assertion(fake_server):
    good = ep(fake_server, "/json", assertions=[Assertion(json_path="status.indicator",
                                                          equals="none")])
    bad = ep(fake_server, "/json", assertions=[Assertion(json_path="status.indicator",
                                                         equals="major")])
    assert check_endpoint(good).ok
    assert check_endpoint(bad).error_class == "assertion_failed"


def test_latency_budget(fake_server):
    r = check_endpoint(ep(fake_server, "/slow", latency_budget_ms=50))
    assert not r.ok and r.error_class == "latency_budget"


def test_timeout(fake_server):
    r = check_endpoint(Endpoint(name="t", url=fake_server + "/slow", timeout_s=0.05))
    assert not r.ok and r.error_class == "timeout"


def test_connection_refused():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listens on this port now
    r = check_endpoint(Endpoint(name="t", url=f"http://127.0.0.1:{port}/", timeout_s=1))
    assert not r.ok and r.error_class == "connection"


def test_classify_exception():
    assert classify_exception(TimeoutError()) == "timeout"
    assert classify_exception(socket.gaierror("nodename nor servname provided")) == "dns"
    assert classify_exception(ssl.SSLError("bad cert")) == "tls"
    assert classify_exception(ConnectionResetError()) == "connection"


def test_evaluate_assertion_variants():
    assert evaluate_assertion("abc 1.2", Assertion(regex=r"\d\.\d")) is None
    assert evaluate_assertion("not json", Assertion(json_path="a")) == "body is not valid JSON"
    assert "missing" in evaluate_assertion("{}", Assertion(json_path="a.b"))
    assert json_path_get({"a": [{"b": 1}]}, "a.0.b") == (True, 1)


def test_parse_statuspage_fixture():
    data = json.loads((FIXTURES / "statuspage_summary.json").read_text())
    [inc] = parse_statuspage("cloudco", data)
    assert inc.impact == "major" and inc.status == "identified"
    assert inc.started_at == datetime.fromisoformat("2026-01-13T04:00:00+00:00")
    assert inc.resolved_at is None


def test_parse_rss_fixture():
    a, b = parse_rss("cloudco", (FIXTURES / "history.rss").read_text())
    assert a.title == "Degraded API performance" and a.status == "resolved" and a.resolved_at
    assert b.status == "investigating" and b.resolved_at is None
