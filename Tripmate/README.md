# TripMate AI

**Intelligent Multi-Agent Travel Planning and Recommendation System**

TripMate AI transforms natural-language travel requests into complete, personalized, budget-aware travel plans using **FastAPI**, **LangGraph**, **LangChain**, **Groq LLM**, **AviationStack**, **Tavily**, and **PostgreSQL** checkpointing.

---

## Key Features

- **Natural-Language Trip Planning**: Enter a single prompt such as *"Plan a 5-day beach and seafood trip from Mumbai to Goa for 2 people under INR 45000"* with optional structured overrides.
- **4 Specialized LangGraph Agents**:
  1. **Flight Research Agent** (`flight_agent`): AviationStack schedule lookup + route-aware fare estimation.
  2. **Hotel Research Agent** (`hotel_agent`): Tavily web research + amenity extraction + budget-tier matching.
  3. **Itinerary Generation Agent** (`itinerary_agent`): Groq LLM day-by-day scheduling grounded in arrival, hotel neighborhood, and preferences.
  4. **Final Response & Budget Agent** (`final_response_agent`): Deterministic expense estimation + budget variance analysis + personalized travel recommendations.
- **PostgreSQL Workflow Checkpointing & Thread Continuity**: Continue and refine any existing trip using its `thread_id` (e.g., *"Swap day 3 for water sports and lower hotel budget"*). Automatically falls back to in-memory `MemorySaver` if PostgreSQL is not yet running locally.
- **Full-Stack Web Interface**: Responsive Jinja2 + HTML/CSS/JavaScript dashboard featuring light/dark mode, interactive tabs (Overview, Flights, Hotels, Itinerary, Budget SVG chart, Agent Traces), saved session management, system health diagnostics, JSON export, and print/PDF styling.
- **CLI Support**: Run one-shot or interactive multi-turn sessions straight from the terminal.
- **Graceful API Fallback Mode**: Works cleanly out of the box with clearly labeled sample/heuristic results when API keys are omitted, and upgrades seamlessly to live data as soon as keys are set in `.env`.
- **Docker Ready**: Includes multi-stage-friendly non-root `Dockerfile` and `docker-compose.yml` with PostgreSQL 16 and health checks.

---

## Project Structure

```text
Tripmate/
├── app/
│   ├── main.py                  # FastAPI entrypoint, lifespan, exception handlers, Jinja2 index
│   ├── config.py                # Pydantic BaseSettings configuration
│   ├── schemas.py               # Strict Pydantic v2 request/response/domain models
│   ├── logging_config.py        # Structured logging setup
│   ├── cli.py                   # One-shot & interactive CLI runner
│   ├── agents/
│   │   ├── state.py             # Shared LangGraph TravelWorkflowState
│   │   ├── prompts.py           # Engineered prompts for Groq LLM agents
│   │   ├── nodes.py             # Intent parser + 4 specialized agents
│   │   └── graph.py             # StateGraph orchestration & checkpointer binding
│   ├── services/
│   │   ├── airports.py          # City->IATA lookup, FX helpers, heuristic NLP parser
│   │   ├── llm.py               # LangChain ChatGroq client + safe JSON parsing
│   │   ├── aviationstack.py     # AviationStack async flight lookup + fallback
│   │   ├── tavily_service.py    # Tavily async hotel search + fallback
│   │   └── budget.py            # Deterministic expense breakdown engine
│   ├── db/
│   │   ├── checkpointer.py      # AsyncPostgresSaver lifecycle + MemorySaver fallback
│   │   └── sessions.py          # Session history CRUD (PostgreSQL + in-memory)
│   ├── api/
│   │   └── routes.py            # REST endpoints (/api/health, /api/agents, /api/plan, /api/sessions)
│   ├── templates/
│   │   └── index.html           # Accessible Jinja2 web interface
│   └── static/
│       ├── css/styles.css       # Modern responsive light/dark design system
│       └── js/app.js            # Safe DOM rendering, tabs, SVG budget chart, dialogs
├── docs/
│   └── ARCHITECTURE.md          # Requirements analysis, Mermaid diagrams, evaluation mapping
├── tests/                       # Comprehensive pytest suite
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
└── .env.example
```

---

## Quick Start (Local Development)

### 1. Create virtual environment & install dependencies

Using **uv** (recommended):
```bash
uv venv --python 3.12
uv pip install -r requirements.txt
```

Or using standard **pip**:
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` to add your keys:
- `GROQ_API_KEY` — https://console.groq.com/
- `AVIATIONSTACK_API_KEY` — https://aviationstack.com/
- `TAVILY_API_KEY` — https://tavily.com/
- `DATABASE_URL` — e.g. `postgresql://tripmate:tripmate@localhost:5432/tripmate`

