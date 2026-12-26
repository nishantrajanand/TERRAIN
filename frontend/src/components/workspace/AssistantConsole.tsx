import { FormEvent, useState } from "react";
import { Send, Settings } from "lucide-react";
import { StatusBadge } from "@/components/common/StatusBadge";
import type { OllamaStatusState } from "@/hooks/useOllamaStatus";
import { sendLocalChat } from "@/services/aiService";
import type { ChatMessage } from "@/types/api";

interface AssistantConsoleProps {
  ollama: OllamaStatusState;
  onOpenSettings: () => void;
}

export function AssistantConsole({ ollama, onOpenSettings }: AssistantConsoleProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);

  const ready = Boolean(ollama.status?.reachable && ollama.status?.model_available);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sending || !ready) return;

    const nextMessages: ChatMessage[] = [...messages, { role: "user", content: trimmed }];
    setMessages(nextMessages);
    setInput("");
    setSending(true);
    setChatError(null);

    try {
      const response = await sendLocalChat(nextMessages);
      setMessages([...nextMessages, response.message]);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Local chat request failed.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="chat-shell">
      <div className="page-header" style={{ marginBottom: 12 }}>
        <div>
          <h1 className="page-title">Local AI Console</h1>
          <p className="page-subtitle">
            Basic non-streaming chat routed to local Ollama. Tool calling, RAG, and database access are intentionally disabled in Step 0.
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <StatusBadge status={ollama.status?.status ?? "unavailable"} />
          <button type="button" className="btn" onClick={onOpenSettings}>
            <Settings size={13} />
            AI Settings
          </button>
        </div>
      </div>

      <div className="chat-messages">
        {messages.length === 0 ? (
          <div style={{ margin: "auto", textAlign: "center", maxWidth: 440, color: "var(--text-secondary)" }}>
            <p style={{ margin: 0, fontWeight: 500, color: "var(--text-primary)" }}>
              {ready
                ? `Connected to ${ollama.status?.selected_model}`
                : "Local AI inference is currently unavailable"}
            </p>
            <p className="muted-note">
              {ready
                ? "Send a prompt to verify local Ollama inference via POST /api/v1/ai/chat."
                : ollama.status?.message ??
                  "Start Ollama locally and ensure your configured model is installed. TERRAIN remains usable without AI."}
            </p>
          </div>
        ) : (
          messages.map((msg, idx) => (
            <div key={idx} className={`chat-bubble ${msg.role}`}>
              <div className="chat-role">{msg.role}</div>
              <div>{msg.content}</div>
            </div>
          ))
        )}
      </div>

      {chatError && (
        <p className="muted-note" style={{ color: "var(--status-err)" }}>
          {chatError}
        </p>
      )}

      <form className="chat-composer" onSubmit={(e) => void handleSubmit(e)}>
        <input
          type="text"
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={
            ready
              ? `Message ${ollama.status?.selected_model}...`
              : "Ollama or model unavailable — check AI Settings"
          }
          disabled={!ready || sending}
        />
        <button type="submit" className="btn btn-primary" disabled={!ready || sending || !input.trim()}>
          <Send size={13} />
          {sending ? "Sending..." : "Send"}
        </button>
      </form>
    </div>
  );
}
