"""Comprehensive automated tests for Step 6.1: Disaster Simulation Foundation."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.disaster.ai_tools import answer_disaster_query
from app.disaster.lifecycle import InvalidTransitionError
from app.disaster.manager import (
    DisasterScenarioManager,
    ResourceLimitError,
    ScenarioNotFoundError,
)
from app.main import app
from app.schemas.disaster import (
    DisasterScenarioConfig,
    DisasterScenarioCreateRequest,
    DisasterScenarioUpdateRequest,
    GeoBoundingBox,
)


def _pune_bbox(half: float = 0.015) -> GeoBoundingBox:
    return GeoBoundingBox(
        south=round(18.5214 - half, 4),
        west=round(73.8545 - half, 4),
        north=round(18.5214 + half, 4),
        east=round(73.8545 + half, 4),
    )


def _make_req(
    stype: str = "FLOOD",
    *,
    name: str = "Pune Test Scenario",
    seed: int = 12345,
    dt: float = 10.0,
    max_duration_s: float = 50.0,
    half: float = 0.015,
    max_objects: int = 200,
    hz: float = 1.0,
) -> DisasterScenarioCreateRequest:
    return DisasterScenarioCreateRequest(
        scenario_type=stype,  # type: ignore[arg-type]
        name=name,
        location_name="Pune",
        location_id="pune:1",
        bbox=_pune_bbox(half),
        config=DisasterScenarioConfig(
            time_step_s=dt,
            max_duration_s=max_duration_s,
            random_seed=seed,
            max_objects=max_objects,
            target_update_hz=hz,
        ),
    )


def test_scenario_types_and_creation_and_provenance():
    mgr = DisasterScenarioManager(Settings(ollama_enabled=False))
    types = {t.scenario_type: t for t in mgr.get_scenario_types()}
    assert set(types.keys()) == {"FLOOD", "FIRE", "EARTHQUAKE", "EVACUATION"}
    # Step 6.2 FLOOD, Step 6.3 FIRE, Step 6.4 EARTHQUAKE active; EVACUATION stays framework-only
    assert types["FLOOD"].framework_only is False
    assert types["FIRE"].framework_only is False
    assert types["EARTHQUAKE"].framework_only is False
    assert types["EVACUATION"].framework_only is True

    rec = mgr.create_scenario(_make_req("FLOOD"))
    assert rec.scenario_id.startswith("dis-flood-")
    assert rec.status == "configured"
    assert rec.framework_only is True
    assert rec.provenance == "unavailable"
    assert rec.area_km2 > 0
    # Missing hazard dataset must stay honestly unavailable
    hazard_refs = [r for r in rec.input_refs if r.input_id.startswith("hazard_")]
    assert len(hazard_refs) == 1
    assert hazard_refs[0].available is False
    assert hazard_refs[0].provenance == "unavailable"


def test_deterministic_reproducibility_with_identical_seed():
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    a = mgr.create_scenario(_make_req("FIRE", seed=9876, dt=5.0, max_duration_s=30.0))
    b = mgr.create_scenario(_make_req("FIRE", seed=9876, dt=5.0, max_duration_s=30.0))
    c = mgr.create_scenario(_make_req("FIRE", seed=1111, dt=5.0, max_duration_s=30.0))

    for sid in (a.scenario_id, b.scenario_id, c.scenario_id):
        mgr.validate_scenario(sid)
        for _ in range(3):
            mgr.step(sid)

    sa = mgr.get_state(a.scenario_id)
    sb = mgr.get_state(b.scenario_id)
    sc = mgr.get_state(c.scenario_id)
    assert sa.rng_state_digest == sb.rng_state_digest
    assert sa.sim_time_s == sb.sim_time_s == 15.0
    assert sa.rng_state_digest != sc.rng_state_digest
    assert sa.hazard_outputs == {}

    # Reset restores exact t=0 initial digest deterministically
    r0 = mgr.reset(a.scenario_id)
    assert r0.sim_time_s == 0.0
    assert r0.step_count == 0
    for _ in range(3):
        mgr.step(a.scenario_id)
    assert mgr.get_state(a.scenario_id).rng_state_digest == sa.rng_state_digest


def test_lifecycle_transitions_pause_resume_complete_stop_delete():
    mgr = DisasterScenarioManager(Settings(ollama_enabled=False))
    rec = mgr.create_scenario(_make_req("EARTHQUAKE", dt=20.0, max_duration_s=40.0))

    # Cannot start before validation
    with pytest.raises(InvalidTransitionError):
        mgr.start(rec.scenario_id)
    # Cannot resume when not paused
    with pytest.raises(InvalidTransitionError):
        mgr.resume(rec.scenario_id)

    v = mgr.validate_scenario(rec.scenario_id)
    assert v.valid is True
    assert v.status == "validated"

    s1 = mgr.start(rec.scenario_id)
    assert s1.status == "running"

    # Cannot reconfigure while running
    with pytest.raises(InvalidTransitionError):
        mgr.update_scenario(rec.scenario_id, DisasterScenarioUpdateRequest(name="Blocked"))

    p1 = mgr.pause(rec.scenario_id)
    assert p1.status == "paused"

    st1 = mgr.step(rec.scenario_id)
    assert st1.sim_time_s == 20.0
    assert st1.status == "paused"

    r1 = mgr.resume(rec.scenario_id)
    assert r1.status == "running"

    # Reaching max_duration_s transitions cleanly to completed
    st2 = mgr.step(rec.scenario_id)
    assert st2.sim_time_s == 40.0
    assert st2.status == "completed"

    stopped = mgr.stop(rec.scenario_id)
    assert stopped.status == "stopped"
    assert stopped.active_objects == 0

    mgr.delete_scenario(rec.scenario_id)
    with pytest.raises(ScenarioNotFoundError):
        mgr.get_scenario(rec.scenario_id)


def test_resource_limits_bbox_concurrency_and_event_cap():
    settings = Settings(
        ollama_enabled=False,
        disaster_max_area_km2=50.0,
        disaster_max_concurrent_scenarios=2,
        disaster_max_event_history=20,
        disaster_max_objects=500,
    )
    mgr = DisasterScenarioManager(settings)

    # Oversized bounding box rejected
    with pytest.raises(ResourceLimitError):
        mgr.create_scenario(_make_req("FLOOD", half=0.5))

    # Oversized objects rejected
    with pytest.raises(ResourceLimitError):
        mgr.create_scenario(_make_req("FLOOD", max_objects=5000))

    # time_step > max_duration rejected
    with pytest.raises(ResourceLimitError):
        mgr.create_scenario(_make_req("FLOOD", dt=60.0, max_duration_s=30.0))

    # Concurrent running cap enforced
    s1 = mgr.create_scenario(_make_req("FLOOD", name="S1"))
    s2 = mgr.create_scenario(_make_req("FIRE", name="S2"))
    s3 = mgr.create_scenario(_make_req("EVACUATION", name="S3"))
    for s in (s1, s2, s3):
        mgr.validate_scenario(s.scenario_id)
    mgr.start(s1.scenario_id)
    mgr.start(s2.scenario_id)
    with pytest.raises(ResourceLimitError):
        mgr.start(s3.scenario_id)

    # Event history stays strictly bounded by max_event_history=20
    s_ev = mgr.create_scenario(_make_req("FLOOD", name="EvCap", dt=1.0, max_duration_s=100.0))
    mgr.validate_scenario(s_ev.scenario_id)
    for _ in range(30):
        mgr.step(s_ev.scenario_id)
    assert len(mgr.get_events(s_ev.scenario_id, limit=50)) == 20


def test_offline_ai_tools_grounded_without_ollama():
    settings = Settings(ollama_enabled=False)
    mgr = DisasterScenarioManager(settings)
    rec = mgr.create_scenario(_make_req("FLOOD", name="Mutha Basin"))
    mgr.validate_scenario(rec.scenario_id)
    mgr.step(rec.scenario_id)

    q_cfg = asyncio.run(
        answer_disaster_query(mgr, settings, prompt="Explain this scenario config", scenario_id=rec.scenario_id, use_ollama=False)
    )
    assert q_cfg.tool_called == "explain_scenario_config"
    assert q_cfg.used_ollama is False
    assert "framework_only=True" in q_cfg.summary

    q_in = asyncio.run(
        answer_disaster_query(mgr, settings, prompt="What input datasets are available?", scenario_id=rec.scenario_id, use_ollama=False)
    )
    assert q_in.tool_called == "summarize_input_data"
    assert "unavailable" in q_in.summary.lower()

    q_lim = asyncio.run(
        answer_disaster_query(mgr, settings, prompt="What are the limitations and provenance?", scenario_id=rec.scenario_id, use_ollama=False)
    )
    assert q_lim.tool_called == "explain_provenance_and_limitations"
    assert "UNAVAILABLE" in q_lim.summary

    q_ev = asyncio.run(
        answer_disaster_query(mgr, settings, prompt="Summarize scenario events", scenario_id=rec.scenario_id, use_ollama=False)
    )
    assert q_ev.tool_called == "summarize_scenario_events"
    assert "No domain hazard outputs" in q_ev.summary


def test_disaster_api_endpoints_error_handling_and_regressions():
    client = TestClient(app)

    st = client.get("/api/v1/disaster/status")
    assert st.status_code == 200
    assert st.json()["framework_only"] is True

    types_r = client.get("/api/v1/disaster/scenario-types")
    assert types_r.status_code == 200
    assert len(types_r.json()) == 4

    # Invalid bounding box (north < south) -> 422
    bad = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "FLOOD",
            "name": "Bad Box",
            "location_name": "Pune",
            "bbox": {"south": 18.6, "west": 73.8, "north": 18.5, "east": 73.9},
        },
    )
    assert bad.status_code == 422

    # Missing scenario -> 404
    assert client.get("/api/v1/disaster/scenarios/nonexistent-id").status_code == 404

    # Full lifecycle via HTTP
    created = client.post(
        "/api/v1/disaster/scenarios",
        json={
            "scenario_type": "EVACUATION",
            "name": "API Evac Test",
            "location_name": "Mumbai",
            "bbox": {"south": 18.91, "west": 72.82, "north": 18.93, "east": 72.84},
            "config": {"time_step_s": 10, "max_duration_s": 100, "random_seed": 7},
        },
    )
    assert created.status_code == 201
    sid = created.json()["scenario_id"]

    # Illegal start before validate -> 409
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/start").status_code == 409
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/validate").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/start").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/step").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/state").json()["step_count"] == 1
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/pause").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/resume").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/stop").status_code == 200
    assert client.post(f"/api/v1/disaster/scenarios/{sid}/reset").status_code == 200
    assert client.get(f"/api/v1/disaster/scenarios/{sid}/events").status_code == 200
    assert client.delete(f"/api/v1/disaster/scenarios/{sid}").status_code == 204

    # Step 4 Traffic & Step 5 Environment regressions remain intact
    assert client.get("/api/v1/traffic/status").status_code == 200
    assert client.get("/api/v1/environment/status").status_code == 200
