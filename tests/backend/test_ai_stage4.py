"""Stage 4, deterministic fixtures and no real Ollama."""
from types import SimpleNamespace as NS

import pytest

from app.intelligence.impact_tools import impact_tools


def item(i, depth):
    return NS(building_id=i, name=None, exposed=depth > 0, estimated_depth_m=depth, exposure_category="x")


def run(session, items=(item("a", 0.2), item("b", 0.9), item("c", 0)), city="Pune", **args):
    manager = NS(get_scenario=lambda _: NS(name="s", scenario_type="FLOOD", location_name="Pune", updated_at="t"))
    flood = NS(get_last_exposure=lambda _: NS(buildings=list(items)))
    tool = impact_tools(session, city=city, manager=manager, flood=flood, fire=None, earthquake=None)[0]
    return tool.run(**tool.args(scenario_id="1", **args).model_dump())


SESSION = {"viewport": {"south": 0, "west": 0, "north": 1, "east": 1}, "selected": {"building_id": "c"},
           "buildings": {"total": 3, "footprints": [["a", 0.5, 0.5], ["b", 5, 5], ["z", 0.6, 0.6]]}}


def test_all_sorted_by_depth():
    out = run({})
    assert [b["building_id"] for b in out["buildings"]] == ["b", "a"] and out["affected"] == 2


def test_viewport_joins_by_id_and_reports_unscreened():
    out = run(SESSION, scope="viewport")
    assert [b["building_id"] for b in out["buildings"]] == ["a"]
    assert out["coverage"]["in_scope_not_screened"] == 1


def test_selected_radius_and_unavailable_cases():
    assert run(SESSION, scope="selected")["affected"] == 0
    assert run(SESSION, scope="radius", lat=5, lon=5)["buildings"][0]["building_id"] == "b"
    assert not run(SESSION, city="Mumbai")["available"]
    assert not run({}, scope="viewport")["available"]
    assert not run(SESSION, items=())["available"]


def test_bad_coordinates_rejected():
    with pytest.raises(ValueError):
        run(SESSION, scope="radius", lat=999, lon=0)
