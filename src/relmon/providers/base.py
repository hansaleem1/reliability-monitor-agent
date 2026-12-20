"""Provider interface and a tiny JSON-over-HTTPS helper (standard library only)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Protocol

from .. import USER_AGENT


class ProviderError(RuntimeError):
    pass


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, prompt: str) -> str:
        """Return the model's text reply."""
        ...


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str],
              timeout_s: float = 60.0, retries: int = 2) -> dict[str, Any]:
    data = json.dumps(payload).encode()
    hdrs = {"Content-Type": "application/json", "User-Agent": USER_AGENT, **headers}
    last: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:300] if exc.fp else ""
            last = ProviderError(f"HTTP {exc.code} from {url}: {body}")
            if exc.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError) as exc:
            last = ProviderError(f"request to {url} failed: {exc}")
        time.sleep(2 ** attempt)
    raise last or ProviderError("unknown provider error")
