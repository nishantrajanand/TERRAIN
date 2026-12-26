# Local assistant (first stage)
`POST /api/v1/ai/agent {messages, city?, scenario_id?}` returns `answer`, `tools_used`, `actions`.
Read tools: get_context, list_scenarios, get_hazard_results {scenario_id}, get_evacuation {scenario_id}, get_traffic.
View actions (nothing is changed): open_panel {disaster|traffic|environment}, show_view {geography|simulation|analytics}.
Unknown tools and invalid arguments are rejected; at most 4 tool rounds. When Ollama is not ready the old routes are used.

Not implemented: buildings, infrastructure and environment tools; city change, layer toggles, building focus and
confirmations; streaming; context beyond city and scenario. Not tested against a real Ollama model.

Run: `ollama serve`, then `uvicorn app.main:app --port 8000` (backend/) and `npm ci && npm run dev` (frontend/).
