"""Tests for the LangGraph multi-agent workflow and thread checkpoint continuity."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.agents.graph import TripMateWorkflow
from app.config import Settings
from app.schemas import TravelRequest
from app.services.llm import GroqLLMService
from tests.conftest import FakeLLMClient


@pytest.mark.asyncio
async def test_workflow_runs_all_four_agents_in_fallback_mode() -> None:
    settings = Settings(
        groq_api_key=None,
        aviationstack_api_key=None,
        tavily_api_key=None,
        use_postgres_checkpointer=False,
        demo_mode_on_missing_keys=True,
    )
    wf = TripMateWorkflow(settings=settings, checkpointer=MemorySaver(), checkpoint_backend="memory")

    plan = await wf.run(
        TravelRequest(query="Plan a 4-day beach trip from Mumbai to Goa for 2 people under INR 45000.")
    )
    assert plan.thread_id.startswith("trip-")
    assert plan.revision == 1
    assert plan.intent.origin_iata == "BOM"
    assert plan.intent.destination_iata == "GOI"
    assert len(plan.flights) >= 1
    assert len(plan.hotels) >= 1
    assert len(plan.itinerary) == 4
    assert plan.budget.total_estimated_cost > 0

    trace_agents = [t.agent for t in plan.agent_traces]
    assert trace_agents == [
        "intent_parser",
        "flight_agent",
        "hotel_agent",
        "itinerary_agent",
        "final_response_agent",
    ]


@pytest.mark.asyncio
async def test_workflow_with_groq_llm_and_thread_continuity() -> None:
    settings = Settings(groq_api_key="fake-key", demo_mode_on_missing_keys=True)
    llm = GroqLLMService(settings, client=FakeLLMClient())
    wf = TripMateWorkflow(
        settings=settings,
        checkpointer=MemorySaver(),
        checkpoint_backend="memory",
        llm_service=llm,
    )

    first = await wf.run(
        TravelRequest(
            query="Plan a 4-day beach and seafood trip from Mumbai to Goa for 2 people under INR 45000",
            thread_id="session-goa-1",
        )
    )
    assert first.revision == 1
    assert first.llm_mode == "groq"
    assert first.selected_hotel is not None

    second = await wf.run(
        TravelRequest(
            query="Swap day 3 for water sports and reduce hotel budget",
            thread_id="session-goa-1",
        )
    )
    assert second.revision == 2
    assert second.thread_id == "session-goa-1"
    assert second.intent.is_follow_up is True

    saved_state = await wf.get_thread_state("session-goa-1")
    assert saved_state is not None
    assert len(saved_state["messages"]) == 4  # 2 user turns + 2 assistant summaries
