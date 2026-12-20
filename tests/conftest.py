"""Shared fixtures: a local fake HTTP server so network checks are tested fully offline."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class FakeHandler(BaseHTTPRequestHandler):
    received: list[dict] = []

    def log_message(self, *args):  # keep pytest output clean
        pass

    def _send(self, code: int, body: str, ctype: str = "text/plain") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        FakeHandler.received.append({"path": self.path, "ua": self.headers.get("User-Agent")})
        if self.path == "/ok":
            self._send(200, "hello Example Domain")
        elif self.path == "/json":
            self._send(200, json.dumps({"status": {"indicator": "none"}, "items": [{"id": 7}]}),
                       "application/json")
        elif self.path == "/500":
            self._send(500, "boom")
        elif self.path == "/404":
            self._send(404, "nope")
        elif self.path == "/slow":
            time.sleep(0.3)
            self._send(200, "slow")
        elif self.path == "/statuspage":
            self._send(200, (FIXTURES / "statuspage_summary.json").read_text(), "application/json")
        elif self.path == "/rss":
            self._send(200, (FIXTURES / "history.rss").read_text(), "application/rss+xml")
        else:
            self._send(404, "unknown")

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        FakeHandler.received.append({"path": self.path,
                                     "body": self.rfile.read(length).decode()})
        self._send(200, "ok")


@pytest.fixture(scope="session")
def fake_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch):
    """Tests never use real providers or webhooks, even if the developer has keys exported."""
    for var in ("OPENAI_API_KEY", "MISTRAL_API_KEY", "ANTHROPIC_API_KEY",
                "RELMON_SLACK_WEBHOOK_URL", "RELMON_PROVIDER", "RELMON_MODEL"):
        monkeypatch.delenv(var, raising=False)
    FakeHandler.received.clear()
