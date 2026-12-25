"""REST API endpoints for TripMate AI."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.agents.graph import AGENT_CATALOG, TripMateWorkflow
from app.config import Settings
from app.db.checkpointer import CheckpointerHandle
from app.db.sessions import SessionStore
from app.schemas import (
    AgentInfo,
    HealthResponse,
    ServiceStatus,
    SessionDetail,
    SessionSummary,
    TravelPlanResponse,
    TravelRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["TripMate AI"])


def _get_deps(request: Request) -> tuple[Settings, CheckpointerHandle, TripMateWorkflow, SessionStore]:
    return (
        request.app.state.settings,
        request.app.state.checkpointer_handle,
        request.app.state.workflow,
        request.app.state.session_store,
    )


@router.get("/health", response_model=HealthResponse, summary="Health check and integration status")
async def health_check(request: Request) -> HealthResponse:
    settings, cp_handle, _, _ = _get_deps(request)
    services = [
        ServiceStatus(
            name="Groq LLM",
            configured=settings.has_groq,
            mode=f"live ({settings.groq_model})" if settings.has_groq else "fallback (heuristic + templates)",
            healthy=True,
            detail="Ready for live generation." if settings.has_groq else "Set GROQ_API_KEY in .env to enable live LLM synthesis.",
        ),
        ServiceStatus(
            name="AviationStack",
            configured=settings.has_aviationstack,
            mode="live" if settings.has_aviationstack else "fallback (estimated samples)",
            healthy=True,
            detail="Ready for live flight lookup." if settings.has_aviationstack else "Set AVIATIONSTACK_API_KEY in .env for live flight schedules.",
        ),
        ServiceStatus(
            name="Tavily Search",
            configured=settings.has_tavily,
            mode="live" if settings.has_tavily else "fallback (curated samples)",
            healthy=True,
            detail="Ready for live hotel research." if settings.has_tavily else "Set TAVILY_API_KEY in .env for live hotel research.",
        ),
        ServiceStatus(
            name="PostgreSQL Checkpointer",
            configured=settings.has_database,
            mode=cp_handle.backend,
            healthy=cp_handle.healthy,
            detail=cp_handle.detail,
        ),
    ]
    overall = "ok" if cp_handle.healthy else "degraded"
    return HealthResponse(
        status=overall,  # type: ignore[arg-type]
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        checkpoint_backend=cp_handle.backend,
        services=services,
    )


@router.get("/agents", response_model=list[AgentInfo], summary="List specialized LangGraph agents")
async def list_agents() -> list[AgentInfo]:
    return AGENT_CATALOG


@router.post(
    "/plan",
    response_model=TravelPlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate or refine a personalized multi-agent travel plan",
)
async def create_travel_plan(payload: TravelRequest, request: Request) -> TravelPlanResponse:
    _, _, workflow, session_store = _get_deps(request)
    try:
        plan = await workflow.run(payload)
        state = await workflow.get_thread_state(plan.thread_id)
        messages: list[dict[str, Any]] = list((state or {}).get("messages") or [])
        await session_store.save_plan(plan, messages)
        return plan
    except RuntimeError as exc:
        logger.warning("Configuration/runtime error during planning: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error during multi-agent travel planning")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate travel plan. Please verify configuration and try again.",
        ) from exc


@router.get("/sessions", response_model=list[SessionSummary], summary="List saved travel sessions")
async def list_sessions(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[SessionSummary]:
    _, _, _, session_store = _get_deps(request)
    return await session_store.list_sessions(limit=limit)


@router.get(
    "/sessions/{thread_id}",
    response_model=SessionDetail,
    summary="Retrieve a saved travel planning session by thread ID",
)
async def get_session(thread_id: str, request: Request) -> SessionDetail:
    _, _, _, session_store = _get_deps(request)
    session = await session_store.get_session(thread_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Travel planning session '{thread_id}' was not found.",
        )
    return session


@router.delete(
    "/sessions/{thread_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete a saved travel planning session",
)
async def delete_session(thread_id: str, request: Request) -> dict[str, Any]:
    _, _, _, session_store = _get_deps(request)
    deleted = await session_store.delete_session(thread_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Travel planning session '{thread_id}' was not found.",
        )
    return {"deleted": True, "thread_id": thread_id}
