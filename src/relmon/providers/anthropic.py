from __future__ import annotations

import os

from .base import ProviderError, post_json


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.model = model or os.getenv("RELMON_MODEL") or "claude-haiku-5-5"
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")

    def complete(self, system: str, prompt: str) -> str:
        resp = post_json(
            "https://api.anthropic.com/v1/messages",
            {"model": self.model, "max_tokens": 1500, "temperature": 0.2, "system": system,
             "messages": [{"role": "user", "content": prompt}]},
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
        )
        return "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
