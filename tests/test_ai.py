import json
from datetime import date

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from cwp import providers
from cwp.ai import Writing, draft, extract
from cwp.cli import initialize
from cwp.config import Settings
from cwp.db import sessions
from cwp.demo import REGIONS, seed
from cwp.evidence import lookup, process
from cwp.models import AIRun, Report, Season
from cwp.reports import content, editions, schedule


class Fake:
    name = "mock"
    model = "unit-test"
    calls = 0
    fault = ""

    def generate(self, prompt, data, output):
        self.calls += 1
        payload = json.loads(data)
        if self.fault == "offline":
            raise TimeoutError
        if output.__name__ == "Candidate":
            assert set(payload) == {"source", "roster"}
            return json.dumps(
                {
                    "title": "News",
                    "countries": [],
                    "category": "trade",
                    "status": "unconfirmed",
                    "excerpt": payload["source"],
                }
            ), {}
        if output is Writing:
            lines = [
                {"id": i, "text": item["evidence"]["text"]} for i, item in payload["items"].items()
            ]
            if self.fault == "ids":
                lines[0]["id"] = "made-up"
            if self.fault == "amount":
                lines[0]["text"] = "They received $99999."
            return json.dumps({"passages": lines}), {}
        return json.dumps(
            {"verdicts": [{"id": i, "supported": self.fault != "unsupported"} for i in payload]}
        ), {}


def test_rewrite(engine):
    day = date(2026, 1, 12)
    initialize(engine, day)
    with sessions(engine).begin() as s:
        sid = s.scalar(select(Season.id))
        seed(s, sid)
        process(s, sid, REGIONS)
        schedule(s, sid, day)
        report = lookup(s, Report, sid, scope="world")
        original = editions(s, report)[0]
        heading = "Executive summary"
        first = content(s, original)[heading][0]
        for fault in ("ids", "offline", "amount", "unsupported"):
            fake = Fake()
            fake.fault = fault
            with pytest.raises(providers.ProviderError), s.begin_nested():
                draft(s, report, 1, fake, heading)
            assert original.state == "draft" and len(editions(s, report)) == 1
        fake = Fake()
        new = draft(s, report, 1, fake, heading)
        assert new.number == 2 and new.state == "draft"
        assert content(s, new)[heading][0]["ref"] == first["ref"]
        assert content(s, original)[heading][0] == first
        assert content(s, original)[heading] != content(s, new)[heading]
        assert draft(s, report, 2, fake, heading).id == new.id
        assert fake.calls == 2
        assert extract(s, sid, fake, first["ref"]).title == "News"
        assert len(list(s.scalars(select(AIRun)))) == 3


@pytest.mark.parametrize("backend", ["openai", "ollama"])
def test_transport(monkeypatch, backend):
    def stub(conn, path, body, headers):
        answer = '{"passages":[]}'
        if backend == "openai":
            assert conn.host == "api.openai.com" and path == "/v1/responses"
            assert not body["store"] and body["text"]["format"]["strict"]
            assert headers["Authorization"] == "Bearer test"
            return {
                "status": "completed",
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": answer}]}
                ],
            }
        assert not headers and conn.host == "127.0.0.1" and path == "/api/chat"
        assert body["format"] == Writing.model_json_schema()
        return {"done": True, "message": {"content": answer}}

    monkeypatch.setattr(providers, "post", stub)
    settings = Settings(ai_provider=backend, OPENAI_API_KEY=SecretStr("test"), ollama_model="local")
    provider = providers.configured(settings)
    assert providers.request(provider, "system", "{}", Writing)[0].passages == []


def test_disabled():
    with pytest.raises(providers.ProviderError):
        providers.configured(Settings(ai_provider="openai", OPENAI_API_KEY=None))
