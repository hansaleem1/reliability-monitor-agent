"""Deterministic checks: HTTP status, latency, TLS certificate expiry, body assertions, status feeds.

Only the standard library is used for network access, so the checker has no heavy dependencies.
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

from . import USER_AGENT
from .config import Assertion, Endpoint, StatusFeed
from .models import CheckResult, FeedIncident

MAX_BODY_BYTES = 512 * 1024


def _now() -> datetime:
    return datetime.now(UTC)


def classify_exception(exc: BaseException) -> str:
    """Map a network exception to a coarse error class."""
    if isinstance(exc, urllib.error.URLError) and exc.reason is not None:
        exc = exc.reason if isinstance(exc.reason, BaseException) else exc
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, socket.gaierror):
        return "dns"
    if isinstance(exc, ssl.SSLError | ssl.CertificateError):
        return "tls"
    if isinstance(exc, OSError | urllib.error.URLError):
        msg = str(exc).lower()
        if "timed out" in msg:
            return "timeout"
        if "name or service not known" in msg or "nodename nor servname" in msg:
            return "dns"
        return "connection"
    return "connection"


def json_path_get(data: Any, path: str) -> tuple[bool, Any]:
    """Resolve a dotted path (list indices allowed, e.g. ``items.0.id``)."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def evaluate_assertion(body: str, assertion: Assertion) -> str | None:
    """Return None when the assertion holds, otherwise a short failure reason."""
    if assertion.contains is not None:
        return None if assertion.contains in body else f"body does not contain {assertion.contains!r}"
    if assertion.regex is not None:
        return None if re.search(assertion.regex, body) else f"body does not match /{assertion.regex}/"
    if assertion.json_path is not None:
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return "body is not valid JSON"
        found, value = json_path_get(data, assertion.json_path)
        if not found:
            return f"JSON path {assertion.json_path!r} missing"
        if assertion.equals is not None and value != assertion.equals:
            return f"JSON path {assertion.json_path!r} = {value!r}, expected {assertion.equals!r}"
        return None
    return "empty assertion"


def cert_days_left(host: str, port: int = 443, timeout_s: float = 10.0) -> float:
    """Days until the server certificate's notAfter. Raises on handshake failure."""
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout_s) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
    not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), UTC)
    return round((not_after - _now()).total_seconds() / 86400, 2)


def check_endpoint(ep: Endpoint) -> CheckResult:
    """Run one HTTP check. Never raises: failures become a CheckResult with an error class."""
    ts = _now()
    req = urllib.request.Request(ep.url, method=ep.method, headers={"User-Agent": USER_AGENT})
    status: int | None = None
    body = ""
    start = time.perf_counter()
    try:
        try:
            with urllib.request.urlopen(req, timeout=ep.timeout_s) as resp:  # noqa: S310
                status = resp.status
                body = resp.read(MAX_BODY_BYTES).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:  # non-2xx still carries a status and body
            status = exc.code
            body = exc.read(MAX_BODY_BYTES).decode("utf-8", errors="replace") if exc.fp else ""
    except Exception as exc:  # noqa: BLE001 - every failure is data here
        latency = (time.perf_counter() - start) * 1000
        return CheckResult(ts, ep.name, False, None, round(latency, 1),
                           classify_exception(exc), detail=str(exc)[:200])
    latency = round((time.perf_counter() - start) * 1000, 1)

    cert_left = None
    if ep.check_tls and urlparse(ep.url).scheme == "https":
        parsed = urlparse(ep.url)
        try:
            cert_left = cert_days_left(parsed.hostname or "", parsed.port or 443, ep.timeout_s)
        except Exception as exc:  # noqa: BLE001
            return CheckResult(ts, ep.name, False, status, latency, "tls", None,
                               f"TLS check failed: {str(exc)[:160]}")

    error_class, detail = None, ""
    if status not in ep.expect_status:
        error_class = (
            "http_5xx" if status >= 500 else "http_4xx" if status >= 400 else "unexpected_status"
        )
        detail = f"status {status}, expected {ep.expect_status}"
    else:
        for assertion in ep.assertions:
            reason = evaluate_assertion(body, assertion)
            if reason:
                error_class, detail = "assertion_failed", reason
                break
    if error_class is None and ep.latency_budget_ms and latency > ep.latency_budget_ms:
        error_class, detail = "latency_budget", f"{latency:.0f} ms > budget {ep.latency_budget_ms:.0f} ms"
    return CheckResult(ts, ep.name, error_class is None, status, latency, error_class, cert_left, detail)


# --------------------------------------------------------------------------- status feeds

_STATUS_WORDS = ("investigating", "identified", "monitoring", "resolved", "update", "scheduled")


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def parse_statuspage(feed: str, data: dict[str, Any]) -> list[FeedIncident]:
    """Parse an Atlassian Statuspage ``/api/v2/summary.json`` or ``incidents.json`` document."""
    out = []
    for inc in data.get("incidents", []) or []:
        started = _parse_dt(inc.get("started_at") or inc.get("created_at"))
        if started is None:
            continue
        out.append(FeedIncident(
            feed=feed,
            incident_id=str(inc.get("id", "")),
            title=str(inc.get("name", "")),
            status=str(inc.get("status", "unknown")),
            impact=str(inc.get("impact", "unknown")),
            started_at=started,
            resolved_at=_parse_dt(inc.get("resolved_at")),
            url=str(inc.get("shortlink", "")),
        ))
    return out


def parse_rss(feed: str, xml_text: str) -> list[FeedIncident]:
    """Parse a status-page RSS history feed. Resolution is inferred from the item text."""
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        desc = (item.findtext("description") or "").lower()
        published = _parse_dt(item.findtext("pubDate"))
        if published is None:
            continue
        # Statuspage puts the latest update first in the description.
        hits = [(desc.find(w), w) for w in _STATUS_WORDS if w in desc]
        first_word = min(hits)[1] if hits else "unknown"
        status = "resolved" if first_word == "resolved" else first_word
        out.append(FeedIncident(
            feed=feed,
            incident_id=(item.findtext("guid") or item.findtext("link") or title).strip(),
            title=title,
            status=status,
            impact="unknown",
            started_at=published,
            resolved_at=published if status == "resolved" else None,
            url=(item.findtext("link") or "").strip(),
        ))
    return out


def fetch_feed(feed: StatusFeed) -> tuple[str | None, list[FeedIncident]]:
    """Return (overall indicator or None, incidents). Raises on network/parse failure."""
    req = urllib.request.Request(feed.url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=feed.timeout_s) as resp:  # noqa: S310
        text = resp.read(2 * MAX_BODY_BYTES).decode("utf-8", errors="replace")
    if feed.kind == "statuspage":
        data = json.loads(text)
        indicator = (data.get("status") or {}).get("indicator")
        return indicator, parse_statuspage(feed.name, data)
    return None, parse_rss(feed.name, text)
