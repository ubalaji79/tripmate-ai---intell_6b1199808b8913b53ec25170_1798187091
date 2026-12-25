"""Shared LangGraph workflow state definition."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class TravelWorkflowState(TypedDict, total=False):
    """Shared state passed across all TripMate AI LangGraph agent nodes.

    All fields are JSON-serializable dictionaries/primitives so PostgreSQL
    checkpointing can serialize and restore state cleanly across requests.
    """

    thread_id: str
    checkpoint_backend: str
    revision: int
    request: dict[str, Any]
    messages: list[dict[str, Any]]
    intent: dict[str, Any]
    flights: list[dict[str, Any]]
    selected_flight: Optional[dict[str, Any]]
    hotels: list[dict[str, Any]]
    selected_hotel: Optional[dict[str, Any]]
    itinerary: list[dict[str, Any]]
    budget: dict[str, Any]
    executive_summary: str
    recommendations: list[str]
    packing_tips: list[str]
    local_tips: list[str]
    money_saving_tips: list[str]
    agent_traces: list[dict[str, Any]]
    warnings: list[str]
    llm_mode: str
    final_plan: dict[str, Any]
