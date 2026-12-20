import pytest

from relmon.providers import ProviderError, StubProvider, get_provider
from relmon.providers import anthropic as anthropic_mod
from relmon.providers import mistral as mistral_mod
from relmon.providers import openai as openai_mod
from relmon.summarize import REQUIRED_HEADINGS, build_prompt, is_valid_narrative, summarize

FACTS = {
    "date": "2026-01-13",
    "new_since_yesterday": [{"label": "upstream cloudco", "findings": [{
        "type": "upstream_correlation", "target": "storage-api", "severity": "critical",
        "status": "new", "upstream": "cloudco",
        "title": "storage-api: 3 failure(s) during upstream incident 'Outage' (cloudco)",
        "evidence": {"incident_title": "Outage", "incident_id": "i1"}}]}],
    "ongoing": [{"label": "auth-api", "findings": [{
        "type": "recurring_flake", "target": "auth-api", "severity": "warning",
        "status": "ongoing", "upstream": None,
        "title": "auth-api: fails around 03:00 UTC on 4 of the last 7 days",
        "evidence": {"hour": 3, "first_seen": "2026-01-07"}}]}],
    "resolved_since_yesterday": [],
    "targets": [],
    "upstream_status": [],
}


def test_default_provider_is_openai_and_falls_back_to_stub_without_key():
    p = get_provider()
    assert isinstance(p, StubProvider)
    with pytest.raises(ProviderError):
        get_provider("openai", fallback_to_stub=False)


def test_unknown_provider_rejected():
    with pytest.raises(ProviderError):
        get_provider("nope")


@pytest.mark.parametrize("name,env", [("openai", "OPENAI_API_KEY"),
                                      ("mistral", "MISTRAL_API_KEY"),
                                      ("anthropic", "ANTHROPIC_API_KEY")])
def test_provider_selected_by_env_when_key_present(monkeypatch, name, env):
    monkeypatch.setenv("RELMON_PROVIDER", name)
    monkeypatch.setenv(env, "test-key")
    assert get_provider().name == name


def test_stub_narrative_separates_new_and_ongoing():
    text = StubProvider().complete("", build_prompt(FACTS))
    assert is_valid_narrative(text)
    new, rest = text.split("### Ongoing")
    assert "storage-api" in new and "auth-api" not in new
    assert "auth-api" in rest and "since 2026-01-07" in rest
    assert "03:00" in text.split("### Suggested next actions")[1]


def _fake_post(captured, reply):
    def fake(url, payload, headers, **kw):
        captured.update(url=url, payload=payload, headers=headers)
        return reply
    return fake


def test_openai_adapter_request_shape(monkeypatch):
    captured = {}
    monkeypatch.setattr(openai_mod, "post_json", _fake_post(
        captured, {"choices": [{"message": {"content": "hi"}}]}))
    p = openai_mod.OpenAIProvider(api_key="k")
    assert p.complete("sys", "user") == "hi"
    assert captured["url"].endswith("/chat/completions")
    assert captured["payload"]["messages"][0] == {"role": "system", "content": "sys"}
    assert captured["headers"]["Authorization"] == "Bearer k"


def test_mistral_adapter_request_shape(monkeypatch):
    captured = {}
    monkeypatch.setattr(mistral_mod, "post_json", _fake_post(
        captured, {"choices": [{"message": {"content": "hi"}}]}))
    assert mistral_mod.MistralProvider(api_key="k").complete("s", "u") == "hi"
    assert "api.mistral.ai" in captured["url"]


def test_anthropic_adapter_request_shape(monkeypatch):
    captured = {}
    monkeypatch.setattr(anthropic_mod, "post_json", _fake_post(
        captured, {"content": [{"type": "text", "text": "hi"}]}))
    assert anthropic_mod.AnthropicProvider(api_key="k").complete("s", "u") == "hi"
    assert captured["payload"]["system"] == "s"
    assert captured["headers"]["x-api-key"] == "k"


class _BadProvider:
    name, model = "bad", "m"

    def complete(self, system, prompt):
        return "Everything is fine!"  # missing the required headings


class _BrokenProvider:
    name, model = "broken", "m"

    def complete(self, system, prompt):
        raise RuntimeError("HTTP 500")


@pytest.mark.parametrize("prov", [_BadProvider(), _BrokenProvider()])
def test_summarize_falls_back_to_stub(prov):
    text, note = summarize(prov, FACTS)
    assert all(h in text for h in REQUIRED_HEADINGS)
    assert "stub used instead" in note


def test_summarize_accepts_valid_llm_output():
    class Good:
        name, model = "good", "m"

        def complete(self, system, prompt):
            return "### New since yesterday\nx\n### Ongoing\ny\n### Suggested next actions\n1. z"

    text, note = summarize(Good(), FACTS)
    assert note == "good (m)" and text.startswith("### New")


def test_hour_ranges():
    from relmon.providers.stub import hour_ranges

    assert hour_ranges([]) == "the day"
    assert hour_ranges([4, 5, 6]) == "04:00-06:59"
    assert hour_ranges(list(range(24))) == "00:00-23:59"
    assert hour_ranges([1, 3, 4]) == "01:00-01:59, 03:00-04:59"
