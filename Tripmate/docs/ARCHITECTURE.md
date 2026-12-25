# TripMate AI – System & Multi-Agent Architecture

## 1. Requirements Analysis

TripMate AI automates end-to-end travel planning by converting natural-language requests into structured, budget-aware, personalized travel plans. It eliminates manual tab-switching across flight portals, hotel directories, itinerary blogs, and spreadsheets.

### Core Functional Requirements
- Accept natural-language travel prompts with optional structured overrides (origin, destination, dates, duration, travelers, budget, currency, cabin class, stay style, interests).
- Extract and validate trip parameters using Pydantic v2 and Groq LLM (with deterministic NLP fallback).
- Coordinate four specialized LangGraph agents over a shared, JSON-serializable workflow state.
- Integrate AviationStack for flight research and Tavily Search for hotel research.
- Generate contextual day-by-day itineraries and final personalized travel recommendations via Groq LLM.
- Calculate deterministic trip expenses and budget variance across flights, accommodation, food, activities, transit, and contingency.
- Persist workflow state and multi-turn conversation history in PostgreSQL via LangGraph `AsyncPostgresSaver` using unique `thread_id` keys.
- Serve a responsive, accessible Jinja2 web interface alongside REST APIs and a CLI.

### Non-Functional Requirements
- **Resilience**: Graceful degradation and transparent source labeling (`live` vs `fallback`) when optional external API keys or PostgreSQL are unavailable.
- **Security**: Pydantic validation, parameterized SQL queries, DOM-safe rendering (no unsafe `innerHTML`), validated external link schemes, and non-root Docker runtime.
- **Observability**: Per-agent execution telemetry (`agent_traces`), duration timings, and `/api/health` diagnostics.
- **Testability**: Dependency-injected services for deterministic automated testing without live API keys.

---

## 2. High-Level Architecture

```mermaid
flowchart TB
    User["User (Web Browser / CLI)"] --> UI["Jinja2 + HTML/CSS/JS Frontend"]
    User --> CLI["app/cli.py (One-shot & Interactive CLI)"]
    UI --> API["FastAPI REST API (app/main.py, app/api/routes.py)"]
    CLI --> WF["TripMateWorkflow (LangGraph StateGraph)"]
    API --> WF

    subgraph Graph["Multi-Agent LangGraph Workflow (Shared TravelWorkflowState)"]
        P["Node 0: Intent Parser<br/>(Groq LLM + NLP Rules)"]
        A1["Agent 1: Flight Research<br/>(AviationStack Client)"]
        A2["Agent 2: Hotel Research<br/>(Tavily Search Client)"]
        A3["Agent 3: Itinerary Generation<br/>(Groq LLM + Templates)"]
        A4["Agent 4: Final Response & Budget<br/>(Budget Engine + Groq LLM)"]
        P --> A1 --> A2 --> A3 --> A4
    end

    WF --> P
    A1 --> Av["AviationStack API"]
    A2 --> Tv["Tavily Search API"]
    P --> Gq["Groq LLM (LangChain ChatGroq)"]
    A3 --> Gq
    A4 --> Gq

    WF --> CP["PostgreSQL Checkpointer<br/>(AsyncPostgresSaver / MemorySaver fallback)"]
    API --> SS["SessionStore<br/>(tripmate_sessions table / memory)"]
    CP --> PG[("PostgreSQL 16")]
    SS --> PG
```

---

## 3. Specialized Agent Responsibilities

| Node / Agent | File | Responsibility | External Tools | Outputs Added to Shared State |
| :--- | :--- | :--- | :--- | :--- |
| `parse_intent` | `app/agents/nodes.py` | Normalizes natural-language prompts, applies overrides, and merges prior checkpointed session intent on follow-up turns. | Groq LLM (`ChatGroq`), `app/services/airports.py` | `intent`, `revision`, `messages`, `agent_traces` |
| `flight_agent` | `app/agents/nodes.py` | Retrieves flight schedules for `origin_iata -> destination_iata`, estimates round-trip fares, and selects the best-value flight. | `AviationStackService` (`httpx`) | `flights`, `selected_flight`, `warnings` |
| `hotel_agent` | `app/agents/nodes.py` | Searches accommodation matching destination, style, travelers, and interests; extracts amenities and picks the top option. | `TavilyHotelService` (`httpx`) | `hotels`, `selected_hotel`, `warnings` |
| `itinerary_agent` | `app/agents/nodes.py` | Generates a balanced, preference-aware day-by-day schedule grounded in flight arrival, hotel area, and follow-up refinements. | Groq LLM + `ITINERARY_SYSTEM_PROMPT` | `itinerary`, `warnings` |
| `final_response_agent` | `app/agents/nodes.py` | Computes deterministic expense breakdown, evaluates budget variance, and synthesizes executive summary + actionable tips. | `estimate_budget`, Groq LLM + `FINAL_RESPONSE_SYSTEM_PROMPT` | `budget`, `executive_summary`, `recommendations`, `final_plan` |

---

## 4. Session Checkpointing & Thread Continuity

```mermaid
sequenceDiagram
    participant U as User
    participant API as FastAPI /api/plan
    participant G as LangGraph StateGraph
    participant PG as PostgreSQL Checkpointer

    U->>API: POST /api/plan ("5-day Mumbai to Goa trip...")
    API->>G: ainvoke(state, thread_id="trip-abc123")
    G->>PG: Persist checkpoint (rev=1, intent, plan, messages)
    G-->>API: TravelPlanResponse (thread_id="trip-abc123", rev=1)
    API-->>U: Full plan + thread_id

    U->>API: POST /api/plan (thread_id="trip-abc123", "Swap day 3 for water sports")
    API->>G: ainvoke(state, thread_id="trip-abc123")
    G->>PG: Load checkpoint (rev=1 intent, itinerary, messages)
    G->>PG: Persist updated checkpoint (rev=2)
    G-->>API: Refined TravelPlanResponse (rev=2)
    API-->>U: Updated plan + trace
```

---

## 5. Milestone & Evaluation Mapping

| Milestone / Criterion | Weight | Implemented Artifacts |
| :--- | :--- | :--- |
| Requirement Analysis & Environment Config | 15% | `docs/ARCHITECTURE.md`, `app/config.py`, `.env.example`, `pyproject.toml`, `requirements.txt` |
| FastAPI Development & LLM Integration | 20% | `app/main.py`, `app/api/routes.py`, `app/schemas.py`, `app/services/llm.py`, `app/agents/prompts.py` |
| Multi-Agent Workflow & External APIs | 30% | `app/agents/*`, `app/services/aviationstack.py`, `app/services/tavily_service.py`, `app/services/budget.py`, `app/db/*` |
| Web Interface & Application Integration | 20% | `app/templates/index.html`, `app/static/css/styles.css`, `app/static/js/app.js` |
| Testing, Validation & Deployment | 15% | `tests/*`, `app/cli.py`, `Dockerfile`, `docker-compose.yml`, `README.md` |
