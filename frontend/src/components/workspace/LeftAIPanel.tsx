import { useState, type FormEvent, useEffect, useRef } from "react";
import {
  Bot,
  PanelLeftClose,
  PanelLeftOpen,
  LoaderCircle,
  RotateCcw,
  Send,
  Settings,
  Square,
  Trash2,
} from "lucide-react";
import { MessageContent } from "@/components/workspace/MessageContent";
import { StatusBadge } from "@/components/common/StatusBadge";
import type { OllamaStatusState } from "@/hooks/useOllamaStatus";
import { sendLocalChat } from "@/services/aiService";
import { queryDisasterAI } from "@/services/disasterService";
import { queryEnvironmentAI } from "@/services/environmentService";
import { queryTrafficAI } from "@/services/trafficService";
import type { ChatMessage } from "@/types/api";
import type { LocationResult } from "@/types/geography";

interface LeftAIPanelProps {
  ollama: OllamaStatusState;
  activeLocation: LocationResult | null;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onOpenSettings: () => void;
  onTrafficToolExecuted?: () => void;
  onEnvironmentToolExecuted?: () => void;
  activeDisasterScenarioId?: string | null;
  onAssistantAction?: (action: AgentAction) => void | Promise<string>;
  getSession?: (previous: object | null) => object;
}

import { askAgent, type AgentAction, type AgentReply } from "@/services/aiService";

const TRAFFIC_QUERY_RE = /\b(traffic|congest\w*|queue\w*|intersection\w*|signal\w*|heavy traffic|demand|compare low|vehicle\w*)\b/i;
const ENV_QUERY_RE = /\b(air quality|pm2\.?5|pm10|aqi|weather|rain\w*|precip\w*|wind|humid\w*|temp\w*|heat|noise|decibel|no2|so2|ozone|physical|sensor\w*|soil|calibrat\w*|provenance|satellite|lst)\b/i;
const DISASTER_QUERY_RE = /\b(disaster\w*|scenario\w*|flood\w*|fire\w*|earthquake\w*|evacuat\w*|limitation\w*|assumpt\w*)\b/i;

