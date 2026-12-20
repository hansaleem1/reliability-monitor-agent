"""LLM provider adapters, chosen by the RELMON_PROVIDER env var.

``openai`` is the default. When the chosen provider has no API key, the monitor falls back to
the deterministic ``stub`` provider so that it always runs offline (tests, CI, the nightly job
without secrets).
"""

from __future__ import annotations

import os
import sys

from .anthropic import AnthropicProvider
from .base import Provider, ProviderError
from .mistral import MistralProvider
from .openai import OpenAIProvider
from .stub import StubProvider

PROVIDERS = {
    "openai": OpenAIProvider,
    "mistral": MistralProvider,
    "anthropic": AnthropicProvider,
    "stub": StubProvider,
}


def get_provider(name: str | None = None, *, fallback_to_stub: bool = True) -> Provider:
    name = (name or os.getenv("RELMON_PROVIDER") or "openai").lower()
    if name not in PROVIDERS:
        raise ProviderError(f"unknown provider '{name}', choose from {sorted(PROVIDERS)}")
    try:
        return PROVIDERS[name]()
    except ProviderError as exc:
        if not fallback_to_stub:
            raise
        print(f"[relmon] {exc}; using the offline stub provider", file=sys.stderr)
        return StubProvider()


__all__ = ["Provider", "ProviderError", "get_provider", "PROVIDERS", "StubProvider"]
