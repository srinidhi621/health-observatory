import json

import httpx
import pytest

from health_observatory.providers import generate
from health_observatory.store import Store


@pytest.mark.parametrize("provider", ["openai", "anthropic", "compatible"])
def test_byok_sends_selected_excerpt_and_records_usage(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("HEALTH_AI_ENABLED", "1")
    prefix = "HEALTH_AI_WEEKLY_"
    for key, val in {
        "MODEL": "test-model",
        "PROVIDER": provider,
        "TOKENS": "432",
        "INPUT_USD_PER_M": "2",
        "OUTPUT_USD_PER_M": "4",
    }.items():
        monkeypatch.setenv(prefix + key, val)
    monkeypatch.setenv("HEALTH_AI_COMPATIBLE_URL", "http://localhost:11434/v1")
    monkeypatch.setattr("health_observatory.providers.read", lambda _: "example-value")

    def respond(req):
        body = json.loads(req.content)
        assert body["model"] == "test-model"
        assert body["messages"][-1]["content"] == "Synthetic weekly excerpt"
        if provider == "anthropic":
            assert body["max_tokens"] == 432
            assert req.url.host == "api.anthropic.com"
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "tool_use", "input": {"answer": "synthetic result"}}],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            )
        assert body["max_completion_tokens" if provider == "openai" else "max_tokens"] == 432
        assert req.url.host == ("api.openai.com" if provider == "openai" else "localhost")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"answer":"synthetic result"}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(
        "health_observatory.providers.httpx.HTTPTransport", lambda **_: httpx.MockTransport(respond)
    )
    store = Store(tmp_path / "private")
    with store.db(True) as db:
        result = generate("weekly", "Synthetic weekly excerpt", db)
        assert result.answer == "synthetic result"
        assert tuple(db.execute("SELECT input_tokens,output_tokens,cost_usd FROM ai_usage").fetchone()) == (
            10,
            5,
            pytest.approx(0.00004),
        )
