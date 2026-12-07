# Multi-Model Mixture-of-Agents (MoA) Research Application

Full-stack **Multi-Model Mixture-of-Agents (MoA)** AI research application featuring a modular async FastAPI backend, SQLite persistence (`SQLAlchemy` + `aiosqlite`), real-time Server-Sent Events (SSE), configurable LLM providers, and a modern React + TypeScript workspace.

## Architecture Diagram

```mermaid
flowchart LR
    UI["React + TypeScript Workspace<br/>(Vite :5173)"] -->|"POST /api/investigate<br/>GET /api/investigate/{id}<br/>GET /api/investigations<br/>GET /health"| API["FastAPI Router Layer<br/>(:8000)"]
    UI <-->|"SSE /api/investigate/{id}/stream<br/>(Last-Event-ID / after_id resume)"| BUS["InvestigationEventBus<br/>(SQLite Log + asyncio.Queue)"]

    API --> SVC["InvestigationService<br/>(UUID Isolation & Task Registry)"]
    SVC --> ORCH["MoAOrchestrator"]
    ORCH --> BUS

    subgraph Phase1["Phase 1 — Simultaneous Isolated Panelists (asyncio.gather)"]
        P1["Panelist 1<br/>(Exact Original Prompt)"]
        P2["Panelist 2<br/>(Exact Original Prompt)"]
        P3["Panelist 3<br/>(Exact Original Prompt)"]
    end

    ORCH --> P1
    ORCH --> P2
    ORCH --> P3

    P1 --> BARRIER{"Hard Barrier<br/>All 3 Settled?"}
    P2 --> BARRIER
    P3 --> BARRIER

    BARRIER -->|">= 1 Succeeded"| AGG["Aggregator Model<br/>Consensus / Contradictions /<br/>Unique Insights / Missing Info /<br/>Final Merged Answer"]
    BARRIER -->|"0 Succeeded"| SKIP["Skip Aggregation<br/>(Mark Failed Cleanly)"]

    SVC --> DB[("SQLite (WAL Mode)<br/>investigations<br/>panelist_responses<br/>aggregation_results<br/>investigation_events")]
    ORCH --> DB
```

## Core System Guarantees

1. **Simultaneous Concurrency (`asyncio`)**: All three panelist calls execute concurrently over a shared `httpx.AsyncClient` connection pool.
2. **Strict Prompt Isolation**: Every panelist receives only the exact original user prompt and its own slot configuration—never sibling panelist responses.
3. **Single-Pass Execution**: Panelists are called once per investigation with no duplicate retries.
4. **Resilience**: Per-panelist `asyncio.wait_for` timeouts, empty-response checks, and HTTP/transport error capture prevent one failure from crashing sibling panelists or the investigation.
5. **Hard Synchronization Barrier**: Aggregation begins only after all three panelist tasks have completed, timed out, returned empty, or failed.
6. **Critical Epistemic Aggregation**: The aggregator preserves all successful original answers and outputs `consensus`, `contradictions`, `unique_insights`, `missing_information`, and `final_answer`—explicitly instructed never to equate majority agreement with proof of correctness.
7. **Investigation Isolation**: Every request receives a unique UUID `investigation_id`, isolated DB records, isolated SSE channels, and frontend `AbortController` + `EventSource` guards.
8. **Secret Protection**: API keys use Pydantic `SecretStr`, are never accepted in API request payloads (`extra="forbid"` on `ModelOverride`), are redacted from structured JSON logs, and are never returned to clients.

## Project Structure

```text
.
├── .env.example                    # Environment configuration template
├── .gitignore
├── pyproject.toml                  # Python project metadata & pytest config
├── requirements.txt                # Backend Python dependencies
├── README.md
├── app/
│   ├── main.py                     # FastAPI app factory, lifespan, CORS, exception handlers
│   ├── core/
│   │   ├── config.py               # Pydantic BaseSettings & ModelSlotConfig
│   │   ├── logging.py              # Structured JSON logging + SecretRedactor
│   │   └── exceptions.py           # Domain errors & safe HTTP handlers
│   ├── db/
│   │   ├── base.py
│   │   ├── models.py               # Investigation, PanelistResponse, AggregationResult, InvestigationEvent
│   │   └── session.py              # Async SQLite engine (WAL mode, busy_timeout)
│   ├── providers/
│   │   ├── base.py                 # BaseLLMProvider, LLMGenerationRequest/Result
│   │   ├── openai_compatible.py    # OpenAI, OpenRouter, Groq, Together, DeepSeek, Perplexity, OpenAI-compatible
│   │   ├── anthropic.py            # Anthropic Messages API
│   │   ├── gemini.py               # Google Gemini generateContent (header auth)
│   │   └── registry.py             # Shared HTTP client factory
│   ├── schemas/
│   │   ├── health.py
│   │   └── investigation.py
│   ├── services/
│   │   ├── aggregator_prompt.py    # Synthesis prompt & resilient JSON parser
│   │   ├── event_bus.py            # Persistent SSE replay + bounded live pub/sub
│   │   ├── investigation_service.py# Request lifecycle & graceful shutdown cancellation
│   │   └── orchestrator.py         # Concurrent MoA engine & barrier coordinator
│   └── api/
│       ├── dependencies.py
│       └── routes/
│           ├── health.py           # GET /health
│           └── investigations.py   # /api/investigate* & /api/investigations
├── tests/                          # Backend unit, concurrency, security, SSE & DB tests
└── frontend/
    ├── package.json
    ├── vite.config.ts              # Vite proxy (/api, /health -> :8000) & Vitest config
    ├── index.html
    └── src/
        ├── App.tsx
        ├── index.css               # Light/Dark research workspace design system
        ├── api/client.ts           # Typed HTTP client
        ├── hooks/
        │   ├── useInvestigationSession.ts  # Isolated SSE + reconnect + detail sync
        │   └── useTheme.ts
        ├── components/
        │   ├── AggregatorSection.tsx
        │   ├── CopyButton.tsx
        │   ├── ExecutionPipelineBar.tsx
        │   ├── PanelistCard.tsx
        │   ├── PromptComposer.tsx
        │   └── SidebarHistory.tsx
        └── test/
            ├── setup.ts
            └── App.test.tsx        # Frontend UI, SSE streaming, isolation & reconnect tests
```

