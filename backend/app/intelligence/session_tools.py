"""Stage 2 tools over the bounded snapshot the browser sends with each question."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field

from app.intelligence.agent import NoArgs, Tool

LAYERS = Literal["imagery", "terrain", "buildings", "roads", "railways", "bridges", "tunnels", "parks", "water", "facilities"]


class SearchArgs(NoArgs):
    query: str = Field(default="", max_length=80)


class NameArgs(NoArgs):
    name: str = Field(min_length=1, max_length=80)


class NearArgs(NoArgs):
    radius_m: float = Field(default=300, gt=0, le=2000, allow_inf_nan=False)


def _named_buildings(session: dict) -> list[dict]:
    data = session.get("buildings")
    return [b for b in data.get("named", []) if isinstance(b, dict)] if isinstance(data, dict) else []


def _point(item: object) -> tuple[float, float] | None:
    try:
        lon, lat = item["center"]  # type: ignore[index]
        return float(lat), float(lon)
    except (KeyError, TypeError, ValueError):
        return None


class EnvArgs(NoArgs):
    domain: Literal["air_quality", "weather", "temperature", "noise"]


class LayerArgs(NoArgs):
    layer: LAYERS
    enabled: bool


class FlyArgs(NoArgs):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


class CityArgs(NoArgs):
    city: str = Field(min_length=2, max_length=80)


def _missing(reason: str) -> dict:
    return {"available": False, "reason": reason}


def session_tools(session: dict) -> list[Tool]:
    city = session.get("city") if isinstance(session.get("city"), dict) else {}

    def buildings(query: str):
        data = session.get("buildings")
        if not isinstance(data, dict):
            return _missing("No building data is loaded for this view.")
        named = [b for b in data.get("named", []) if isinstance(b, dict)]
        hits = [b for b in named if query.lower() in f"{b.get('name')} {b.get('category')}".lower()]
        return {"loaded_total": data.get("total"), "named_searched": len(named), "matches": len(hits),
                "results": hits[:15], "note": "Only named buildings loaded around this view are searchable."}

    def selected():
        return session.get("selected") or _missing("Nothing is selected on the map.")

    def infrastructure():
        return session.get("infrastructure") or _missing("No infrastructure data is loaded.")

    def environment(domain: str):
        env = session.get("environment")
        if not isinstance(env, dict) or not env.get(domain):
            return _missing(f"No {domain} data is loaded.")
        try:
            moved = abs(env["lat"] - city["lat"]) > 0.5 or abs(env["lon"] - city["lon"]) > 0.5
        except (KeyError, TypeError):
            moved = True
        if moved:
            return _missing("Loaded environment data belongs to a different or unknown location.")
        return {"retrieved_at": env.get("retrieved_at"), domain: env[domain]}

    def in_view():
        view = session.get("viewport")
        if not isinstance(view, dict) or not all(k in view for k in ("south", "west", "north", "east")):
            return _missing("The current viewport is unknown (tilted toward the horizon, or map not open).")
        inside = [b for b in _named_buildings(session) if (p := _point(b))
                  and view["south"] <= p[0] <= view["north"] and view["west"] <= p[1] <= view["east"]]
        return {"viewport": view, "matches": len(inside), "results": inside[:15],
                "note": "Named, loaded buildings only; unnamed buildings are not counted."}

    def details(name: str):
        hits = [b for b in _named_buildings(session) if name.lower() in str(b.get("name", "")).lower()]
        return {"matches": len(hits), "results": hits[:5]} if hits else _missing("No loaded building has that name.")

    def near_selected(radius_m: float):
        chosen = session.get("selected")
        try:
            at = chosen["coordinates"]
            lat, lon = float(at["lat"]), float(at["lon"])
        except (KeyError, TypeError, ValueError):
            return _missing("Select a building or feature on the map first.")
        found = []
        for item in [*_named_buildings(session), *session.get("points", [])]:
            if (p := _point(item)):
                metres = 111_320 * math.hypot(p[0] - lat, (p[1] - lon) * math.cos(math.radians(lat)))
                if metres <= radius_m:
                    found.append({"name": item.get("name"), "kind": item.get("kind", "building"),
                                  "distance_m": round(metres)})
        found.sort(key=lambda f: f["distance_m"])
        return {"radius_m": radius_m, "matches": len(found), "results": found[:15],
                "note": "Straight-line distance between centres, named items only."}

    def previous():
        return session.get("previous") or _missing("No earlier results for this city and scenario.")

    def map_context():
        return {k: session.get(k) for k in ("city", "camera", "viewport", "layers")}

    return [
        Tool("search_buildings", "Search named buildings loaded near the current view.", SearchArgs, buildings),
        Tool("get_selected_feature", "Details of the building or feature the user selected.", NoArgs, selected),
        Tool("get_infrastructure", "Counts and names of loaded roads, facilities and other features.", NoArgs, infrastructure),
        Tool("get_environment", "Environmental readings for the current city.", EnvArgs, environment),
        Tool("get_map_context", "City, camera position and map layer states.", NoArgs, map_context),
        Tool("buildings_in_view", "Named buildings inside what the map currently shows.", NoArgs, in_view),
        Tool("get_building_details", "Attributes of a loaded building, by name.", NameArgs, details),
        Tool("features_near_selected", "Named features near the selected building.", NearArgs, near_selected),
        Tool("get_previous_results", "Tool results from the previous question, for follow-ups.", NoArgs, previous),
        Tool("set_layer", "Show or hide a map layer.", LayerArgs,
             lambda layer, enabled: {"type": "set_layer", "target": layer, "enabled": enabled}, is_action=True),
        Tool("fly_to", "Move the camera to coordinates. The user must confirm.", FlyArgs,
             lambda lat, lon: {"type": "fly_to", "target": f"{lat}, {lon}", "lat": lat, "lon": lon, "confirm": True},
             is_action=True),
        Tool("change_city", "Switch to another city. The user must confirm.", CityArgs,
             lambda city: {"type": "change_city", "target": city, "confirm": True}, is_action=True),
    ]
