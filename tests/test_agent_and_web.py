"""The agent loop with a stand-in model, and the web API."""

import asyncio
import sys
import types
from types import SimpleNamespace as NS

from trendhunt.agent import ResearchAgent
from trendhunt.config import Settings


class FakeMessages:
    def __init__(self):
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            return NS(stop_reason="tool_use", model=kw["model"], content=[
                NS(type="text", text="Checking costs"),
                NS(type="tool_use", id="tu_1", name="estimate_landed_cost",
                   input={"unit_price": 10, "unit_currency": "CNY", "quantity": 100}),
            ])
        return NS(stop_reason="end_turn", model=kw["model"], content=[NS(type="text", text="## সারাংশ\nলাভজনক")])


def test_claude_loop_runs_tools_and_returns_report(monkeypatch):
    fake = FakeMessages()
    module = types.ModuleType("anthropic")
    module.AsyncAnthropic = lambda: NS(beta=NS(messages=fake))
    monkeypatch.setitem(sys.modules, "anthropic", module)
    s = Settings()
    s.browser = "http"
    s.claude_model = "claude-opus-5-5"
    steps = []
    result = asyncio.run(ResearchAgent(s, on_step=steps.append).run("spatula import?", "bn"))
    assert result.report.startswith("## সারাংশ")
    assert [st["tool"] for st in result.steps] == ["estimate_landed_cost"] and result.steps[0]["ok"]
    first, second = fake.calls
    assert first["thinking"] == {"type": "adaptive"} and first["fallbacks"] == "default"
    assert "Bangla" in first["system"]
    tool_result = second["messages"][2]["content"][0]  # user turn carrying the tool result
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "tu_1"


def test_web_api_token_and_cost(monkeypatch):
    from fastapi.testclient import TestClient

    import trendhunt.web as web

    monkeypatch.setattr(web.settings, "api_token", "s3cret-token")
    client = TestClient(web.app)
    assert client.get("/healthz").json()["ok"] is True
    assert "TrendHunt" in client.get("/").text
    body = {"unit_price": 10, "unit_currency": "CNY", "quantity": 100, "duty_pct": 25}
    assert client.post("/api/cost", json=body).status_code == 401
    ok = client.post("/api/cost", json=body, headers={"Authorization": "Bearer s3cret-token"})
    assert ok.status_code == 200 and ok.json()["quantity"] == 100
    assert client.get("/api/trends?geo=BDX", headers={"Authorization": "Bearer s3cret-token"}).status_code == 400
