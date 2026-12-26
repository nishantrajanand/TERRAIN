"""Deterministic retrieval: decide which read tools must run before the model answers."""
import re

HAZARDS = ("FLOOD", "FIRE", "EARTHQUAKE")
ENV = {"air_quality": r"air|pollut|environment", "weather": r"weather|rain|environment",
       "temperature": r"temperat|environment", "noise": r"noise|environment"}


def route(question: str, scenarios: list[dict], city: str | None, selected_id: str | None):
    q = question.lower()
    has = lambda pattern: re.search(pattern, q) is not None
    calls: list[tuple[str, dict]] = []
    missing: list[str] = []
    if has(r"\bcity\b|viewing|session|verify|still match"):
        calls += [("get_context", {}), ("get_map_context", {})]
    wanted = [h for h in HAZARDS if has({"FLOOD": "flood|inundat", "FIRE": r"\bfire", "EARTHQUAKE": "quake|seismic|shak"}[h])]
    if not wanted and has(r"hazard|affected|exposure|scenario|stale"):
        wanted = list(HAZARDS)
    scope = "viewport" if has(r"viewport|visible|my view|in view") else "selected" if has(r"selected|this building") else "all"
    for kind in wanted:
        matches = [s for s in scenarios if s["type"] == kind and s["city"] == city]
        if not matches:
            missing.append(f"No {kind.lower()} scenario exists for the active city.")
            continue
        pick = next((s for s in matches if s["scenario_id"] == selected_id),
                    max(matches, key=lambda s: str(s["updated_at"])))
        calls.append(("get_hazard_results", {"scenario_id": pick["scenario_id"]}))
        calls.append(("get_building_impacts", {"scenario_id": pick["scenario_id"], "scope": scope}))
    if has(r"infrastructure|road|hospital|facilit"):
        calls.append(("get_infrastructure", {}))
    calls += [("get_environment", {"domain": d}) for d, pattern in ENV.items() if has(pattern)]
    if has(r"traffic|congest"):
        calls.append(("get_traffic", {}))
    if has(r"building") and not wanted:
        calls.append(("buildings_in_view", {}))
    moving = re.search(r"(?:switch|take me|change city|go) to ([a-z][a-z .'-]{1,40}?)(?=,|\.|$| and )", q)
    if moving and not has(r"building|selected"):
        calls = [c for c in calls if c[0] in ("get_context", "get_map_context")]
        calls.append(("change_city", {"city": moving.group(1).strip().title()}))
        missing.append("Data for the new city can be read only after the user confirms the change and asks again.")
    return calls, missing


CITY_QUESTION = re.compile(
    r"\b(?:what|which) (?:city|location)\b.{0,60}?\b(?:view|selected|open|current|active|looking|am i|running|in\b)"
    r"|\bwhich city is\b|\bcurrent city\b|\bwhere is my (?:current )?map\b")


def city_answer(question: str, city: str | None, scenario_city: str | None = None) -> str | None:
    """Answer a pure city question from request state, or None if it asks for something else."""
    q = question.lower()
    if len(q) > 200 or not CITY_QUESTION.search(q) or re.search(r"building|flood|fire|quake|traffic|weather|compare", q):
        return None
    if re.search(r"simulation|scenario", q):
        return (f"The selected simulation is for {scenario_city}." if scenario_city
                else "No disaster scenario is selected (scenario_id is missing), so I can't name its city.")
    if city and city.strip():
        return f"You are currently viewing {city.strip()}."
    return "The request has no `city` value, so no city is selected in this TERRAIN session. Select a city and ask again."
