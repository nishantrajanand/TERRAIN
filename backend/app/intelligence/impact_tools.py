"""Stage 4: join stored per-building screening results to loaded buildings by ID. Nothing is recalculated."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field

from app.intelligence.agent import NoArgs, Tool

LIMIT = 12


class ImpactArgs(NoArgs):
    scenario_id: str = Field(min_length=1, max_length=128)
    scope: Literal["all", "viewport", "selected", "radius"] = "all"
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lon: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    radius_m: float = Field(default=300, gt=0, le=5000, allow_inf_nan=False)


def _footprints(session: dict) -> dict[str, tuple[float, float]]:
    out = {}
    data = session.get("buildings")
    for row in (data.get("footprints") or []) if isinstance(data, dict) else []:
        try:
            out[str(row[0])] = (float(row[2]), float(row[1]))
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    return out


def _selected_id(session: dict) -> str | None:
    chosen = session.get("selected")
    if not isinstance(chosen, dict):
        return None
    intel = chosen.get("intelligence") if isinstance(chosen.get("intelligence"), dict) else {}
    value = intel.get("building_id") or chosen.get("building_id") or chosen.get("id")
    return str(value) if value else None


def _row(kind: str, item) -> tuple[bool, float, dict]:
    base = {"building_id": item.building_id, "name": item.name}
    if kind == "FLOOD":
        return item.exposed, item.estimated_depth_m or 0.0, {
            **base, "depth_m": item.estimated_depth_m, "class": item.exposure_category}
    if kind == "FIRE":
        return item.exposed, item.relative_heat_index, {
            **base, "class": item.exposure_category, "in_fire_zone": item.in_fire_zone,
            "relative_heat_index": item.relative_heat_index, "distance_to_fire_m": item.distance_to_fire_m}
    return item.shaking_category != "none", item.shaking_index, {
        **base, "class": item.shaking_category, "shaking_index": item.shaking_index,
        "vulnerability": item.vulnerability_indicator}


METHODS = {
    "FLOOD": "Estimated depth at the terrain cell under each building's centre point.",
    "FIRE": "Centre-point proximity and relative-heat screening; not an ignition prediction.",
    "EARTHQUAKE": "Centre-point shaking screening; not a damage or collapse prediction.",
}


def impact_tools(session: dict, *, city: str | None, manager, flood, fire, earthquake) -> list[Tool]:
    def impacts(scenario_id: str, scope: str, lat: float | None, lon: float | None, radius_m: float):
        record = manager.get_scenario(scenario_id)
        kind = record.scenario_type
        if kind not in METHODS:
            raise ValueError("Building impacts exist only for flood, fire and earthquake scenarios.")
        meta = {"scenario": record.name, "scenario_id": scenario_id, "type": kind, "city": record.location_name,
                "scenario_updated_at": record.updated_at, "method": METHODS[kind]}

        def missing(reason: str):
            return {**meta, "available": False, "reason": reason}

        if not city or record.location_name != city:
            return missing("The scenario's city does not match the city on screen.")
        if kind == "FLOOD":
            items = flood.get_last_exposure(scenario_id).buildings
        elif kind == "FIRE":
            items = fire.get_last_exposure(scenario_id).buildings
        else:
            items = earthquake.get_buildings(scenario_id).items
        if not items:
            return missing("No per-building result is stored. Run building exposure for this scenario first.")

        places = _footprints(session)
        wanted: set[str] | None = None
        if scope == "selected":
            chosen = _selected_id(session)
            if not chosen:
                return missing("No building is selected on the map.")
            wanted = {chosen}
        elif scope == "viewport":
            v = session.get("viewport")
            if not isinstance(v, dict) or not all(k in v for k in ("south", "west", "north", "east")):
                return missing("The viewport is unknown, for example when the horizon is visible. Use scope radius.")
            wanted = {i for i, (y, x) in places.items()
                      if v["south"] <= y <= v["north"] and v["west"] <= x <= v["east"]}
        elif scope == "radius":
            if lat is None or lon is None:
                return missing("A radius query needs lat and lon.")
            wanted = {i for i, (y, x) in places.items() if 111_320 * math.hypot(
                y - lat, (x - lon) * math.cos(math.radians(lat))) <= radius_m}

        rows = [_row(kind, i) for i in items if wanted is None or i.building_id in wanted]
        hit = sorted((r for r in rows if r[0]), key=lambda r: r[1], reverse=True)
        data = session.get("buildings") if isinstance(session.get("buildings"), dict) else {}
        coverage = {"stored_results": len(items), "screened_in_scope": len(rows), "loaded_buildings": data.get("total")}
        if wanted is not None:
            coverage["in_scope"] = len(wanted)
            coverage["in_scope_not_screened"] = len(wanted) - len({r[2]["building_id"] for r in rows})
        return {**meta, "available": True, "scope": scope, "coverage": coverage, "affected": len(hit),
                "listed": min(len(hit), LIMIT),
                "warning": "Covers only submitted buildings, not the whole area. Unscreened is not the same as safe.",
                "buildings": [r[2] for r in hit[:LIMIT]]}

    return [Tool("get_building_impacts",
                 "Which buildings a flood, fire or earthquake scenario affects: all screened, in the viewport, "
                 "the selected one, or within a radius of coordinates. Call once per scenario to compare hazards.",
                 ImpactArgs, impacts)]