## Windows Installation & Execution Instructions

### Prerequisites
- Python **3.11+** (tested on Python 3.12)
- Node.js **20+** & npm (tested on Node 24)

### 1. Backend Setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` to configure your LLM providers and API keys. Supported providers:
`openai`, `openai_compatible`, `anthropic`, `gemini`, `openrouter`, `groq`, `together`, `deepseek`, `perplexity`.

Start the FastAPI backend:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Frontend Setup (PowerShell)

> **Windows Note:** If PowerShell restricts running `npm.ps1` due to execution policy, use `npm.cmd` directly as shown below.

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open **http://127.0.0.1:5173** in your browser. Vite automatically proxies `/api` and `/health` requests (including SSE streams) to `http://127.0.0.1:8000`.

### 3. Interactive API Documentation

With the backend running, inspect live OpenAPI documentation at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

## API Reference

| Method | Endpoint | Status | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/register` | `201` | Register a user in SQLite (`PBKDF2-HMAC-SHA256`), issue session, and set `HttpOnly` cookie |
| `POST` | `/api/auth/login` | `200` | Verify email or username + password against SQLite and start a persistent session |
| `POST` | `/api/auth/logout` | `200` | Revoke the active database session and clear the session cookie |
| `GET` | `/api/auth/me` | `200` / `401` | Return the currently authenticated user profile |
| `POST` | `/api/investigate` | `202` | Start an isolated MoA investigation for one prompt (optional provider/model overrides; never accepts keys or `base_url`) |
| `GET` | `/api/investigate/{id}` | `200` / `404` | Retrieve investigation status, verbatim panelist responses, errors, and structured aggregation |
| `GET` | `/api/investigate/{id}/stream` | `200` / `404` | Stream real-time SSE events; supports `Last-Event-ID` header and `?after_id=` resumption |
| `GET` | `/api/investigations` | `200` | List investigations (`limit`, `offset`, `status`) ordered newest first |
| `POST` | `/api/tts` | `200` | Synthesize regional neural Voice Tutor MP3 (`en`, `hi`, `mr`, `kn`) |
| `GET` | `/health` | `200` / `503` | Check SQLite connectivity, active investigation count, and sanitized model configuration status |

### Example `POST /api/investigate` Payload

```json
{
  "prompt": "Compare Raft and Multi-Paxos for strongly consistent metadata storage."
}
```

### Real-Time SSE Event Flow

1. `investigation_started`
2. `panelist_started` (`slot_index`: `1 | 2 | 3`)
3. `panelist_completed` (includes `raw_response`, `latency_ms`, `token_usage`) or `panelist_failed` (`status`: `failed | timed_out | empty`)
4. `all_panelists_finished` (emitted only after all 3 panelists reach terminal states)
5. `aggregation_started` (or `aggregation_skipped` if 0 panelists succeeded)
6. `aggregation_completed` (includes `consensus`, `contradictions`, `unique_insights`, `missing_information`, `final_answer`) or `aggregation_failed`
7. `investigation_completed` or `investigation_failed`

## Running Automated Tests

### Backend Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### Frontend Tests & Production Build
```powershell
cd frontend
npm.cmd test
npm.cmd run build
```

## Production Deployment

FastAPI automatically serves the compiled React SPA (`frontend/dist`) alongside `/api/*` and `/health` in a single service.

### Option 1: Deploy with Docker (Any Cloud / VPS)
```bash
docker build -t moa-workspace .
docker run -p 8000:8000 \
  -v moa_data:/data \
  -e AUTH_REQUIRED=true \
  -e GEMINI_API_KEY="your-key" \
  -e PANELIST_1_PROVIDER=gemini -e PANELIST_1_MODEL=gemini-3.5-flash-lite \
  -e PANELIST_2_PROVIDER=gemini -e PANELIST_2_MODEL=gemini-3.1-flash-lite-preview \
  -e PANELIST_3_PROVIDER=gemini -e PANELIST_3_MODEL=gemini-flash-lite-latest \
  -e AGGREGATOR_PROVIDER=gemini -e AGGREGATOR_MODEL=gemini-3.1-flash-lite \
  moa-workspace
```

### Option 2: One-Click Render Blueprint
1. Push this repository to GitHub (`.env` and `moa.db*` are gitignored and never committed).
2. In Render, choose **New + -> Blueprint** and select this repository (`render.yaml` configures Docker build, `/health` check, and persistent `/data/moa.db` storage).
3. Enter your provider API keys (`GEMINI_API_KEY`, etc.) in the Render environment prompt and deploy.

> Note: Local Ollama (`http://127.0.0.1:11434/v1`) runs on your local PC; for cloud hosting without a remote GPU host, configure cloud providers (Gemini, Groq, OpenRouter, OpenAI, etc.) in the host environment variables.
