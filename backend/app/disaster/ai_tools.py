"""Approved local AI tool integration for Step 6.1 Disaster Simulation Foundation."""

from __future__ import annotations

import json
from typing import Any

from app.core.config import Settings
from app.disaster.manager import DisasterScenarioManager, ScenarioNotFoundError
from app.intelligence.model_manager import is_model_installed
from app.intelligence.ollama_client import OllamaClient, OllamaError
from app.schemas.ai import ChatMessage
from app.schemas.disaster import DisasterAIQueryResponse, DisasterProvenanceType


def _dispatch_disaster_tool(
    manager: DisasterScenarioManager,
    prompt: str,
    scenario_id: str | None,
    fire_service: Any | None = None,
    earthquake_service: Any | None = None,
) -> tuple[str, DisasterProvenanceType, dict[str, Any], str]:
    p = prompt.lower()

    if not scenario_id:
        status = manager.get_status()
        summary = (
            f"TERRAIN Disaster Foundation (Step 6.1, framework-only): {status.scenario_count} scenarios "
            f"({status.running_scenario_count} running). Supported types: {', '.join(status.supported_types)}. "
            f"Limits: max {status.resource_limits.max_area_km2} km², max {status.resource_limits.max_duration_s}s, "
            f"max {status.resource_limits.max_objects} objects (CPU-first). Select or create a scenario to inspect details."
        )
        return "explain_scenario_config", "unavailable", status.model_dump(), summary

    try:
        rec = manager.get_scenario(scenario_id)
    except ScenarioNotFoundError:
        return (
            "explain_scenario_config",
            "unavailable",
            {"error": f"Scenario '{scenario_id}' not found."},
            f"Scenario '{scenario_id}' was not found.",
        )

    if rec.scenario_type == "FIRE" and fire_service is not None:
        try:
            fst = fire_service.get_state(scenario_id)
            fdiag = fire_service.get_diagnostics(scenario_id)
            if any(k in p for k in ("missing", "input", "fuel", "wind", "weather", "moisture", "assumpt", "provenance", "limit")):
                summary = (
                    f"Fire screening '{rec.name}' (mode={fst.mode}, provenance={fst.provenance.lower()}): "
                    f"wind={fst.wind.wind_speed_kmh if fst.wind else 'N/A'} km/h from {fst.wind.wind_from_deg if fst.wind else 'N/A'}° "
                    f"({fst.wind.source_type if fst.wind else 'unavailable'}), fuel moisture={fst.fuel_moisture_pct}% (USER_DEFINED). "
                    f"Missing inputs: {'; '.join(fdiag.missing_inputs[:3]) or 'none listed'}. "
                    "Never assume missing fuel data or structural safety."
                )
                return (
                    "explain_fire_inputs_and_assumptions",
                    "estimated",
                    {"state": fst.model_dump(), "missing_inputs": fdiag.missing_inputs, "assumptions": fdiag.assumptions},
                    summary,
                )
            summary = (
                f"Fire screening '{rec.name}' ({fst.mode}, status={fst.model_status}, t={fst.sim_time_s:.1f}s): "
                f"active_burning={fst.active_burning_cells}, burned={fst.burned_cells} "
                f"(affected={fst.affected_area_km2:.4f} km²), peak relative heat index={fst.heat_peak_index:.1f}/100 "
                "(dimensionless — NOT °C or kW/m²). "
                "Scenario-based screening only; NOT emergency instructions or a collapse prediction."
            )
            return "summarize_fire_screening", "simulated", fst.model_dump(), summary
        except Exception:
            pass

    if rec.scenario_type == "EARTHQUAKE" and earthquake_service is not None:
        try:
            est = earthquake_service.get_state(scenario_id)
            ediag = earthquake_service.get_diagnostics(scenario_id)
            if any(k in p for k in ("assumpt", "provenance", "geolog", "soil", "fault", "gmpe", "limit", "missing")):
                summary = (
                    f"Earthquake screening '{rec.name}' (Mw {est.magnitude_mw}, depth {est.focal_depth_km} km, "
                    f"profile={est.attenuation_profile}, k={est.attenuation_exponent}): "
                    "relative 0–100 distance-decay index — NOT a validated GMPE or observed PGA/MMI. "
                    f"Geological/Vs30/fault data: {est.geological_data_status}. "
                    "Never assume missing building data implies safety or collapse."
                )
                return (
                    "explain_earthquake_assumptions",
                    "estimated",
                    {"state": est.model_dump(), "assumptions": ediag.assumptions, "missing_inputs": ediag.missing_inputs},
                    summary,
                )
            summary = (
                f"Earthquake screening '{rec.name}' (Mw {est.magnitude_mw}, radius={est.analysis_radius_km} km, "
                f"status={est.model_status}, t={est.sim_time_s:.1f}s): peak relative shaking index={est.peak_shaking_index:.1f}/100, "
                f"exposed buildings={est.exposed_buildings_count}/{est.total_buildings_checked} "
                f"(unknown/insufficient={est.unknown_vulnerability_count}), "
                f"exposed infra={est.exposed_infrastructure_count}/{est.total_infrastructure_checked}. "
                "Screening only — NOT collapse or casualty predictions."
            )
            return "summarize_earthquake_screening", "estimated", est.model_dump(), summary
        except Exception:
            pass

    if any(k in p for k in ("event", "log", "history", "step")):
        events = manager.get_events(scenario_id, limit=20)
        summary = (
            f"Scenario '{rec.name}' has {len(events)} recent event(s) (status={rec.status}, "
            f"t={rec.sim_time_s:.1f}s, steps={rec.step_count}, digest={rec.rng_state_digest}). "
            "No domain hazard outputs are generated in Step 6.1."
        )
        return "summarize_scenario_events", "simulated", {"events": [e.model_dump() for e in events]}, summary

    if any(k in p for k in ("input", "dataset", "elevation", "rain", "road", "traffic", "available")):
        avail = [r.label for r in rec.input_refs if r.available]
        unavail = [r.label for r in rec.input_refs if not r.available]
        summary = (
            f"Inputs for '{rec.name}' ({rec.scenario_type}): available = {', '.join(avail) or 'none'}; "
            f"unavailable = {', '.join(unavail) or 'none'}. Missing hazard datasets are never fabricated."
        )
        return "summarize_input_data", "unavailable", {"input_refs": [r.model_dump() for r in rec.input_refs]}, summary

    if any(k in p for k in ("provenance", "limit", "limitation", "assumpt", "real", "fake")):
        summary = (
            f"'{rec.name}' ({rec.scenario_type}) is framework-only ({rec.model_version}, provenance=UNAVAILABLE for hazard outputs). "
            f"Assumptions: {'; '.join(rec.assumptions)}. Limitations: {'; '.join(rec.limitations)}."
        )
        return (
            "explain_provenance_and_limitations",
            "unavailable",
            {"provenance": rec.provenance, "assumptions": rec.assumptions, "limitations": rec.limitations},
            summary,
        )

    if any(k in p for k in ("suggest", "parameter", "seed", "configure", "time step")):
        lim = manager.get_status().resource_limits
        suggested = {
            "time_step_s": min(max(10.0, lim.min_time_step_s), lim.max_time_step_s),
            "max_duration_s": min(3600.0, lim.max_duration_s),
            "random_seed": rec.config.random_seed,
            "max_objects": min(500, lim.max_objects),
            "target_update_hz": min(1.0, lim.max_update_hz),
        }
        summary = (
            f"Suggested validated parameters for '{rec.name}': dt={suggested['time_step_s']}s, "
            f"duration={suggested['max_duration_s']}s, seed={suggested['random_seed']}, "
            f"max_objects={suggested['max_objects']}, update={suggested['target_update_hz']} Hz."
        )
        return "suggest_validated_parameters", "unavailable", {"suggested": suggested, "limits": lim.model_dump()}, summary

    summary = (
        f"Scenario '{rec.name}' ({rec.scenario_type}, {rec.location_name}, {rec.area_km2:.2f} km²): "
        f"status={rec.status}, dt={rec.config.time_step_s}s, max_duration={rec.config.max_duration_s}s, "
        f"seed={rec.config.random_seed}, framework_only=True (no hazard physics executed yet)."
    )
    return "explain_scenario_config", "unavailable", rec.model_dump(exclude={"input_refs"}), summary


