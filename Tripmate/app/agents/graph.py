"""LangGraph workflow compilation and execution orchestration."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import WorkflowNodes
from app.agents.state import TravelWorkflowState
from app.config import Settings
from app.schemas import AgentInfo, TravelPlanResponse, TravelRequest
from app.services.aviationstack import AviationStackService
from app.services.llm import GroqLLMService
from app.services.tavily_service import TavilyHotelService

logger = logging.getLogger(__name__)

AGENT_CATALOG: list[AgentInfo] = [
    AgentInfo(
        id="flight_agent",
        name="Flight Research Agent",
        role="Queries flight schedules and selects the best-value route matching origin, destination, and cabin class.",
        tools=["AviationStack API", "Airport IATA Resolver", "Fare Estimator"],
        inputs=["ParsedIntent"],
        outputs=["flights", "selected_flight"],
    ),
    AgentInfo(
        id="hotel_agent",
        name="Hotel Research Agent",
        role="Researches accommodation options aligned with destination, group size, preferences, and budget tier.",
        tools=["Tavily Search API", "Amenity Extractor"],
        inputs=["ParsedIntent"],
        outputs=["hotels", "selected_hotel"],
    ),
    AgentInfo(
        id="itinerary_agent",
        name="Itinerary Generation Agent",
        role="Builds a personalized day-by-day schedule incorporating flight timings, hotel location, and user preferences.",
        tools=["Groq LLM (LangChain)", "Prompt Templates", "Fallback Planner"],
        inputs=["ParsedIntent", "selected_flight", "selected_hotel", "follow_up_instruction"],
        outputs=["itinerary"],
    ),
    AgentInfo(
        id="final_response_agent",
        name="Final Response & Budget Agent",
        role="Calculates deterministic trip expenses, checks budget variance, and synthesizes personalized recommendations.",
        tools=["Budget Engine", "Groq LLM (LangChain)"],
        inputs=["ParsedIntent", "flights", "hotels", "itinerary"],
        outputs=["budget", "executive_summary", "recommendations", "final_plan"],
    ),
]


class TripMateWorkflow:
    """Compiles and invokes the TripMate AI multi-agent LangGraph pipeline."""

    def __init__(
        self,
        settings: Settings,
        checkpointer: Any,
        checkpoint_backend: str = "memory",
        llm_service: Optional[GroqLLMService] = None,
        flight_service: Optional[AviationStackService] = None,
        hotel_service: Optional[TavilyHotelService] = None,
    ) -> None:
        self.settings = settings
        self.checkpointer = checkpointer
        self.checkpoint_backend = checkpoint_backend
        self.llm_service = llm_service or GroqLLMService(settings)
        self.flight_service = flight_service or AviationStackService(settings)
        self.hotel_service = hotel_service or TavilyHotelService(settings)
        self.nodes = WorkflowNodes(
            settings=settings,
            llm_service=self.llm_service,
            flight_service=self.flight_service,
            hotel_service=self.hotel_service,
        )
        self.graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder = StateGraph(TravelWorkflowState)
        builder.add_node("parse_intent", self.nodes.parse_intent_node)
        builder.add_node("flight_agent", self.nodes.flight_research_node)
        builder.add_node("hotel_agent", self.nodes.hotel_research_node)
        builder.add_node("itinerary_agent", self.nodes.itinerary_generation_node)
        builder.add_node("final_response_agent", self.nodes.final_response_node)

        builder.add_edge(START, "parse_intent")
        builder.add_edge("parse_intent", "flight_agent")
        builder.add_edge("flight_agent", "hotel_agent")
        builder.add_edge("hotel_agent", "itinerary_agent")
        builder.add_edge("itinerary_agent", "final_response_agent")
        builder.add_edge("final_response_agent", END)

        return builder.compile(checkpointer=self.checkpointer)

    async def run(self, request: TravelRequest) -> TravelPlanResponse:
        """Execute the multi-agent workflow for a new or continued thread."""
        thread_id = request.thread_id or f"trip-{uuid.uuid4().hex[:10]}"
        config = {"configurable": {"thread_id": thread_id}}

        input_state: TravelWorkflowState = {
            "thread_id": thread_id,
            "checkpoint_backend": self.checkpoint_backend,
            "request": request.model_dump(mode="json"),
        }
        result_state = await self.graph.ainvoke(input_state, config=config)
        final_plan = result_state.get("final_plan")
        if not final_plan:
            raise RuntimeError("Workflow completed without producing a final travel plan.")
        return TravelPlanResponse.model_validate(final_plan)

    async def get_thread_state(self, thread_id: str) -> Optional[dict[str, Any]]:
        """Read the latest checkpointed state for a thread identifier."""
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await self.graph.aget_state(config)
        if snapshot and snapshot.values:
            return dict(snapshot.values)
        return None