> Leave `DEMO_MODE_ON_MISSING_KEYS=true` to test the complete workflow immediately even before adding live API keys. Set it to `false` to enforce strict API key presence.

### 3. Run the FastAPI server

```bash
uvicorn app.main:app --reload --port 8000
```

Open:
- **Web App**: http://localhost:8000
- **Interactive OpenAPI Docs**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/api/health

### 4. Run via CLI

One-shot query:
```bash
python -m app.cli "Plan a 5-day beach and seafood trip from Mumbai to Goa for 2 people under INR 45000."
```

Continue an existing thread:
```bash
python -m app.cli --thread-id trip-abc123 "Swap day 3 for water sports and use a cheaper hotel"
```

Interactive multi-turn session:
```bash
python -m app.cli --interactive
```

JSON output:
```bash
python -m app.cli --json "Weekend trip from New York to Paris for 2 travelers"
```

---

## Running with Docker Compose (App + PostgreSQL 16)

```bash
cp .env.example .env
docker compose up --build
```

This starts:
- `tripmate-postgres`: PostgreSQL 16 with persistent volume and healthcheck on port `5432`.
- `tripmate-app`: TripMate AI FastAPI service on port `8000`, automatically connected to PostgreSQL checkpointing (`AsyncPostgresSaver`).

Stop containers:
```bash
docker compose down
```

---

## API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Renders the Jinja2 web interface |
| `GET` | `/api/health` | System health check + status of Groq, AviationStack, Tavily, PostgreSQL |
| `GET` | `/api/agents` | Lists the 4 specialized LangGraph agents, roles, and tools |
| `POST` | `/api/plan` | Generates or refines a travel plan (accepts optional `thread_id`) |
| `GET` | `/api/sessions` | Lists saved travel planning sessions |
| `GET` | `/api/sessions/{thread_id}` | Retrieves full session details, message history, and latest plan |
| `DELETE` | `/api/sessions/{thread_id}` | Deletes a saved session |

---

## Running Tests

```bash
pytest
```

The test suite validates:
- Pydantic request validation and date/currency edge cases
- Groq LLM JSON parsing and error fallback
- AviationStack and Tavily HTTP clients (mocked live responses, API errors, missing keys)
- Budget estimation accuracy and over/under-budget detection
- All 4 LangGraph agents, shared state flow, and multi-turn `thread_id` checkpoint continuity
- FastAPI REST endpoints, error handling, health checks, session CRUD, and Jinja2 HTML serving
- CLI argument parsing and formatting

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for system diagrams and evaluation-criterion mapping.

---

## Work Breakdown Structure (Milestone & Task Subfolders)

The repository also includes organized deliverable subfolders matching the 5 Milestones and 14 Tasks (safe to zip/upload individually; live `.env` secrets are excluded):

- **M1_Environment_Setup_Config_and_Architecture/**
  - `Task_1_1_Configure_Python_Development_Environment/`
  - `Task_1_2_Configure_API_Credentials_and_Database_Connectivity/`
- **M2_FastAPI_Input_Processing_and_LLM_Integration/**
  - `Task_2_1_Develop_FastAPI_Application_and_Request_Processing/`
  - `Task_2_2_Implement_Error_Handling_and_Health_Monitoring/`
  - `Task_2_3_Integrate_Groq_LLM_and_Travel_Planning_Prompts/`
- **M3_Multi_Agent_Workflow_and_External_Services/**
  - `Task_3_1_Design_and_Develop_Multi_Agent_Workflow_Architecture/`
  - `Task_3_2_Develop_Itinerary_and_Final_Response_Agents/`
  - `Task_3_3_Integrate_External_Travel_Services_and_Checkpointing/`
- **M4_Web_Interface_and_Full_Stack_Integration/**
  - `Task_4_1_Develop_Travel_Planning_User_Interface/`
  - `Task_4_2_Integrate_Frontend_with_Backend_and_Workflow/`
  - `Task_4_3_Implement_Travel_Results_Presentation/`
- **M5_Testing_Validation_Containerisation_and_Deployment/**
  - `Task_5_1_Perform_Functional_and_AI_Workflow_Testing/`
  - `Task_5_2_Perform_API_Database_and_End_to_End_Testing/`
  - `Task_5_3_Configure_Application_Execution_and_Deployment/`

> Always run `uvicorn app.main:app --reload --port 8000` and `pytest` from the project root directory so imports resolve cleanly from `app/` and `tests/`.
