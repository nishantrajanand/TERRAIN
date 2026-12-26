"""Infrastructure exposure screening for Step 6.4 Earthquake Scenarios.

Covers roads, bridges, railways, facilities, and other mapped layers.
Never claims failure, collapse, outage, or closure.
"""

from __future__ import annotations

from app.disaster.earthquake.geo import haversine_km
from app.disaster.earthquake.schemas import (
    EarthquakeInfraInput,
    EarthquakeInfraItem,
    EarthquakeInfrastructureResponse,
    EarthquakeLayerCoverage,
    EarthquakeScenarioConfig,
    TRUST_BOUNDARY_NOTE,
    build_layer_coverage,
)
from app.disaster.earthquake.shaking import (
    classify_shaking_index,
    compute_relative_shaking,
    resolve_attenuation_exponent,
)


def evaluate_infrastructure(
    scenario_id: str,
    epicentre_lat: float,
    epicentre_lon: float,
    config: EarthquakeScenarioConfig,
    infrastructure: list[EarthquakeInfraInput],
    *,
    submitted_layer_coverage: dict[str, EarthquakeLayerCoverage] | None = None,
) -> EarthquakeInfrastructureResponse:
    exp = resolve_attenuation_exponent(config)
    items: list[EarthquakeInfraItem] = []
    exposed = 0
    duplicates_removed = 0
    missing_ids = 0
    seen_keys: set[tuple[str, str]] = set()
    by_layer: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    per_layer_submitted: dict[str, int] = {}
    per_layer_dup: dict[str, int] = {}
    per_layer_missing: dict[str, int] = {}
    per_layer_outside: dict[str, int] = {}

    for seq, inf in enumerate(infrastructure):
        raw_id = (inf.id or "").strip()
        layer = inf.layer
        per_layer_submitted[layer] = per_layer_submitted.get(layer, 0) + 1
        if not raw_id:
            missing_ids += 1
            per_layer_missing[layer] = per_layer_missing.get(layer, 0) + 1
            dedup_key = (layer, f"__missing__:{seq}")
        else:
            dedup_key = (layer, raw_id)
            if dedup_key in seen_keys:
                duplicates_removed += 1
                per_layer_dup[layer] = per_layer_dup.get(layer, 0) + 1
                continue
        seen_keys.add(dedup_key)

        d_epi = haversine_km(epicentre_lat, epicentre_lon, inf.center_lat, inf.center_lon)
        if d_epi > config.analysis_radius_km:
            per_layer_outside[layer] = per_layer_outside.get(layer, 0) + 1
            continue
        idx, assumed_pga, _ = compute_relative_shaking(
            d_epi,
            config.focal_depth_km,
            config.magnitude_mw,
            exp,
            config.site_amplification_factor,
            config.reference_pga_g,
        )
        cat = classify_shaking_index(idx)
        if cat != "none":
            exposed += 1
        by_layer[layer] = by_layer.get(layer, 0) + 1
        by_cat[cat] = by_cat.get(cat, 0) + 1

        items.append(
            EarthquakeInfraItem(
                infra_id=raw_id or f"missing-id-{layer}-{seq}",
                name=inf.name,
                layer=layer,
                category=inf.category,
                epicentral_distance_km=round(d_epi, 3),
                shaking_index=idx,
                shaking_category=cat,
                assumed_pga_g=assumed_pga,
                provenance="ESTIMATED",
            )
        )

    items.sort(key=lambda x: (x.shaking_index, -x.epicentral_distance_km), reverse=True)

    # Reconcile per-layer coverage strictly separating client-reported & server-verified counts.
    returned_items = items[:250]
    per_layer_returned: dict[str, int] = {}
    for it in returned_items:
        per_layer_returned[it.layer] = per_layer_returned.get(it.layer, 0) + 1

    all_layers = set(by_layer.keys()) | set(per_layer_submitted.keys())
    if submitted_layer_coverage:
        all_layers |= set(submitted_layer_coverage.keys())
    layer_cov: dict[str, EarthquakeLayerCoverage] = {}
    any_truncated = False
    total_client_dup: int | None = None
    total_outside = 0
    total_unique = 0
    total_unanalyzed = 0

    for layer in sorted(all_layers):
        analyzed = by_layer.get(layer, 0)
        sub_cnt = per_layer_submitted.get(layer, 0)
        l_server_dup = per_layer_dup.get(layer, 0)
        l_server_miss = per_layer_missing.get(layer, 0)
        l_server_out = per_layer_outside.get(layer, 0)
        l_server_ret = per_layer_returned.get(layer, 0)
        fe = submitted_layer_coverage.get(layer) if submitted_layer_coverage else None

        cov = build_layer_coverage(
            submitted_count=sub_cnt,
            server_duplicates_removed=l_server_dup,
            server_missing_ids=l_server_miss,
            server_in_radius_count=analyzed,
            server_outside_radius_count=l_server_out,
            server_analyzed_count=analyzed,
            server_returned_count=l_server_ret,
            client_cov=fe,
        )
        layer_cov[layer] = cov
        total_outside += cov.server_outside_radius_count
        total_unique += cov.server_unique_count
        total_unanalyzed += cov.server_unanalyzed_count
        if cov.client_reported_duplicates_removed is not None:
            total_client_dup = (total_client_dup or 0) + cov.client_reported_duplicates_removed
        if cov.truncated:
            any_truncated = True

    return EarthquakeInfrastructureResponse(
        scenario_id=scenario_id,
        total_checked=len(items),
        exposed_count=exposed,
        duplicates_removed=duplicates_removed,
        server_duplicates_removed=duplicates_removed,
        client_reported_duplicates_removed=total_client_dup,
        missing_ids_count=missing_ids,
        server_missing_ids_count=missing_ids,
        server_unique_count=total_unique,
        server_in_radius_count=len(items),
        server_outside_radius_count=total_outside,
        server_unanalyzed_count=total_unanalyzed,
        truncated=any_truncated,
        layer_coverage=layer_cov,
        trust_boundary_note=TRUST_BOUNDARY_NOTE,
        by_layer=by_layer,
        by_category=by_cat,
        returned_count=len(returned_items),
        items=returned_items,
    )
