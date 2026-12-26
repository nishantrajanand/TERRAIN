"""Local AI (Ollama) API schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ComponentState


class InstalledModel(BaseModel):
    name: str
    size_bytes: int | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None
    family: str | None = None
    modified_at: str | None = None


class ModelPolicy(BaseModel):
    primary_model: str
    fallback_model: str
    embedding_model: str
    context_length: int
    max_loaded_llms: int
    keep_alive: str
    auto_download_enabled: bool = False
    cloud_ai_required: bool = False


class AIStatusResponse(BaseModel):
    status: ComponentState
    enabled: bool
    reachable: bool
    base_url: str
    ollama_version: str | None = None
    selected_model: str
    model_available: bool
    fallback_model_available: bool
    embedding_model_available: bool
    installed_models: list[InstalledModel] = Field(default_factory=list)
    policy: ModelPolicy
    permissions: dict[str, bool]
    message: str


class AIModelsResponse(BaseModel):
    status: ComponentState
    reachable: bool
    selected_model: str
    models: list[InstalledModel] = Field(default_factory=list)
    message: str


class AITestRequest(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=128)


class AITestResponse(BaseModel):
    ok: bool
    status: ComponentState
    reachable: bool
    base_url: str
    checked_model: str
    model_available: bool
    latency_ms: float | None = None
    ollama_version: str | None = None
    message: str


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class AIChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=32)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class AIChatResponse(BaseModel):
    model: str
    message: ChatMessage
    done_reason: str | None = None
    context_length: int
    eval_duration_ms: float | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None
