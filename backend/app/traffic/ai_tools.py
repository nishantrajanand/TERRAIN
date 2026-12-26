"""Approved local AI tool integration for Traffic Intelligence (Ollama optional)."""

from __future__ import annotations

import json
from typing import Any

from app.core.config import Settings
from app.intelligence.model_manager import is_model_installed
from app.intelligence.ollama_client import OllamaClient, OllamaError
from app.schemas.ai import ChatMessage
from app.schemas.traffic import SimulationStartRequest, TrafficAIQueryResponse
from app.traffic.manager import TrafficManager


def _dispatch_traffic_tool(
    manager: TrafficManager, prompt: str
) -> tuple[str, dict[str, Any], str]:
    p = prompt.lower()
    status = manager.get_status()
    if not status.network_built:
        return (
            "get_traffic_overview",
            {"network_built": False},
            "No road network is built yet for the active city. Click 'Build Network' in the Traffic panel first.",
        )

    if any(k in p for k in ("heavy", "increase", "high traffic", "start heavy")):
        demand = "high" if any(k in p for k in ("heavy", "high", "increase", "peak")) else "medium"
        state = manager.start_simulation(
            SimulationStartRequest(demand_level=demand, seed=42)
        )
        ov = state.overview
        payload = {"demand_level": demand, "overview": ov.model_dump(), "sim_time_s": state.sim_time_s}
        summary = (
            f"Started simulated {demand} traffic (seed 42): {ov.active_vehicles} active vehicles, "
            f"avg speed {ov.avg_speed_kph:.1f} km/h. (Simulated data — not live traffic.)"
        )
        return "set_traffic_demand", payload, summary

    if any(k in p for k in ("compare", "low and high")):
        analytics = manager.get_analytics()
        ov = analytics.overview
        payload = {
            "active_demand": analytics.demand_level,
            "current_overview": ov.model_dump(),
            "note": "To compare scenarios reproducibly, run 'low' and 'high' with the same seed (e.g. 42).",
        }
        summary = (
            f"Current simulated scenario ({analytics.demand_level}): {ov.active_vehicles} active vehicles, "
            f"{ov.avg_speed_kph:.1f} km/h avg speed, {ov.congested_edge_count} congested segment(s). "
            "Switch demand between Low and High with the same seed to compare side by side."
        )
        return "compare_demand_scenarios", payload, summary

    if any(k in p for k in ("queue", "intersection", "signal")):
        analytics = manager.get_analytics()
        top_q = analytics.top_queue_intersections[:3]
        payload = {"top_queue_intersections": [i.model_dump() for i in top_q]}
        if not top_q:
            summary = "No signalized intersections currently recorded in this simulation."
        else:
            lead = top_q[0]
            summary = (
                f"Longest simulated queue is at {lead.intersection_id}: {lead.queue_length} queued vehicle(s), "
                f"avg wait {lead.avg_wait_s:.1f} s, throughput {lead.throughput}. "
                "(Simulated signal timings — not live real-world timings.)"
            )
        return "get_longest_queue_intersection", payload, summary

    if any(k in p for k in ("congest", "jam", "slow", "busy")):
        analytics = manager.get_analytics()
        top_r = analytics.top_congested_roads[:5]
        payload = {"top_congested_roads": [r.model_dump() for r in top_r]}
        if not top_r:
            summary = "No active road congestion recorded yet. Start or step the simulation first."
        else:
            lines = [
                f"{r.name} ({r.road_class}): {r.congestion_level}, {r.vehicle_count} veh, {r.avg_speed_kph:.1f} km/h, util {int(r.utilization * 100)}%"
                for r in top_r[:3]
            ]
            summary = "Most congested simulated roads: " + "; ".join(lines) + "."
        return "get_congested_roads", payload, summary

    analytics = manager.get_analytics()
    ov = analytics.overview
    payload = {"overview": ov.model_dump(), "sim_time_s": analytics.sim_time_s, "status": analytics.status}
    summary = (
        f"Simulated traffic overview ({analytics.status}, t={analytics.sim_time_s:.1f}s): "
        f"{ov.active_vehicles} active / {ov.total_generated_vehicles} generated vehicles, "
        f"avg speed {ov.avg_speed_kph:.1f} km/h, {ov.congested_edge_count} congested segment(s), "
        f"max queue {ov.max_queue_length}."
    )
    return "get_traffic_overview", payload, summary


async def answer_traffic_query(
    manager: TrafficManager,
    settings: Settings,
    prompt: str,
    *,
    use_ollama: bool = True,
) -> TrafficAIQueryResponse:
    """Execute an approved backend traffic tool and optionally summarize via local Ollama."""
    tool_name, tool_result, deterministic_summary = _dispatch_traffic_tool(manager, prompt)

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
                                "You are TERRAIN's local traffic intelligence assistant. "
                                "Summarize ONLY the exact JSON tool result provided below. "
                                "Never invent statistics, speeds, road names, or real-time claims. "
                                "Explicitly state that all metrics are simulated. Keep reply under 3 sentences."
                            ),
                        ),
                        ChatMessage(
                            role="user",
                            content=(
                                f"User question: {prompt}\n"
                                f"Tool called: {tool_name}\n"
                                f"Exact tool output JSON: {json.dumps(tool_result)[:2500]}"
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

    return TrafficAIQueryResponse(
        tool_called=tool_name,
        used_ollama=used_ollama,
        data_label="simulated",
        summary=final_summary,
        tool_result=tool_result,
    )
