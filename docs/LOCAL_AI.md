# Local AI Configuration (Ollama)

MIRROR runs AI inference strictly locally through [Ollama](https://ollama.com). It does **not** depend on OpenAI, Gemini, Claude, or any cloud API key.

## Hardware Profile & Model Policy

- **Development GPU:** NVIDIA GeForce RTX 5060 Laptop GPU (~8 GB VRAM)
- **System RAM:** 16 GB
- **CPU:** Intel(R) Core(TM) i7-14650HX

Because VRAM is 8 GB, MIRROR enforces a **single-active-LLM policy** (`OLLAMA_MAX_LOADED_LLMS=1`) and a conservative initial context window (`OLLAMA_CONTEXT_LENGTH=4096`).

| Role | Default Model | Notes |
| --- | --- | --- |
| Primary LLM | `qwen3:8b` | Recommended `Q4_K_M` quantization (~5–6 GB VRAM) |
| Lightweight fallback | `qwen3:4b` | Useful when running heavy 3D/simulation workloads |
| Embeddings (future RAG) | `nomic-embed-text` | Prepared in config & availability checks; RAG deferred |

MIRROR **never automatically downloads models** during startup or API calls.

## Configuration Variables (`.env`)

```env
OLLAMA_ENABLED=true
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:8b
OLLAMA_FALLBACK_MODEL=qwen3:4b
OLLAMA_EMBEDDING_MODEL=nomic-embed-text
OLLAMA_CONTEXT_LENGTH=4096
OLLAMA_TIMEOUT_SECONDS=30
OLLAMA_CHAT_TIMEOUT_SECONDS=120
OLLAMA_MAX_LOADED_LLMS=1
OLLAMA_KEEP_ALIVE=5m
```

## Installing Models Manually (Windows PowerShell)

Verify Ollama is installed and running:

```powershell
ollama --version
ollama list
```

If needed, start the Ollama server:

```powershell
ollama serve
```

Pull models manually when you are ready:

```powershell
# Primary model
ollama pull qwen3:8b

# Optional lightweight model
ollama pull qwen3:4b

# Optional embedding model (prepared for future RAG step)
ollama pull nomic-embed-text
```

## Step 0 Endpoints

- `GET /api/v1/ai/status` — Checks reachability, installed models, policy, and permissions.
- `GET /api/v1/ai/models` — Lists locally installed models from Ollama.
- `POST /api/v1/ai/test` — Runs a live connectivity + model availability check (optional `{"model": "..."}`).
- `POST /api/v1/ai/chat` — Executes a non-streaming local chat turn through `IntelligenceOrchestrator`.

## Permission Boundaries

In Step 0, `backend/app/intelligence/permissions.py` enforces a default-deny policy:

- `chat_inference`: **allowed**
- `database_read`: **denied**
- `database_write`: **denied**
- `filesystem_read`: **denied**
- `filesystem_write`: **denied**
- `shell_execute`: **denied**
- `external_network`: **denied**
- `tool_execution`: **denied**

The LLM never connects directly to PostgreSQL, the filesystem, or the shell.
