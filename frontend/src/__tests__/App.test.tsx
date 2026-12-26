import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";

function mockBackendFetch(options?: {
  savedLocation?: Record<string, unknown> | null;
  ollamaReachable?: boolean;
  modelAvailable?: boolean;
}) {
  const reachable = options?.ollamaReachable ?? false;
  const modelAvailable = options?.modelAvailable ?? false;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);

      if (url.includes("/geography/search")) {
        return new Response(
          JSON.stringify({
            query: "Nashik",
            provider: "nominatim",
            cached: false,
            ambiguous: true,
            results: [
              {
                id: "nominatim:1",
                name: "Nashik",
                display_name: "Nashik, Maharashtra, India",
                place_type: "city",
                region: "Maharashtra",
                country: "India",
                country_code: "IN",
                lat: 19.9975,
                lon: 73.7898,
                bbox: null,
                importance: 0.72,
                source: "OpenStreetMap Nominatim",
                attribution: "© OpenStreetMap contributors",
              },
              {
                id: "nominatim:2",
                name: "Nashik District",
                display_name: "Nashik District, Maharashtra, India",
                place_type: "administrative",
                region: "Maharashtra",
                country: "India",
                country_code: "IN",
                lat: 20.01,
                lon: 73.81,
                bbox: null,
                importance: 0.5,
                source: "OpenStreetMap Nominatim",
                attribution: "© OpenStreetMap contributors",
              },
            ],
            message: "Found 2 matching locations.",
            attribution: "© OpenStreetMap contributors",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/geography/location")) {
        return new Response(
          JSON.stringify({
            location: options?.savedLocation ?? null,
            camera: null,
            selected_at: null,
            recent_locations: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "degraded",
            app_name: "TERRAIN",
            version: "0.1.0",
            environment: "test",
            timestamp: new Date().toISOString(),
            database: {
              status: "not_configured",
              configured: false,
              connected: false,
              target: null,
              postgis_available: false,
              postgis_version: null,
              message: "PostgreSQL is not configured.",
            },
            ollama: {
              status: reachable ? (modelAvailable ? "ok" : "degraded") : "unavailable",
              enabled: true,
              reachable,
              base_url: "http://localhost:11434",
              selected_model: "qwen3:8b",
              model_available: modelAvailable,
              message: reachable ? "Ollama reachable." : "Cannot reach Ollama.",
            },
            geography: {
              default_crs_epsg: 4326,
              tile_source_configured: true,
              tile_source_type: "openstreetmap_raster",
              osm_attribution: "OpenStreetMap contributors",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/projects")) {
        return new Response(
          JSON.stringify({
            projects: [],
            database_connected: false,
            message: "PostgreSQL is not configured.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/ai/status")) {
        return new Response(
          JSON.stringify({
            status: reachable ? (modelAvailable ? "ok" : "degraded") : "unavailable",
            enabled: true,
            reachable,
            base_url: "http://localhost:11434",
            ollama_version: reachable ? "0.6.0" : null,
            selected_model: "qwen3:8b",
            model_available: modelAvailable,
            fallback_model_available: false,
            embedding_model_available: false,
            installed_models: [],
            policy: {
              primary_model: "qwen3:8b",
              fallback_model: "qwen3:4b",
              embedding_model: "nomic-embed-text",
              context_length: 4096,
              max_loaded_llms: 1,
              keep_alive: "5m",
              auto_download_enabled: false,
              cloud_ai_required: false,
            },
            permissions: {
              chat_inference: true,
              database_read: false,
              database_write: false,
              filesystem_read: false,
              filesystem_write: false,
              shell_execute: false,
              external_network: false,
              tool_execution: false,
            },
            message: "Cannot reach Ollama at http://localhost:11434.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/ai/agent")) {
        return new Response(
          JSON.stringify({ answer: "Hello from local qwen3:8b inside TERRAIN.", tools_used: [], actions: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/ai/chat")) {
        return new Response(
          JSON.stringify({
            model: "qwen3:8b",
            message: {
              role: "assistant",
              content: "Hello from local qwen3:8b inside TERRAIN.",
            },
            done_reason: "stop",
            context_length: 4096,
            eval_duration_ms: 420.5,
            prompt_eval_count: 18,
            eval_count: 9,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/ai/test")) {
        return new Response(
          JSON.stringify({
            ok: false,
            status: "unavailable",
            reachable: false,
            base_url: "http://localhost:11434",
            checked_model: "qwen3:8b",
            model_available: false,
            latency_ms: null,
            ollama_version: null,
            message: "Cannot reach Ollama.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      return new Response("Not found", { status: 404 });
    }),
  );
}

describe("TERRAIN AppShell (Step 1)", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("opens location selection modal on first launch and supports ambiguous search results", async () => {
    mockBackendFetch();
    const user = userEvent.setup();
    render(<App />);

    expect(screen.getByText("Select a Geographical Location")).toBeInTheDocument();
    expect(screen.getByText("TERRAIN Assistant")).toBeInTheDocument();

    const input = screen.getByLabelText("Geographical location search");
    await user.type(input, "Nashik");

    expect(await screen.findByText("Nashik District")).toBeInTheDocument();
    expect(screen.getByText(/Found 2 matching locations/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Nashik city/i }));
    await waitFor(() => {
      expect(screen.queryByText("Select a Geographical Location")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Nashik, India")).toBeInTheDocument();
  });

  it("restores previously persisted location automatically on returning launch", async () => {
    const saved = {
      id: "nominatim:7",
      name: "Pune",
      display_name: "Pune, Maharashtra, India",
      place_type: "city",
      region: "Maharashtra",
      country: "India",
      country_code: "IN",
      lat: 18.5204,
      lon: 73.8567,
      bbox: null,
      importance: 0.8,
      source: "OpenStreetMap Nominatim",
      attribution: "© OpenStreetMap contributors",
    };
    window.localStorage.setItem(
      "mirror.active_location.v1",
      JSON.stringify({
        location: saved,
        camera: null,
        selected_at: new Date().toISOString(),
        recent_locations: [saved],
      }),
    );

    mockBackendFetch({ savedLocation: saved });
    render(<App />);

    expect(screen.queryByText("Select a Geographical Location")).not.toBeInTheDocument();
    expect(screen.getByText("Pune, India")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change Location" })).toBeInTheDocument();
    expect(screen.getByLabelText("Map layer manager")).toBeInTheDocument();
  });

  it("navigates to Settings and executes Ollama Test Connection", async () => {
    mockBackendFetch({
      savedLocation: {
        id: "nominatim:1",
        name: "London",
        display_name: "London, UK",
        place_type: "city",
        region: "England",
        country: "United Kingdom",
        country_code: "GB",
        lat: 51.5072,
        lon: -0.1276,
        bbox: null,
        importance: 0.9,
        source: "OpenStreetMap Nominatim",
        attribution: "© OpenStreetMap contributors",
      },
    });
    window.localStorage.setItem(
      "mirror.active_location.v1",
      JSON.stringify({
        location: {
          id: "nominatim:1",
          name: "London",
          display_name: "London, UK",
          place_type: "city",
          region: "England",
          country: "United Kingdom",
          country_code: "GB",
          lat: 51.5072,
          lon: -0.1276,
          bbox: null,
          importance: 0.9,
          source: "OpenStreetMap Nominatim",
          attribution: "© OpenStreetMap contributors",
        },
        camera: null,
        selected_at: new Date().toISOString(),
        recent_locations: [],
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole("button", { name: "Settings" }));
    expect(await screen.findByText("Local AI — Ollama Connection Manager")).toBeInTheDocument();
    expect(screen.getByText("Geography Data Sources & Providers")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Test Connection" }));
    expect(await screen.findByText(/Test result \[unavailable\]/)).toBeInTheDocument();
  });

  it("keeps left AI assistant input disabled when Ollama is unavailable", async () => {
    mockBackendFetch({ ollamaReachable: false, modelAvailable: false });
    render(<App />);

    expect(screen.getByText("AI Offline")).toBeInTheDocument();
    expect(screen.getByLabelText("Message TERRAIN AI Assistant")).toBeDisabled();
    expect(screen.getByLabelText("Send message")).toBeDisabled();
  });

  it("shows Model Ready and sends a local chat message when qwen3:8b is available", async () => {
    const saved = {
      id: "nominatim:7",
      name: "Pune",
      display_name: "Pune, Maharashtra, India",
      place_type: "city",
      region: "Maharashtra",
      country: "India",
      country_code: "IN",
      lat: 18.5204,
      lon: 73.8567,
      bbox: null,
      importance: 0.8,
      source: "OpenStreetMap Nominatim",
      attribution: "© OpenStreetMap contributors",
    };
    window.localStorage.setItem(
      "mirror.active_location.v1",
      JSON.stringify({
        location: saved,
        camera: null,
        selected_at: new Date().toISOString(),
        recent_locations: [saved],
      }),
    );
    mockBackendFetch({ savedLocation: saved, ollamaReachable: true, modelAvailable: true });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText("Model Ready")).toBeInTheDocument();
    const msgInput = screen.getByLabelText("Message TERRAIN AI Assistant");
    expect(msgInput).toBeEnabled();

    await user.type(msgInput, "Confirm local inference.");
    await user.click(screen.getByRole("button", { name: "Send message" }));

    expect(await screen.findByText("Confirm local inference.")).toBeInTheDocument();
    expect(
      await screen.findByText("Hello from local qwen3:8b inside TERRAIN."),
    ).toBeInTheDocument();
  });
});
