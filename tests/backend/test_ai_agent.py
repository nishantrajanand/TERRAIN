"""Orchestration logic with a scripted model (not a real Ollama test)."""
import asyncio

from app.intelligence.agent import build_tools, run_agent


class Scripted:
    def __init__(self, *calls):
        self.calls, self.seen = list(calls), []

    async def chat_tools(self, *, messages, tools, **_):
        self.seen.append(messages)
        if self.calls:
            name, args = self.calls.pop(0)
            return {"message": {"role": "assistant", "tool_calls": [{"function": {"name": name, "arguments": args}}]}}
        return {"message": {"role": "assistant", "content": "done"}}


def run(*calls, **context):
    tools = build_tools(context, manager=None, flood=None, fire=None, earthquake=None, evacuation=None,
                        traffic=None, road_graph=lambda: None)
    return asyncio.run(run_agent(Scripted(*calls), model="m", messages=[{"role": "user", "content": "q"}],
                                 tools=tools, context_length=4096, keep_alive="1m"))


def test_runs_allowlisted_tool_with_session_context():
    out = run(("get_context", {}), city="Pune")
    assert out["answer"] == "done" and out["tools_used"][0]["ok"] and "Pune" in out["tools_used"][0]["data"]


def test_rejects_unknown_tools_and_bad_arguments():
    out = run(("run_shell", {"cmd": "rm"}), ("show_view", {"view": "admin"}), ("get_context", {"x": 1}))
    assert [u["ok"] for u in out["tools_used"]] == [False, False, False] and out["actions"] == []


def test_valid_action_is_returned_for_the_browser():
    assert run(("open_panel", {"panel": "traffic"}))["actions"] == [{"type": "open_panel", "target": "traffic"}]


def test_tool_rounds_are_bounded():
    assert len(run(*[("get_context", {})] * 20)["tools_used"]) == 4
