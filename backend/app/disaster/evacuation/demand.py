"""Step 6.5.2: Explicit evacuation demand zones, cohorts, and release profiles.

Strict scientific honesty rules:
- Missing population stays UNAVAILABLE (never converted to 0).
- NEVER derives population from building count, floor area, type, or floors.
- Explicit zero demand is preserved and distinguished from missing demand.
- Person demand and vehicle demand cannot both be set on the same zone/cohort (no double counting).
- Persons-to-vehicles conversion uses deterministic ceiling rounding: ceil(persons / persons_per_vehicle).
- Departure profiles are USER_DEFINED release curves, NOT predictions of human behavior.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, model_validator, ConfigDict

from app.traffic.demand import DEFAULT_VEHICLE_MIX, VEHICLE_SPECS

MAX_DEMAND_ZONES = 50
MAX_DEMAND_COHORTS = 100

DemandSource = Literal["USER_DEFINED", "SOURCED", "ESTIMATED", "UNAVAILABLE"]
DemandMode = Literal["persons", "vehicles", "unavailable"]
DepartureProfile = Literal["IMMEDIATE", "STAGED_LINEAR", "EXPONENTIAL_WAVE"]

_VALID_VEHICLE_TYPES = frozenset(VEHICLE_SPECS.keys())


def _assert_finite(val: float, name: str) -> None:
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite.")


def _polygon_area_deg2(ring: list[list[float]]) -> float:
    n = len(ring)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


def persons_to_vehicles_ceil(person_count: int, persons_per_vehicle: float) -> int:
    """Deterministic conservative ceiling conversion from persons to vehicles."""
    if person_count <= 0:
        return 0
    return int(math.ceil(person_count / persons_per_vehicle))


def normalize_vehicle_mix(raw_mix: dict[str, float] | None) -> dict[str, float]:
    if not raw_mix:
        return {k: round(float(v), 4) for k, v in DEFAULT_VEHICLE_MIX.items()}
    total = 0.0
    cleaned: dict[str, float] = {}
    for k, v in raw_mix.items():
        if k not in _VALID_VEHICLE_TYPES:
            raise ValueError(f"Unsupported vehicle type '{k}'. Allowed: {sorted(_VALID_VEHICLE_TYPES)}.")
        fv = float(v)
        _assert_finite(fv, f"vehicle_mix[{k}]")
        if fv < 0.0:
            raise ValueError(f"vehicle_mix[{k}] cannot be negative.")
        cleaned[k] = fv
        total += fv
    if total <= 0.0:
        raise ValueError("vehicle_mix weights must sum to a strictly positive value.")
    return {k: round(v / total, 4) for k, v in cleaned.items()}


def compute_release_schedule(
    profile: DepartureProfile,
    departure_window_s: float,
    bins: int = 4,
) -> list[dict[str, float]]:
    """Deterministic USER_DEFINED departure wave fractions summing to 1.0."""
    n = max(1, min(20, bins))
    if profile == "IMMEDIATE" or departure_window_s <= 0.0:
        return [{"t_start_s": 0.0, "t_end_s": 0.0, "fraction": 1.0}]
    dt = departure_window_s / n
    if profile == "STAGED_LINEAR":
        weights = [1.0] * n
    else:  # EXPONENTIAL_WAVE: decaying release rate (front-loaded deterministic wave)
        weights = [math.exp(-0.7 * i) for i in range(n)]
    total = sum(weights)
    schedule: list[dict[str, float]] = []
    running = 0.0
    for i, w in enumerate(weights):
        frac = round(w / total, 4) if i < n - 1 else round(max(0.0, 1.0 - running), 4)
        running += frac
        schedule.append(
            {
                "t_start_s": round(i * dt, 2),
                "t_end_s": round((i + 1) * dt, 2),
                "fraction": frac,
            }
        )
    return schedule


class DemandCohortInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cohort_id: str = Field(..., min_length=1, max_length=100)
    label: str = Field(default="Cohort", min_length=1, max_length=120)
    person_count: int | None = Field(default=None, ge=0)
    vehicle_count: int | None = Field(default=None, ge=0)
    persons_per_vehicle: float = Field(default=2.5, ge=1.0, le=50.0)
    vehicle_mix: dict[str, float] | None = None
    departure_profile: DepartureProfile = "IMMEDIATE"
    departure_window_s: float = Field(default=0.0, ge=0.0, le=14400.0)
    source: DemandSource = "USER_DEFINED"
    source_note: str = Field(default="", max_length=240)

    @model_validator(mode="after")
    def validate_cohort(self) -> "DemandCohortInput":
        _assert_finite(self.persons_per_vehicle, "persons_per_vehicle")
        _assert_finite(self.departure_window_s, "departure_window_s")
        if self.person_count is not None and self.vehicle_count is not None:
            raise ValueError(
                f"Cohort '{self.cohort_id}' cannot specify both person_count and vehicle_count (prevents double-counting)."
            )
        if self.source == "UNAVAILABLE" and (self.person_count is not None or self.vehicle_count is not None):
            raise ValueError(
                f"Cohort '{self.cohort_id}' with source='UNAVAILABLE' cannot specify numeric counts."
            )
        if self.vehicle_mix is not None:
            normalize_vehicle_mix(self.vehicle_mix)
        return self


class DemandZoneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_id: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=120)
    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lon: float = Field(..., ge=-180.0, le=180.0)
    polygon: list[list[float]] | None = Field(default=None, min_length=3, max_length=128)
    person_count: int | None = Field(default=None, ge=0)
    vehicle_count: int | None = Field(default=None, ge=0)
    persons_per_vehicle: float = Field(default=2.5, ge=1.0, le=50.0)
    vehicle_mix: dict[str, float] | None = None
    departure_profile: DepartureProfile = "IMMEDIATE"
    departure_window_s: float = Field(default=0.0, ge=0.0, le=14400.0)
    source: DemandSource = "USER_DEFINED"
    source_note: str = Field(default="", max_length=240)
    associated_building_ids: list[str] = Field(default_factory=list, max_length=500)
    cohorts: list[DemandCohortInput] = Field(default_factory=list, max_length=MAX_DEMAND_COHORTS)

    @model_validator(mode="after")
    def validate_zone(self) -> "DemandZoneInput":
        _assert_finite(self.center_lat, "center_lat")
        _assert_finite(self.center_lon, "center_lon")
        _assert_finite(self.persons_per_vehicle, "persons_per_vehicle")
        _assert_finite(self.departure_window_s, "departure_window_s")
        if self.person_count is not None and self.vehicle_count is not None:
            raise ValueError(
                f"Zone '{self.zone_id}' cannot specify both person_count and vehicle_count (prevents double-counting)."
            )
        if self.cohorts and (self.person_count is not None or self.vehicle_count is not None):
            raise ValueError(
                f"Zone '{self.zone_id}' cannot specify both zone-level counts and cohorts (prevents double-counting)."
            )
        if self.source == "UNAVAILABLE" and (self.person_count is not None or self.vehicle_count is not None):
            raise ValueError(
                f"Zone '{self.zone_id}' with source='UNAVAILABLE' cannot specify numeric counts."
            )
        if self.polygon is not None:
            pts: list[list[float]] = []
            for idx, pt in enumerate(self.polygon):
                if len(pt) != 2:
                    raise ValueError(f"Zone polygon vertex {idx} must be [lon, lat].")
                lon, lat = pt[0], pt[1]
                _assert_finite(lon, f"polygon[{idx}][0]")
                _assert_finite(lat, f"polygon[{idx}][1]")
                if not (-180.0 <= lon <= 180.0) or not (-90.0 <= lat <= 90.0):
                    raise ValueError(f"Zone polygon vertex {idx} outside WGS84 bounds.")
                pts.append([lon, lat])
            core = pts[:-1] if (len(pts) >= 4 and pts[0] == pts[-1]) else pts
            unique_pts = {(round(p[0], 9), round(p[1], 9)) for p in core}
            if len(unique_pts) < 3:
                raise ValueError("Zone polygon must contain at least 3 distinct non-closing vertices.")
            if _polygon_area_deg2(core) <= 1e-12:
                raise ValueError("Zone polygon area must be strictly positive (non-degenerate ring).")
        if self.vehicle_mix is not None:
            normalize_vehicle_mix(self.vehicle_mix)
        return self


class DemandCohortRecord(BaseModel):
    cohort_id: str
    label: str
    demand_mode: DemandMode
    person_count: int | None = None
    vehicle_count: int | None = None
    converted_vehicles: int | None = None
    conversion_rule: str = "ceil(person_count / persons_per_vehicle)"
    persons_per_vehicle: float
    vehicle_mix: dict[str, float]
    departure_profile: DepartureProfile
    departure_window_s: float
    release_schedule: list[dict[str, float]] = Field(default_factory=list)
    is_explicit_zero: bool = False
    source: DemandSource
    source_note: str = ""


class DemandZoneRecord(BaseModel):
    zone_id: str
    name: str
    center_lat: float
    center_lon: float
    polygon: list[list[float]] | None = None
    demand_mode: DemandMode
    person_count: int | None = None
    vehicle_count: int | None = None
    converted_vehicles: int | None = None
    conversion_rule: str = "ceil(person_count / persons_per_vehicle)"
    persons_per_vehicle: float
    vehicle_mix: dict[str, float]
    departure_profile: DepartureProfile
    departure_window_s: float
    release_schedule: list[dict[str, float]] = Field(default_factory=list)
    is_explicit_zero: bool = False
    has_unavailable_cohorts: bool = False
    unavailable_cohort_count: int = Field(default=0, ge=0)
    source: DemandSource
    source_note: str = ""
    associated_building_ids: list[str] = Field(default_factory=list)
    cohorts: list[DemandCohortRecord] = Field(default_factory=list)


class EvacuationDemandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zones: list[DemandZoneInput] = Field(default_factory=list, max_length=MAX_DEMAND_ZONES)


class EvacuationDemandResponse(BaseModel):
    scenario_id: str
    zone_count: int = Field(default=0, ge=0)
    cohort_count: int = Field(default=0, ge=0)
    total_persons_known: int | None = None
    total_vehicles_known: int | None = None
    unavailable_cohort_count: int = Field(default=0, ge=0)
    partially_known_zone_count: int = Field(default=0, ge=0)
    fully_unavailable_zone_count: int = Field(default=0, ge=0)
    zones_with_unavailable_demand: int = Field(default=0, ge=0)
    zones_with_explicit_zero: int = Field(default=0, ge=0)
    zones: list[DemandZoneRecord] = Field(default_factory=list)
    note: str = (
        "Demand is strictly explicit (USER_DEFINED / SOURCED / ESTIMATED) or UNAVAILABLE. "
        "TERRAIN never infers population from building count, area, type, or floors. "
        "Departure profiles are user-configured release curves, not human-behavior predictions."
    )
    updated_at: str


def _resolve_cohort(c: DemandCohortInput) -> DemandCohortRecord:
    mix = normalize_vehicle_mix(c.vehicle_mix)
    sched = compute_release_schedule(c.departure_profile, c.departure_window_s)
    if c.person_count is not None:
        return DemandCohortRecord(
            cohort_id=c.cohort_id,
            label=c.label,
            demand_mode="persons",
            person_count=c.person_count,
            vehicle_count=None,
            converted_vehicles=persons_to_vehicles_ceil(c.person_count, c.persons_per_vehicle),
            persons_per_vehicle=c.persons_per_vehicle,
            vehicle_mix=mix,
            departure_profile=c.departure_profile,
            departure_window_s=c.departure_window_s,
            release_schedule=sched,
            is_explicit_zero=(c.person_count == 0),
            source=c.source,
            source_note=c.source_note,
        )
    if c.vehicle_count is not None:
        return DemandCohortRecord(
            cohort_id=c.cohort_id,
            label=c.label,
            demand_mode="vehicles",
            person_count=None,
            vehicle_count=c.vehicle_count,
            converted_vehicles=c.vehicle_count,
            persons_per_vehicle=c.persons_per_vehicle,
            vehicle_mix=mix,
            departure_profile=c.departure_profile,
            departure_window_s=c.departure_window_s,
            release_schedule=sched,
            is_explicit_zero=(c.vehicle_count == 0),
            source=c.source,
            source_note=c.source_note,
        )
    return DemandCohortRecord(
        cohort_id=c.cohort_id,
        label=c.label,
        demand_mode="unavailable",
        person_count=None,
        vehicle_count=None,
        converted_vehicles=None,
        persons_per_vehicle=c.persons_per_vehicle,
        vehicle_mix=mix,
        departure_profile=c.departure_profile,
        departure_window_s=c.departure_window_s,
        release_schedule=sched,
        is_explicit_zero=False,
        source="UNAVAILABLE",
        source_note=c.source_note or "No demand supplied; missing values are never assumed zero.",
    )


def build_demand_records(
    scenario_id: str, req: EvacuationDemandRequest, updated_at: str
) -> EvacuationDemandResponse:
    if len(req.zones) > MAX_DEMAND_ZONES:
        raise ValueError(f"Demand zone count ({len(req.zones)}) exceeds limit ({MAX_DEMAND_ZONES}).")
    seen_zones: set[str] = set()
    total_cohorts = 0
    seen_cohorts: set[str] = set()
    zones_out: list[DemandZoneRecord] = []

    known_persons = 0
    any_person_known = False
    known_vehicles = 0
    any_veh_known = False
    unavail_zones = 0
    partial_zones = 0
    unavail_cohorts_total = 0
    zero_zones = 0

    for z in req.zones:
        if z.zone_id in seen_zones:
            raise ValueError(f"Duplicate demand zone_id '{z.zone_id}'.")
        seen_zones.add(z.zone_id)
        if len(z.cohorts) > 0:
            c_recs: list[DemandCohortRecord] = []
            for c in z.cohorts:
                if c.cohort_id in seen_cohorts:
                    raise ValueError(f"Duplicate demand cohort_id '{c.cohort_id}'.")
                seen_cohorts.add(c.cohort_id)
                total_cohorts += 1
                if total_cohorts > MAX_DEMAND_COHORTS:
                    raise ValueError(f"Total cohort count exceeds limit ({MAX_DEMAND_COHORTS}).")
                c_recs.append(_resolve_cohort(c))
            p_vals = [c.person_count for c in c_recs if c.person_count is not None]
            v_vals = [c.converted_vehicles for c in c_recs if c.converted_vehicles is not None]
            z_unavail_cnt = sum(1 for c in c_recs if c.demand_mode == "unavailable")
            has_unavail = z_unavail_cnt > 0
            unavail_cohorts_total += z_unavail_cnt
            z_persons = sum(p_vals) if p_vals else None
            z_converted = sum(v_vals) if v_vals else None
            z_zero = (not has_unavail) and (z_converted == 0)
            if has_unavail and z_converted is None:
                unavail_zones += 1
            elif has_unavail and z_converted is not None:
                partial_zones += 1
            if z_zero:
                zero_zones += 1
            if z_persons is not None:
                known_persons += z_persons
                any_person_known = True
            if z_converted is not None:
                known_vehicles += z_converted
                any_veh_known = True
            z_note = z.source_note
            if has_unavail and z_converted is not None:
                z_note = (
                    f"{z_note + ' ' if z_note else ''}"
                    f"Partial demand: {z_unavail_cnt} cohort(s) UNAVAILABLE; subtotal is NOT complete zone demand."
                )
            zones_out.append(
                DemandZoneRecord(
                    zone_id=z.zone_id,
                    name=z.name,
                    center_lat=z.center_lat,
                    center_lon=z.center_lon,
                    polygon=z.polygon,
                    demand_mode="unavailable" if (has_unavail and z_converted is None) else ("persons" if p_vals else "vehicles"),
                    person_count=z_persons,
                    vehicle_count=None,
                    converted_vehicles=z_converted,
                    persons_per_vehicle=z.persons_per_vehicle,
                    vehicle_mix=normalize_vehicle_mix(z.vehicle_mix),
                    departure_profile=z.departure_profile,
                    departure_window_s=z.departure_window_s,
                    release_schedule=compute_release_schedule(z.departure_profile, z.departure_window_s),
                    is_explicit_zero=z_zero,
                    has_unavailable_cohorts=has_unavail,
                    unavailable_cohort_count=z_unavail_cnt,
                    source=z.source if not (has_unavail and z_converted is None) else "UNAVAILABLE",
                    source_note=z_note,
                    associated_building_ids=list(z.associated_building_ids),
                    cohorts=c_recs,
                )
            )
            continue

        mix = normalize_vehicle_mix(z.vehicle_mix)
        sched = compute_release_schedule(z.departure_profile, z.departure_window_s)
        if z.person_count is not None:
            conv = persons_to_vehicles_ceil(z.person_count, z.persons_per_vehicle)
            known_persons += z.person_count
            known_vehicles += conv
            any_person_known = True
            any_veh_known = True
            if z.person_count == 0:
                zero_zones += 1
            zones_out.append(
                DemandZoneRecord(
                    zone_id=z.zone_id,
                    name=z.name,
                    center_lat=z.center_lat,
                    center_lon=z.center_lon,
                    polygon=z.polygon,
                    demand_mode="persons",
                    person_count=z.person_count,
                    vehicle_count=None,
                    converted_vehicles=conv,
                    persons_per_vehicle=z.persons_per_vehicle,
                    vehicle_mix=mix,
                    departure_profile=z.departure_profile,
                    departure_window_s=z.departure_window_s,
                    release_schedule=sched,
                    is_explicit_zero=(z.person_count == 0),
                    source=z.source,
                    source_note=z.source_note,
                    associated_building_ids=list(z.associated_building_ids),
                )
            )
        elif z.vehicle_count is not None:
            known_vehicles += z.vehicle_count
            any_veh_known = True
            if z.vehicle_count == 0:
                zero_zones += 1
            zones_out.append(
                DemandZoneRecord(
                    zone_id=z.zone_id,
                    name=z.name,
                    center_lat=z.center_lat,
                    center_lon=z.center_lon,
                    polygon=z.polygon,
                    demand_mode="vehicles",
                    person_count=None,
                    vehicle_count=z.vehicle_count,
                    converted_vehicles=z.vehicle_count,
                    persons_per_vehicle=z.persons_per_vehicle,
                    vehicle_mix=mix,
                    departure_profile=z.departure_profile,
                    departure_window_s=z.departure_window_s,
                    release_schedule=sched,
                    is_explicit_zero=(z.vehicle_count == 0),
                    source=z.source,
                    source_note=z.source_note,
                    associated_building_ids=list(z.associated_building_ids),
                )
            )
        else:
            unavail_zones += 1
            zones_out.append(
                DemandZoneRecord(
                    zone_id=z.zone_id,
                    name=z.name,
                    center_lat=z.center_lat,
                    center_lon=z.center_lon,
                    polygon=z.polygon,
                    demand_mode="unavailable",
                    person_count=None,
                    vehicle_count=None,
                    converted_vehicles=None,
                    persons_per_vehicle=z.persons_per_vehicle,
                    vehicle_mix=mix,
                    departure_profile=z.departure_profile,
                    departure_window_s=z.departure_window_s,
                    release_schedule=sched,
                    is_explicit_zero=False,
                    source="UNAVAILABLE",
                    source_note=z.source_note or "No demand supplied; missing values are never assumed zero.",
                    associated_building_ids=list(z.associated_building_ids),
                )
            )

    return EvacuationDemandResponse(
        scenario_id=scenario_id,
        zone_count=len(zones_out),
        cohort_count=total_cohorts,
        total_persons_known=known_persons if any_person_known else None,
        total_vehicles_known=known_vehicles if any_veh_known else None,
        unavailable_cohort_count=unavail_cohorts_total,
        partially_known_zone_count=partial_zones,
        fully_unavailable_zone_count=unavail_zones,
        zones_with_unavailable_demand=unavail_zones + partial_zones,
        zones_with_explicit_zero=zero_zones,
        zones=zones_out,
        updated_at=updated_at,
    )
