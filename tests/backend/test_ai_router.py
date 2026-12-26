from app.intelligence.router import route

SC = [{"scenario_id": k, "type": k, "city": "Pune", "updated_at": "1"} for k in ("FLOOD", "FIRE", "EARTHQUAKE")]


def names(question, city="Pune"):
    return [c[0] for c in route(question, SC, city, None)[0]]


def test_six_acceptance_questions():
    assert names("What city am I currently viewing in MIRROR? Identify the active city using the current map session data.") == ["get_context", "get_map_context"]
    for q in ("Analyze the buildings in my current viewport. Identify which buildings have available flood, fire and earthquake exposure results. Show the top 10 affected buildings for each hazard, explain the measurements and methods, and identify missing results.",
              "Compare the current flood, fire and earthquake scenarios. Show affected buildings, available measurements, data coverage, timestamps and limitations."):
        assert names(q).count("get_building_impacts") == 3
    moved = names("Switch to Pune, navigate to the city centre, show environmental and infrastructure information, and enable the relevant map layers. Ask for confirmation before changing the city or performing any action requiring confirmation.", "Mumbai")
    assert "change_city" in moved and "get_environment" not in moved
    follow = names("Identify the most affected buildings, explain their exposure, compare infrastructure and environmental conditions, and navigate to a relevant building.")
    assert {"get_building_impacts", "get_infrastructure", "get_environment"} <= set(follow)
    check = names("Verify that all results still match the active city and scenarios. Identify stale or missing data. Do not invent measurements or execute unsupported actions.")
    assert "get_context" in check and "get_hazard_results" in check


def test_other_city_scenarios_are_reported_missing():
    calls, missing = route("Compare all hazards", SC, "Delhi", None)
    assert calls == [] and len(missing) == 3
