import { apiRequest } from "@/services/apiClient";
import type {
  AIChatResponse,
  AIStatusResponse,
  AITestResponse,
  ChatMessage,
} from "@/types/api";

export function fetchAIStatus(): Promise<AIStatusResponse> {
  return apiRequest<AIStatusResponse>("/ai/status");
}

export function testOllamaConnection(model?: string): Promise<AITestResponse> {
  return apiRequest<AITestResponse>("/ai/test", {
    method: "POST",
    body: JSON.stringify(model ? { model } : {}),
  });
}

export function sendLocalChat(
  messages: ChatMessage[],
  options?: { model?: string; temperature?: number },
): Promise<AIChatResponse> {
  return apiRequest<AIChatResponse>("/ai/chat", {
    method: "POST",
    body: JSON.stringify({
      messages,
      model: options?.model,
      temperature: options?.temperature ?? 0.2,
    }),
  });
}

export interface AgentAction {
  type: "open_panel" | "show_view" | "set_layer" | "fly_to" | "change_city";
  target: string;
  enabled?: boolean;
  lat?: number;
  lon?: number;
  confirm?: boolean;
}

export interface AgentReply {
  answer: string;
  tools_used: { name: string; ok: boolean; data: string }[];
  actions: AgentAction[];
}

export function askAgent(messages: ChatMessage[], city: string | null, scenarioId: string | null, session?: object, signal?: AbortSignal): Promise<AgentReply> {
  return apiRequest<AgentReply>("/ai/agent", {
    method: "POST",
    body: JSON.stringify({ messages: messages.slice(-12), city, scenario_id: scenarioId, session }),
    signal,
  });
}
