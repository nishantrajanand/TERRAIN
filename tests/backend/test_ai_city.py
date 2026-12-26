"""The city sent with each request is the city in the answer."""
import asyncio
from types import SimpleNamespace as NS

from app.intelligence.router import city_answer

Q = "What city am I currently viewing?"


def test_city_follows_each_request():
    for city in ("Pune", "New York", "London", "Pune"):
        assert city_answer(Q, city) == f"You are currently viewing {city}."
    assert "no `city` value" in city_answer(Q, None)
    assert city_answer("Compare flood results for the current city", "Pune") is None
    assert city_answer("Which city is this simulation running in?", "Pune", "London").endswith("London.")


def test_endpoint_uses_payload_city_without_a_model():
    from app.api.v1.endpoints.ai import AgentRequest, ai_agent

    for city in ("Pune", "New York"):
        payload = AgentRequest(messages=[{"role": "user", "content": Q}], city=city)
        out = asyncio.run(ai_agent(payload, None, None, None, None, None, None, None, None))
        assert out["answer"] == f"You are currently viewing {city}."