async def answer_disaster_query(
    manager: DisasterScenarioManager,
    settings: Settings,
    *,
    prompt: str,
    scenario_id: str | None = None,
    use_ollama: bool = True,
    fire_service: Any | None = None,
    earthquake_service: Any | None = None,
) -> DisasterAIQueryResponse:
    tool_name, prov, tool_result, deterministic_summary = _dispatch_disaster_tool(
        manager, prompt, scenario_id, fire_service=fire_service, earthquake_service=earthquake_service
    )
    used_ollama = False
    final_summary = deterministic_summary

    if use_ollama and settings.ollama_enabled:
        client = OllamaClient(
            base_url=settings.ollama_base_url,
            timeout_seconds=min(settings.ollama_timeout_seconds, 8.0),
            chat_timeout_seconds=min(settings.ollama_chat_timeout_seconds, 35.0),
        )
        try:
            models = await client.list_models()
            if is_model_installed(models, settings.ollama_model):
                resp = await client.chat(
                    model=settings.ollama_model,
                    messages=[
                        ChatMessage(
                            role="system",
                            content=(
                                "You are TERRAIN's disaster scenario assistant (Step 6.1 foundation). "
                                "Summarize ONLY the exact JSON tool result provided below. "
                                "Never invent flood depths, fire spread, earthquake damage, or evacuation times. "
                                "State clearly that Step 6.1 scenarios are framework-only placeholders. "
                                "Keep reply under 3 sentences."
                            ),
                        ),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Question: {prompt}\nTool: {tool_name}\nProvenance: {prov}\n"
                                f"Exact JSON: {json.dumps(tool_result)[:2500]}"
                            ),
                        ),
                    ],
                    context_length=settings.ollama_context_length,
                    temperature=0.1,
                    keep_alive=settings.ollama_keep_alive,
                )
                content = str(resp.get("message", {}).get("content", "")).strip()
                if content:
                    final_summary = content
                    used_ollama = True
        except OllamaError:
            used_ollama = False

    return DisasterAIQueryResponse(
        tool_called=tool_name,
        used_ollama=used_ollama,
        summary=final_summary,
        provenance=prov,
        tool_result=tool_result,
    )
