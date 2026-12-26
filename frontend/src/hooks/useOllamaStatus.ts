import { useCallback, useEffect, useState } from "react";
import { fetchAIStatus, testOllamaConnection } from "@/services/aiService";
import type { AIStatusResponse, AITestResponse } from "@/types/api";

export interface OllamaStatusState {
  status: AIStatusResponse | null;
  lastTest: AITestResponse | null;
  loading: boolean;
  testing: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  runTest: (model?: string) => Promise<void>;
}

export function useOllamaStatus(): OllamaStatusState {
  const [status, setStatus] = useState<AIStatusResponse | null>(null);
  const [lastTest, setLastTest] = useState<AITestResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [testing, setTesting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchAIStatus();
      setStatus(data);
    } catch (err) {
      setStatus(null);
      setError(
        err instanceof Error
          ? err.message
          : "Unable to query Ollama status from backend.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const runTest = useCallback(async (model?: string) => {
    setTesting(true);
    setError(null);
    try {
      const result = await testOllamaConnection(model);
      setLastTest(result);
      const updated = await fetchAIStatus();
      setStatus(updated);
    } catch (err) {
      setLastTest(null);
      setError(
        err instanceof Error ? err.message : "Connection test request failed.",
      );
    } finally {
      setTesting(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { status, lastTest, loading, testing, error, refresh, runTest };
}