export function LeftAIPanel({
  ollama,
  activeLocation,
  collapsed,
  onToggleCollapse,
  onOpenSettings,
  onTrafficToolExecuted,
  onEnvironmentToolExecuted,
  activeDisasterScenarioId,
  onAssistantAction,
  getSession,
}: LeftAIPanelProps) {
  const [pending, setPending] = useState<AgentAction[]>([]);
  const [outcome, setOutcome] = useState<string | null>(null);
  // Results and confirmations belong to one city and scenario.
  const contextKey = `${activeLocation?.name ?? ""}|${activeDisasterScenarioId ?? ""}`;
  const contextRef = useRef(contextKey);
  contextRef.current = contextKey;
  const previousRef = useRef<object | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  // Leaving the city or scenario, or closing the panel, cancels the pending request.
  useEffect(() => () => abortRef.current?.abort(), [contextKey]);
  useEffect(() => {
    previousRef.current = null;
    setPending([]);
    setUsed([]);
  }, [contextKey]);
  const perform = async (action: AgentAction) => {
    setPending((list) => list.filter((a) => a !== action));
    try {
      setOutcome((await onAssistantAction?.(action)) || `Done: ${action.type} ${action.target}`);
    } catch (err) {
      setOutcome(`Action failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  };
  const [used, setUsed] = useState<AgentReply["tools_used"]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = Boolean(ollama.status?.reachable && ollama.status?.model_available);

  // Follow new messages only when the reader is already near the bottom.
  const listRef = useRef<HTMLDivElement>(null);
  const followRef = useRef(true);
  useEffect(() => {
    const el = listRef.current;
    if (el && followRef.current) el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    followRef.current = true;
    void send(input, messages);
  }

  function retry() {
    const last = messages[messages.length - 1];
    if (last?.role === "user") void send(last.content, messages.slice(0, -1));
  }

  async function send(text: string, history: ChatMessage[]) {
    const trimmed = text.trim();
    if (!trimmed || sending) return;
    const isTrafficPrompt = TRAFFIC_QUERY_RE.test(trimmed);
    const isEnvPrompt = ENV_QUERY_RE.test(trimmed);
    const isDisasterPrompt = DISASTER_QUERY_RE.test(trimmed);
    if (!ready && !isTrafficPrompt && !isEnvPrompt && !isDisasterPrompt) return;

    const nextMessages: ChatMessage[] = [...history, { role: "user", content: trimmed }];
    setMessages(nextMessages);
    setInput("");
    setSending(true);
    setError(null);
    const abort = new AbortController();
    abortRef.current = abort;

    try {
      if (ready) {
        setUsed([]);
        setPending([]);
        setOutcome(null);
        const asked = contextKey;
        const res = await askAgent(nextMessages, activeLocation?.name ?? null, activeDisasterScenarioId ?? null, getSession?.(previousRef.current), abort.signal);
        if (abort.signal.aborted && contextRef.current === asked) {
          setOutcome("Request cancelled.");
          return;
        }
        if (contextRef.current !== asked) {
          setOutcome("The city or scenario changed while I was answering, so I discarded that reply.");
          return;
        }
        previousRef.current = { results: res.tools_used.filter((u) => u.ok && u.name !== "get_previous_results").map((u) => ({ name: u.name, data: u.data.slice(0, 1500) })).slice(0, 4) };
        setUsed(res.tools_used);
        setPending(res.actions.filter((a) => a.confirm));
        res.actions.filter((a) => !a.confirm).forEach((a) => void perform(a));
        setMessages([...nextMessages, { role: "assistant", content: res.answer }]);
      } else if (isDisasterPrompt) {
        const res = await queryDisasterAI({
          prompt: trimmed,
          scenarioId: activeDisasterScenarioId ?? null,
          useOllama: ready,
        });
        setMessages([
          ...nextMessages,
          {
            role: "assistant",
            content: `[Tool: ${res.tool_called} · ${res.provenance.toUpperCase()}${res.used_ollama ? " + Ollama" : ""}]\n${res.summary}`,
          },
        ]);
      } else if (isEnvPrompt && activeLocation) {
        const res = await queryEnvironmentAI({
          prompt: trimmed,
          lat: activeLocation.lat,
          lon: activeLocation.lon,
          locationName: activeLocation.name,
          useOllama: ready,
        });
        setMessages([
          ...nextMessages,
          {
            role: "assistant",
            content: `[Tool: ${res.tool_called} · ${res.provenance.toUpperCase()}${res.used_ollama ? " + Ollama" : ""}]\n${res.summary}`,
          },
        ]);
        onEnvironmentToolExecuted?.();
      } else if (isTrafficPrompt) {
        const res = await queryTrafficAI(trimmed, ready);
        setMessages([
          ...nextMessages,
          {
            role: "assistant",
            content: `[Tool: ${res.tool_called} · ${res.used_ollama ? "Ollama + simulated" : "simulated"}]\n${res.summary}`,
          },
        ]);
        onTrafficToolExecuted?.();
      } else {
        const response = await sendLocalChat(nextMessages);
        setMessages([...nextMessages, response.message]);
      }
    } catch (err) {
      if (abortRef.current !== abort) return; // conversation was cleared
      if (abort.signal.aborted) {
        setOutcome("Request cancelled.");
        return;
      }
      setError(err instanceof Error ? err.message : "Local AI chat request failed.");
    } finally {
      setSending(false);
    }
  }

  function handleNewConversation() {
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setMessages([]);
    previousRef.current = null;
    setPending([]);
    setUsed([]);
    setOutcome(null);
    setError(null);
    setInput("");
  }

  if (collapsed) {
    return (
      <aside className="ai-panel collapsed" aria-label="TERRAIN AI Assistant">
        <button
          type="button"
          className="btn btn-ghost"
          style={{ width: "100%", height: 34, borderRadius: 0 }}
          onClick={onToggleCollapse}
          aria-label="Expand AI Assistant panel"
          title="Expand TERRAIN AI Assistant"
        >
          <PanelLeftOpen size={14} />
        </button>
        <div className="ai-collapsed-indicator" title={`Ollama: ${ollama.status?.status ?? "unavailable"}`}>
          <Bot size={15} color={ready ? "var(--status-ok)" : "var(--text-muted)"} />
        </div>
      </aside>
    );
  }

  return (
    <aside
      className="ai-panel"
      aria-label="TERRAIN AI Assistant"
      onKeyDown={(e) => {
        if (e.key === "Escape" && window.innerWidth < 1024) onToggleCollapse();
      }}
    >
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Bot size={13} color="var(--accent)" />
          <span>TERRAIN Assistant</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 2 }}>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ height: 22, padding: "0 5px" }}
            onClick={handleNewConversation}
            title="Clear conversation"
            aria-label="New conversation"
          >
            <Trash2 size={14} />
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ height: 22, padding: "0 5px" }}
            onClick={onToggleCollapse}
            title="Collapse AI Assistant"
            aria-label="Collapse AI Assistant panel"
          >
            <PanelLeftClose size={13} />
          </button>
        </div>
      </div>

      <div className="ai-status-bar">
        <StatusBadge
          status={ollama.status?.status ?? "unavailable"}
          label={ready ? "Model Ready" : ollama.status?.reachable ? "Model Missing" : "AI Offline"}
        />
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 5px", fontSize: 11 }}
          onClick={onOpenSettings}
          title="Configure Ollama connection"
        >
          <Settings size={11} />
          <span>{ollama.status?.selected_model ?? "qwen3:8b"}</span>
        </button>
      </div>

      {pending.map((a, i) => (
        <div key={i} role="group" aria-label="Confirm action" style={{ fontSize: 11, padding: "0 8px" }}>
          {a.type === "change_city" ? "Switch city to" : "Move camera to"} {a.target}?{" "}
          <button type="button" className="btn" onClick={() => void perform(a)}>Confirm</button>
          <button type="button" className="btn btn-ghost" onClick={() => setPending((l) => l.filter((x) => x !== a))}>Cancel</button>
        </div>
      ))}
      {outcome && <p role="status" className="muted-note">{outcome}</p>}
      {used.length > 0 && (
        <details style={{ fontSize: 11, padding: "0 8px" }}>
          <summary>Data used: {used.map((u) => `${u.name}${u.ok ? "" : " (failed)"}`).join(", ")}</summary>
          {used.map((u, i) => <pre key={i} style={{ whiteSpace: "pre-wrap", maxHeight: 120, overflow: "auto" }}>{u.data}</pre>)}
        </details>
      )}

      <div
        className="ai-messages"
        ref={listRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
        }}
      >
        {messages.length === 0 ? (
          <div className="ai-empty-state">
            <div style={{ fontWeight: 600, color: "var(--text-primary)", fontSize: 12 }}>
              Local Urban Intelligence
            </div>
            <p className="muted-note" style={{ marginTop: 4 }}>
              {activeLocation
                ? `Active area: ${activeLocation.name}. `
                : ""}
              {ready
                ? "Connected to local Ollama."
                : ollama.status?.message ??
                  "Start Ollama locally to chat. TERRAIN's 3D map remains fully usable without AI."}
            </p>
          </div>
        ) : (
          <>
            {messages.map((msg, idx) => (
              <div key={idx} className={`chat-bubble ${msg.role}`} style={{ maxWidth: "96%" }}>
                <div className="chat-role">{msg.role === "user" ? "You" : "TERRAIN"}</div>
                <MessageContent text={msg.content} />
              </div>
            ))}
          </>
        )}
      </div>

      {sending && (
        <p role="status" className="thinking">
          <LoaderCircle size={14} /> Waiting for the local model…
        </p>
      )}

      {error && (
        <div className="ai-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn" onClick={retry} disabled={sending}>
            <RotateCcw size={13} /> Retry
          </button>
        </div>
      )}

      <form className="ai-composer" onSubmit={(e) => void handleSubmit(e)}>
        <textarea
          rows={1}
          className="ai-input"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={ready ? "Ask about this area…" : ollama.status?.reachable ? "Model missing — pull qwen3:8b" : "Ollama unavailable"}
          disabled={!ready || sending}
          aria-label="Message TERRAIN AI Assistant"
        />
        <button
          type="submit"
          className="btn btn-primary"
          style={{ padding: "0 11px" }}
          disabled={!ready || sending || !input.trim()}
          aria-label="Send message"
        >
          <Send size={13} />
        </button>
        {sending && ready && (
          <button type="button" className="btn" aria-label="Cancel request" title="Cancel request" onClick={() => abortRef.current?.abort()}>
            <Square size={13} />
          </button>
        )}
      </form>
    </aside>
  );
}
