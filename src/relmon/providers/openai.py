from __future__ import annotations

import os

from .base import ProviderError, post_json


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.model = model or os.getenv("RELMON_MODEL") or "gpt-4.1-mini"
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is not set")

    def complete(self, system: str, prompt: str) -> str:
        resp = post_json(
            f"{self.base_url}/chat/completions",
            {"model": self.model, "temperature": 0.2,
             "messages": [{"role": "system", "content": system},
                          {"role": "user", "content": prompt}]},
            {"Authorization": f"Bearer {self.api_key}"},
        )
        return resp["choices"][0]["message"]["content"]
