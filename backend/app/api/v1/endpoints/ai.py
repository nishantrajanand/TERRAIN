"""Local AI (Ollama) status, connection test, models, and basic chat endpoints."""

import json

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.deps import get_ollama_client, get_settings
from app.api.v1.endpoints.disaster import _active_road_graph, _eq, _evac, _fire, _flood, _manager
from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.intelligence.agent import build_tools, run_agent, run_unless_disconnected
from app.intelligence.ollama_client import OllamaClient, OllamaError
from app.intelligence.session_tools import session_tools
from app.intelligence.impact_tools import impact_tools
from app.intelligence.router import city_answer, route
from app.schemas.ai import ChatMessage
from app.traffic.manager import get_traffic_manager

from app.api.deps import get_model_manager, get_orchestrator
from app.intelligence.model_manager import ModelManager
from app.intelligence.orchestrator import IntelligenceOrchestrator
from app.schemas.ai import (
    AIChatRequest,
    AIChatResponse,
    AIModelsResponse,
    AIStatusResponse,
    AITestRequest,
    AITestResponse,
)

router = APIRouter(prefix="/ai", tags=["Local AI (Ollama)"])


@router.get("/status", response_model=AIStatusResponse, summary="Ollama & model status")
async def read_ai_status(
    model_manager: ModelManager = Depends(get_model_manager),
) -> AIStatusResponse:
    """Inspect local Ollama reachability, installed models, policy, and permissions."""
    return await model_manager.get_status()


@router.get("/models", response_model=AIModelsResponse, summary="List installed Ollama models")
async def read_ai_models(
    model_manager: ModelManager = Depends(get_model_manager),
) -> AIModelsResponse:
    """Return models installed locally in Ollama without triggering any downloads."""
    return await model_manager.list_models_response()


@router.post("/test", response_model=AITestResponse, summary="Test Ollama connection")
async def test_ai_connection(
    payload: AITestRequest | None = None,
    model_manager: ModelManager = Depends(get_model_manager),
) -> AITestResponse:
    """Verify Ollama reachability and availability of the configured or specified model."""
    model = payload.model if payload is not None else None
    return await model_manager.test_connection(model=model)


@router.post("/chat", response_model=AIChatResponse, summary="Basic local chat (Step 0)")
async def ai_chat(
    payload: AIChatRequest,
    orchestrator: IntelligenceOrchestrator = Depends(get_orchestrator),
) -> AIChatResponse:
    """Send a local non-streaming chat turn to Ollama (no tool use or DB access)."""
    asked = next((m.content for m in reversed(payload.messages) if m.role == "user"), "")
    if city_answer(asked, None):
        return AIChatResponse(model="none", context_length=0, message=ChatMessage(role="assistant", content=(
            "This message used the basic chat route, which receives no city. The page that sent it is not "
            "using the current assistant: close old TERRAIN servers and hard-refresh.")))
    return await orchestrator.chat(payload)


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage] = Field(min_length=1, max_length=12)
    city: str | None = Field(default=None, max_length=120)
    scenario_id: str | None = Field(default=None, max_length=128)
    session: dict | None = None

    @field_validator("session")
    @classmethod
    def _bounded(cls, value: dict | None) -> dict | None:
        if value is not None and len(json.dumps(value)) > 250_000:
            raise ValueError("Session snapshot is too large.")
        return value


@router.post("/agent", summary="Local tool-calling assistant")
async def ai_agent(
    payload: AgentRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    client: OllamaClient = Depends(get_ollama_client),
    manager=Depends(_manager),
    flood=Depends(_flood),
    fire=Depends(_fire),
    earthquake=Depends(_eq),
    evacuation=Depends(_evac),
) -> dict:
    # City questions come straight from the browser's selected-city state; no model is involved.
    asked = next((m.content for m in reversed(payload.messages) if m.role == "user"), "")
    scenario_city = None
    if payload.scenario_id:
        try:
            scenario_city = manager.get_scenario(payload.scenario_id).location_name
        except Exception:  # an unknown scenario is reported as not selected
            pass
    direct = city_answer(asked, payload.city, scenario_city)
    if direct:
        used = [{"name": "get_context", "ok": True, "data": f"city={payload.city}"}]
        return {"answer": direct, "model": "none", "tools_used": used, "actions": []}
    if not settings.ollama_enabled:
        raise ServiceUnavailableError("Local AI is disabled.", code="ollama_disabled")
    # Only user and assistant turns come from the browser; the system prompt is the server's.
    messages = [m.model_dump() for m in payload.messages if m.role != "system"]
    tools = build_tools(
        {"city": payload.city, "selected_scenario_id": payload.scenario_id},
        manager=manager, flood=flood, fire=fire, earthquake=earthquake, evacuation=evacuation,
        traffic=get_traffic_manager(), road_graph=_active_road_graph,
    )
    tools.update({t.name: t for t in session_tools(payload.session or {})})
    tools.update({t.name: t for t in impact_tools(payload.session or {}, city=payload.city, manager=manager,
                                                  flood=flood, fire=fire, earthquake=earthquake)})
    question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    planned, notes = route(question, tools["list_scenarios"].run(), payload.city, payload.scenario_id)
    try:
        return await run_unless_disconnected(
            run_agent(client, model=settings.ollama_model, messages=messages, tools=tools,
                      context_length=max(settings.ollama_context_length, 8192), keep_alive=settings.ollama_keep_alive,
                      planned=planned, notes=notes),
            request.is_disconnected)
    except OllamaError as exc:
        raise ServiceUnavailableError(str(exc), code="ollama_unavailable") from exc
