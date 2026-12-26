"""Regression tests: stale road assessments and hazard fingerprint coverage (SYNTHETIC fixtures)."""
from dataclasses import replace

import pytest

from app.disaster.evacuation.allocation import compute_hazard_revision_fingerprint
from app.disaster.evacuation.incident import FloodGridSnapshot, ResolvedIncidentSnapshot
from test_step653_allocation import (
    DemandZoneInput, EvacuationConfigureRequest, EvacuationDemandRequest,
    EvacuationSheltersRequest, IncidentConfig, ShelterInput,
    _attach_flood, _graph_oneway, _mk, _stack,
)


def test_hazard_change_after_assessment_rejects_allocation():
    m, flood, _, _, ev = _stack()
    fsc = _mk(m, "FLOOD", "Flood")
    _attach_flood(flood, fsc.scenario_id, [0.0] * 16)
    sc = _mk(m, "EVACUATION", "Evac")
    g = _graph_oneway()
    ev.configure(sc.scenario_id, EvacuationConfigureRequest(
        incident=IncidentConfig(incident_type="FLOOD", linked_scenario_id=fsc.scenario_id)))
    ev.assess_roads(sc.scenario_id, g)
    ev.set_demand(sc.scenario_id, EvacuationDemandRequest(zones=[
        DemandZoneInput(zone_id="z1", name="A", center_lat=18.520, center_lon=73.850, person_count=20)]))
    ev.set_shelters(sc.scenario_id, EvacuationSheltersRequest(shelters=[
        ShelterInput(shelter_id="s1", name="B", lat=18.520, lon=73.854,
                     capacity_persons=50, operational_status="OPEN")]), g)
    _attach_flood(flood, fsc.scenario_id, [2.0] * 16)  # hazard worsens
    with pytest.raises(ValueError, match="out of date"):
        ev.run_allocation(sc.scenario_id, g)
    ev.assess_roads(sc.scenario_id, g)
    assert ev.run_allocation(sc.scenario_id, g).summary.allocated_persons == 0


@pytest.mark.parametrize("field,value", [
    ("cell_height_m", 10.0), ("cell_width_m", 10.0), ("model_version", "v2"), ("complete", False)])
def test_fingerprint_covers_grid_metadata(field, value):
    base = FloodGridSnapshot(
        scenario_id="f", rows=1, cols=1, south=0, west=0, north=1, east=1,
        cell_height_m=5.0, cell_width_m=5.0, elevations=(1.0,), depths=(0.0,),
        model_version="v1", sim_time_s=0.0, updated_at="t")
    fp = lambda grid: compute_hazard_revision_fingerprint(
        [ResolvedIncidentSnapshot(incident_type="FLOOD", linked_ref=None, flood=grid)])
    assert fp(base) != fp(replace(base, **{field: value}))
