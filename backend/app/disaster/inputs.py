"""Real-world input data reference interfaces for disaster scenarios (Step 6.1).

Never fabricates missing elevation, rainfall, building vulnerability, or hazard datasets.
Reports honest availability and provenance for each existing TERRAIN subsystem.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import Settings
from app.schemas.disaster import DisasterInputDataRef, DisasterType


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_HAZARD_DATASET_SLOTS: dict[DisasterType, tuple[str, str, str]] = {
    "FLOOD": (
        "hazard_flood_gauge",
        "Historical Flood & River Gauge Dataset",
        "m",
    ),
    "FIRE": (
        "hazard_fuel_dataset",
        "Fuel Load & Building Combustibility Dataset",
        "kg/m²",
    ),
    "EARTHQUAKE": (
        "hazard_seismic_dataset",
        "Seismic Fault & Soil Site-Class Dataset",
        "m/s²",
    ),
    "EVACUATION": (
        "hazard_shelters_dataset",
        "Designated Emergency Shelters & Population Dataset",
        "persons",
    ),
}


def build_input_refs(
    settings: Settings,
    *,
    scenario_type: DisasterType,
    location_name: str,
    center_lat: float,
    center_lon: float,
    traffic_network_built: bool = False,
) -> list[DisasterInputDataRef]:
    """Assemble honest input dataset references from existing TERRAIN subsystems."""
    now = _now_iso()
    refs: list[DisasterInputDataRef] = [
        DisasterInputDataRef(
            input_id="terrain_dem",
            dataset="elevation_dem",
            label="Terrain / Elevation DEM",
            source="AWS Terrarium DEM (CesiumJS terrain provider)",
            available=True,
            provenance="estimated",
            unit="m",
            timestamp=now,
            note="Global DEM tiles (~30 m); exact terrain sampling deferred to Steps 6.2–6.5.",
        ),
        DisasterInputDataRef(
            input_id="buildings",
            dataset="building_footprints",
            label="Building Geometry & Metadata",
            source="OpenFreeMap / TERRAIN Building Intelligence (Step 3)",
            available=True,
            provenance="estimated",
            unit="m / m²",
            timestamp=now,
            note=f"Viewport-streamed footprints for {location_name}; structural vulnerability data unavailable.",
        ),
        DisasterInputDataRef(
            input_id="roads",
            dataset="osm_road_network",
            label="OSM Road Network Graph",
            source="OpenFreeMap / TERRAIN Traffic Graph (Step 4)",
            available=traffic_network_built,
            provenance="derived" if traffic_network_built else "unavailable",
            unit="km / km/h",
            timestamp=now if traffic_network_built else None,
            note=(
                "Directed road graph built and ready."
                if traffic_network_built
                else "Road graph not yet built in Traffic module for this session."
            ),
        ),
        DisasterInputDataRef(
            input_id="weather_rainfall",
            dataset="open_meteo_weather",
            label="Weather, Rainfall & Wind",
            source=f"Open-Meteo API (Step 5 · CC BY 4.0 non-commercial) [{settings.open_meteo_weather_url}]",
            available=True,
            provenance="estimated",
            unit="mm / °C / km/h",
            timestamp=None,
            note=f"Modelled NWP interface ready for ({center_lat:.3f}, {center_lon:.3f}); live fetch triggered when domain engine executes.",
        ),
        DisasterInputDataRef(
            input_id="traffic_state",
            dataset="traffic_simulation_state",
            label="Traffic Simulation State",
            source="TERRAIN Native Traffic Engine (Step 4)",
            available=traffic_network_built,
            provenance="simulated" if traffic_network_built else "unavailable",
            unit="vehicles",
            timestamp=now if traffic_network_built else None,
            note=(
                "Simulated traffic state interface available (not live real-world traffic)."
                if traffic_network_built
                else "Start Traffic Simulation in Step 4 to provide live simulated traffic state."
            ),
        ),
    ]

    hid, hlabel, hunit = _HAZARD_DATASET_SLOTS[scenario_type]
    refs.append(
        DisasterInputDataRef(
            input_id=hid,
            dataset=hid,
            label=hlabel,
            source="None configured (planned for Steps 6.2–6.5)",
            available=False,
            provenance="unavailable",
            unit=hunit,
            timestamp=None,
            note="Not available in Step 6.1 — TERRAIN never fabricates hazard datasets.",
        )
    )
    return refs
