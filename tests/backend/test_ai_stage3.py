"""Stage 3, scripted model only (no real Ollama)."""
import asyncio

from app.intelligence.agent import run_agent
from app.intelligence.session_tools import session_tools
from test_ai_agent import Scripted

SESSION = {"viewport": {"south": 0, "west": 0, "north": 1, "east": 1},
           "selected": {"coordinates": {"lat": 0.5, "lon": 0.5}},
           "buildings": {"total": 2, "named": [{"name": "In", "center": [0.5, 0.5001]}, {"name": "Out", "center": [5, 5]}]},
           "previous": {"results": [{"name": "buildings_in_view", "data": "x"}]}}


def run(*calls, session=SESSION, messages=None, client=None):
    tools = {t.name: t for t in session_tools(session)}
    return asyncio.run(run_agent(client or Scripted(*calls), model="m", tools=tools, context_length=4096,
                                 messages=messages or [{"role": "user", "content": "q"}], keep_alive="1m"))


def test_multi_step_view_nearby_details_and_followup():
    out = run(("buildings_in_view", {}), ("features_near_selected", {"radius_m": 100}),
              ("get_building_details", {"name": "out"}), ("get_previous_results", {}))
    data = [u["data"] for u in out["tools_used"]]
    assert '"matches": 1' in data[0] and '"distance_m": 11' in data[1] and "Out" in data[2] and "buildings_in_view" in data[3]


def test_missing_viewport_and_repeat_calls():
    out = run(("buildings_in_view", {}), ("buildings_in_view", {}), session={})
    first, repeat = out["tools_used"]
    assert '"available": false' in first["data"] and "not run again" in repeat["data"]


def test_long_history_is_trimmed_but_keeps_the_question():
    client = Scripted()
    run(client=client, messages=[{"role": "user", "content": "a" * 9000}, {"role": "user", "content": "latest"}])
    assert [m["content"] for m in client.seen[0][1:]] == ["latest"]
